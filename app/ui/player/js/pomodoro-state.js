import { T, call, formatDuration, qs } from "../../shared.js";
import { tick } from "./playback.js";
import { applyPomodoroPhaseMusic, playPomodoroRing, pomoAudio, renderPomodoroBackground, startPomodoroAmbient } from "./pomodoro-audio.js";
import { finishPomodoro, setPomodoroFullscreen } from "./pomodoro.js";

/* 番茄钟状态机：计时、阶段推进、统计上报与闲置唤醒。 *//* 番茄钟计时层：预备、阶段推进、音乐 / 环境音 / 提示音、全屏与完成页。 */
/* ---------- 状态 ---------- */

export const pomo = {
  active: false,
  plan: null,
  uid: null,
  phaseIndex: 0,
  phase: "focus",
  running: false,
  paused: false,
  prep: false,
  completed: false,
  deadline: 0,
  prepDeadline: 0,
  startedAt: 0,
  remaining: 0,
  lastTick: 0,
  lastReport: 0,
  focusCarry: 0,
  restCarry: 0,
  runFocus: 0,
  runRest: 0,
  tickTimer: null,
  ringPlaying: false,
  pendingAfterRing: null,
  ducking: false,
  holdTrack: false,
  musicActive: false,
  musicVolume: 0.5,
  environmentVolume: 0.35,
  fullscreen: false,
  panelTimer: null,
  trackMd5: null,
  playedMs: 0,
  lastAudioTick: 0,
  pendingAutoplay: false,
  finishSnapshot: null,
  leaving: false,
  advancing: false,
  exiting: false,
  closePending: false,
  confirmClosing: false,
  idleTimer: null,
};

export const POMO_FONTS = {
  system: '"Microsoft YaHei", "Segoe UI", "Helvetica Neue", sans-serif',
  hei: '"Microsoft YaHei", "SimHei", "Segoe UI", sans-serif',
  song: '"SimSun", "Songti SC", "Times New Roman", serif',
  kai: '"KaiTi", "STKaiti", "Kaiti SC", serif',
  round: '"YouYuan", "Microsoft YaHei", sans-serif',
  mono: '"Cascadia Mono", "Consolas", "Courier New", monospace',
  serif: 'Georgia, "Times New Roman", "SimSun", serif',
};

export const POMO_IDLE_MS = 5000;

export function startPomodoroTicker() {
  window.clearInterval(pomo.tickTimer);
  pomo.tickTimer = window.setInterval(pomodoroTick, 250);
}

export function stopPomodoroTicker() {
  window.clearInterval(pomo.tickTimer);
  pomo.tickTimer = null;
}

/* ---------- 计时 ---------- */

export function pomodoroTick() {
  const now = Date.now();
  if (pomo.prep) {
    const remaining = pomo.prepDeadline - now;
    qs("#pomo-prep-time").textContent = formatDuration(Math.max(0, remaining));
    pomo.lastTick = now;
    if (remaining <= 0) beginFormalPomodoro();
    return;
  }
  // 换段要等一次结算回来：这段时间不再往上一段累加，免得算到下一段头上。
  if (!pomo.running || pomo.paused || pomo.advancing) {
    pomo.lastTick = now;
    return;
  }

  const remaining = pomo.deadline - now;
  pomo.remaining = Math.max(0, remaining);
  updatePomodoroHud(pomo.remaining);

  // 按 deadline 计有效增量：系统休眠 / 挂起后唤醒时，deadline 已过，
  // 这段时间要按「到点为止」补记，不能只按一两次 tick 的上限记几秒。
  const elapsedUntil = Math.min(now, pomo.deadline);
  const delta = Math.max(0, elapsedUntil - pomo.lastTick);
  pomo.lastTick = now;
  if (pomo.phase === "focus") {
    pomo.focusCarry += delta;
    pomo.runFocus += delta;
  } else {
    pomo.restCarry += delta;
    pomo.runRest += delta;
  }
  const music = pomoAudio();
  if (music && !music.paused && !music.ended) {
    pomo.playedMs += delta;
  }

  const duckMs = pomoDuckMs();
  if (pomo.plan && pomo.plan.ring && duckMs > 0 && remaining <= duckMs && !pomo.ducking) {
    pomo.ducking = true;
    pomo.holdTrack = true;
  }
  if (pomo.ducking) updateDuckVolume(remaining, duckMs);

  if (remaining <= 0) {
    advancePomodoroPhase();
    return;
  }
  if (now - pomo.lastReport >= 10000) reportPomodoroStats();
}

