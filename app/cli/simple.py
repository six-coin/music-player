"""simple 的启动、队列与播放循环。

只做编排：解析歌单、生成队列、调用播放器、记录结果。判定与记录在
``app.core.adaptation``，按键在 ``app.cli.console``，绘制在 ``app.cli.render``。
播放器通过 ``play`` / ``is_playing`` / ``stop`` 三个方法注入，测试里换成假实现，
不启动真实 VLC。
"""

from __future__ import annotations

import logging
import os
import random
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Protocol

from app import bootstrap, i18n, keymap, logging_setup, paths
from app.cli import console, render
from app.cli.console import Action
from app.core import adaptation
from app.core.adaptation import Params
from app.core.library import Library
from app.core.playlists import PlaylistStore
from app.core.queue import build_round, play_order
from app.core.stats import SongStats, StatsStore
from app.core.totals import TotalStore
from app.errors import AppError
from app.models import Music, Playlist
from app.settings import SettingsStore
from app.settings import defaults as settings_defaults
from app.system import vlc
from app.system.single_instance import SingleInstance

logger = logging.getLogger(__name__)

INSTANCE_NAME = "MusicPlayerSimple"
POLL_MS = 120
START_TIMEOUT_SECONDS = 5.0
END_GRACE_SECONDS = 0.4


class Outcome(Enum):
    PLAYED = "played"
    SKIPPED = "skipped"
    QUIT = "quit"
    FAILED = "failed"


class Screen(Protocol):
    def show(self, state: render.NowPlaying, warning: str = "") -> None: ...

    def clear(self) -> None: ...

    def message(self, text: str) -> None: ...


@dataclass(slots=True)
class Deps:
    """播放所需的外部依赖；测试里换掉 player / keys / clock / screen 就够了。"""

    library: Library
    stats: StatsStore
    player: vlc.Player
    screen: Screen
    keys: Callable[[int], bytes | None] = console.read_key
    clock: Callable[[], float] = time.monotonic
    rng: random.Random = field(default_factory=random.Random)
    debug: Callable[[], bool] = lambda: False
    #: 总播放次数：与自适应完全独立，只受设置里那个总开关控制。
    totals: TotalStore | None = None
    record_totals: Callable[[], bool] = lambda: True
    #: 方框底部那行按键提示用的显示名，与 ``console`` 里实际绑定的键一致。
    skip_key: str = "Ctrl+C"
    quit_key: str = "Ctrl+Q"


# ---------- 播放循环 ----------


