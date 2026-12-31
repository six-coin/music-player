"""歌单的增删改、条件与排序。"""

from __future__ import annotations

import logging
import math
from typing import Any

from app import i18n
from app.errors import PlaylistCycleError
from app.models import FILTER_MODES, FILTER_TARGETS, Filter
from app.ui.manager.snapshot import join_names

logger = logging.getLogger(__name__)


class PlaylistsService:
    def __init__(self, core) -> None:
        self.core = core

    # ---------- 创建与基础属性 ----------

    def create_playlist(self, name: str, kind: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            text = (name or "").strip()
            if not text or kind not in ("manual", "filter", "weighted"):
                return core.fail("playlist.invalid")
            playlist = core.playlists.create(text, kind)
            core.playlists.save()
            core.selection = {"kind": "playlist", "uid": playlist.uid}
            core.section = "playlists"
            return core.snapshot()

    def update_playlist_source(self, uid: str, source_uid: str) -> dict[str, Any]:
        """默认歌单换一个来源歌单；默认歌单自己只保留自适应等配置。"""
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or not playlist.builtin:
                return core.snapshot()
            source = source_uid.strip() if isinstance(source_uid, str) else ""
            if source and core.playlists.set_default_source(source):
                core.playlists.save()
            elif not source:
                core.playlists.set_default_source(None)
                core.playlists.save()
            return core.snapshot()

    def set_playlist_hidden(self, uid: str, hidden: bool) -> dict[str, Any]:
        """非默认歌单的「不在播放器中显示」开关。"""
        core = self.core
        with core.lock:
            if core.playlists.set_hidden_in_player(uid, hidden):
                core.playlists.save()
            return core.snapshot()

    def update_playlist_name(self, uid: str, value: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            text = (value or "").strip()
            if playlist is None or playlist.builtin or not text:
                return {"ok": False}
            playlist.name = text
            core.playlists.touch(uid)
            core.playlists.save()
            return {"ok": True}

    # ---------- 删除与引用 ----------

    def delete_playlist(self, uid: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or playlist.builtin:
                return core.snapshot()
            referrers = self._playlist_referrers(uid)
            if referrers:
                snapshot = core.snapshot()
                snapshot["ok"] = False
                snapshot["message"] = i18n.t("playlist.referenced", names=join_names(referrers))
                return snapshot
            core.playlists.remove(uid)
            core.playlists.save()
            core.stats.remove(uid)
            core.pomodoro.drop_playlist(uid)
            if core.selection and core.selection.get("uid") == uid:
                core.selection = None
            return core.snapshot()

    def _playlist_referrers(self, uid: str) -> list[str]:
        core = self.core
        names: list[str] = []
        for playlist in core.playlists.items.values():
            if playlist.uid == uid:
                continue
            if playlist.builtin and playlist.source_uid == uid:
                names.append(core.playlist_title(playlist.uid))
                continue
            for condition in playlist.filters:
                if condition.target == "playlist" and uid in condition.values:
                    names.append(core.playlist_title(playlist.uid))
                    break
        # 番茄钟的专注 / 休息时段也引用歌单：删除会清掉它的引用，必须一起拦住。
        for item in core.pomodoro.items.values():
            if uid in (item.focus.playlist, item.rest.playlist):
                names.append(item.name)
        return names

    def reorder_playlists(self, uids: list[str]) -> dict[str, Any]:
        """歌单列表按拖出来的顺序落盘；播放器也照这个顺序展示。"""
        core = self.core
        with core.lock:
            core.playlists.reorder([str(uid) for uid in uids or []])
            core.playlists.save()
            return core.snapshot()

    # ---------- 手动歌单曲目 ----------

    def set_playlist_entries(self, uid: str, md5s: list[str]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or playlist.kind != "manual":
                return core.snapshot()
            seen: set[str] = set()
            entries: list[str] = []
            for md5 in md5s or []:
                if md5 in core.library.musics and md5 not in seen:
                    seen.add(md5)
                    entries.append(md5)
            playlist.entries = entries
            core.playlists.touch(uid)
            core.playlists.save()
            return core.snapshot()

    def add_playlist_songs(self, uid: str, md5s: list[str]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or playlist.kind != "manual":
                return core.snapshot()
            existing = set(playlist.entries)
            for md5 in md5s or []:
                if md5 in core.library.musics and md5 not in existing:
                    playlist.entries.append(md5)
                    existing.add(md5)
            core.playlists.touch(uid)
            core.playlists.save()
            return core.snapshot()

    def remove_playlist_song(self, uid: str, md5: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or playlist.kind != "manual":
                return core.snapshot()
            playlist.entries = [item for item in playlist.entries if item != md5]
            core.playlists.touch(uid)
            core.playlists.save()
            return core.snapshot()

    # ---------- 条件 ----------

    def add_filter(self, uid: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or playlist.kind not in ("filter", "weighted"):
                return core.snapshot()
            if playlist.kind == "weighted":
                playlist.filters.append(Filter(mode="", target="music", values=[], weight=1.0))
            else:
                playlist.filters.append(Filter(mode="include", target="music", values=[]))
            core.playlists.touch(uid)
            core.playlists.save()
            return core.snapshot()

    def update_filter(self, uid: str, index: int, patch: dict[str, Any]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or playlist.kind not in ("filter", "weighted"):
                return core.snapshot()
            if not 0 <= index < len(playlist.filters):
                return core.snapshot()
            weighted = playlist.kind == "weighted"
            condition = playlist.filters[index]
            # 先在副本上改并完整校验：非法值（例如不是 md5 的标识）一旦写进内存
            # 或落盘，下次加载会把整条歌单当坏记录丢掉。
            candidate = Filter(
                mode=condition.mode,
                target=condition.target,
                values=list(condition.values),
                weight=condition.weight,
            )
            if isinstance(patch, dict):
                if not weighted:
                    mode = patch.get("mode")
                    if mode in FILTER_MODES:
                        candidate.mode = mode
                target = patch.get("target")
                if target in FILTER_TARGETS:
                    candidate.target = target
                values = patch.get("values")
                if isinstance(values, list):
                    candidate.values = [str(value) for value in values]
                if weighted and "weight" in patch:
                    raw_weight = patch.get("weight")
                    if (
                        not isinstance(raw_weight, bool)
                        and isinstance(raw_weight, (int, float))
                        and math.isfinite(float(raw_weight))
                    ):
                        candidate.weight = float(raw_weight)
            try:
                candidate.normalize(weighted=weighted)
                candidate.validate(weighted=weighted)
            except Exception:
                return core.snapshot()
            playlist.filters[index] = candidate
            core.playlists.touch(uid)
            core.playlists.save()
            return core.snapshot()

    def remove_filter(self, uid: str, index: int) -> dict[str, Any]:
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or playlist.kind not in ("filter", "weighted"):
                return core.snapshot()
            if 0 <= index < len(playlist.filters):
                del playlist.filters[index]
                # 删掉最后一条时补回默认条件，内存状态与下次加载一致。
                playlist.normalize()
                core.playlists.touch(uid)
                core.playlists.save()
            return core.snapshot()

    def reorder_filters(self, uid: str, order: list[int]) -> dict[str, Any]:
        """条件行按拖出来的顺序落盘；``order`` 是拖动前的下标顺序。

        没出现在 ``order`` 里的条件留在末尾，不会被丢掉——界面只传可见的那些。
        """
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None or playlist.kind not in ("filter", "weighted"):
                return core.snapshot()
            current = list(playlist.filters)
            picked: list[Filter] = []
            used: set[int] = set()
            for raw in order or []:
                try:
                    index = int(raw)
                except (TypeError, ValueError):
                    continue
                if 0 <= index < len(current) and index not in used:
                    used.add(index)
                    picked.append(current[index])
            for index, condition in enumerate(current):
                if index not in used:
                    picked.append(condition)
            if any(before is not after for before, after in zip(picked, current, strict=True)):
                playlist.filters = picked
                core.playlists.touch(uid)
                core.playlists.save()
            return core.snapshot()

    # ---------- 解析 ----------

    def get_playlist_songs(self, uid: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            try:
                weighted = core.playlists.is_weighted(uid)
                weights = core.playlists.weights(uid, core.library) if weighted else {}
                content = None if weighted else core.playlists.resolve(uid, core.library)
            except PlaylistCycleError as error:
                return {"ok": False, "message": core.cycle_message(error), "items": []}
            except Exception as error:
                logger.error("解析歌单失败：%s（%s）", uid, error)
                return {"ok": False, "message": f"解析歌单失败：{error}", "items": []}
            scan = core.snapshots.library_scan()
            missing = scan["missing"]
            tag_issues = scan["tag_issues"]
            if weighted:

                def weight_key(item: tuple[str, float]) -> tuple[float, str, str]:
                    md5, weight = item
                    music = core.library.musics.get(md5)
                    return (-weight, (music.title if music else md5).casefold(), md5)

                ordered = sorted(
                    ((md5, weight) for md5, weight in weights.items() if weight > 0),
                    key=weight_key,
                )
                items = []
                for md5, weight in ordered:
                    if md5 not in core.library.musics:
                        continue
                    payload = core.snapshots.music_payload(
                        core.library.musics[md5], missing, tag_issues
                    )
                    payload["weight"] = weight
                    items.append(payload)
                return {"ok": True, "ordered": True, "weighted": True, "items": items}
            items = [
                core.snapshots.music_payload(core.library.musics[md5], missing, tag_issues)
                for md5 in (content.md5s if content is not None else [])
                if md5 in core.library.musics
            ]
            return {
                "ok": True,
                "ordered": bool(content.ordered) if content is not None else False,
                "items": items,
            }
