import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bridge import MessageBuffer
from message_utils import extract_group_message
from qq_interactions import read_references, remember_message, resolve_mentions
from state_db import StateDB


def incoming(group="1", message=None):
    return extract_group_message({
        "post_type": "message", "message_type": "group", "group_id": group,
        "self_id": "9", "user_id": "10001", "message_id": "10", "sender": {"card": "发言者"},
        "message": message or [
            {"type": "at", "data": {"qq": "9", "name": "希腊奶"}},
            {"type": "text", "data": {"text": " 请对"}},
            {"type": "at", "data": {"qq": "20002"}},
            {"type": "text", "data": {"text": "解释；字面 @20002"}},
            {"type": "at", "data": {"qq": "all"}},
        ],
    })


def bridge(tmp_path):
    return SimpleNamespace(cfg={"persona_name": "奶娃"}, self_id="9",
                           state_db=StateDB(tmp_path / "state.db"),
                           _call_action=AsyncMock(return_value={"user_id": 20002, "group_id": 1, "card": "小乙", "nickname": "昵称"}))


def test_mentions_names_positions_and_identity_survive_without_affecting_commands(tmp_path):
    bot = bridge(tmp_path)
    bot.state_db.touch_group_member("1", "20002", "小乙")
    info = incoming()
    asyncio.run(resolve_mentions(bot, info))
    assert info["mentioned_bot"] and info["at_all"]
    assert info["mentioned_qq"] == ["20002"]
    assert info["context_text"] == "@希腊奶（QQ 9） 请对@小乙（QQ 20002）解释；字面 @20002@全体成员"
    assert info["command_text"] == "请对@20002解释；字面 @20002"
    assert info["text"] == info["context_text"]
    bot._call_action.assert_not_awaited()
    buf = MessageBuffer("g:1", {}, scene="group")
    buf.add_text(info["text"], "发言者", context_text=info["context_text"])
    assert "@小乙（QQ 20002）" in buf.compose()
    assert buf.texts == [info["text"]]
    command = incoming(message=[{"type": "at", "data": {"qq": "9"}}, {"type": "text", "data": {"text": " /提醒 喝水"}}])
    asyncio.run(resolve_mentions(bot, command))
    assert command["command_text"] == "/提醒 喝水"
    assert command["context_text"].startswith("@希腊奶（QQ 9）")  # 优先保留缓存中的实际群名片


def test_name_lookup_is_group_scoped_cached_and_failures_keep_qq(tmp_path):
    bot = bridge(tmp_path)
    info = incoming()
    asyncio.run(resolve_mentions(bot, info))
    assert "@小乙（QQ 20002）" in info["context_text"]
    assert bot._call_action.call_args.args == ("get_group_member_info", {"group_id": 1, "user_id": 20002, "no_cache": False})
    asyncio.run(resolve_mentions(bot, incoming()))
    assert bot._call_action.await_count == 1
    bot._call_action.return_value = {"user_id": 20002, "group_id": 2, "card": "另一个群的名片"}
    other = incoming(group="2")
    asyncio.run(resolve_mentions(bot, other))
    assert "另一个群的名片" in other["context_text"]
    bot._call_action.side_effect = TimeoutError
    missing = incoming(group="3")
    asyncio.run(resolve_mentions(bot, missing))
    assert "@20002" in missing["context_text"]
    assert "小乙" not in missing["context_text"]
    count = bot._call_action.await_count
    asyncio.run(resolve_mentions(bot, incoming(group="3")))
    assert bot._call_action.await_count == count


def test_quote_keeps_mention_names_but_does_not_grant_target_permissions(tmp_path):
    bot = bridge(tmp_path)
    original = incoming()
    asyncio.run(resolve_mentions(bot, original))
    remember_message(bot, original)
    quote = incoming(message=[{"type": "reply", "data": {"id": "10"}}, {"type": "text", "data": {"text": "什么意思"}}])
    asyncio.run(read_references(bot, quote))
    assert "@小乙（QQ 20002）" in quote["reference_contexts"][0]
    assert quote["mentioned_qq"] == []
    assert not quote["mentioned_bot"]


def test_cq_names_and_all_member_mentions_do_not_trigger_bot(tmp_path):
    bot = bridge(tmp_path)
    info = incoming(message="[CQ:at,qq=20002,name=小乙]看这个[CQ:at,qq=all]")
    asyncio.run(resolve_mentions(bot, info))
    assert info["context_text"] == "@小乙（QQ 20002）看这个@全体成员"
    assert not info["mentioned_bot"] and info["at_all"]
    bot._call_action.assert_not_awaited()


def test_bot_only_mention_is_kept_in_model_text(tmp_path):
    bot = bridge(tmp_path)
    info = incoming(message=[{"type": "at", "data": {"qq": "9", "name": "希腊奶"}}])
    asyncio.run(resolve_mentions(bot, info))
    buf = MessageBuffer("g:1", {}, scene="group")
    buf.add_text(info["text"], "发言者", context_text=info["context_text"])
    assert info["command_text"] == ""
    assert info["text"] == "@希腊奶（QQ 9）"
    assert info["mentioned_bot"]
    assert buf.compose() == "发言者：@希腊奶（QQ 9）"


def test_image_summary_distinguishes_content_hash_and_reference_hash(tmp_path, monkeypatch, caplog):
    import hashlib
    import logging

    from handlers import _collect_images
    from message_utils import image_hash_summary

    caplog.set_level(logging.INFO)
    assert image_hash_summary({"file": "a" * 32 + ".image"}) == "file-hash=" + "a" * 32
    assert image_hash_summary({"url": "https://example.test/image"}).startswith("引用sha256=")
    path = tmp_path / "image.png"
    path.write_bytes(b"image-content")

    async def download(*args):
        return str(path)

    monkeypatch.setattr("handlers.download_incoming_image", download)
    asyncio.run(_collect_images(SimpleNamespace(), SimpleNamespace(images=[{"file": "file-ref"}]), True, ""))
    assert "sha256=" + hashlib.sha256(b"image-content").hexdigest() in caplog.text
