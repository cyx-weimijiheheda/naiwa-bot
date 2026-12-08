"""控制台用户目录与专属工作区管理；只接受协议 QQ，不接受客户端路径。"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import stat
import time
from contextlib import asynccontextmanager
from pathlib import Path

from peer_directory import PeerDirectory
from private_access import PRIVATE_LISTS, private_known_user, private_permission, workspace_base
from private_messenger import can_send

SCHEMA = """
CREATE TABLE IF NOT EXISTS managed_users (
 qq TEXT PRIMARY KEY, note TEXT NOT NULL DEFAULT '', deleted INTEGER NOT NULL DEFAULT 0,
 updated_at REAL NOT NULL
);
"""

PERMISSION_LABELS = {
    "full": "完整权限",
    "sandbox": "独立沙箱",
    "chat": "仅聊天",
    "deny": "仅接收传话",
}


def user_qq(value: str) -> str:
    if not re.fullmatch(r"[0-9]{5,20}", value):
        raise ValueError("请填写 5–20 位 QQ 号")
    return value


class UserManager:
    def __init__(self, bridge):
        self.bridge = bridge
        self.db = bridge.state_db

    def busy(self, qq: str, *, ignore_lock: bool = False) -> bool:
        bridge = self.bridge
        task = getattr(bridge, "buffer_tasks", {}).get(qq)
        lock = getattr(bridge, "user_locks", {}).get(qq)
        if (
            qq in getattr(bridge, "busy_users", set())
            or qq in getattr(bridge, "buffers", {})
            or (task is not None and not task.done())
            or (not ignore_lock and lock and lock.locked())
        ):
            return True
        return bool(
            self.db._query(
                "SELECT 1 FROM tasks WHERE user_id=? AND status IN ('running','queued') LIMIT 1",
                (qq,),
            )
            or self.db._query(
                "SELECT 1 FROM trace_turns WHERE scope=? AND status='running' LIMIT 1", (qq,)
            )
        )

    @asynccontextmanager
    async def idle(self, qq: str):
        user_qq(qq)
        if self.busy(qq):
            raise ValueError("该用户有正在处理的消息或运行/排队任务，结束或取消后再操作")
        if not hasattr(self.bridge, "user_locks"):
            self.bridge.user_locks = {}
        lock = self.bridge.user_locks.setdefault(qq, asyncio.Lock())
        async with lock:
            if self.busy(qq, ignore_lock=True):
                raise ValueError("该用户有正在处理的消息或运行/排队任务，结束或取消后再操作")
            maintenance = self.bridge.cfg.setdefault("_workspace_maintenance", set())
            maintenance.add(qq)
            try:
                yield
            finally:
                maintenance.discard(qq)
                if not maintenance:
                    self.bridge.cfg.pop("_workspace_maintenance", None)

    def remember(self, qq: str, note: str = "", *, deleted: bool = False):
        self.db._execute(
            "INSERT INTO managed_users(qq,note,deleted,updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(qq) DO UPDATE SET note=excluded.note,deleted=excluded.deleted,updated_at=excluded.updated_at",
            (qq, note.strip(), int(deleted), time.time()),
        )

    def contacts(self) -> list[dict]:
        rows = self.db._query(
            "SELECT contacts FROM private_contact_cache WHERE bot_id=?", (str(self.bridge.self_id),)
        )
        return json.loads(rows[0]["contacts"]) if rows else []

    def _root_fd(self):
        root = workspace_base(self.bridge.cfg)
        if root.resolve() != root or root == Path(root.anchor):
            raise ValueError("工作区根目录含符号链接或配置不安全，已停止文件操作")
        return os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

    @staticmethod
    def _stats(fd: int) -> tuple[int, int]:
        count, size = 0, 0
        with os.scandir(fd) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    child = os.open(
                        entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                    )
                    try:
                        n, total = UserManager._stats(child)
                        count += n
                        size += total
                    finally:
                        os.close(child)
                else:
                    count += 1
                    size += info.st_size
        return count, size

    def workspace(self, qq: str) -> dict:
        result = {"exists": False, "available": True, "files": 0, "bytes": 0, "reason": ""}
        try:
            root = self._root_fd()
            try:
                fd = os.open(user_qq(qq), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
                try:
                    result["exists"] = True
                    result["files"], result["bytes"] = self._stats(fd)
                finally:
                    os.close(fd)
            finally:
                os.close(root)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            result.update(available=False, reason="工作区不是安全的独立目录，或当前无法读取")
        return result

    def clear_workspace(self, qq: str, *, remove: bool = False) -> dict:
        user_qq(qq)
        if not shutil.rmtree.avoids_symlink_attacks:
            raise ValueError("当前系统不支持安全清理工作区")
        try:
            root = self._root_fd()
        except FileNotFoundError:
            return {"files": 0, "bytes": 0}
        try:
            try:
                fd = os.open(qq, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
            except FileNotFoundError:
                return {"files": 0, "bytes": 0}
            try:
                count, size = self._stats(fd)
                for name in os.listdir(fd):
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        shutil.rmtree(name, dir_fd=fd)
                    else:
                        os.unlink(name, dir_fd=fd)
            finally:
                os.close(fd)
            if remove:
                os.rmdir(qq, dir_fd=root)
            return {"files": count, "bytes": size}
        finally:
            os.close(root)

    def list_users(self) -> list[dict]:
        cfg = self.bridge.cfg
        managed = {row["qq"]: row for row in self.db._query("SELECT * FROM managed_users")}
        contacts = {str(friend["qq"]): friend for friend in self.contacts()}
        display_names, _ = PeerDirectory(self.bridge).maps()
        ids = set(managed) | set(contacts)
        for key in ("full_access_qq", "group_full_access_qq", *PRIVATE_LISTS.values()):
            ids.update(str(qq) for qq in cfg.get(key, []))
        ids.update(self.db.distinct_user_ids())
        ids.update(row["scope"] for row in self.db._query("SELECT DISTINCT scope FROM trace_turns"))
        for row in self.db._query("SELECT sender_id,recipient_id FROM private_messages"):
            ids.update((row["sender_id"], row["recipient_id"]))
        store = getattr(self.bridge, "store", None)
        if store:
            ids.update(store.list_keys())
        root = workspace_base(cfg)
        if root.exists() and root.resolve() == root and root.is_dir():
            ids.update(entry.name for entry in root.iterdir())
        result = []
        for qq in sorted(ids):
            if (
                not re.fullmatch(r"[0-9]{5,20}", qq)
                or qq == str(self.bridge.self_id)
                or managed.get(qq, {}).get("deleted")
            ):
                continue
            mode = private_permission(cfg, qq)
            result.append(
                {
                    "qq": qq,
                    "nickname": display_names.get(qq, ""),
                    "remark": contacts.get(qq, {}).get("remark", ""),
                    "note": managed.get(qq, {}).get("note", ""),
                    "friend": qq in contacts,
                    "managed": qq in managed,
                    "permission": mode,
                    "permission_label": PERMISSION_LABELS.get(mode, "未配置")
                    if private_known_user(cfg, qq)
                    else "未授权（静默）",
                    "override": next(
                        (
                            role
                            for role, key in PRIVATE_LISTS.items()
                            if qq in {str(x) for x in cfg.get(key, [])}
                        ),
                        "unlisted",
                    ),
                    "group_trusted": qq in {str(x) for x in cfg.get("full_access_qq", [])},
                    "group_work": qq
                    in {
                        str(x)
                        for x in cfg.get("group_full_access_qq") or cfg.get("full_access_qq", [])
                    },
                    "can_relay": can_send(cfg, qq),
                    "busy": self.busy(qq),
                    "workspace": self.workspace(qq),
                }
            )
        return result
