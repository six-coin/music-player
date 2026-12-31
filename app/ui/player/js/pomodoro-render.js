import { T, applySelectValue, closeOpenSelects, esc, formatDuration, noneFirstOptions, pomodoroModeOptionsFor, pomodoroValueOptions, qs, renderSelectMarkup, state, stepSelectOption, toggleSelectOpen } from "../../shared.js";
import { pomo } from "./pomodoro-state.js";

/* 番茄钟的列表与详情渲染。计时层在 pomodoro.js 里。 */
/* ---------- 数据 ---------- */

export function pomodoroData() {
  return (state.data && state.data.pomodoros) || {};
}

export function pomodoroItems() {
  return pomodoroData().items || [];
}

export function pomodoroSelected() {
  return pomodoroData().selected || null;
}

export function pomodoroOptions() {
  return pomodoroData().options || {};
}

export function pomodoroPreferences() {
  return pomodoroData().preferences || {};
}

export function pomodoroSelectedUid() {
  const selected = pomodoroSelected();
  return selected ? selected.uid : null;
}

/* ---------- 列表 ---------- */

export function renderPomodoros() {
  const head = qs("#pomodoro-head");
  const list = qs("#pomodoros");
  if (!head || !list) return;
  const items = pomodoroItems();
  head.hidden = !items.length;
  list.hidden = !items.length;
  if (!items.length) {
    list.innerHTML = "";
    return;
  }
  const selected = pomodoroSelectedUid();
  const locked = pomo.active;
  list.innerHTML = items
    .map(function (item) {
      const active = item.uid === selected || item.active;
      return (
        '<button type="button" role="listitem" class="playlist-item pomo-item' +
        (active ? " is-active" : "") + (locked ? " is-locked" : "") +
        '" data-pomodoro-uid="' + esc(item.uid) + '">' +
        '<span class="name">' + esc(item.name) + "</span></button>"
      );
    })
    .join("");
}

/* ---------- 详情 ---------- */

export function pomoOverrideValue(key, fallback) {
  return state.pomoOverrides && state.pomoOverrides[key] !== undefined
    ? state.pomoOverrides[key]
    : fallback;
}

export function pomoPhaseValue(phase, key, fallback) {
  const overrides = state.pomoOverrides || {};
  const nested = overrides[phase] || {};
  return nested[key] !== undefined ? nested[key] : fallback;
}

export const PLAYER_SELECT = {
  root: "pomo-select",
  option: "pomo-option",
  activeClass: "is-active",
  value: "pomo-select-value",
  menu: "pomo-select-menu",
  arrow: "pomo-select-arrow",
};

export function pomoSelect(attr, options, value, disabled) {
  const rootClass = "pomo-select" + (disabled ? " is-disabled" : "");
  return renderSelectMarkup(attr, options, value, PLAYER_SELECT, rootClass);
}

export function pomoSetSelectValue(select, value, notify) {
  applySelectValue(select, value, notify, PLAYER_SELECT);
}

export function pomoCloseSelects(except) {
  closeOpenSelects(except, PLAYER_SELECT);
}

export function pomoToggleSelect(select) {
  toggleSelectOpen(select, PLAYER_SELECT);
}

export function pomoStepSelect(select, delta) {
  stepSelectOption(select, delta, PLAYER_SELECT);
}

export function pomoInitSelects() {
  document.addEventListener("click", function (event) {
    const option = event.target.closest(".pomo-option");
    if (option) {
      const select = option.closest(".pomo-select");
      if (select) {
        pomoSetSelectValue(select, option.dataset.value, true);
        pomoCloseSelects();
        // 鼠标点完把焦点还给弹窗：接着按 Enter / Esc 应该是「完成 / 取消」，
        // 而不是又把刚收起的菜单打开。
        option.blur();
      }
      return;
    }
    const select = event.target.closest(".pomo-select");
    if (select) {
      if (select.classList.contains("is-disabled")) return;
      pomoToggleSelect(select);
      return;
    }
    pomoCloseSelects();
  });

  document.addEventListener("keydown", function (event) {
    const select = event.target.closest(".pomo-select");
    if (!select) return;
    if (select.classList.contains("is-disabled")) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      pomoToggleSelect(select);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      event.stopPropagation();
      pomoStepSelect(select, event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      pomoCloseSelects();
      select.blur();
    }
  });
}

export function pomoPlaylistOptions() {
  return noneFirstOptions(pomodoroOptions().playlists, "uid", "title");
}