export function beginFormalPomodoro() {
  if (!pomo.prep) return;
  pomo.prep = false;
  qs("#pomo-more-open").hidden = false;
  qs("#pomo-prep").hidden = true;
  qs(".pomo-hud").hidden = false;
  setPomodoroFullscreen(true);
  renderPomodoroBackground(pomo.plan);
  startPomodoroAmbient();
  pomo.phaseIndex = 0;
  pomo.phase = "focus";
  pomo.running = true;
  pomo.paused = false;
  pomo.startedAt = Math.floor(Date.now() / 1000);
  pomo.deadline = Date.now() + pomo.plan.segments[0] * 60000;
  pomo.lastTick = Date.now();
  pomo.lastReport = Date.now();
  updatePomodoroHud(pomo.deadline - Date.now());
  playPomodoroRing(function () {
    applyPomodoroPhaseMusic(true);
  });
}

/* 换段：先让 Python 结算这一段的最后一首，再推进段位。
   不是这张歌单的最后一段时一首都不记，下一段接着放它；是最后一段就按阈值算一遍。
   结算要走一个来回，这里挡住重入——计时器每 250ms 还会再叫一次。 */

export async function advancePomodoroPhase() {
  if (pomo.advancing) return;
  pomo.advancing = true;
  try {
    reportPomodoroStats();
    await call("pomodoro_leave_phase", pomodoroPlaybackPosition(), false);
    const segments = (pomo.plan && pomo.plan.segments) || [];
    if (pomo.phaseIndex >= segments.length - 1) {
      finishPomodoro(true);
      return;
    }
    pomo.phaseIndex += 1;
    pomo.phase = pomo.phaseIndex % 2 === 0 ? "focus" : "rest";
    pomo.deadline = Date.now() + segments[pomo.phaseIndex] * 60000;
    pomo.ducking = false;
    pomo.holdTrack = false;
    updatePomodoroHud(pomo.deadline - Date.now());
    playPomodoroRing(function () {
      applyPomodoroPhaseMusic(true);
    });
  } finally {
    pomo.advancing = false;
  }
}

export function updatePomodoroHud(remaining) {
  qs("#pomo-phase").textContent = T("pomodoro.phase." + pomo.phase);
  qs("#pomo-time").textContent = formatDuration(Math.max(0, remaining));
  const segments = (pomo.plan && pomo.plan.segments) || [];
  const next = segments[pomo.phaseIndex + 1];
  qs("#pomo-next").textContent = next
    ? T("pomodoro.next_phase", {
        phase: T("pomodoro.phase." + (pomo.phase === "focus" ? "rest" : "focus")),
        time: formatDuration(next * 60000),
      })
    : T("pomodoro.last_phase");
  // 段数按「专注段」算：25/5/25/5/25/5/25 是 4 段，最后一个休息也算走完第 4 段。
  const focusCount = Math.max(1, Math.ceil(segments.length / 2));
  const count =
    pomo.phase === "focus"
      ? T("pomodoro.segment_focus", {
          index: Math.floor(pomo.phaseIndex / 2) + 1,
          total: focusCount,
        })
      : T("pomodoro.segment_rest", {
          done: Math.floor((pomo.phaseIndex + 1) / 2),
          total: focusCount,
        });
  qs("#pomo-panel-phase").textContent =
    T("pomodoro.phase." + pomo.phase) + " · " + count;
}

