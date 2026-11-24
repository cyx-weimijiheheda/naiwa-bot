import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from qq_interactions import handle_poke, interaction_context, read_references, remember_message, send_poke
from message_utils import extract_private_message, extract_group_message


def make_bridge(**cfg):
    return SimpleNamespace(
        self_id="9000", cfg={"full_access_qq": ["10001"], "group_enabled": True, **cfg},
        _call_action=AsyncMock(), _handle_group_event=AsyncMock(), _handle_private_event=AsyncMock(),
    )


def incoming(scene="private", **overrides):
    event = {
        "post_type": "message", "message_type": scene, "self_id": 9000,
        "user_id": 10001, "message_id": 22, "group_id": 20001,
        "sender": {"nickname": "小明"},
        "message": [{"type": "reply", "data": {"id": "-12"}}, {"type": "text", "data": {"text": "真的吗"}}],
        **overrides,
    }
    return extract_private_message(event) if scene == "private" else extract_group_message(event)


def test_cq_reply_parsing_preserves_literal_escaped_text():
    info = incoming(message="[CQ:reply,id=-123][CQ:at,qq=9000]原文 &#91;CQ:reply,id=777&#93;")
    assert info["replies"] == [{"id": "-123"}]
    assert info["mentioned_bot"]
    assert info["text"] == "原文 [CQ:reply,id=777]"


def test_cached_reference_is_read_without_api_and_is_not_a_command():
    async def scenario():
        bridge = make_bridge()
        original = incoming(message_id=-12, message=[{"type": "text", "data": {"text": "/删除 只是引用"}}])
        remember_message(bridge, original)
        info = incoming()
        await read_references(bridge, info)
        assert "/删除 只是引用" in info["reference_contexts"][0]
        assert info["text"] == "真的吗"
        bridge._call_action.assert_not_called()
    asyncio.run(scenario())


def test_get_msg_references_include_media_and_quote_to_bot_triggers():
    async def scenario():
        bridge = make_bridge()
        bridge._call_action.return_value = {
            "message_type": "group", "group_id": 20001, "message_id": -12,
            "sender": {"user_id": 9000, "nickname": "奶娃"},
            "message": [{"type": "text", "data": {"text": "之前的说法"}}, {"type": "image", "data": {"url": "https://example.test/image.png"}}],
        }
        info = incoming("group")
        await read_references(bridge, info)
        assert info["mentioned_bot"]
        assert info["images"][0]["url"].endswith("image.png")
        assert "之前的说法" in info["reference_contexts"][0]
        bridge._call_action.assert_awaited_once_with("get_msg", {"message_id": -12}, timeout=3)
    asyncio.run(scenario())


def test_cross_conversation_reference_is_not_disclosed():
    async def scenario():
        for scene, data in [
            ("group", {"message_type": "group", "group_id": 29999}),
            ("group", {"message_type": "private", "user_id": 10001}),
            ("private", {"message_type": "private", "user_id": 10002}),
        ]:
            bridge = make_bridge()
            bridge._call_action.return_value = {**data, "sender": {"user_id": 10002}, "message": "秘密内容"}
            info = incoming(scene)
            await read_references(bridge, info)
            assert "原文不可用" in info["reference_contexts"][0]
            assert "秘密内容" not in str(info)
    asyncio.run(scenario())


def test_reference_read_toggle_and_unavailable_original():
    async def scenario():
        bridge = make_bridge(qq_reply_read_enabled=False)
        await read_references(bridge, incoming())
        bridge._call_action.assert_not_called()
        bridge.cfg["qq_reply_read_enabled"] = True
        bridge._call_action.side_effect = TimeoutError()
        info = incoming()
        await read_references(bridge, info)
        assert "不要猜测" in info["reference_contexts"][0]
    asyncio.run(scenario())


def poke(**values):
    return {"post_type": "notice", "notice_type": "notify", "sub_type": "poke", "self_id": 9000,
            "user_id": 10001, "sender_id": 10001, "target_id": 9000, "time": 1700000000, **values}


def test_poke_only_to_bot_obeys_permissions_cooldown_and_self_loop_guard():
    async def scenario():
        bridge = make_bridge()
        assert await handle_poke(bridge, poke())
        assert await handle_poke(bridge, poke())
        assert bridge._handle_private_event.await_count == 1
        assert await handle_poke(bridge, poke(sender_id=9000, user_id=10001))
        assert await handle_poke(bridge, poke(target_id=12345))
        assert await handle_poke(bridge, poke(user_id=10002, sender_id=10002))
        assert bridge._handle_private_event.await_count == 1
        bridge.cfg["qq_poke_reply_enabled"] = False
        await handle_poke(bridge, poke(group_id=20001))
        bridge._handle_group_event.assert_not_called()
    asyncio.run(scenario())


def test_group_poke_is_directed_without_at_and_uses_group_allowlist():
    async def scenario():
        bridge = make_bridge(group_whitelist=["20001"])
        await handle_poke(bridge, poke(group_id=20002))
        bridge._handle_group_event.assert_not_called()
        await handle_poke(bridge, poke(group_id=20001))
        info = bridge._handle_group_event.call_args.args[0]
        assert info["mentioned_bot"]
        assert info["user_id"] == "10001"
        assert info["group_id"] == "20001"
    asyncio.run(scenario())


def test_snowluma_private_poke_sender_is_not_always_peer():
    async def scenario():
        bridge = make_bridge()
        # SnowLuma keeps user_id=peer even when bot is the sender.
        await handle_poke(bridge, poke(user_id=10001, sender_id=9000))
        bridge._handle_private_event.assert_not_called()
    asyncio.run(scenario())


def test_send_poke_routes_and_cools_down_without_affecting_other_users():
    async def scenario():
        bridge = make_bridge()
        bridge._call_action.return_value = {}
        assert await send_poke(bridge, "10001", "10001")
        assert not await send_poke(bridge, "10001", "10001")
        assert not await send_poke(bridge, "10001", "10002")
        assert await send_poke(bridge, "g:20001", "10002")
        assert bridge._call_action.call_args_list[0].args == ("friend_poke", {"user_id": 10001})
        assert bridge._call_action.call_args_list[1].args == ("group_poke", {"group_id": 20001, "user_id": 10002})
    asyncio.run(scenario())


def test_action_candidates_do_not_cross_private_scope():
    bridge = make_bridge()
    remember_message(bridge, incoming(message_id=1, user_id=10001))
    remember_message(bridge, incoming(message_id=2, user_id=10002))
    context, ids, users = interaction_context(bridge, "10001", SimpleNamespace(message_ids=[], reference_contexts=[]))
    assert ids == {"1"}
    assert users == {"10001"}
    assert "ID=2 " not in context
