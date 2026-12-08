import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_web_panel import authed, make_panel

from bridge import Bridge
from private_access import PRIVATE_LISTS, private_permission


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / "config.json"
    panel, bridge = make_panel(
        tmp_path,
        _config_path=str(path),
        private_full_access_qq=["10001"],
        private_sandbox_qq=[],
        private_chat_only_qq=[],
        private_receive_only_qq=[],
        private_default_qq=[],
        private_default_permission="sandbox",
        private_workspaces_dir=str(tmp_path / "workspaces"),
    )
    bridge.self_id = "99999"
    bridge.agent = SimpleNamespace(_agents={"old": object()})
    path.write_text(json.dumps({**bridge.cfg, "api_key": "preserve-me"}))
    bridge.state_db._execute(
        "INSERT INTO private_contact_cache(bot_id,contacts,updated_at) VALUES (?,?,0)",
        (
            "99999",
            json.dumps(
                [
                    {"qq": "10001", "nickname": "管理员", "remark": ""},
                    {"qq": "20002", "nickname": "小明<script>bad()</script>", "remark": "熟人"},
                    {"qq": "30003", "nickname": "小红", "remark": ""},
                ]
            ),
        ),
    )
    return panel, bridge, TestClient(panel.app), tmp_path


def save(client, qq="20002", permission="sandbox", **extra):
    return client.post(
        "/api/users", headers=authed(None), json={"qq": qq, "permission": permission, **extra}
    )


def action(client, route, qq="20002", confirm=None):
    return client.post(
        "/api/users/" + route,
        headers=authed(None),
        json={"qq": qq, "confirm_qq": qq if confirm is None else confirm},
    )


def users(client):
    return {
        row["qq"]: row for row in client.get("/api/users", headers=authed(None)).json()["users"]
    }


def test_all_user_management_endpoints_require_admin_auth(setup):
    _, _, client, _ = setup
    assert client.get("/api/users").status_code == 401
    for route, body in [
        ("/api/users", {"qq": "20002"}),
        ("/api/users/delete", {"qq": "20002", "confirm_qq": "20002"}),
        ("/api/users/workspace/clear", {"qq": "20002", "confirm_qq": "20002"}),
    ]:
        assert client.post(route, json=body).status_code == 401


def test_friends_are_visible_without_automatically_becoming_authorized(setup):
    _, bridge, client, _ = setup
    listing = users(client)
    assert listing["20002"]["friend"] and listing["20002"]["override"] == "unlisted"
    assert listing["20002"]["permission_label"] == "未授权（静默）"
    assert private_permission(bridge.cfg, "20002") == "deny"
    assert "99999" not in listing
    asyncio.run(Bridge._handle_private_event(bridge, {"user_id": "20002"}))
    assert not bridge.buffers


def test_add_and_change_role_persists_mutually_exclusive_lists_and_hot_reloads(setup):
    panel, bridge, client, tmp_path = setup
    expected = {
        "sandbox": "sandbox",
        "full": "full",
        "chat": "chat",
        "deny": "deny",
        "inherit": "sandbox",
        "unlisted": "deny",
    }
    for role, effective in expected.items():
        assert save(client, permission=role, note="管理备注").status_code == 200
        assert private_permission(bridge.cfg, "20002") == effective
        disk = json.loads((tmp_path / "config.json").read_text())
        assert disk["api_key"] == "preserve-me"
        for key in PRIVATE_LISTS.values():
            assert ("20002" in disk.get(key, [])) == (key == PRIVATE_LISTS.get(role))
        assert users(client)["20002"]["note"] == "管理备注"
    assert bridge.cfg["full_access_qq"] == ["10001"]
    assert not bridge.agent._agents
    assert len(panel.users.db._query("SELECT * FROM managed_users WHERE qq='20002'")) == 1
    assert not (tmp_path / "workspaces").exists()  # 查名单/授权不会创建空工作区。


def test_settings_cannot_bypass_list_validation_and_env_owned_roles(setup, monkeypatch):
    _, bridge, client, tmp_path = setup
    before = (tmp_path / "config.json").read_bytes()
    result = client.post(
        "/api/settings",
        headers=authed(None),
        json={
            "values": {
                "private_sandbox_qq": ["20002"],
                "private_chat_only_qq": ["20002"],
            }
        },
    )
    assert result.status_code == 400
    assert (tmp_path / "config.json").read_bytes() == before
    monkeypatch.setenv("QQBOT_PRIVATE_SANDBOX_QQ", '["30003"]')
    assert save(client).status_code == 400
    assert private_permission(bridge.cfg, "20002") == "deny"
    assert not bridge.state_db._query("SELECT * FROM managed_users")


def test_failed_config_write_does_not_grant_permission_or_create_user(setup, monkeypatch):
    panel, bridge, client, _ = setup

    def fail(*args):
        raise OSError("disk failure")

    monkeypatch.setattr(panel, "_write_json_atomic", fail)
    assert save(client).status_code == 500
    assert private_permission(bridge.cfg, "20002") == "deny"
    assert not bridge.state_db._query("SELECT * FROM managed_users")


def populate(tmp_path, qq="20002"):
    root = tmp_path / "workspaces" / qq
    (root / "nested").mkdir(parents=True)
    (root / "nested" / "result.txt").write_text("artifact")
    (root / ".hidden").write_text("hidden")
    return root


