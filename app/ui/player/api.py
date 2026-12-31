"""播放器的 JS 桥。

负责：加载库、歌单、设置与统计，把网页调用翻译成 ``PlayerSession`` 的操作，
组装快照，按计划 §6 写盘。队列规则不在这里——它只认识「下一首是谁」。
"""

from __future__ import annotations

import logging
import random
import threading
import time
from pathlib import Path
from typing import Any

from app import i18n, keymap, paths
from app.core import adaptation
from app.core.library import Library
from app.core.player_session import (
    ALL_SKIPPED,
    CYCLE,
    FAILED,
    MISSING,
    Hooks,
    Load,
    PlayerSession,
    Stop,
)
from app.core.playlists import PlaylistStore
from app.core.stats import SongStats, StatsStore
from app.core.totals import TotalStore
from app.errors import AppError, ConfigError
from app.models import Music, Playlist
from app.settings import SettingsStore
from app.system import atomic, launcher
from app.system import theme as theme_tool
from app.system.media_server import MediaServer
from app.ui.player.pomodoro_api import PomodoroApiMixin

logger = logging.getLogger(__name__)

STATE_VERSION = 1
PICK_LIMIT = 200
POSITION_SAVE_SECONDS = 10
DEFAULT_SIZE = (960, 620)
MIN_SIZE = (760, 480)
#: 记录值超过这个尺寸就按上限处理；真正的屏幕夹取由窗口装配层完成。
MAX_SIZE = (10000, 10000)


def _milliseconds(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))


