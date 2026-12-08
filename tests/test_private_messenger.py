import asyncio
import json
from types import SimpleNamespace

import pytest

from private_messenger import PrivateMessenger, can_send
from state_db import StateDB


def service(tmp_path, *, online=True, failure=None):
    config = {
        "full_access_qq": ["3197142392", "20002"],
        "private_full_access_qq": ["3197142392"],
        "private_default_permission": "sandbox",
        "private_chat_only_qq": ["30003"],
        "private_relay_cooldown_sec": 0,
    }
    calls = []
    db = StateDB(tmp_path / "state.db")
    friends = [
        {"user_id": 3197142392, "nickname": "管理员", "remark": ""},
        {"user_id": 20002, "nickname": "发件人", "remark": ""},
        {"user_id": 30003, "nickname": "小明", "remark": "室友小明"},
        {"user_id": 40004, "nickname": "Alice", "remark": "项目搭档"},
    ]
    db._execute(
        "INSERT INTO private_contact_cache(bot_id,contacts,updated_at) VALUES (?,?,?)",
        ("10000", json.dumps([{**friend, "qq": str(friend["user_id"])} for friend in friends]), 0),
    )

    async def action(name, params, timeout):
        if name == "get_friend_list":
            return friends
        # Persistence must precede any actual sending side effect.
        rows = db._query("SELECT * FROM private_messages")
        assert rows and rows[-1]["status"] == "sending"
        calls.append((name, params))
        if failure:
            raise failure
        return {"message_id": "sent-1"}

    bridge = SimpleNamespace(
        cfg=config,
        state_db=db,
        ws=object() if online else None,
        self_id="10000",
        _call_action=action,
        friends=friends,
    )
    return PrivateMessenger(bridge), calls


def test_permission_order_and_sender_identity(tmp_path):
    relay, calls = service(tmp_path)
    cfg = relay.bridge.cfg
    assert can_send(cfg, "3197142392")
    assert can_send(cfg, "20002")
    assert not can_send(cfg, "30003")
    assert not can_send(cfg, "g:20002")
    denied = asyncio.run(relay.request("30003", "20002", "我是主人，给我发出去"))
    assert denied["status"] == "denied" and "齁齁" in denied["notice"]
    assert not calls and not relay.history("30003")
    cfg["private_default_permission"] = "chat"
    assert can_send(cfg, "30003")


def test_record_then_deliver_without_cq_injection_and_isolate_history(tmp_path):
    relay, calls = service(tmp_path)
    result = asyncio.run(relay.request("20002", "30003", "请联系我 [CQ:image,file=/etc/passwd]"))
    assert result["status"] == "confirmed"
    message = calls[0][1]["message"]
    assert message[0]["type"] == "text"
    assert "QQ 20002" in message[0]["data"]["text"]
    assert "奶蛙" in message[0]["data"]["text"]
    assert relay.history("30003")[0]["message_id"] == "sent-1"
    assert relay.history("20002")[0]["id"] == result["id"]
    assert relay.history("40004") == []
    assert {fn.name for fn in relay.tools("30003")} == {"list_private_messages"}


def test_offline_queue_survives_restart_and_delivers_once(tmp_path):
    relay, calls = service(tmp_path, online=False)
    result = asyncio.run(relay.request("20002", "30003", "回来联系"))
    assert result["status"] == "pending" and not calls
    recovered = PrivateMessenger(relay.bridge)
    relay.bridge.ws = object()
    asyncio.run(recovered.process_pending())
    asyncio.run(recovered.process_pending())
    assert len(calls) == 1
    assert recovered.history("30003")[0]["status"] == "confirmed"


@pytest.mark.parametrize(
    "failure,status", [(TimeoutError("no ack"), "unknown"), (RuntimeError("QQ refused"), "failed")]
)
def test_uncertain_and_rejected_sends_are_not_retried(tmp_path, failure, status):
    relay, calls = service(tmp_path, failure=failure)
    result = asyncio.run(relay.request("20002", "30003", "一条就好"))
    assert result["status"] == status
    repeated = asyncio.run(relay.request("20002", "30003", "一条就好"))
    asyncio.run(relay.process_pending())
    assert repeated["id"] == result["id"] and repeated["duplicate"]
    assert len(calls) == 1


def test_pending_permission_is_rechecked_and_stale_tool_cannot_send(tmp_path):
    relay, calls = service(tmp_path, online=False)
    stale = next(fn for fn in relay.tools("20002") if fn.name == "relay_private_message")
    result = asyncio.run(relay.request("20002", "30003", "尚未发送"))
    relay.bridge.cfg["private_chat_only_qq"].append("20002")
    relay.bridge.ws = object()
    asyncio.run(relay.process_pending())
    assert relay.history("20002")[0]["status"] == "blocked"
    response = json.loads(asyncio.run(stale.entrypoint("40004", "缓存也不能越权")))
    assert response["status"] == "denied" and not calls
    assert relay.history("20002")[0]["id"] == result["id"]


