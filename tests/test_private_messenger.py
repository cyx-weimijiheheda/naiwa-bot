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

    async def action(name, params, timeout):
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
    for target in ("self", "g:30003", "10000", "20002"):
        assert asyncio.run(relay.request("20002", target, "hi"))["status"] == "invalid_recipient"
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