def test_targeted_clear_removes_nested_hidden_files_and_symlinks_without_touching_other_users(
    setup,
):
    _, bridge, client, tmp_path = setup
    save(client)
    root = populate(tmp_path)
    other = populate(tmp_path, "30003")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("host data")
    (root / "external-link").symlink_to(outside, target_is_directory=True)
    bridge.state_db.add_todo("20002", "保留待办")
    stats = users(client)["20002"]["workspace"]
    assert stats["files"] == 3 and stats["exists"]
    assert action(client, "workspace/clear", confirm="30003").status_code == 400
    assert action(client, "workspace/clear").status_code == 200
    assert root.is_dir() and list(root.iterdir()) == []
    assert (other / "nested" / "result.txt").exists()
    assert (outside / "keep").read_text() == "host data"
    assert bridge.state_db.list_todos("20002")
    assert private_permission(bridge.cfg, "20002") == "sandbox"


def test_delete_revokes_all_permissions_removes_directory_and_stays_deleted_until_readded(setup):
    _, bridge, client, tmp_path = setup
    assert save(client, group_trusted=True).status_code == 200
    bridge.cfg["group_full_access_qq"] = ["10001", "20002"]
    root = populate(tmp_path)
    assert action(client, "delete").status_code == 200
    assert not root.exists() and "20002" not in users(client)  # 好友名单刷新不会把删除项加回来。
    assert private_permission(bridge.cfg, "20002") == "deny"
    assert all(
        "20002" not in bridge.cfg.get(key, [])
        for key in [*PRIVATE_LISTS.values(), "full_access_qq", "group_full_access_qq"]
    )
    asyncio.run(Bridge._handle_private_event(bridge, {"user_id": "20002"}))
    assert action(client, "delete").status_code == 404
    assert save(client, permission="chat").status_code == 200
    assert users(client)["20002"]["permission"] == "chat" and not root.exists()


@pytest.mark.parametrize("busy", ["queued", "running", "buffer", "lock"])
def test_busy_or_queued_user_cannot_be_cleared_deleted_or_reconfigured(setup, busy):
    _, bridge, client, tmp_path = setup
    save(client)
    root = populate(tmp_path)
    if busy in {"queued", "running"}:
        bridge.state_db.add_task("20002", "task", "work", status=busy)
    elif busy == "buffer":
        bridge.buffers["20002"] = object()
    else:
        bridge.user_locks = {"20002": asyncio.Lock()}
        asyncio.run(bridge.user_locks["20002"].acquire())
    assert action(client, "workspace/clear").status_code == 409
    assert action(client, "delete").status_code == 409
    assert save(client, permission="full").status_code == 409
    assert (root / ".hidden").exists()
    assert private_permission(bridge.cfg, "20002") == "sandbox"
    assert save(client, qq="30003", permission="chat").status_code == 200


def test_symlinked_user_workspace_and_root_are_refused(setup):
    _, bridge, client, tmp_path = setup
    save(client)
    outside = tmp_path / "host"
    outside.mkdir()
    (outside / "keep").write_text("safe")
    root = tmp_path / "workspaces"
    root.mkdir()
    (root / "20002").symlink_to(outside, target_is_directory=True)
    assert action(client, "workspace/clear").status_code == 409
    assert action(client, "delete").status_code == 409
    assert private_permission(bridge.cfg, "20002") == "sandbox"
    (root / "20002").unlink()
    root.rmdir()
    root.symlink_to(outside, target_is_directory=True)
    assert action(client, "workspace/clear").status_code == 409
    assert (outside / "keep").read_text() == "safe"


def test_delete_failure_keeps_record_visible_with_revoked_permissions_for_retry(setup, monkeypatch):
    panel, bridge, client, tmp_path = setup
    save(client)
    root = populate(tmp_path)
    original = panel.users.clear_workspace

    def fail(*args, **kwargs):
        raise OSError("read only")

    monkeypatch.setattr(panel.users, "clear_workspace", fail)
    assert action(client, "delete").status_code == 409
    assert "20002" in users(client) and root.exists()
    assert private_permission(bridge.cfg, "20002") == "deny"
    monkeypatch.setattr(panel.users, "clear_workspace", original)
    assert action(client, "delete").status_code == 200
    assert "20002" not in users(client) and not root.exists()


def test_invalid_ids_unknown_users_and_last_group_admin_are_not_deleted(setup):
    _, _, client, _ = setup
    assert save(client, qq="../20002").status_code == 422
    assert save(client, qq="99999").status_code == 400
    assert action(client, "workspace/clear", qq="80008").status_code == 404
    assert action(client, "delete", qq="10001").status_code == 400
    assert "10001" in users(client)


def test_workspace_maintenance_blocks_new_and_cached_access_until_operation_finishes(setup):
    from private_access import PrivateWorkspace

    panel, bridge, client, _ = setup
    save(client)
    workspace = PrivateWorkspace(bridge.cfg, "20002")
    (workspace.root / "file.txt").write_text("keep")

    async def scenario():
        async with panel.users.idle("20002"):
            with pytest.raises(PermissionError, match="管理维护"):
                PrivateWorkspace(bridge.cfg, "20002")
            with pytest.raises(PermissionError, match="管理维护"):
                workspace.read_export("file.txt")
            with pytest.raises(PermissionError, match="管理维护"):
                await workspace.run(["true"])
        assert "_workspace_maintenance" not in bridge.cfg
        assert workspace.read_export("file.txt") == b"keep"

    asyncio.run(scenario())


def test_editing_note_does_not_reorder_primary_trusted_or_full_access_accounts(setup):
    _, bridge, client, _ = setup
    save(client, permission="full", group_trusted=True)
    assert (
        save(client, qq="10001", permission="full", group_trusted=True, note="新备注").status_code
        == 200
    )
    assert bridge.cfg["full_access_qq"] == ["10001", "20002"]
    assert bridge.cfg["private_full_access_qq"] == ["10001", "20002"]
