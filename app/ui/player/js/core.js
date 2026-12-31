import { state } from "../../shared.js";
import { loadTrack } from "./playback.js";

/* 播放器专属状态与快捷键兜底表。
   通用工具（选择器、桥接、文案、Toast、键位写法等）在 ../shared.js。 */
Object.assign(state, {
  data: null,
  strings: {},
  commandSeq: 0,
  noticeSeq: 0,
  playedMs: 0,
  lastTick: 0,
  ticks: 0,
  draggingSeek: false,
  autoplay: false,
  pendingSeek: null,
  failedFor: null,
  trackMd5: null,
  //: 每次 loadTrack 自增，用来丢弃旧曲目迟到的 play() 拒绝 / error / 超时。
  trackToken: 0,
  currentUrl: "",
  startTimer: null,
  pickerOpen: false,
  pickerItems: [],
  pickerIndex: 0,
  pickerTimer: null,
  pickerCloseTimer: null,
  lastCurrent: null,
  //: 番茄钟详情里「只对本次生效」的改动；换一个番茄钟就清空。
  pomoOverrides: {},
  pomoDetailUid: null,
  pomoView: null,
});

export const audio = document.getElementById("audio");

/* 与 app/keymap.py 的 DEFAULTS["player"] 对应。快照总会带上设置里的真实绑定，
   这张表只是桥接就绪之前那一下的兜底。写法必须与 Python 侧一致（规范形式）。 */
export const KEY_DEFAULTS = {
  play_pause: "Space",
  next: "Ctrl+C",
  prev: "Ctrl+ArrowLeft",
  seek_back: "ArrowLeft",
  seek_forward: "ArrowRight",
  volume_up: "ArrowUp",
  volume_down: "ArrowDown",
  queue: "Escape",
  pick_loop: "Ctrl+L",
};

export function playerKeys() {
  const saved = (state.data && state.data.keys) || {};
  const table = {};
  Object.keys(KEY_DEFAULTS).forEach(function (id) {
    table[id] = saved[id] || KEY_DEFAULTS[id];
  });
  return table;
}