class Session:
    """一个进程只跑一个 Session；``run()`` 返回进程退出码。"""

    def __init__(
        self,
        deps: Deps,
        playlist: Playlist,
        params: Params,
        order: str,
        songs: Sequence[str],
        warning: str = "",
    ) -> None:
        self._deps = deps
        self._uid = playlist.uid
        self._name = playlist.name or i18n.t("overview.default_playlist")
        self._adaptation_on = playlist.adaptation.enabled
        self._params = params
        self._order = order
        self._songs = list(songs)
        self._warning = warning
        self._records: dict[str, SongStats] = {}
        self._records_sig: tuple[int, int] | None = None
        self._last_sounded: str | None = None

    def run(self) -> int:
        while True:
            self._reload_records()
            queue = build_round(self._songs, self._order, self._deps.rng, self._last_sounded)
            total = len(queue)
            progressed = False
            for index, md5 in enumerate(queue, 1):
                # 每首歌判定前都看一眼磁盘：别的播放器写入或管理器清空后要立刻生效。
                self._reload_records()
                if self._auto_skip(md5):
                    continue
                outcome, seconds = self._play(md5, index, total)
                if outcome is Outcome.QUIT:
                    return 0
                if outcome in (Outcome.PLAYED, Outcome.SKIPPED):
                    progressed = True
                self._remember(md5, outcome, seconds)
            if not progressed:
                # 整轮都是缺文件、播放失败或自动跳过：不能原地重建下一轮，
                # 否则会在没有等待的情况下无限空转（CPU 占满、日志刷屏）。
                logger.warning("这一轮没有可播放的歌曲，停止播放")
                self._deps.screen.message(i18n.t("simple.all_failed"))
                return 1

    # ---------- 单曲 ----------

    def _play(self, md5: str, index: int, total: int) -> tuple[Outcome, float]:
        music = self._deps.library.find_music(md5)
        if music is None:
            logger.warning("歌曲不在库里，跳过：%s", md5)
            return Outcome.FAILED, 0.0
        path = paths.music_path(md5, music.ext)
        if not path.exists():
            logger.warning("音频文件缺失，跳过：%s", path)
            return Outcome.FAILED, 0.0

        self._deps.screen.show(self._state(music, index, total), self._warning)
        started_at = self._deps.clock()
        try:
            if not self._deps.player.play(path):
                logger.warning("播放失败，跳过：%s", path)
                return Outcome.FAILED, 0.0
        except Exception:  # 单曲失败不该让整个程序退出（见 plan_simple §6）
            logger.exception("播放失败，跳过：%s", path)
            return Outcome.FAILED, 0.0

        started = False
        last_playing = started_at
        while True:
            action = console.decode(self._deps.keys(POLL_MS))
            now = self._deps.clock()
            if action is Action.QUIT:
                self._stop()
                return Outcome.QUIT, now - started_at
            if action is Action.SKIP:
                self._stop()
                return Outcome.SKIPPED, now - started_at

            try:
                playing = self._deps.player.is_playing()
            except Exception:  # 查询状态失败按「没在播」处理，让超时分支兜住
                logger.exception("查询播放状态失败")
                playing = False

            if playing:
                if not started:
                    # 接缝判断要的是「上一轮真的出声的最后一首」：播不出来的歌不算。
                    self._last_sounded = md5
                    started = True
                last_playing = now
            elif started and now - last_playing >= END_GRACE_SECONDS:
                return Outcome.PLAYED, now - started_at
            elif not started and now - started_at >= START_TIMEOUT_SECONDS:
                logger.warning("等了 %s 秒仍未出声，跳过：%s", START_TIMEOUT_SECONDS, path)
                self._stop()
                return Outcome.FAILED, now - started_at

    def _stop(self) -> None:
        try:
            self._deps.player.stop()
        except Exception:  # 停止失败不影响切歌，VLC 关掉实例时也会自己收尾
            logger.exception("停止播放失败")

    def _state(self, music: Music, index: int, total: int) -> render.NowPlaying:
        authors = self._deps.library.music_authors(music)
        author = (
            i18n.t("list.separator").join(authors) if authors else i18n.t("common.unknown_author")
        )
        return render.NowPlaying(
            title=music.title,
            author=author,
            playlist=self._name,
            index=index,
            total=total,
            order=self._order,
            adaptation=self._adaptation_active(),
            skip_key=self._deps.skip_key,
            quit_key=self._deps.quit_key,
        )

    # ---------- 自适应 ----------

    def _adaptation_active(self) -> bool:
        """调试状态下一律不判也不记：manager 里随时可以关掉。"""
        return self._adaptation_on and not self._deps.debug()

    def _stats_signature(self) -> tuple[int, int] | None:
        try:
            stat = self._deps.stats.path_for(self._uid).stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def _reload_records(self) -> None:
        """按文件签名缓存：没变就不读，变了（外部写入/清空）立刻重读。"""
        if not self._adaptation_active():
            return
        signature = self._stats_signature()
        if signature == self._records_sig:
            return
        try:
            self._records = self._deps.stats.load(self._uid)
        except AppError as error:
            logger.error("读取统计失败，本轮按没有记录处理：%s", error)
            self._records = {}
        self._records_sig = signature

    def _records_for(self, md5: str) -> str:
        entry = self._records.get(md5)
        return entry.records if entry else ""

    def _auto_skip(self, md5: str) -> bool:
        if not self._adaptation_active():
            return False
        if not adaptation.should_skip(self._records_for(md5), self._params, self._deps.rng):
            return False
        logger.info("自适应跳过：%s", md5)
        try:
            self._deps.stats.mark_auto_skipped(self._uid, md5)
        except Exception:  # 统计写不进去也要继续播（见 plan_simple §6）
            logger.exception("记录自动跳过失败：%s", md5)
            return True
        entry = self._records.setdefault(md5, SongStats())
        entry.auto_skipped += 1
        entry.last_played_at = int(time.time())
        self._records_sig = self._stats_signature()
        return True

    def _remember(self, md5: str, outcome: Outcome, seconds: float) -> None:
        if outcome is Outcome.PLAYED:
            skipped = False
        elif outcome is Outcome.SKIPPED:
            music = self._deps.library.find_music(md5)
            duration_ms = music.duration_ms if music is not None else 0
            played_ms = max(0, int(round(seconds * 1000)))
            skipped = not adaptation.is_full_play(
                played_ms, duration_ms, self._params.skip_percent, natural=False
            )
        else:
            return
        # 总播放次数先记：它不看自适应开关，也不看调试状态。
        if not skipped:
            self._count_total(md5)
        # 自适应没开就不写统计：记录只服务于自适应，用户关掉它就别再动文件。
        if not self._adaptation_active():
            return
        self._record(md5, skipped=skipped)

    def _count_total(self, md5: str) -> None:
        """simple 只播默认歌单，阈值就是这份配置里的跳过判定百分比。"""
        totals = self._deps.totals
        if totals is None or not self._deps.record_totals():
            return
        try:
            totals.add(md5)
        except Exception:  # 附加数据写不进去不该打断播放
            logger.exception("记录总播放次数失败：%s", md5)

    def _record(self, md5: str, skipped: bool) -> None:
        try:
            self._deps.stats.record(self._uid, md5, skipped, self._params.window)
        except Exception:  # 同上：统计是附加物，不能拦住播放
            logger.exception("统计写入失败：%s", md5)
            return
        entry = self._records.get(md5) or SongStats()
        entry.records = adaptation.push(entry.records, skipped, self._params.window)
        entry.last_played_at = int(time.time())
        if not skipped:
            entry.full_plays += 1
        self._records[md5] = entry
        self._records_sig = self._stats_signature()


