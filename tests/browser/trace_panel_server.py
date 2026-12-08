"""仅供浏览器回归的临时面板；不加载实际配置、不连接 QQ。"""

# ruff: noqa: E402

import os
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root), str(root / "tests")]
import uvicorn
from test_web_panel import make_panel

from runtime_trace import delivery, emit, turn
from trace_store import TraceStore

with tempfile.TemporaryDirectory(prefix="naiwa-trace-") as directory:
    panel, bridge = make_panel(Path(directory), web_local_no_token=True)
    Path(bridge.cfg["log_file"]).write_text(
        "2026-12-08 12:00:00,000 INFO bridge [send] 发送消息\n原始日志正文\n", encoding="utf-8"
    )
    store = TraceStore(bridge.state_db)
    for i in range(44):
        with turn(bridge.state_db, "g:123") as context:
            emit(
                "message",
                "用户消息",
                {
                    "name": "测试群友",
                    "user_id": "10001",
                    "role": "user",
                    "text": f"输入正文 {i} <script>bad()</script>",
                },
            )
            emit("buffer", "合并消息", {"message_ids": [i]})
            emit("model_start", "模型开始", {"model": "demo", "prompt": "完整提示词"})
            emit(
                "tool_start",
                "search_knowledge",
                {
                    "name": "search_knowledge",
                    "method": "knowledge.KnowledgeTools.search_knowledge",
                    "arguments": {"query": "希腊奶", "tags": ["梗", "动画"]},
                    "status": "running",
                },
                "c1",
            )
            emit(
                "tool_end",
                "search_knowledge",
                {
                    "name": "search_knowledge",
                    "status": "completed",
                    "result": "完整结果\n" + "测试资料 " * 300,
                    "duration_ms": 123.4,
                    "error": "",
                },
                "c1",
            )
            if i == 43:
                for ident, result, error in [
                    ("empty", "", ""),
                    ("false", False, ""),
                    ("zero", 0, ""),
                    ("partial", "部分输出", "执行失败"),
                ]:
                    emit(
                        "tool_start",
                        ident,
                        {
                            "name": ident,
                            "method": "demo." + ident,
                            "arguments": {},
                            "status": "running",
                        },
                        ident,
                    )
                    emit(
                        "tool_error" if error else "tool_end",
                        ident,
                        {
                            "name": ident,
                            "status": "failed" if error else "completed",
                            "result": result,
                            "error": error,
                        },
                        ident,
                    )
            emit("candidate", "模型候选", {"text": "这个候选不能出现在对话页"})
            delivery("g:123", f"最终发送正文 {i}", status="confirmed")
    last = context.turn_id

    @panel.app.post("/test/update")
    async def update():
        store.event(
            last,
            "tool_start",
            "pending",
            {"name": "pending", "method": "demo.pending", "arguments": {}, "status": "running"},
            "pending",
        )
        return {"ok": True}

    @panel.app.post("/test/finish")
    async def finish():
        store.event(
            last,
            "tool_end",
            "pending",
            {"name": "pending", "status": "completed", "result": "新结果", "duration_ms": 2000},
            "pending",
        )
        return {"ok": True}

    @panel.app.post("/test/failure")
    async def failure():
        ident = store.begin("g:123", source="background")
        store.event(
            ident,
            "error",
            "处理失败",
            {"type": "AgentError", "error": "模型处理失败：模型流式请求失败：chat_failed"},
        )
        store.finish(ident, "failed")
        return {"ok": True}

    uvicorn.run(
        panel.app,
        host="127.0.0.1",
        port=int(os.environ.get("TRACE_TEST_PORT", "19089")),
        log_level="warning",
    )