export function pomoAssetOptions(list) {
  return noneFirstOptions(list, "uid", "name");
}

export function pomoModeOptions() {
  return pomodoroModeOptionsFor(pomodoroOptions().duration_modes);
}

export function pomoValueOptions(prefix, values) {
  return pomodoroValueOptions(prefix, values);
}

export function pomoDetailRow(label, control) {
  return (
    '<div class="pomo-detail-row"><span class="pomo-detail-label">' + esc(label) +
    "</span>" + control + "</div>"
  );
}

/* 一个时段只有「用哪张歌单」和「按什么顺序」：歌单选「无」就是这个时段不放。 */
export function pomoPhaseBlock(selected, phase, title) {
  const config = selected[phase] || {};
  return (
    '<div class="pomo-detail-section"><h3>' + esc(title) + "</h3>" +
    pomoDetailRow(
      T("pomodoro.item.playlist"),
      pomoSelect(
        'data-pomo-phase="' + phase + '" data-pomo-override="playlist"',
        pomoPlaylistOptions(),
        pomoPhaseValue(phase, "playlist", config.playlist || "")
      )
    ) +
    pomoDetailRow(
      T("pomodoro.item.order"),
      pomoSelect(
        'data-pomo-phase="' + phase + '" data-pomo-override="order"',
        pomoValueOptions("pomodoro.order", pomodoroOptions().orders || []),
        pomoPhaseValue(phase, "order", config.order || "shuffle")
      )
    ) +
    "</div>"
  );
}

/* 左下角计时器的整体比例：范围来自后端快照（默认 20%–500%）。 */
export function pomoScaleBounds() {
  const prefs = pomodoroPreferences();
  const min = Math.round((Number(prefs.hud_scale_min) || 0.2) * 100);
  const max = Math.round((Number(prefs.hud_scale_max) || 5) * 100);
  return { min: min, max: Math.max(min + 1, max) };
}

/* 滑杆的填充按 (值 - 最小值) / 区间 算：min 不是 0 时不能直接用百分比。 */
export function pomoScaleRatio(percent) {
  const bounds = pomoScaleBounds();
  const ratio = (Number(percent) - bounds.min) / (bounds.max - bounds.min);
  return Math.min(1, Math.max(0, ratio));
}

export function pomoScaleFill(percent) {
  return Math.round(pomoScaleRatio(percent) * 1000) / 10;
}

export function pomoScaleRow() {
  const bounds = pomoScaleBounds();
  const scale = Number(pomodoroPreferences().hud_scale) || 1;
  const percent = Math.round(scale * 100);
  return (
    '<div class="pomo-detail-row"><span class="pomo-detail-label">' +
    esc(T("pomodoro.item.hud_scale")) + '</span>' +
    '<div class="pomo-scale"><input class="slider" id="pomo-hud-scale" type="range" ' +
    'min="' + bounds.min + '" max="' + bounds.max + '" step="5" value="' + percent +
    '" style="--fill: ' + pomoScaleFill(percent) + '%">' +
    '<span class="pomo-scale-value" id="pomo-hud-scale-value">' + percent +
    "%</span></div></div>"
  );
}

