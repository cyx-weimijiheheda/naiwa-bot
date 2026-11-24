"""仅清理固定缓存类别；不接受任意路径，不跟随符号链接。"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

CATEGORIES = {
    "media": ("临时媒体", "图片下载、视频抽帧和临时接收文件"),
    "voice": ("语音缓存", "语音合成生成的临时音频"),
    "logs": ("轮转日志备份", "仅数字编号的日志备份，保留正在写入的日志"),
    "search": ("联网搜索缓存", "立即清除内存中的搜索结果，不中断进行中的搜索"),
}


def is_busy(bridge: Any) -> bool:
    if getattr(bridge, "busy_users", set()) or getattr(bridge, "buffers", {}):
        return True
    if any(not task.done() for task in list(getattr(bridge, "buffer_tasks", {}).values())):
        return True
    if any(lock.locked() for lock in list(getattr(bridge, "user_locks", {}).values())):
        return True
    manager = getattr(bridge, "task_manager", None)
    return bool(manager and any(task.get("status") == "running" for task in manager.list_tasks()))


def _path(value: Any, base: Path) -> Path:
    path = Path(str(value)).expanduser()
    return path if path.is_absolute() else base / path


def candidates(bridge: Any, category: str, older_than_hours: int) -> tuple[list[Path], str]:
    if category not in CATEGORIES:
        raise ValueError("未知缓存类别")
    if not 1 <= older_than_hours <= 8760:
        raise ValueError("文件缓存保留时间必须在 1–8760 小时之间")
    if category == "search":
        return [], ""
    base = Path(bridge.bridge_dir).resolve()
    data = _path(bridge.cfg.get("data_dir") or "data", base).resolve()
    if category == "logs":
        log = _path(bridge.cfg.get("log_file") or data / "bridge.log", base)
        if not log.parent.is_dir() or log.parent.is_symlink():
            return [], ""
        paths = [p for p in log.parent.iterdir() if re.fullmatch(re.escape(log.name) + r"\.\d+(?:\.gz)?", p.name)]
    else:
        root = base / "tmp" if category == "media" else _path(bridge.cfg.get("voice_cache_dir") or data / "voice_cache", base)
        resolved = root.resolve()
        blocked = [base / name for name in (".git", "knowledge", "prompts", "channels", "inbox", "outbox", "tests", "tools", "skills", "plugins")]
        if root.is_symlink() or resolved != root.absolute() or resolved in {base, data} or any(resolved.is_relative_to(path) for path in blocked):
            return [], "目录不是独立缓存目录，已禁止清理"
        if not (resolved.is_relative_to(base) or resolved.is_relative_to(data)):
            return [], "缓存目录位于项目及数据目录之外，请手动管理"
        paths = []
        if root.is_dir():
            for parent, dirs, files in os.walk(root, followlinks=False):
                dirs[:] = [name for name in dirs if not name.startswith(".") and not (Path(parent) / name).is_symlink()]
                paths.extend(Path(parent) / name for name in files)
    protected = {
        _path(bridge.cfg[key], base).resolve()
        for key in ("memory_db", "state_db_file", "sessions_file", "persona_memory_file", "timetable_file", "_config_path", "log_file")
        if bridge.cfg.get(key)
    }
    protected.add((base / "config.json").resolve())
    cutoff = time.time() - older_than_hours * 3600
    result = []
    for path in paths:
        try:
            if path.is_symlink() or not path.is_file() or path.name.startswith("."):
                continue
            if path.name == "memory.md" or re.fullmatch(r"memory-.*\.md", path.name):
                continue
            if path.name.endswith((".db-wal", ".db-shm", ".sqlite-wal", ".sqlite-shm", ".sqlite3-wal", ".sqlite3-shm")):
                continue
            if path.resolve() in protected or path.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
                continue
            stat = path.stat(follow_symlinks=False)
            if stat.st_mtime <= cutoff:
                result.append(path)
        except OSError:
            continue
    return result, ""


def describe(bridge: Any, older_than_hours: int = 24) -> dict:
    entries = []
    for key, (label, description) in CATEGORIES.items():
        files, reason = candidates(bridge, key, older_than_hours)
        if key == "search":
            controller = getattr(getattr(bridge, "agent", None), "_search_control", None)
            values = list(controller.cache.values()) if controller else []
            count = len(values)
            size = sum(len(str(value[1]).encode("utf-8")) for value in values)
        else:
            count, size = 0, 0
            for path in files:
                try:
                    size += path.stat(follow_symlinks=False).st_size
                    count += 1
                except OSError:
                    continue
        entries.append({"key": key, "label": label, "description": description, "count": count,
                        "bytes": size, "available": not reason, "reason": reason})
    return {"categories": entries, "older_than_hours": older_than_hours, "busy": is_busy(bridge)}


def clear_files(bridge: Any, category: str, older_than_hours: int) -> dict:
    files, reason = candidates(bridge, category, older_than_hours)
    if reason:
        raise ValueError(reason)
    removed, size, failed = 0, 0, 0
    # Recheck each file at deletion time; do not reuse stale browser inventories.
    cutoff = time.time() - older_than_hours * 3600
    for path in files:
        try:
            base = Path(bridge.bridge_dir).resolve()
            if path.is_symlink() or any(parent.is_symlink() for parent in path.parents if parent != base):
                continue
            stat = path.stat(follow_symlinks=False)
            if stat.st_mtime > cutoff:
                continue
            path.unlink()
            removed += 1
            size += stat.st_size
        except OSError:
            failed += 1
    return {"key": category, "removed": removed, "bytes": size, "failed": failed}
