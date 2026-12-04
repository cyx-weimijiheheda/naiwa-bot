import asyncio
import json
from types import SimpleNamespace

import pytest

from group_recovery import GroupHistoryRecovery, offline_group_context
from state_db import StateDB


def event(ident, stamp, *, group_id=1, user_id=10001, text="明天八点一起开黑", mention=False):
    message = [{"type": "text", "data": {"text": text}}]
    if mention:
        message.insert(0, {"type": "at", "data": {"qq": "9"}})
    return {
        "message_type": "group",
        "group_id": group_id,
        "message_id": ident,
        "message_seq": ident,
        "time": stamp,
        "user_id": user_id,
        "sender": {"nickname": "群友"},
        "message": message,
    }


def make_bridge(tmp_path, monkeypatch, messages, **overrides):
    monkeypatch.setattr("group_recovery.time.time", lambda: 1000.0)
    cfg = {"group_enabled": True, "group_whitelist": ["1"], "self_id": "9", **overrides}
    bridge = SimpleNamespace(
        cfg=cfg, self_id="9", state_db=StateDB(tmp_path / "state.db"), calls=[], summaries=[]
    )

    async def call(action, params, **kwargs):
        bridge.calls.append((action, params))
        assert action == "get_group_msg_history"
        anchor = params.get("message_id")
        rows = [row for row in messages if anchor is None or row["message_id"] <= anchor]
        return {
            "messages": sorted(rows, key=lambda row: row["message_id"], reverse=True)[
                : params["count"]
            ]
        }

    async def summarize(transcript, previous, max_chars):
        bridge.summaries.append((transcript, previous))
        return "QQ 10001 与群友约定明天八点开黑。"

    bridge._call_action = call
    bridge.agent = SimpleNamespace(summarize_group_history=summarize)
    bridge.group_recovery = GroupHistoryRecovery(bridge)
    return bridge


def test_startup_recovers_deduplicates_summarizes_and_scopes_context(tmp_path, monkeypatch):
    bridge = make_bridge(
        tmp_path,
        monkeypatch,
        [event(10, 800), event(11, 900, mention=True), event(12, 950), event(13, 960, group_id=2)],
    )
    db = bridge.state_db
    db.add_group_context_message("1", "10", "10001", "群友", "已读消息", created_at=800)

    async def scenario():
        recovery = bridge.group_recovery
        recovery.start()
        await recovery.wait_for_group("1")
        assert len(bridge.summaries) == 1
        rows = db.list_group_context_messages("1")
        assert [row["message_id"] for row in rows] == ["10", "11", "12"]
        assert rows[-1]["created_at"] == 950
        assert "离线群聊压缩摘要" in offline_group_context(bridge, "1")
        assert "八点" in offline_group_context(bridge, "1")
        assert offline_group_context(bridge, "2") == ""
        await recovery.stop()
        recovery.start()
        await recovery.wait_for_group("1")
        assert len(bridge.summaries) == 1  # 重连不重复总结同一批消息
        await recovery.stop()

    asyncio.run(scenario())


def test_offline_at_names_use_page_members_without_extra_api_calls(tmp_path, monkeypatch):
    at = event(11, 900, mention=True)
    at["message"][0]["data"]["name"] = "希腊奶"
    at["message"].append({"type": "at", "data": {"qq": "20002"}})
    other = event(12, 950, user_id=20002)
    other["sender"] = {"card": "小乙"}
    bridge = make_bridge(tmp_path, monkeypatch, [at, other])

    async def scenario():
        bridge.group_recovery.start()
        await bridge.group_recovery.wait_for_group("1")
        rows = bridge.state_db.list_group_context_messages("1")
        text = next(row["text"] for row in rows if row["message_id"] == "11")
        assert "@希腊奶（QQ 9）" in text
        assert "@小乙（QQ 20002）" in text
        assert all(action == "get_group_msg_history" for action, _ in bridge.calls)
        await bridge.group_recovery.stop()

    asyncio.run(scenario())


