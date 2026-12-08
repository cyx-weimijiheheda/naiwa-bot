import asyncio
import json
from types import SimpleNamespace

import pytest
from agno.tools import Function
from agno.tools.function import FunctionCall

from runtime_trace import CURRENT, delivery, emit, tool_hook, turn
from state_db import StateDB
from trace_log import trace
from trace_store import TraceStore


def test_tools_keep_full_arguments_results_and_real_method_name(tmp_path):
    db = StateDB(tmp_path / "state.db")
    value = "长参数\n" * 5000

    def echo(value: str):
        return {"result": value * 3}

    tool = Function(name="echo", entrypoint=echo, parameters={"type": "object", "properties": {"value": {"type": "string"}}})
    agent = SimpleNamespace(tools=[tool])
    with turn(db, "g:1") as context:
        assert tool_hook("echo", echo, {"value": value}, agent) == {"result": value * 3}
        emit("candidate", "候选", {"text": "不能作为已发送内容"})
        delivery("g:1", "实际消息", status="submitted")
        trace("model", "模型结束", body="诊断正文")
    full = TraceStore(db).detail(context.turn_id)
    calls = [event for event in full["events"] if event["kind"].startswith("tool_")]
    assert len(calls) == 2 and calls[0]["call_id"] == calls[1]["call_id"]
    assert calls[0]["payload"]["arguments"] == {"value": value}
    assert calls[0]["payload"]["method"].endswith(".<locals>.echo")
    assert calls[1]["payload"]["result"] == {"result": value * 3}
    summary = TraceStore(db).listing({"g:1"})["turns"][0]
    assert len(summary["deliveries"]) == 1
    assert "实际消息" not in json.dumps(summary, ensure_ascii=False)
    assert "不能作为已发送内容" not in json.dumps(summary, ensure_ascii=False)
    assert len(summary["tools"]) == 1


def test_actual_agno_async_execution_hook_preserves_tool_result(tmp_path):
    db = StateDB(tmp_path / "state.db")

    async def echo(value: str) -> str:
        return value + "!"

    fn = Function(name="echo", entrypoint=echo, tool_hooks=[tool_hook])
    fn.process_entrypoint()
    call = FunctionCall(function=fn, arguments={"value": "hello"})

    async def scenario():
        with turn(db, "10001") as context:
            await call.aexecute()
            assert call.result == "hello!"
        events = TraceStore(db).detail(context.turn_id)["events"]
        assert [e["kind"] for e in events].count("tool_start") == 1
        assert next(e for e in events if e["kind"] == "tool_end")["payload"]["result"] == "hello!"

    asyncio.run(scenario())


def test_concurrent_turns_do_not_share_tools_or_messages(tmp_path):
    db = StateDB(tmp_path / "state.db")

    async def scenario(scope):
        async def echo(value):
            await asyncio.sleep(0)
            return value
        with turn(db, scope):
            emit("message", "输入", {"text": scope, "user_id": scope})
            assert await tool_hook("echo", echo, {"value": scope}) == scope
            delivery(scope, scope, status="confirmed")

    async def both():
        await asyncio.gather(scenario("g:1"), scenario("g:2"))
        assert CURRENT.get() is None

    asyncio.run(both())
    store = TraceStore(db)
    for scope in ("g:1", "g:2"):
        full = store.detail(store.listing({scope})["turns"][0]["turn_id"])
        assert all(e["payload"].get("result", scope) == scope for e in full["events"])


def test_error_cancel_and_clearing_active_turn_do_not_resurrect_content(tmp_path):
    db = StateDB(tmp_path / "state.db")
    store = TraceStore(db)
    with pytest.raises(ValueError), turn(db, "1"):
        tool_hook("fail", lambda: (_ for _ in ()).throw(ValueError("failure")), {})
    failed = store.listing({"1"})["turns"][0]
    assert failed["status"] == "failed"
    assert failed["tools"][0]["status"] == "failed"
    with turn(db, "2") as context:
        emit("message", "输入", {"text": "旧正文"})
        generation = store.generation()
        store.delete()
        delivery("2", "不能写回已删除轮次", status="submitted")
    assert store.detail(context.turn_id) is None
    assert store.generation() != generation
    assert store.listing({"1", "2"})["turns"] == []


