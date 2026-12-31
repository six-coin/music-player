"""歌单的读写与解析。"""

from __future__ import annotations

import json

import pytest

from app.core.library import Library
from app.core.playlists import PlaylistStore
from app.errors import PlaylistCycleError
from app.models import Filter


def build_library(tmp_path, music_factory) -> Library:
    library = Library(tmp_path / "library.json")
    library.load()
    library.upsert_music(music_factory("a", tags=["d" * 32], authors=["e" * 32]))
    library.upsert_music(music_factory("b"))
    return library


def test_default_playlist_is_created(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")

    store.load()

    default = store.default()
    assert default.builtin is True
    assert default.name is None
    assert default.kind == "default"
    assert store.default_uid == default.uid
    assert store.resolve(default.uid, library).md5s == []

    source = store.create("来源", "manual")
    source.entries = ["a" * 32, "b" * 32]
    assert store.set_default_source(source.uid) is True
    assert store.resolve(default.uid, library).as_set() == {"a" * 32, "b" * 32}


def test_manual_playlist_keeps_order(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("深夜", "manual")
    playlist.entries = ["b" * 32, "a" * 32]

    content = store.resolve(playlist.uid, library)

    assert content.md5s == ["b" * 32, "a" * 32]
    assert content.ordered is True


def test_manual_playlist_skips_unknown_songs(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("深夜", "manual")
    playlist.entries = ["f" * 32, "a" * 32]

    assert store.resolve(playlist.uid, library).md5s == ["a" * 32]


def test_filter_include_tag(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("古典", "filter")
    playlist.filters = [Filter(mode="include", target="tag", values=["d" * 32])]

    content = store.resolve(playlist.uid, library)

    assert content.md5s == ["a" * 32]
    assert content.ordered is False


def test_filter_include_all_then_exclude_tag(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("非古典", "filter")
    playlist.filters = [
        Filter(mode="include", target="all"),
        Filter(mode="exclude", target="tag", values=["d" * 32]),
    ]

    assert store.resolve(playlist.uid, library).md5s == ["b" * 32]


def test_filter_by_author(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("某作者", "filter")
    playlist.filters = [Filter(mode="include", target="author", values=["e" * 32])]

    assert store.resolve(playlist.uid, library).md5s == ["a" * 32]


def test_possible_md5s_ignores_weighted_random_draw(tmp_path, music_factory, monkeypatch):
    """权重不足 1 的歌即使这一轮没抽中，也仍在「可能出现的歌曲」里。"""
    import random

    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("权重", "weighted")
    playlist.filters = [
        Filter(target="all", weight=0.5),
        Filter(target="music", values=["b" * 32], weight=2.5),
    ]
    monkeypatch.setattr(random, "random", lambda: 0.99)
    assert store.resolve(playlist.uid, library).md5s == ["b" * 32] * 3

    assert store.possible_md5s(playlist.uid, library) == ["a" * 32, "b" * 32]


def test_nested_playlist_is_resolved(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    inner = store.create("内层", "filter")
    inner.filters = [Filter(mode="include", target="tag", values=["d" * 32])]
    outer = store.create("外层", "filter")
    outer.filters = [Filter(mode="include", target="playlist", values=[inner.uid])]

    assert store.resolve(outer.uid, library).md5s == ["a" * 32]


def test_cycle_is_detected(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    first = store.create("一", "filter")
    second = store.create("二", "filter")
    first.filters = [Filter(mode="include", target="playlist", values=[second.uid])]
    second.filters = [Filter(mode="include", target="playlist", values=[first.uid])]

    with pytest.raises(PlaylistCycleError):
        store.resolve(first.uid, library)


def test_builtin_playlist_cannot_be_removed(tmp_path):
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()

    assert store.remove(store.default_uid) is False


def test_broken_default_uid_is_repaired(tmp_path):
    path = tmp_path / "playlists.json"
    path.write_text(
        '{"version": 1, "default_uid": "missing", "items": []}',
        encoding="utf-8",
    )

    store = PlaylistStore(path)
    store.load()

    assert store.default_uid in store.items
    assert store.default().builtin is True


def test_filter_playlist_keeps_at_least_one_condition(tmp_path):
    """删掉最后一条条件后补回默认条件：文件不能变成加载时会被丢掉的坏记录。"""
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("条件", "filter")
    playlist.filters = []

    playlist.normalize()
    playlist.validate()

    assert len(playlist.filters) == 1
    assert playlist.filters[0].target == "all"


def test_default_playlist_is_persisted_when_missing(tmp_path):
    """文件里没有内置歌单时，新建的那条要立刻落盘，否则每次启动都会换 uid。"""
    path = tmp_path / "playlists.json"
    path.write_text(json.dumps({"version": 1, "default_uid": "", "items": []}), encoding="utf-8")

    store = PlaylistStore(path)
    store.load()

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["default_uid"] == store.default_uid
    assert [item["builtin"] for item in saved["items"]] == [True]


def test_weighted_playlist_sums_weights_and_rolls_occurrences(tmp_path, music_factory):
    import random
    from collections import Counter

    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("权重", "weighted")
    playlist.filters = [
        Filter(target="tag", values=["d" * 32], weight=1.0),
        Filter(target="author", values=["e" * 32], weight=-0.5),
        Filter(target="music", values=["b" * 32], weight=1.5),
    ]
    playlist.normalize()
    playlist.validate()

    weights = store.weights(playlist.uid, library)
    assert weights["a" * 32] == pytest.approx(0.5)
    assert weights["b" * 32] == pytest.approx(1.5)

    counts = Counter()
    for seed in range(400):
        content = store.resolve(playlist.uid, library, random.Random(seed))
        assert content.weighted is True
        counts.update(content.md5s)
    assert 150 < counts["a" * 32] < 250
    assert 550 < counts["b" * 32] < 650


def test_weighted_playlist_drops_non_positive_songs(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("权重", "weighted")
    playlist.filters = [
        Filter(target="music", values=["a" * 32], weight=-1.0),
        Filter(target="music", values=["b" * 32], weight=0.0),
    ]
    playlist.normalize()

    assert store.resolve(playlist.uid, library).md5s == []


def test_weighted_playlist_roundtrips_weight_field(tmp_path):
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    playlist = store.create("权重", "weighted")
    playlist.filters = [Filter(target="tag", values=["d" * 32], weight=-0.5)]
    playlist.normalize()
    store.save()

    reloaded = PlaylistStore(tmp_path / "playlists.json")
    assert reloaded.load() == []
    condition = reloaded.get(playlist.uid).filters[0]
    assert condition.weight == pytest.approx(-0.5)
    assert condition.target == "tag"


def test_default_playlist_follows_its_source(tmp_path, music_factory):
    library = build_library(tmp_path, music_factory)
    store = PlaylistStore(tmp_path / "playlists.json")
    store.load()
    source = store.create("来源", "filter")
    source.filters = [Filter(mode="include", target="tag", values=["d" * 32])]

    assert store.set_default_source(source.uid) is True
    assert store.resolve(store.default_uid, library).md5s == ["a" * 32]
    assert store.set_default_source(store.default_uid) is False
