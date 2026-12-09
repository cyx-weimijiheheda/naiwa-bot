"""私聊上下文隔离：不同 QQ 号不能互相串上下文。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from targets import group_key, private_key


def test_private_and_group_keys_do_not_collide():
    """QQ 号与群号数值可能相同，加前缀后必须是两个键。"""
    assert private_key("10001") != group_key("10001")
    assert private_key("10001") == "10001"
    assert group_key("10001") == "g:10001"


def test_session_store_keeps_threads_apart(tmp_path):
    """两个 QQ 号各自持有独立线程。"""
    from sessions import SessionStore

    store = SessionStore(tmp_path / "sessions.json")
    store.set_persona_thread("3197142392", "session-A")
    store.set_persona_thread("3997107559", "session-B")

    assert store.get_persona_thread("3197142392") == "session-A"
    assert store.get_persona_thread("3997107559") == "session-B"
    assert store.thread_owner("session-A") == "3197142392"
    assert store.thread_owner("session-B") == "3997107559"


def test_shared_thread_is_reset_not_leaked(tmp_path):
    """线程被两个会话键共用时，后来的那个要被重置，避免读到别人的上下文。"""
    from handlers import _ensure_thread_owner
    from sessions import SessionStore

    store = SessionStore(tmp_path / "sessions.json")
    store.set_persona_thread("3197142392", "session-A")
    # 模拟数据被改错：另一个用户也指向同一线程
    store.set_persona_thread("3997107559", "session-A")

    class Bridge:
        pass

    bridge = Bridge()
    bridge.store = store

    assert _ensure_thread_owner(bridge, "3197142392", "persona_thread_id") == "session-A"
    assert _ensure_thread_owner(bridge, "3997107559", "persona_thread_id") is None
    # 原主人不受影响
    assert store.get_persona_thread("3197142392") == "session-A"


def test_stable_conversation_reuses_session_across_work_and_persona(tmp_path):
    from types import SimpleNamespace

    from handlers import _current_conversation_thread, _save_conversation_thread
    from sessions import SessionStore
    store = SessionStore(tmp_path / "sessions.json")
    store.set_thread("10001", "old-work")
    store.set_persona_thread("10001", "chat")
    bridge = SimpleNamespace(cfg={"conversation_session_stable": True}, store=store)
    assert _current_conversation_thread(bridge, "10001", "thread_id") == "chat"
    _save_conversation_thread(bridge, "10001", "chat")
    assert store.get_thread("10001") == store.get_persona_thread("10001") == "chat"
    assert "old-work" in store.get_archived_persona_threads("10001")
    store.archive_persona_thread("10001")
    assert _current_conversation_thread(bridge, "10001") is None


def test_stable_sessions_do_not_automatically_rotate(tmp_path):
    import asyncio
    from types import SimpleNamespace

    from bridge import Bridge
    bridge = SimpleNamespace(cfg={"conversation_session_stable": True})
    asyncio.run(Bridge._maybe_rotate_persona(bridge, "10001"))


def test_group_speaker_records_preserve_multiline_authorship_and_quotes():
    import json
    from types import SimpleNamespace

    from group_control import GROUP_SPEAKER_RULES, group_message_context
    rows = [{"sender_qq": "10001", "nickname": "同名", "text": "我说的\n不是乙的话", "references": ["乙：引用"]},
            {"sender_qq": "20002", "nickname": "同名", "text": "我的意思不一样"}]
    prompt = group_message_context(SimpleNamespace(group_messages=rows))
    assert json.loads(prompt[prompt.index("["):prompt.rindex("]")+1]) == rows
    assert "不把所有人的话归给最后一个" in GROUP_SPEAKER_RULES


def test_background_task_keeps_conversation_session(tmp_path, monkeypatch):
    import asyncio

    from test_web_panel import make_panel
    _, bridge = make_panel(tmp_path, conversation_session_stable=True)
    bridge.store.set_conversation_thread("10001", "current")
    bridge.task_manager.submit("10001", "work")
    async def run(b, prompt, thread, policy, **kwargs):
        assert thread == "current" and b.user_locks["10001"].locked()
        return "done", thread
    async def send(*args):
        pass
    monkeypatch.setattr("task_manager.run_with_policy", run)
    bridge._send_private = send
    assert asyncio.run(bridge.task_manager.process_next())
    assert bridge.store.get_thread("10001") == bridge.store.get_persona_thread("10001") == "current"
