"""管理器的共享状态与生命周期。

``ManagerApi`` 只负责把网页调用分发给各领域服务；服务之间共享的数据目录、
内存库、锁、任务表与对话框入口都集中在这里。这样每个服务拿到的是一个明确的
``ManagerCore``，不再靠「继承一个巨大的类」去猜 ``self`` 上有什么。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

import webview

from app import i18n, paths
from app import version as version_module
from app.core.adaptation import Params, params_from_dict
from app.core.library import Library
from app.core.playlists import PlaylistStore
from app.core.stats import StatsStore
from app.core.totals import TotalStore
from app.errors import PlaylistCycleError
from app.models import new_uid
from app.settings import SettingsStore
from app.system import ffmpeg
from app.ui.manager.pomodoro_api import (
    is_pomodoro_selection,
    make_media_hub,
    make_session_log,
    make_store,
)
from app.ui.manager.snapshot import SnapshotBuilder

logger = logging.getLogger(__name__)

SECTIONS = ("overview", "songs", "playlists", "tags", "authors", "pomodoro", "settings")
MAX_TASKS = 20
AUDIO_FILTER = ("音频文件 (*.mp3;*.m4a)",)



class ManagerCore:
    """一次管理器会话的全部可变状态与共享工具。"""

    def __init__(
        self,
        config_dir: Path | None = None,
        first_run: bool = False,
        redirected_from: str = "",
    ) -> None:
        base = config_dir or paths.CONFIG_DIR
        self.base = base
        # 必须在 settings.load() 之前判断：它会把默认设置写到磁盘。
        self.first_run = first_run
        self.redirected_from = redirected_from
        self.library = Library(base / "library.json")
        self.playlists = PlaylistStore(base / "playlists.json")
        self.settings = SettingsStore(base / "settings.json")
        self.stats = StatsStore(base / "stats")
        self.totals = TotalStore(base / "totals.json")
        self.pomodoro = make_store(base)
        self.pomo_sessions = make_session_log(base)
        self._pomo_media = make_media_hub()
        self.warnings: list[str] = []
        self.section = "overview"
        self.selection: dict[str, str] | None = None
        self.status = self.system_status()
        self._media = None
        self.lock = threading.RLock()
        self._window = None
        self._tasks: dict[str, dict[str, Any]] = {}
        #: 用户点过「立即重启」：关窗后由 ``app.ui.manager.app`` 拉起新进程。
        self.restart_requested = False
        #: 由 ``ManagerApi`` 在构造时注入：快照里的番茄钟分区由它组装。
        self.pomodoro_api: Any = None
        self.snapshots = SnapshotBuilder(self)
        self._load()

    # ---------- 启动与生命周期 ----------

    def _load(self) -> None:
        self.warnings.extend(self.settings.load())
        # 日志文件在读到设置之前就开了（默认级别），这里补上用户选的那一份。
        self.settings.apply_log_settings()
        language = self.settings.get("common", "language", default=i18n.FALLBACK_LANGUAGE)
        i18n.set_language(str(language))
        self.warnings.extend(self.library.load())
        self.warnings.extend(self.playlists.load())
        self.warnings.extend(self.pomodoro.load_locked())
        self.warnings.extend(self.pomo_sessions.load())
        # 歌单可能在 manager 关着的时候被删掉：启动时把失效引用清掉。
        if self.pomodoro.sanitize_playlists(set(self.playlists.items)):
            self.pomodoro.save()

    def attach(self, window) -> None:
        self._window = window

    def close(self) -> None:
        try:
            with self.lock:
                self.library.save()
                self.playlists.save()
        except Exception as error:  # 关闭时保存失败不该挡住窗口退出
            logger.error("退出前保存失败：%s", error)
        if self._media is not None:
            self._media.stop()
            self._media = None
        self._pomo_media.stop()

    def retitle(self) -> None:
        """窗口标题跟着界面语言走；老版本 pywebview 没有 set_title。"""
        if self._window is None:
            return
        try:
            self._window.set_title(i18n.t("manager.title"))
        except Exception as error:
            logger.debug("修改窗口标题失败：%s", error)

    def sync_language(self) -> None:
        """设置里的语言变了就立刻生效：文案、窗口标题一起换。"""
        language = str(self.settings.get("common", "language", default=i18n.FALLBACK_LANGUAGE))
        if language == i18n.current():
            return
        if i18n.set_language(language) == language:
            self.retitle()

    # ---------- 快照与错误 ----------

    def snapshot(self) -> dict[str, Any]:
        return self.snapshots.build()

    def fail(self, key: str, **values: Any) -> dict[str, Any]:
        """带一句人话的失败快照；界面直接 toast 出来。"""
        return self.fail_message(i18n.t(key, **values))

    def fail_message(self, message: str) -> dict[str, Any]:
        snapshot = self.snapshot()
        snapshot["ok"] = False
        snapshot["message"] = message
        return snapshot

    # ---------- 选择 ----------

    def select_section(self, section: str) -> dict[str, Any]:
        with self.lock:
            if section in SECTIONS:
                self.section = section
                # 从歌曲 / 歌单切进番茄分区时，选中项还指着别的类型；不换成总览的话
                # 前端会先画一帧空详情，再被随后那次 select_pomodoro_overview 覆盖。
                # selection 在「什么都没选」时是 None，不能直接 .get。
                if section == "pomodoro" and not is_pomodoro_selection(
                    (self.selection or {}).get("kind")
                ):
                    self.selection = {"kind": "pomodoro_overview", "uid": ""}
            return self.snapshot()

    def select_item(self, kind: str, uid: str) -> dict[str, Any]:
        with self.lock:
            if kind == "music" and uid in self.library.musics:
                self.selection = {"kind": "music", "uid": uid}
                self.section = "songs"
            elif kind == "playlist" and uid in self.playlists.items:
                self.selection = {"kind": "playlist", "uid": uid}
                self.section = "playlists"
            elif kind == "tag_group" and uid in self.library.tag_groups:
                self.selection = {"kind": "tag_group", "uid": uid}
                self.section = "tags"
            elif kind == "author" and uid in self.library.authors:
                self.selection = {"kind": "author", "uid": uid}
                self.section = "authors"
            elif kind == "pomodoro" and uid in self.pomodoro.items:
                self.selection = {"kind": "pomodoro", "uid": uid}
                self.section = "pomodoro"
            elif kind == "duration_mode" and uid in self.pomodoro.duration_modes:
                self.selection = {"kind": "duration_mode", "uid": uid}
                self.section = "pomodoro"
            elif kind == "background" and uid in self.pomodoro.backgrounds:
                self.selection = {"kind": "background", "uid": uid}
                self.section = "pomodoro"
            elif kind == "ring" and uid in self.pomodoro.rings:
                self.selection = {"kind": "ring", "uid": uid}
                self.section = "pomodoro"
            elif kind == "environment" and uid in self.pomodoro.environments:
                self.selection = {"kind": "environment", "uid": uid}
                self.section = "pomodoro"
            return self.snapshot()

    # ---------- 歌单显示名 ----------

    def playlist_title(self, uid: str) -> str:
        playlist = self.playlists.get(uid)
        if playlist is None:
            return uid[:8]
        return playlist.name or i18n.t("overview.default_playlist")

    def cycle_detail(self, error: PlaylistCycleError) -> dict[str, Any]:
        """把循环链里的 uid 换成歌单名，界面直接画成卡片。"""
        chain = [self.playlist_title(uid) for uid in error.chain]
        return {"kind": "cycle", "chain": chain, "text": " → ".join(chain) or str(error)}

    def cycle_message(self, error: PlaylistCycleError) -> str:
        """给弹窗用的一句话；链里的 uid 换成歌单名。"""
        chain = " → ".join(self.playlist_title(uid) for uid in error.chain)
        return i18n.t("playlist.cycle_message", chain=chain or str(error))

    # ---------- 任务表 ----------

    def register_task(self, payload: dict[str, Any]) -> str:
        """登记一个任务并清掉过期的旧任务，任务表不会无限长。"""
        task_id = new_uid()
        with self.lock:
            self._tasks[task_id] = payload
            stale = [key for key, item in self._tasks.items() if item["state"] != "running"]
            for key in stale[: max(0, len(self._tasks) - MAX_TASKS)]:
                del self._tasks[key]
        return task_id

    def task(self, task_id: str) -> dict[str, Any] | None:
        """按 id 取任务；调用方需要自己持有 ``lock`` 再修改它。"""
        return self._tasks.get(task_id)

    def task_patch(self, task_id: str, **fields: Any) -> dict[str, Any] | None:
        with self.lock:
            task = self._tasks.get(task_id)
            if task is not None:
                task.update(fields)
            return task

    def finish_task(
        self,
        task_id: str,
        error: str = "",
        result: dict[str, Any] | None = None,
    ) -> None:
        with self.lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            task["state"] = "failed" if error else "done"
            task["current"] = ""
            if error:
                task["errors"].append(error)
            if result is not None:
                task["result"] = result

    def poll_task(self, task_id: str) -> dict[str, Any]:
        with self.lock:
            task = self._tasks.get(task_id)
            if task is None:
                return {"state": "missing", "done": 0, "total": 0, "current": "", "errors": []}
            return {
                "state": task["state"],
                "kind": task.get("kind", ""),
                "done": task["done"],
                "total": task["total"],
                "current": task["current"],
                "imported": list(task["imported"]),
                "errors": list(task["errors"]),
                "result": task.get("result"),
            }

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        with self.lock:
            task = self._tasks.get(task_id)
            if task is not None:
                task["cancel"] = True
            return {"ok": task is not None}

    # ---------- 对话框 ----------

    def start_dir(self) -> str:
        return str(paths.resolve_user_path(str(self.settings.get("import", "dir", default=""))))

    def dialog_paths(
        self,
        kind,
        *,
        directory: Path | str,
        multiple: bool = False,
        file_types: tuple[str, ...] | None = None,
    ) -> list[str]:
        """文件 / 目录选择对话框；失败只记日志，返回空列表。

        老版本 pywebview 有时返回 ``str``，有时返回 ``list``，统一成列表。
        """
        if self._window is None:
            return []
        options: dict[str, Any] = {"directory": str(directory)}
        if kind == webview.OPEN_DIALOG:
            options["allow_multiple"] = multiple
            if file_types is not None:
                options["file_types"] = file_types
        try:
            result = self._window.create_file_dialog(kind, **options)
        except Exception as error:
            logger.error("打开文件选择对话框失败：%s", error)
            return []
        if not result:
            return []
        if isinstance(result, str):
            return [result]
        return [str(item) for item in result]

    def ask_paths(self, *, multiple: bool) -> list[str]:
        """音频文件选择对话框（换源 / 导入共用）。"""
        return self.dialog_paths(
            webview.OPEN_DIALOG,
            directory=self.start_dir(),
            multiple=multiple,
            file_types=AUDIO_FILTER,
        )

    # ---------- 小工具 ----------

    def adaptation_defaults(self) -> Params:
        return params_from_dict(self.settings.get("common", "adaptation", default={}))

    def system_status(self) -> dict[str, Any]:
        binary = ffmpeg.ffmpeg_path()
        probe = ffmpeg.ffprobe_path()
        return {
            "ffmpeg": {"available": binary is not None, "path": binary or ""},
            "ffprobe": {"available": probe is not None, "path": probe or ""},
            "data_dir": str(self.base),
            "log_dir": str(paths.LOG_DIR),
            "assets_dir": str(paths.ASSETS_DIR),
            "program_dir": str(paths.PROGRAM_DIR),
            "version": version_module.version(),
        }

    def open_dir(self, path: Path) -> dict[str, Any]:
        try:
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path))
            return {"ok": True}
        except (OSError, AttributeError) as error:  # 非 Windows 上没有 os.startfile
            logger.error("打开目录失败：%s（%s）", path, error)
            return {"ok": False, "message": f"无法打开目录：{error}"}

    def close_window(self) -> None:
        if self._window is None:
            return
        try:
            self._window.destroy()
        except Exception as error:  # 窗口已经没了就当关掉了
            logger.debug("关闭窗口失败：%s", error)

    def relaunch_soon(self) -> None:
        """关窗不能直接在请求线程里做，否则网页拿不到返回值。"""
        timer = threading.Timer(0.2, self.close_window)
        timer.daemon = True
        timer.start()

    def now(self) -> int:
        return int(time.time())
