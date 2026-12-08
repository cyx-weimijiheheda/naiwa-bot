import asyncio
import json
from dataclasses import dataclass, field
from types import SimpleNamespace

from agno.db.schemas.memory import UserMemory
from agno.db.sqlite import SqliteDb
from agno.models.base import Model
from agno.models.message import Message
from agno.models.response import ModelResponse
from agno.run.agent import RunOutput
from agno.run.base import RunStatus
from agno.session.agent import AgentSession

from agent_client import AgentClient
from session_identity import bind_session
from sessions import SessionStore


@dataclass
class CaptureModel(Model):
    id: str = "local-capture"
    provider: str = "test"
    seen: list = field(default_factory=list)

    def invoke(self, *args, **kwargs):
        raise AssertionError("No external provider calls")

    async def ainvoke(self, *args, **kwargs):
        raise AssertionError("No external provider calls")

    def invoke_stream(self, *args, **kwargs):
        raise AssertionError("No external provider calls")

    async def ainvoke_stream(self, *args, **kwargs):
        raise AssertionError("No external provider calls")

    def _parse_provider_response(self, response, **kwargs):
        return response

    def _parse_provider_response_delta(self, response, **kwargs):
        return response

    async def aresponse(self, messages, **kwargs):
        self.seen.append("\n".join(str(message.content) for message in messages))
        return ModelResponse(content="local reply")


def test_real_sdk_history_and_memories_are_bound_to_qq_even_when_foreign_thread_is_supplied(
    tmp_path, monkeypatch
):
    cfg = {
        "api_key": "test",
        "model": "test",
        "memory_db": str(tmp_path / "model.db"),
        "state_db_file": str(tmp_path / "state.db"),
        "tools_enabled": False,
        "memory_enabled": True,
        "memory_auto_update": False,
        "memory_in_chat": True,
        "full_access_qq": ["10001"],
        "private_full_access_qq": ["10001", "20002"],
    }
    client = AgentClient(cfg)
    monkeypatch.setattr(client, "_make_model", lambda *args, **kwargs: CaptureModel())
    for owner, content in [
        ("10001", "ONLY_A_MEMORY"),
        ("20002", "ONLY_B_MEMORY"),
        (None, "LEGACY_SHARED_MEMORY"),
    ]:
        client.db.upsert_user_memory(UserMemory(memory=content, user_id=owner))

    async def scenario():
        _, a_thread = await client.run("ONLY_A_HISTORY", user_id="10001")
        _, b_thread = await client.run("ONLY_B_HISTORY", thread_id=a_thread, user_id="20002")
        assert b_thread != a_thread
        await client.run("A_SECOND_TURN", thread_id=a_thread, user_id="10001")
        await client.close()
        return a_thread, b_thread

    a_thread, b_thread = asyncio.run(scenario())
    agents = {agent.user_id: agent for agent in client._agents.values()}
    a_prompt = agents["10001"].model.seen[-1]
    b_prompt = agents["20002"].model.seen[-1]
    assert "ONLY_A_HISTORY" in a_prompt and "ONLY_A_MEMORY" in a_prompt
    assert "ONLY_B_HISTORY" in b_prompt and "ONLY_B_MEMORY" in b_prompt
    assert "ONLY_A_HISTORY" not in b_prompt and "ONLY_A_MEMORY" not in b_prompt
    assert "ONLY_B_HISTORY" not in a_prompt and "ONLY_B_MEMORY" not in a_prompt
    assert "LEGACY_SHARED_MEMORY" not in a_prompt + b_prompt
    assert client.db.get_session(a_thread).user_id == "10001"
    assert client.db.get_session(b_thread).user_id == "20002"