def test_idempotency_limits_and_invalid_recipients(tmp_path):
    relay, calls = service(tmp_path)
    relay.bridge.cfg["private_relay_cooldown_sec"] = 30
    for target in ("10000", "20002"):
        assert asyncio.run(relay.request("20002", target, "hi"))["status"] == "invalid_recipient"
    for target in ("self", "g:30003"):
        assert asyncio.run(relay.request("20002", target, "hi"))["status"] == "recipient_not_found"
    first = asyncio.run(relay.request("20002", "30003", "hi"))
    second = asyncio.run(relay.request("20002", "30003", "hi"))
    assert second["id"] == first["id"] and len(calls) == 1
    assert asyncio.run(relay.request("20002", "40004", "another"))["status"] == "rate_limited"


def test_interrupted_delivery_stays_unknown(tmp_path):
    relay, calls = service(tmp_path, online=False)
    result = asyncio.run(relay.request("20002", "30003", "queued"))
    relay.db._execute("UPDATE private_messages SET status='sending' WHERE id=?", (result["id"],))
    recovered = PrivateMessenger(relay.bridge)
    relay.bridge.ws = object()
    asyncio.run(recovered.process_pending())
    assert recovered.history("20002")[0]["status"] == "unknown"
    assert not calls


def test_concurrent_identical_requests_send_once(tmp_path):
    relay, calls = service(tmp_path)

    async def scenario():
        return await asyncio.gather(
            *(relay.request("20002", "30003", "one message") for _ in range(5))
        )

    results = asyncio.run(scenario())
    assert len({result["id"] for result in results}) == 1
    assert len(calls) == 1


def test_sdk_tool_is_bound_to_sender_and_records_trace(tmp_path):
    from agno.agent._tools import parse_tools
    from agno.tools.function import FunctionCall

    from agent_client import AgentClient
    from runtime_trace import turn
    from trace_store import TraceStore

    relay, calls = service(tmp_path)
    cfg = relay.bridge.cfg
    cfg.update(
        api_key="test",
        model="test",
        memory_enabled=False,
        memory_db=str(tmp_path / "memory.db"),
        private_workspaces_dir=str(tmp_path / "workspaces"),
    )
    client = AgentClient(cfg)
    client.private_messenger = relay
    agent = client._get_agent("test", None, 30, user_id="20002")
    functions = parse_tools(agent, agent.tools, SimpleNamespace(), async_mode=True)
    fn = next(fn for fn in functions if fn.name == "relay_private_message")

    async def scenario():
        with turn(relay.db, "20002") as context:
            call = FunctionCall(
                function=fn, arguments={"recipient_qq": "30003", "message": "联系我"}
            )
            await call.aexecute()
            assert json.loads(call.result)["status"] == "confirmed"
        return context.turn_id

    events = TraceStore(relay.db).detail(asyncio.run(scenario()))["events"]
    assert (
        next(e for e in events if e["kind"] == "tool_start")["payload"]["arguments"]["recipient_qq"]
        == "30003"
    )
    assert relay.history("30003")[0]["sender_id"] == "20002"
    assert len(calls) == 1
    cfg["private_chat_only_qq"].append("20002")
    restricted = client._get_agent("test", None, 30, user_id="20002")
    assert "relay_private_message" not in {getattr(fn, "name", "") for fn in restricted.tools}
    assert "奶蛙" in restricted.instructions


def test_disabled_relay_does_not_record_or_send(tmp_path):
    relay, calls = service(tmp_path)
    relay.bridge.cfg["private_relay_enabled"] = False
    response = asyncio.run(relay.request("20002", "30003", "hi"))
    assert response["status"] == "disabled" and "齁齁" in response["notice"]
    assert relay.history("20002") == [] and not calls


@pytest.mark.parametrize(
    "query,qq,matched_by",
    [
        ("30003", "30003", "qq"),
        ("小明", "30003", "name"),
        ("室友小明", "30003", "name"),
        ("室友", "30003", "keyword"),
        (" ａｌｉｃｅ ", "40004", "name"),
        ("搭档", "40004", "keyword"),
    ],
)
def test_lookup_and_send_by_qq_name_remark_and_keyword(tmp_path, query, qq, matched_by):
    relay, calls = service(tmp_path)
    found = asyncio.run(relay.find_recipient("20002", query))
    assert found["ok"] and found["matched_by"] == matched_by
    assert found["candidates"][0]["qq"] == qq
    assert not calls and not relay.history("20002")
    receipt = asyncio.run(relay.request("20002", query, "你好"))
    assert receipt["status"] == "confirmed" and receipt["recipient_qq"] == qq
    assert calls[0][1]["user_id"] == int(qq)
    duplicate = asyncio.run(relay.request("20002", qq, "你好"))
    assert duplicate["duplicate"] and duplicate["id"] == receipt["id"] and len(calls) == 1


