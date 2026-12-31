"""管理器的番茄钟接口。

番茄钟的 CRUD、导入任务与资源 URL 独立成服务对象，通过显式的
``ManagerPomodoroHost`` 协议拿到共享状态（库、歌单、锁、任务表、对话框），
不再依赖「宿主类上碰巧有哪些属性」。``ManagerApi`` 只保留一行转发。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import webview

from app import i18n, paths
from app.core import pomodoro_media
from app.core.pomodoro import (
    ASSET_KINDS,
    BACKGROUND_MODES,
    DUCK_MS_MAX,
    DUCK_RATIO_MAX,
    FADE_IN_MS_MAX,
    FONTS,
    HUD_SCALE_MAX,
    HUD_SCALE_MIN,
    PLAY_ORDERS,
    PREP_MAX,
    RECORD_MINUTES_MAX,
    PomodoroStore,
)
from app.core.pomodoro_sessions import SessionLog
from app.errors import ActionError, DataError
from app.ui.media import MediaHub

if TYPE_CHECKING:  # pragma: no cover - 仅类型检查用
    from app.core.playlists import PlaylistStore

logger = logging.getLogger(__name__)

POMODORO_KINDS = ("pomodoro", "duration_mode", "background", "ring", "environment")
#: 番茄分区里可以被「选中」的全部类型，含总览。
POMODORO_SELECTION_KINDS = ("pomodoro_overview",) + POMODORO_KINDS


def is_pomodoro_selection(kind: object) -> bool:
    return kind in POMODORO_SELECTION_KINDS


ASSET_FILTERS = {
    "background": (
        "图片或视频 (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif;*.mp4;*.mov;*.mkv;*.webm;*.avi)",
    ),
    "ring": ("提示音 (*.mp3;*.ogg)",),
    "environment": ("环境音 (*.mp3;*.ogg;*.mp4;*.m4a)",),
}


def _stats(stats) -> dict[str, int]:
    return {
        "focus_ms": stats.focus_ms,
        "rest_ms": stats.rest_ms,
        "total_ms": stats.total_ms,
        "sessions": stats.sessions,
        "last_used_at": stats.last_used_at,
    }


class ManagerPomodoroHost(Protocol):
    """番茄钟服务需要宿主提供的全部能力。"""

    lock: threading.RLock
    pomodoro: PomodoroStore
    pomo_sessions: SessionLog
    playlists: PlaylistStore
    _pomo_media: MediaHub
    section: str
    selection: dict[str, str] | None

    def snapshot(self) -> dict[str, Any]: ...

    def fail_message(self, message: str) -> dict[str, Any]: ...

    def playlist_title(self, uid: str) -> str: ...

    def register_task(self, payload: dict[str, Any]) -> str: ...

    def finish_task(
        self,
        task_id: str,
        error: str = "",
        result: dict[str, Any] | None = None,
    ) -> None: ...

    def dialog_paths(
        self,
        kind,
        *,
        directory: Path | str,
        multiple: bool = False,
        file_types: tuple[str, ...] | None = None,
    ) -> list[str]: ...

    def start_dir(self) -> str: ...


class ManagerPomodoroApi:
    def __init__(self, core: ManagerPomodoroHost) -> None:
        self.core = core

    # ---------- 快照 ----------

    def snapshot(self) -> dict[str, Any]:
        core = self.core
        core.pomodoro.reload_if_changed()
        core.pomo_sessions.reload_if_changed()
        items = [self._pomodoro_item_payload(item) for item in core.pomodoro.item_list()]
        modes = [self._pomodoro_mode_payload(mode) for mode in core.pomodoro.mode_list()]
        backgrounds = [
            self._pomodoro_background_payload(record) for record in core.pomodoro.background_list()
        ]
        rings = [self._pomodoro_audio_payload(record) for record in core.pomodoro.ring_list()]
        environments = [
            self._pomodoro_audio_payload(record) for record in core.pomodoro.environment_list()
        ]
        recent_used = sorted(
            items,
            key=lambda item: item["stats"]["last_used_at"],
            reverse=True,
        )[:5]
        recent_edited = sorted(items, key=lambda item: item["updated_at"], reverse=True)[:5]
        return {
            "items": items,
            "duration_modes": modes,
            "backgrounds": backgrounds,
            "rings": rings,
            "environments": environments,
            "sessions": [record.to_dict() for record in reversed(core.pomo_sessions.entries())],
            "overview": {
                "total": _stats(core.pomodoro.total),
                "counts": {
                    "items": len(items),
                    "duration_modes": len(modes),
                    "backgrounds": len(backgrounds),
                    "rings": len(rings),
                    "environments": len(environments),
                },
                "recent_used": [
                    {
                        "uid": item["uid"],
                        "name": item["name"],
                        "summary": item["summary"],
                        "stats": item["stats"],
                    }
                    for item in recent_used
                    if item["stats"]["last_used_at"] > 0
                ],
                "recent_edited": [
                    {
                        "uid": item["uid"],
                        "name": item["name"],
                        "summary": item["summary"],
                        "updated_at": item["updated_at"],
                    }
                    for item in recent_edited
                ],
            },
            "options": {
                "background_modes": list(BACKGROUND_MODES),
                "fonts": list(FONTS),
                "orders": list(PLAY_ORDERS),
                "playlists": [
                    {"uid": playlist.uid, "title": core.playlist_title(playlist.uid)}
                    for playlist in core.playlists.all()
                    if not playlist.hidden_in_player
                ],
            },
            "preferences": {
                "music_volume": core.pomodoro.music_volume,
                "environment_volume": core.pomodoro.environment_volume,
                "hud_scale": core.pomodoro.hud_scale,
                "hud_scale_min": HUD_SCALE_MIN,
                "hud_scale_max": HUD_SCALE_MAX,
                "prep_seconds": core.pomodoro.prep_seconds,
                "prep_seconds_max": PREP_MAX,
                "duck_ms": core.pomodoro.duck_ms,
                "duck_ms_max": DUCK_MS_MAX,
                "duck_ratio": core.pomodoro.duck_ratio,
                "duck_ratio_max": DUCK_RATIO_MAX,
                "fade_in_ms": core.pomodoro.fade_in_ms,
                "fade_in_ms_max": FADE_IN_MS_MAX,
                "record_minutes": core.pomodoro.record_minutes,
                "record_minutes_max": RECORD_MINUTES_MAX,
            },
        }

    def set_pomodoro_preferences(self, patch: object = None) -> dict[str, Any]:
        """番茄钟的全局偏好：两个音量、计时器比例与一轮的四个节奏参数。

        manager 与 player 改的是同一份值；player 只动音量与比例。
        """
        core = self.core
        with core.lock:
            try:
                core.pomodoro.set_preferences(patch if isinstance(patch, dict) else {})
            except Exception:
                logger.exception("保存番茄钟偏好失败")
                return core.fail_message(i18n.t("pomodoro.invalid"))
            return core.snapshot()

    def _pomodoro_item_payload(self, item) -> dict[str, Any]:
        mode = self.core.pomodoro.find_mode(item.duration_mode)
        return {
            "uid": item.uid,
            "name": item.name,
            "description": item.description,
            "duration_mode": item.duration_mode,
            "duration_mode_name": mode.name if mode else "",
            "summary": mode.summary if mode else "",
            "total_minutes": mode.total_minutes if mode else 0,
            "background": item.background,
            "background_mode": item.background_mode,
            "focus": item.focus.to_dict(),
            "rest": item.rest.to_dict(),
            "ring": item.ring,
            "environment": item.environment,
            "font": item.font,
            "created_at": item.created_at,
            "updated_at": item.updated_at,
            "stats": _stats(self.core.pomodoro.stats_for(item.uid)),
        }

    def _pomodoro_mode_payload(self, mode) -> dict[str, Any]:
        count = sum(
            1 for item in self.core.pomodoro.items.values() if item.duration_mode == mode.uid
        )
        return {
            "uid": mode.uid,
            "name": mode.name,
            "description": mode.description,
            "segments": list(mode.segments),
            "summary": mode.summary,
            "total_minutes": mode.total_minutes,
            "count": count,
            "created_at": mode.created_at,
            "updated_at": mode.updated_at,
        }

    def _pomodoro_background_payload(self, record) -> dict[str, Any]:
        path = paths.data_path(record.file)
        return {
            **record.to_dict(),
            "url": self._pomodoro_asset_url(path),
            "exists": path.is_file(),
        }

    def _pomodoro_audio_payload(self, record) -> dict[str, Any]:
        path = paths.data_path(record.file)
        return {
            **record.to_dict(),
            "url": self._pomodoro_asset_url(path),
            "exists": path.is_file(),
        }

    def _pomodoro_asset_url(self, path: Path) -> str:
        try:
            return self.core._pomo_media.url(path.parent, path.name)
        except OSError:
            logger.exception("番茄钟媒体服务不可用：%s", path)
            return ""

    # ---------- 选择 ----------

    def select_pomodoro_overview(self) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.section = "pomodoro"
            core.selection = {"kind": "pomodoro_overview", "uid": ""}
            return core.snapshot()

    # ---------- 番茄钟 ----------

    def create_pomodoro(self, name: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            try:
                item = core.pomodoro.create_item(str(name or ""))
            except DataError as error:
                return core.fail_message(str(error))
            core.section = "pomodoro"
            core.selection = {"kind": "pomodoro", "uid": item.uid}
            return core.snapshot()

    def update_pomodoro(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            try:
                core.pomodoro.update_item(uid, patch if isinstance(patch, dict) else {})
            except DataError as error:
                return core.fail_message(str(error))
            return core.snapshot()

    def rename_pomodoro(self, uid: str, name: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            try:
                core.pomodoro.update_item(uid, {"name": str(name or "")})
            except DataError:
                return {"ok": False}
            return {"ok": True}

    def delete_pomodoro(self, uid: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.pomodoro.delete_item(uid)
            if core.selection and core.selection.get("uid") == uid:
                core.selection = {"kind": "pomodoro_overview", "uid": ""}
            return core.snapshot()

    def reorder_pomodoros(self, order: list[str]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.pomodoro.reorder_items([str(uid) for uid in order or []])
            return core.snapshot()

    # ---------- 时长模式 ----------

    def create_duration_mode(self, name: str, segments: list[int]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            try:
                mode = core.pomodoro.create_mode(str(name or ""), list(segments or []))
            except DataError as error:
                return core.fail_message(str(error))
            core.section = "pomodoro"
            core.selection = {"kind": "duration_mode", "uid": mode.uid}
            return core.snapshot()

    def update_duration_mode(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            try:
                core.pomodoro.update_mode(uid, patch if isinstance(patch, dict) else {})
            except DataError as error:
                return core.fail_message(str(error))
            return core.snapshot()

    def rename_duration_mode(self, uid: str, name: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            try:
                core.pomodoro.update_mode(uid, {"name": str(name or "")})
            except DataError:
                return {"ok": False}
            return {"ok": True}

    def delete_duration_mode(self, uid: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            if not core.pomodoro.delete_mode(uid):
                snapshot = core.snapshot()
                snapshot["ok"] = False
                snapshot["message"] = i18n.t("pomodoro.mode.last")
                return snapshot
            if core.selection and core.selection.get("uid") == uid:
                core.selection = {"kind": "pomodoro_overview", "uid": ""}
            return core.snapshot()

    def reorder_duration_modes(self, order: list[str]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.pomodoro.reorder_modes([str(uid) for uid in order or []])
            return core.snapshot()

    # ---------- 资源 ----------

    def update_pomodoro_asset(self, kind: str, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        """改资源的名称与描述。只返回 ``{"ok"}``：输入框逐字符触发，不重绘整页。"""
        if not isinstance(patch, dict):
            return {"ok": False}
        core = self.core
        with core.lock:
            try:
                if kind == "background":
                    core.pomodoro.update_background(uid, patch)
                elif kind == "ring":
                    core.pomodoro.update_ring(uid, patch)
                elif kind == "environment":
                    core.pomodoro.update_environment(uid, patch)
                else:
                    return {"ok": False}
            except DataError:
                return {"ok": False}
            return {"ok": True}

    def delete_background(self, uid: str) -> dict[str, Any]:
        return self._delete_asset("background", uid)

    def delete_ring(self, uid: str) -> dict[str, Any]:
        return self._delete_asset("ring", uid)

    def delete_environment(self, uid: str) -> dict[str, Any]:
        return self._delete_asset("environment", uid)

    def _delete_asset(self, kind: str, uid: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            if kind == "background":
                record = core.pomodoro.delete_background(uid)
            elif kind == "ring":
                record = core.pomodoro.delete_ring(uid)
            else:
                record = core.pomodoro.delete_environment(uid)
            if record is not None:
                try:
                    paths.data_path(record.file).unlink(missing_ok=True)
                except OSError:
                    logger.exception("删除番茄钟资源文件失败：%s", record.file)
            if core.selection and core.selection.get("uid") == uid:
                core.selection = {"kind": "pomodoro_overview", "uid": ""}
            return core.snapshot()

    def reorder_backgrounds(self, order: list[str]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.pomodoro.reorder_backgrounds([str(uid) for uid in order or []])
            return core.snapshot()

    def reorder_rings(self, order: list[str]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.pomodoro.reorder_rings([str(uid) for uid in order or []])
            return core.snapshot()

    def reorder_environments(self, order: list[str]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.pomodoro.reorder_environments([str(uid) for uid in order or []])
            return core.snapshot()

    # ---------- 导入 ----------

    def browse_pomodoro_asset(self, kind: str) -> dict[str, Any]:
        if kind not in ASSET_FILTERS:
            return {"path": ""}
        core = self.core
        picked = core.dialog_paths(
            webview.OPEN_DIALOG,
            directory=core.start_dir(),
            file_types=ASSET_FILTERS[kind],
        )
        return {"path": picked[0] if picked else ""}

    def probe_pomodoro_source(self, path: str) -> dict[str, Any]:
        try:
            return {"ok": True, **pomodoro_media.probe_source(Path(str(path)))}
        except (ActionError, OSError) as error:
            return {"ok": False, "message": str(error)}

    def start_pomodoro_import(
        self,
        kind: str,
        path: str,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if kind not in ASSET_KINDS:
            return {"task_id": ""}
        source = Path(str(path))
        if not source.is_file():
            return {"task_id": ""}
        core = self.core
        task_id = core.register_task(
            {
                "state": "running",
                "kind": "pomodoro",
                "asset_kind": kind,
                "done": 0,
                "total": 1,
                "current": source.name,
                "imported": [],
                "errors": [],
                "result": None,
                "options": options if isinstance(options, dict) else {},
            }
        )
        thread = threading.Thread(
            target=self._run_pomodoro_import,
            args=(task_id, kind, source, options),
            name="pomodoro-import",
            daemon=True,
        )
        thread.start()
        return {"task_id": task_id}

    def _run_pomodoro_import(
        self,
        task_id: str,
        kind: str,
        source: Path,
        options: dict[str, Any] | None,
    ) -> None:
        core = self.core
        try:
            if kind == "background":
                record = pomodoro_media.import_background(
                    core.pomodoro,
                    source,
                    pomodoro_media.SegmentOptions.from_dict(options),
                )
            elif kind == "ring":
                record = pomodoro_media.import_ring(core.pomodoro, source)
            else:
                record = pomodoro_media.import_environment(
                    core.pomodoro,
                    source,
                    pomodoro_media.SegmentOptions.from_dict(options),
                )
        except Exception as error:  # 单个资源失败要让进度框能退出
            logger.warning("番茄钟资源导入失败：%s（%s）", source, error)
            core.finish_task(task_id, error=f"{source.name}：{error}")
            return
        with core.lock:
            core.section = "pomodoro"
            core.selection = {"kind": kind, "uid": record.uid}
            core.finish_task(
                task_id,
                result={"uid": record.uid, "kind": kind, "name": record.name},
            )


def make_store(base: Path) -> PomodoroStore:
    return PomodoroStore(base / "pomodoro.json")


def make_session_log(base: Path) -> SessionLog:
    return SessionLog(base / "pomodoro-sessions.json")


def make_media_hub() -> MediaHub:
    return MediaHub()
