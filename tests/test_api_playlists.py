"""歌单的编辑与解析接口。"""

from __future__ import annotations

import pytest

from app.models import Author, Tag, TagGroup
from app.ui.manager.api import ManagerApi

SONG_A = "a" * 32
SONG_B = "b" * 32
TAG = "d" * 32
AUTHOR = "e" * 32


@pytest.fixture
def api(tmp_path, music_factory):
    instance = ManagerApi(config_dir=tmp_path)
    instance.library.upsert_music(
        music_factory("a", names=["Song a"], tags=[TAG], authors=[AUTHOR])
    )
    instance.library.upsert_music(music_factory("b", names=["Song b"]))
    instance.library.upsert_tag_group(TagGroup(uid="c" * 32, name="风格", tags=[Tag(TAG, "古典")]))
    instance.library.upsert_author(Author(uid=AUTHOR, name="Alice"))
    instance.library.save()
    return instance


def test_create_manual_playlist(api):
    state = api.create_playlist("深夜", "manual")

    assert state["section"] == "playlists"
    assert state["selection"]["kind"] == "playlist"
    created = api.playlists.get(state["selection"]["uid"])
    assert created.kind == "manual"
    assert created.entries == []


def test_create_rejects_empty_name(api):
    state = api.create_playlist("   ", "manual")

    assert state["ok"] is False


def test_rename_playlist(api):
    playlist = api.playlists.create("旧名", "manual")

    assert api.update_playlist_name(playlist.uid, " 新名 ") == {"ok": True}
    assert playlist.name == "新名"
    assert api.update_playlist_name(playlist.uid, "  ") == {"ok": False}


def test_builtin_playlist_cannot_be_renamed(api):
    default = api.playlists.default()

    assert api.update_playlist_name(default.uid, "改名") == {"ok": False}


def test_playlists_can_be_reordered(api):
    first = api.playlists.create("甲", "manual")
    second = api.playlists.create("乙", "manual")
    third = api.playlists.create("丙", "manual")

    state = api.reorder_playlists([third.uid, first.uid, second.uid])

    assert [item["uid"] for item in state["playlists"]] == [
        third.uid,
        first.uid,
        second.uid,
        api.playlists.default().uid,
    ]


def test_set_entries_keeps_order_and_drops_unknown(api):
    playlist = api.playlists.create("深夜", "manual")

    api.set_playlist_entries(playlist.uid, [SONG_B, "f" * 32, SONG_A, SONG_B])

    assert playlist.entries == [SONG_B, SONG_A]


def test_add_and_remove_songs(api):
    playlist = api.playlists.create("深夜", "manual")

    api.add_playlist_songs(playlist.uid, [SONG_A, SONG_A])
    api.add_playlist_songs(playlist.uid, [SONG_B])
    assert playlist.entries == [SONG_A, SONG_B]

    api.remove_playlist_song(playlist.uid, SONG_A)
    assert playlist.entries == [SONG_B]


def test_editing_playlist_tracks_keeps_their_stats(api):
    """歌单增删曲目不动自适应数据：冗余可以接受，重新加回来还能接上。"""
    playlist = api.playlists.create("深夜", "manual")
    api.add_playlist_songs(playlist.uid, [SONG_A, SONG_B])
    api.stats.record(playlist.uid, SONG_A, skipped=False, window=100)
    api.stats.record(playlist.uid, SONG_A, skipped=True, window=100)

    api.remove_playlist_song(playlist.uid, SONG_A)
    api.set_playlist_entries(playlist.uid, [SONG_B])

    entry = api.stats.load(playlist.uid)[SONG_A]
    assert entry.records == "01"
    assert entry.full_plays == 1


def test_filter_crud(api):
    playlist = api.playlists.create("条件", "filter")
    assert len(playlist.filters) == 1

    api.add_filter(playlist.uid)
    assert len(playlist.filters) == 2

    api.update_filter(playlist.uid, 1, {"mode": "exclude", "target": "tag", "values": [TAG]})
    assert playlist.filters[1].mode == "exclude"
    assert playlist.filters[1].target == "tag"
    assert playlist.filters[1].values == [TAG]

    api.update_filter(playlist.uid, 1, {"target": "all"})
    assert playlist.filters[1].values == []

    api.reorder_filters(playlist.uid, [1, 0])
    assert playlist.filters[0].mode == "exclude"
    assert playlist.filters[1].mode == "include"

    api.remove_filter(playlist.uid, 0)
    assert len(playlist.filters) == 1


