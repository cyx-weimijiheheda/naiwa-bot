import asyncio
import json

from fastapi.testclient import TestClient
from test_web_panel import authed, make_panel

from peer_directory import remember_name


def test_context_names_are_presentation_only_and_same_nickname_keeps_separate_keys(tmp_path):
    panel, bridge = make_panel(tmp_path)
    bridge.store.set_persona_thread("20002", "A")
    bridge.store.set_persona_thread("30003", "B")
    bridge.state_db._execute(
        "INSERT INTO private_contact_cache(bot_id,contacts,updated_at) VALUES (?,?,1)",
        (
            bridge.self_id,
            json.dumps(
                [{"qq": qq, "nickname": "同名用户", "remark": ""} for qq in ["20002", "30003"]]
            ),
        ),
    )
    bridge.state_db.add_group_context_message("40004", "1", "20002", "昵称", "正文")
    remember_name(bridge.state_db, bridge.self_id, "group", "40004", "奶蛙测试群<script>")
    client = TestClient(panel.app)
    data = client.get("/api/contexts", headers=authed(None)).json()
    private = {item["key"]: item for item in data["private"]}
    assert private["20002"]["label"] == private["30003"]["label"] == "同名用户"
    assert private["20002"]["thread_id"] == "A" and private["30003"]["thread_id"] == "B"
    assert data["groups"][0]["label"] == "奶蛙测试群<script>"
    assert data["groups"][0]["group_id"] == "40004"
    scopes = client.get("/api/scopes", headers=authed(None)).json()["scopes"]
    assert {row["label"] for row in scopes if row["key"] in private} == {
        "同名用户（20002）",
        "同名用户（30003）",
    }
    assert not bridge.cfg.get("private_sandbox_qq")  # 名称刷新不授权用户。
    users = {
        row["qq"]: row for row in client.get("/api/users", headers=authed(None)).json()["users"]
    }
    assert users["20002"]["nickname"] == users["30003"]["nickname"] == "同名用户"


def test_peer_names_are_account_scoped_and_event_nickname_can_update_cached_contact(tmp_path):
    panel, bridge = make_panel(tmp_path)
    bridge.state_db._execute(
        "INSERT INTO private_contact_cache(bot_id,contacts,updated_at) VALUES (?,?,0)",
        (
            bridge.self_id,
            json.dumps([{"qq": "20002", "nickname": "旧名", "remark": ""}]),
        ),
    )
    remember_name(bridge.state_db, bridge.self_id, "private", "20002", "新名")
    remember_name(bridge.state_db, bridge.self_id, "group", "40004", "旧账号群名")
    assert panel.names.maps()[0]["20002"] == "新名"
    bridge.self_id = "99999"
    assert panel.names.maps() == ({}, {})


def test_name_refresh_is_cached_and_connection_failure_preserves_previous_names(tmp_path):
    panel, bridge = make_panel(tmp_path)
    bridge.ws = object()
    calls = []

    async def action(name, params, timeout):
        calls.append(name)
        return [{"group_id": 40004, "group_name": "来自 QQ 的群名"}]

    bridge._call_action = action
    asyncio.run(panel.names.refresh())
    asyncio.run(panel.names.refresh())
    assert calls == ["get_group_list"]
    assert panel.names.maps()[1]["40004"] == "来自 QQ 的群名"

    async def unavailable(*args, **kwargs):
        raise ConnectionError("offline")

    bridge._call_action = unavailable
    asyncio.run(panel.names.refresh(force=True))
    assert panel.names.maps()[1]["40004"] == "来自 QQ 的群名"


def test_unknown_names_fall_back_to_identifiers_without_network_or_fake_labels(tmp_path):
    panel, bridge = make_panel(tmp_path)
    bridge.store.set_persona_thread("20002", "A")
    bridge.state_db.add_group_context_message("40004", "1", "20002", "昵称", "正文")
    data = panel._context_entries()
    assert data["private"][0]["label"] == "QQ 20002"
    assert data["groups"][0]["label"] == "群 40004"
