"""统一回复发送器：分块 / 角色扮演分段 / 合并转发 / 媒体标记 / 语音。

handlers 与 proactive 共用，避免两套几乎一样的发送逻辑。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from forward_utils import send_forward
from group_control import encode_mentions, inline_mention_segments
from message_utils import (
    chunk_reply,
    extract_media_markers,
    split_persona_reply,
    strip_internal_metadata,
)
from qq_interactions import extract_actions, message_id, send_poke, send_quoted_text
from targets import is_group
from trace_log import trace as _trace


async def send_reply(
    bridge: Any,
    user_id: str,
    reply: str,
    *,
    persona_mode: bool = False,
    task_mode: bool = False,
    allowed_reply_ids: set[str] | None = None,
    allowed_poke_users: set[str] | None = None,
    allowed_mention_users: set[str] | None = None,
    required_reply_id: str = "",
    brief_chars: int = 0,
    single_message: bool = False,
) -> None:
    reply, actions = extract_actions(strip_internal_metadata(reply))
    reply_id = next((value for kind, value in actions if kind == "REPLY"
                     and message_id(value) and value in (allowed_reply_ids or set())), "")
    if not bridge.cfg.get("qq_reply_enabled", True):
        reply_id = ""
    if required_reply_id:
        if not bridge.cfg.get("qq_reply_enabled", True) or required_reply_id not in (allowed_reply_ids or set()):
            return
        reply_id = required_reply_id
    poke_user = next((value for kind, value in actions if kind == "POKE"
                      and value.isdigit() and value in (allowed_poke_users or set())), "")
    reply, media_markers = extract_media_markers(reply)
    reply, mentions = encode_mentions(reply, (allowed_mention_users or set()) if is_group(user_id) else set())
    if brief_chars and len(reply) > brief_chars:
        import re

        excerpt = reply[:max(1, brief_chars - 1)]
        stops = list(re.finditer(r"[。！？!?；;\n]", excerpt))
        reply = excerpt[:stops[-1].end()] if stops else excerpt.rstrip() + "…"
    if single_message:
        reply = "\n".join(split_persona_reply(reply, max_segments=1))
        segments = chunk_reply(reply, max(1, int(bridge.cfg.get("chunk_limit", 3800))))
        delay = 0
    elif mentions:
        # 有明确对象的完整发言合在同条消息里；仅超过传输长度时分块。
        reply = "\n".join(split_persona_reply(reply, max_segments=1))
        segments = chunk_reply(reply, max(1, int(bridge.cfg.get("chunk_limit", 3800))))
        merged, pending = [], ""
        for segment in segments:
            if not "".join(char for char in segment if char not in mentions).strip():
                pending += segment
                continue
            merged.append(pending + segment)
            pending = ""
        if pending and merged:
            merged[-1] += pending
        segments = merged
        delay = float(bridge.cfg.get("persona_chat_delay_sec" if persona_mode else "chunk_delay_sec", 1.0))
    elif persona_mode and not task_mode:
        segments = split_persona_reply(
            reply,
            max_chars=int(bridge.cfg.get("persona_chat_max_chars", 40)),
            max_segments=int(bridge.cfg.get("persona_chat_max_segments", 4)),
        )
        delay = float(bridge.cfg.get("persona_chat_delay_sec", 1.0))
    else:
        segments = chunk_reply(reply, int(bridge.cfg.get("chunk_limit", 3800)))
        delay = float(bridge.cfg.get("chunk_delay_sec", 0.5))

    threshold = int(bridge.cfg.get("forward_threshold", 5))
    # 群里可以单独关掉合并转发；框架拒绝时会回退为分条发送。
    forward_allowed = not is_group(user_id) or bool(
        bridge.cfg.get("group_forward_enabled", True)
    )
    if not media_markers and not reply_id and not poke_user and not mentions and len(segments) >= threshold and forward_allowed:
        sender_name = str(
            bridge.cfg.get("persona_name") or bridge.cfg.get("forward_sender_name") or "AI 助手"
        )
        if await send_forward(
            bridge,
            user_id,
            segments,
            threshold=threshold,
            sender_name=sender_name,
            sender_uin=str(bridge.cfg.get("forward_sender_uin") or "10000"),
        ):
            logging.info("长回复已使用合并转发：%s", user_id)
            return

    for index, segment in enumerate(segments):
        parts = inline_mention_segments(segment, mentions)
        has_mention = any(part["type"] == "at" for part in parts)
        if has_mention and not any(part["type"] == "text" and part["data"]["text"].strip() for part in parts):
            continue
        visible_text = "".join(part["data"]["text"] if part["type"] == "text" else "@" + part["data"]["qq"] for part in parts)
        # 已提交引用请求后，即使回执失败/超时也不能证明未送达，不再重发同段。
        quote_attempted = bool(index == 0 and reply_id) and await send_quoted_text(
            bridge, user_id, reply_id, visible_text, segments=parts if has_mention else None,
        )
        if not quote_attempted:
            if required_reply_id:
                continue  # 强制引用不能降级成无引用的插话。
            if has_mention:
                await bridge._send_private_segments(user_id, parts)
                store = getattr(bridge, "store", None)
                if store is not None:
                    store.mark_activity(user_id)
                _trace("send", "已发送群内定向回复：%s", user_id, body=visible_text)
            else:
                await bridge._send_private(user_id, visible_text)
        await asyncio.sleep(delay)

    voice_sent = 0
    for marker in media_markers:
        if marker["kind"] == "voice":
            if voice_sent >= int(bridge.cfg.get("voice_max_per_reply", 1)):
                logging.warning("忽略超出数量限制的语音标记")
                continue
            if bridge.voice_sender is not None:
                ok = await bridge.voice_sender.send_voice(
                    user_id, marker["text"], bridge._send_private_record
                )
                if not ok:
                    logging.warning("语音合成或发送失败：%s", user_id)
                else:
                    voice_sent += 1
            continue
        try:
            await bridge._send_media_marker(user_id, marker)
        except PermissionError:
            from private_messenger import permission_notice

            await bridge._send_private(user_id, permission_notice("这份产物不在你可发送的工作区范围内"))
        except Exception as exc:
            logging.exception("媒体发送失败：会话 %s，类型 %s：%s", user_id, marker["kind"], exc)
            await asyncio.sleep(delay)

    if poke_user:
        await send_poke(bridge, user_id, poke_user)
