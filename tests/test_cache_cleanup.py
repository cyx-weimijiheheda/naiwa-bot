import os
import time
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from cache_cleanup import clear_files, describe
from search_control import SearchControl
from test_web_panel import make_panel, authed


def old(path: Path, text="cache"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    stamp = time.time() - 48 * 3600
    os.utime(path, (stamp, stamp))
    return path


def test_cleaning_is_categorized_age_limited_and_leaves_state_untouched(tmp_path):
    panel, bridge = make_panel(tmp_path)
    stale = old(tmp_path / "tmp" / "video_frames" / "frame.jpg")
    fresh = tmp_path / "tmp" / "fresh.png"; fresh.write_text("new")
    state = old(tmp_path / "tmp" / "state.db")
    voice = old(tmp_path / "voice_cache" / "voice.wav")
    source = old(tmp_path / "knowledge" / "source.md")
    pending = old(tmp_path / "outbox" / "pending.txt")
    current_log = old(tmp_path / "bridge.log")
    backup = old(tmp_path / "bridge.log.1")
    client = TestClient(panel.app)
    response = client.get("/api/cache", headers=authed(None))
    assert response.status_code == 200
    entries = {e["key"]: e for e in response.json()["categories"]}
    assert entries["media"]["count"] == 1
    assert entries["voice"]["count"] == 1
    assert entries["logs"]["count"] == 1
    result = client.post("/api/cache/clear", headers=authed(None), json={"categories": ["media", "logs"]})
    assert result.status_code == 200
    assert not stale.exists() and not backup.exists()
    assert all(p.exists() for p in [fresh, state, voice, source, pending, current_log])


def test_cache_cleanup_does_not_follow_symlinks(tmp_path):
    _, bridge = make_panel(tmp_path)
    target = old(tmp_path / "outside" / "keep.txt")
    root = tmp_path / "tmp"; root.mkdir()
    (root / "file-link.txt").symlink_to(target)
    (root / "directory-link").symlink_to(target.parent, target_is_directory=True)
    assert describe(bridge)["categories"][0]["count"] == 0
    assert clear_files(bridge, "media", 24)["removed"] == 0
    assert target.exists()


def test_bad_voice_directory_and_arbitrary_category_are_rejected(tmp_path):
    panel, bridge = make_panel(tmp_path, voice_cache_dir=str(tmp_path / "knowledge"))
    target = old(tmp_path / "knowledge" / "keep.md")
    client = TestClient(panel.app)
    response = client.post("/api/cache/clear", headers=authed(None), json={"categories": ["voice"]})
    assert response.status_code == 400
    assert target.exists()
    assert client.post("/api/cache/clear", headers=authed(None), json={"categories": ["../../knowledge"]}).status_code == 400


def test_cleanup_requires_auth_and_blocks_disk_while_busy(tmp_path):
    panel, bridge = make_panel(tmp_path)
    stale = old(tmp_path / "tmp" / "old.png")
    client = TestClient(panel.app)
    assert client.get("/api/cache").status_code == 401
    assert client.post("/api/cache/clear", json={"categories": ["media"]}).status_code == 401
    bridge.busy_users = {"10001"}
    result = client.post("/api/cache/clear", headers=authed(None), json={"categories": ["media"]})
    assert result.status_code == 409 and stale.exists()


def test_search_cache_can_clear_without_interrupting_searches(tmp_path):
    panel, bridge = make_panel(tmp_path)
    control = SearchControl({})
    control.cache[("alice", "text", "query")] = (time.monotonic() + 300, "result")
    control.inflight["running"] = object()
    bridge.agent = SimpleNamespace(_search_control=control)
    bridge.busy_users = {"10001"}
    result = TestClient(panel.app).post("/api/cache/clear", headers=authed(None), json={"categories": ["search"]})
    assert result.status_code == 200
    assert not control.cache and "running" in control.inflight


def test_invalid_retention_does_not_delete(tmp_path):
    panel, _ = make_panel(tmp_path)
    stale = old(tmp_path / "tmp" / "old.jpg")
    client = TestClient(panel.app)
    assert client.post("/api/cache/clear", headers=authed(None), json={"categories": ["media"], "older_than_hours": 0}).status_code == 422
    assert client.get("/api/cache?older_than_hours=0", headers=authed(None)).status_code == 400
    assert stale.exists()


def test_memory_and_sqlite_sidecars_are_never_cleaned(tmp_path):
    _, bridge = make_panel(tmp_path)
    keep = [old(tmp_path / "tmp" / name) for name in ["memory-10001.md", "memory.md", "state.db-wal", "state.db-shm"]]
    assert clear_files(bridge, "media", 24)["removed"] == 0
    assert all(path.exists() for path in keep)


def test_invalid_batch_does_not_partially_delete_valid_category(tmp_path):
    panel, _ = make_panel(tmp_path, voice_cache_dir=str(tmp_path / "knowledge"))
    stale = old(tmp_path / "tmp" / "old.jpg")
    client = TestClient(panel.app)
    response = client.post("/api/cache/clear", headers=authed(None), json={"categories": ["media", "voice"]})
    assert response.status_code == 400
    assert stale.exists()
