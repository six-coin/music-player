"""启动其他程序、试听、设置、关于与数据目录。"""

from __future__ import annotations

import logging
from typing import Any

import webview

from app import i18n, keymap, paths
from app.settings import THEMES
from app.system import launcher
from app.system import theme as theme_tool
from app.system.media_server import MediaServer
from app.system.single_instance import is_running

logger = logging.getLogger(__name__)


class SystemService:
    def __init__(self, core) -> None:
        self.core = core

    # ---------- 启动其他程序 ----------

    def launch_player(self) -> dict[str, Any]:
        if is_running("MusicPlayerPlayer"):
            return {"ok": False, "message": i18n.t("launch.player_running")}
        if not launcher.spawn(paths.PLAYER_ENTRY):
            return {"ok": False, "message": i18n.t("launch.failed")}
        return {"ok": True}

    def launch_simple(self) -> dict[str, Any]:
        if is_running("MusicPlayerSimple"):
            return {"ok": False, "message": i18n.t("launch.simple_running")}
        if not launcher.spawn(paths.SIMPLE_ENTRY, console=True):
            return {"ok": False, "message": i18n.t("launch.failed")}
        return {"ok": True}

    # ---------- 试听 ----------

    def audition_url(self, md5: str) -> dict[str, Any]:
        """给底部试听条一个能 Range 的地址；播放控制都在网页里做。"""
        core = self.core
        with core.lock:
            music = core.library.musics.get(md5)
            if music is None:
                return {"ok": False}
            path = paths.music_path(md5, music.ext)
            if not path.exists():
                return {"ok": False, "message": i18n.t("song.missing_file")}
            if core._media is None:
                core._media = MediaServer(paths.MUSIC_DIR)
            return {
                "ok": True,
                "url": core._media.url(path.name),
                "title": music.title,
                "duration_ms": music.duration_ms,
            }

    # ---------- 系统目录 ----------

    def open_data_dir(self) -> dict[str, Any]:
        return self.core.open_dir(paths.CONFIG_DIR)

    def open_log_dir(self) -> dict[str, Any]:
        return self.core.open_dir(paths.LOG_DIR)

    # ---------- 设置 ----------

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            if isinstance(patch, dict) and patch:
                core.settings.update(patch)
                core.sync_language()
                # 只有动了日志三件套才重配日志：其余设置不该顺手把文件重开一遍。
                common_patch = patch.get("common")
                if isinstance(common_patch, dict) and any(
                    str(key).startswith("log_") for key in common_patch
                ):
                    core.settings.apply_log_settings()
            return core.snapshot()

    def set_shortcut(self, group: object, action: object, spec: object) -> dict[str, Any]:
        """改一个快捷键。

        走这条路而不是直接 ``update_settings``：认不出来的组合、控制台读不到的
        组合、和同页另一个动作撞车的组合都在这里拦下，界面按 ``reason`` 给提示。
        成功时返回完整快照，并额外带一个 ``shortcut`` 说明改成了什么。
        """
        core = self.core
        with core.lock:
            if group not in keymap.GROUPS or not isinstance(action, str):
                return {"ok": False, "reason": "invalid"}
            table = core.settings.get(group, "keys", default={})
            if not isinstance(table, dict) or action not in table:
                return {"ok": False, "reason": "invalid"}
            wanted = keymap.normalize(spec)
            if wanted is None:
                return {"ok": False, "reason": "invalid"}
            if group == "simple" and not keymap.console_supported(wanted):
                return {"ok": False, "reason": "unsupported"}
            for other, current in table.items():
                if other != action and current == wanted:
                    return {"ok": False, "reason": "conflict", "action": other}

            core.settings.update({group: {"keys": {action: wanted}}})
            snapshot = core.snapshot()
            snapshot["shortcut"] = {"group": group, "action": action, "spec": wanted}
            return snapshot

    def set_language(self, language: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            if language in dict(i18n.available_languages()):
                core.settings.update({"common": {"language": language}})
                i18n.set_language(language)
                core.retitle()
            return core.snapshot()

    def preview_language(self, language: str) -> dict[str, Any]:
        """首次运行的语言下拉框：只换内存里的语言，不落盘。

        落盘会让「第一次运行」的判据（settings.json 是否存在）提前成立，
        用户中途关掉窗口就再也看不到语言选择。
        """
        core = self.core
        with core.lock:
            if language in dict(i18n.available_languages()):
                i18n.set_language(language)
                core.retitle()
            return {"ok": True, "language": i18n.current(), "strings": i18n.strings()}

    def set_theme(self, theme: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            if theme in THEMES:
                core.settings.update({"common": {"theme": theme}})
            return core.snapshot()

    # ---------- 关于 ----------

    def complete_first_run(self, language: str) -> dict[str, Any]:
        """首次启动选完语言：语言落盘，外观按系统偏好定一次。"""
        core = self.core
        with core.lock:
            core.settings.update({"common": {"language": i18n.set_language(str(language))}})
            core.settings.update({"common": {"theme": theme_tool.system_theme()}})
            i18n.set_language(str(language))
            core.first_run = False
            core.retitle()
            return core.snapshot()

    def get_readme(self) -> dict[str, Any]:
        """当前语言的使用手册；没有这一份就退回英文。"""
        language = i18n.current()
        path = paths.PROGRAM_DIR / "docs" / "readme" / f"{language}.md"
        if not path.is_file():
            language = i18n.FALLBACK_LANGUAGE
            path = paths.PROGRAM_DIR / "docs" / "readme" / f"{language}.md"
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        return {"language": language, "markdown": text}

    def reset_settings(self) -> dict[str, Any]:
        """恢复出厂设置。语言与外观一起重置，界面随后整体重绘。"""
        core = self.core
        with core.lock:
            core.settings.reset()
            i18n.set_language(
                str(core.settings.get("common", "language", default=i18n.FALLBACK_LANGUAGE))
            )
            core.retitle()
            snapshot = core.snapshot()
            snapshot["message"] = i18n.t("about.reset_done")
            return snapshot

    def set_data_dir(self, raw: str) -> dict[str, Any]:
        """记下新的数据目录：补项目代号，下次启动把文件搬过去。"""
        core = self.core
        with core.lock:
            try:
                target = paths.request_data_dir(str(raw), base=paths.DATA_DIR)
            except OSError as error:
                return core.fail_message(i18n.t("about.data_dir_failed", error=error))
            snapshot = core.snapshot()
            snapshot["message"] = (
                i18n.t("about.data_dir_saved", path=target)
                if snapshot["data_dir_next"]
                else i18n.t("about.data_dir_same")
            )
            return snapshot

    def reset_data_dir(self) -> dict[str, Any]:
        """把数据目录恢复成默认位置。"""
        return self.set_data_dir(str(paths.DATA_DIR_DEFAULT))

    def restart_app(self) -> dict[str, Any]:
        """立即重启：记下意图，先把回包送回去，再关窗。

        数据目录的搬迁只发生在启动早期，所以改完目录必须真重启一次；关窗不能
        直接在这里做，否则网页拿不到返回值，「重启」看起来像卡住了。
        """
        self.core.restart_requested = True
        self.core.relaunch_soon()
        return {"ok": True, "message": ""}

    def browse_folder(self) -> dict[str, Any]:
        picked = self.core.dialog_paths(webview.FOLDER_DIALOG, directory=paths.PROGRAM_DIR)
        return {"path": picked[0] if picked else ""}

    def clear_all_stats(self) -> dict[str, Any]:
        core = self.core
        with core.lock:
            removed = core.stats.clear_all()
            snapshot = core.snapshot()
            snapshot["message"] = i18n.t("settings.stats_cleared", count=removed)
            return snapshot

    def refresh_status(self) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.status = core.system_status()
            return core.snapshot()
