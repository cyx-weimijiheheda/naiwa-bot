from fastapi.testclient import TestClient
from test_web_panel import authed, make_panel

from runtime_trace import delivery, emit, turn
from trace_store import TraceStore


def seed(bridge, scope="10001"):
    with turn(bridge.state_db, scope) as context:
        emit("message", "用户消息", {"user_id": "10001", "name": "用户", "text": "完整输入"})
        emit("tool_start", "search_knowledge", {"name": "search_knowledge", "method": "module.search_knowledge",
             "arguments": {"query": "不截断的参数"}, "status": "running"}, "call-1")
        emit("tool_end", "search_knowledge", {"name": "search_knowledge", "status": "completed", "result": "完整工具结果"}, "call-1")
        emit("candidate", "模型候选", {"text": "模型中间结果"})
        delivery(scope, "最终发送文本", status="submitted")
    return context.turn_id


def test_trace_api_auth_scopes_summary_and_full_detail(tmp_path):
    panel, bridge = make_panel(tmp_path)
    ident = seed(bridge, "g:123")
    client = TestClient(panel.app)
    assert client.get("/api/traces").status_code == 401
    assert client.get("/api/traces/" + ident).status_code == 401
    response = client.get("/api/traces?scope=g:123", headers=authed(None))
    assert response.status_code == 200
    data = response.json()
    assert len(data["turns"]) == 1
    assert data["turns"][0]["tools"][0]["name"] == "search_knowledge"
    for body in ("完整输入", "最终发送文本", "完整工具结果", "模型中间结果", "不截断的参数"):
        assert body not in response.text
    full = client.get("/api/traces/" + ident, headers=authed(None)).json()
    assert any(e["payload"].get("arguments") == {"query": "不截断的参数"} for e in full["events"])
    assert any(e["kind"] == "delivery" and e["payload"]["text"] == "最终发送文本" for e in full["events"])
    assert client.get("/api/traces?scope=unknown", headers=authed(None)).status_code == 403
    assert client.get("/api/traces/unknown", headers=authed(None)).status_code == 404


def test_trace_error_filter_search_incremental_and_clear(tmp_path):
    panel, bridge = make_panel(tmp_path)
    client = TestClient(panel.app)
    ident = seed(bridge)
    initial = client.get("/api/traces", headers=authed(None)).json()
    assert client.get("/api/traces?level=ERROR", headers=authed(None)).json()["turns"] == []
    TraceStore(bridge.state_db).event(ident, "tool_error", "失败调用", {"error": "测试错误", "name": "broken", "status": "failed"}, "call-2")
    errors = client.get("/api/traces?level=ERROR&q=测试错误", headers=authed(None)).json()
    assert errors["turns"][0]["turn_id"] == ident
    assert client.get(f"/api/traces?after={initial['cursor']}", headers=authed(None)).json()["turns"][0]["turn_id"] == ident
    assert client.post("/api/logs/clear", headers=authed(None)).status_code == 200
    cleared = client.get("/api/traces", headers=authed(None)).json()
    assert cleared["turns"] == []
    assert cleared["generation"] != initial["generation"]


def test_delete_private_context_also_deletes_its_trace(tmp_path):
    panel, bridge = make_panel(tmp_path, memory_db=str(tmp_path / "memory.db"))
    bridge.store.set_persona_thread("10001", "trace-test-thread")
    ident = seed(bridge)
    other = seed(bridge, "g:123")
    client = TestClient(panel.app)
    response = client.post("/api/contexts/delete", json={"key": "10001"}, headers=authed(None))
    assert response.status_code == 200
    assert TraceStore(bridge.state_db).detail(ident) is None
    assert TraceStore(bridge.state_db).detail(other) is not None


def test_retention_and_restart_close_interrupted_calls(tmp_path, monkeypatch):
    panel, bridge = make_panel(tmp_path)
    store = TraceStore(bridge.state_db)
    ident = store.begin("10001")
    store.event(ident, "tool_start", "pending", {"name": "pending", "status": "running"}, "pending")
    store.recover_interrupted()
    summary = store.listing({"10001"})["turns"][0]
    assert summary["status"] == "interrupted"
    assert summary["tools"][0]["status"] == "interrupted"
    before = store.generation()
    monkeypatch.setattr("trace_store.time.time", lambda: 2**40)
    store.prune()
    assert store.detail(ident) is None
    assert store.generation() != before