def test_incremental_cursor_pagination_and_member_delete(tmp_path):
    db = StateDB(tmp_path / "state.db")
    store = TraceStore(db)
    ids = []
    for scope in ("g:1", "g:1", "g:2"):
        with turn(db, scope) as context:
            ids.append(context.turn_id)
            emit("message", "输入", {"user_id": "member", "text": "正文"})
    first = store.listing({"g:1"}, limit=1)
    assert first["has_more"]
    older = store.listing({"g:1"}, before=first["oldest"], limit=1)
    assert older["turns"][0]["turn_id"] != first["turns"][0]["turn_id"]
    cursor = store.listing({"g:1"})["cursor"]
    store.event(ids[0], "log", "新事件")
    update = store.listing({"g:1"}, after=cursor)
    assert [r["turn_id"] for r in update["turns"]] == [ids[0]]
    store.delete("g:1", member="member")
    assert store.listing({"g:1"})["turns"] == []
    assert len(store.listing({"g:2"})["turns"]) == 1


def test_cross_scope_delivery_gets_its_own_turn_and_unknown_is_not_confirmed(tmp_path):
    db = StateDB(tmp_path / "state.db")
    with turn(db, "g:1"):
        delivery("10001", "单独的通知", status="unknown", db=db)
        assert CURRENT.get().scope == "g:1"
    store = TraceStore(db)
    assert store.listing({"g:1"})["turns"][0]["deliveries"] == []
    notification = store.listing({"10001"})["turns"][0]
    assert notification["status"] == "unknown"
    assert notification["deliveries"][0]["status"] == "unknown"


def test_sdk_rejected_calls_are_recorded_once_and_hook_failures_are_not_duplicated(tmp_path):
    from runtime_trace import sdk_tool_failure

    db = StateDB(tmp_path / "state.db")
    with turn(db, "1") as context:
        rejected = SimpleNamespace(tool_call_id="bad-1", tool_name="missing", tool_args={"value": "full"}, tool_call_error=True, result="Unknown tool")
        sdk_tool_failure(rejected, "Unknown tool")
        sdk_tool_failure(rejected)
        with pytest.raises(ValueError):
            tool_hook("broken", lambda value: (_ for _ in ()).throw(ValueError("failure")), {"value": "arg"})
        failed = SimpleNamespace(tool_call_id="bad-2", tool_name="broken", tool_args={"value": "arg"}, tool_call_error=True, result="failure")
        sdk_tool_failure(failed)
        sdk_tool_failure(failed)
    full = TraceStore(db).detail(context.turn_id)
    starts = [e for e in full["events"] if e["kind"] == "tool_start"]
    assert len(starts) == 2
    assert starts[0]["payload"]["arguments"] == {"value": "full"}
    assert starts[0]["payload"]["method"] is None  # SDK 拒绝前未真正调用，不杜撰方法全称。
    assert len([e for e in full["events"] if e["kind"] == "tool_error"]) == 2


def test_cancelled_async_tools_and_generator_results_are_preserved(tmp_path):
    db = StateDB(tmp_path / "state.db")

    def chunks():
        yield "first"
        yield {"second": True}
        return "final"

    async def scenario():
        async def cancelled():
            raise asyncio.CancelledError()
        with pytest.raises(asyncio.CancelledError), turn(db, "1"):
            await tool_hook("cancelled", cancelled, {})
        with turn(db, "2") as context:
            assert list(tool_hook("chunks", chunks, {})) == ["first", {"second": True}]
        full = TraceStore(db).detail(context.turn_id)
        assert next(e for e in full["events"] if e["kind"] == "tool_end")["payload"]["result"] == {
            "chunks": ["first", {"second": True}], "return": "final"}

    asyncio.run(scenario())
    summary = TraceStore(db).listing({"1"})["turns"][0]
    assert summary["status"] == "cancelled"
    assert summary["tools"][0]["status"] == "cancelled"


