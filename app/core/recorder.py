"""播放记录器：自适应记录与总播放次数。

player（普通播放与番茄钟）和 simple 共用同一套「一首歌播完之后怎么记账」：
判定是否算完整播放、写自适应统计、写总播放次数、维护按文件签名刷新的内存缓存。
歌单/模式的来源由调用方传入——番茄钟有自己的一条 ``PlayerSession``，simple 只播
默认歌单，不能读全局的当前播放器状态。
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from app.core import adaptation
from app.core.adaptation import Params
from app.core.library import Library
from app.core.stats import SongStats, StatsStore
from app.core.totals import TotalStore
from app.errors import AppError
from app.models import Playlist

logger = logging.getLogger(__name__)


class PlaybackRecorder:
    """按歌单维护统计缓存，并在播放结束时写自适应与总播放次数。

    ``playlist_for(uid)`` 返回歌单（不存在返回 ``None``）；``contains(uid, md5)``
    判断歌曲是否属于该歌单（只有单曲循环的「歌单外 pin 曲」需要它，simple 不播
    单曲循环，可以不传）。
    """

    def __init__(
        self,
        library: Library,
        stats: StatsStore,
        totals: TotalStore | None,
        *,
        playlist_for: Callable[[str], Playlist | None],
        defaults: Callable[[], Params],
        contains: Callable[[str, str], bool] | None = None,
        debug_enabled: Callable[[], bool] = lambda: False,
        record_totals_enabled: Callable[[], bool] = lambda: True,
    ) -> None:
        self._library = library
        self._stats = stats
        self._totals = totals
        self._playlist_for = playlist_for
        self._defaults = defaults
        self._contains = contains or (lambda _uid, _md5: True)
        self._debug_enabled = debug_enabled
        self._record_totals_enabled = record_totals_enabled
        self.records: dict[str, SongStats] = {}
        self._records_uid = ""
        self._records_sig: tuple[int, int] | None = None

    # ---------- 缓存 ----------

    def reset_cache(self) -> None:
        self.records = {}
        self._records_uid = ""
        self._records_sig = None

    def _stats_signature(self, uid: str) -> tuple[int, int] | None:
        try:
            stat = self._stats.path_for(uid).stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def records_for(self, uid: str) -> dict[str, SongStats]:
        """按文件签名缓存：文件没变就不重读，外部写入或清空后立刻刷新。"""
        if not uid:
            self.reset_cache()
            return self.records
        signature = self._stats_signature(uid)
        if uid == self._records_uid and signature == self._records_sig:
            return self.records
        try:
            self.records = self._stats.load(uid)
        except AppError:
            self.records = {}
        self._records_uid = uid
        self._records_sig = signature
        return self.records

    def reload(self, uid: str) -> dict[str, SongStats]:
        return self.records_for(uid)

    # ---------- 参数 ----------

    def _params(self, playlist: Playlist) -> Params:
        return adaptation.effective(playlist.adaptation, self._defaults())

    def _adaptation_active(self, playlist: Playlist) -> bool:
        return playlist.adaptation.enabled and not self._debug_enabled()

    # ---------- 判定与记录 ----------

    def should_skip(self, playlist_uid: str, md5: str, rng=None) -> bool:
        playlist = self._playlist_for(playlist_uid)
        if playlist is None or not self._adaptation_active(playlist):
            return False
        entry = self.records_for(playlist_uid).get(md5)
        return adaptation.should_skip(
            entry.records if entry else "", self._params(playlist), rng
        )

    def mark_auto_skipped(self, playlist_uid: str, md5: str) -> None:
        try:
            self._stats.mark_auto_skipped(playlist_uid, md5)
        except Exception:  # 统计写不进去也要继续播
            logger.exception("记录自动跳过失败：%s", md5)
            return
        records = self.records_for(playlist_uid)
        entry = records.setdefault(md5, SongStats())
        entry.auto_skipped += 1
        entry.last_played_at = int(time.time())
        self._records_sig = self._stats_signature(playlist_uid)

    def record(
        self,
        playlist_uid: str | None,
        mode: str,
        md5: str,
        played_ms: int,
        *,
        natural: bool,
    ) -> None:
        """一首歌结束（自然播完 / 手动切走 / 番茄钟段末）时调用一次。

        总播放次数先记：它不受歌单的自适应开关与调试状态影响，也不要求有歌单。
        自适应记录只在歌单开启自适应且非调试状态时写。
        """
        playlist = self._playlist_for(playlist_uid) if playlist_uid else None
        params = self._params(playlist) if playlist is not None else self._defaults()
        music = self._library.find_music(md5)
        duration_ms = music.duration_ms if music is not None else 0
        self._count_total(
            md5, played_ms, duration_ms, params, natural=natural, mode=mode
        )
        if playlist is None or not self._adaptation_active(playlist):
            return
        # 单曲循环选了一首不在当前歌单里的歌时，不把自适应记录写进这张歌单。
        if mode == "repeat_one" and not self._contains(playlist.uid, md5):
            return
        records = self.records_for(playlist.uid)
        skipped = not adaptation.is_full_play(
            played_ms, duration_ms, params.skip_percent, natural=natural
        )
        try:
            self._stats.record(playlist.uid, md5, skipped, params.window)
        except Exception:  # 统计是附加物，不能拦住播放
            logger.exception("统计写入失败：%s", md5)
            return
        entry = records.setdefault(md5, SongStats())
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
        params: Params,
        *,
        natural: bool,
        mode: str,
    ) -> None:
        """总播放次数：只受设置里那个总开关控制，判定标准看当时的环境。

        单曲循环用全局阈值——这时放的可能是一首不在任何歌单里的歌，套用当前
        歌单的阈值没有依据。番茄钟没有单曲循环，永远走歌单阈值。
        """
        if self._totals is None or not self._record_totals_enabled():
            return
        percent = self._defaults().skip_percent if mode == "repeat_one" else params.skip_percent
        if not adaptation.is_full_play(played_ms, duration_ms, percent, natural=natural):
            return
        try:
            self._totals.add(md5)
        except Exception:  # 同上：附加数据写不进去不该打断播放
            logger.exception("记录总播放次数失败：%s", md5)
