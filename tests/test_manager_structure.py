"""管理器拆分后的结构约定：快照缓存、锁外回收站与服务组合。"""

from __future__ import annotations

import threading

from app import paths
from app.core import integrity, source
from app.ui.manager.api import ManagerApi
from app.ui.manager.pomodoro_api import ManagerPomodoroApi
from app.ui.player.api import PlayerApi
from app.ui.player.pomodoro_api import PlayerPomodoroApi


def _music_state_ready(api: ManagerApi, factory, char: str = "a") -> str:
    music = factory(char)
    api.library.upsert_music(music)
    api.library.save()
    return music.md5


# ---------- 快照扫描缓存 ----------


def test_snapshot_reuses_disk_scan_until_library_changes(tmp_path, music_factory, monkeypatch):
    api = ManagerApi(config_dir=tmp_path)
    _music_state_ready(api, music_factory)
    calls = {"missing": 0, "orphan": 0}
    real_missing = api.library.missing_files
    real_orphan = integrity.orphan_paths

    def counted_missing():
        calls["missing"] += 1
        return real_missing()

    def counted_orphan(library):
        calls["orphan"] += 1
        return real_orphan(library)

    monkeypatch.setattr(api.library, "missing_files", counted_missing)
    monkeypatch.setattr(integrity, "orphan_paths", counted_orphan)

    api.get_state()
    api.get_state()
    api.get_state()
    assert calls == {"missing": 1, "orphan": 1}

    # 内存库变了（修订号自增）就要重新扫
    api.library.upsert_music(music_factory("b"))
    api.get_state()
    assert calls["missing"] == 2
    assert calls["orphan"] == 2

    # 音乐目录里出现新文件（目录签名变化）也要重新扫孤儿
    paths.MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    (paths.MUSIC_DIR / ("f" * 32 + ".mp3")).write_bytes(b"x")
    api.get_state()
    assert calls["orphan"] == 3
    assert calls["missing"] == 3  # 目录签名变了，整份磁盘扫描一起重算


def test_playlist_count_cache_refreshes_when_playlist_changes(tmp_path, music_factory):
    api = ManagerApi(config_dir=tmp_path)
    song = _music_state_ready(api, music_factory)
    playlist = api.playlists.create("手动", "manual")
    api.playlists.save()
    assert next(item for item in api.get_state()["playlists"] if item["uid"] == playlist.uid)[
        "count"
    ] == 0

    api.add_playlist_songs(playlist.uid, [song])
    state = api.get_state()
    assert next(item for item in state["playlists"] if item["uid"] == playlist.uid)["count"] == 1


# ---------- 回收站移出库锁 ----------


def test_delete_musics_recycles_outside_library_lock(tmp_path, music_factory, monkeypatch):
    api = ManagerApi(config_dir=tmp_path)
    song = _music_state_ready(api, music_factory)
    seen: dict[str, object] = {}

    def fake_recycle(pending):
        result = {}

        def worker():
            result["state"] = api.get_state()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join(1.0)
        seen["state"] = result.get("state")
        return len(pending)

    monkeypatch.setattr(source, "recycle_files", fake_recycle)

    state = api.delete_musics([song])

    assert seen.get("state") is not None, "回收站操作期间仍持有库锁"
    assert song not in api.library.musics
    assert state["ok"] is True


def test_fix_issues_recycles_orphans_outside_library_lock(tmp_path, music_factory, monkeypatch):
    api = ManagerApi(config_dir=tmp_path)
    _music_state_ready(api, music_factory)
    paths.MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    orphan = paths.MUSIC_DIR / ("f" * 32 + ".mp3")
    orphan.write_bytes(b"x")
    seen: dict[str, object] = {}

    def fake_recycle(file):
        result = {}

        def worker():
            result["state"] = api.get_state()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join(1.0)
        seen["state"] = result.get("state")
        return True

    monkeypatch.setattr("app.ui.manager.services.tasks.recycle.recycle", fake_recycle)

    state = api.fix_issues("orphan_file")

    assert seen.get("state") is not None, "回收孤儿文件期间仍持有库锁"
    assert state["fixed"]["orphan_file"] == 1


# ---------- 番茄钟组合对象 ----------


def test_pomodoro_services_are_composed_and_fully_forwarded(tmp_path):
    manager = ManagerApi(config_dir=tmp_path / "manager")
    player = PlayerApi(config_dir=tmp_path / "player")

    assert isinstance(manager.pomodoro_api, ManagerPomodoroApi)
    assert isinstance(player.pomodoro_api, PlayerPomodoroApi)
    assert not isinstance(manager, ManagerPomodoroApi)
    assert not isinstance(player, PlayerPomodoroApi)

    for api, service in ((manager, manager.pomodoro_api), (player, player.pomodoro_api)):
        internal = {"host", "active", "selected", "snapshot", "load", "running", "clear_selected"}
        for name in dir(service):
            if name.startswith("_") or name in internal:
                continue
            attr = getattr(service, name)
            if not callable(attr):
                continue
            forwarded = getattr(api, name, None)
            assert callable(forwarded), f"{type(api).__name__} 缺少转发方法 {name}"