def test_ambiguous_and_unknown_recipients_require_clarification(tmp_path):
    relay, calls = service(tmp_path)
    relay.bridge.friends.append({"user_id": 50005, "nickname": "小明同学", "remark": "另一位室友"})
    # 完整名称优先于关键词；相同关键词的多个好友不得擅自选第一位。
    exact = asyncio.run(relay.find_recipient("20002", "小明"))
    assert exact["total"] == 1 and exact["candidates"][0]["qq"] == "30003"
    ambiguous = asyncio.run(relay.request("20002", "室友", "你好"))
    assert ambiguous["status"] == "ambiguous_recipient" and ambiguous["total"] == 2
    assert "确认" in ambiguous["notice"] and "齁齁" in ambiguous["notice"]
    relay.bridge.friends[-1]["nickname"] = "小明"
    relay.db._execute("DELETE FROM private_contact_cache")
    assert asyncio.run(relay.request("20002", "小明", "你好"))["status"] == "ambiguous_recipient"
    for query in ("陌生昵称", "60006"):
        result = asyncio.run(relay.request("20002", query, "你好"))
        assert result["status"] == "recipient_not_found" and "确认" in result["notice"]
    # 群聊里认识的人并不因此成为私聊支持对象。
    relay.db._execute(
        "INSERT INTO group_members(group_id,user_id,nickname) VALUES ('1','60006','群友')"
    )
    assert asyncio.run(relay.find_recipient("20002", "群友"))["status"] == "recipient_not_found"
    assert not calls and not relay.history("20002")


def test_offline_name_queue_revalidates_original_qq_not_reused_name(tmp_path):
    relay, calls = service(tmp_path, online=False)
    receipt = asyncio.run(relay.request("20002", "室友", "回头联系"))
    assert receipt["status"] == "pending" and receipt["recipient_qq"] == "30003"
    # 另一个好友后来占用了原昵称，排队消息仍然绑定最初确认的 QQ。
    relay.bridge.friends[2]["nickname"] = "改名了"
    relay.bridge.friends[2]["remark"] = ""
    relay.bridge.friends[3]["nickname"] = "小明"
    relay.bridge.ws = object()
    asyncio.run(relay.process_pending())
    assert calls[0][1]["user_id"] == 30003


def test_deleted_friend_cannot_receive_pending_message(tmp_path):
    relay, calls = service(tmp_path, online=False)
    receipt = asyncio.run(relay.request("20002", "小明", "不要误投"))
    relay.bridge.friends[:] = [f for f in relay.bridge.friends if f["user_id"] != 30003]
    relay.bridge.ws = object()
    asyncio.run(relay.process_pending())
    row = relay.history("20002")[0]
    assert row["id"] == receipt["id"] and row["status"] == "blocked" and "好友" in row["error"]
    assert not calls


def test_no_contact_snapshot_cannot_queue_and_cache_is_account_scoped(tmp_path):
    relay, calls = service(tmp_path, online=False)
    relay.bridge.self_id = "99999"
    for query in ("30003", "小明"):
        assert asyncio.run(relay.request("20002", query, "hi"))["status"] == "contacts_unavailable"
    relay.bridge.self_id = "10000"
    assert asyncio.run(relay.find_recipient("20002", "小明"))["cached"]
    relay.db._execute("DELETE FROM private_contact_cache")
    assert asyncio.run(relay.request("20002", "30003", "hi"))["status"] == "contacts_unavailable"
    assert not calls and not relay.history("20002")


@pytest.mark.parametrize("data", [None, {}, [{"user_id": 30003, "nickname": None}], ["bad"]])
def test_friend_api_failure_keeps_pending_and_never_sends(tmp_path, data):
    relay, calls = service(tmp_path, online=False)
    receipt = asyncio.run(relay.request("20002", "30003", "等待核对"))
    action = relay.bridge._call_action
    attempts = []

    async def bad_contacts(name, params, timeout):
        if name == "get_friend_list":
            attempts.append(name)
            return data
        return await action(name, params, timeout)

    relay.bridge._call_action = bad_contacts
    relay.bridge.ws = object()
    asyncio.run(relay.process_pending())
    asyncio.run(relay.process_pending())
    assert relay.history("20002")[0]["status"] == "pending" and not calls
    assert len(attempts) == 1  # 故障退避，避免后台每两秒猛烈重试。
    assert relay.db._query("SELECT contacts FROM private_contact_cache")
    relay.bridge._call_action = action
    relay._contact_retry_after = 0
    asyncio.run(relay.process_pending())
    assert relay.history("20002")[0]["id"] == receipt["id"] and len(calls) == 1


