"""歌曲编辑、批量操作与自适应统计。"""

from __future__ import annotations

import logging
import math
from typing import Any

from app import i18n
from app.core.adaptation import (
    Params,
    base_percent,
    effective,
    skip_probability,
    skip_rate,
)
from app.errors import PlaylistCycleError
from app.models import Music

logger = logging.getLogger(__name__)

ADAPTATION_KEYS = ("window", "min_plays", "base", "skip_percent")


def params_dict(params: Params) -> dict[str, Any]:
    return {
        "window": params.window,
        "min_plays": params.min_plays,
        "base": params.base,
        "base_percent": base_percent(params.base),
        "skip_percent": params.skip_percent,
    }


class SongsService:
    def __init__(self, core) -> None:
        self.core = core

    # ---------- 歌曲编辑 ----------

    def _music(self, md5: str) -> Music | None:
        return self.core.library.musics.get(md5)

    def _touch(self, music: Music) -> None:
        music.updated_at = self.core.now()

    def update_music_name(self, md5: str, value: str) -> dict[str, Any]:
        with self.core.lock:
            music = self._music(md5)
            name = (value or "").strip()
            if music is None or not name:
                return {"ok": False}
            if music.names:
                music.names[0] = name
            else:
                music.names = [name]
            self._touch(music)
            self.core.library.save()
            return {"ok": True}

    def set_music_authors(self, md5: str, uids: list[str]) -> dict[str, Any]:
        with self.core.lock:
            library = self.core.library
            music = self._music(md5)
            if music is None:
                return self.core.snapshot()
            seen: set[str] = set()
            authors: list[str] = []
            for uid in uids or []:
                if uid in library.authors and uid not in seen:
                    seen.add(uid)
                    authors.append(uid)
            music.authors = authors
            self._touch(music)
            library.save()
            return self.core.snapshot()

    def toggle_music_tag(self, md5: str, tag_uid: str, on: bool) -> dict[str, Any]:
        with self.core.lock:
            library = self.core.library
            music = self._music(md5)
            tag = library.all_tags().get(tag_uid)
            if music is None or tag is None:
                return self.core.snapshot()
            group = self._tag_group_of(tag_uid)
            tags = list(music.tags)
            if on:
                if group is not None and group.unique:
                    group_tags = {item.uid for item in group.tags}
                    tags = [uid for uid in tags if uid not in group_tags]
                if tag_uid not in tags:
                    tags.append(tag_uid)
            else:
                tags = [uid for uid in tags if uid != tag_uid]
            music.tags = tags
            self._touch(music)
            library.save()
            return self.core.snapshot()

    def _tag_group_of(self, tag_uid: str):
        for group in self.core.library.tag_groups.values():
            if any(tag.uid == tag_uid for tag in group.tags):
                return group
        return None

    def add_alias(self, md5: str, name: str) -> dict[str, Any]:
        with self.core.lock:
            music = self._music(md5)
            text = (name or "").strip()
            if music is None or not text:
                return self.core.snapshot()
            if text not in music.names:
                music.names.append(text)
                self._touch(music)
                self.core.library.save()
            return self.core.snapshot()

    def remove_alias(self, md5: str, index: int) -> dict[str, Any]:
        with self.core.lock:
            music = self._music(md5)
            if music is None:
                return self.core.snapshot()
            position = index + 1
            if 1 <= position < len(music.names):
                del music.names[position]
                self._touch(music)
                self.core.library.save()
            return self.core.snapshot()

    def move_alias(self, md5: str, index: int, delta: int) -> dict[str, Any]:
        with self.core.lock:
            music = self._music(md5)
            if music is None:
                return self.core.snapshot()
            source = index + 1
            target = source + delta
            if 1 <= source < len(music.names) and 1 <= target < len(music.names):
                music.names[source], music.names[target] = (
                    music.names[target],
                    music.names[source],
                )
                self._touch(music)
                self.core.library.save()
            return self.core.snapshot()

    # ---------- 批量操作 ----------

    def batch_add_tags(
        self, md5s: list[str], tag_uids: list[str], clear_groups: bool = False
    ) -> dict[str, Any]:
        with self.core.lock:
            library = self.core.library
            tags = library.all_tags()
            chosen = [tags[uid] for uid in tag_uids or [] if uid in tags]
            targets = [library.musics[md5] for md5 in md5s or [] if md5 in library.musics]
            group_of = {
                tag.uid: group for group in library.tag_groups.values() for tag in group.tags
            }
            for music in targets:
                current = list(music.tags)
                if clear_groups:
                    groups = {group_of[tag.uid].uid for tag in chosen if tag.uid in group_of}
                    group_tags = {
                        item.uid
                        for group in library.tag_groups.values()
                        if group.uid in groups
                        for item in group.tags
                    }
                    current = [uid for uid in current if uid not in group_tags]
                for tag in chosen:
                    group = group_of.get(tag.uid)
                    if group is not None and group.unique:
                        group_tags = {item.uid for item in group.tags}
                        current = [uid for uid in current if uid not in group_tags]
                    if tag.uid not in current:
                        current.append(tag.uid)
                music.tags = current
                self._touch(music)
            if targets:
                library.save()
            return self.core.snapshot()

    def batch_add_to_playlist(self, md5s: list[str], playlist_uid: str) -> dict[str, Any]:
        with self.core.lock:
            playlists = self.core.playlists
            playlist = playlists.get(playlist_uid)
            if playlist is None or playlist.kind != "manual":
                return self.core.snapshot()
            existing = set(playlist.entries)
            added = 0
            for md5 in md5s or []:
                if md5 in self.core.library.musics and md5 not in existing:
                    playlist.entries.append(md5)
                    existing.add(md5)
                    added += 1
            if added:
                playlists.touch(playlist.uid)
                playlists.save()
            return self.core.snapshot()

    # ---------- 自适应 ----------

    def update_adaptation(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self.core.lock:
            playlists = self.core.playlists
            playlist = playlists.get(uid)
            if playlist is None:
                return self.core.snapshot()
            if isinstance(patch, dict):
                if isinstance(patch.get("enabled"), bool):
                    playlist.adaptation.enabled = patch["enabled"]
                for key in ADAPTATION_KEYS:
                    if key not in patch:
                        continue
                    value = patch[key]
                    if value is None:
                        setattr(playlist.adaptation, key, None)
                        continue
                    if isinstance(value, bool):
                        continue
                    try:
                        number = float(value)
                        if not math.isfinite(number):
                            continue
                        setattr(
                            playlist.adaptation,
                            key,
                            number if key == "base" else int(number),
                        )
                    except (TypeError, ValueError):
                        continue
            playlist.adaptation.normalize()
            playlists.touch(uid)
            playlists.save()
            return self.core.snapshot()

    def get_playlist_stats(self, uid: str) -> dict[str, Any]:
        """统计抽屉的数据：参数、每首歌的记录数与下次跳过概率。"""
        core = self.core
        with core.lock:
            playlist = core.playlists.get(uid)
            if playlist is None:
                return {"ok": False, "rows": []}
            defaults = core.adaptation_defaults()
            params = effective(playlist.adaptation, defaults)
            try:
                md5s = core.playlists.possible_md5s(uid, core.library)
            except PlaylistCycleError as error:
                return {"ok": False, "message": core.cycle_message(error), "rows": []}
            except Exception as error:
                logger.error("解析歌单失败：%s（%s）", uid, error)
                return {"ok": False, "message": f"解析歌单失败：{error}", "rows": []}

            summary = core.stats.summary(uid)
            totals = core.totals.summary()
            rows: list[dict[str, Any]] = []
            for md5 in md5s:
                music = core.library.musics.get(md5)
                if music is None:
                    continue
                item = summary.get(md5) or {}
                records = str(item.get("records", ""))
                rows.append(
                    {
                        "md5": md5,
                        "title": music.title,
                        "total": len(records),
                        "skips": records.count("1"),
                        "rate": skip_rate(records),
                        "auto_skipped": int(item.get("auto_skipped", 0) or 0),
                        "full_plays": int(item.get("full_plays", 0) or 0),
                        # 总播放次数与自适应无关：换个歌单看也是同一个数。
                        "total_plays": int(totals.get(md5, 0)),
                        "probability": skip_probability(records, params),
                    }
                )
            return {
                "ok": True,
                "enabled": playlist.adaptation.enabled,
                "params": params_dict(params),
                "defaults": params_dict(defaults),
                "overridden": {
                    key: getattr(playlist.adaptation, key) is not None for key in ADAPTATION_KEYS
                },
                "rows": rows,
            }

    def get_music_stats(self, md5: str) -> dict[str, Any]:
        """歌曲详情用：只看「默认歌单」这一套配置与记录。

        自适应是按歌单各自独立配置的，同一首歌在不同歌单里的记录互不相干；
        歌曲页没有「哪个歌单」的上下文，约定用默认歌单的数据。
        """
        core = self.core
        with core.lock:
            if md5 not in core.library.musics:
                return {"ok": False}
            playlist = core.playlists.default()
            defaults = core.adaptation_defaults()
            params = effective(playlist.adaptation, defaults)
            try:
                in_playlist = md5 in core.playlists.possible_md5s(playlist.uid, core.library)
            except Exception:
                in_playlist = False
            summary = core.stats.summary(playlist.uid).get(md5) or {}
            records = str(summary.get("records", ""))
            return {
                "ok": True,
                "playlist": {
                    "uid": playlist.uid,
                    "title": playlist.name or i18n.t("overview.default_playlist"),
                    "enabled": playlist.adaptation.enabled,
                },
                "in_playlist": in_playlist,
                "params": params_dict(params),
                "total": len(records),
                "skips": records.count("1"),
                "rate": skip_rate(records),
                "auto_skipped": int(summary.get("auto_skipped", 0) or 0),
                "full_plays": int(summary.get("full_plays", 0) or 0),
                # 总播放次数是全库一份，与这首歌在不在默认歌单里无关。
                "total_plays": core.totals.get(md5),
                "probability": skip_probability(records, params),
            }

    def reset_stats(self, uid: str, md5: str = "") -> dict[str, Any]:
        core = self.core
        with core.lock:
            if core.playlists.get(uid) is None:
                return core.snapshot()
            if md5:
                core.stats.drop(uid, md5)
            else:
                core.stats.reset(uid)
            snapshot = core.snapshot()
            snapshot["message"] = i18n.t("adaptation.cleared")
            return snapshot
