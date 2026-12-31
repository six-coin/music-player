import { T, bindWheelVolume, call, esc, formatDuration, qs, toast } from "../../shared.js";
import { audio } from "./core.js";
import { ambientPause, ambientResume, applyPhaseResult, applyPomodoroCommand, applyPomodoroFont, fadeAudio, fadeOutAndPause, onPomodoroRingEnded, playAndFade, playPomodoroRing, pomoAudio, pomoBackgroundVideo, pomodoroMusicEnded, reportPomodoroAudioFailed, setPomodoroEnvironmentVolume, setPomodoroMusicVolume, setPomodoroNowPlaying, stopAllPomodoroAudio, syncPomodoroVolumes } from "./pomodoro-audio.js";
import { pomoOverridesPayload, pomoPlaylistOptions, pomoSelect, pomoValueOptions, pomodoroOptions, pomodoroSelectedUid, renderPomodoroView, renderPomodoros } from "./pomodoro-render.js";
import { advancePomodoroPhase, beginFormalPomodoro, pomo, pomoDuckMs, pomoDuckRatio, pomoFadeInMs, pomoStopIdle, pomoWake, pomodoroPlaybackPosition, recordPomodoroSession, reportPomodoroStats, startPomodoroTicker, stopPomodoroTicker } from "./pomodoro-state.js";
import { apply } from "./render.js";

/* 番茄钟界面与流程：舞台、暂停/全屏、本次设置、完成页与退出确认。 */
export async function startPomodoro() {
  const uid = pomodoroSelectedUid();
  if (!uid || pomo.active) return;
  const result = await call("pomodoro_start", uid, pomoOverridesPayload());
  if (!result || !result.ok) {
    toast(T("pomodoro.start_failed"));
    return;
  }
  const plan = result.plan;
  pomo.plan = plan;
  pomo.uid = uid;
  pomo.phaseIndex = 0;
  pomo.phase = "focus";
  pomo.running = false;
  pomo.paused = false;
  pomo.completed = false;
  pomo.prep = true;
  pomo.deadline = 0;
  pomo.remaining = 0;
  pomo.focusCarry = 0;
  pomo.restCarry = 0;
  pomo.runFocus = 0;
  pomo.runRest = 0;
  pomo.lastTick = Date.now();
  pomo.lastReport = Date.now();
  pomo.ringPlaying = false;
  pomo.pendingAfterRing = null;
  pomo.ducking = false;
  pomo.holdTrack = false;
  pomo.advancing = false;
  pomo.exiting = false;
  pomo.closePending = false;
  pomo.confirmClosing = false;
  pomo.musicActive = false;
  pomo.trackMd5 = null;
  pomo.playedMs = 0;
  pomo.musicVolume = Number(plan.music_volume) || 0.5;
  pomo.environmentVolume = Number(plan.environment_volume) || 0.35;
  pomo.finishSnapshot = null;
  pomo.startedAt = 0;
  pomo.prepDeadline = Date.now() + Math.max(0, Number(plan.prep_seconds) || 0) * 1000;

  audio.pause();
  call("set_playing", false);
  openPomodoroStage();
  startPomodoroTicker();
  renderPomodoros();
  // 预备时长为 0 就是跳过：直接进第一段，不闪一下预备页。
  if (pomo.prepDeadline <= Date.now()) beginFormalPomodoro();
}

export function openPomodoroStage() {
  const stage = qs("#pomo-stage");
  pomo.leaving = false;
  stage.classList.remove("is-leaving");
  stage.hidden = false;
  document.body.classList.add("pomo-mode");
  qs("#pomo-done").hidden = true;
  qs("#pomo-done").classList.remove("is-closing");
  qs("#pomo-confirm").hidden = true;
  qs("#pomo-confirm").classList.remove("is-closing");
  qs("#pomo-more").hidden = true;
  qs("#pomo-more").classList.remove("is-closing");
  qs("#pomo-prep").hidden = false;
  setPomodoroNowPlaying("");
  qs(".pomo-hud").hidden = true;
  qs("#pomo-panel").classList.remove("is-visible");
  qs("#pomo-panel-title").textContent = pomo.plan.name || "";
  qs("#pomo-more-open").hidden = true; // 预备阶段没有「本段」可调
  qs("#pomo-prep-name").textContent = pomo.plan.name || "";
  qs("#pomo-prep-time").textContent = formatDuration(
    Math.max(0, pomo.prepDeadline - Date.now())
  );
  qs("#pomo-bg").innerHTML = "";
  qs("#pomo-bg").className = "pomo-bg";
  applyPomodoroFont(pomo.plan.font);
  qs("#pomo-stage").style.setProperty(
    "--pomo-hud-scale",
    String(Number(pomo.plan.hud_scale) || 1)
  );
  syncPomodoroVolumes();
  pomo.active = true;
  pomoWake();
}