def test_history_pages_use_real_inclusive_anchor_and_respect_cap(tmp_path, monkeypatch):
    bridge = make_bridge(
        tmp_path,
        monkeypatch,
        [event(i, 800 + i) for i in range(1, 81)],
        group_offline_max_messages=55,
    )

    async def scenario():
        recovery = bridge.group_recovery
        recovery.start()
        await recovery.wait_for_group("1")
        assert len(bridge.calls) == 2
        assert "message_id" not in bridge.calls[0][1]
        assert bridge.calls[1][1]["message_id"] == 31
        assert len(bridge.state_db.list_group_context_messages("1")) == 55
        await recovery.stop()

    asyncio.run(scenario())


def test_summary_failure_survives_restart_and_retries_without_new_messages(tmp_path, monkeypatch):
    bridge = make_bridge(tmp_path, monkeypatch, [event(11, 900)])
    working_summary = bridge.agent.summarize_group_history

    async def fail(*args):
        raise RuntimeError("模型临时不可用")

    async def scenario():
        bridge.agent.summarize_group_history = fail
        recovery = bridge.group_recovery
        recovery.start()
        await recovery.wait_for_group("1")
        assert len(json.loads(bridge.state_db.group_recovery_state("9", "1")["pending"])) == 1
        await recovery.stop()
        bridge.state_db.close()
        bridge.state_db = StateDB(tmp_path / "state.db")
        bridge.agent.summarize_group_history = working_summary
        recovery.start()
        await recovery.wait_for_group("1")
        assert bridge.state_db.group_recovery_state("9", "1")["pending"] == "[]"
        assert "八点" in offline_group_context(bridge, "1")
        await recovery.stop()

    asyncio.run(scenario())


def test_snowluma_stale_latest_anchor_recovers_towards_newer_messages(tmp_path, monkeypatch):
    bridge = make_bridge(tmp_path, monkeypatch, [])
    bridge.state_db.add_group_context_message(
        "1", "10", "10001", "群友", "离线前的旧消息", created_at=800
    )

    async def call(action, params, **kwargs):
        bridge.calls.append((action, params))
        if params["reverse_order"]:
            return {"messages": [event(10, 800)]}
        assert params["message_id"] == 10
        return {"messages": [event(10, 800), event(11, 900), event(12, 950)]}

    async def scenario():
        bridge._call_action = call
        recovery = bridge.group_recovery
        recovery.start()
        await recovery.wait_for_group("1")
        assert [row["message_id"] for row in bridge.state_db.list_group_context_messages("1")] == [
            "10",
            "11",
            "12",
        ]
        assert len(bridge.calls) == 2
        assert "八点" in offline_group_context(bridge, "1")
        await recovery.stop()

    asyncio.run(scenario())


def test_forward_limit_resumes_from_gap_not_new_live_message(tmp_path, monkeypatch):
    bridge = make_bridge(tmp_path, monkeypatch, [], group_offline_max_messages=3)
    db = bridge.state_db
    db.add_group_context_message("1", "10", "10001", "群友", "旧消息", created_at=800)

    async def call(action, params, **kwargs):
        if params["reverse_order"]:
            return {"messages": [event(10, 800)]}
        anchor = params["message_id"]
        return {
            "messages": [
                event(i, 800 + (i - 10) * 10)
                for i in range(anchor, min(anchor + params["count"], 15))
            ]
        }

    async def scenario():
        bridge._call_action = call
        recovery = bridge.group_recovery
        recovery.start()
        await recovery.wait_for_group("1")
        assert db.group_recovery_state("9", "1")["scan_since"] == 820
        await recovery.stop()
        db.add_group_context_message("1", "99", "10001", "群友", "上线后新消息", created_at=999)
        bridge.cfg["group_offline_max_messages"] = 4
        recovery.start()
        await recovery.wait_for_group("1")
        assert {"13", "14"} <= {row["message_id"] for row in db.list_group_context_messages("1")}
        await recovery.stop()

    asyncio.run(scenario())


