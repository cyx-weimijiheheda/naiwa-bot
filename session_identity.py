"""在模型读历史前绑定真实会话归属；旧线程仅凭唯一的本地映射认领。"""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

from agno.db.base import SessionType
from agno.session.agent import AgentSession


def legacy_owners(cfg: dict, session_id: str) -> set[str]:
    path = cfg.get("sessions_file")
    if not path:
        return set()
    try:
        data = json.loads(Path(path).read_text())
        return {
            str(scope)
            for scope, row in data.items()
            if isinstance(row, dict)
            and session_id
            in [
                row.get("thread_id"),
                row.get("persona_thread_id"),
                *row.get("archived_persona_thread_ids", []),
            ]
        }
    except (OSError, ValueError, TypeError, AttributeError):
        return set()


def bind_session(db, cfg: dict, session_id: str, scope: str) -> str:
    if not scope:
        return session_id
    for _ in range(3):
        record = db.get_session(session_id, session_type=SessionType.AGENT, runs_limit=0)
        if record is not None and record.user_id == scope:
            return session_id
        if record is not None and (record.user_id or legacy_owners(cfg, session_id) != {scope}):
            logging.warning("模型线程归属不匹配或旧归属不明，为当前作用域新建线程：%s", scope)
            session_id = f"session-{uuid.uuid4().hex}"
            continue
        if record is None:
            record = AgentSession(session_id=session_id, user_id=scope)
        else:
            # 保留旧历史、摘要和媒体，只补齐身份；不归并无归属的共享记忆。
            record.user_id = scope
        claimed = db.upsert_session(record)
        if claimed is not None and claimed.user_id == scope:
            return session_id
        # SDK 的原子 upsert 拒绝覆盖其他用户；并发认领失败就换新线程。
        session_id = f"session-{uuid.uuid4().hex}"
    raise RuntimeError("无法安全绑定模型会话归属，未调用模型")


def pending_owner(bridge, data: dict) -> str:
    if data.get("user_id"):
        return str(data["user_id"])
    store_path = getattr(getattr(bridge, "store", None), "path", None)
    owners = legacy_owners({"sessions_file": store_path}, str(data.get("thread_id") or ""))
    return next(iter(owners)) if len(owners) == 1 else ""
