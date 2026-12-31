import { T, call, qs, toast } from "../../shared.js";
import { audio } from "./core.js";
import { setFill } from "./playback.js";
import { POMO_FONTS, advancePomodoroPhase, pomo, pomoFadeInMs } from "./pomodoro-state.js";

/* 番茄钟音频层：阶段音乐、环境音接力、提示音与淡入淡出。 */
export function pomoAudio() {
  return qs("#pomo-audio");
}

/* 右下角当前歌曲名：没有歌在放时整块隐藏，有歌时鼠标移到右下角才显示。 */

export function setPomodoroNowPlaying(title) {
  const host = qs("#pomo-now-playing");
  const label = qs("#pomo-now-playing-title");
  if (!host || !label) return;
  label.textContent = title || "";
  host.hidden = !title;
}

export function pomoRing() {
  return qs("#pomo-ring");
}

/* 环境音：两个 <audio> 交替接力。
   <audio loop> 在接缝处会空一拍（MP3 的编码器延迟 + 元素重新起播），对雨声这种
   连续底噪特别明显。这里提前一个淡化时长把备用元素从 0 播起来，两边交叉淡化，
   听感上就没有断点了。 */

export const AMBIENT_FADE_MS = 320;

export const ambient = {
  a: null,
  b: null,
  active: null,
  timer: null,
  volume: 0.35,
  playing: false,
  url: "",
};

export function ambientElements() {
  if (!ambient.a) {
    ambient.a = qs("#pomo-ambient");
    ambient.b = qs("#pomo-ambient-b");
  }
  return [ambient.a, ambient.b];
}

export function ambientStart(url, volume) {
  const pair = ambientElements();
  ambientStop();
  ambient.volume = volume;
  ambient.url = url;
  if (!pair[0] || !pair[1] || !url) return;
  pair.forEach(function (element) {
    element.src = url;
    element.loop = false; // 循环由这里接管
    element.volume = 0;
  });
  pair[0].currentTime = 0;
  ambient.active = pair[0];
  ambient.playing = true;
  pair[0].play().catch(function () {});
  fadeAudio(pair[0], volume, 1200);
  ambient.timer = window.setInterval(ambientWatch, 80);
}

export function ambientWatch() {
  const element = ambient.active;
  if (!ambient.playing || !element) return;
  const duration = element.duration;
  if (!duration || !isFinite(duration)) return;
  const fade = Math.min(AMBIENT_FADE_MS / 1000, duration / 3);
  if (duration - element.currentTime > fade + 0.08) return;
  ambientHandoff(fade);
}

export function ambientHandoff(fade) {
  const pair = ambientElements();
  const current = ambient.active;
  const next = current === pair[0] ? pair[1] : pair[0];
  if (!next) return;
  ambient.active = next;
  next.currentTime = 0;
  next.volume = 0;
  next.play().catch(function () {});
  // 两个元素放的是同一段底噪的不同位置，互不相关：等功率交叉才不掉音量。
  fadeAudio(next, ambient.volume, fade * 1000, true);
  fadeAudio(current, 0, fade * 1000, true);
  window.setTimeout(function () {
    if (ambient.active === current) return;
    current.dataset.fadeToken = String((Number(current.dataset.fadeToken) || 0) + 1);
    current.pause();
    current.currentTime = 0;
  }, fade * 1000 + 80);
}

export function ambientPause() {
  ambient.playing = false;
  ambientElements().forEach(function (element) {
    if (element) fadeOutAndPause(element);
  });
}

export function ambientResume() {
  const element = ambient.active;
  if (!element || !ambient.url) return;
  ambient.playing = true;
  playAndFade(element, ambient.volume, 600);
}

export function ambientSetVolume(value) {
  ambient.volume = value;
  if (ambient.active) ambient.active.volume = value;
}

export function ambientStop() {
  window.clearInterval(ambient.timer);
  ambient.timer = null;
  ambient.playing = false;
  ambient.active = null;
  ambient.url = "";
  ambientElements().forEach(function (element) {
    if (!element) return;
    element.dataset.fadeToken = String((Number(element.dataset.fadeToken) || 0) + 1);
    element.pause();
    element.removeAttribute("src");
    element.load();
    element.volume = 0;
  });
}

export function pomoBackgroundVideo() {
  return qs("#pomo-bg video");
}

/* ---------- 开始 ---------- */

export function applyPhaseResult(result, fade) {
  pomo.musicActive = !!result.play;
  if (!result.play) {
    pomo.trackMd5 = null;
    pomo.playedMs = 0;
    setPomodoroNowPlaying("");
    fadeOutAndPause(pomoAudio());
    return;
  }
  if (result.resume) {
    playAndFade(pomoAudio(), pomo.musicVolume, fade);
    return;
  }
  if (result.command) applyPomodoroCommand(result.command, fade);
}