def _clamp_size(value: object, low: int, high: int, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return fallback
    return max(low, min(high, value))


class PlayerApi(PomodoroApiMixin):
    def __init__(self, config_dir: Path | None = None) -> None:
        base = config_dir or paths.CONFIG_DIR
        self.base = base
        self.settings = SettingsStore(base / "settings.json")
        self.library = Library(base / "library.json")
        self.playlists = PlaylistStore(base / "playlists.json")
        self.stats = StatsStore(base / "stats")
        self.totals = TotalStore(base / "totals.json")
        self.state_path = base / "player.json"

        self.warnings: list[str] = []
        self._lock = threading.RLock()
        self._window = None
        self._close_confirmed = False
        self._close_prompting = False
        self._media: MediaServer | None = None
        self._rng = random.Random()
        self._records: dict[str, SongStats] = {}
        self._records_uid = ""
        self._records_sig: tuple[int, int] | None = None
        self._failed: set[str] = set()
        self._counts: dict[str, int] = {}
        self._queue_visible = True
        self._window_size = DEFAULT_SIZE
        self._last_save = time.monotonic()

        self._load()
        self.session = PlayerSession(
            self.library,
            self.playlists,
            mode=str(self.settings.get("player", "order", default="shuffle")),
            rng=self._rng,
            hooks=Hooks(self._available, self._should_skip, self._on_auto_skip),
        )
        self._init_pomodoro(base)
        self._restore()

    # ---------- 启动 ----------

    def _load(self) -> None:
        self._backup_broken_settings()
        self.warnings.extend(self.settings.load())
        # 日志文件在读到设置之前就开了（默认级别），这里补上用户选的那一份。
        self.settings.apply_log_settings()
        language = self.settings.get("common", "language", default=i18n.FALLBACK_LANGUAGE)
        i18n.set_language(str(language))
        self.warnings.extend(self.library.load())
        self.warnings.extend(self.playlists.load())
        self._load_state()
        self._counts = self._playlist_counts()

    def _backup_broken_settings(self) -> None:
        path = self.settings.path
        if not path.exists():
            return
        try:
            atomic.read_json(path)
            return
        except ConfigError:
            pass
        backup = Path(f"{path}.bad")
        if backup.exists():
            backup = Path(f"{path}.bad-{int(time.time())}")
        try:
            path.replace(backup)
        except OSError:
            logger.exception("备份损坏的设置文件失败")
            return
        self.warnings.append(f"设置文件已损坏，备份为 {backup.name}，本次使用默认值")
        logger.warning("设置文件已损坏，备份为 %s", backup.name)

    def _load_state(self) -> None:
        if not self.state_path.exists():
            return
        try:
            raw = atomic.read_json(self.state_path)
        except ConfigError:
            return
        if not isinstance(raw, dict):
            return
        visible = raw.get("queue_visible")
        self._queue_visible = visible if isinstance(visible, bool) else True
        window = raw.get("window")
        if isinstance(window, dict):
            self._window_size = (
                _clamp_size(window.get("width"), MIN_SIZE[0], MAX_SIZE[0], DEFAULT_SIZE[0]),
                _clamp_size(window.get("height"), MIN_SIZE[1], MAX_SIZE[1], DEFAULT_SIZE[1]),
            )

    def window_size(self) -> tuple[int, int]:
        return self._window_size

    def attach(self, window) -> None:
        self._window = window

    # ---------- 关窗 ----------

    def pomodoro_running(self) -> bool:
        """番茄钟还没走完（完成页不算）：这时候关窗要先问一句。"""
        return self._pomo_active is not None and not self._pomo_done

    def on_closing(self) -> bool:
        """X、Alt+F4 都会走到这里；返回 False 取消这次关闭。

        与「文件未保存」的处理方式一致：先拦下来，让页面自己弹确认框，
        用户确认后由 ``force_close()`` 再关一次。
        """
        if self.pomodoro_running() and not self._close_confirmed:
            self.request_close_prompt()
            return False
        self.close()
        return True

    def request_close_prompt(self) -> None:
        """请网页弹出自己的确认框。

        必须从工作线程调用：``closing`` 在 UI 线程执行，在那里调
        ``evaluate_js`` 会等同一个正在执行回调的消息循环，直接死锁。
        """
        if self._close_prompting:
            return
        self._close_prompting = True
        threading.Thread(target=self._push_close_prompt, daemon=True).start()

    def force_close(self) -> None:
        self._close_confirmed = True
        if self._window is not None:
            self._window.destroy()

    def _push_close_prompt(self) -> None:
        try:
            window = self._window
            if window is not None:
                window.evaluate_js("window.pomoAskClose ? window.pomoAskClose() : false")
        except Exception:  # 页面已经不可用：再拦下去窗口就关不掉了
            logger.exception("页面内无法显示番茄钟关闭提示，改为直接关闭")
            self.force_close()
        finally:
            self._close_prompting = False

    def close(self) -> None:
        try:
            with self._lock:
                self._save_progress()
                self._save_state(self._window)
        except Exception:  # 退出路径上的保存失败不阻断关窗
            logger.exception("退出前保存失败")
        media = self._media
        self._media = None
        if media is not None:
            try:
                media.stop()
            except Exception:
                logger.exception("停止媒体服务失败")
        self._pomo_media.stop()

    # ---------- 读取 ----------

    def get_strings(self) -> dict[str, str]:
        return i18n.strings()

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            self._reload_records()
            return self._snapshot()

    def list_songs(self, query: object = "") -> dict[str, Any]:
        with self._lock:
            text = query.strip().casefold() if isinstance(query, str) else ""
            # 权重歌单当前这一轮可能没抽中某些歌，判断「在不在歌单里」要看全部
            # 可能出现的歌曲（权重 > 0），不能拿某一轮的随机结果当全集。
            try:
                in_playlist = set(
                    self.playlists.possible_md5s(self.session.playlist_uid, self.library)
                )
            except AppError:
                in_playlist = set(self.session.order)
            items: list[dict[str, Any]] = []
            musics = sorted(self.library.musics.values(), key=lambda item: item.title.casefold())
            for music in musics:
                authors = self._authors_text(music)
                if text and not self._matches(music, authors, text):
                    continue
                items.append(
                    {
                        "md5": music.md5,
                        "title": music.title,
                        "authors": authors,
                        "in_playlist": music.md5 in in_playlist,
                    }
                )
                if len(items) >= PICK_LIMIT:
                    break
            return {"items": items}

    # ---------- 歌单与切歌 ----------

    def select_playlist(self, uid: object) -> dict[str, Any]:
        with self._lock:
            if not isinstance(uid, str) or not uid:
                return self._snapshot()
            chosen = self.playlists.get(uid)
            if chosen is None or chosen.hidden_in_player:
                return self._snapshot()
            if self._pomo_active is None:
                # 点歌单就是回音乐视图：番茄钟详情不该继续占着主区域。
                self._pomo_selected = None
            if uid == self.session.playlist_uid and self.session.current_md5 is not None:
                return self._snapshot()  # 点已选中的歌单不重置；没歌可播时允许重点重试
            self._records = {}
            self._records_uid = ""
            self._records_sig = None
            # 显式重新选歌单等于给这一轮一个干净的重试机会：之前失败过的歌不再直接判死。
            self._failed.clear()
            self.session.load_playlist(uid, autoplay=True)
            self._after_change()
            return self._snapshot()

    def next_track(self, md5: object = "", played_ms: object = 0) -> dict[str, Any]:
        with self._lock:
            self._record_skip(md5, played_ms)
            self.session.next()
            self._after_change()
            return self._snapshot()

    def prev_track(self, md5: object = "", played_ms: object = 0) -> dict[str, Any]:
        with self._lock:
            self.session.previous()
            self._after_change()
            return self._snapshot()

    def jump_to(self, md5: object, played_ms: object = 0) -> dict[str, Any]:
        with self._lock:
            if not isinstance(md5, str):
                return self._snapshot()
            self.session.jump(md5)
            self._after_change()
            return self._snapshot()

    def track_ended(self, md5: object = "", played_ms: object = 0) -> dict[str, Any]:
        with self._lock:
            current = self.session.current_md5
            if not isinstance(md5, str) or md5 != current:
                return self._snapshot()  # 过期事件：已经切走了，不再前进
            self._record(md5, _milliseconds(played_ms), natural=True)
            self.session.on_ended()
            self._after_change()
            return self._snapshot()

    def track_failed(self, md5: object = "", reason: object = "") -> dict[str, Any]:
        with self._lock:
            current = self.session.current_md5
            if isinstance(md5, str) and md5 == current:
                self._failed.add(md5)
                logger.warning("播放失败：%s（%s）", md5, reason)
                self.session.note(FAILED, md5)
                self.session.on_failed(md5)
                self._after_change()
            return self._snapshot()

    # ---------- 模式 ----------

    def set_mode(self, mode: object) -> dict[str, Any]:
        with self._lock:
            if isinstance(mode, str) and self.session.set_mode(mode):
                self.settings.patch_player({"order": self.session.mode})
                self._after_change()
            return self._snapshot()

    def pick_loop_song(self, md5: object, played_ms: object = 0) -> dict[str, Any]:
        with self._lock:
            if not isinstance(md5, str):
                return self._snapshot()
            self._failed.discard(md5)
            if self.session.pick_loop_song(md5):
                self._after_change()
            return self._snapshot()

    # ---------- 播放状态 ----------

    def set_playing(self, on: object) -> dict[str, Any]:
        with self._lock:
            # 网页传的是布尔值；字符串只在被别处调用时出现，别把 "false" 当成真。
            playing = (
                bool(on)
                if not isinstance(on, str)
                else on.strip().lower()
                not in (
                    "",
                    "false",
                    "0",
                )
            )
            self.session.set_playing(playing)
            if not playing:
                self._save_progress()
            return {"ok": True}

    def report_position(self, position_ms: object) -> dict[str, Any]:
        with self._lock:
            self.session.set_position(_milliseconds(position_ms))
            now = time.monotonic()
            if now - self._last_save >= POSITION_SAVE_SECONDS:
                self._save_progress()
                self._last_save = now
            return {"ok": True}

    def set_volume(self, value: object) -> dict[str, Any]:
        with self._lock:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return {"ok": False}
            volume = float(value)
            if volume != volume:  # NaN
                return {"ok": False}
            self.settings.patch_player({"volume": round(min(1.0, max(0.0, volume)), 3)})
            return {"ok": True}

    def set_queue_visible(self, on: object) -> dict[str, Any]:
        with self._lock:
            self._queue_visible = bool(on)
            self._save_state()
            return self._snapshot()

    # ---------- 系统 ----------

    def open_manager(self) -> dict[str, Any]:
        return {"ok": launcher.spawn(paths.MANAGER_ENTRY)}

    # ---------- 快照 ----------

    def _snapshot(self) -> dict[str, Any]:
        state = self.session.snapshot()
        current = state["current_md5"]
        items = [self._queue_item(item) for item in state["queue"]]
        pinned = state["pinned"]
        return {
            "ok": True,
            "language": i18n.current(),
            "theme": theme_tool.resolve(str(self.settings.get("common", "theme", default="light"))),
            "mode": state["mode"],
            "playlist_uid": state["playlist_uid"],
            "playlist": self._playlist_payload(state["playlist_uid"]),
            "keys": keymap.clamp("player", self.settings.get("player", "keys", default={})),
            "playlists": [
                {
                    "uid": playlist.uid,
                    "title": self._playlist_title(playlist),
                    "count": self._counts.get(playlist.uid, 0),
                    "active": playlist.uid == state["playlist_uid"],
                }
                for playlist in self.playlists.all()
                if not playlist.hidden_in_player
            ],
            "track": self._track_payload(current, state["position_ms"]),
            "transport": {
                "playing": state["playing"],
                "can_prev": state["can_prev"],
                "can_next": state["can_next"],
            },
            "queue": {
                "visible": self._queue_visible,
                "items": items,
                "current_md5": current,
                "pinned": self._title(pinned) if isinstance(pinned, str) else None,
            },
            "volume": float(self.settings.get("player", "volume", default=0.2)),
            "pomodoros": self._pomodoro_snapshot(),
            "empty": self._empty_value(state["empty"]),
            "notice": self._notice_payload(state["notice"]),
            "warnings": list(self.warnings),
            "command": self._command_payload(state["command"]),
        }

    def _playlist_payload(self, uid: object) -> dict[str, Any] | None:
        """当前歌单的展示信息：卡片上要说明这个歌单开没开自适应。"""
        if not isinstance(uid, str):
            return None
        playlist = self.playlists.get(uid)
        if playlist is None:
            return None
        return {
            "uid": playlist.uid,
            "title": self._playlist_title(playlist),
            "adaptation": bool(playlist.adaptation.enabled),
            "debug": self.settings.debug_enabled(),
        }

    def _track_payload(self, md5: object, position_ms: object) -> dict[str, Any] | None:
        if not isinstance(md5, str):
            return None
        music = self.library.find_music(md5)
        if music is None:
            return None
        return {
            "md5": md5,
            "title": music.title,
            "authors": self._authors_text(music),
            "duration_ms": music.duration_ms,
            "position_ms": _milliseconds(position_ms),
            "missing": not self._available(md5),
        }

    def _queue_item(self, item: dict[str, str]) -> dict[str, Any]:
        md5 = item["md5"]
        music = self.library.find_music(md5)
        return {
            "md5": md5,
            "title": music.title if music else md5[:8],
            "missing": not self._available(md5),
            "state": item["state"],
        }

    def _command_payload(self, command: object) -> dict[str, Any] | None:
        if isinstance(command, Stop):
            return {"seq": command.seq, "kind": "stop"}
        if isinstance(command, Load):
            music = self.library.find_music(command.md5)
            url = ""
            if music is not None and self._available(command.md5):
                url = self._media_url(command.md5, music.ext)
            return {
                "seq": command.seq,
                "kind": "load",
                "md5": command.md5,
                "title": music.title if music is not None else command.md5[:8],
                "authors": self._authors_text(music) if music is not None else "",
                "url": url,
                "reason": "" if url else "media",
                "position_ms": command.position_ms,
                "autoplay": command.autoplay,
            }
        return None

    def _notice_payload(self, notice: object) -> dict[str, Any] | None:
        kind = getattr(notice, "kind", "")
        seq = getattr(notice, "seq", 0)
        md5 = getattr(notice, "md5", "")
        count = getattr(notice, "count", 0)
        title = self._title(md5) if md5 else ""
        if kind == MISSING:
            if count > 1:
                text = i18n.t("player.notice.missing_many", title=title, count=count)
            else:
                text = i18n.t("player.notice.missing", title=title)
        elif kind == FAILED:
            text = i18n.t("player.notice.failed", title=title)
        elif kind == CYCLE:
            text = i18n.t("player.notice.cycle")
        elif kind == ALL_SKIPPED:
            text = i18n.t("player.notice.all_skipped")
        else:
            return None
        return {"seq": seq, "text": text}

    def _empty_value(self, empty: object) -> str | None:
        if empty == "no_selection" and not self.playlists.all():
            return "no_playlist"
        return empty if isinstance(empty, str) else None

    # ---------- 钩子 ----------

    def _available(self, md5: str) -> bool:
        if md5 in self._failed:
            return False
        music = self.library.find_music(md5)
        if music is None:
            return False
        return paths.music_path(md5, music.ext).exists()

    def _should_skip(self, playlist_uid: str, md5: str) -> bool:
        playlist = self.playlists.get(playlist_uid)
        if playlist is None or not playlist.adaptation.enabled or self.settings.debug_enabled():
            return False
        self._reload_records_for(playlist_uid)
        entry = self._records.get(md5)
        return adaptation.should_skip(
            entry.records if entry else "", self._params(playlist), self._rng
        )

    def _on_auto_skip(self, playlist_uid: str, md5: str) -> None:
        try:
            self.stats.mark_auto_skipped(playlist_uid, md5)
        except Exception:  # 统计写不进去也要继续播
            logger.exception("记录自动跳过失败：%s", md5)
            return
        entry = self._records.setdefault(md5, SongStats())
        entry.auto_skipped += 1
        entry.last_played_at = int(time.time())
        self._records_sig = self._stats_signature(playlist_uid)

    # ---------- 统计 ----------

    def _record_skip(self, md5: object, played_ms: object) -> None:
        """只有「下一首」会走到这里；上一首、点队列、切歌单都不记账。"""
        if isinstance(md5, str) and md5 and md5 == self.session.current_md5:
            self._record(md5, _milliseconds(played_ms), natural=False)

    def _record(self, md5: str, played_ms: int, *, natural: bool) -> None:
        self._record_song(
            self.session.playlist_uid,
            self.session.mode,
            md5,
            played_ms,
            natural=natural,
        )

    def _record_song(
        self,
        playlist_uid: str | None,
        mode: str,
        md5: str,
        played_ms: int,
        *,
        natural: bool,
    ) -> None:
        """普通播放器与番茄钟共用：记自适应、记总播放次数。

        番茄钟有自己的一条 ``PlayerSession``，所以歌单与模式必须显式传进来，
        不能读 ``self.session``。
        """
        playlist = self.playlists.get(playlist_uid) if playlist_uid else None
        params = self._params(playlist) if playlist is not None else self._defaults()
        music = self.library.find_music(md5)
        duration_ms = music.duration_ms if music is not None else 0
        # 总播放次数先记：它不受歌单的自适应开关与调试状态影响，也不要求有歌单。
        self._count_total(md5, played_ms, duration_ms, params, natural=natural, mode=mode)
        if playlist is None:
            return
        if not playlist.adaptation.enabled or self.settings.debug_enabled():
            return
        # 单曲循环选了一首不在当前歌单里的歌时，不把自适应记录写进这张歌单。
        if mode == "repeat_one" and not self.playlists.contains(playlist.uid, md5, self.library):
            return
        self._reload_records_for(playlist.uid)
        skipped = not adaptation.is_full_play(
            played_ms, duration_ms, params.skip_percent, natural=natural
        )
        try:
            self.stats.record(playlist.uid, md5, skipped, params.window)
        except Exception:  # 统计是附加物，不能拦住播放
            logger.exception("统计写入失败：%s", md5)
            return
        entry = self._records.setdefault(md5, SongStats())
        entry.records = adaptation.push(entry.records, skipped, params.window)
        entry.last_played_at = int(time.time())
        if not skipped:
            entry.full_plays += 1
        self._records_sig = self._stats_signature(playlist.uid)

    def _count_total(
        self,
        md5: str,
        played_ms: int,
        duration_ms: int,
        params: adaptation.Params,
        *,
        natural: bool,
        mode: str,
    ) -> None:
        """总播放次数：只受设置里那个总开关控制，判定标准看当时的环境。

        单曲循环用全局阈值——这时放的可能是一首不在任何歌单里的歌，套用当前
        歌单的阈值没有依据。番茄钟没有单曲循环，永远走歌单阈值。
        """
        if not self.settings.record_total_plays_enabled():
            return
        percent = self._defaults().skip_percent if mode == "repeat_one" else params.skip_percent
        if not adaptation.is_full_play(played_ms, duration_ms, percent, natural=natural):
            return
        try:
            self.totals.add(md5)
        except Exception:  # 同上：附加数据写不进去不该打断播放
            logger.exception("记录总播放次数失败：%s", md5)

    def _reload_records(self) -> None:
        self._reload_records_for(self.session.playlist_uid or "")

    def _stats_signature(self, uid: str) -> tuple[int, int] | None:
        try:
            stat = self.stats.path_for(uid).stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def _reload_records_for(self, uid: str) -> None:
        if not uid:
            self._records = {}
            self._records_uid = ""
            self._records_sig = None
            return
        signature = self._stats_signature(uid)
        if uid == self._records_uid and signature == self._records_sig:
            return
        try:
            self._records = self.stats.load(uid)
        except AppError:
            self._records = {}
        self._records_uid = uid
        self._records_sig = signature

    def _defaults(self) -> adaptation.Params:
        return adaptation.params_from_dict(self.settings.get("common", "adaptation", default={}))

    def _params(self, playlist: Playlist) -> adaptation.Params:
        return adaptation.effective(playlist.adaptation, self._defaults())

    # ---------- 持久化 ----------

    def _after_change(self) -> None:
        self._reload_records()
        self._save_progress()
        self._last_save = time.monotonic()

    def _save_progress(self) -> None:
        remember = bool(self.settings.get("player", "remember_progress", default=True))
        position = self.session.position_ms if remember else 0
        try:
            self.settings.patch_player(
                {
                    "last_playlist": self.session.playlist_uid,
                    "last_md5": self.session.current_md5,
                    "last_position_ms": int(position),
                }
            )
        except Exception:
            logger.exception("保存播放位置失败")

    def _save_state(self, window=None) -> None:
        if window is not None:
            try:
                width = int(window.width)
                height = int(window.height)
            except Exception:
                width = height = 0
            if width > 0 and height > 0:
                self._window_size = (
                    max(MIN_SIZE[0], width),
                    max(MIN_SIZE[1], height),
                )
        payload = {
            "version": STATE_VERSION,
            "window": {"width": self._window_size[0], "height": self._window_size[1]},
            "queue_visible": self._queue_visible,
        }
        try:
            atomic.write_json(self.state_path, payload)
        except OSError:
            logger.exception("保存窗口状态失败")

    def _restore(self) -> None:
        uid = self.settings.get("player", "last_playlist", default=None)
        md5 = self.settings.get("player", "last_md5", default=None)
        position = self.settings.get("player", "last_position_ms", default=0)
        remember = bool(self.settings.get("player", "remember_progress", default=True))
        if isinstance(uid, str):
            playlist = self.playlists.get(uid)
            if playlist is not None and playlist.hidden_in_player:
                uid, md5, position = None, None, 0
        self.session.restore(
            uid if isinstance(uid, str) else None,
            md5 if isinstance(md5, str) else None,
            _milliseconds(position) if remember else 0,
        )

    # ---------- 小工具 ----------

    def _playlist_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for playlist in self.playlists.all():
            try:
                if self.playlists.is_weighted(playlist.uid):
                    weights = self.playlists.weights(playlist.uid, self.library)
                    counts[playlist.uid] = sum(1 for weight in weights.values() if weight > 0)
                else:
                    counts[playlist.uid] = len(
                        self.playlists.resolve(playlist.uid, self.library).md5s
                    )
            except AppError:
                counts[playlist.uid] = 0
        return counts

    def _playlist_title(self, playlist: Playlist) -> str:
        return playlist.name or i18n.t("overview.default_playlist")

    def _title(self, md5: str) -> str:
        music = self.library.find_music(md5)
        return music.title if music else md5[:8]

    def _authors_text(self, music: Music) -> str:
        names = self.library.music_authors(music)
        return i18n.t("list.separator").join(names) if names else ""

    def _matches(self, music: Music, authors: str, text: str) -> bool:
        if any(text in name.casefold() for name in music.names):
            return True
        return text in authors.casefold()

    def _media_url(self, md5: str, ext: str) -> str:
        try:
            if self._media is None:
                self._media = MediaServer(paths.MUSIC_DIR)
            return self._media.url(f"{md5}.{ext}")
        except OSError:
            logger.exception("媒体服务不可用")
            return ""
