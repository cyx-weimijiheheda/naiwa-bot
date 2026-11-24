import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reply_sender import send_reply


class FakeBridge:
    def __init__(self, cfg=None):
        self.cfg = cfg or {
            "persona_chat_max_chars": 40,
            "persona_chat_max_segments": 4,
            "persona_chat_delay_sec": 0,
            "chunk_limit": 3800,
            "chunk_delay_sec": 0,
            "forward_threshold": 5,
            "voice_max_per_reply": 1,
            "voice_fallback_text": "（语音合成失败）",
        }
        self.sent = []
        self.media_sent = []
        self.voice_sender = None

    async def _send_private(self, user_id, text):
        self.sent.append((user_id, text))

    async def _send_private_record(self, user_id, path):
        self.sent.append((user_id, path))

    async def _send_media_marker(self, user_id, marker):
        self.media_sent.append((user_id, marker))


def test_send_reply_sends_chunked_text(tmp_path):
    bridge = FakeBridge()
    asyncio.run(send_reply(bridge, "10001", "你好"))
    assert bridge.sent == [("10001", "你好")]


def test_send_reply_roleplay_splits(tmp_path):
    bridge = FakeBridge()
    asyncio.run(send_reply(bridge, "10001", "这是一段很长的话。" * 10, persona_mode=True))
    assert len(bridge.sent) > 1


def test_send_reply_handles_media_marker(tmp_path):
    bridge = FakeBridge()
    asyncio.run(send_reply(bridge, "10001", "看图\n[IMAGE:/tmp/a.png]"))
    assert bridge.media_sent[0][1]["kind"] == "image"


def test_send_reply_never_sends_topic_metadata():
    bridge = FakeBridge()
    asyncio.run(send_reply(bridge, "10001", "正文\n[TOPIC:event|热梗|真香]\n[META:internal] private"))
    assert bridge.sent == [("10001", "正文")]
    bridge.sent.clear()
    asyncio.run(send_reply(bridge, "10001", "[TOPIC:only metadata]"))
    assert bridge.sent == []


def test_quote_uses_one_atomic_message_and_only_first_chunk():
    from unittest.mock import AsyncMock
    bridge = FakeBridge()
    bridge._call_action = AsyncMock(return_value={"message_id": 99})
    asyncio.run(send_reply(bridge, "10001", "[REPLY:-12]\n第一句。---第二句。", persona_mode=True, allowed_reply_ids={"-12"}))
    params = bridge._call_action.call_args.args[1]
    assert params["message"] == [{"type": "reply", "data": {"id": "-12"}}, {"type": "text", "data": {"text": "第一句。"}}]
    assert bridge.sent == [("10001", "第二句。")]
    assert bridge._call_action.await_count == 1


def test_invalid_actions_are_hidden_and_quote_failure_falls_back():
    from unittest.mock import AsyncMock
    bridge = FakeBridge()
    bridge._call_action = AsyncMock(side_effect=RuntimeError("missing message"))
    asyncio.run(send_reply(bridge, "10001", "[REPLY:-12]\n正文\n[POKE:999]\n[TOPIC:x]", allowed_reply_ids={"-12"}, allowed_poke_users={"10001"}))
    assert bridge.sent == [("10001", "正文")]
    assert bridge._call_action.await_count == 1
    bridge.sent.clear()
    bridge._call_action.reset_mock()
    asyncio.run(send_reply(bridge, "10001", "[REPLY:999]正文[POKE:999]"))
    assert bridge.sent == [("10001", "正文")]
    bridge._call_action.assert_not_called()


def test_poke_only_reply_and_disabled_switch():
    from unittest.mock import AsyncMock
    bridge = FakeBridge()
    bridge._call_action = AsyncMock(return_value={})
    asyncio.run(send_reply(bridge, "10001", "[POKE:10001]", allowed_poke_users={"10001"}))
    assert bridge.sent == []
    bridge._call_action.assert_awaited_once()
    bridge.cfg["qq_poke_enabled"] = False
    bridge._call_action.reset_mock()
    asyncio.run(send_reply(bridge, "10001", "[POKE:10001]", allowed_poke_users={"10001"}))
    bridge._call_action.assert_not_called()