export function togglePomodoroPause() {
  if (!pomo.active || pomo.prep || pomo.completed) return;
  if (pomo.paused) resumePomodoro();
  else pausePomodoro();
}

export function pausePomodoro() {
  if (!pomo.running || pomo.paused) return;
  pomo.paused = true;
  pomo.remaining = Math.max(0, pomo.deadline - Date.now());
  reportPomodoroStats();
  fadeOutAndPause(pomoAudio());
  ambientPause();
  const video = pomoBackgroundVideo();
  if (video) video.pause();
  updatePomodoroPauseButton();
}

export function resumePomodoro() {
  if (!pomo.running || !pomo.paused) return;
  pomo.paused = false;
  pomo.deadline = Date.now() + pomo.remaining;
  pomo.lastTick = Date.now();
  if (pomo.musicActive) playAndFade(pomoAudio(), pomo.musicVolume, 600);
  if (pomo.plan && pomo.plan.environment) ambientResume();
  const video = pomoBackgroundVideo();
  if (video) video.play().catch(function () {});
  updatePomodoroPauseButton();
}

export function updatePomodoroPauseButton() {
  const button = qs("#pomo-pause");
  if (!button) return;
  button.dataset.paused = pomo.paused ? "true" : "false";
  qs("#pomo-pause-label").textContent = T(
    pomo.paused ? "pomodoro.resume" : "pomodoro.pause"
  );
  const use = button.querySelector("use");
  if (use) use.setAttribute("href", pomo.paused ? "#i-play" : "#i-pause");
}

/* ---------- 背景与环境音 ---------- */

export async function setPomodoroFullscreen(on) {
  const result = await call("set_fullscreen", !!on);
  if (result && result.ok) pomo.fullscreen = !!result.fullscreen;
  const button = qs("#pomo-fullscreen");
  if (button) {
    button.textContent = T(pomo.fullscreen ? "pomodoro.windowed" : "pomodoro.fullscreen");
  }
}

export function togglePomodoroFullscreen() {
  setPomodoroFullscreen(!pomo.fullscreen);
}

export function showPomodoroPanel() {
  window.clearTimeout(pomo.panelTimer);
  qs("#pomo-panel").classList.add("is-visible");
}

export function scheduleHidePomodoroPanel() {
  window.clearTimeout(pomo.panelTimer);
  pomo.panelTimer = window.setTimeout(function () {
    qs("#pomo-panel").classList.remove("is-visible");
  }, 1500);
}

/* ---------- 本次番茄钟设置 ---------- */

/* 面板上的「更多」：热切换两个时段的歌单与顺序，也能直接跳过本段。 */

export function pomodoroMoreRow(label, control) {
  // 不能用 <label>：它会把点击转发给菜单里的第一个 <button>，菜单刚开就被关掉。
  return '<div class="pomo-more-row"><span>' + esc(label) + "</span>" + control + "</div>";
}

export function pomodoroMoreMarkup() {
  const plan = pomo.plan || {};
  const orders = pomodoroOptions().orders || [];
  const block = function (phase, title, config) {
    return (
      '<div class="pomo-more-group"><h3>' + esc(title) + "</h3>" +
      pomodoroMoreRow(
        T("pomodoro.item.playlist"),
        pomoSelect(
          'data-more-phase="' + phase + '" data-more-field="playlist"',
          pomoPlaylistOptions(),
          config.playlist || ""
        )
      ) +
      pomodoroMoreRow(
        T("pomodoro.item.order"),
        pomoSelect(
          'data-more-phase="' + phase + '" data-more-field="order"',
          pomoValueOptions("pomodoro.order", orders),
          config.order || "shuffle"
        )
      ) +
      "</div>"
    );
  };
  return (
    block("focus", T("pomodoro.phase.focus"), plan.focus || {}) +
    block("rest", T("pomodoro.phase.rest"), plan.rest || {})
  );
}

export function openPomodoroMore() {
  if (!pomo.active || pomo.completed || pomo.prep) return;
  qs("#pomo-more-body").innerHTML = pomodoroMoreMarkup();
  showPomodoroLayer("#pomo-more");
}

export function closePomodoroMore() {
  hidePomodoroLayer("#pomo-more");
}

