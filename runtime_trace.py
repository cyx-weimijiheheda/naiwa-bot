"""跨异步工具、桥接和发送阶段的同轮关联，不依赖日志文本猜测调用。"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from trace_store import TraceStore


@dataclass
class TraceContext:
    store: TraceStore
    turn_id: str
    scope: str
    deliveries: int = 0
    delivery_problem: str = ""
    hook_failures: list = field(default_factory=list)
    sdk_failures: set = field(default_factory=set)
    methods: dict = field(default_factory=dict)


CURRENT: ContextVar[TraceContext | None] = ContextVar("runtime_trace", default=None)


def message_text(message: Any) -> str:
    if isinstance(message, str):
        return message
    if isinstance(message, list):
        return "".join(message_text(part) for part in message)
    if isinstance(message, dict):
        if message.get("type"):
            kind, data = message["type"], message.get("data", {})
            if kind == "text":
                return str(data.get("text", ""))
            if kind == "at":
                return "@" + str(data.get("qq", ""))
            if kind == "reply":
                return f"[引用 {data.get('id', '')}]"
            if kind == "node":
                return message_text(data.get("content", "")) + "\n"
            if kind == "image":
                from message_utils import image_hash_summary

                return "[图片 " + image_hash_summary(data) + "]"
            return f"[{kind}]"
        if message.get("name") or message.get("file"):
            return "[文件] " + str(message.get("name") or message.get("file"))
        if message.get("messages"):
            return message_text(message["messages"])
    return str(message)


def emit(kind: str, summary: str = "", payload=None, call_id: str = "") -> None:
    context = CURRENT.get()
    if context is None:
        return
    try:
        context.store.event(context.turn_id, kind, summary, payload, call_id)
        if kind == "delivery":
            if (payload or {}).get("status") in {"submitted", "confirmed"}:
                context.deliveries += 1
            else:
                context.delivery_problem = (payload or {}).get("status", "failed")
    except Exception:
        logging.getLogger(__name__).warning("运行轨迹写入失败", exc_info=True)


@contextmanager
def turn(db, scope: str, *, source: str = "conversation", turn_id: str = ""):
    if db is None or CURRENT.get() is not None:
        yield CURRENT.get()
        return
    try:
        store = TraceStore(db)
        context = TraceContext(store, turn_id or store.begin(scope, source), scope)
    except Exception:
        logging.getLogger(__name__).warning("初始化运行轨迹失败", exc_info=True)
        yield None
        return
    token = CURRENT.set(context)
    status = "not_sent"
    try:
        yield context
        status = "completed" if context.deliveries else context.delivery_problem or "not_sent"
    except BaseException as exc:
        status = "cancelled" if isinstance(exc, (asyncio.CancelledError, GeneratorExit)) else "failed"
        emit("error", "处理已取消" if status == "cancelled" else "处理失败", {"error": str(exc), "type": type(exc).__name__})
        raise
    finally:
        try:
            store.finish(context.turn_id, status)
        except Exception:
            logging.getLogger(__name__).warning("结束运行轨迹失败", exc_info=True)
        CURRENT.reset(token)


def delivery(scope: str, text: str, *, status: str, message=None, error: str = "", db=None) -> None:
    payload = {"role": "assistant", "name": "奶娃", "text": text, "status": status,
               "message": message, "error": error}
    if CURRENT.get() is not None and CURRENT.get().scope == scope:
        emit("delivery", "最终消息", payload)
    elif db is not None:
        # 后台通知没有用户输入，不能猜测关联到该会话最近一次模型请求。
        token = CURRENT.set(None)
        try:
            with turn(db, scope, source="outbound"):
                emit("delivery", "最终消息", payload)
        finally:
            CURRENT.reset(token)


def sdk_tool_failure(tool, error: str = "") -> None:
    """补记 SDK 在 middleware 之前拒绝的调用（未知工具、参数解析失败等）。"""
    context = CURRENT.get()
    if context is None or tool is None or not (error or getattr(tool, "tool_call_error", False)):
        return
    name = getattr(tool, "tool_name", None) or "未知工具"
    args = getattr(tool, "tool_args", None)
    result = getattr(tool, "result", None)
    wire_id = getattr(tool, "tool_call_id", None)
    key = wire_id or (name, repr(args), str(error or result))
    if key in context.sdk_failures:
        return
    context.sdk_failures.add(key)
    # 已进入 middleware 的失败有更准确的方法与耗时，不追加第二个调用卡片。
    for index, (hook_name, hook_args) in enumerate(context.hook_failures):
        if hook_name == name and hook_args == args:
            context.hook_failures.pop(index)
            return
    ident = uuid.uuid4().hex
    emit("tool_start", name, {"name": name, "method": None, "arguments": args,
                             "sdk_call_id": wire_id, "status": "running"}, ident)
    emit("tool_error", name, {"name": name, "status": "failed", "result": result,
                             "error": error or str(result or "SDK 拒绝执行工具"), "sdk_call_id": wire_id}, ident)


def tool_methods(tools) -> dict[str, str]:
    methods = {}
    if callable(tools):
        return methods  # 动态工厂由 SDK 解析后登记，不在记录器里执行工厂。
    for tool in tools:
        candidates = [tool]
        for attribute in ("functions", "async_functions"):
            functions = getattr(tool, attribute, {})
            if isinstance(functions, dict):
                candidates.extend(functions.values())
        for candidate in candidates:
            name = getattr(candidate, "name", None) or getattr(candidate, "__name__", None)
            entry = inspect.unwrap(getattr(candidate, "entrypoint", None) or candidate)
            qualified = getattr(entry, "__qualname__", None)
            if name and qualified:
                methods[name] = f"{getattr(entry, '__module__', '')}.{qualified}".strip(".")
    return methods


def register_tools(agent, tools) -> None:
    """记下当前轮次实际解析出的工具，包括 SDK 动态加入的记忆等工具。"""
    context = CURRENT.get()
    if context is not None:
        context.methods.update({(id(agent), name): method for name, method in tool_methods(tools).items()})


def tool_hook(name, function, args, agent=None):
    """同步/异步通用 middleware；保留真实返回类型和异常语义。"""
    if CURRENT.get() is None:
        return function(**args)
    context = CURRENT.get()
    method = context.methods.get((id(agent), name))
    if method is None:
        method = tool_methods(getattr(agent, "tools", []) or []).get(name)
    # SDK 传入的是本次模型调用参数，注入的 agent/run_context 已在其执行层剔除。
    # Toolkit 原对象的 schema 可能尚未生成，不能据它过滤真实参数。
    public_args = dict(args)
    ident, started = uuid.uuid4().hex, time.monotonic()
    emit("tool_start", name, {"name": name, "method": method, "arguments": public_args, "status": "running"}, ident)

    def finish(value=None, error=None):
        status = "completed" if error is None else "cancelled" if isinstance(error, (asyncio.CancelledError, GeneratorExit)) else "failed"
        if error is not None and CURRENT.get() is not None:
            CURRENT.get().hook_failures.append((name, public_args))
        emit("tool_end" if error is None else "tool_error", name,
             {"name": name, "method": method, "status": status, "duration_ms": round((time.monotonic() - started) * 1000, 1),
              "result": value, "error": (str(error) or type(error).__name__) if error is not None else ""}, ident)

    def watch(value):
        if inspect.isgenerator(value):
            def stream():
                chunks = []
                try:
                    while True:
                        try:
                            item = next(value)
                        except StopIteration as stop:
                            finish({"chunks": chunks, "return": stop.value})
                            return stop.value
                        chunks.append(item)
                        yield item
                except BaseException as exc:
                    finish(chunks, exc)
                    raise
                finally:
                    value.close()
            return stream()
        if inspect.isasyncgen(value):
            async def stream_async():
                chunks = []
                try:
                    async for item in value:
                        chunks.append(item)
                        yield item
                    finish(chunks)
                except BaseException as exc:
                    finish(chunks, exc)
                    raise
                finally:
                    await value.aclose()
            return stream_async()
        finish(value)
        return value

    try:
        result = function(**args)
    except BaseException as exc:
        finish(error=exc)
        raise
    if inspect.isawaitable(result):
        async def await_result():
            try:
                value = await result
            except BaseException as exc:
                finish(error=exc)
                raise
            return watch(value)
        return await_result()
    return watch(result)
