"""控制台显示名称；按机器人账号缓存，名称不参与权限或上下文身份判定。"""

from __future__ import annotations

import asyncio
import json
import logging
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS qq_peer_names (
 bot_id TEXT NOT NULL, kind TEXT NOT NULL, peer_id TEXT NOT NULL,
 name TEXT NOT NULL, updated_at REAL NOT NULL,
 PRIMARY KEY(bot_id,kind,peer_id)
);
"""


def remember_name(db, bot_id: str, kind: str, peer_id: str, name: str):
    if (
        not db
        or not bot_id
        or kind not in {"private", "group"}
        or not str(peer_id).isascii()
        or not str(peer_id).isdecimal()
        or not isinstance(name, str)
        or not name.strip()
    ):
        return
    db._execute(
        "INSERT INTO qq_peer_names(bot_id,kind,peer_id,name,updated_at) VALUES (?,?,?,?,?) "
        "ON CONFLICT(bot_id,kind,peer_id) DO UPDATE SET name=excluded.name,updated_at=excluded.updated_at",
        (str(bot_id), kind, str(peer_id), name.strip(), time.time()),
    )


def remember_groups(db, bot_id: str, groups):
    if isinstance(groups, list):
        for group in groups:
            if isinstance(group, dict):
                remember_name(
                    db,
                    bot_id,
                    "group",
                    str(group.get("group_id") or ""),
                    group.get("group_name", ""),
                )


class PeerDirectory:
    def __init__(self, bridge):
        self.bridge = bridge
        self._lock = asyncio.Lock()
        self._next_refresh = {}

    async def refresh(self, force: bool = False):
        bridge = self.bridge
        account = str(getattr(bridge, "self_id", ""))
        if not account or getattr(bridge, "ws", None) is None:
            return
        async with self._lock:
            if not force and time.monotonic() < self._next_refresh.get(account, 0):
                return
            self._next_refresh[account] = time.monotonic() + 300

            async def friends():
                messenger = getattr(bridge, "private_messenger", None)
                if messenger:
                    await messenger._contacts(force=force, allow_cached=True)

            async def groups():
                action = getattr(bridge, "_call_action", None)
                if action:
                    data = await action("get_group_list", {}, timeout=3)
                    if str(bridge.self_id) == account:
                        remember_groups(bridge.state_db, account, data)

            results = await asyncio.gather(
                asyncio.wait_for(friends(), 3),
                asyncio.wait_for(groups(), 3),
                return_exceptions=True,
            )
            if any(isinstance(result, BaseException) for result in results):
                self._next_refresh[account] = time.monotonic() + 30
                logging.debug("控制台名称更新未完成，继续使用已缓存名称")

    def maps(self) -> tuple[dict, dict]:
        db = self.bridge.state_db
        account = str(getattr(self.bridge, "self_id", ""))
        private, groups, timestamps = {}, {}, {}
        for row in db._query("SELECT * FROM qq_peer_names WHERE bot_id=?", (account,)):
            if row["kind"] == "private":
                private[row["peer_id"]] = row["name"]
                timestamps[row["peer_id"]] = row["updated_at"]
            else:
                groups[row["peer_id"]] = row["name"]
        rows = db._query(
            "SELECT contacts,updated_at FROM private_contact_cache WHERE bot_id=?", (account,)
        )
        if rows:
            for friend in json.loads(rows[0]["contacts"]):
                name = friend.get("nickname") or friend.get("remark")
                if name and rows[0]["updated_at"] >= timestamps.get(friend["qq"], 0):
                    private[friend["qq"]] = name
        for row in db._query("SELECT qq,note FROM managed_users WHERE deleted=0"):
            if row["note"]:
                private.setdefault(row["qq"], row["note"])
        return private, groups
