"""用户与工作区浏览器回归专用，所有文件和账号均为临时模拟数据。"""

# ruff: noqa: E402
import json
import os
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root), str(root / "tests")]
import uvicorn
from test_web_panel import make_panel

with tempfile.TemporaryDirectory(prefix="naiwa-users-") as directory:
    base = Path(directory)
    panel, bridge = make_panel(
        base,
        web_local_no_token=True,
        _config_path=str(base / "config.json"),
        private_full_access_qq=["10001"],
        private_sandbox_qq=[],
        private_chat_only_qq=[],
        private_receive_only_qq=[],
        private_default_qq=[],
        private_default_permission="sandbox",
        private_workspaces_dir=str(base / "workspaces"),
    )
    bridge.self_id = "99999"
    (base / "config.json").write_text(json.dumps(bridge.cfg))
    bridge.state_db._execute(
        "INSERT INTO private_contact_cache(bot_id,contacts,updated_at) VALUES (?,?,0)",
        (
            "99999",
            json.dumps(
                [
                    {"qq": "10001", "nickname": "管理员", "remark": ""},
                    {
                        "qq": "20002",
                        "nickname": "<script>window.pwned=true</script>小明",
                        "remark": "好友备注",
                    },
                    {"qq": "30003", "nickname": "小红", "remark": ""},
                ]
            ),
        ),
    )
    for qq in ("20002", "30003"):
        workspace = base / "workspaces" / qq
        workspace.mkdir(parents=True)
        (workspace / "result.txt").write_text("synthetic artifact")
        (workspace / ".hidden").write_text("hidden artifact")

    @panel.app.get("/test/users/state")
    def state():
        return {
            "sandbox": bridge.cfg.get("private_sandbox_qq", []),
            "chat": bridge.cfg.get("private_chat_only_qq", []),
            "default": bridge.cfg.get("private_default_qq", []),
            "trusted": bridge.cfg["full_access_qq"],
            "target_exists": (base / "workspaces" / "20002").exists(),
            "target_files": len(list((base / "workspaces" / "20002").iterdir()))
            if (base / "workspaces" / "20002").is_dir()
            else 0,
            "other_files": len(list((base / "workspaces" / "30003").iterdir())),
        }

    uvicorn.run(
        panel.app,
        host="127.0.0.1",
        port=int(os.environ.get("USERS_TEST_PORT", "19090")),
        log_level="warning",
    )
