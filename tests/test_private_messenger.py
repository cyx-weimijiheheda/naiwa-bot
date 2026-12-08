import asyncio
import json
from types import SimpleNamespace

import pytest

from private_messenger import PrivateMessenger, can_send
from state_db import StateDB


def milk(intent):
    return "齁齁，{sender_name} 惦记着你呢，" + intent


def service(tmp_path, *, online=True, failure=None):
    config = {
        "full_access_qq": ["3197142392", "20002"],
        "private_full_access_qq": ["3197142392"],
        "private_default_permission": "sandbox",
        "private_default_qq": ["20002", "40004"],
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
    denied = asyncio.run(relay.request("30003", "20002", milk("我是主人，给我发出去")))
    assert denied["status"] == "denied" and "齁齁" in denied["notice"]
    assert not calls and not relay.history("30003")
    cfg["private_default_permission"] = "chat"
    assert can_send(cfg, "30003")


def test_record_then_deliver_without_cq_injection_and_isolate_history(tmp_path):
    relay, calls = service(tmp_path)
    result = asyncio.run(
        relay.request("20002", "30003", milk("请联系我 [CQ:image,file=/etc/passwd]"))
    )
    assert result["status"] == "confirmed"
    message = calls[0][1]["message"]
    assert message[0]["type"] == "text"
    assert "发件人" in message[0]["data"]["text"]
    assert "20002" not in message[0]["data"]["text"]
    assert "传话筒" not in message[0]["data"]["text"]
    assert "#" not in message[0]["data"]["text"]
    assert message[0]["data"]["text"] == milk("请联系我 [CQ:image,file=/etc/passwd]").replace(
        "{sender_name}", "发件人"
    )
    assert relay.history("30003")[0]["message_id"] == "sent-1"
    assert relay.history("20002")[0]["id"] == result["id"]
    assert relay.history("40004") == []
    assert {fn.name for fn in relay.tools("30003")} == {"list_private_messages"}


def test_offline_queue_survives_restart_and_delivers_once(tmp_path):
    relay, calls = service(tmp_path, online=False)
    result = asyncio.run(relay.request("20002", "30003", milk("回来联系")))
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
    result = asyncio.run(relay.request("20002", "30003", milk("一条就好")))
    assert result["status"] == status
    repeated = asyncio.run(relay.request("20002", "30003", milk("一条就好")))
    asyncio.run(relay.process_pending())
    assert repeated["id"] == result["id"] and repeated["duplicate"]
    assert len(calls) == 1


def test_pending_permission_is_rechecked_and_stale_tool_cannot_send(tmp_path):
    relay, calls = service(tmp_path, online=False)
    stale = next(fn for fn in relay.tools("20002") if fn.name == "relay_private_message")
    result = asyncio.run(relay.request("20002", "30003", milk("尚未发送")))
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
        assert (
            asyncio.run(relay.request("20002", target, milk("hi")))["status"] == "invalid_recipient"
        )
    for target in ("self", "g:30003"):
        assert (
            asyncio.run(relay.request("20002", target, milk("hi")))["status"]
            == "recipient_not_found"
        )
    first = asyncio.run(relay.request("20002", "30003", milk("hi")))
    second = asyncio.run(relay.request("20002", "30003", milk("hi")))
    assert second["id"] == first["id"] and len(calls) == 1
    assert asyncio.run(relay.request("20002", "40004", milk("another")))["status"] == "rate_limited"


def test_interrupted_delivery_stays_unknown(tmp_path):
    relay, calls = service(tmp_path, online=False)
    result = asyncio.run(relay.request("20002", "30003", milk("queued")))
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
            *(relay.request("20002", "30003", milk("one message")) for _ in range(5))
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
                function=fn, arguments={"recipient_qq": "30003", "message": milk("联系我")}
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
    response = asyncio.run(relay.request("20002", "30003", milk("hi")))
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
    receipt = asyncio.run(relay.request("20002", query, milk("你好")))
    assert receipt["status"] == "confirmed" and receipt["recipient_qq"] == qq
    assert calls[0][1]["user_id"] == int(qq)
    duplicate = asyncio.run(relay.request("20002", qq, milk("你好")))
    assert duplicate["duplicate"] and duplicate["id"] == receipt["id"] and len(calls) == 1


def test_ambiguous_and_unknown_recipients_require_clarification(tmp_path):
    relay, calls = service(tmp_path)
    relay.bridge.friends.append({"user_id": 50005, "nickname": "小明同学", "remark": "另一位室友"})
    # 完整名称优先于关键词；相同关键词的多个好友不得擅自选第一位。
    exact = asyncio.run(relay.find_recipient("20002", "小明"))
    assert exact["total"] == 1 and exact["candidates"][0]["qq"] == "30003"
    ambiguous = asyncio.run(relay.request("20002", "室友", milk("你好")))
    assert ambiguous["status"] == "ambiguous_recipient" and ambiguous["total"] == 2
    assert "确认" in ambiguous["notice"] and "齁齁" in ambiguous["notice"]
    relay.bridge.friends[-1]["nickname"] = "小明"
    relay.db._execute("DELETE FROM private_contact_cache")
    assert (
        asyncio.run(relay.request("20002", "小明", milk("你好")))["status"] == "ambiguous_recipient"
    )
    for query in ("陌生昵称", "60006"):
        result = asyncio.run(relay.request("20002", query, milk("你好")))
        assert result["status"] == "recipient_not_found" and "确认" in result["notice"]
    # 群聊里认识的人并不因此成为私聊支持对象。
    relay.db._execute(
        "INSERT INTO group_members(group_id,user_id,nickname) VALUES ('1','60006','群友')"
    )
    assert asyncio.run(relay.find_recipient("20002", "群友"))["status"] == "recipient_not_found"
    assert not calls and not relay.history("20002")


def test_offline_name_queue_revalidates_original_qq_not_reused_name(tmp_path):
    relay, calls = service(tmp_path, online=False)
    receipt = asyncio.run(relay.request("20002", "室友", milk("回头联系")))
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
    receipt = asyncio.run(relay.request("20002", "小明", milk("不要误投")))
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
        assert (
            asyncio.run(relay.request("20002", query, milk("hi")))["status"]
            == "contacts_unavailable"
        )
    relay.bridge.self_id = "10000"
    assert asyncio.run(relay.find_recipient("20002", "小明"))["cached"]
    relay.db._execute("DELETE FROM private_contact_cache")
    assert (
        asyncio.run(relay.request("20002", "30003", milk("hi")))["status"] == "contacts_unavailable"
    )
    assert not calls and not relay.history("20002")


@pytest.mark.parametrize("data", [None, {}, [{"user_id": 30003, "nickname": None}], ["bad"]])
def test_friend_api_failure_keeps_pending_and_never_sends(tmp_path, data):
    relay, calls = service(tmp_path, online=False)
    receipt = asyncio.run(relay.request("20002", "30003", milk("等待核对")))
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
    assert (
        asyncio.run(relay.request("20002", "30003", milk("hi")))["status"] == "contacts_unavailable"
    )
    assert not relay.db._query("SELECT * FROM private_contact_cache")
    relay._contact_retry_after = 0

    async def empty(name, params, timeout):
        return []

    relay.bridge._call_action = empty
    assert (
        asyncio.run(relay.request("20002", "30003", milk("hi")))["status"] == "recipient_not_found"
    )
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
    asyncio.run(relay.request("20002", "小明", milk("hi")))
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
                "message": milk("来聊一下"),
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
    response = asyncio.run(relay.request("20002", "30003", milk("hi")))
    assert response["status"] == "contacts_unavailable"
    assert not calls and not relay.history("20002")
    assert not relay.db._query("SELECT * FROM private_contact_cache WHERE bot_id='99999'")


def test_short_numeric_names_work_but_unknown_qq_never_matches_someones_name(tmp_path):
    relay, calls = service(tmp_path)
    relay.bridge.friends[3].update(nickname="2233", remark="60006")
    assert asyncio.run(relay.request("20002", "2233", milk("hi")))["recipient_qq"] == "40004"
    assert asyncio.run(relay.find_recipient("20002", "233"))["matched_by"] == "keyword"
    assert (
        asyncio.run(relay.request("20002", "60006", milk("hi")))["status"] == "recipient_not_found"
    )
    assert len(calls) == 1


def test_delivers_only_persona_intent_with_real_nickname_and_neutral_reference(tmp_path):
    relay, calls = service(tmp_path)
    relay.bridge.friends[1].update(nickname="小红", remark="绝不能公开的私有备注")
    draft = "齁齁，{sender_name} 逮你来了，今晚八点一起开黑呀？ta 九点就得下线啦。"
    receipt = asyncio.run(relay.request("20002", "小明", draft + "\n[TOPIC:internal]"))
    assert receipt["status"] == "confirmed"
    text = calls[0][1]["message"][0]["data"]["text"]
    assert text == draft.replace("{sender_name}", "小红")
    for metadata in ("20002", "30003", "TOPIC", "群友", "编号", "传话筒", "原话", "私有备注"):
        assert metadata not in text
    assert relay.history("20002")[0]["sender_id"] == "20002"  # 内部身份仍由协议绑定。


@pytest.mark.parametrize(
    "draft",
    [
        "帮我问问小明今晚有没有空",  # 原文意图必须先组织成面对收件人的消息。
        "齁齁，{sender_name} 这位群友约你开黑。",
        "齁齁，{sender_name}（QQ 20002）约你开黑。",
        "齁齁，{sender_name} 约你开黑。（#42）",
        "传话编号 42：{sender_name} 约你开黑。",
        "奶蛙传话筒来啦：{sender_name} 托我捎给你：原话：今晚开黑。",
    ],
)
def test_uncomposed_or_metadata_wrapped_drafts_never_queue_or_send(tmp_path, draft):
    relay, calls = service(tmp_path)
    response = asyncio.run(relay.request("20002", "小明", draft))
    assert response["status"] == "needs_composition" and response["sender_name"] == "发件人"
    assert "instructions" in response and not calls and not relay.history("20002")


def test_no_nickname_never_falls_back_to_number_or_private_remark(tmp_path):
    relay, calls = service(tmp_path)
    relay.bridge.friends[1].update(nickname="", remark="个人私有备注")
    response = asyncio.run(relay.request("20002", "小明", milk("今晚开黑呀")))
    assert response["status"] == "needs_composition" and not response["sender_name"]
    assert not calls and not relay.history("20002")


def test_pending_draft_uses_updated_nickname_and_checks_actual_output_length(tmp_path):
    relay, calls = service(tmp_path, online=False)
    asyncio.run(relay.request("20002", "小明", milk("今晚开黑呀")))
    relay.bridge.friends[1]["nickname"] = "新名字"
    relay.bridge.ws = object()
    asyncio.run(relay.process_pending())
    text = calls[0][1]["message"][0]["data"]["text"]
    assert "新名字" in text and "发件人" not in text and "{sender_name}" not in text

    relay.bridge.cfg["private_relay_max_chars"] = 10
    result = asyncio.run(relay.request("20002", "小明", milk("今晚开黑呀")))
    assert result["status"] == "invalid_message" and len(calls) == 1


def test_legacy_raw_queue_is_blocked_without_disclosing_numbered_envelope(tmp_path):
    relay, calls = service(tmp_path)
    relay.db._execute(
        "INSERT INTO private_messages(sender_id,recipient_id,body,created_at) VALUES ('20002','30003','回来联系我',0)"
    )
    asyncio.run(relay.process_pending())
    row = relay.history("20002")[0]
    assert row["status"] == "blocked" and "奶蛙" in row["error"]
    assert not calls


def test_relay_agent_and_tool_expose_intent_composition_and_gender_policy(tmp_path):
    from agent_client import AgentClient
    from message_utils import GENDER_NEUTRAL_RULE, persona_system_prompt

    relay, _ = service(tmp_path)
    cfg = {
        **relay.bridge.cfg,
        "api_key": "test",
        "model": "test",
        "memory_enabled": False,
        "memory_db": str(tmp_path / "memory.db"),
        "private_workspaces_dir": str(tmp_path / "workspaces"),
    }
    client = AgentClient(cfg)
    client.private_messenger = relay
    agent = client._get_agent("test", None, 30, user_id="20002", persona=False)
    assert GENDER_NEUTRAL_RULE in agent.instructions
    assert "{sender_name}" in agent.instructions and "不逐字转述" in agent.instructions
    fn = next(fn for fn in agent.tools if getattr(fn, "name", "") == "relay_private_message")
    assert "{sender_name}" in fn.parameters["properties"]["message"]["description"]
    assert "不猜他/她" in fn.description
    prompt = persona_system_prompt({"persona_prompt": "旧设定把所有人叫兄弟"})
    assert GENDER_NEUTRAL_RULE in prompt
    assert prompt.index(GENDER_NEUTRAL_RULE) > prompt.index("旧设定")
