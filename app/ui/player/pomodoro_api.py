"""播放器的番茄钟接口。

番茄钟的音乐走一条独立的 ``PlayerSession``：普通播放器的队列、模式、进度都
不受影响，退出番茄钟后原来的界面还在原处。计时器在网页里跑，Python 只接收
「已经流逝、且没有暂停」的时长并累加——网页是计时与音频状态的唯一真相。

与 manager 的接口分开成 mixin，``api.py`` 不会因为番茄钟再长一截。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from app import paths
from app.core import adaptation
from app.core.player_session import Hooks, PlayerSession
from app.core.pomodoro import (
    BACKGROUND_MODES,
    FONTS,
    HUD_SCALE_DEFAULT,
    PLAY_ORDERS,
    VOLUME_DEFAULT,
    PhaseAudio,
    Pomodoro,
    PomodoroStore,
)
from app.core.pomodoro_sessions import SessionLog, SessionRecord
from app.ui.media import MediaHub

logger = logging.getLogger(__name__)


def _milliseconds(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))


def _seconds(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))


def _number(value: object, fallback: float) -> float:
    """数字参数：布尔值与非数字都回退默认值（bool 是 int 的子类，要单独排除）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    return float(value)


class PomodoroApiMixin:
    # ---------- 初始化 ----------

    def _init_pomodoro(self, base: Path) -> None:
        self.pomodoro = PomodoroStore(base / "pomodoro.json")
        self.pomo_sessions = SessionLog(base / "pomodoro-sessions.json")
        self._pomo_media = MediaHub()
        self.warnings.extend(self.pomodoro.load_locked())
        self.warnings.extend(self.pomo_sessions.load())
        if self.pomodoro.sanitize_playlists(set(self.playlists.items)):
            self.pomodoro.save()
        self._pomo_session = self._new_pomo_session()
        self._pomo_selected: str | None = None
        self._pomo_active: str | None = None
        self._pomo_done = False
        self._pomo_plan: dict[str, Any] | None = None
        self._pomo_phase = 0
        self._pomo_playlist_uid: str | None = None
        self._pomo_resume: dict[str, dict[str, Any]] = {}
        self._fullscreen = False

    def _new_pomo_session(self) -> PlayerSession:
        return PlayerSession(
            self.library,
            self.playlists,
            mode="shuffle",
            rng=self._rng,
            hooks=Hooks(self._available, self._should_skip, self._on_auto_skip),
        )

    # ---------- 快照 ----------

    def _pomodoro_snapshot(self) -> dict[str, Any]:
        self.pomodoro.reload_if_changed()
        items = [
            {
                "uid": item.uid,
                "name": item.name,
                "summary": self._pomo_summary(item),
                "total_minutes": self._pomo_total_minutes(item),
                "active": item.uid == self._pomo_active,
            }
            for item in self.pomodoro.item_list()
        ]
        selected = self.pomodoro.find_item(self._pomo_selected or "")
        return {
            "items": items,
            "selected": self._pomodoro_detail(selected) if selected else None,
            "active": self._pomo_active,
            "options": {
                "duration_modes": [
                    {
                        "uid": mode.uid,
                        "name": mode.name,
                        "summary": mode.summary,
                        "total_minutes": mode.total_minutes,
                    }
                    for mode in self.pomodoro.mode_list()
                ],
                "backgrounds": [
                    {
                        "uid": record.uid,
                        "name": record.name,
                        "kind": record.kind,
                        "duration_ms": record.duration_ms,
                        "url": self._pomodoro_asset_url(record.file),
                    }
                    for record in self.pomodoro.background_list()
                ],
                "rings": [
                    {
                        "uid": record.uid,
                        "name": record.name,
                        "duration_ms": record.duration_ms,
                        "url": self._pomodoro_asset_url(record.file),
                    }
                    for record in self.pomodoro.ring_list()
                ],
                "environments": [
                    {
                        "uid": record.uid,
                        "name": record.name,
                        "duration_ms": record.duration_ms,
                        "url": self._pomodoro_asset_url(record.file),
                    }
                    for record in self.pomodoro.environment_list()
                ],
                "playlists": [
                    {"uid": playlist.uid, "title": self._playlist_title(playlist)}
                    for playlist in self.playlists.all()
                    if not playlist.hidden_in_player
                ],
                "background_modes": list(BACKGROUND_MODES),
                "fonts": list(FONTS),
                "orders": list(PLAY_ORDERS),
            },
            "preferences": {
                "music_volume": self.pomodoro.music_volume,
                "environment_volume": self.pomodoro.environment_volume,
                "hud_scale": self.pomodoro.hud_scale,
            },
        }

    def _pomodoro_detail(self, item: Pomodoro) -> dict[str, Any]:
        mode = self.pomodoro.find_mode(item.duration_mode)
        background = self.pomodoro.find_background(item.background or "")
        ring = self.pomodoro.find_ring(item.ring or "")
        environment = self.pomodoro.find_environment(item.environment or "")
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
            "background_url": self._pomodoro_asset_url(background.file) if background else "",
            "background_kind": background.kind if background else "",
            "focus": item.focus.to_dict(),
            "rest": item.rest.to_dict(),
            "ring": item.ring,
            "ring_url": self._pomodoro_asset_url(ring.file) if ring else "",
            "environment": item.environment,
            "environment_url": (self._pomodoro_asset_url(environment.file) if environment else ""),
            "font": item.font,
            "stats": self._pomo_stats(item.uid),
        }

    def _pomo_summary(self, item: Pomodoro) -> str:
        mode = self.pomodoro.find_mode(item.duration_mode)
        return mode.summary if mode else ""

    def _pomo_total_minutes(self, item: Pomodoro) -> int:
        mode = self.pomodoro.find_mode(item.duration_mode)
        return mode.total_minutes if mode else 0

    def _pomo_stats(self, uid: str) -> dict[str, int]:
        stats = self.pomodoro.stats_for(uid)
        return {
            "focus_ms": stats.focus_ms,
            "rest_ms": stats.rest_ms,
            "total_ms": stats.total_ms,
            "sessions": stats.sessions,
            "last_used_at": stats.last_used_at,
        }

    def _pomodoro_asset_url(self, relative: str) -> str:
        path = paths.data_path(relative)
        if not path.is_file():
            return ""
        try:
            return self._pomo_media.url(path.parent, path.name)
        except OSError:
            return ""

    # ---------- 选择 ----------

    def select_pomodoro(self, uid: object) -> dict[str, Any]:
        with self._lock:
            if self._pomo_active is not None:
                return self._snapshot()
            if isinstance(uid, str) and uid in self.pomodoro.items:
                self._pomo_selected = uid
                # 主区域换成番茄详情后，普通播放器连控件都没有了；歌单高亮和
                # 正在放的那首一起收掉，否则空格还能把看不见的音频放起来。
                # 不写 player.json：下次启动仍停在上次听的歌单。
                if self.session.playlist_uid is not None or self.session.current_md5 is not None:
                    self.session.clear()
                    self._reload_records()
            return self._snapshot()

    def clear_pomodoro(self) -> dict[str, Any]:
        with self._lock:
            if self._pomo_active is None:
                self._pomo_selected = None
            return self._snapshot()

    # ---------- 开始与阶段 ----------

    def pomodoro_start(self, uid: object, overrides: object = None) -> dict[str, Any]:
        with self._lock:
            if self._pomo_active is not None:
                return {"ok": False, "message": "busy"}
            if not isinstance(uid, str):
                return {"ok": False, "message": "pomodoro"}
            item = self.pomodoro.find_item(uid)
            if item is None:
                return {"ok": False, "message": "pomodoro"}
            plan = self._resolve_plan(item, overrides if isinstance(overrides, dict) else {})
            if plan is None:
                return {"ok": False, "message": "pomodoro"}
            self._pomo_active = uid
            self._pomo_done = False
            self._pomo_selected = uid
            self._pomo_plan = plan
            self._pomo_phase = 0
            self._pomo_playlist_uid = None
            self._pomo_resume = {}
            self._pomo_session = self._new_pomo_session()
            try:
                self.pomodoro.touch_used(uid)
            except Exception:  # 统计是附加物，写不进去也要能开始
                logger.exception("记录番茄钟最近使用时间失败：%s", uid)
            self.session.set_playing(False)
            return {"ok": True, "plan": plan}

    def pomodoro_phase(
        self, index: object, overrides: object = None, previous: object = None
    ) -> dict[str, Any]:
        """切到第 ``index`` 段：返回这一段要不要放、放哪张歌单、第一条命令。

        ``previous`` 是网页报来的「刚离开那一段停在哪儿」（md5 + 位置 + 已放
        毫秒）。换段时网页先走 ``pomodoro_leave_phase``，续播点与结算都在那里
        做完；这里再收到同一份数据只是覆盖成一样的值。
        """
        with self._lock:
            if self._pomo_active is None or self._pomo_plan is None:
                return {"ok": False}
            phase_index = index if isinstance(index, int) and not isinstance(index, bool) else 0
            phase_index = max(0, phase_index)
            phase = "focus" if phase_index % 2 == 0 else "rest"
            self._remember_playback(previous)
            config = self._phase_config(phase, overrides if isinstance(overrides, dict) else {})
            self._pomo_phase = phase_index
            if not config["playlist"]:
                # 这一段不放音乐：把「当前正在放哪张歌单」也清掉，后面切回同一张
                # 歌单时走 _pomo_resume 的恢复路径，而不是把旧状态当成还在播。
                self._pomo_playlist_uid = None
                return {"ok": True, "phase": phase, "play": False}
            playlist_uid = config["playlist"]
            if self._pomo_session.mode != config["order"]:
                self._pomo_session.set_mode(config["order"])
            if (
                self.playlists.get(playlist_uid) is not None
                and playlist_uid == self._pomo_playlist_uid
                and self._pomo_session.current_md5
            ):
                return {"ok": True, "phase": phase, "play": True, "resume": True}
            saved = self._pomo_resume.get(playlist_uid)
            if saved:
                self._pomo_session.restore(
                    playlist_uid,
                    saved.get("md5"),
                    _milliseconds(saved.get("position_ms")),
                    autoplay=True,
                )
                if (
                    self._pomo_session.playlist_uid != playlist_uid
                    or not self._pomo_session.current_md5
                ):
                    # 歌单在番茄钟进行中被删掉或变成循环引用：restore 已经清空状态，
                    # 不能再把它当成还在播放。
                    self._pomo_playlist_uid = None
                    return {"ok": True, "phase": phase, "play": False, "reason": "missing"}
                self._pomo_playlist_uid = playlist_uid
                command = self._command_payload(self._pomo_session.command)
                if command is not None and self._pomo_session.current_md5 == saved.get("md5"):
                    # 上一段放了一半就换段：这一首的计时器从已放的时长接着走。
                    command["played_ms"] = _milliseconds(saved.get("played_ms"))
                return {
                    "ok": True,
                    "phase": phase,
                    "play": True,
                    "command": command,
                }
            if not self._pomo_session.load_playlist(playlist_uid, autoplay=True):
                self._pomo_session.clear()
                self._pomo_playlist_uid = None
                return {"ok": True, "phase": phase, "play": False, "reason": "missing"}
            self._pomo_playlist_uid = playlist_uid
            return {
                "ok": True,
                "phase": phase,
                "play": True,
                "command": self._command_payload(self._pomo_session.command),
            }

    def pomodoro_leave_phase(
        self, previous: object = None, final: object = False
    ) -> dict[str, Any]:
        """一段结束：结算这一段的最后一首。

        不是这张歌单的最后一段时一首都不记——下一段接着放它，计时器从这一段已放
        的时长继续；是最后一段（``final`` 或后面没有同一张歌单的段）时它被结束
        截断，播放达到歌单的时长阈值才算一遍，不够就什么都不记。
        """
        with self._lock:
            if self._pomo_active is None or self._pomo_plan is None:
                return {"ok": False}
            md5 = previous.get("md5") if isinstance(previous, dict) else None
            if not isinstance(md5, str) or not md5 or md5 != self._pomo_session.current_md5:
                return {"ok": True, "recorded": False}
            playlist_uid = self._pomo_session.playlist_uid
            if not playlist_uid:
                return {"ok": True, "recorded": False}
            played = _milliseconds(previous.get("played_ms"))
            if not final and self._later_segment_plays(playlist_uid):
                self._pomo_resume[playlist_uid] = {
                    "md5": md5,
                    "position_ms": _milliseconds(previous.get("position_ms")),
                    "played_ms": played,
                }
                return {"ok": True, "recorded": False}
            self._pomo_resume.pop(playlist_uid, None)
            if not self._reaches_threshold(playlist_uid, md5, played):
                return {"ok": True, "recorded": False}
            self._record_pomodoro(md5, played, natural=True)
            return {"ok": True, "recorded": True}

    def _later_segment_plays(self, playlist_uid: str) -> bool:
        """这一段之后还有没有段放同一张歌单。"""
        plan = self._pomo_plan or {}
        segments = plan.get("segments") or []
        for index in range(self._pomo_phase + 1, len(segments)):
            phase = "focus" if index % 2 == 0 else "rest"
            config = plan.get(phase) or {}
            if config.get("playlist") == playlist_uid:
                return True
        return False

    def _reaches_threshold(self, playlist_uid: str, md5: str, played_ms: int) -> bool:
        playlist = self.playlists.get(playlist_uid)
        if playlist is None:
            return False
        music = self.library.find_music(md5)
        duration_ms = music.duration_ms if music is not None else 0
        return adaptation.is_full_play(
            played_ms, duration_ms, self._params(playlist).skip_percent, natural=False
        )

    def pomodoro_set_phases(
        self, focus: object = None, rest: object = None, previous: object = None
    ) -> dict[str, Any]:
        """热切换两个时段的歌单与顺序；当前段被改到别的歌单时立刻换歌。"""
        with self._lock:
            if self._pomo_active is None or self._pomo_plan is None:
                return {"ok": False}
            self._remember_playback(previous)
            plan = self._pomo_plan
            plan["focus"] = self._clean_phase(focus, plan.get("focus"))
            plan["rest"] = self._clean_phase(rest, plan.get("rest"))
            return self.pomodoro_phase(self._pomo_phase)

    def _clean_phase(self, raw: object, base: object) -> dict[str, Any]:
        current = dict(base) if isinstance(base, dict) else {"playlist": None, "order": "shuffle"}
        if not isinstance(raw, dict):
            return current
        if "playlist" in raw:
            value = raw.get("playlist")
            current["playlist"] = (
                value
                if isinstance(value, str)
                and value in self.playlists.items
                and not self.playlists.items[value].hidden_in_player
                else None
            )
        order = raw.get("order")
        if order in PLAY_ORDERS:
            current["order"] = order
        return current

    def _remember_playback(self, previous: object) -> None:
        """记住「刚离开那一段停在哪儿」，切回来时接着放。

        按**歌单**存：两个时段共用一张歌单时，换段也接得上；同一时段换过歌单
        再换回来同样接得上。``played_ms`` 是这一首到此刻已经放了多少，下一段
        接着放时计时器从这里开始，不重新数。
        """
        if not isinstance(previous, dict):
            return
        md5 = previous.get("md5")
        if not isinstance(md5, str) or not md5 or md5 != self._pomo_session.current_md5:
            return
        playlist = self._pomo_session.playlist_uid
        if not playlist:
            return
        self._pomo_resume[playlist] = {
            "md5": md5,
            "position_ms": _milliseconds(previous.get("position_ms")),
            "played_ms": _milliseconds(previous.get("played_ms")),
        }

    def _phase_config(self, phase: str, overrides: dict[str, Any]) -> dict[str, Any]:
        plan = self._pomo_plan or {}
        base = plan.get(phase) or {"playlist": None, "order": "shuffle"}
        raw = overrides.get(phase)
        if not isinstance(raw, dict):
            return base
        playlist = base.get("playlist")
        if "playlist" in raw:
            value = raw.get("playlist")
            if value in ("", None):
                playlist = None
            elif (
                isinstance(value, str)
                and value in self.playlists.items
                and not self.playlists.items[value].hidden_in_player
            ):
                playlist = value
        order = raw.get("order")
        if order not in PLAY_ORDERS:
            order = base.get("order", "shuffle")
        return {"playlist": playlist, "order": order}

    # ---------- 音乐 ----------

    def pomodoro_music_next(self, md5: object = "", played_ms: object = 0) -> dict[str, Any]:
        with self._lock:
            if self._pomo_active is None:
                return {"ok": False}
            if isinstance(md5, str) and md5 and md5 == self._pomo_session.current_md5:
                self._record_pomodoro(md5, _milliseconds(played_ms), natural=False)
                self._pomo_session.next()
            return {"ok": True, "command": self._command_payload(self._pomo_session.command)}

    def pomodoro_music_ended(self, md5: object = "", played_ms: object = 0) -> dict[str, Any]:
        with self._lock:
            if self._pomo_active is None:
                return {"ok": False}
            if isinstance(md5, str) and md5 and md5 == self._pomo_session.current_md5:
                self._record_pomodoro(md5, _milliseconds(played_ms), natural=True)
                self._pomo_session.on_ended()
            return {"ok": True, "command": self._command_payload(self._pomo_session.command)}

    def pomodoro_music_failed(self, md5: object = "", reason: object = "") -> dict[str, Any]:
        with self._lock:
            if self._pomo_active is None:
                return {"ok": False}
            if isinstance(md5, str) and md5 == self._pomo_session.current_md5:
                self._pomo_session.on_failed(md5)
            return {"ok": True, "command": self._command_payload(self._pomo_session.command)}

    def pomodoro_music_playing(self, on: object = False) -> dict[str, Any]:
        with self._lock:
            self._pomo_session.set_playing(bool(on))
            return {"ok": True}

    def _record_pomodoro(self, md5: str, played_ms: int, *, natural: bool) -> None:
        self._record_song(
            self._pomo_session.playlist_uid,
            self._pomo_session.mode,
            md5,
            played_ms,
            natural=natural,
        )

    # ---------- 计时与音量 ----------

    def pomodoro_report(
        self,
        uid: object,
        focus_ms: object = 0,
        rest_ms: object = 0,
        completed: object = False,
    ) -> dict[str, Any]:
        if not isinstance(uid, str):
            return {"ok": False}
        with self._lock:
            # 完成页已经是「走完了」的状态：这时候关窗不该再拦。
            if completed:
                self._pomo_done = True
            try:
                self.pomodoro.add_time(
                    uid,
                    focus_ms=_milliseconds(focus_ms),
                    rest_ms=_milliseconds(rest_ms),
                    completed=bool(completed),
                )
            except Exception:  # 统计写不进去不该把计时器打断
                logger.exception("记录番茄钟时长失败：%s", uid)
                return {"ok": False}
            return {"ok": True}

    def pomodoro_set_volumes(
        self,
        music: object = VOLUME_DEFAULT["music"],
        environment: object = VOLUME_DEFAULT["environment"],
    ) -> dict[str, Any]:
        with self._lock:
            try:
                self.pomodoro.set_preferences(
                    {
                        "music_volume": _number(music, VOLUME_DEFAULT["music"]),
                        "environment_volume": _number(
                            environment, VOLUME_DEFAULT["environment"]
                        ),
                    }
                )
            except Exception:
                logger.exception("保存番茄钟音量失败")
                return {"ok": False}
            return {"ok": True}

    def pomodoro_set_hud_scale(self, value: object = HUD_SCALE_DEFAULT) -> dict[str, Any]:
        with self._lock:
            try:
                self.pomodoro.set_preferences(
                    {"hud_scale": _number(value, HUD_SCALE_DEFAULT)}
                )
            except Exception:
                logger.exception("保存番茄钟计时器比例失败")
                return {"ok": False}
            return {"ok": True}

    def pomodoro_record_session(
        self,
        uid: object,
        started_at: object = 0,
        focus_ms: object = 0,
        rest_ms: object = 0,
    ) -> dict[str, Any]:
        """完整走完一轮时追加一条播放记录。网页给开始时间与两个累计时长。"""
        if not isinstance(uid, str) or not uid:
            return {"ok": False}
        with self._lock:
            if not self._append_session(
                uid, started_at, _milliseconds(focus_ms), _milliseconds(rest_ms)
            ):
                return {"ok": False}
            return {"ok": True}

    def _append_session(self, uid: str, started_at: object, focus: int, rest: int) -> bool:
        ended_at = int(time.time())
        started = _seconds(started_at) or max(0, ended_at - (focus + rest) // 1000)
        record = SessionRecord(
            uid=uid,
            started_at=started,
            ended_at=ended_at,
            focus_ms=focus,
            rest_ms=rest,
        )
        try:
            self.pomo_sessions.append(record)
        except Exception:  # 记录是附加物，写不进去不该把完成页卡住
            logger.exception("记录番茄钟播放失败：%s", uid)
            return False
        return True

    def pomodoro_finish(
        self,
        uid: object = "",
        started_at: object = 0,
        focus_ms: object = 0,
        rest_ms: object = 0,
    ) -> dict[str, Any]:
        """结束本次番茄钟。

        没走完但专注时间超过偏好里的门槛（默认 20 分钟）时，也记一条播放记录，
        只写学习 / 休息时长——记录里没有「完整」这个字段。
        """
        focus = _milliseconds(focus_ms)
        rest = _milliseconds(rest_ms)
        with self._lock:
            completed = self._pomo_done
            target = uid if isinstance(uid, str) and uid else (self._pomo_active or "")
            self._pomo_active = None
            self._pomo_done = False
            self._pomo_plan = None
            self._pomo_phase = 0
            self._pomo_playlist_uid = None
            self._pomo_resume = {}
            self._pomo_session = self._new_pomo_session()
            if not completed and target:
                self._record_partial(target, started_at, focus, rest)
            return self._snapshot()

    def _record_partial(self, uid: str, started_at: object, focus: int, rest: int) -> None:
        """中途退出：专注超过门槛才留记录，阈值来自全局偏好。"""
        try:
            self.pomodoro.reload_if_changed()
            limit = max(0, int(self.pomodoro.record_minutes)) * 60_000
        except Exception:  # 读不到偏好就按默认 20 分钟
            limit = 20 * 60_000
        if focus <= limit:
            return
        self._append_session(uid, started_at, focus, rest)

    def set_fullscreen(self, on: object = False) -> dict[str, Any]:
        want = bool(on)
        window = self._window
        if window is not None and want != self._fullscreen:
            try:
                window.toggle_fullscreen()
                self._fullscreen = want
            except Exception:
                return {"ok": False, "fullscreen": self._fullscreen}
        return {"ok": True, "fullscreen": self._fullscreen}

    # ---------- 计划 ----------

    def _resolve_plan(self, item: Pomodoro, overrides: dict[str, Any]) -> dict[str, Any] | None:
        mode_uid = self._override_uid(
            overrides,
            "duration_mode",
            self.pomodoro.duration_modes,
            item.duration_mode,
        )
        mode = self.pomodoro.find_mode(mode_uid or "")
        if mode is None:
            return None
        background_uid = self._override_uid(
            overrides, "background", self.pomodoro.backgrounds, item.background
        )
        ring_uid = self._override_uid(overrides, "ring", self.pomodoro.rings, item.ring)
        environment_uid = self._override_uid(
            overrides, "environment", self.pomodoro.environments, item.environment
        )
        background_mode = overrides.get("background_mode")
        if background_mode not in BACKGROUND_MODES:
            background_mode = item.background_mode
        font = overrides.get("font")
        if font not in FONTS:
            font = item.font
        focus = self._phase_plan(item.focus, overrides.get("focus"))
        rest = self._phase_plan(item.rest, overrides.get("rest"))
        background = self.pomodoro.find_background(background_uid or "")
        ring = self.pomodoro.find_ring(ring_uid or "")
        environment = self.pomodoro.find_environment(environment_uid or "")
        background_url = self._pomodoro_asset_url(background.file) if background else ""
        ring_url = self._pomodoro_asset_url(ring.file) if ring else ""
        environment_url = self._pomodoro_asset_url(environment.file) if environment else ""
        return {
            "uid": item.uid,
            "name": item.name,
            "mode_name": mode.name,
            "segments": list(mode.segments),
            "background": (
                {"url": background_url, "kind": background.kind}
                if background and background_url
                else None
            ),
            "background_mode": background_mode,
            "ring": {"url": ring_url} if ring and ring_url else None,
            "environment": ({"url": environment_url} if environment and environment_url else None),
            "focus": focus,
            "rest": rest,
            "font": font,
            "music_volume": self.pomodoro.music_volume,
            "environment_volume": self.pomodoro.environment_volume,
            "hud_scale": self.pomodoro.hud_scale,
            "prep_seconds": self.pomodoro.prep_seconds,
            "duck_ms": self.pomodoro.duck_ms,
            "duck_ratio": self.pomodoro.duck_ratio,
            "fade_in_ms": self.pomodoro.fade_in_ms,
        }

    def _override_uid(
        self,
        overrides: dict[str, Any],
        key: str,
        valid: dict,
        fallback: str | None,
    ) -> str | None:
        if key not in overrides:
            return fallback
        value = overrides.get(key)
        if value in ("", None):
            return None
        if isinstance(value, str) and value in valid:
            return value
        return fallback

    def _phase_plan(self, base: PhaseAudio, raw: object) -> dict[str, Any]:
        playlist = base.playlist
        order = base.order
        if isinstance(raw, dict):
            if "playlist" in raw:
                value = raw.get("playlist")
                if value in ("", None):
                    playlist = None
                elif (
                    isinstance(value, str)
                    and value in self.playlists.items
                    and not self.playlists.items[value].hidden_in_player
                ):
                    playlist = value
            if raw.get("order") in PLAY_ORDERS:
                order = str(raw.get("order"))
        if playlist is not None and playlist not in self.playlists.items:
            playlist = None
        return {"playlist": playlist, "order": order}
