"""歌单的读写与解析。

手动歌单保序，条件歌单是集合。解析是纯函数：输入歌单与音乐库，输出歌曲
标识，不写任何文件。条件之间出现循环引用时抛 ``PlaylistCycleError``，
调用方据此在对应条件行上报错。
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.library import Library
from app.errors import ConfigError, DataError, PlaylistCycleError
from app.models import Adaptation, Filter, Playlist, new_uid
from app.system import atomic

PLAYLIST_VERSION = 1


@dataclass(slots=True)
class PlaylistContent:
    md5s: list[str] = field(default_factory=list)
    ordered: bool = False
    #: 权重歌单解析出来的是一份允许重复的随机列表，播放器不能去重。
    weighted: bool = False

    def as_set(self) -> set[str]:
        return set(self.md5s)


def make_default_playlist() -> Playlist:
    now = int(time.time())
    return Playlist(
        uid=new_uid(),
        name=None,
        builtin=True,
        kind="default",
        source_uid=None,
        entries=[],
        filters=[],
        adaptation=Adaptation(),
        created_at=now,
        updated_at=now,
    )


class PlaylistStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.items: dict[str, Playlist] = {}
        self.default_uid = ""
        self.warnings: list[str] = []
        #: 每次内容变化（增删改、载入、保存、回滚）都自增；快照缓存据此失效。
        self.revision = 0

    # ---------- 读写 ----------

    def load(self) -> list[str]:
        self.items.clear()
        self.warnings = []
        self.default_uid = ""
        self.revision += 1

        if not self.path.exists():
            self._ensure_default()
            self.save()
            return []

        raw = atomic.read_json(self.path)
        if not isinstance(raw, dict):
            raise ConfigError(f"歌单结构错误：{self.path} 的顶层必须是对象")

        raw_items = raw.get("items")
        if raw_items is None:
            raw_items = []
        if not isinstance(raw_items, list):
            self.warnings.append("歌单列表格式错误，整段已跳过")
            raw_items = []
        for item in raw_items:
            if not isinstance(item, dict):
                self.warnings.append("歌单记录格式错误，已跳过一条")
                continue
            try:
                playlist = Playlist.from_dict(item)
                playlist.normalize()
                playlist.validate()
            except DataError as error:
                self.warnings.append(f"歌单记录已跳过：{error}")
                continue
            if playlist.uid in self.items:
                self.warnings.append(f"歌单记录重复，已跳过：{playlist.uid}")
                continue
            self.items[playlist.uid] = playlist

        declared = raw.get("default_uid")
        if isinstance(declared, str) and declared in self.items and self.items[declared].builtin:
            self.default_uid = declared
        elif self._ensure_default():
            # 文件里没有可用的默认歌单，新建的那条要立刻落盘：否则每次启动都会
            # 生成一个新的 uid，旧 uid 的统计文件就永远对不上了。
            self.save()
        else:
            # 默认歌单指向的来源不存在或本身是内置歌单：清掉悬空引用并落盘。
            default = self.items[self.default_uid]
            source = default.source_uid
            if source is not None:
                target = self.items.get(source)
                if target is None or target.builtin:
                    default.source_uid = None
                    self.warnings.append("默认歌单的来源歌单不存在，已清空")
                    self.save()

        return list(self.warnings)

    def _ensure_default(self) -> bool:
        """保证至少有一个内置默认歌单；返回是否新建了一条。"""
        for playlist in self.items.values():
            if playlist.builtin:
                self.default_uid = playlist.uid
                return False
        playlist = make_default_playlist()
        self.items[playlist.uid] = playlist
        self.default_uid = playlist.uid
        return True

    def save(self) -> None:
        atomic.write_json(self.path, self.to_payload())
        self.revision += 1

    def to_payload(self) -> dict[str, Any]:
        return {
            "version": PLAYLIST_VERSION,
            "default_uid": self.default_uid,
            "items": [item.to_dict() for item in self.items.values()],
        }

    def restore(self, payload: dict[str, Any]) -> None:
        """只重建内存状态，不写盘；用于多文件事务失败时回滚。"""
        self.items = {}
        for item in payload.get("items", []):
            playlist = Playlist.from_dict(item)
            self.items[playlist.uid] = playlist
        self.default_uid = payload.get("default_uid", "")
        self._ensure_default()
        self.revision += 1

    # ---------- 查询 ----------

    def get(self, uid: str) -> Playlist | None:
        return self.items.get(uid)

    def default(self) -> Playlist:
        playlist = self.items.get(self.default_uid)
        if playlist is None:
            self._ensure_default()
            playlist = self.items[self.default_uid]
        return playlist

    def all(self) -> list[Playlist]:
        return list(self.items.values())

    # ---------- 编辑 ----------

    def create(self, name: str, kind: str = "manual") -> Playlist:
        if kind not in ("manual", "filter", "weighted"):
            raise DataError(f"歌单类型不合法：{kind}")
        now = int(time.time())
        playlist = Playlist(
            uid=new_uid(),
            name=name.strip(),
            builtin=False,
            kind=kind,
            entries=[],
            filters=[Filter()] if kind in ("filter", "weighted") else [],
            adaptation=Adaptation(),
            created_at=now,
            updated_at=now,
        )
        playlist.normalize()
        playlist.validate()
        self.items[playlist.uid] = playlist
        self.revision += 1
        return playlist

    def remove(self, uid: str) -> bool:
        playlist = self.items.get(uid)
        if playlist is None or playlist.builtin:
            return False
        del self.items[uid]
        self.revision += 1
        return True

    def reorder(self, order: list[str]) -> None:
        """按给定顺序重排歌单；没出现在列表里的追加在末尾。

        顺序就是 ``playlists.json`` 里 ``items`` 的数组顺序，管理器与播放器
        都照它展示，所以拖完必须落盘。
        """
        result: dict[str, Playlist] = {}
        for uid in order:
            playlist = self.items.get(uid)
            if playlist is not None:
                result[uid] = playlist
        for uid, playlist in self.items.items():
            if uid not in result:
                result[uid] = playlist
        self.items = result
        self.revision += 1

    def touch(self, uid: str) -> None:
        playlist = self.items.get(uid)
        if playlist is not None:
            playlist.updated_at = int(time.time())
            self.revision += 1

    def set_default_source(self, source_uid: str | None) -> bool:
        """给默认歌单换一个来源歌单；来源必须是另一个非内置歌单。"""
        default = self.default()
        if source_uid in (None, ""):
            default.source_uid = None
            default.updated_at = int(time.time())
            self.revision += 1
            return True
        if not isinstance(source_uid, str):
            return False
        target = self.items.get(source_uid)
        if target is None or target.builtin or target.uid == default.uid:
            return False
        default.source_uid = target.uid
        default.updated_at = int(time.time())
        self.revision += 1
        return True

    def set_hidden_in_player(self, uid: str, hidden: bool) -> bool:
        playlist = self.items.get(uid)
        if playlist is None or playlist.builtin:
            return False
        playlist.hidden_in_player = bool(hidden)
        playlist.updated_at = int(time.time())
        self.revision += 1
        return True

    # ---------- 换源与删除 ----------

    def replace_song(self, old_md5: str, new_md5: str) -> int:
        """把对旧歌的引用换成新标识，保持位置。返回改动的歌单数。"""
        changed = 0
        for playlist in self.items.values():
            touched = False
            if playlist.kind == "manual":
                entries = [new_md5 if item == old_md5 else item for item in playlist.entries]
                if entries != playlist.entries:
                    playlist.entries = list(dict.fromkeys(entries))
                    touched = True
            for condition in playlist.filters:
                if condition.target != "music" or old_md5 not in condition.values:
                    continue
                values = [new_md5 if value == old_md5 else value for value in condition.values]
                condition.values = list(dict.fromkeys(values))
                touched = True
            if touched:
                playlist.updated_at = int(time.time())
                changed += 1
        if changed:
            self.revision += 1
        return changed

    def drop_song(self, md5: str) -> list[str]:
        """把某首歌从所有歌单里摘掉，返回被改动的歌单标识。"""
        changed: list[str] = []
        for playlist in self.items.values():
            touched = False
            if playlist.kind == "manual" and md5 in playlist.entries:
                playlist.entries = [item for item in playlist.entries if item != md5]
                touched = True
            for condition in playlist.filters:
                if condition.target == "music" and md5 in condition.values:
                    condition.values = [value for value in condition.values if value != md5]
                    touched = True
            if touched:
                playlist.updated_at = int(time.time())
                changed.append(playlist.uid)
        if changed:
            self.revision += 1
        return changed

    # ---------- 解析 ----------

    def _source_of(self, playlist: Playlist) -> Playlist | None:
        if playlist.kind != "default" or not playlist.source_uid:
            return None
        target = self.items.get(playlist.source_uid)
        if target is None or target.builtin:
            return None
        return target

    def resolve(
        self, uid: str, library: Library, rng: random.Random | None = None
    ) -> PlaylistContent:
        playlist = self.items.get(uid)
        if playlist is None:
            raise DataError(f"歌单不存在：{uid}")
        if playlist.kind == "manual":
            existing = [md5 for md5 in playlist.entries if md5 in library.musics]
            return PlaylistContent(existing, ordered=True)
        if playlist.kind == "default":
            # 默认歌单不再自己维护内容：解析结果完全等同它选中的那张歌单。
            source = self._source_of(playlist)
            if source is None:
                return PlaylistContent([], ordered=False)
            return self.resolve(source.uid, library, rng)
        if playlist.kind == "weighted":
            weights = self._resolve_weights(playlist, library, ())
            chooser = rng or random
            md5s: list[str] = []
            for md5, weight in weights.items():
                if weight <= 0 or md5 not in library.musics:
                    continue
                base = math.floor(weight + 1e-9)
                fraction = weight - base
                count = base
                if fraction > 0 and chooser.random() < fraction:
                    count += 1
                if count > 0:
                    md5s.extend([md5] * count)
            chooser.shuffle(md5s)
            return PlaylistContent(md5s, ordered=True, weighted=True)
        return PlaylistContent(sorted(self._resolve_set(uid, library, ())), ordered=False)

    def weights(self, uid: str, library: Library) -> dict[str, float]:
        """权重歌单每首歌累加出来的权重；默认歌单沿用来源歌单的结果。"""
        playlist = self.items.get(uid)
        if playlist is None:
            raise DataError(f"歌单不存在：{uid}")
        if playlist.kind == "default":
            source = self._source_of(playlist)
            return self.weights(source.uid, library) if source is not None else {}
        if playlist.kind != "weighted":
            return {}
        return self._resolve_weights(playlist, library, ())

    def is_weighted(self, uid: str) -> bool:
        playlist = self.items.get(uid)
        if playlist is None:
            return False
        if playlist.kind == "weighted":
            return True
        if playlist.kind == "default":
            source = self._source_of(playlist)
            return source is not None and self.is_weighted(source.uid)
        return False

    def possible_md5s(self, uid: str, library: Library) -> list[str]:
        """歌单里可能出现的全部歌曲，不掷骰子。

        权重歌单的 :meth:`resolve` 每次都会按权重随机生成一份允许重复的列表，
        权重不足 1 的歌可能这一轮没被抽中；判断「某首歌在不在这个歌单里」、
        列出统计行时不能用那份随机结果，而应该看全部权重为正的歌曲。
        非权重歌单直接解析后去重。
        """
        playlist = self.items.get(uid)
        if playlist is None:
            raise DataError(f"歌单不存在：{uid}")
        if self.is_weighted(uid):
            weights = self.weights(uid, library)
            return sorted(
                md5 for md5, weight in weights.items() if weight > 0 and md5 in library.musics
            )
        return list(dict.fromkeys(self.resolve(uid, library).md5s))

    def contains(self, uid: str, md5: str, library: Library) -> bool:
        """某首歌是否属于这个歌单；权重歌单按权重 > 0 判断，不受随机结果影响。"""
        playlist = self.items.get(uid)
        if playlist is None or md5 not in library.musics:
            return False
        if self.is_weighted(uid):
            return self.weights(uid, library).get(md5, 0) > 0
        return md5 in self.resolve(uid, library).as_set()

    def _resolve_set(self, uid: str, library: Library, stack: tuple[str, ...]) -> set[str]:
        playlist = self.items.get(uid)
        if playlist is None:
            return set()
        if playlist.kind == "manual":
            return {md5 for md5 in playlist.entries if md5 in library.musics}
        if playlist.kind == "default":
            self._check_cycle(playlist.uid, stack)
            source = self._source_of(playlist)
            if source is None:
                return set()
            return self._resolve_set(source.uid, library, (*stack, playlist.uid))
        if playlist.kind == "weighted":
            weights = self._resolve_weights(playlist, library, stack)
            return {md5 for md5, weight in weights.items() if weight > 0}
        return self._resolve_filter(playlist, library, stack)

    def _check_cycle(self, uid: str, stack: tuple[str, ...]) -> None:
        if uid in stack:
            chain = " → ".join((*stack, uid))
            raise PlaylistCycleError(f"歌单存在循环引用：{chain}", (*stack, uid))

    def _resolve_weights(
        self, playlist: Playlist, library: Library, stack: tuple[str, ...]
    ) -> dict[str, float]:
        self._check_cycle(playlist.uid, stack)
        current_stack = (*stack, playlist.uid)
        weights: dict[str, float] = {}
        for condition in playlist.filters:
            weight = float(condition.weight)
            if weight == 0:
                continue
            subset = self._evaluate(condition, library, current_stack)
            for md5 in subset:
                weights[md5] = weights.get(md5, 0.0) + weight
        return {md5: round(weight, 6) for md5, weight in weights.items()}

    def _resolve_filter(
        self, playlist: Playlist, library: Library, stack: tuple[str, ...]
    ) -> set[str]:
        self._check_cycle(playlist.uid, stack)
        current_stack = (*stack, playlist.uid)
        result: set[str] = set()
        for condition in playlist.filters:
            subset = self._evaluate(condition, library, current_stack)
            if condition.mode == "include":
                result |= subset
            else:
                result -= subset
        return result

    def _evaluate(self, condition: Filter, library: Library, stack: tuple[str, ...]) -> set[str]:
        if condition.target == "all":
            return set(library.musics)
        if condition.target == "music":
            return {value for value in condition.values if value in library.musics}
        if condition.target == "playlist":
            result: set[str] = set()
            for uid in condition.values:
                result |= self._resolve_set(uid, library, stack)
            return result
        if condition.target == "tag":
            wanted = set(condition.values)
            return {music.md5 for music in library.musics.values() if wanted & set(music.tags)}
        if condition.target == "author":
            wanted = set(condition.values)
            return {music.md5 for music in library.musics.values() if wanted & set(music.authors)}
        return set()
