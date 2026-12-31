"""JS 桥：快照结构、非法参数、不写库、令牌一致。"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest

from app import paths
from app.core.stats import SongStats
from app.settings import defaults
from app.ui.player.api import PlayerApi

UID = "d" * 32
SOURCE_UID = "c" * 32


def md5(char: str) -> str:
    return char * 32


def merge(base: dict, patch: dict) -> dict:
    result = json.loads(json.dumps(base))
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = value
    return result


def write_config(
    tmp_path: Path,
    entries: tuple[str, ...] = ("a", "b", "c"),
    extra: tuple[str, ...] = (),
    adaptation: bool = True,
    patch: dict | None = None,
    playlist_adaptation: dict | None = None,
) -> None:
    chars = [*entries, *extra]
    musics = [
        {
            "md5": md5(char),
            "names": [f"Song {char}"],
            "authors": [],
            "tags": [],
            "ext": "mp3",
            "duration_ms": 100_000,
        }
        for char in chars
    ]
    library = {"version": 1, "authors": [], "tag_groups": [], "musics": musics}
    playlists = {
        "version": 1,
        "default_uid": UID,
        "items": [
            {
                "uid": UID,
                "name": None,
                "builtin": True,
                "kind": "default",
                "source_uid": SOURCE_UID,
                "entries": [],
                "filters": [],
                "adaptation": {"enabled": adaptation, **(playlist_adaptation or {})},
            },
            {
                "uid": SOURCE_UID,
                "name": "来源",
                "builtin": False,
                "kind": "manual",
                "source_uid": None,
                "entries": [md5(char) for char in entries],
                "filters": [],
                "adaptation": {"enabled": False},
                "hidden_in_player": True,
            },
        ],
    }
    settings = defaults()
    settings["player"]["order"] = "list_loop"
    if patch:
        settings = merge(settings, patch)

    (tmp_path / "library.json").write_text(
        json.dumps(library, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "playlists.json").write_text(
        json.dumps(playlists, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "settings.json").write_text(
        json.dumps(settings, ensure_ascii=False), encoding="utf-8"
    )
    for char in chars:
        path = paths.music_path(md5(char), "mp3")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake")


@pytest.fixture
def api(tmp_path):
    write_config(tmp_path)
    player = PlayerApi(config_dir=tmp_path)
    yield player
    player.close()


def test_snapshot_shape(api):
    data = api.get_state()

    assert data["ok"] is True
    assert data["language"] == "zh-CN"
    assert data["playlists"] == [{"uid": UID, "title": "默认歌单", "count": 3, "active": False}]
    assert data["track"] is None
    assert data["empty"] == "no_selection"
    assert data["command"] is None
    assert data["transport"] == {"playing": False, "can_prev": False, "can_next": False}


def test_select_playlist_starts_playing(api):
    data = api.select_playlist(UID)

    assert data["track"]["md5"] == md5("a")
    assert data["track"]["missing"] is False
    assert data["transport"]["playing"] is True
    assert data["command"]["kind"] == "load"
    assert data["command"]["autoplay"] is True
    assert data["command"]["url"].startswith("http://127.0.0.1:")
    assert data["empty"] is None


def test_selecting_the_same_playlist_is_a_noop(api):
    first = api.select_playlist(UID)
    seq = first["command"]["seq"]

    second = api.select_playlist(UID)

    assert second["track"]["md5"] == first["track"]["md5"]
    assert second["command"]["seq"] == seq


def test_queue_snapshot_has_three_states(api):
    data = api.select_playlist(UID)

    assert [(item["md5"], item["state"]) for item in data["queue"]["items"]] == [
        (md5("a"), "current"),
        (md5("b"), "upcoming"),
        (md5("c"), "upcoming"),
    ]
    assert "more" not in data["queue"]

    data = api.next_track(md5("a"), 1000)
    assert [item["state"] for item in data["queue"]["items"]] == [
        "played",
        "current",
        "upcoming",
    ]


def test_previous_does_not_record(api, tmp_path):
    api.select_playlist(UID)
    api.next_track(md5("a"), 1000)  # 只有这一步记账
    api.prev_track(md5("b"), 1000)

    stats = json.loads((tmp_path / "stats" / f"{UID}.json").read_text(encoding="utf-8"))
    assert set(stats["songs"]) == {md5("a")}


def test_jump_does_not_record(api, tmp_path):
    api.select_playlist(UID)
    api.jump_to(md5("c"), 1000)

    assert not (tmp_path / "stats" / f"{UID}.json").exists()


def test_player_leaves_library_untouched(api, tmp_path):
    before = (
        (tmp_path / "library.json").read_bytes(),
        (tmp_path / "playlists.json").read_bytes(),
    )

    api.select_playlist(UID)
    api.next_track(md5("a"), 1000)
    api.set_mode("repeat_one")
    api.jump_to(md5("c"), 2000)
    api.track_ended(md5("c"), 1000)
    api.set_volume(0.4)
    api.close()

    after = (
        (tmp_path / "library.json").read_bytes(),
        (tmp_path / "playlists.json").read_bytes(),
    )
    assert before == after


def test_invalid_arguments_do_not_raise(api):
    assert api.select_playlist(123)["ok"] is True
    assert api.set_mode("nope")["ok"] is True
    assert api.jump_to(None)["ok"] is True
    assert api.report_position("x") == {"ok": True}
    assert api.set_volume("x") == {"ok": False}
    assert api.track_ended(None, None)["ok"] is True


def test_volume_is_clamped_and_persisted(api, tmp_path):
    api.set_volume(2)
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["player"]["volume"] == 1.0

    api.set_volume(-3)
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["player"]["volume"] == 0.0


def test_patch_player_keeps_other_sections(api, tmp_path):
    path = tmp_path / "settings.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["common"]["theme"] = "dark"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    api.set_volume(0.5)

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["common"]["theme"] == "dark"
    assert saved["player"]["volume"] == 0.5


def test_track_ended_records_a_zero(api, tmp_path):
    api.select_playlist(UID)
    api.track_ended(md5("a"), 900)

    stats = json.loads((tmp_path / "stats" / f"{UID}.json").read_text(encoding="utf-8"))
    assert stats["songs"][md5("a")]["records"] == "0"


def test_track_ended_advances(api):
    api.select_playlist(UID)
    data = api.track_ended(md5("a"), 900)

    assert data["track"]["md5"] == md5("b")


def test_stale_ended_event_is_ignored(api):
    api.select_playlist(UID)
    data = api.track_ended(md5("f"), 900)

    assert data["track"]["md5"] == md5("a")


def test_manual_skip_records_a_one(api, tmp_path):
    api.select_playlist(UID)
    api.next_track(md5("a"), 1000)

    stats = json.loads((tmp_path / "stats" / f"{UID}.json").read_text(encoding="utf-8"))
    assert stats["songs"][md5("a")]["records"] == "1"


def test_no_stats_when_adaptation_is_off(tmp_path):
    write_config(tmp_path, adaptation=False)
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        player.next_track(md5("a"), 1000)
        assert not (tmp_path / "stats" / f"{UID}.json").exists()
    finally:
        player.close()


def test_queue_visible_persists(tmp_path):
    write_config(tmp_path)
    first = PlayerApi(config_dir=tmp_path)
    try:
        first.set_queue_visible(False)
    finally:
        first.close()

    second = PlayerApi(config_dir=tmp_path)
    try:
        assert second.get_state()["queue"]["visible"] is False
    finally:
        second.close()


def test_remember_progress_false_writes_zero(tmp_path):
    write_config(tmp_path, patch={"player": {"remember_progress": False}})
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        player.report_position(5000)
    finally:
        player.close()

    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["player"]["last_position_ms"] == 0


def test_pick_loop_song_outside_the_playlist(tmp_path):
    write_config(tmp_path, extra=("e",))
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        data = player.pick_loop_song(md5("e"))

        assert data["mode"] == "repeat_one"
        assert data["track"]["md5"] == md5("e")
        assert data["queue"]["pinned"] == "Song e"

        back = player.set_mode("list_loop")
        assert back["track"]["md5"] == md5("a")
        assert back["queue"]["pinned"] is None
    finally:
        player.close()


def test_track_failed_moves_to_the_next(api):
    api.select_playlist(UID)
    data = api.track_failed(md5("a"), "media")

    assert data["track"]["md5"] == md5("b")
    assert data["notice"]["text"].startswith("Song a")


def test_list_songs_searches_names(api):
    api.select_playlist(UID)
    result = api.list_songs("song b")

    assert [item["md5"] for item in result["items"]] == [md5("b")]
    assert result["items"][0]["in_playlist"] is True


def test_ui_tokens_match():
    def names(text: str) -> set[str]:
        block = text.split(":root {", 1)[1].split("}", 1)[0]
        return set(re.findall(r"(--[\w-]+)\s*:", block))

    manager = (paths.UI_MANAGER_DIR / "styles.css").read_text(encoding="utf-8")
    player = (paths.UI_PLAYER_DIR / "styles.css").read_text(encoding="utf-8")
    assert names(manager) == names(player)


# ---------- 总播放次数 ----------


def total_of(tmp_path, char: str) -> int:
    path = tmp_path / "totals.json"
    if not path.exists():
        return 0
    return json.loads(path.read_text(encoding="utf-8"))["songs"].get(md5(char), 0)


def test_natural_end_counts_a_total_play(api, tmp_path):
    api.select_playlist(UID)
    api.track_ended(md5("a"), 900)

    assert total_of(tmp_path, "a") == 1


def test_short_skip_does_not_count_a_total_play(api, tmp_path):
    """默认阈值 70%：100 秒的歌播了 10 秒就切走，自适应记一次跳过，总播放不动。"""
    api.select_playlist(UID)
    api.next_track(md5("a"), 10_000)

    assert total_of(tmp_path, "a") == 0


def test_skip_after_the_playlist_threshold_counts(api, tmp_path):
    """播放到 70% 就切走也算一次总播放。"""
    api.select_playlist(UID)
    api.next_track(md5("a"), 70_000)

    assert total_of(tmp_path, "a") == 1


def test_total_plays_ignore_the_adaptation_switch(tmp_path):
    write_config(tmp_path, adaptation=False)
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        player.track_ended(md5("a"), 900)
    finally:
        player.close()

    assert not (tmp_path / "stats" / f"{UID}.json").exists()
    assert total_of(tmp_path, "a") == 1


def test_total_plays_ignore_the_debug_switch(tmp_path):
    write_config(tmp_path, patch={"common": {"debug": True}})
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        player.track_ended(md5("a"), 900)
    finally:
        player.close()

    assert not (tmp_path / "stats" / f"{UID}.json").exists()
    assert total_of(tmp_path, "a") == 1


def test_playlist_threshold_applies_in_the_playlist(tmp_path):
    """歌单自己把阈值设成 90%：100 秒的歌播 71 秒切走还不算播过。"""
    write_config(tmp_path, playlist_adaptation={"skip_percent": 90})
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        player.next_track(md5("a"), 71_000)
    finally:
        player.close()

    assert total_of(tmp_path, "a") == 0


def test_total_plays_use_the_global_threshold_in_repeat_one(tmp_path):
    """单曲循环不看歌单的 90%：按全局的 70% 算，71 秒就是一次。"""
    write_config(tmp_path, playlist_adaptation={"skip_percent": 90})
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        player.set_mode("repeat_one")
        player.next_track(md5("a"), 71_000)
    finally:
        player.close()

    assert total_of(tmp_path, "a") == 1


def test_master_switch_off_stops_counting(tmp_path):
    write_config(tmp_path, patch={"common": {"record_total_plays": False}})
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        player.track_ended(md5("a"), 900)
    finally:
        player.close()

    assert total_of(tmp_path, "a") == 0


# ---------- 卡片上的歌单与快捷键 ----------


def test_snapshot_carries_the_shortcuts(api):
    keys = api.get_state()["keys"]

    assert keys["play_pause"] == "Space"
    assert keys["next"] == "Ctrl+C"
    assert keys["prev"] == "Ctrl+ArrowLeft"
    assert keys["pick_loop"] == "Ctrl+L"


def test_shortcuts_follow_the_settings_file(tmp_path):
    write_config(tmp_path, patch={"player": {"keys": {"pick_loop": "ctrl+p"}}})
    player = PlayerApi(config_dir=tmp_path)
    try:
        assert player.get_state()["keys"]["pick_loop"] == "Ctrl+P"
    finally:
        player.close()


def test_snapshot_carries_the_playlist_and_its_adaptation(api):
    data = api.select_playlist(UID)

    assert data["playlist"] == {
        "uid": UID,
        "title": "默认歌单",
        "adaptation": True,
        "debug": False,
    }


def test_playlist_payload_says_when_adaptation_is_off(tmp_path):
    write_config(tmp_path, adaptation=False)
    player = PlayerApi(config_dir=tmp_path)
    try:
        assert player.select_playlist(UID)["playlist"]["adaptation"] is False
    finally:
        player.close()


def test_playlist_payload_reports_the_debug_switch(tmp_path):
    write_config(tmp_path, patch={"common": {"debug": True}})
    player = PlayerApi(config_dir=tmp_path)
    try:
        payload = player.select_playlist(UID)["playlist"]
        assert payload["adaptation"] is True
        assert payload["debug"] is True
    finally:
        player.close()


def test_hidden_playlist_is_not_shown_or_selectable(api):
    state = api.get_state()
    assert [item["uid"] for item in state["playlists"]] == [UID]

    # 把隐藏的来源歌单取消隐藏后，播放器列表里才会出现。
    api.playlists.set_hidden_in_player(SOURCE_UID, False)
    state = api.get_state()
    assert [item["uid"] for item in state["playlists"]] == [UID, SOURCE_UID]

    api.playlists.set_hidden_in_player(SOURCE_UID, True)
    assert api.select_playlist(SOURCE_UID)["playlist_uid"] is None


def test_select_playlist_clears_failed_tracks(api):
    other = api.playlists.create("别的", "manual")
    other.entries = [md5("b")]
    api.playlists.save()
    api.select_playlist(UID)
    api.track_failed(md5("a"), "play")
    assert api._available(md5("a")) is False

    api.select_playlist(other.uid)
    api.select_playlist(UID)

    assert api._available(md5("a")) is True


def test_pin_loop_without_playlist_still_counts_total_play(tmp_path):
    write_config(tmp_path)
    player = PlayerApi(config_dir=tmp_path)
    try:
        assert player.pick_loop_song(md5("a"))["track"]["md5"] == md5("a")
        player.track_ended(md5("a"), 900)
    finally:
        player.close()

    assert total_of(tmp_path, "a") == 1


def test_pin_loop_without_playlist_uses_global_percent_for_manual_skip(tmp_path):
    write_config(tmp_path)
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.pick_loop_song(md5("a"))
        player.next_track(md5("a"), 70_000)
    finally:
        player.close()

    assert total_of(tmp_path, "a") == 1


def test_pin_loop_outside_playlist_does_not_write_playlist_stats(tmp_path):
    write_config(tmp_path, extra=("e",))
    player = PlayerApi(config_dir=tmp_path)
    try:
        player.select_playlist(UID)
        player.pick_loop_song(md5("e"))
        player.track_ended(md5("e"), 900)
    finally:
        player.close()

    assert total_of(tmp_path, "e") == 1
    assert not (tmp_path / "stats" / f"{UID}.json").exists()


def test_player_reloads_stats_changed_by_another_process(tmp_path):
    write_config(tmp_path)
    player = PlayerApi(config_dir=tmp_path)
    try:
        player._rng = random.Random(1)  # 第一个随机数 0.134 < 0.95
        player.select_playlist(UID)
        # 另一个播放器 / simple 在播放器停在当前歌单期间写入了记录。
        player.stats.save(UID, {md5("b"): SongStats(records="1" * 100)})

        data = player.next_track(md5("a"), 1000)

        assert data["track"]["md5"] == md5("c")
        assert player.stats.load(UID)[md5("b")].auto_skipped == 1
    finally:
        player.close()


def test_in_memory_full_plays_stays_in_sync(api):
    api.select_playlist(UID)
    api.track_ended(md5("a"), 900)

    assert api._records[md5("a")].full_plays == 1