# ---------- 启动 ----------


def main() -> int:
    # 先把语言定下来：下面的提示可能发生在读设置之前，用户该看到自己的语言。
    bootstrap.sync_language()
    warnings = bootstrap.prepare()
    if bootstrap.is_first_run():
        # 第一次运行还没有配置：先把管理器拉起来做初始设置。
        started = bootstrap.launch_manager("simple")
        _say(i18n.t("simple.first_run"))
        if not started:
            _say(i18n.t("simple.launch_manager_failed"))
            return 1
        return 0

    log_file = logging_setup.setup("simple")
    _install_excepthook()
    logger.info("simple 启动，日志：%s", log_file)
    for warning in warnings:
        logger.warning(warning)

    instance = SingleInstance(INSTANCE_NAME)
    if not instance.acquire():
        logger.info("已有实例在运行，退出本次启动")
        _say(i18n.t("simple.already_running"))
        return 0

    try:
        return _run(log_file)
    except Exception:
        logger.exception("simple 运行中失败")
        _say(i18n.t("simple.crashed", log=log_file))
        return 2
    finally:
        instance.release()


def _run(log_file: Path) -> int:
    settings, warnings = _load_settings()
    for warning in warnings:
        logger.warning(warning)

    if not _probe_vlc():
        return 1

    library = Library(paths.LIBRARY_PATH)
    playlists = PlaylistStore(paths.PLAYLISTS_PATH)
    try:
        for warning in library.load():
            logger.warning(warning)
        for warning in playlists.load():
            logger.warning(warning)
        playlist = playlists.default()
        content = playlists.resolve(playlist.uid, library)
    except AppError as error:
        logger.error("读取音乐库或歌单失败：%s", error)
        _say(i18n.t("simple.load_failed", error=error))
        _wait_key()
        return 1

    ordered_songs = play_order(content, library)
    songs = ordered_songs if content.weighted else list(dict.fromkeys(ordered_songs))
    if not songs:
        logger.info("默认歌单为空，退出")
        _say(i18n.t("simple.empty_playlist"))
        _wait_key()
        return 1

    order = str(settings.get("simple", "order", default="shuffle"))
    params = _session_params(playlist, settings)
    warning = i18n.t("simple.settings_warning") if warnings else ""
    skip_key, quit_key = _bind_keys(settings)

    stats = StatsStore(paths.STATS_DIR)
    totals = TotalStore(paths.TOTALS_PATH)
    player = vlc.VlcPlayer()
    screen = render.Screen()
    try:
        player.open()
    except vlc.VlcUnavailable as error:
        logger.error("VLC 无法初始化：%s", error)
        _say(i18n.t("simple.vlc_init_failed", error=error, url=vlc.DOWNLOAD_URL))
        _wait_key()
        return 1

    def on_close() -> None:
        logger.info("控制台被关闭，停止播放")
        player.stop()
        logging_setup.flush()

    logger.info("开始播放：歌单 %s，共 %s 首，模式 %s", playlist.uid, len(songs), order)
    try:
        with console.ConsoleSession(on_close=on_close):
            session = Session(
                Deps(
                    library=library,
                    stats=stats,
                    player=player,
                    screen=screen,
                    debug=settings.debug_enabled,
                    totals=totals,
                    record_totals=settings.record_total_plays_enabled,
                    skip_key=skip_key,
                    quit_key=quit_key,
                ),
                playlist,
                params,
                order,
                songs,
                warning,
            )
            code = session.run()
    finally:
        player.close()
        screen.clear()
        logger.info("simple 退出，日志：%s", log_file)
    if code == 1:
        # 清屏之后再把原因留在控制台上，否则会被 screen.clear() 一起抹掉。
        _say(i18n.t("simple.all_failed"))
        _wait_key()
    return code


