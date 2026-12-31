import { T, call, onCallError, pad, qs, qsa, state, toast } from "../../shared.js";

/* 管理器专属基础设施：全局状态、数据索引、视图保持、管理器快捷键与快照边界。
   通用工具（选择器、桥接、文案、Toast、键位写法等）在 ../shared.js。 */
Object.assign(state, {
  data: null,
  strings: {},
  tab: "imported",
  sort: "title",
  query: "",
  playlistQuery: "",
  tagQuery: "",
  authorQuery: "",
  settingsTab: "general",
  drawer: null,
  auditionMd5: null,
  active: null,
  activeKind: null,
  serverSelection: null,
  serverKind: null,
  selection: new Set(),
  anchor: null,
  taskId: null,
  nameTimer: null,
  playlistNameTimer: null,
  //: 番茄分区：分组折叠状态、正在试听的资源、名称防抖。
  pomoCollapsed: {},
  pomoChevronTurn: null,
  pomoAuditionUid: null,
  pomoNameTimer: null,
  //: 正在录制快捷键的那一行；非空时全局按键只服务录制。
  recording: null,
});

/* 桥接异常：管理器把失败弹成 Toast（异常路径不走语言包，保留 Python 原始原因）。 */
export function handleCallError(method, error) {
  toast("操作失败：" + String(error), false);
}

onCallError(handleCallError);

/* ---------- 数值边界与默认值（来自后端快照，不在前端另抄一份） ---------- */

export function snapshotLimits() {
  return (state.data && state.data.limits) || {};
}

export function snapshotDefaults() {
  return snapshotLimits().defaults || {};
}

export function adaptationRange(key) {
  const table = snapshotLimits().adaptation || {};
  const pair = table[key] || [0, 0];
  return { min: pair[0], max: pair[1] };
}

export function pomodoroLimit(key, fallback) {
  const table = snapshotLimits().pomodoro || {};
  return table[key] || fallback;
}

/* ---------- 格式化 ---------- */

export function formatSize(bytes) {
  const value = Math.max(0, bytes || 0);
  if (value < 1024) return value + " B";
  const units = ["KB", "MB", "GB", "TB"];
  let size = value / 1024;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  const digits = size >= 100 || index === 0 ? 0 : 1;
  return size.toFixed(digits) + " " + units[index];
}

export function formatDate(seconds) {
  if (!seconds) return "";
  const date = new Date(seconds * 1000);
  return date.getFullYear() + "/" + pad(date.getMonth() + 1) + "/" + pad(date.getDate());
}

/* 播放记录要看到几点几分：只给日期分不清上午与下午的两轮。 */
export function formatDateTime(seconds) {
  if (!seconds) return "";
  const date = new Date(seconds * 1000);
  return formatDate(seconds) + " " + pad(date.getHours()) + ":" + pad(date.getMinutes());
}

export function formatTime(at, now) {
  if (!at) return "";
  const diff = Math.max(0, (now || Math.floor(Date.now() / 1000)) - at);
  if (diff < 60) return T("time.just_now");
  if (diff < 3600) return T("time.minutes_ago", { count: Math.floor(diff / 60) });
  if (diff < 86400) return T("time.hours_ago", { count: Math.floor(diff / 3600) });
  if (diff < 86400 * 7) return T("time.days_ago", { count: Math.floor(diff / 86400) });
  return formatDate(at);
}

/* ---------- 数据索引 ---------- */

export function musicByMd5(md5) {
  if (!state.data) return null;
  return state.data.library.musics.find(function (item) {
    return item.md5 === md5;
  }) || null;
}

export function authorMap() {
  const map = {};
  ((state.data && state.data.library.authors) || []).forEach(function (author) {
    map[author.uid] = author;
  });
  return map;
}

/* 作者不提供手动排序，展示时一律按名称。后端已经按名称排过一遍，这里再用
   界面语言的规则排一次：中文按拼音走，与歌曲列表用的是同一条规则。 */
export function sortedAuthors() {
  return ((state.data && state.data.library.authors) || []).slice().sort(function (a, b) {
    return a.name.localeCompare(b.name, "zh-CN");
  });
}

export function tagMap() {
  const map = {};
  ((state.data && state.data.library.tag_groups) || []).forEach(function (group) {
    group.tags.forEach(function (tag) {
      map[tag.uid] = { name: tag.name, group: group };
    });
  });
  return map;
}

/* ---------- 渲染 ---------- */

/* 详情区整块重绘会顺手丢掉滚动位置和焦点：调一下设置页就跳回顶部、
   输入框失焦，看起来像整页蹦了一下。重绘前后把这些状态接回去。 */
export function setPaneHTML(pane, html) {
  if (!pane) return;
  if (pane.__html === html) return; // 快照变了但这一屏没变：连重绘都省了
  pane.__html = html;
  const scroll = pane.scrollTop;
  pane.innerHTML = html;
  if (scroll && pane.scrollTop !== scroll) pane.scrollTop = scroll;
}

export function focusSelector(node) {
  if (!node || node === document.body || !node.getAttribute) return null;
  if (node.id) return "#" + node.id;
  const attrs = Array.prototype.slice.call(node.attributes || []);
  for (let index = 0; index < attrs.length; index += 1) {
    const attr = attrs[index];
    if (attr.name.indexOf("data-") !== 0 || !attr.value) continue;
    const selector = "[" + attr.name + '="' + attr.value.replace(/["\\]/g, "\\$&") + '"]';
    let found;
    try {
      found = document.querySelectorAll(selector);
    } catch (error) {
      continue;
    }
    if (found.length === 1) return selector;
  }
  return null;
}

export function captureView() {
  const active = document.activeElement;
  const focus =
    active && active !== document.body
      ? {
          selector: focusSelector(active),
          start: typeof active.selectionStart === "number" ? active.selectionStart : null,
          end: typeof active.selectionEnd === "number" ? active.selectionEnd : null,
        }
      : null;
  const scrolls = qsa(
    ".detail-pane, .list-pane, .song-list, .view, .settings-body, .pomodoro-nav"
  ).map(function (node) {
    return [node, node.scrollTop];
  });
  return { focus: focus, scrolls: scrolls };
}

export function restoreView(snapshot, keepFocus) {
  if (!snapshot) return;
  snapshot.scrolls.forEach(function (entry) {
    if (entry[0].isConnected && entry[0].scrollTop !== entry[1]) entry[0].scrollTop = entry[1];
  });
  const focus = keepFocus ? snapshot.focus : null;
  if (!focus || !focus.selector) return;
  const node = qs(focus.selector);
  if (!node || node === document.activeElement) return;
  node.focus({ preventScroll: true });
  if (focus.start !== null && node.setSelectionRange) {
    try {
      node.setSelectionRange(focus.start, focus.end);
    } catch (error) {
      /* number 输入不支持选区，忽略 */
    }
  }
}

/* 管理器自己的按键：跟着设置走，缺了就不响应。 */
export function managerKeys() {
  const section = (state.data && state.data.settings && state.data.settings.manager) || {};
  return section.keys || {};
}
