"""管理器的后端门面。

每个改变状态的方法都返回完整快照；读取方法返回数据。非法参数不抛异常，
原样返回当前快照——网页拿到 Python traceback 是最难排查的一类问题。

实现按领域拆在 ``core.py`` 与 ``services/`` 里，这里只做转发与导出这类
需要直接访问窗口的入口。
"""

from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path
from typing import Any

import webview

from app import i18n, paths
from app.core.naming import export_filename
from app.ui.manager.core import ManagerCore
from app.ui.manager.pomodoro_api import ManagerPomodoroApi
from app.ui.manager.services.library import LibraryService
from app.ui.manager.services.playlists import PlaylistsService
from app.ui.manager.services.songs import SongsService
from app.ui.manager.services.system import SystemService
from app.ui.manager.services.tasks import TasksService

logger = logging.getLogger(__name__)


def _unique_path(target: Path) -> Path:
    """同名文件已经在目录里时换成「名字 (2).后缀」，不覆盖别人的文件。"""
    if not target.exists():
        return target
    for index in range(2, 1000):
        candidate = target.with_name(f"{target.stem} ({index}){target.suffix}")
        if not candidate.exists():
            return candidate
    return target.with_name(f"{target.stem}-{int(time.time())}{target.suffix}")


def _export_start_dir() -> Path:
    """导出对话框的起点：优先「音乐」，其次桌面，都没有就退回程序目录。"""
    for candidate in (Path.home() / "Music", Path.home() / "Desktop"):
        if candidate.is_dir():
            return candidate
    return paths.PROGRAM_DIR