def test_legacy_history_is_preserved_only_when_local_mapping_has_one_owner(tmp_path):
    db = SqliteDb(db_file=str(tmp_path / "model.db"))
    db.upsert_session(
        AgentSession(
            session_id="old",
            session_data={"keep": "metadata"},
            runs=[
                RunOutput(
                    run_id="r1",
                    session_id="old",
                    content="saved reply",
                    messages=[Message(role="user", content="OLD_PRIVATE")],
                )
            ],
        )
    )
    db.upsert_run(
        RunOutput(
            run_id="r1",
            agent_id="local-test",
            session_id="old",
            content="saved reply",
            status=RunStatus.completed,
            messages=[Message(role="user", content="OLD_PRIVATE")],
        ),
        session_id="old",
    )
    store = SessionStore(tmp_path / "sessions.json")
    store.set_persona_thread("10001", "old")
    cfg = {"sessions_file": str(store.path)}
    assert bind_session(db, cfg, "old", "10001") == "old"
    record = db.get_session("old", user_id="10001")
    assert record.session_data["keep"] == "metadata" and record.runs[0].content == "saved reply"
    assert record.runs[0].messages[0].content == "OLD_PRIVATE"
    assert bind_session(db, cfg, "old", "20002") != "old"
    assert db.get_session("old").user_id == "10001"


def test_unattributed_or_conflicting_legacy_history_is_never_claimed_or_deleted(tmp_path):
    db = SqliteDb(db_file=str(tmp_path / "model.db"))
    cfg = {"sessions_file": str(tmp_path / "sessions.json")}
    for thread, references in [
        ("unmapped", {}),
        (
            "conflict",
            {"10001": {"thread_id": "conflict"}, "20002": {"persona_thread_id": "conflict"}},
        ),
    ]:
        db.upsert_session(AgentSession(session_id=thread, session_data={"private": "KEEP"}))
        (tmp_path / "sessions.json").write_text(json.dumps(references))
        assert bind_session(db, cfg, thread, "20002") != thread
        assert db.get_session(thread).user_id is None
        assert db.get_session(thread).session_data["private"] == "KEEP"


def test_streaming_sdk_call_also_passes_explicit_identity(tmp_path):
    client = AgentClient({"api_key": "test", "model": "test", "memory_db": str(tmp_path / "db")})
    captured = {}

    class StreamAgent:
        user_id = "10001"

        async def arun(self, prompt, **kwargs):
            captured.update(kwargs)
            yield RunOutput(content="reply", session_id="stream")

    asyncio.run(client._arun_streaming(StreamAgent(), "hello", "stream", None))
    assert captured["user_id"] == "10001"


def test_work_thread_guard_resets_the_correct_field(tmp_path):
    from handlers import _ensure_thread_owner

    store = SessionStore(tmp_path / "sessions.json")
    store.set_thread("10001", "work-A")
    store.set_thread("20002", "work-A")
    store.set_persona_thread("20002", "persona-B")
    bridge = SimpleNamespace(store=store)
    assert _ensure_thread_owner(bridge, "20002", "thread_id") is None
    assert store.get_thread("20002") == ""
    assert store.get_persona_thread("20002") == "persona-B"


def test_other_account_cannot_capture_or_resume_someones_task_stage(tmp_path):
    import bridge_io
    from task_stage import resume_task_stage

    pending = tmp_path / "pending.json"
    data = {
        "kind": "task_stage",
        "status": "waiting",
        "user_id": "10001",
        "thread_id": "A",
        "original_prompt": "PRIVATE_TASK",
    }
    pending.write_text(json.dumps(data))
    store = SessionStore(tmp_path / "sessions.json")
    bridge = SimpleNamespace(pending_path=pending, store=store, _user_lock=lambda _: asyncio.Lock())
    assert bridge_io.capture_pending_reply(bridge, "20002", "继续") is None
    assert json.loads(pending.read_text())["status"] == "waiting"
    captured = bridge_io.capture_pending_reply(bridge, "10001", "继续")
    assert captured["reply_user_id"] == "10001"
    asyncio.run(resume_task_stage(bridge, "20002"))  # 无发送/模型方法，误入会直接报错。
    assert pending.exists()
