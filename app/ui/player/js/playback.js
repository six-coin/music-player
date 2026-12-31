import { T, call, formatDuration, qs, state, toast } from "../../shared.js";
import { audio } from "./core.js";
import { apply } from "./render.js";

/* 播放执行：把 command 变成 audio 的动作，并统计真实播放时长。 */
/* ---------- 命令 ---------- */

export function runCommand(command) {
  if (!command || command.seq === state.commandSeq) return;
  state.commandSeq = command.seq;
  if (command.kind === "stop") {
    stopAudio();
    return;
  }
  loadTrack(command);
}

export function loadTrack(command) {
  if (!command.url) {
    stopAudio();
    if (command.reason === "media") toast(T("player.notice.media_server"));
    return;
  }
  window.clearTimeout(state.startTimer);
  state.trackToken += 1;
  const token = state.trackToken;
  state.playedMs = 0;
  state.lastTick = performance.now();
  state.failedFor = null;
  state.pendingSeek = Math.max(0, command.position_ms || 0);
  state.autoplay = !!command.autoplay;
  state.currentUrl = command.url;
  audio.src = command.url;
  audio.load();
  setPlayingUI(state.autoplay);
  if (state.autoplay) {
    state.startTimer = window.setTimeout(function () {
      if (token !== state.trackToken) return;
      if (audio.paused && audio.readyState < 3) reportFailed("timeout", command.md5, token);
    }, 5000);
  }
}

export function stopAudio() {
  window.clearTimeout(state.startTimer);
  state.trackToken += 1;
  state.currentUrl = "";
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  state.playedMs = 0;
  state.pendingSeek = null;
  setPlayingUI(false);
  renderProgress();
}

export function playAudio() {
  const token = state.trackToken;
  const md5 = state.data && state.data.track ? state.data.track.md5 : "";
  const result = audio.play();
  if (result && typeof result.catch === "function") {
    result.catch(function (error) {
      // 切歌/暂停会打断上一次还没完成的 play()：这是正常中断，不是播放失败。
      if (error && error.name === "AbortError") return;
      if (token !== state.trackToken) return;
      if (error && error.name === "NotAllowedError") {
        toast(T("player.notice.autoplay_blocked"));
        setPlayingUI(false);
      } else {
        reportFailed("play", md5, token);
      }
    });
  }
}

export function togglePlay() {
  if (!state.data || !state.data.track) return;
  if (audio.paused) playAudio();
  else audio.pause();
}

/* 失败必须记在真正失败的那首歌上：旧曲目迟到的 play() 拒绝不能把当前这首
   判死，否则会一路连带把整张歌单都标成失败。 */
export function reportFailed(reason, md5, token) {
  const data = state.data;
  const current = data && data.track ? data.track.md5 : "";
  const target = md5 || current;
  if (!target || target !== current) return;
  if (token !== undefined && token !== state.trackToken) return;
  if (state.failedFor === target) return;
  state.failedFor = target;
  window.clearTimeout(state.startTimer);
  call("track_failed", target, reason).then(apply);
}

export function reportPosition() {
  if (!state.data || !state.data.track) return;
  const ms = Math.round((audio.currentTime || 0) * 1000);
  if (!isFinite(ms)) return;
  call("report_position", ms);
}

export function callTrack(method) {
  const data = state.data;
  const md5 = data && data.track ? data.track.md5 : "";
  call(method, md5, Math.round(state.playedMs)).then(apply);
}

/* ---------- 进度 ---------- */

export function durationMs() {
  if (isFinite(audio.duration) && audio.duration > 0) return audio.duration * 1000;
  return state.data && state.data.track ? state.data.track.duration_ms || 0 : 0;
}

export function setFill(slider, ratio) {
  const percent = Math.round(Math.min(1, Math.max(0, ratio)) * 1000) / 10;
  slider.style.setProperty("--fill", percent + "%");
}

export function renderProgress() {
  const duration = durationMs();
  const track = state.data && state.data.track ? state.data.track : null;
  let position;
  if (state.draggingSeek) {
    position = (Number(qs("#seek").value) / 1000) * duration;
  } else if (audio.getAttribute("src")) {
    position = Math.max(0, (audio.currentTime || 0) * 1000);
  } else {
    // 还没有载入音频时用快照里的位置，避免恢复时先闪一下 0:00
    position = track ? Math.max(0, track.position_ms || 0) : 0;
  }
  qs("#time-elapsed").textContent = formatDuration(position);
  qs("#time-total").textContent =
    duration > 0 ? formatDuration(duration) : T("player.time_unknown");
  const seek = qs("#seek");
  seek.disabled = duration <= 0;
  const ratio = duration > 0 ? Math.min(1, position / duration) : 0;
  if (!state.draggingSeek) seek.value = String(Math.round(ratio * 1000));
  setFill(seek, ratio);
}

export function setPlayingUI(playing) {
  const button = qs("#play");
  button.dataset.playing = playing ? "true" : "false";
  button.setAttribute("aria-label", T(playing ? "player.action.pause" : "player.action.play"));
}

export function stepVolume(delta) {
  const slider = qs("#volume");
  const value = Math.min(100, Math.max(0, Number(slider.value) + delta));
  slider.value = String(value);
  audio.volume = value / 100;
  if (state.data) state.data.volume = value / 100;
  setFill(slider, value / 100);
  qs("#volume-value").textContent = value + "%";
  call("set_volume", value / 100);
}

export function seekBy(delta) {
  const duration = durationMs();
  if (duration <= 0) return;
  const target = Math.min(duration, Math.max(0, (audio.currentTime || 0) * 1000 + delta));
  audio.currentTime = target / 1000;
  renderProgress();
  reportPosition();
}

export function tick() {
  const now = performance.now();
  if (!audio.paused && !audio.ended) {
    state.playedMs += Math.min(now - state.lastTick, 500);
  }
  state.lastTick = now;
  if (!state.draggingSeek) renderProgress();
  state.ticks += 1;
  if (state.ticks % 8 === 0 && !audio.paused) reportPosition();
}
