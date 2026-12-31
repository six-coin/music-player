"""自适应的参数、统计与设置项。"""

from __future__ import annotations

import pytest

from app.core.stats import SongStats
from app.models import Filter
from app.ui.manager.api import ManagerApi


def make_api(tmp_path) -> ManagerApi:
    return ManagerApi(config_dir=tmp_path)


def test_probability_matches_formula(tmp_path, music_factory):
    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.save()
    playlist = api.playlists.default()
    source = api.playlists.create("来源", "manual")
    source.entries = ["a" * 32]
    api.playlists.set_default_source(source.uid)
    # 100 条记录里跳过 50 次：0.95 × 50/100 = 0.475
    api.stats.save(playlist.uid, {"a" * 32: SongStats(records="1" * 50 + "0" * 50)})

    data = api.get_playlist_stats(playlist.uid)

    assert data["ok"] is True
    row = data["rows"][0]
    assert row["total"] == 100
    assert row["skips"] == 50
    assert row["rate"] == pytest.approx(0.5)
    assert row["probability"] == pytest.approx(0.475)


def test_min_plays_keeps_probability_at_zero(tmp_path, music_factory):
    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.save()
    playlist = api.playlists.default()
    source = api.playlists.create("来源", "manual")
    source.entries = ["a" * 32]
    api.playlists.set_default_source(source.uid)
    api.stats.save(playlist.uid, {"a" * 32: SongStats(records="1" * 10)})

    row = api.get_playlist_stats(playlist.uid)["rows"][0]

    assert row["total"] == 10
    assert row["probability"] == 0.0


def test_update_adaptation_sets_and_clears_overrides(tmp_path):
    api = make_api(tmp_path)
    playlist = api.playlists.default()

    api.update_adaptation(playlist.uid, {"enabled": True, "window": 50, "base": 0.8})

    adapt = api.playlists.get(playlist.uid).adaptation
    assert adapt.enabled is True
    assert adapt.window == 50
    assert adapt.base == pytest.approx(0.8)

    api.update_adaptation(playlist.uid, {"window": None})

    assert api.playlists.get(playlist.uid).adaptation.window is None


def test_update_adaptation_clamps_values(tmp_path):
    api = make_api(tmp_path)
    playlist = api.playlists.default()

    api.update_adaptation(
        playlist.uid, {"window": 99999, "min_plays": 99999, "base": 5, "skip_percent": 999}
    )

    adapt = api.playlists.get(playlist.uid).adaptation
    assert adapt.window == 1000
    assert adapt.min_plays == 1000
    assert adapt.base == pytest.approx(0.99)
    assert adapt.skip_percent == 100


def test_reset_stats_single_and_all(tmp_path, music_factory):
    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.upsert_music(music_factory("b"))
    api.library.save()
    playlist = api.playlists.default()
    api.stats.save(
        playlist.uid,
        {"a" * 32: SongStats(records="10"), "b" * 32: SongStats(records="01")},
    )

    api.reset_stats(playlist.uid, "a" * 32)
    assert "a" * 32 not in api.stats.load(playlist.uid)
    assert "b" * 32 in api.stats.load(playlist.uid)

    api.reset_stats(playlist.uid, "")
    assert api.stats.load(playlist.uid) == {}


def test_music_stats_uses_default_playlist_only(tmp_path, music_factory):
    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.save()
    default = api.playlists.default()
    other = api.playlists.create("另一个", "manual")
    other.entries = ["a" * 32]
    api.playlists.set_default_source(other.uid)
    api.stats.save(default.uid, {"a" * 32: SongStats(records="1" * 50 + "0" * 50, auto_skipped=2)})
    api.stats.save(other.uid, {"a" * 32: SongStats(records="0" * 10)})

    data = api.get_music_stats("a" * 32)

    assert data["ok"] is True
    assert data["playlist"]["uid"] == default.uid
    assert data["in_playlist"] is True
    assert data["total"] == 100
    assert data["skips"] == 50
    assert data["auto_skipped"] == 2
    assert data["probability"] == pytest.approx(0.475)