export function moreSelectValue(phase, field) {
  const node = qs('[data-more-phase="' + phase + '"][data-more-field="' + field + '"]');
  return node ? node.dataset.value : "";
}

export function morePhasePayload(phase) {
  return {
    playlist: moreSelectValue(phase, "playlist"),
    order: moreSelectValue(phase, "order") || "shuffle",
  };
}

export async function applyPomodoroMore() {
  const focus = morePhasePayload("focus");
  const rest = morePhasePayload("rest");
  hidePomodoroLayer("#pomo-more");
  const result = await call(
    "pomodoro_set_phases",
    focus,
    rest,
    pomodoroPlaybackPosition()
  );
  if (!result || !result.ok) return;
  if (pomo.plan) {
    pomo.plan.focus = focus;
    pomo.plan.rest = rest;
  }
  applyPhaseResult(result, 600);
}

/* 跳过本段：和倒计时走完一样推进，已计的时间照常上报。 */

export function skipPomodoroPhase() {
  if (!pomo.active || pomo.completed || pomo.prep) return;
  hidePomodoroLayer("#pomo-more");
  if (pomo.paused) resumePomodoro();
  advancePomodoroPhase();
}

/* ---------- 鼠标闲置 ---------- */

/* 计时的时候鼠标一直停在画面中间很碍眼：5 秒不动就把指针藏起来，
   一动立刻回来。确认框和完成页要点击，露着光标更稳妥。 */

export function finishPomodoro(completed) {
  if (!pomo.active) return;
  pomo.running = false;
  pomo.completed = true;
  pomo.ducking = false;
  pomo.holdTrack = false;
  reportPomodoroStats(completed);
  if (completed) recordPomodoroSession();
  if (!completed) {
    stopAllPomodoroAudio();
    call(
      "pomodoro_finish",
      pomo.uid,
      pomo.startedAt,
      Math.round(pomo.runFocus),
      Math.round(pomo.runRest)
    ).then(function (data) {
      setPomodoroFullscreen(false);
      leavePomodoroStage(data);
    });
    return;
  }

  // 完成页沿用休息时的音频策略：环境音继续，背景音乐按休息歌单来。
  // 提示音只在真的有音乐时压低，否则会把「淡出」的定时器一起取消掉。
  call("pomodoro_phase", pomo.phaseIndex + 1).then(function (result) {
    if (result && result.ok && result.play) {
      if (result.command) applyPomodoroCommand(result.command);
      else if (result.resume) playAndFade(pomoAudio(), pomo.musicVolume, 800);
      // 渐弱时长为 0 表示「提示音期间不压低音乐」，完成页也一样。
      const duck = pomoDuckMs() > 0 ? pomoDuckRatio() : 1;
      fadeAudio(pomoAudio(), pomo.musicVolume * duck, 400);
      playPomodoroRing(function () {
        fadeAudio(pomoAudio(), pomo.musicVolume, pomoFadeInMs());
      });
    } else {
      fadeOutAndPause(pomoAudio());
      playPomodoroRing(null);
    }
  });
  qs("#pomo-more-open").hidden = true;
  renderPomodoroDone();
  showPomodoroLayer("#pomo-done");
}

export function renderPomodoroDone() {
  const total = pomo.runFocus + pomo.runRest;
  qs("#pomo-done-stats").innerHTML =
    '<div class="pomo-done-row"><span>' + esc(T("pomodoro.stat.focus")) + "</span><b>" +
    esc(formatDuration(pomo.runFocus)) + "</b></div>" +
    '<div class="pomo-done-row"><span>' + esc(T("pomodoro.stat.rest")) + "</span><b>" +
    esc(formatDuration(pomo.runRest)) + "</b></div>" +
    '<div class="pomo-done-row"><span>' + esc(T("pomodoro.stat.total")) + "</span><b>" +
    esc(formatDuration(total)) + "</b></div>";
}

export function showPomodoroLayer(selector) {
  const node = qs(selector);
  if (!node) return;
  window.clearTimeout(node.hideTimer);
  node.classList.remove("is-closing");
  node.hidden = false;
}

/* 收起带淡出：同一个层连收两次只算一次，后一次把前一次的定时器顶掉。 */

export function hidePomodoroLayer(selector, done) {
  const node = qs(selector);
  if (!node || node.hidden) {
    if (done) done();
    return;
  }
  node.classList.add("is-closing");
  window.clearTimeout(node.hideTimer);
  node.hideTimer = window.setTimeout(function () {
    node.hidden = true;
    node.classList.remove("is-closing");
    if (done) done();
  }, 170);
}

