from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from peer_directory import SCHEMA as PEER_SCHEMA
from private_messenger import SCHEMA as PRIVATE_MESSAGE_SCHEMA
from trace_store import SCHEMA as TRACE_SCHEMA
from user_management import SCHEMA as USER_SCHEMA

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    text TEXT NOT NULL,
    remind_at TEXT NOT NULL,
    repeat TEXT NOT NULL DEFAULT 'none',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    text TEXT NOT NULL,
    due_at TEXT NOT NULL DEFAULT '',
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    schedule TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    next_run TEXT NOT NULL DEFAULT '',
    last_run TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS group_members (
    group_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    nickname TEXT NOT NULL DEFAULT '',
    last_seen_ts REAL NOT NULL DEFAULT 0,
    message_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (group_id, user_id)
);
CREATE TABLE IF NOT EXISTS group_context (
    group_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    nickname TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    mentioned_bot INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    PRIMARY KEY (group_id, message_id)
);
CREATE TABLE IF NOT EXISTS group_recovery (
    self_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    checked_until REAL NOT NULL DEFAULT 0,
    scan_since REAL NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    pending TEXT NOT NULL DEFAULT '[]',
    generation INTEGER NOT NULL DEFAULT 0,
    ignore_before REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (self_id, group_id)
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'task',
    prompt TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    result TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    thread_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT ''
);
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
    path UNINDEXED,
    title,
    content
);
CREATE TABLE IF NOT EXISTS knowledge_metadata (
    path TEXT PRIMARY KEY,
    document_path TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    aliases TEXT NOT NULL DEFAULT '[]',
    sources TEXT NOT NULL DEFAULT '[]',
    evidence_status TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS knowledge_tags (
    path TEXT NOT NULL,
    document_path TEXT NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY (path, tag)
);
CREATE INDEX IF NOT EXISTS idx_knowledge_tags_tag ON knowledge_tags(tag, path);
CREATE TABLE IF NOT EXISTS knowledge_topics (
    topic_id TEXT PRIMARY KEY,
    document_path TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    aliases TEXT NOT NULL,
    tags TEXT NOT NULL,
    sources TEXT NOT NULL,
    evidence_status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_keywords (
    keyword TEXT NOT NULL,
    normalized TEXT NOT NULL,
    topic_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    PRIMARY KEY (keyword, topic_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_knowledge_keyword_normalized ON knowledge_keywords(normalized);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(status, remind_at);
CREATE INDEX IF NOT EXISTS idx_todos_user ON todos(user_id, done);
CREATE INDEX IF NOT EXISTS idx_jobs_next_run ON jobs(enabled, next_run);
CREATE INDEX IF NOT EXISTS idx_tasks_user_status ON tasks(user_id, status);
CREATE INDEX IF NOT EXISTS idx_group_members_group ON group_members(group_id, last_seen_ts);
CREATE INDEX IF NOT EXISTS idx_group_context_recent ON group_context(group_id, created_at);
"""

_TASK_FIELDS = {
    "status",
    "result",
    "error",
    "thread_id",
    "finished_at",
}


def _now_iso() -> str:
    import datetime as _dt

    return _dt.datetime.now().isoformat(timespec="seconds")


def _dicts(cursor: sqlite3.Cursor) -> list[dict[str, Any]]:
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row, strict=False)) for row in cursor.fetchall()]


class StateDB:
    """统一 SQLite 状态库：提醒 / 待办 / 定时任务 / 后台任务 / 知识库索引。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._closed = False
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA + TRACE_SCHEMA + PRIVATE_MESSAGE_SCHEMA + USER_SCHEMA + PEER_SCHEMA)
            self._conn.commit()

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(sql, params)
            rows = _dicts(cur)
            return rows

    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def _changed(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        """执行写操作并返回受影响行数。

        变更类接口需要它判断「到底改到没有」：`_execute` 返回的是 lastrowid，
        UPDATE / DELETE 拿不到有意义的值。
        """
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return int(cur.rowcount)

    # ---- reminders ----

    def create_reminder(
        self,
        user_id: str,
        text: str,
        remind_at: str,
        repeat: str = "none",
    ) -> int:
        return self._execute(
            "INSERT INTO reminders (user_id, text, remind_at, repeat, status, created_at)"
            " VALUES (?, ?, ?, ?, 'active', ?)",
            (user_id, text, remind_at, repeat, _now_iso()),
        )

    def list_due_reminders(self, now: str) -> list[dict[str, Any]]:
        return self._query(
            "SELECT * FROM reminders WHERE status = 'active' AND remind_at <= ? ORDER BY remind_at",
            (now,),
        )

    def list_reminders(self, user_id: str) -> list[dict[str, Any]]:
        return self._query(
            "SELECT * FROM reminders WHERE user_id = ? ORDER BY status ASC, remind_at ASC",
            (user_id,),
        )

    def get_reminder(self, reminder_id: int) -> dict[str, Any] | None:
        rows = self._query("SELECT * FROM reminders WHERE id = ?", (reminder_id,))
        return rows[0] if rows else None

    def cancel_reminder(self, reminder_id: int, user_id: str | None = None) -> bool:
        """手动取消提醒，状态记为 `cancelled`（与「已触发完成」区分开）。

        传 `user_id` 时把归属条件下推进 SQL，避免按 id 改到别人的数据。
        """
        sql = "UPDATE reminders SET status = 'cancelled' WHERE id = ?"
        params: tuple[Any, ...] = (reminder_id,)
        if user_id is not None:
            sql += " AND user_id = ?"
            params += (user_id,)
        return self._changed(sql, params) > 0

    def delete_reminder(self, reminder_id: int, user_id: str | None = None) -> bool:
        """物理删除提醒（区别于 cancel 只改状态）。"""
        sql = "DELETE FROM reminders WHERE id = ?"
        params: tuple[Any, ...] = (reminder_id,)
        if user_id is not None:
            sql += " AND user_id = ?"
            params += (user_id,)
        return self._changed(sql, params) > 0

    def mark_reminder_done(self, reminder_id: int, user_id: str | None = None) -> bool:
        sql = "UPDATE reminders SET status = 'done' WHERE id = ?"
        params: tuple[Any, ...] = (reminder_id,)
        if user_id is not None:
            sql += " AND user_id = ?"
            params += (user_id,)
        return self._changed(sql, params) > 0

    def set_reminder_next(self, reminder_id: int, next_at: str) -> None:
        self._execute(
            "UPDATE reminders SET remind_at = ?, status = 'active' WHERE id = ?",
            (next_at, reminder_id),
        )

    # ---- todos ----

    def add_todo(self, user_id: str, text: str, due_at: str = "") -> int:
        return self._execute(
            "INSERT INTO todos (user_id, text, due_at, done, created_at) VALUES (?, ?, ?, 0, ?)",
            (user_id, text, due_at, _now_iso()),
        )

    def list_todos(self, user_id: str) -> list[dict[str, Any]]:
        return self._query(
            "SELECT * FROM todos WHERE user_id = ? ORDER BY done ASC, due_at ASC, id DESC",
            (user_id,),
        )

    def get_todo(self, todo_id: int) -> dict[str, Any] | None:
        rows = self._query("SELECT * FROM todos WHERE id = ?", (todo_id,))
        return rows[0] if rows else None

    def complete_todo(self, todo_id: int, user_id: str | None = None) -> bool:
        sql = "UPDATE todos SET done = 1 WHERE id = ?"
        params: tuple[Any, ...] = (todo_id,)
        if user_id is not None:
            sql += " AND user_id = ?"
            params += (user_id,)
        return self._changed(sql, params) > 0

    def delete_todo(self, todo_id: int, user_id: str | None = None) -> bool:
        sql = "DELETE FROM todos WHERE id = ?"
        params: tuple[Any, ...] = (todo_id,)
        if user_id is not None:
            sql += " AND user_id = ?"
            params += (user_id,)
        return self._changed(sql, params) > 0

    # ---- scheduled jobs ----

    def add_job(
        self,
        name: str,
        schedule: str,
        payload: dict[str, Any] | None = None,
        next_run: str = "",
    ) -> int:
        payload_json = json.dumps(payload or {}, ensure_ascii=False)
        return self._execute(
            "INSERT INTO jobs (name, schedule, payload, enabled, next_run, created_at)"
            " VALUES (?, ?, ?, 1, ?, ?)",
            (name, schedule, payload_json, next_run, _now_iso()),
        )

    def list_due_jobs(self, now: str) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM jobs WHERE enabled = 1 AND next_run != '' AND next_run <= ?"
            " ORDER BY next_run",
            (now,),
        )
        for row in rows:
            try:
                row["payload"] = json.loads(row.get("payload") or "{}")
            except json.JSONDecodeError:
                row["payload"] = {}
        return rows

    def set_job_next_run(self, job_id: int, next_run: str) -> None:
        self._execute(
            "UPDATE jobs SET next_run = ?, last_run = ? WHERE id = ?",
            (next_run, _now_iso(), job_id),
        )

    # ---- background tasks ----

    def add_task(
        self,
        user_id: str,
        kind: str,
        prompt: str,
        status: str = "queued",
    ) -> int:
        return self._execute(
            "INSERT INTO tasks (user_id, kind, prompt, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, kind, prompt, status, _now_iso()),
        )

    def get_task(self, task_id: int) -> dict[str, Any] | None:
        rows = self._query("SELECT * FROM tasks WHERE id = ?", (task_id,))
        return rows[0] if rows else None

    def update_task(self, task_id: int, **fields: Any) -> None:
        allowed = {k: v for k, v in fields.items() if k in _TASK_FIELDS}
        if not allowed:
            return
        sets = ", ".join(f"{key} = ?" for key in allowed)
        self._execute(
            f"UPDATE tasks SET {sets} WHERE id = ?",
            (*allowed.values(), task_id),
        )

    def list_tasks(self, user_id: str | None = None) -> list[dict[str, Any]]:
        if user_id:
            return self._query(
                "SELECT * FROM tasks WHERE user_id = ? ORDER BY id DESC",
                (user_id,),
            )
        return self._query("SELECT * FROM tasks ORDER BY id DESC")

    def delete_task(self, task_id: int, user_id: str | None = None) -> bool:
        """物理删除任务记录。运行中的任务要先取消，避免 worker 继续写回。"""
        sql = "DELETE FROM tasks WHERE id = ?"
        params: tuple[Any, ...] = (task_id,)
        if user_id is not None:
            sql += " AND user_id = ?"
            params += (user_id,)
        return self._changed(sql, params) > 0

    def distinct_user_ids(self) -> list[str]:
        """三张按用户归属的表里出现过的全部 user_id，供作用域切换器枚举。"""
        rows = self._query(
            "SELECT user_id FROM reminders"
            " UNION SELECT user_id FROM todos"
            " UNION SELECT user_id FROM tasks"
            " ORDER BY user_id"
        )
        return [str(row["user_id"]) for row in rows]

    # ---- 群成员目录与群级上下文 ----

    def touch_group_member(
        self,
        group_id: str,
        user_id: str,
        nickname: str = "",
        now: float | None = None,
    ) -> None:
        """记录群里出现过的成员；同一成员重复出现只累加计数与时间。"""
        stamp = time.time() if now is None else float(now)
        self._execute(
            "INSERT INTO group_members"
            " (group_id, user_id, nickname, last_seen_ts, message_count)"
            " VALUES (?, ?, ?, ?, 1)"
            " ON CONFLICT(group_id, user_id) DO UPDATE SET"
            " nickname = CASE WHEN excluded.nickname <> ''"
            "                 THEN excluded.nickname ELSE nickname END,"
            " last_seen_ts = excluded.last_seen_ts,"
            " message_count = message_count + 1",
            (str(group_id), str(user_id), str(nickname or ""), stamp),
        )

    def list_group_members(self, group_id: str | None = None) -> list[dict[str, Any]]:
        if group_id:
            return self._query(
                "SELECT * FROM group_members WHERE group_id = ?"
                " ORDER BY last_seen_ts DESC",
                (str(group_id),),
            )
        return self._query(
            "SELECT * FROM group_members ORDER BY group_id, last_seen_ts DESC"
        )

    def get_group_member(self, group_id: str, user_id: str) -> dict[str, Any] | None:
        rows = self._query(
            "SELECT * FROM group_members WHERE group_id = ? AND user_id = ?",
            (str(group_id), str(user_id)),
        )
        return rows[0] if rows else None

    def add_group_context_message(
        self,
        group_id: str,
        message_id: str,
        user_id: str,
        nickname: str,
        text: str,
        *,
        mentioned_bot: bool = False,
        created_at: float | None = None,
    ) -> None:
        """持久化群消息，供后续 @ 机器人时作为整群背景参考。"""
        self._execute(
            "INSERT OR IGNORE INTO group_context"
            " (group_id, message_id, user_id, nickname, text, mentioned_bot, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                str(group_id),
                str(message_id),
                str(user_id),
                str(nickname or ""),
                str(text or ""),
                int(bool(mentioned_bot)),
                time.time() if created_at is None else float(created_at),
            ),
        )

    def list_group_context_messages(
        self,
        group_id: str,
        *,
        limit: int = 80,
        exclude_message_ids: set[str] | None = None,
        unmentioned_only: bool = False,
    ) -> list[dict[str, Any]]:
        """返回最近群消息，按时间正序；当前缓冲中的消息可排除避免重复。"""
        mentioned_filter = " AND mentioned_bot = 0" if unmentioned_only else ""
        rows = self._query(
            "SELECT group_id, message_id, user_id, nickname, text, mentioned_bot, created_at"
            " FROM group_context WHERE group_id = ?"
            + mentioned_filter
            + " ORDER BY created_at DESC LIMIT ?",
            (str(group_id), max(1, min(int(limit), 500))),
        )
        excluded = {str(item) for item in (exclude_message_ids or set())}
        rows = [row for row in rows if str(row["message_id"]) not in excluded]
        rows.reverse()
        return rows

    def list_group_context_groups(self) -> list[dict[str, Any]]:
        return self._query(
            "SELECT group_id, COUNT(*) AS message_count, MAX(created_at) AS last_seen_ts"
            " FROM group_context GROUP BY group_id ORDER BY group_id"
        )

    def delete_group_context(self, group_id: str, *, include_members: bool = False) -> int:
        """永久删除指定群的原始消息；整群清理时同时移除成员目录。"""
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                count = self._conn.execute(
                    "DELETE FROM group_context WHERE group_id = ?", (str(group_id),)
                ).rowcount
                self._invalidate_group_recovery(group_id)
                if include_members:
                    self._conn.execute(
                        "DELETE FROM group_members WHERE group_id = ?", (str(group_id),)
                    )
                self._conn.commit()
                return max(0, int(count))
            except sqlite3.Error:
                self._conn.rollback()
                raise

    def delete_group_member_context(self, group_id: str, user_id: str) -> dict[str, int]:
        """永久删除成员在群上下文目录及其保存的发言。"""
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                messages = self._conn.execute(
                    "DELETE FROM group_context WHERE group_id = ? AND user_id = ?",
                    (str(group_id), str(user_id)),
                ).rowcount
                members = self._conn.execute(
                    "DELETE FROM group_members WHERE group_id = ? AND user_id = ?",
                    (str(group_id), str(user_id)),
                ).rowcount
                self._invalidate_group_recovery(group_id)
                self._conn.commit()
                return {"messages": max(0, int(messages)), "members": max(0, int(members))}
            except sqlite3.Error:
                self._conn.rollback()
                raise

    # ---- offline group recovery ----

    def group_recovery_state(self, self_id: str, group_id: str) -> dict[str, Any]:
        rows = self._query("SELECT * FROM group_recovery WHERE self_id = ? AND group_id = ?", (str(self_id), str(group_id)))
        state = rows[0] if rows else {"checked_until": 0, "scan_since": 0, "summary": "", "pending": "[]", "generation": 0, "ignore_before": 0}
        tombstone = self._query("SELECT ignore_before FROM group_recovery WHERE self_id = '*' AND group_id = ?", (str(group_id),))
        state["ignore_before"] = max(state["ignore_before"], tombstone[0]["ignore_before"] if tombstone else 0)
        return state

    def begin_group_recovery(self, self_id: str, group_id: str, now: float, lookback: float) -> dict[str, Any]:
        with self._lock:
            self._execute("INSERT OR IGNORE INTO group_recovery (self_id, group_id) VALUES (?, ?)", (self_id, group_id))
            state = self.group_recovery_state(self_id, group_id)
            latest_rows = self._query("SELECT message_id, created_at FROM group_context WHERE group_id = ? ORDER BY created_at DESC LIMIT 1", (group_id,))
            latest = latest_rows[0]["created_at"] if latest_rows else 0
            since = state["scan_since"] or max(state["checked_until"], latest)
            since = max(since, now - lookback, state["ignore_before"])
            self._execute("UPDATE group_recovery SET scan_since = ? WHERE self_id = ? AND group_id = ?", (since, self_id, group_id))
            state["scan_since"] = since
            anchor_rows = self._query("SELECT message_id FROM group_context WHERE group_id = ? AND created_at <= ? ORDER BY created_at DESC LIMIT 1", (group_id, since))
            state["last_message_id"] = anchor_rows[0]["message_id"] if anchor_rows else ""
            return state

    def save_recovered_group_messages(self, self_id: str, group_id: str, generation: int, messages: list[dict[str, Any]]) -> int:
        """原文与待压缩队列原子保存；删除后的旧工作任务不能恢复数据。"""
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                state = self.group_recovery_state(self_id, group_id)
                if state["generation"] != generation:
                    self._conn.rollback()
                    return 0
                pending = json.loads(state["pending"])
                count = 0
                for row in messages:
                    if row["created_at"] <= state["ignore_before"]:
                        continue
                    changed = self._conn.execute(
                        "INSERT OR IGNORE INTO group_context (group_id, message_id, user_id, nickname, text, mentioned_bot, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (group_id, row["message_id"], row["user_id"], row["nickname"], row["text"], int(row["mentioned_bot"]), row["created_at"]),
                    ).rowcount
                    if changed:
                        pending.append({**row, "text": row["text"][:4000]})
                        count += 1
                self._conn.execute("UPDATE group_recovery SET pending = ? WHERE self_id = ? AND group_id = ?", (json.dumps(pending, ensure_ascii=False), self_id, group_id))
                self._conn.commit()
                return count
            except Exception:
                self._conn.rollback()
                raise

    def finish_group_recovery_scan(self, self_id: str, group_id: str, generation: int, until: float) -> None:
        self._execute("UPDATE group_recovery SET checked_until = MAX(checked_until, ?), scan_since = 0 WHERE self_id = ? AND group_id = ? AND generation = ?", (until, self_id, group_id, generation))

    def pause_group_recovery_scan(self, self_id: str, group_id: str, generation: int, since: float) -> None:
        self._execute("UPDATE group_recovery SET scan_since = ? WHERE self_id = ? AND group_id = ? AND generation = ?", (since, self_id, group_id, generation))

    def save_group_recovery_summary(self, self_id: str, group_id: str, generation: int, summary: str, consumed: set[str]) -> bool:
        with self._lock:
            state = self.group_recovery_state(self_id, group_id)
            if state["generation"] != generation:
                return False
            pending = [row for row in json.loads(state["pending"]) if row["message_id"] not in consumed]
            return bool(self._changed("UPDATE group_recovery SET summary = ?, pending = ? WHERE self_id = ? AND group_id = ? AND generation = ?", (summary, json.dumps(pending, ensure_ascii=False), self_id, group_id, generation)))

    def _invalidate_group_recovery(self, group_id: str) -> None:
        """调用者持有事务。保留删除水位，防止重连再次拉回已删除历史。"""
        stamp = time.time()
        self._conn.execute("INSERT OR IGNORE INTO group_recovery (self_id, group_id) VALUES ('*', ?)", (str(group_id),))
        self._conn.execute("UPDATE group_recovery SET summary = '', pending = '[]', scan_since = 0, ignore_before = ?, checked_until = ?, generation = generation + 1 WHERE group_id = ?", (stamp, stamp, str(group_id)))

    def clear_group_recovery_summary(self, group_id: str) -> None:
        with self._lock:
            self._invalidate_group_recovery(group_id)
            self._conn.commit()

    # ---- knowledge base ----

    def document_content(self, path: str) -> str:
        """读取一个已索引块的正文；path 是索引标识，不是任意文件路径。"""
        rows = self._query(
            "SELECT content FROM knowledge_fts WHERE path = ? LIMIT 1", (path,)
        )
        return str(rows[0]["content"]) if rows else ""

    def add_document(
        self,
        path: str,
        chunk_index: int,
        title: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            try:
                self._insert_document(path, chunk_index, title, content, metadata or {})
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def _insert_document(self, path: str, chunk_index: int, title: str, content: str, metadata: dict[str, Any]) -> None:
        from knowledge_tags import normalize_keyword, string_list

        ident = f"{path}#{chunk_index}"
        self._conn.execute(
            "INSERT INTO knowledge_fts (path, title, content) VALUES (?, ?, ?)",
            (ident, title, content),
        )
        tags = string_list(metadata.get("tags"))
        self._conn.execute(
            "INSERT OR REPLACE INTO knowledge_metadata (path, document_path, tags, aliases, sources, evidence_status) VALUES (?, ?, ?, ?, ?, ?)",
            (ident, path, json.dumps(tags, ensure_ascii=False), json.dumps(string_list(metadata.get("aliases")), ensure_ascii=False), json.dumps(string_list(metadata.get("sources")), ensure_ascii=False), str(metadata.get("evidence_status") or "")),
        )
        self._conn.execute("DELETE FROM knowledge_tags WHERE path = ?", (ident,))
        self._conn.executemany("INSERT INTO knowledge_tags (path, document_path, tag) VALUES (?, ?, ?)", [(ident, path, tag) for tag in tags])
        if chunk_index == 0:
            topic_id = str(metadata.get("id") or path)
            self._conn.execute(
                "INSERT INTO knowledge_topics (topic_id, document_path, title, content, aliases, tags, sources, evidence_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (topic_id, path, title, str(metadata.get("body") or content), json.dumps(string_list(metadata.get("aliases")), ensure_ascii=False), json.dumps(tags, ensure_ascii=False), json.dumps(string_list(metadata.get("sources")), ensure_ascii=False), str(metadata.get("evidence_status") or "")),
            )
            keywords = [(title, "title"), (Path(path).stem, "title")]
            keywords += [(item, "alias") for item in string_list(metadata.get("aliases"))]
            keywords += [(item, "tag") for item in tags]
            self._conn.executemany(
                "INSERT OR IGNORE INTO knowledge_keywords (keyword, normalized, topic_id, kind) VALUES (?, ?, ?, ?)",
                [(word, normalize_keyword(word), topic_id, kind) for word, kind in keywords if word.strip()],
            )

    def replace_documents(self, documents: list[tuple]) -> None:
        """完整扫描成功后原子替换索引，失败时保留旧索引和标签。"""
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                for table in ("knowledge_fts", "knowledge_metadata", "knowledge_tags", "knowledge_topics", "knowledge_keywords"):
                    self._conn.execute(f"DELETE FROM {table}")
                for document in documents:
                    self._insert_document(*document)
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    @staticmethod
    def _knowledge_tag_filter(tags: list[str] | None) -> tuple[str, tuple]:
        from knowledge_tags import string_list

        selected = string_list(tags)
        if not selected:
            return "", ()
        placeholders = ",".join("?" for _ in selected)
        return (f" AND path IN (SELECT path FROM knowledge_tags WHERE tag IN ({placeholders}) GROUP BY path HAVING COUNT(DISTINCT tag) = ?)", (*selected, len(selected)))

    def _knowledge_metadata_hits(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return []
        paths = [row["path"] for row in rows]
        metadata = self._query("SELECT * FROM knowledge_metadata WHERE path IN (" + ",".join("?" for _ in paths) + ")", tuple(paths))
        by_path = {row["path"]: row for row in metadata}
        for row in rows:
            meta = by_path.get(row["path"])
            if meta:
                row.update({key: json.loads(meta[key]) for key in ("tags", "aliases", "sources")})
                row["evidence_status"] = meta["evidence_status"]
                row["document_path"] = meta["document_path"]
        return rows

    def list_knowledge_tags(self, prefix: str = "") -> list[dict[str, Any]]:
        return self._query(
            "SELECT tag, COUNT(DISTINCT document_path) AS documents FROM knowledge_tags WHERE substr(tag, 1, length(?)) = ? GROUP BY tag ORDER BY documents DESC, tag",
            (prefix, prefix),
        )

    def find_knowledge_topics(self, keyword: str, limit: int = 8) -> list[dict[str, Any]]:
        """优先精确别名，其次输入中出现的关键词；保留歧义，不猜同名身份。"""
        from knowledge_tags import normalize_keyword

        normalized = normalize_keyword(keyword)
        if not normalized:
            return []
        rows = self._query(
            "SELECT t.topic_id, t.document_path, t.title, t.aliases, t.tags, t.sources, t.evidence_status, k.keyword, k.kind, k.normalized"
            " FROM knowledge_keywords k JOIN knowledge_topics t ON t.topic_id = k.topic_id"
            " WHERE k.normalized = ? OR (length(k.normalized) >= 2 AND instr(?, k.normalized) > 0)",
            (normalized, normalized),
        )
        matches = {}
        for row in rows:
            # AS/MC/AP/MJ 等拉丁简称不能命中 please、example 等单词内部。
            # 汉字旁仍允许，例如“MJ是什么”，全角英文已在入库/查询时归一。
            word = row["normalized"]
            left = r"(?<![a-z0-9_])" if re.match(r"[a-z0-9_]", word) else ""
            right = r"(?![a-z0-9_])" if re.search(r"[a-z0-9_]$", word) else ""
            if not re.search(left + re.escape(word) + right, normalized):
                continue
            score = (100 if row["normalized"] == normalized else 0) + len(row["normalized"]) * 2 + {"alias": 6, "title": 4, "tag": 2}[row["kind"]]
            ident = row["topic_id"]
            if ident not in matches:
                matches[ident] = {key: row[key] for key in ("topic_id", "document_path", "title", "evidence_status")}
                matches[ident].update({key: json.loads(row[key]) for key in ("tags", "aliases", "sources")})
                matches[ident].update(score=score, matched_keywords=[])
            matches[ident]["score"] = max(matches[ident]["score"], score)
            if row["keyword"] not in matches[ident]["matched_keywords"]:
                matches[ident]["matched_keywords"].append(row["keyword"])
        return sorted(matches.values(), key=lambda item: (-item["score"], item["title"]))[:max(1, min(30, int(limit)))]

    def browse_knowledge_topics(
        self, query: str = "", tags: list[str] | None = None, limit: int = 12, offset: int = 0,
    ) -> dict[str, Any]:
        """按规范条目分页，标签取交集；同一正文的多个 FTS 分块只占一张卡片。"""
        from knowledge_tags import string_list

        limit, offset = max(1, min(50, int(limit))), max(0, int(offset))
        selected = string_list(tags)
        where = ["1"]
        params: list[Any] = []
        if selected:
            marks = ",".join("?" for _ in selected)
            where.append(
                "t.document_path IN (SELECT document_path FROM knowledge_tags WHERE tag IN ("
                + marks + ") GROUP BY document_path HAVING COUNT(DISTINCT tag) = ?)"
            )
            params.extend([*selected, len(selected)])
        matched = self.find_knowledge_topics(query, limit=30) if query.strip() else []
        ids = [topic["topic_id"] for topic in matched]
        if query.strip():
            # 保留别名/自然语言定位，同时搜索整篇正文，不受 FTS 分块数量限制。
            clauses = []
            if ids:
                clauses.append("t.topic_id IN (" + ",".join("?" for _ in ids) + ")")
                params.extend(ids)
            terms = [query.strip()]
            if not ids:
                terms += self._knowledge_terms(query)
            for term in dict.fromkeys(terms):
                escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                clauses.append("(t.title LIKE ? ESCAPE '\\' OR t.content LIKE ? ESCAPE '\\' OR t.aliases LIKE ? ESCAPE '\\')")
                params.extend([f"%{escaped}%"] * 3)
            where.append("(" + " OR ".join(clauses) + ")")
        condition = " AND ".join(where)
        total = self._query("SELECT COUNT(*) AS n FROM knowledge_topics t WHERE " + condition, tuple(params))[0]["n"]
        order = ""
        if ids:
            order = "CASE t.topic_id " + " ".join(f"WHEN ? THEN {i}" for i in range(len(ids))) + f" ELSE {len(ids)} END, "
        topics = self._query(
            "SELECT t.* FROM knowledge_topics t WHERE " + condition + " ORDER BY " + order
            + "t.title COLLATE NOCASE, t.topic_id LIMIT ? OFFSET ?",
            (*params, *ids, limit, offset),
        )
        for topic in topics:
            topic.update({key: json.loads(topic[key]) for key in ("aliases", "tags", "sources")})
        return {"topics": topics, "total": total,
                "next_offset": offset + len(topics) if offset + len(topics) < total else None}

    def read_knowledge_topic(self, topic_id: str, offset: int = 0, limit: int = 8000) -> dict[str, Any] | None:
        """只读索引中存在的条目；ID 不是可任意读取的文件路径。"""
        rows = self._query("SELECT * FROM knowledge_topics WHERE topic_id = ?", (topic_id,))
        if not rows:
            return None
        row = rows[0]
        content = row["content"]
        offset, limit = max(0, int(offset)), max(1, min(16000, int(limit)))
        row["content"] = content[offset:offset + limit]
        row["offset"], row["total_chars"] = offset, len(content)
        row["next_offset"] = offset + limit if offset + limit < len(content) else None
        row.update({key: json.loads(row[key]) for key in ("aliases", "tags", "sources")})
        return row

    def search_documents(self, query: str, limit: int = 5, *, tags: list[str] | None = None) -> list[dict[str, Any]]:
        trimmed = query.strip()
        limit = max(1, min(50, int(limit)))
        tag_filter, tag_params = self._knowledge_tag_filter(tags)
        if not trimmed:
            if not tag_filter:
                return []
            rows = self._query(
                "SELECT path, title, substr(content,1,180) AS snippet FROM knowledge_fts WHERE 1"
                + tag_filter + " GROUP BY (SELECT document_path FROM knowledge_metadata m WHERE m.path = knowledge_fts.path) ORDER BY title LIMIT ?",
                (*tag_params, limit),
            )
            return self._knowledge_metadata_hits(rows)
        try:
            fts_query = '"' + trimmed.replace('"', '""') + '"'
            rows = self._query(
                "SELECT path, title, snippet(knowledge_fts, 2, '…', '…', '…', 12) AS snippet"
                " FROM knowledge_fts WHERE knowledge_fts MATCH ?" + tag_filter + " ORDER BY rank LIMIT ?",
                (fts_query, *tag_params, limit),
            )
        except sqlite3.OperationalError:
            rows = []
        if rows:
            return self._knowledge_metadata_hits(rows)
        # FTS5 没有中文分词，整句 MATCH 基本命不中英文以外的长查询。
        # 先按整句子串兜底，再不中就把查询拆成词/三字窗逐项 LIKE 并打分。
        like = f"%{trimmed}%"
        rows = self._query(
            "SELECT path, title, content"
            " FROM knowledge_fts WHERE (title LIKE ? OR content LIKE ?)"
            + tag_filter + " ORDER BY rowid DESC LIMIT ?",
            (like, like, *tag_params, limit),
        )
        if rows:
            return self._knowledge_metadata_hits([
                {
                    "path": row["path"],
                    "title": row["title"],
                    "snippet": self._snippet_around(row.get("content") or "", [trimmed]),
                }
                for row in rows
            ])
        return self._knowledge_metadata_hits(self._search_documents_by_terms(trimmed, limit, tags=tags))

    @staticmethod
    def _knowledge_terms(query: str, max_terms: int = 24) -> list[str]:
        """把查询拆成可用于 LIKE 的词：英文/数字整段，中文取三字窗。"""
        parts = re.findall(r"[0-9A-Za-z_]+|[\u4e00-\u9fff]+", query)
        # 「是什么梗」「怎么办」「什么意思」这类疑问壳没有检索价值，
        # 留着会把「梗」字在整库里的命中全拉平，压掉真正的关键词。
        filler = (
            "是什么梗", "什么梗", "是什么", "什么意思", "怎么办", "怎么样",
            "为什么", "怎么", "如何", "请问", "一下", "吗", "呢", "啊",
        )
        for word in filler:
            parts = [part.replace(word, "") for part in parts]
        parts = [part for part in parts if part.strip()]
        terms: list[str] = []
        for part in parts:
            is_cjk = bool(re.match(r"[\u4e00-\u9fff]", part))
            if not is_cjk:
                # 英文/数字整段就是一个可检索的词
                candidates = [part]
            elif len(part) <= 6:
                # 短中文：整段 + 全部双字/三字片段。
                # 只给前后缀会漏掉中间词，例如「对方装懂怼」里的「对方装」。
                candidates = [part]
                for size in (2, 3):
                    candidates += [
                        part[i : i + size] for i in range(len(part) - size + 1)
                    ]
            else:
                candidates = [part]
                for size in (3, 4):
                    candidates += [
                        part[i : i + size] for i in range(len(part) - size + 1)
                    ]
            for candidate in candidates:
                if candidate and candidate not in terms:
                    terms.append(candidate)
        return terms[:max_terms]

    def _search_documents_by_terms(self, query: str, limit: int, *, tags: list[str] | None = None) -> list[dict[str, Any]]:
        terms = self._knowledge_terms(query)
        if not terms:
            return []
        clause = " OR ".join(["title LIKE ? OR content LIKE ?"] * len(terms))
        params: list[Any] = []
        for term in terms:
            params.extend([f"%{term}%", f"%{term}%"])
        tag_filter, tag_params = self._knowledge_tag_filter(tags)
        candidates = self._query(
            "SELECT path, title, substr(content, 1, 200) AS snippet, content"
            f" FROM knowledge_fts WHERE ({clause})" + tag_filter + " LIMIT 200",
            (*params, *tag_params),
        )
        if not candidates:
            return []
        # 打分：标题命中权重更高，长词命中比短词更有区分度。
        # 只数命中个数会让「对方」「什么」这类泛词把结果拉平，所以再按词长加权。
        scored = []
        for row in candidates:
            title = str(row.get("title") or "")
            content = str(row.get("content") or "")
            haystack = title + content
            score = 0.0
            longest = 0
            for term in terms:
                if term not in haystack:
                    continue
                longest = max(longest, len(term))
                score += 1.0
                if term in title:
                    score += 2.0
            score += longest * 0.5
            scored.append((score, -len(content), row))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        results = []
        for _, _, row in scored[:limit]:
            results.append(
                {
                    "path": row["path"],
                    "title": row["title"],
                    # 摘要截在命中词附近，比固定取开头 200 字更有用
                    "snippet": self._snippet_around(row.get("content") or "", terms),
                }
            )
        return results

    @staticmethod
    def _snippet_around(content: str, terms: list[str], radius: int = 60, size: int = 180) -> str:
        """截取命中词所在的那一行（必要时带上下各一行）。

        按字符窗口切会把表格行切成半句，模型读到「…型文。这些更新快 | 梗 | 意思 | |」
        这种碎片就判断不出结论，所以优先按整行返回。
        """
        lines = content.split("\n")
        hit = -1
        for term in terms:
            for idx, line in enumerate(lines):
                if term in line:
                    hit = idx
                    break
            if hit >= 0:
                break
        if hit >= 0:
            line = lines[hit]
            # 命中行特别长（整段没有换行）时退回字符窗口，否则命中词会被截掉
            if len(line) > 400:
                index = 0
                for term in terms:
                    found = line.find(term)
                    if found >= 0:
                        index = found
                        break
                start = max(0, index - radius)
                end = min(len(line), start + size)
                snippet = line[start:end].strip()
                if start > 0:
                    snippet = "…" + snippet
                if end < len(line):
                    snippet = snippet + "…"
                return snippet
            # 命中行本身可能很短（如单独的标题），前后各补一行上下文
            start = max(0, hit - 1)
            end = min(len(lines), hit + 2)
            picked = [line.strip() for line in lines[start:end] if line.strip()]
            return " / ".join(picked)
        # 没有行级命中时退回字符窗口
        index = 0
        for term in terms:
            found = content.find(term)
            if found >= 0:
                index = found
                break
        start = max(0, index - radius)
        end = start + size
        snippet = content[start:end].replace("\n", " ").strip()
        if start > 0:
            snippet = "…" + snippet
        if end < len(content):
            snippet = snippet + "…"
        return snippet

    def clear_documents(self) -> None:
        self.replace_documents([])

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.close()
            self._closed = True

    def __enter__(self) -> StateDB:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