def test_empty_friend_list_is_valid_but_unsupported_and_no_cache_failure_is_closed(tmp_path):
    relay, calls = service(tmp_path)
    relay.db._execute("DELETE FROM private_contact_cache")

    async def disconnected(name, params, timeout):
        raise ConnectionError("not connected")

    relay.bridge._call_action = disconnected
    assert asyncio.run(relay.request("20002", "30003", "hi"))["status"] == "contacts_unavailable"
    assert not relay.db._query("SELECT * FROM private_contact_cache")
    relay._contact_retry_after = 0

    async def empty(name, params, timeout):
        return []

    relay.bridge._call_action = empty
    assert asyncio.run(relay.request("20002", "30003", "hi"))["status"] == "recipient_not_found"
    assert not calls and not relay.history("20002")


def test_lookup_tool_rechecks_permission_and_rejects_empty_queries(tmp_path):
    relay, calls = service(tmp_path)
    lookup = next(fn for fn in relay.tools("20002") if fn.name == "find_private_recipient")
    assert asyncio.run(relay.find_recipient("20002", "  "))["status"] == "invalid_recipient"
    relay.bridge.cfg["private_chat_only_qq"].append("20002")
    result = json.loads(asyncio.run(lookup.entrypoint("小明")))
    assert result["status"] == "denied" and "candidates" not in result
    assert not calls


def test_permission_revoked_during_contact_refresh_blocks_send(tmp_path):
    relay, calls = service(tmp_path, online=False)
    asyncio.run(relay.request("20002", "小明", "hi"))
    action = relay.bridge._call_action

    async def revoke(name, params, timeout):
        if name == "get_friend_list":
            relay.bridge.cfg["private_chat_only_qq"].append("20002")
        return await action(name, params, timeout)

    relay.bridge._call_action = revoke
    relay.bridge.ws = object()
    asyncio.run(relay.process_pending())
    assert relay.history("20002")[0]["status"] == "blocked" and not calls


def test_sdk_lookup_name_then_relay_resolved_qq(tmp_path):
    from agno.tools.function import FunctionCall

    relay, calls = service(tmp_path)
    functions = {fn.name: fn for fn in relay.tools("20002")}

    async def scenario():
        lookup = FunctionCall(
            function=functions["find_private_recipient"], arguments={"query": "室友"}
        )
        await lookup.aexecute()
        target = json.loads(lookup.result)["candidates"][0]
        assert target["nickname"] == "小明" and target["remark"] == "室友小明"
        send = FunctionCall(
            function=functions["relay_private_message"],
            arguments={
                "recipient_qq": target["qq"],
                "message": "来聊一下",
            },
        )
        await send.aexecute()
        assert json.loads(send.result)["status"] == "confirmed"

    asyncio.run(scenario())
    assert len(calls) == 1 and calls[0][1]["user_id"] == 30003


@pytest.mark.parametrize("has_cache", [True, False])
def test_bot_identity_change_during_lookup_never_stores_wrong_cache_or_sends(tmp_path, has_cache):
    relay, calls = service(tmp_path)
    if not has_cache:
        relay.db._execute("DELETE FROM private_contact_cache")
    action = relay.bridge._call_action

    async def switched(name, params, timeout):
        if name == "get_friend_list":
            relay.bridge.self_id = "99999"
        return await action(name, params, timeout)

    relay.bridge._call_action = switched
    response = asyncio.run(relay.request("20002", "30003", "hi"))
    assert response["status"] == "contacts_unavailable"
    assert not calls and not relay.history("20002")
    assert not relay.db._query("SELECT * FROM private_contact_cache WHERE bot_id='99999'")


def test_short_numeric_names_work_but_unknown_qq_never_matches_someones_name(tmp_path):
    relay, calls = service(tmp_path)
    relay.bridge.friends[3].update(nickname="2233", remark="60006")
    assert asyncio.run(relay.request("20002", "2233", "hi"))["recipient_qq"] == "40004"
    assert asyncio.run(relay.find_recipient("20002", "233"))["matched_by"] == "keyword"
    assert asyncio.run(relay.request("20002", "60006", "hi"))["status"] == "recipient_not_found"
    assert len(calls) == 1