/* 进入当前段：放不放、放哪张歌单由 Python 决定。
   「刚离开那一段停在哪儿」已经由 advancePomodoroPhase 里的 pomodoro_leave_phase
   报过了，这里不用再报一次——再报一次会把刚结算掉的续播点又写回去。 */

export async function applyPomodoroPhaseMusic(afterRing) {
  if (!pomo.active) return;
  const result = await call("pomodoro_phase", pomo.phaseIndex);
  if (!result || !result.ok) return;
  applyPhaseResult(result, afterRing ? pomoFadeInMs() : 800);
}

export function applyPomodoroCommand(command, fadeMs) {
  const music = pomoAudio();
  const fade = fadeMs === undefined ? 800 : fadeMs;
  if (!command || command.kind === "stop" || !command.url) {
    pomo.trackMd5 = null;
    pomo.playedMs = 0;
    setPomodoroNowPlaying("");
    fadeOutAndPause(music);
    return;
  }
  music.src = command.url;
  music.volume = 0;
  music.load();
  pomo.trackMd5 = command.md5 || null;
  setPomodoroNowPlaying(command.title || "");
  // 接着放上一段没放完的那首时，计时器从已经放过的时长继续。
  pomo.playedMs = Math.max(0, Number(command.played_ms) || 0);
  pomo.lastAudioTick = performance.now();
  pomo.pendingAutoplay = !!command.autoplay;
  // 切回某个时段时后端会给回上次的播放位置：等元数据到了再跳，太早设会被丢掉。
  const position = Number(command.position_ms) || 0;
  if (position > 0) {
    const seek = function () {
      if (music.getAttribute("src") !== command.url) return;
      const duration = Number(music.duration);
      const limit =
        Number.isFinite(duration) && duration > 0
          ? Math.max(0, duration - 0.3)
          : position / 1000;
      music.currentTime = Math.min(position / 1000, limit);
    };
    if (music.readyState >= 1) seek();
    else music.addEventListener("loadedmetadata", seek, { once: true });
  }
  music.play().catch(function (error) {
    if (error && error.name === "NotAllowedError") {
      toast(T("player.notice.autoplay_blocked"));
    } else {
      reportPomodoroAudioFailed("play");
    }
  });
  fadeAudio(music, pomo.musicVolume, fade);
}

export function reportPomodoroAudioFailed(reason) {
  if (!pomo.trackMd5) return;
  call("pomodoro_music_failed", pomo.trackMd5, reason).then(function (result) {
    if (result && result.ok) applyPomodoroCommand(result.command);
  });
}

export function pomodoroMusicNext() {
  if (!pomo.active || !pomo.trackMd5) return;
  const md5 = pomo.trackMd5;
  const played = Math.round(pomo.playedMs);
  call("pomodoro_music_next", md5, played).then(function (result) {
    if (result && result.ok) applyPomodoroCommand(result.command);
  });
}

export function pomodoroMusicEnded() {
  if (!pomo.active || !pomo.trackMd5) return;
  if (pomo.holdTrack) {
    pomoAudio().pause();
    return;
  }
  const md5 = pomo.trackMd5;
  const played = Math.round(pomo.playedMs);
  call("pomodoro_music_ended", md5, played).then(function (result) {
    if (result && result.ok) applyPomodoroCommand(result.command);
  });
}

/* ---------- 提示音 ---------- */

export function playPomodoroRing(after) {
  const ring = pomoRing();
  const info = pomo.plan && pomo.plan.ring;
  if (!ring || !info || !info.url) {
    if (after) after();
    return;
  }
  pomo.pendingAfterRing = after || null;
  pomo.ringPlaying = true;
  pomo.holdTrack = true;
  ring.src = info.url;
  ring.volume = 1;
  ring.currentTime = 0;
  ring.play().catch(function () {
    onPomodoroRingEnded();
  });
}

export function onPomodoroRingEnded() {
  if (!pomo.ringPlaying) return;
  pomo.ringPlaying = false;
  pomo.holdTrack = false;
  const after = pomo.pendingAfterRing;
  pomo.pendingAfterRing = null;
  if (after) after();
}

/* ---------- 暂停与恢复 ---------- */

