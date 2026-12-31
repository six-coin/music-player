"""管理器快照的组装与磁盘扫描缓存。

每次点击都重扫全库的 ``stat``（缺文件、孤儿文件）是界面卡顿的主要来源；
这里把扫描结果按「库修订号 + 音乐目录签名」缓存，库或目录没变就直接复用。
标签约束、失效引用只依赖内存里的库，按库修订号缓存即可；歌单计数按
「库修订号 + 歌单修订号」缓存。任何一处变化都会让对应缓存自然失效。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from app import i18n, keymap, logging_setup, paths
from app import version as version_module
from app.core import integrity, pomodoro_models
from app.errors import PlaylistCycleError
from app.models import (
    ADAPTATION_DEFAULTS,
    BASE_MAX,
    BASE_MIN,
    SKIP_PERCENT_MAX,
    SKIP_PERCENT_MIN,
    WINDOW_MAX,
    WINDOW_MIN,
    Music,
)
from app.settings import DEFAULTS
from app.system import theme as theme_tool

if TYPE_CHECKING:  # pragma: no cover - 仅类型检查用
    from app.ui.manager.core import ManagerCore

RECENT_LIMIT = 5


def join_names(items: list[str]) -> str:
    """列举分隔符跟着界面语言走：中文用顿号，英文用逗号。"""
    return i18n.t("list.separator").join(items)


def limits_payload() -> dict[str, Any]:
    """数值边界与出厂默认值：前端展示的范围统一从这里取，不再各抄一份。"""
    return {
        "adaptation": {
            "window": [WINDOW_MIN, WINDOW_MAX],
            "min_plays": [0, WINDOW_MAX],
            "base": [round(BASE_MIN * 100), round(BASE_MAX * 100)],
            "skip_percent": [SKIP_PERCENT_MIN, SKIP_PERCENT_MAX],
        },
        "log_retention_days": [
            logging_setup.MIN_RETENTION_DAYS,
            logging_setup.MAX_RETENTION_DAYS,
        ],
        "pomodoro": {
            "segment_minutes": [
                pomodoro_models.SEGMENT_MIN_MINUTES,
                pomodoro_models.SEGMENT_MAX_MINUTES,
            ],
            "mode_segments": [
                pomodoro_models.MODE_MIN_SEGMENTS,
                pomodoro_models.MODE_MAX_SEGMENTS,
            ],
            "hud_scale_percent": [
                round(pomodoro_models.HUD_SCALE_MIN * 100),
                round(pomodoro_models.HUD_SCALE_MAX * 100),
            ],
            "default_segments": list(pomodoro_models.DEFAULT_MODE_SEGMENTS),
        },
        "defaults": {
            "base_percent": round(ADAPTATION_DEFAULTS["base"] * 100),
            "log_retention_days": logging_setup.DEFAULT_RETENTION_DAYS,
            "audition_volume": DEFAULTS["audition"]["volume"],
            "player_volume": DEFAULTS["player"]["volume"],
        },
    }


def _music_dir_signature() -> tuple[str, tuple[int, int] | None]:
    """音乐目录的身份签名：路径 + 目录自身 mtime/size。

    外部进程在目录里增删文件会更新目录 mtime，据此让缺文件/孤儿文件缓存失效。
    """
    music_dir = paths.MUSIC_DIR
    try:
        stat = music_dir.stat()
        stamp: tuple[int, int] | None = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        stamp = None
    return str(music_dir), stamp


class SnapshotBuilder:
    """按 ``ManagerCore`` 的状态组装完整快照。"""

    def __init__(self, core: ManagerCore) -> None:
        self._core = core
        self._scan_key: tuple[Any, ...] | None = None
        self._scan: dict[str, Any] | None = None
        self._playlist_key: tuple[int, int] | None = None
        self._playlist_count_cache: dict[str, dict[str, Any]] | None = None

    # ---------- 扫描缓存 ----------

    def _library_scan(self) -> dict[str, Any]:
        core = self._core
        library = core.library
        key = (library.revision, _music_dir_signature())
        if self._scan_key == key and self._scan is not None:
            return self._scan
        scan = {
            "missing": set(library.missing_files()),
            "tag_issues": set(library.tag_violations()),
            "orphans": integrity.orphan_paths(library),
            "broken": library.broken_references(),
        }
        self._scan = scan
        self._scan_key = key
        return scan

    def _playlist_counts(self) -> dict[str, dict[str, Any]]:
        core = self._core
        key = (core.library.revision, core.playlists.revision)
        if self._playlist_key == key and self._playlist_count_cache is not None:
            return self._playlist_count_cache
        counts: dict[str, dict[str, Any]] = {}
        for playlist in core.playlists.all():
            entry: dict[str, Any] = {"count": 0, "error": "", "error_detail": None}
            try:
                if core.playlists.is_weighted(playlist.uid):
                    # 权重歌单的曲目列表是每次解析随机生成的，列表里的数量按
                    # 「权重为正的歌曲数」展示，避免每次刷新数字都在跳。
                    weights = core.playlists.weights(playlist.uid, core.library)
                    entry["count"] = sum(1 for weight in weights.values() if weight > 0)
                else:
                    content = core.playlists.resolve(playlist.uid, core.library)
                    entry["count"] = len(content.md5s)
            except PlaylistCycleError as error:  # 循环引用不该让整个快照失败
                entry["error"] = str(error)
                entry["error_detail"] = core.cycle_detail(error)
            except Exception as error:
                entry["error"] = str(error)
                entry["error_detail"] = {"kind": "error", "chain": [], "text": str(error)}
            counts[playlist.uid] = entry
        self._playlist_count_cache = counts
        self._playlist_key = key
        return counts

    def library_scan(self) -> dict[str, Any]:
        """当前库的扫描结果（缺文件 / 标签约束 / 孤儿 / 失效引用），带缓存。"""
        return self._library_scan()

    def invalidate(self) -> None:
        """显式丢弃全部缓存（测试或需要强制重扫时用）。"""
        self._scan_key = None
        self._scan = None
        self._playlist_key = None
        self._playlist_count_cache = None

    # ---------- 组装 ----------

    def build(self) -> dict[str, Any]:
        core = self._core
        scan = self._library_scan()
        missing: set[str] = scan["missing"]
        tag_issues: set[str] = scan["tag_issues"]
        return {
            "ok": True,
            "message": "",
            "section": core.section,
            "selection": core.selection,
            "language": i18n.current(),
            "languages": [
                {"code": code, "name": name} for code, name in i18n.available_languages()
            ],
            "theme": theme_tool.resolve(str(core.settings.get("common", "theme", default="light"))),
            "version": version_module.version(),
            "first_run": core.first_run,
            "redirected_from": core.redirected_from,
            "data_dir": str(paths.DATA_DIR),
            "data_dir_next": str(paths.pending_data_dir() or ""),
            "data_dir_default": str(paths.DATA_DIR_DEFAULT),
            "data_dir_status": dict(paths.MIGRATION),
            "library": self._library_payload(missing, tag_issues),
            "playlists": self._playlist_payload(),
            "settings": core.settings.data,
            "keys": {
                "actions": {group: list(keymap.DEFAULTS[group]) for group in keymap.GROUPS},
                "defaults": {group: dict(keymap.DEFAULTS[group]) for group in keymap.GROUPS},
            },
            "status": core.status,
            "limits": limits_payload(),
            "counts": self._counts(),
            "overview": self._overview(scan),
            "pomodoro": core.pomodoro_api.snapshot() if core.pomodoro_api is not None else {},
            "warnings": list(core.warnings),
            "errors": [],
        }

    def _reference_counts(self) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
        """一次遍历算出标签、标签组、作者各被多少首歌引用。

        原来是「每个作者扫一遍全部歌曲」，作者上百个就是几十万次比较；
        改成遍历歌曲、给计数加一，代价与作者数量无关。
        """
        library = self._core.library
        group_of = {
            tag.uid: group.uid for group in library.tag_groups.values() for tag in group.tags
        }
        tag_counts: dict[str, int] = {}
        group_counts: dict[str, int] = {}
        author_counts: dict[str, int] = {}
        for music in library.musics.values():
            for uid in music.tags:
                tag_counts[uid] = tag_counts.get(uid, 0) + 1
            for uid in music.authors:
                author_counts[uid] = author_counts.get(uid, 0) + 1
            for group_uid in {group_of[uid] for uid in music.tags if uid in group_of}:
                group_counts[group_uid] = group_counts.get(group_uid, 0) + 1
        return tag_counts, group_counts, author_counts

    def _library_payload(self, missing: set[str], tag_issues: set[str]) -> dict[str, Any]:
        library = self._core.library
        tag_counts, group_counts, author_counts = self._reference_counts()
        # 标签组的顺序就是文件里的顺序：用户拖出来的顺序要能留住。
        tag_groups: list[dict[str, Any]] = []
        for group in library.tag_groups.values():
            payload = group.to_dict()
            payload["count"] = group_counts.get(group.uid, 0)
            for tag in payload["tags"]:
                tag["count"] = tag_counts.get(tag["uid"], 0)
            tag_groups.append(payload)

        # 作者不提供手动排序，展示时一律按名称。
        authors: list[dict[str, Any]] = []
        for author in sorted(library.authors.values(), key=lambda item: item.name.casefold()):
            payload = author.to_dict()
            payload["count"] = author_counts.get(author.uid, 0)
            authors.append(payload)

        return {
            "authors": authors,
            "tag_groups": tag_groups,
            "musics": [
                self.music_payload(music, missing, tag_issues)
                for music in self._sorted_musics()
            ],
        }

    def music_payload(
        self, music: Music, missing: set[str], tag_issues: set[str]
    ) -> dict[str, Any]:
        """单首歌的展示数据；歌单歌曲列表与快照共用。"""
        library = self._core.library
        payload = music.to_dict()
        payload["title"] = music.title
        payload["authors_text"] = join_names(library.music_authors(music))
        payload["missing"] = music.md5 in missing
        payload["tag_issue"] = music.md5 in tag_issues
        return payload

    def _sorted_musics(self) -> list[Music]:
        return sorted(self._core.library.musics.values(), key=lambda item: item.title.lower())

    def _playlist_payload(self) -> list[dict[str, Any]]:
        core = self._core
        counts = self._playlist_counts()
        # 顺序即文件里的数组顺序：歌单列表可以拖拽排序，排序结果要能留住。
        result: list[dict[str, Any]] = []
        for playlist in core.playlists.all():
            payload = playlist.to_dict()
            payload["title"] = playlist.name or i18n.t("overview.default_playlist")
            cached = counts.get(playlist.uid) or {
                "count": 0,
                "error": "",
                "error_detail": None,
            }
            payload["count"] = cached["count"]
            payload["error"] = cached["error"]
            payload["error_detail"] = cached["error_detail"]
            result.append(payload)
        return result

    def _counts(self) -> dict[str, int]:
        core = self._core
        counts = core.library.counts()
        counts["playlists"] = len(core.playlists.items)
        return counts

    def _overview(self, scan: dict[str, Any]) -> dict[str, Any]:
        core = self._core
        library = core.library
        now = int(time.time())
        musics = sorted(library.musics.values(), key=lambda item: item.created_at, reverse=True)
        recent_imported = [
            {
                "kind": "music",
                "md5": music.md5,
                "title": music.title,
                "subtitle": join_names(library.music_authors(music)),
                "at": music.created_at,
            }
            for music in musics[:RECENT_LIMIT]
        ]

        edited: list[dict[str, Any]] = [
            {
                "kind": "music",
                "md5": music.md5,
                "title": music.title,
                "subtitle": join_names(library.music_authors(music)),
                "at": music.updated_at or music.created_at,
            }
            for music in library.musics.values()
        ]
        edited.extend(
            {
                "kind": "playlist",
                "uid": playlist.uid,
                "title": playlist.name or i18n.t("overview.default_playlist"),
                "subtitle": i18n.t("nav.playlists"),
                "at": playlist.updated_at or playlist.created_at,
            }
            for playlist in core.playlists.all()
        )
        edited.sort(key=lambda item: item["at"], reverse=True)

        missing = scan["missing"]
        tag_issues = scan["tag_issues"]
        orphans = scan["orphans"]
        broken = scan["broken"]
        issues: list[dict[str, Any]] = []
        if tag_issues:
            issues.append({"kind": "missing_tag", "count": len(tag_issues)})
        if missing:
            issues.append({"kind": "missing_file", "count": len(missing)})
        if orphans:
            issues.append({"kind": "orphan_file", "count": len(orphans)})
        if broken:
            issues.append({"kind": "broken_reference", "count": len(broken)})

        return {
            "recent_imported": recent_imported,
            "recent_edited": edited[:RECENT_LIMIT],
            "issues": issues,
            "generated_at": now,
        }

