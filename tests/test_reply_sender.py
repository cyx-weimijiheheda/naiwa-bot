import asyncio
import sys
from pathlib import Path

import pytest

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
        self.sent_segments = []
        self.media_sent = []
        self.voice_sender = None

    async def _send_private(self, user_id, text):
        self.sent.append((user_id, text))

    async def _send_private_segments(self, user_id, segments):
        self.sent_segments.append((user_id, segments))

    async def _send_private_record(self, user_id, path):
        self.sent.append((user_id, path))

    async def _send_media_marker(self, user_id, marker):
        self.media_sent.append((user_id, marker))


def test_required_quote_overrides_model_quote_and_never_falls_back_to_plain_text():
    from unittest.mock import AsyncMock

    bridge = FakeBridge()
    bridge._call_action = AsyncMock(return_value={"message_id": 90})
    asyncio.run(send_reply(bridge, "g:20001", "[REPLY:22]简短回答。" + "内容" * 80,
                           required_reply_id="11", allowed_reply_ids={"11", "22"}, brief_chars=60, single_message=True))
    parts = bridge._call_action.call_args.args[1]["message"]
    assert parts[0]["data"]["id"] == "11"
    assert len(parts[1]["data"]["text"]) <= 60
    assert bridge.sent == []
    bridge.cfg["qq_reply_enabled"] = False
    bridge._call_action.reset_mock()
    asyncio.run(send_reply(bridge, "g:20001", "回答", required_reply_id="11", allowed_reply_ids={"11"}))
    bridge._call_action.assert_not_awaited()
    assert bridge.sent == []


@pytest.mark.parametrize("text,types", [
    ("[AT:20002] 你好。", ["at", "text"]),
    ("这件事，[AT:20002] 你怎么看？", ["text", "at", "text"]),
    ("看这里 [AT:20002]", ["text", "at"]),
])
def test_inline_at_position_is_preserved_in_one_message(text, types):
    bridge = FakeBridge()
    asyncio.run(send_reply(bridge, "g:20001", text, persona_mode=True, allowed_mention_users={"20002"}))
    assert bridge.sent == []
    assert len(bridge.sent_segments) == 1
    parts = bridge.sent_segments[0][1]
    assert [part["type"] for part in parts] == types
    assert next(part["data"]["qq"] for part in parts if part["type"] == "at") == "20002"


def test_directed_reply_does_not_use_persona_splits_or_forward(monkeypatch):
    async def unexpected_forward(*args, **kwargs):
        raise AssertionError("定向 @ 不能改为合并转发")

    monkeypatch.setattr("reply_sender.send_forward", unexpected_forward)
    bridge = FakeBridge()
    text = "前面。---[AT:20002]" + "讲清楚。" * 30
    asyncio.run(send_reply(bridge, "g:20001", text, persona_mode=True, allowed_mention_users={"20002"}))
    assert len(bridge.sent_segments) == 1
    assert bridge.sent == []
    assert "---" not in str(bridge.sent_segments)


def test_quoted_inline_at_is_atomic_and_does_not_resend_on_uncertain_receipt():
    from unittest.mock import AsyncMock

    for failure in (False, True):
        bridge = FakeBridge()
        bridge._call_action = AsyncMock(side_effect=TimeoutError() if failure else None, return_value={"message_id": 90})
        asyncio.run(send_reply(bridge, "g:20001", "[REPLY:-12]前[AT:20002]后", allowed_reply_ids={"-12"}, allowed_mention_users={"20002"}))
        assert bridge._call_action.await_count == 1
        parts = bridge._call_action.call_args.args[1]["message"]
        assert [part["type"] for part in parts] == ["reply", "text", "at", "text"]
        assert bridge.sent == []
        assert bridge.sent_segments == []


def test_at_only_output_is_not_sent_even_as_quote():
    bridge = FakeBridge()
    asyncio.run(send_reply(bridge, "g:20001", "[REPLY:-12][AT:20002]", allowed_reply_ids={"-12"}, allowed_mention_users={"20002"}))
    assert bridge.sent == []
    assert bridge.sent_segments == []