def test_music_stats_reports_when_not_in_default_playlist(tmp_path, music_factory):
    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.upsert_music(music_factory("b"))
    api.library.save()
    source = api.playlists.create("来源", "filter")
    source.filters = [Filter(mode="include", target="music", values=["b" * 32])]
    api.playlists.set_default_source(source.uid)
    api.playlists.save()

    data = api.get_music_stats("a" * 32)

    assert data["ok"] is True
    assert data["in_playlist"] is False
    assert data["total"] == 0


def test_weighted_default_playlist_uses_all_possible_songs(tmp_path, music_factory, monkeypatch):
    """权重不足 1 的歌这一轮可能没被抽中，但它仍然属于默认歌单，统计行也要列出来。"""
    import random

    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.upsert_music(music_factory("b"))
    api.library.save()
    source = api.playlists.create("权重", "weighted")
    source.filters = [
        Filter(target="all", weight=0.5),
        Filter(target="music", values=["b" * 32], weight=2.5),
    ]
    api.playlists.set_default_source(source.uid)
    api.playlists.save()
    default = api.playlists.default()
    api.stats.save(
        default.uid,
        {"a" * 32: SongStats(records="10"), "b" * 32: SongStats(records="01")},
    )
    # 小数部分一律不中：a 的权重 0.5 出现 0 次，b 的权重 3.0 出现 3 次。
    monkeypatch.setattr(random, "random", lambda: 0.99)
    assert api.playlists.resolve(default.uid, api.library).md5s == ["b" * 32] * 3

    stats = api.get_music_stats("a" * 32)
    assert stats["in_playlist"] is True
    assert stats["total"] == 2
    assert stats["skips"] == 1

    rows = api.get_playlist_stats(default.uid)["rows"]
    assert [row["md5"] for row in rows] == ["a" * 32, "b" * 32]
    assert [row["total"] for row in rows] == [2, 2]


def test_corrupt_stats_file_degrades_and_heals(tmp_path, music_factory):
    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.save()
    default = api.playlists.default()
    source = api.playlists.create("来源", "manual")
    source.entries = ["a" * 32]
    api.playlists.set_default_source(source.uid)
    api.playlists.save()
    path = api.stats.path_for(default.uid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ not json", encoding="utf-8")

    assert api.stats.summary(default.uid) == {}
    stats = api.get_playlist_stats(default.uid)
    assert stats["ok"] is True
    assert stats["rows"][0]["total"] == 0
    assert api.get_music_stats("a" * 32)["ok"] is True

    api.stats.record(default.uid, "a" * 32, True, 100)
    assert api.stats.load(default.uid)["a" * 32].records == "1"


def test_integrity_fix_heals_corrupt_stats_file(tmp_path, music_factory):
    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.save()
    default = api.playlists.default()
    path = api.stats.path_for(default.uid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{ not json", encoding="utf-8")

    report = api.run_integrity()
    assert any(section["key"] == "stats_residue" for section in report["sections"])

    api.fix_issues("stats_residue")
    assert api.stats.load(default.uid) == {}


def test_music_stats_for_unknown_song(tmp_path):
    api = make_api(tmp_path)

    assert api.get_music_stats("f" * 32)["ok"] is False


def test_update_settings_clamps_volume(tmp_path):
    api = make_api(tmp_path)

    api.update_settings({"player": {"volume": 2.5}})
    assert api.settings.get("player", "volume") == 1.0

    api.update_settings({"player": {"volume": 0.3}})
    assert api.settings.get("player", "volume") == pytest.approx(0.3)


def test_set_theme_and_snapshot(tmp_path):
    api = make_api(tmp_path)

    state = api.set_theme("dark")

    assert api.settings.get("common", "theme") == "dark"
    assert state["theme"] == "dark"

    api.set_theme("紫色的")
    assert api.settings.get("common", "theme") == "dark"


def test_clear_all_stats(tmp_path, music_factory):
    api = make_api(tmp_path)
    api.library.upsert_music(music_factory("a"))
    api.library.save()
    playlist = api.playlists.default()
    api.stats.save(playlist.uid, {"a" * 32: SongStats(records="1")})

    api.clear_all_stats()

    assert not api.stats.path_for(playlist.uid).exists()


def test_snapshot_carries_status(tmp_path):
    api = make_api(tmp_path)

    status = api.get_state()["status"]

    assert "ffmpeg" in status
    assert status["data_dir"] == str(tmp_path)
    assert status["program_dir"]