/* 提示音期间音乐压低到多少、压多久、响完用多久回来：都是全局偏好。 */

export function pomoDuckMs() {
  const value = Number(pomo.plan && pomo.plan.duck_ms);
  return isFinite(value) ? Math.max(0, value) : 10000;
}

export function pomoDuckRatio() {
  const value = Number(pomo.plan && pomo.plan.duck_ratio);
  return isFinite(value) ? Math.min(1, Math.max(0, value)) : 0.12;
}

export function pomoFadeInMs() {
  const value = Number(pomo.plan && pomo.plan.fade_in_ms);
  return isFinite(value) ? Math.max(0, value) : 2000;
}

export function updateDuckVolume(remaining, duckMs) {
  const music = pomoAudio();
  if (!music || music.paused) return;
  const duck = pomoDuckRatio();
  const ratio = Math.min(1, Math.max(0, remaining / Math.max(1, duckMs)));
  music.dataset.fadeToken = String((Number(music.dataset.fadeToken) || 0) + 1);
  music.volume = Math.min(1, Math.max(0, pomo.musicVolume * (duck + (1 - duck) * ratio)));
}

/* ---------- 阶段音乐 ---------- */

/* 刚离开的那一段停在哪：切回同一个时段时后端按它接着放。
   ``played_ms`` 是这一首到此刻已经放了多少——换段接着放时计时器从这里走，
   不重新数；没有音乐在放的段（休息不选歌单）没有可报的位置。 */

export function pomodoroPlaybackPosition() {
  const music = pomoAudio();
  if (!pomo.musicActive || !pomo.trackMd5 || !music || !music.getAttribute("src")) return null;
  const position = Number(music.currentTime);
  return {
    md5: pomo.trackMd5,
    position_ms: Math.round((Number.isFinite(position) ? position : 0) * 1000),
    played_ms: Math.round(pomo.playedMs),
  };
}

export function reportPomodoroStats(completed) {
  if (!pomo.uid) return;
  const focus = Math.round(pomo.focusCarry);
  const rest = Math.round(pomo.restCarry);
  if (!focus && !rest && !completed) return;
  pomo.focusCarry -= focus;
  pomo.restCarry -= rest;
  pomo.lastReport = Date.now();
  call("pomodoro_report", pomo.uid, focus, rest, !!completed);
}

/* 完整走完一轮才记一条播放记录；中途退出不记。 */

export function recordPomodoroSession() {
  if (!pomo.uid || !pomo.startedAt) return;
  call(
    "pomodoro_record_session",
    pomo.uid,
    pomo.startedAt,
    Math.round(pomo.runFocus),
    Math.round(pomo.runRest)
  );
}

export function pomoWake() {
  const stage = qs("#pomo-stage");
  if (stage) stage.classList.remove("is-idle");
  window.clearTimeout(pomo.idleTimer);
  pomo.idleTimer = null;
  if (!pomo.active) return;
  pomo.idleTimer = window.setTimeout(function () {
    pomo.idleTimer = null;
    if (!pomo.active) return;
    const node = qs("#pomo-stage");
    const confirm = qs("#pomo-confirm");
    const done = qs("#pomo-done");
    const more = qs("#pomo-more");
    if (!node || node.hidden) return;
    if ((confirm && !confirm.hidden) || (done && !done.hidden) || (more && !more.hidden)) return;
    node.classList.add("is-idle");
    qs("#pomo-panel").classList.remove("is-visible");
  }, POMO_IDLE_MS);
}

export function pomoStopIdle() {
  window.clearTimeout(pomo.idleTimer);
  pomo.idleTimer = null;
  const stage = qs("#pomo-stage");
  if (stage) stage.classList.remove("is-idle");
}

/* ---------- 结束 ---------- */