def _session_params(playlist: Playlist, settings: SettingsStore) -> Params:
    """全局默认值叠加默认歌单自己的覆盖：simple 按默认歌单的配置判定与记录。"""
    defaults = adaptation.params_from_dict(settings.get("common", "adaptation", default={}))
    return adaptation.effective(playlist.adaptation, defaults)


def _bind_keys(settings: SettingsStore) -> tuple[str, str]:
    """把设置里的「跳过 / 退出」绑到控制台，返回方框底部要显示的写法。

    控制台只读得到 Ctrl+字母与几个特殊键：设置里写了别的组合时 ``configure``
    会退回出厂键，这里顺手记一条日志，排查时不用猜为什么按了没反应。
    """
    keys = settings.get("simple", "keys", default={})
    table = keys if isinstance(keys, dict) else {}
    resolved = console.configure({Action.SKIP: table.get("skip"), Action.QUIT: table.get("quit")})
    for action, name in ((Action.SKIP, "skip"), (Action.QUIT, "quit")):
        wanted = keymap.normalize(table.get(name))
        if wanted and wanted != resolved[action]:
            logger.warning("快捷键 %s 在控制台里读不到，%s 改用 %s", wanted, name, resolved[action])
    return keymap.pretty(resolved[Action.SKIP]), keymap.pretty(resolved[Action.QUIT])


def _load_settings() -> tuple[SettingsStore, list[str]]:
    store = SettingsStore(paths.SETTINGS_PATH)
    try:
        warnings = store.load()
    except Exception as error:  # 字段类型全错时夹取会抛，不能让设置把启动拦下
        logger.error("读取设置失败，改用默认值：%s", error)
        store.data = settings_defaults()
        store.apply_log_settings()
        return store, [f"{i18n.t('simple.settings_warning')}：{error}"]
    store.apply_log_settings()
    return store, warnings


def _probe_vlc() -> bool:
    try:
        version = vlc.probe()
    except vlc.VlcUnavailable as error:
        logger.error("VLC 不可用：%s", error)
        _say(i18n.t("simple.vlc_missing", url=vlc.DOWNLOAD_URL))
        _wait_key()
        return False
    logger.info("VLC 版本：%s", version)
    return True


def _say(text: str) -> None:
    print(f"[simple] {text}")


def _wait_key() -> None:
    """等一次按键再退出：双击运行时窗口一闪而过就什么都看不到了。

    标准输入不是控制台时（被重定向、由计划任务拉起）直接返回：``getch`` 没有
    控制台可读，等下去只会把进程挂住。
    """
    if os.name != "nt" or not sys.stdin.isatty():  # pragma: no cover - 只服务 Windows
        return
    print(i18n.t("simple.press_any_key"), end="", flush=True)
    try:
        import msvcrt

        msvcrt.getch()
    except (OSError, EOFError):  # 控制台在这一瞬间被关掉，不必再等
        pass
    print()


def _install_excepthook() -> None:
    """命令行程序不弹窗：堆栈进日志，屏幕上只留一行摘要。"""

    def hook(exc_type, exc_value, exc_traceback) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logger.critical(
            "未捕获的异常", exc_info=(exc_type, exc_value, exc_traceback)
        )
        print(f"\n[simple] {i18n.t('simple.crashed_console', error=exc_value)}")

    sys.excepthook = hook