def test_inline_marker_cannot_escape_target_or_private_scope():
    bridge = FakeBridge()
    asyncio.run(send_reply(bridge, "g:20001", "正文[AT:20002][TO:99999][AT:all][AT:截断"))
    assert bridge.sent == [("g:20001", "正文")]
    assert bridge.sent_segments == []
    bridge.sent.clear()
    asyncio.run(send_reply(bridge, "10001", "[AT:20002]正文", allowed_mention_users={"20002"}))
    assert bridge.sent == [("10001", "正文")]
    assert bridge.sent_segments == []


def test_long_reply_never_sends_at_only_chunk():
    bridge = FakeBridge()
    bridge.cfg["chunk_limit"] = 15
    asyncio.run(send_reply(bridge, "g:20001", "[TO:20002]\n" + "内容" * 30, allowed_mention_users={"20002"}))
    assert bridge.sent_segments
    for _, parts in bridge.sent_segments:
        assert any(part["type"] == "text" and part["data"]["text"].strip() for part in parts)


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


def test_media_failure_is_logged_without_sending_an_error(caplog):
    bridge = FakeBridge()

    async def fail(*args):
        raise ConnectionError("Connection error.")

    bridge._send_media_marker = fail
    asyncio.run(send_reply(bridge, "10001", "[IMAGE:/tmp/test.png]"))
    assert bridge.sent == []
    assert "Connection error." in caplog.text


def test_voice_failure_does_not_send_fallback_error_text(caplog):
    from types import SimpleNamespace

    bridge = FakeBridge()

    async def fail(*args):
        return False

    bridge.voice_sender = SimpleNamespace(send_voice=fail)
    asyncio.run(send_reply(bridge, "10001", "[VOICE:测试]"))
    assert bridge.sent == []
    assert "语音合成或发送失败" in caplog.text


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


def test_invalid_actions_are_hidden_and_quote_failure_does_not_resend():
    from unittest.mock import AsyncMock
    bridge = FakeBridge()
    bridge._call_action = AsyncMock(side_effect=RuntimeError("missing message"))
    asyncio.run(send_reply(bridge, "10001", "[REPLY:-12]\n正文\n[POKE:999]\n[TOPIC:x]", allowed_reply_ids={"-12"}, allowed_poke_users={"10001"}))
    assert bridge.sent == []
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


def test_quote_delivered_then_error_or_timeout_does_not_send_plain_duplicate():
    from unittest.mock import AsyncMock
    for error in [TimeoutError(), RuntimeError("send group message rejected: result=241")]:
        bridge = FakeBridge()
        delivered = []
        async def delivered_with_bad_receipt(action, params, timeout, delivered=delivered, error=error):
            delivered.append(params["message"])
            raise error
        bridge._call_action = AsyncMock(side_effect=delivered_with_bad_receipt)
        asyncio.run(send_reply(bridge, "g:20001", "[REPLY:-12]正文", allowed_reply_ids={"-12"}))
        assert len(delivered) == 1
        assert bridge.sent == []


def test_quote_acknowledged_but_local_record_failed_does_not_resend():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    bridge = FakeBridge()
    bridge._call_action = AsyncMock(return_value={"message_id": 99})
    bridge.store = SimpleNamespace(mark_activity=Mock(side_effect=OSError("disk full")))
    asyncio.run(send_reply(bridge, "10001", "[REPLY:-12]正文", allowed_reply_ids={"-12"}))
    assert bridge._call_action.await_count == 1
    assert bridge.sent == []


def test_quote_not_submitted_in_web_session_falls_back_once():
    from unittest.mock import AsyncMock
    bridge = FakeBridge()
    bridge._call_action = AsyncMock()
    asyncio.run(send_reply(bridge, "web-main", "[REPLY:-12]正文", allowed_reply_ids={"-12"}))
    bridge._call_action.assert_not_called()
    assert bridge.sent == [("web-main", "正文")]