/* 这一层开着吗：正在淡出的不算，免得连按两下同一件事做两次。 */

export function pomoLayerOpen(selector) {
  const node = qs(selector);
  return !!node && !node.hidden && !node.classList.contains("is-closing");
}

/* 确认框有两种来由：面板上的「退出」和窗口的 X / Alt+F4。文案分开，
   后者要说明「关窗会结束这一轮」。两种来由之间切换时先收掉旧的、再放新的：
   原地换字看起来就是「没动画直接跳过去」。 */

export function setPomodoroConfirmCopy(closing) {
  qs("#pomo-confirm-title").textContent = T(
    closing ? "pomodoro.close_title" : "pomodoro.exit_title"
  );
  qs("#pomo-confirm-body").textContent = T(
    closing ? "pomodoro.close_body" : "pomodoro.exit_body"
  );
  qs("#pomo-exit-confirm").textContent = T(
    closing ? "pomodoro.close_confirm" : "pomodoro.exit_confirm"
  );
}

export function showPomodoroConfirm(closing) {
  const node = qs("#pomo-confirm");
  if (!node) return;
  if (pomoLayerOpen("#pomo-confirm") && pomo.confirmClosing === closing) return; // 同一份文案，不重播
  pomo.confirmClosing = closing;
  const open = function () {
    setPomodoroConfirmCopy(closing);
    showPomodoroLayer("#pomo-confirm");
  };
  if (node.hidden) {
    open();
    return;
  }
  hidePomodoroLayer("#pomo-confirm", open);
}

export function cancelPomodoroConfirm() {
  pomo.closePending = false;
  hidePomodoroLayer("#pomo-confirm");
  pomoWake();
}

export function requestExitPomodoro() {
  if (!pomo.active) return;
  showPomodoroConfirm(false);
}

/* 窗口的 X / Alt+F4 被 Python 拦下后会调这里；返回 true 表示页面接管了提示。 */
window.pomoAskClose = function () {
  if (!pomo.active || pomo.exiting) return false; // 已经在退出了，别再弹一个
  if (pomo.closePending) return true; // 已经在问关窗了，别把动画重播一遍
  pomo.closePending = true;
  showPomodoroConfirm(true);
  pomoWake();
  return true;
};

export async function confirmExitPomodoro() {
  if (pomo.exiting) return; // 键盘与按钮可能同时来一下
  pomo.exiting = true;
  const closing = pomo.closePending;
  pomo.closePending = false;
  hidePomodoroLayer("#pomo-confirm");
  reportPomodoroStats(false);
  // 整轮到此为止：这一段的最后一首不会再有人接着放，按「最后一段」结算。
  await call("pomodoro_leave_phase", pomodoroPlaybackPosition(), true);
  stopAllPomodoroAudio();
  const data = await call(
    "pomodoro_finish",
    pomo.uid,
    pomo.startedAt,
    Math.round(pomo.runFocus),
    Math.round(pomo.runRest)
  );
  await setPomodoroFullscreen(false);
  if (closing) {
    // 用户本来就是想关窗：退出番茄钟之后把窗口也关掉。
    call("force_close");
    return;
  }
  leavePomodoroStage(data);
}

export async function closePomodoroDone() {
  hidePomodoroLayer("#pomo-done");
  stopAllPomodoroAudio();
  const data = await call("pomodoro_finish", pomo.uid);
  await setPomodoroFullscreen(false);
  leavePomodoroStage(data);
}

export function leavePomodoroStage(data) {
  if (pomo.leaving) return; // 连点两下「退出」不该收两次尾
  pomo.leaving = true;
  pomoStopIdle();
  pomo.closePending = false;
  pomo.confirmClosing = false;
  pomo.advancing = false;
  pomo.exiting = false;
  stopPomodoroTicker();
  stopAllPomodoroAudio();
  pomo.active = false;
  pomo.prep = false;
  pomo.running = false;
  pomo.paused = false;
  pomo.completed = false;
  pomo.plan = null;
  pomo.uid = null;
  pomo.trackMd5 = null;
  pomo.musicActive = false;
  pomo.playedMs = 0;
  pomo.pendingAfterRing = null;
  // 淡出期间计时层还盖在窗口上，露出的是底下的播放器：等它透明了再真正收起，
  // 否则会先闪一下主界面再被盖住。
  const stage = qs("#pomo-stage");
  stage.classList.add("is-leaving");
  window.setTimeout(function () {
    stage.hidden = true;
    stage.classList.remove("is-leaving");
    qs("#pomo-done").hidden = true;
    qs("#pomo-confirm").hidden = true;
    qs("#pomo-more").hidden = true;
    document.body.classList.remove("pomo-mode");
    if (data) apply(data);
    else renderPomodoroView();
  }, 220);
}

