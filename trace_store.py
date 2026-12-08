"""按轮次持久化运行轨迹；正文不放在摘要接口中，展开时再读取。"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS trace_turns (
 id INTEGER PRIMARY KEY AUTOINCREMENT, turn_id TEXT NOT NULL UNIQUE,
 scope TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL,
 started_at REAL NOT NULL, ended_at REAL, updated_event_id INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS trace_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, turn_id TEXT NOT NULL,
 kind TEXT NOT NULL, created_at REAL NOT NULL, call_id TEXT NOT NULL DEFAULT '',
 summary TEXT NOT NULL DEFAULT '', payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trace_scope ON trace_turns(scope, id);
CREATE INDEX IF NOT EXISTS trace_updates ON trace_turns(updated_event_id);
CREATE INDEX IF NOT EXISTS trace_event_turn ON trace_events(turn_id, id);
CREATE TABLE IF NOT EXISTS trace_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT OR IGNORE INTO trace_meta VALUES ('generation', 'initial');
"""


def encode(value: Any) -> str:
    def default(item):
        if hasattr(item, "model_dump"):
            return item.model_dump(mode="json")
        if isinstance(item, bytes):
            return {"bytes": len(item)}
        return str(item)

    return json.dumps(value, ensure_ascii=False, default=default)