def test_reorder_filters_keeps_the_ones_left_out(api):
    """只传拖过的那一行时，其余条件保持原来的相对顺序。"""
    playlist = api.playlists.create("条件", "filter")
    api.add_filter(playlist.uid)
    api.add_filter(playlist.uid)
    api.update_filter(playlist.uid, 0, {"target": "music", "values": [SONG_A]})
    api.update_filter(playlist.uid, 1, {"target": "author", "values": [AUTHOR]})
    api.update_filter(playlist.uid, 2, {"target": "tag", "values": [TAG]})

    api.reorder_filters(playlist.uid, [2])

    assert [item.target for item in playlist.filters] == ["tag", "music", "author"]


def test_delete_manual_playlist_clears_selection(api):
    playlist = api.playlists.create("深夜", "manual")
    api.select_item("playlist", playlist.uid)

    state = api.delete_playlist(playlist.uid)

    assert api.playlists.get(playlist.uid) is None
    assert state["selection"] is None


def test_builtin_playlist_cannot_be_deleted(api):
    default = api.playlists.default()

    api.delete_playlist(default.uid)

    assert api.playlists.get(default.uid) is not None


def test_referenced_playlist_cannot_be_deleted(api):
    target = api.playlists.create("被引用", "manual")
    holder = api.playlists.create("引用者", "filter")
    api.update_filter(holder.uid, 0, {"target": "playlist", "values": [target.uid]})

    state = api.delete_playlist(target.uid)

    assert state["ok"] is False
    assert api.playlists.get(target.uid) is not None


def test_get_playlist_songs(api):
    playlist = api.playlists.create("全部", "filter")

    result = api.get_playlist_songs(playlist.uid)

    assert result["ok"] is True
    assert {item["md5"] for item in result["items"]} == {SONG_A, SONG_B}


def test_get_playlist_songs_reports_cycle(api):
    first = api.playlists.create("一", "filter")
    second = api.playlists.create("二", "filter")
    api.update_filter(first.uid, 0, {"target": "playlist", "values": [second.uid]})
    api.update_filter(second.uid, 0, {"target": "playlist", "values": [first.uid]})

    result = api.get_playlist_songs(first.uid)

    assert result["ok"] is False
    assert "循环" in result["message"]


def test_select_playlist_switches_section(api):
    playlist = api.playlists.create("深夜", "manual")

    state = api.select_item("playlist", playlist.uid)

    assert state["section"] == "playlists"
    assert state["selection"] == {"kind": "playlist", "uid": playlist.uid}


def test_weighted_playlist_api_crud(api):
    state = api.create_playlist("权重", "weighted")
    uid = state["selection"]["uid"]
    playlist = api.playlists.get(uid)
    assert playlist.kind == "weighted"

    api.update_filter(uid, 0, {"target": "tag", "values": [TAG], "weight": -0.5})
    api.add_filter(uid)
    api.update_filter(uid, 1, {"target": "author", "values": [AUTHOR], "weight": 1.5})
    assert playlist.filters[0].weight == pytest.approx(-0.5)
    assert playlist.filters[1].weight == pytest.approx(1.5)

    preview = api.get_playlist_songs(uid)
    assert preview["ok"] is True and preview["weighted"] is True
    assert preview["items"][0]["weight"] == pytest.approx(1.0)


def test_default_playlist_source_and_visibility(api):
    source = api.playlists.create("来源", "manual")
    api.add_playlist_songs(source.uid, [SONG_A])
    default = api.playlists.default()

    state = api.update_playlist_source(default.uid, source.uid)
    payload = next(item for item in state["playlists"] if item["uid"] == default.uid)
    assert payload["source_uid"] == source.uid
    assert payload["count"] == 1

    assert api.delete_playlist(source.uid)["ok"] is False

    state = api.set_playlist_hidden(source.uid, True)
    payload = next(item for item in state["playlists"] if item["uid"] == source.uid)
    assert payload["hidden_in_player"] is True


def test_update_filter_rejects_invalid_values_without_corrupting(api):
    """非法标识不能写进条件：否则下次加载会把整条歌单当坏记录丢掉。"""
    playlist = api.playlists.create("条件", "filter")
    api.update_filter(playlist.uid, 0, {"target": "music", "values": [SONG_A]})

    api.update_filter(playlist.uid, 0, {"values": ["not-an-md5"]})

    assert playlist.filters[0].values == [SONG_A]
    from app.core.playlists import PlaylistStore

    reloaded = PlaylistStore(api.playlists.path)
    reloaded.load()
    assert reloaded.get(playlist.uid) is not None


def test_playlist_used_by_pomodoro_cannot_be_deleted(api):
    """番茄钟的专注 / 休息时段引用了歌单时，删除会破坏配置，必须拦住。"""
    target = api.playlists.create("专注用", "manual")
    item = api.pomodoro.create_item("晨间")
    api.pomodoro.update_item(item.uid, {"focus": {"playlist": target.uid}})

    state = api.delete_playlist(target.uid)

    assert state["ok"] is False
    assert api.playlists.get(target.uid) is not None