export function pomodoroDetailMarkup(selected) {
  const stats = selected.stats || {};
  return (
    '<div class="pomo-detail-wrap">' +
    '<header class="pomo-detail-head"><div><h1 class="pomo-detail-title">' +
    esc(selected.name) + '</h1><p class="pomo-detail-sub">' +
    esc(selected.summary || "") + " · " +
    esc(T("pomodoro.minutes", { count: selected.total_minutes || 0 })) +
    (selected.description ? " · " + esc(selected.description) : "") +
    "</p></div></header>" +
    '<div class="pomo-detail-card">' +
    pomoDetailRow(
      T("pomodoro.item.duration_mode"),
      pomoSelect(
        'data-pomo-override="duration_mode"',
        pomoModeOptions(),
        pomoOverrideValue("duration_mode", selected.duration_mode)
      )
    ) +
    pomoDetailRow(
      T("pomodoro.item.background"),
      pomoSelect(
        'data-pomo-override="background"',
        pomoAssetOptions(pomodoroOptions().backgrounds),
        pomoOverrideValue("background", selected.background || "")
      )
    ) +
    pomoDetailRow(
      T("pomodoro.item.background_mode"),
      pomoSelect(
        'data-pomo-override="background_mode"',
        pomoValueOptions("pomodoro.bg_mode", pomodoroOptions().background_modes || []),
        pomoOverrideValue("background_mode", selected.background_mode || "cover")
      )
    ) +
    pomoPhaseBlock(selected, "focus", T("pomodoro.item.focus_section")) +
    pomoPhaseBlock(selected, "rest", T("pomodoro.item.rest_section")) +
    '<div class="pomo-detail-section"><h3>' + esc(T("pomodoro.item.sound")) + "</h3>" +
    pomoDetailRow(
      T("pomodoro.item.ring"),
      pomoSelect(
        'data-pomo-override="ring"',
        pomoAssetOptions(pomodoroOptions().rings),
        pomoOverrideValue("ring", selected.ring || "")
      )
    ) +
    pomoDetailRow(
      T("pomodoro.item.environment"),
      pomoSelect(
        'data-pomo-override="environment"',
        pomoAssetOptions(pomodoroOptions().environments),
        pomoOverrideValue("environment", selected.environment || "")
      )
    ) +
    "</div>" +
    '<div class="pomo-detail-section"><h3>' + esc(T("pomodoro.item.appearance")) + "</h3>" +
    pomoDetailRow(
      T("pomodoro.item.font"),
      pomoSelect(
        'data-pomo-override="font"',
        pomoValueOptions("pomodoro.font", pomodoroOptions().fonts || []),
        pomoOverrideValue("font", selected.font || "system")
      )
    ) +
    pomoScaleRow() +
    "</div>" +
    "</div>" +
    '<div class="pomo-detail-stats">' +
    '<span>' + esc(T("pomodoro.stat.focus")) + " · " + esc(formatDuration(stats.focus_ms)) + "</span>" +
    '<span>' + esc(T("pomodoro.stat.rest")) + " · " + esc(formatDuration(stats.rest_ms)) + "</span>" +
    '<span>' + esc(T("pomodoro.stat.sessions")) + " · " + esc(String(stats.sessions || 0)) + "</span>" +
    "</div>" +
    '<div class="pomo-detail-actions">' +
    '<button class="btn primary" id="pomo-start" type="button">' + esc(T("pomodoro.start")) + "</button>" +
    '<button class="btn ghost" id="pomo-reset" type="button">' + esc(T("pomodoro.reset")) + "</button>" +
    "</div>" +
    '<p class="pomo-detail-note">' + esc(T("pomodoro.override_note")) + "</p>" +
    "</div>"
  );
}

export function renderPomodoroDetail() {
  const detail = qs("#pomodoro-detail");
  const body = qs("#now-body");
  const app = qs("#app");
  if (!detail || !body || !app) return;
  const selected = pomodoroSelected();
  const uid = selected ? selected.uid : null;
  if (uid !== state.pomoDetailUid) {
    state.pomoDetailUid = uid;
    state.pomoOverrides = {};
  }
  const view = selected ? "pomodoro" : "music";
  if (state.pomoView !== view) {
    state.pomoView = view;
    const target = selected ? detail : body;
    target.classList.remove("pomo-view-in");
    void target.offsetWidth;
    target.classList.add("pomo-view-in");
  }
  if (!selected) {
    detail.hidden = true;
    detail.innerHTML = "";
    body.hidden = false;
    app.classList.remove("pomodoro-view");
    return;
  }
  detail.hidden = false;
  body.hidden = true;
  app.classList.add("pomodoro-view");
  detail.innerHTML = pomodoroDetailMarkup(selected);
}

export function pomoOverridesPayload() {
  const selected = pomodoroSelected();
  if (!selected) return {};
  return {
    duration_mode: pomoOverrideValue("duration_mode", selected.duration_mode),
    background: pomoOverrideValue("background", selected.background || ""),
    background_mode: pomoOverrideValue("background_mode", selected.background_mode),
    ring: pomoOverrideValue("ring", selected.ring || ""),
    environment: pomoOverrideValue("environment", selected.environment || ""),
    font: pomoOverrideValue("font", selected.font),
    focus: {
      playlist: pomoPhaseValue("focus", "playlist", selected.focus.playlist || ""),
      order: pomoPhaseValue("focus", "order", selected.focus.order),
    },
    rest: {
      playlist: pomoPhaseValue("rest", "playlist", selected.rest.playlist || ""),
      order: pomoPhaseValue("rest", "order", selected.rest.order),
    },
  };
}

export function renderPomodoroView() {
  renderPomodoros();
  renderPomodoroDetail();
}