export function pomoDialogKeydown(event) {
  if (!pomo.active || pomo.leaving) return false;
  if (event.ctrlKey || event.altKey || event.metaKey) return false;
  const target = event.target;
  if (!target || !target.closest) return false;
  const select = target.closest(".pomo-select");
  if (select && (event.key !== "Escape" || select.classList.contains("open"))) return false;
  const confirmOpen = pomoLayerOpen("#pomo-confirm");
  const moreOpen = pomoLayerOpen("#pomo-more");
  if (event.key === "Escape") {
    if (confirmOpen) {
      cancelPomodoroConfirm();
      return true;
    }
    if (moreOpen) {
      closePomodoroMore();
      return true;
    }
    return false;
  }
  if (event.key === "Enter") {
    if (confirmOpen) {
      if (target.closest("#pomo-confirm button")) return false;
      confirmExitPomodoro();
      return true;
    }
    if (moreOpen) {
      if (target.closest("#pomo-more button")) return false;
      applyPomodoroMore();
      return true;
    }
  }
  return false;
}

export function bindPomodoroStageEvents() {
  qs("#pomo-prep-skip").addEventListener("click", beginFormalPomodoro);
  qs("#pomo-pause").addEventListener("click", togglePomodoroPause);
  qs("#pomo-fullscreen").addEventListener("click", togglePomodoroFullscreen);
  qs("#pomo-exit").addEventListener("click", requestExitPomodoro);
  qs("#pomo-exit-cancel").addEventListener("click", cancelPomodoroConfirm);
  qs("#pomo-exit-confirm").addEventListener("click", confirmExitPomodoro);
  qs("#pomo-done-close").addEventListener("click", closePomodoroDone);
  qs("#pomo-more-open").addEventListener("click", openPomodoroMore);
  qs("#pomo-more-cancel").addEventListener("click", closePomodoroMore);
  qs("#pomo-more-done").addEventListener("click", applyPomodoroMore);
  qs("#pomo-more-skip").addEventListener("click", skipPomodoroPhase);

  bindWheelVolume(qs("#pomo-music-volume"));
  bindWheelVolume(qs("#pomo-environment-volume"));

  // 提示框的 Esc / Enter：先于全局快捷键注册，拦下来就不再往下走。
  document.addEventListener("keydown", function (event) {
    if (pomoDialogKeydown(event)) event.preventDefault();
  });

  // 闲置隐藏光标：动一下就回来。
  ["pointermove", "pointerdown", "wheel", "keydown"].forEach(function (name) {
    window.addEventListener(
      name,
      function () {
        if (pomo.active) pomoWake();
      },
      { passive: true }
    );
  });

  qs("#pomo-hotzone").addEventListener("mouseenter", showPomodoroPanel);
  qs("#pomo-panel").addEventListener("mouseenter", showPomodoroPanel);
  qs("#pomo-hotzone").addEventListener("mouseleave", scheduleHidePomodoroPanel);
  qs("#pomo-panel").addEventListener("mouseleave", scheduleHidePomodoroPanel);

  const musicVolume = qs("#pomo-music-volume");
  musicVolume.addEventListener("input", function () {
    setPomodoroMusicVolume(Number(musicVolume.value) / 100);
  });
  musicVolume.addEventListener("change", function () {
    call("pomodoro_set_volumes", pomo.musicVolume, pomo.environmentVolume);
  });
  const environmentVolume = qs("#pomo-environment-volume");
  environmentVolume.addEventListener("input", function () {
    setPomodoroEnvironmentVolume(Number(environmentVolume.value) / 100);
  });
  environmentVolume.addEventListener("change", function () {
    call("pomodoro_set_volumes", pomo.musicVolume, pomo.environmentVolume);
  });

  qs("#pomo-ring").addEventListener("ended", onPomodoroRingEnded);
  qs("#pomo-audio").addEventListener("ended", pomodoroMusicEnded);
  qs("#pomo-audio").addEventListener("error", function () {
    if (qs("#pomo-audio").getAttribute("src")) reportPomodoroAudioFailed("media");
  });
  qs("#pomo-audio").addEventListener("play", function () {
    call("pomodoro_music_playing", true);
  });
  qs("#pomo-audio").addEventListener("pause", function () {
    call("pomodoro_music_playing", false);
  });

  window.addEventListener("pagehide", function () {
    if (pomo.active) reportPomodoroStats(false);
  });
}