class TraceStore:
    def __init__(self, db):
        self.db = db

    def begin(self, scope: str, source: str = "conversation") -> str:
        ident = uuid.uuid4().hex
        with self.db._lock:
            self.prune()
            self.db._execute(
                "INSERT INTO trace_turns(turn_id,scope,source,status,started_at) VALUES (?,?,?,'running',?)",
                (ident, scope, source, time.time()),
            )
            self.event(ident, "turn_start", "开始处理", {"source": source})
        return ident

    def event(self, turn_id: str, kind: str, summary: str = "", payload=None, call_id: str = "") -> int:
        with self.db._lock:
            # 删除/清空之后，在途的工具不能把正文写回孤立事件。
            if not self.db._query("SELECT 1 FROM trace_turns WHERE turn_id=?", (turn_id,)):
                return 0
            ident = self.db._execute(
                "INSERT INTO trace_events(turn_id,kind,created_at,call_id,summary,payload) VALUES (?,?,?,?,?,?)",
                (turn_id, kind, time.time(), call_id, summary, encode(payload if payload is not None else {})),
            )
            self.db._execute("UPDATE trace_turns SET updated_event_id=? WHERE turn_id=?", (ident, turn_id))
            return ident

    def finish(self, turn_id: str, status: str) -> None:
        with self.db._lock:
            self.event(turn_id, "turn_end", "处理结束", {"status": status})
            self.db._execute("UPDATE trace_turns SET status=?,ended_at=? WHERE turn_id=?", (status, time.time(), turn_id))

    def generation(self) -> str:
        return self.db._query("SELECT value FROM trace_meta WHERE key='generation'")[0]["value"]

    def delete(self, scope: str | None = None, *, member: str | None = None) -> None:
        with self.db._lock:
            if scope is None:
                ids = [row["turn_id"] for row in self.db._query("SELECT turn_id FROM trace_turns")]
            elif member:
                # 一轮可能合并多位成员；整轮删除，避免工具输出留下该成员的信息。
                ids = [row["turn_id"] for row in self.db._query(
                    "SELECT DISTINCT t.turn_id FROM trace_turns t JOIN trace_events e ON e.turn_id=t.turn_id "
                    "WHERE t.scope=? AND e.kind='message' AND json_extract(e.payload,'$.user_id')=?", (scope, member))]
            else:
                ids = [row["turn_id"] for row in self.db._query("SELECT turn_id FROM trace_turns WHERE scope=?", (scope,))]
            for ident in ids:
                self.db._conn.execute("DELETE FROM trace_events WHERE turn_id=?", (ident,))
                self.db._conn.execute("DELETE FROM trace_turns WHERE turn_id=?", (ident,))
            self.db._conn.execute("UPDATE trace_meta SET value=? WHERE key='generation'", (uuid.uuid4().hex,))
            self.db._conn.commit()

    def prune(self) -> None:
        # 只清理已结束的完整轮次，运行中的调用不会因保留上限消失。
        with self.db._lock:
            self.db._conn.execute(
                "DELETE FROM trace_events WHERE turn_id IN (SELECT turn_id FROM trace_turns WHERE status<>'running' AND "
                "(started_at<? OR id NOT IN (SELECT id FROM trace_turns ORDER BY id DESC LIMIT 5000)))", (time.time() - 7 * 86400,))
            deleted = self.db._conn.execute("DELETE FROM trace_turns WHERE status<>'running' AND NOT EXISTS "
                                           "(SELECT 1 FROM trace_events e WHERE e.turn_id=trace_turns.turn_id)").rowcount
            if deleted:
                self.db._conn.execute("UPDATE trace_meta SET value=? WHERE key='generation'", (uuid.uuid4().hex,))
            self.db._conn.commit()

    def recover_interrupted(self) -> None:
        for row in self.db._query("SELECT turn_id FROM trace_turns WHERE status='running'"):
            self.event(row["turn_id"], "error", "进程重启，上一轮处理已中断", {"type": "ProcessRestart"})
            self.finish(row["turn_id"], "interrupted")

    def detail(self, turn_id: str) -> dict | None:
        rows = self.db._query("SELECT * FROM trace_turns WHERE turn_id=?", (turn_id,))
        if not rows:
            return None
        turn = rows[0]
        events = self.db._query("SELECT * FROM trace_events WHERE turn_id=? ORDER BY id", (turn_id,))
        for event in events:
            event["payload"] = json.loads(event["payload"])
        turn["events"] = events
        return turn

    def listing(self, scopes: set[str], *, after: int = 0, before: int = 0, limit: int = 40, query: str = "", level: str = "") -> dict:
        limit = max(1, min(100, limit))
        condition = "scope IN (" + ",".join("?" for _ in scopes) + ")" if scopes else "0"
        params: list[Any] = sorted(scopes)
        if after:
            condition += " AND updated_event_id>?"
            params.append(after)
        if before:
            condition += " AND id<?"
            params.append(before)
        if query:
            condition += " AND EXISTS (SELECT 1 FROM trace_events e WHERE e.turn_id=trace_turns.turn_id AND (e.summary LIKE ? OR e.payload LIKE ?))"
            params.extend([f"%{query}%"] * 2)
        if level in {"WARNING", "ERROR", "CRITICAL"}:
            levels = ["WARNING", "ERROR", "CRITICAL"] if level == "WARNING" else ["ERROR", "CRITICAL"] if level == "ERROR" else ["CRITICAL"]
            extra = " OR e.kind IN ('tool_error','action_error','error') OR (e.kind='delivery' AND json_extract(e.payload,'$.status') IN ('failed','unknown'))" if level != "CRITICAL" else ""
            condition += " AND EXISTS (SELECT 1 FROM trace_events e WHERE e.turn_id=trace_turns.turn_id AND (json_extract(e.payload,'$.level') IN (" + ",".join("?" for _ in levels) + ")" + extra + "))"
            params.extend(levels)
        order = "updated_event_id" if after else "id DESC"
        rows = self.db._query("SELECT * FROM trace_turns WHERE " + condition + " ORDER BY " + order + " LIMIT ?", (*params, limit + 1))
        more = len(rows) > limit
        rows = rows[:limit]
        cursor = max((r["updated_event_id"] for r in rows), default=after)
        if not more:
            cursor = max(cursor, self.db._query("SELECT COALESCE(MAX(id),0) AS n FROM trace_events")[0]["n"])
        for row in rows:
            # 在 SQLite 内只投影元数据，列表不读取/传输正文、参数或工具结果。
            events = self.db._query(
                "SELECT id,kind,created_at,call_id,"
                "json_extract(payload,'$.role') AS role,json_extract(payload,'$.name') AS name,"
                "json_extract(payload,'$.status') AS status,length(json_extract(payload,'$.text')) AS length,"
                "json_extract(payload,'$.duration_ms') AS duration_ms,"
                "json_extract(payload,'$.tag') AS tag,json_extract(payload,'$.level') AS level "
                "FROM trace_events WHERE turn_id=? ORDER BY id", (row["turn_id"],))
            messages, deliveries, tools, steps = [], [], {}, []
            for event in events:
                kind = event["kind"]
                steps.append({key: event[key] for key in ("id", "kind", "created_at", "call_id", "tag", "level")})
                if kind in ("message", "delivery"):
                    item = {key: event[key] for key in ("id", "kind", "created_at", "call_id", "role", "name", "status", "length")}
                    item["length"] = item["length"] or 0
                    item["status"] = item["status"] or "received"
                    (messages if kind == "message" else deliveries).append(item)
                elif kind.startswith(("tool_", "action_")):
                    key = event["call_id"]
                    previous = tools.get(key, {})
                    tools[key] = {"call_id": key, "name": event["name"] or previous.get("name", "未记录"),
                                  "provider": "qq" if kind.startswith("action") else "model",
                                  "status": event["status"] or "running", "duration_ms": event["duration_ms"]}
            row.update(messages=messages, deliveries=deliveries, tools=list(tools.values()), steps=steps)
            if row["status"] != "running":
                for tool in row["tools"]:
                    if tool["status"] == "running":
                        tool["status"] = "interrupted"
        rows.sort(key=lambda row: row["id"])
        return {"turns": rows, "cursor": cursor, "has_more": more,
                "oldest": min((r["id"] for r in rows), default=before), "generation": self.generation()}