class ManagerApi:
    """网页看到的那一个对象：公开方法都对应一个前端可调用的动作。"""

    def __init__(
        self,
        config_dir: Path | None = None,
        first_run: bool = False,
        redirected_from: str = "",
    ) -> None:
        self.core = ManagerCore(config_dir, first_run, redirected_from)
        self.pomodoro_api = ManagerPomodoroApi(self.core)
        self.core.pomodoro_api = self.pomodoro_api
        self.songs = SongsService(self.core)
        self.library_service = LibraryService(self.core)
        self.playlists_service = PlaylistsService(self.core)
        self.tasks = TasksService(self.core)
        self.system = SystemService(self.core)
        # pywebview 会递归暴露公开属性上的方法；这些内部服务不该出现在 JS 桥里。
        for internal in (
            self.core,
            self.pomodoro_api,
            self.songs,
            self.library_service,
            self.playlists_service,
            self.tasks,
            self.system,
        ):
            internal._serializable = False

    # ---------- 兼容旧代码直接读取的状态 ----------

    @property
    def base(self) -> Path:
        return self.core.base

    @property
    def first_run(self) -> bool:
        return self.core.first_run

    @first_run.setter
    def first_run(self, value: bool) -> None:
        self.core.first_run = value

    @property
    def redirected_from(self) -> str:
        return self.core.redirected_from

    @property
    def library(self):
        return self.core.library

    @property
    def playlists(self):
        return self.core.playlists

    @property
    def settings(self):
        return self.core.settings

    @property
    def stats(self):
        return self.core.stats

    @property
    def totals(self):
        return self.core.totals

    @property
    def pomodoro(self):
        return self.core.pomodoro

    @property
    def pomo_sessions(self):
        return self.core.pomo_sessions

    @property
    def warnings(self) -> list[str]:
        return self.core.warnings

    @property
    def section(self) -> str:
        return self.core.section

    @property
    def selection(self) -> dict[str, str] | None:
        return self.core.selection

    @selection.setter
    def selection(self, value: dict[str, str] | None) -> None:
        self.core.selection = value

    @property
    def status(self) -> dict[str, Any]:
        return self.core.status

    @property
    def restart_requested(self) -> bool:
        return self.core.restart_requested

    @restart_requested.setter
    def restart_requested(self, value: bool) -> None:
        self.core.restart_requested = value

    @property
    def _lock(self):
        return self.core.lock

    # ---------- 生命周期 ----------

    def attach(self, window) -> None:
        self.core.attach(window)

    def close(self) -> None:
        self.core.close()

    def get_strings(self) -> dict[str, str]:
        return i18n.strings()

    def get_state(self) -> dict[str, Any]:
        with self.core.lock:
            return self.core.snapshot()

    def select_section(self, section: str) -> dict[str, Any]:
        return self.core.select_section(section)

    def select_item(self, kind: str, uid: str) -> dict[str, Any]:
        return self.core.select_item(kind, uid)

    # ---------- 歌曲 / 自适应 ----------

    def update_music_name(self, md5: str, value: str) -> dict[str, Any]:
        return self.songs.update_music_name(md5, value)

    def set_music_authors(self, md5: str, uids: list[str]) -> dict[str, Any]:
        return self.songs.set_music_authors(md5, uids)

    def toggle_music_tag(self, md5: str, tag_uid: str, on: bool) -> dict[str, Any]:
        return self.songs.toggle_music_tag(md5, tag_uid, on)

    def add_alias(self, md5: str, name: str) -> dict[str, Any]:
        return self.songs.add_alias(md5, name)

    def remove_alias(self, md5: str, index: int) -> dict[str, Any]:
        return self.songs.remove_alias(md5, index)

    def move_alias(self, md5: str, index: int, delta: int) -> dict[str, Any]:
        return self.songs.move_alias(md5, index, delta)

    def batch_add_tags(
        self, md5s: list[str], tag_uids: list[str], clear_groups: bool = False
    ) -> dict[str, Any]:
        return self.songs.batch_add_tags(md5s, tag_uids, clear_groups)

    def batch_add_to_playlist(self, md5s: list[str], playlist_uid: str) -> dict[str, Any]:
        return self.songs.batch_add_to_playlist(md5s, playlist_uid)

    def update_adaptation(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self.songs.update_adaptation(uid, patch)

    def get_playlist_stats(self, uid: str) -> dict[str, Any]:
        return self.songs.get_playlist_stats(uid)

    def get_music_stats(self, md5: str) -> dict[str, Any]:
        return self.songs.get_music_stats(md5)

    def reset_stats(self, uid: str, md5: str = "") -> dict[str, Any]:
        return self.songs.reset_stats(uid, md5)

    # ---------- 标签 / 作者 ----------

    def create_author(self, name: str) -> dict[str, Any]:
        return self.library_service.create_author(name)

    def create_tag_group(
        self, name: str, compulsory: bool = False, unique: bool = False
    ) -> dict[str, Any]:
        return self.library_service.create_tag_group(name, compulsory, unique)

    def update_tag_group(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self.library_service.update_tag_group(uid, patch)

    def delete_tag_group(self, uid: str, force: bool = False) -> dict[str, Any]:
        return self.library_service.delete_tag_group(uid, force)

    def add_tag(self, group_uid: str, name: str) -> dict[str, Any]:
        return self.library_service.add_tag(group_uid, name)

    def rename_tag(self, group_uid: str, tag_uid: str, value: str) -> dict[str, Any]:
        return self.library_service.rename_tag(group_uid, tag_uid, value)

    def remove_tag(self, group_uid: str, tag_uid: str) -> dict[str, Any]:
        return self.library_service.remove_tag(group_uid, tag_uid)

    def reorder_tags(self, group_uid: str, uids: list[str]) -> dict[str, Any]:
        return self.library_service.reorder_tags(group_uid, uids)

    def reorder_tag_groups(self, uids: list[str]) -> dict[str, Any]:
        return self.library_service.reorder_tag_groups(uids)

    def update_author(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self.library_service.update_author(uid, patch)

    def delete_author(self, uid: str, force: bool = False) -> dict[str, Any]:
        return self.library_service.delete_author(uid, force)

    def delete_empty_authors(self) -> dict[str, Any]:
        return self.library_service.delete_empty_authors()

    # ---------- 歌单 ----------

    def create_playlist(self, name: str, kind: str) -> dict[str, Any]:
        return self.playlists_service.create_playlist(name, kind)

    def update_playlist_source(self, uid: str, source_uid: str) -> dict[str, Any]:
        return self.playlists_service.update_playlist_source(uid, source_uid)

    def set_playlist_hidden(self, uid: str, hidden: bool) -> dict[str, Any]:
        return self.playlists_service.set_playlist_hidden(uid, hidden)

    def update_playlist_name(self, uid: str, value: str) -> dict[str, Any]:
        return self.playlists_service.update_playlist_name(uid, value)

    def delete_playlist(self, uid: str) -> dict[str, Any]:
        return self.playlists_service.delete_playlist(uid)

    def reorder_playlists(self, uids: list[str]) -> dict[str, Any]:
        return self.playlists_service.reorder_playlists(uids)

    def set_playlist_entries(self, uid: str, md5s: list[str]) -> dict[str, Any]:
        return self.playlists_service.set_playlist_entries(uid, md5s)

    def add_playlist_songs(self, uid: str, md5s: list[str]) -> dict[str, Any]:
        return self.playlists_service.add_playlist_songs(uid, md5s)

    def remove_playlist_song(self, uid: str, md5: str) -> dict[str, Any]:
        return self.playlists_service.remove_playlist_song(uid, md5)

    def add_filter(self, uid: str) -> dict[str, Any]:
        return self.playlists_service.add_filter(uid)

    def update_filter(self, uid: str, index: int, patch: dict[str, Any]) -> dict[str, Any]:
        return self.playlists_service.update_filter(uid, index, patch)

    def remove_filter(self, uid: str, index: int) -> dict[str, Any]:
        return self.playlists_service.remove_filter(uid, index)

    def reorder_filters(self, uid: str, order: list[int]) -> dict[str, Any]:
        return self.playlists_service.reorder_filters(uid, order)

    def get_playlist_songs(self, uid: str) -> dict[str, Any]:
        return self.playlists_service.get_playlist_songs(uid)

    # ---------- 导入 / 换源 / 删除 / 完整性 ----------

    def browse_import(self) -> dict[str, Any]:
        return self.tasks.browse_import()

    def preview_import(self, paths_list: list[str]) -> dict[str, Any]:
        return self.tasks.preview_import(paths_list)

    def start_import(self, items: list[Any]) -> dict[str, Any]:
        return self.tasks.start_import(items)

    def poll_task(self, task_id: str) -> dict[str, Any]:
        return self.tasks.poll_task(task_id)

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        return self.tasks.cancel_task(task_id)

    def browse_audio(self) -> dict[str, Any]:
        return self.tasks.browse_audio()

    def start_replace_source(self, md5: str, path: str) -> dict[str, Any]:
        return self.tasks.start_replace_source(md5, path)

    def delete_musics(self, md5s: list[str]) -> dict[str, Any]:
        return self.tasks.delete_musics(md5s)

    def run_integrity(self) -> dict[str, Any]:
        return self.tasks.run_integrity()

    def start_integrity(self, deep: bool = False) -> dict[str, Any]:
        return self.tasks.start_integrity(deep)

    def fix_issues(self, kind: str = "") -> dict[str, Any]:
        return self.tasks.fix_issues(kind)

    # ---------- 导出（直接访问窗口对话框） ----------

    def export_musics(self, md5s: object) -> dict[str, Any]:
        """把选中的歌曲复制到用户挑的目录，文件名是「歌名 - 作者.后缀」。

        复制原文件、不转码：导出的是用户手里那份音频，格式与后缀都保持不变。
        复制在锁外做——几百首歌时不该让界面卡在库锁上。
        """
        core = self.core
        with core.lock:
            wanted = (
                list(dict.fromkeys(md5 for md5 in md5s if isinstance(md5, str)))
                if isinstance(md5s, list)
                else []
            )
            targets = [
                (md5, music.title, core.library.music_authors(music), music.ext)
                for md5 in wanted
                for music in (core.library.musics.get(md5),)
                if music is not None
            ]
        if not targets:
            return {"ok": False, "canceled": True}

        folder = self._ask_export_dir()
        if folder is None:
            return {"ok": False, "canceled": True}

        exported = 0
        errors: list[str] = []
        for md5, title, authors, ext in targets:
            source = paths.music_path(md5, ext)
            name = export_filename(title, authors, ext)
            if not source.exists():
                errors.append(f"{name}：{i18n.t('song.missing_file')}")
                continue
            try:
                shutil.copyfile(source, _unique_path(folder / name))
                exported += 1
            except OSError as error:
                errors.append(f"{name}：{error}")
        return {"ok": True, "exported": exported, "folder": str(folder), "errors": errors}

    def _ask_export_dir(self) -> Path | None:
        picked = self.core.dialog_paths(webview.FOLDER_DIALOG, directory=_export_start_dir())
        if not picked:
            return None
        folder = Path(picked[0])
        return folder if folder.is_dir() else None

    # ---------- 系统 / 设置 ----------

    def launch_player(self) -> dict[str, Any]:
        return self.system.launch_player()

    def launch_simple(self) -> dict[str, Any]:
        return self.system.launch_simple()

    def audition_url(self, md5: str) -> dict[str, Any]:
        return self.system.audition_url(md5)

    def open_data_dir(self) -> dict[str, Any]:
        return self.system.open_data_dir()

    def open_log_dir(self) -> dict[str, Any]:
        return self.system.open_log_dir()

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        return self.system.update_settings(patch)

    def set_shortcut(self, group: object, action: object, spec: object) -> dict[str, Any]:
        return self.system.set_shortcut(group, action, spec)

    def set_language(self, language: str) -> dict[str, Any]:
        return self.system.set_language(language)

    def preview_language(self, language: str) -> dict[str, Any]:
        return self.system.preview_language(language)

    def set_theme(self, theme: str) -> dict[str, Any]:
        return self.system.set_theme(theme)

    def complete_first_run(self, language: str) -> dict[str, Any]:
        return self.system.complete_first_run(language)

    def get_readme(self) -> dict[str, Any]:
        return self.system.get_readme()

    def reset_settings(self) -> dict[str, Any]:
        return self.system.reset_settings()

    def set_data_dir(self, raw: str) -> dict[str, Any]:
        return self.system.set_data_dir(raw)

    def reset_data_dir(self) -> dict[str, Any]:
        return self.system.reset_data_dir()

    def restart_app(self) -> dict[str, Any]:
        return self.system.restart_app()

    def browse_folder(self) -> dict[str, Any]:
        return self.system.browse_folder()

    def clear_all_stats(self) -> dict[str, Any]:
        return self.system.clear_all_stats()

    def refresh_status(self) -> dict[str, Any]:
        return self.system.refresh_status()

    # ---------- 番茄钟（转发给服务对象） ----------

    def set_pomodoro_preferences(self, patch: object = None) -> dict[str, Any]:
        return self.pomodoro_api.set_pomodoro_preferences(patch)

    def select_pomodoro_overview(self) -> dict[str, Any]:
        return self.pomodoro_api.select_pomodoro_overview()

    def create_pomodoro(self, name: str) -> dict[str, Any]:
        return self.pomodoro_api.create_pomodoro(name)

    def update_pomodoro(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self.pomodoro_api.update_pomodoro(uid, patch)

    def rename_pomodoro(self, uid: str, name: str) -> dict[str, Any]:
        return self.pomodoro_api.rename_pomodoro(uid, name)

    def delete_pomodoro(self, uid: str) -> dict[str, Any]:
        return self.pomodoro_api.delete_pomodoro(uid)

    def reorder_pomodoros(self, order: list[str]) -> dict[str, Any]:
        return self.pomodoro_api.reorder_pomodoros(order)

    def create_duration_mode(self, name: str, segments: list[int]) -> dict[str, Any]:
        return self.pomodoro_api.create_duration_mode(name, segments)

    def update_duration_mode(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self.pomodoro_api.update_duration_mode(uid, patch)

    def rename_duration_mode(self, uid: str, name: str) -> dict[str, Any]:
        return self.pomodoro_api.rename_duration_mode(uid, name)

    def delete_duration_mode(self, uid: str) -> dict[str, Any]:
        return self.pomodoro_api.delete_duration_mode(uid)

    def reorder_duration_modes(self, order: list[str]) -> dict[str, Any]:
        return self.pomodoro_api.reorder_duration_modes(order)

    def update_pomodoro_asset(
        self, kind: str, uid: str, patch: dict[str, Any]
    ) -> dict[str, Any]:
        return self.pomodoro_api.update_pomodoro_asset(kind, uid, patch)

    def delete_background(self, uid: str) -> dict[str, Any]:
        return self.pomodoro_api.delete_background(uid)

    def delete_ring(self, uid: str) -> dict[str, Any]:
        return self.pomodoro_api.delete_ring(uid)

    def delete_environment(self, uid: str) -> dict[str, Any]:
        return self.pomodoro_api.delete_environment(uid)

    def reorder_backgrounds(self, order: list[str]) -> dict[str, Any]:
        return self.pomodoro_api.reorder_backgrounds(order)

    def reorder_rings(self, order: list[str]) -> dict[str, Any]:
        return self.pomodoro_api.reorder_rings(order)

    def reorder_environments(self, order: list[str]) -> dict[str, Any]:
        return self.pomodoro_api.reorder_environments(order)

    def browse_pomodoro_asset(self, kind: str) -> dict[str, Any]:
        return self.pomodoro_api.browse_pomodoro_asset(kind)

    def probe_pomodoro_source(self, path: str) -> dict[str, Any]:
        return self.pomodoro_api.probe_pomodoro_source(path)

    def start_pomodoro_import(
        self, kind: str, path: str, options: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return self.pomodoro_api.start_pomodoro_import(kind, path, options)