@pytest.mark.parametrize("async_mode", [False, True])
def test_real_sdk_shell_and_file_toolkits_keep_arguments_and_results(tmp_path, async_mode):
    import sys

    from agno.agent import Agent
    from agno.agent._tools import parse_tools
    from agno.tools.file import FileTools
    from agno.tools.shell import ShellTools

    shell = ShellTools(base_dir=tmp_path)
    files = FileTools(base_dir=tmp_path)
    # SDK 执行的是已处理的副本；原工具集的 schema 仍可能为空。
    agent = Agent(tools=[shell, files], tool_hooks=[tool_hook])
    functions = {fn.name: fn for fn in parse_tools(agent, agent.tools, SimpleNamespace(), async_mode=async_mode)}
    (tmp_path / "sample.txt").write_text("file-output", encoding="utf-8")
    scenarios = [
        ("run_shell_command", {"args": [sys.executable, "-c", "print('shell-output')"], "tail": 3}, "shell-output"),
        ("read_file", {"file_name": "sample.txt"}, "file-output"),
    ]
    db = StateDB(tmp_path / "trace.db")
    for name, arguments, expected in scenarios:
        call = FunctionCall(function=functions[name], arguments=arguments)

        async def execute(current_call=call):
            return await current_call.aexecute()

        with turn(db, "1") as context:
            execution = asyncio.run(execute()) if async_mode else call.execute()
            assert execution.status == "success"
        detail = TraceStore(db).detail(context.turn_id)
        start = next(e for e in detail["events"] if e["kind"] == "tool_start")
        end = next(e for e in detail["events"] if e["kind"] == "tool_end")
        assert start["payload"]["arguments"] == arguments
        assert start["payload"]["method"].endswith(("ShellTools.run_shell_command", "FileTools.read_file"))
        assert expected in end["payload"]["result"]


def test_async_only_toolkits_and_raw_callables_have_real_method_names(tmp_path):
    from agno.agent import Agent
    from agno.agent._tools import parse_tools
    from agno.tools import Toolkit

    class AsyncTools(Toolkit):
        def __init__(self):
            super().__init__(name="async_only", async_tools=[(self.lookup, "lookup")])

        async def lookup(self, query: str) -> str:
            return "async:" + query

    def plain(query: str) -> str:
        return "sync:" + query

    agent = Agent(tools=[AsyncTools(), plain], tool_hooks=[tool_hook])
    functions = parse_tools(agent, agent.tools, SimpleNamespace(), async_mode=True)
    db = StateDB(tmp_path / "trace.db")

    async def scenario():
        for fn in functions:
            with turn(db, "1") as context:
                call = FunctionCall(function=fn, arguments={"query": "probe"})
                result = await call.aexecute()
                assert result.status == "success"
            events = TraceStore(db).detail(context.turn_id)["events"]
            start = next(e for e in events if e["kind"] == "tool_start")
            end = next(e for e in events if e["kind"] == "tool_end")
            assert start["payload"]["arguments"] == {"query": "probe"}
            assert start["payload"]["method"].endswith(".lookup" if fn.name == "lookup" else ".plain")
            assert end["payload"]["result"] == call.result

    asyncio.run(scenario())


def test_async_generator_errors_keep_partial_output_and_empty_errors_have_a_type(tmp_path):
    db = StateDB(tmp_path / "trace.db")

    async def broken_stream():
        yield "partial"
        raise RuntimeError()

    async def scenario():
        with turn(db, "1") as context:
            with pytest.raises(RuntimeError):
                async for _ in tool_hook("stream", broken_stream, {}):
                    pass
        return context.turn_id

    events = TraceStore(db).detail(asyncio.run(scenario()))["events"]
    error = next(e for e in events if e["kind"] == "tool_error")
    assert error["payload"]["result"] == ["partial"]
    assert error["payload"]["error"] == "RuntimeError"
