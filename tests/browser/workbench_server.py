"""完整工作台浏览器回归：仅使用临时合成用户、群聊和模型记录。"""

# ruff: noqa: E402
import json
import os
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root), str(root / "tests")]
import uvicorn
from agno.db.sqlite import SqliteDb
from agno.models.message import Message
from agno.run.agent import RunOutput
from agno.run.base import RunStatus
from agno.session.agent import AgentSession
from test_web_panel import make_panel

from peer_directory import remember_name
from runtime_trace import delivery, emit, turn

with tempfile.TemporaryDirectory(prefix="naiwa-workbench-") as directory:
    base = Path(directory)
    panel, bridge = make_panel(
        base,
        web_local_no_token=True,
        _config_path=str(base / "config.json"),
        memory_db=str(base / "model.db"),
        private_full_access_qq=["10001"],
        private_sandbox_qq=["20002"],
        private_default_permission="sandbox",
        private_workspaces_dir=str(base / "workspaces"),
    )
    bridge.self_id = "99999"
    (base / "config.json").write_text(json.dumps(bridge.cfg))
    db = SqliteDb(db_file=bridge.cfg["memory_db"])
    for qq, name, marker in [
        ("10001", "甲的私聊", "A_PRIVATE"),
        ("20002", "乙的私聊", "B_PRIVATE"),
    ]:
        remember_name(bridge.state_db, bridge.self_id, "private", qq, name)
        bridge.store.set_persona_thread(qq, "session-" + qq)
        db.upsert_session(AgentSession(session_id="session-" + qq, user_id=qq))
        db.upsert_run(
            RunOutput(
                run_id="run-" + qq,
                session_id="session-" + qq,
                agent_id="synthetic",
                user_id=qq,
                status=RunStatus.completed,
                content=marker + " reply",
                messages=[
                    Message(role="user", content=marker),
                    Message(role="assistant", content=marker + " reply"),
                ],
            ),
            session_id="session-" + qq,
            user_id=qq,
        )
        bridge.state_db.add_todo(qq, marker + " TODO")
        bridge.state_db.create_reminder(qq, marker + " 提醒", "2099-01-01T08:00:00")
    done_id = bridge.state_db.add_todo("10001", "完成事项也保留清晰的操作按钮")
    bridge.state_db.complete_todo(done_id, user_id="10001")
    bridge.state_db.add_task("10001", "task", "正在运行的合成任务", status="running")
    bridge.state_db.add_task("20002", "task", "等待处理的合成任务", status="queued")
    remember_name(
        bridge.state_db,
        bridge.self_id,
        "group",
        "30003",
        "奶蛙测试群 <script>window.pwned=true</script>",
    )
    bridge.state_db.add_group_context_message("30003", "1", "10001", "甲", "群共享上下文")
    bridge.state_db.add_document(
        "demo.md",
        0,
        "奶蛙知识条目",
        "工作台回归资料",
        metadata={
            "id": "test:demo",
            "tags": ["测试", "奶蛙"],
            "body": "## 使用场景\n\n**合成资料**用于确认工作台卡片、标签和正文样式。\n\n- 来源说明\n- 关联内容",
        },
    )
    with turn(bridge.state_db, "10001"):
        emit(
            "message",
            "收到消息",
            {"role": "user", "name": "甲", "text": "合成消息，正文保持默认折叠"},
        )
        delivery("10001", "奶蛙回复，正文保持默认折叠", status="confirmed")
    uvicorn.run(
        panel.app,
        host="127.0.0.1",
        port=int(os.environ.get("WORKBENCH_TEST_PORT", "19091")),
        log_level="warning",
    )