def test_failed_fetch_keeps_original_gap_despite_new_live_message(tmp_path, monkeypatch):
    bridge = make_bridge(tmp_path, monkeypatch, [event(11, 900)])
    bridge.state_db.add_group_context_message("1", "10", "10001", "群友", "旧消息", created_at=800)
    working_call = bridge._call_action

    async def fail(*args, **kwargs):
        raise RuntimeError("历史接口暂时失败")

    async def scenario():
        recovery = bridge.group_recovery
        bridge._call_action = fail
        recovery.start()
        await recovery.wait_for_group("1")
        bridge.state_db.add_group_context_message(
            "1", "12", "10001", "群友", "上线后的新消息", created_at=999
        )
        await recovery.stop()
        bridge._call_action = working_call
        recovery.start()
        await recovery.wait_for_group("1")
        assert "11" in {
            row["message_id"] for row in bridge.state_db.list_group_context_messages("1")
        }
        await recovery.stop()

    asyncio.run(scenario())


def test_delete_during_summary_cannot_restore_context_and_does_not_refetch_it(
    tmp_path, monkeypatch
):
    bridge = make_bridge(tmp_path, monkeypatch, [event(11, 900)])

    async def summarize(*args):
        bridge.state_db.delete_group_context("1")
        return "这条摘要应当丢弃"

    async def scenario():
        recovery = bridge.group_recovery
        bridge.agent.summarize_group_history = summarize
        recovery.start()
        await recovery.wait_for_group("1")
        assert offline_group_context(bridge, "1") == ""
        assert bridge.state_db.list_group_context_messages("1") == []
        await recovery.stop()
        recovery.start()
        await recovery.wait_for_group("1")
        assert bridge.state_db.list_group_context_messages("1") == []
        await recovery.stop()

    asyncio.run(scenario())


def test_live_arrival_does_not_move_frozen_recovery_boundary(tmp_path, monkeypatch):
    bridge = make_bridge(tmp_path, monkeypatch, [event(11, 900)])
    bridge.state_db.add_group_context_message("1", "10", "10001", "群友", "旧消息", created_at=800)

    async def scenario():
        recovery = bridge.group_recovery
        recovery.start()
        bridge.state_db.add_group_context_message(
            "1", "12", "10001", "群友", "实时新消息", created_at=1001
        )
        await recovery.wait_for_group("1")
        assert "八点" in offline_group_context(bridge, "1")
        await recovery.stop()

    asyncio.run(scenario())


def test_delete_while_history_request_is_inflight_blocks_raw_reinsertion(tmp_path, monkeypatch):
    bridge = make_bridge(tmp_path, monkeypatch, [])

    async def call(*args, **kwargs):
        bridge.state_db.delete_group_context("1")
        return {"messages": [event(11, 900)]}

    async def scenario():
        bridge._call_action = call
        recovery = bridge.group_recovery
        recovery.start()
        await recovery.wait_for_group("1")
        assert bridge.state_db.list_group_context_messages("1") == []
        assert bridge.summaries == []
        await recovery.stop()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "overrides",
    [
        {"group_enabled": False},
        {"group_offline_recovery_enabled": False},
        {"group_whitelist": ["2"]},
    ],
)
def test_disabled_or_unlisted_group_is_not_recovered(tmp_path, monkeypatch, overrides):
    bridge = make_bridge(tmp_path, monkeypatch, [], **overrides)

    async def scenario():
        recovery = bridge.group_recovery
        recovery.start()
        recovery.ensure_group("1")
        assert "1" not in recovery.tasks
        await recovery.stop()
        assert bridge.calls == []

    asyncio.run(scenario())


def test_reply_wait_timeout_keeps_background_work_running(tmp_path, monkeypatch):
    bridge = make_bridge(tmp_path, monkeypatch, [event(11, 900)], group_offline_wait_seconds=0.01)

    async def scenario():
        gate = asyncio.Event()
        working = bridge._call_action

        async def delayed(*args, **kwargs):
            await gate.wait()
            return await working(*args, **kwargs)

        bridge._call_action = delayed
        recovery = bridge.group_recovery
        recovery.start()
        await recovery.wait_for_group("1")
        assert not recovery.tasks["1"].done()
        gate.set()
        await recovery.tasks["1"]
        assert "八点" in offline_group_context(bridge, "1")
        await recovery.stop()

    asyncio.run(scenario())