export function renderPomodoroBackground(plan) {
  const host = qs("#pomo-bg");
  host.innerHTML = "";
  host.dataset.mode = plan.background_mode || "cover";
  if (!plan.background || !plan.background.url) {
    host.classList.add("is-empty");
    return;
  }
  host.classList.remove("is-empty");
  if (plan.background.kind === "video") {
    const video = document.createElement("video");
    video.className = "pomo-bg-media";
    video.src = plan.background.url;
    video.loop = true;
    video.muted = true;
    video.autoplay = true;
    video.playsInline = true;
    host.appendChild(video);
    video.play().catch(function () {});
  } else {
    const image = document.createElement("img");
    image.className = "pomo-bg-media";
    image.src = plan.background.url;
    image.alt = "";
    host.appendChild(image);
  }
}

export function startPomodoroAmbient() {
  const plan = pomo.plan;
  if (!plan || !plan.environment || !plan.environment.url) return;
  ambientStart(plan.environment.url, pomo.environmentVolume);
}

export function applyPomodoroFont(font) {
  const stage = qs("#pomo-stage");
  stage.style.setProperty("--pomo-font", POMO_FONTS[font] || POMO_FONTS.system);
}

/* ---------- 音量 ---------- */

export function syncPomodoroVolumes() {
  const music = Math.round(pomo.musicVolume * 100);
  const environment = Math.round(pomo.environmentVolume * 100);
  qs("#pomo-music-volume").value = String(music);
  qs("#pomo-music-volume-value").textContent = music + "%";
  qs("#pomo-environment-volume").value = String(environment);
  qs("#pomo-environment-volume-value").textContent = environment + "%";
  setFill(qs("#pomo-music-volume"), music / 100);
  setFill(qs("#pomo-environment-volume"), environment / 100);
}

export function setPomodoroMusicVolume(value) {
  pomo.musicVolume = Math.min(1, Math.max(0, value));
  const music = pomoAudio();
  if (music && !pomo.ducking) music.volume = pomo.musicVolume;
  qs("#pomo-music-volume-value").textContent = Math.round(pomo.musicVolume * 100) + "%";
  setFill(qs("#pomo-music-volume"), pomo.musicVolume);
}

export function setPomodoroEnvironmentVolume(value) {
  pomo.environmentVolume = Math.min(1, Math.max(0, value));
  ambientSetVolume(pomo.environmentVolume);
  qs("#pomo-environment-volume-value").textContent =
    Math.round(pomo.environmentVolume * 100) + "%";
  setFill(qs("#pomo-environment-volume"), pomo.environmentVolume);
}

/* ---------- 全屏与面板 ---------- */

export function stopAllPomodoroAudio() {
  ambientStop();
  [pomoAudio(), pomoRing()].forEach(function (element) {
    if (!element) return;
    element.dataset.fadeToken = String((Number(element.dataset.fadeToken) || 0) + 1);
    element.pause();
    element.removeAttribute("src");
    element.load();
  });
  const video = pomoBackgroundVideo();
  if (video) video.pause();
}

/* ---------- 淡入淡出 ---------- */

export function fadeAudio(element, target, ms, equalPower) {
  if (!element) return;
  const token = String((Number(element.dataset.fadeToken) || 0) + 1);
  element.dataset.fadeToken = token;
  const start = element.volume;
  const started = performance.now();
  function step(now) {
    if (element.dataset.fadeToken !== token) return;
    const ratio = Math.min(1, (now - started) / Math.max(1, ms));
    // 等功率曲线：淡入用 sin、淡出用 cos，两段不相干的底噪叠在一起时
    // 功率不变，接缝处不会掉 3 dB。普通淡入淡出仍用线性。
    const curve = equalPower
      ? target >= start
        ? Math.sin((ratio * Math.PI) / 2)
        : 1 - Math.cos((ratio * Math.PI) / 2)
      : ratio;
    element.volume = Math.min(1, Math.max(0, start + (target - start) * curve));
    if (ratio < 1) window.requestAnimationFrame(step);
  }
  window.requestAnimationFrame(step);
}

export function fadeOutAndPause(element, ms) {
  if (!element) return;
  fadeAudio(element, 0, ms || 400);
  const token = element.dataset.fadeToken;
  window.setTimeout(function () {
    if (element.dataset.fadeToken !== token) return;
    element.pause();
  }, (ms || 400) + 40);
}

export function playAndFade(element, target, ms) {
  if (!element) return;
  if (!element.getAttribute("src")) return;
  element.play().catch(function () {});
  fadeAudio(element, target, ms || 600);
}

/* ---------- 事件 ---------- */

/* 三个提示框共用一套键盘约定：Esc 取消 / 继续计时，Enter 完成 / 退出。
   确认框盖在「更多」上面，所以先认它。下拉框开着时 Esc 先收菜单、Enter 自己
   开关菜单；菜单收着时 Esc 仍然算取消。焦点落在弹窗里的按钮上时 Enter 交给
   那个按钮，别抢它的默认动作。 */
