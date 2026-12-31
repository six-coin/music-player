import { T, bindWheelVolume, esc, formatDuration, qs, state } from "../../shared.js";
import { stopPomodoroAuditionIfChanged } from "./actions-pomodoro.js";
import { formatSize, setPaneHTML } from "./core.js";
import { pomodoroAudioMarkup, pomodoroBackgroundMarkup } from "./render-pomodoro-assets.js";
import { pomodoroItemMarkup, pomodoroModeMarkup } from "./render-pomodoro-detail.js";
import { pomodoroOverviewMarkup } from "./render-pomodoro-overview.js";
import { selectMarkup } from "./ui-widgets.js";

/* 番茄分区入口：数据索引、左侧分组列表、详情分发与总渲染。 *//* 番茄分区：左侧分组列表、总览、番茄钟 / 时长模式 / 资源详情。 */
/* ---------- 数据索引 ---------- */

export function pomodoroData() {
  return (state.data && state.data.pomodoro) || {};
}

export function pomodoroItems() {
  return pomodoroData().items || [];
}

export function pomodoroModes() {
  return pomodoroData().duration_modes || [];
}

export function pomodoroBackgrounds() {
  return pomodoroData().backgrounds || [];
}

export function pomodoroRings() {
  return pomodoroData().rings || [];
}

export function pomodoroEnvironments() {
  return pomodoroData().environments || [];
}

export function pomodoroOptions() {
  return pomodoroData().options || {};
}

/* 播放记录按「新的在前」下发，这里不再排序。 */

export function pomodoroSessions() {
  return pomodoroData().sessions || [];
}

export function pomodoroItemByUid(uid) {
  return pomodoroItems().find(function (item) {
    return item.uid === uid;
  }) || null;
}

export function pomodoroModeByUid(uid) {
  return pomodoroModes().find(function (item) {
    return item.uid === uid;
  }) || null;
}

export function pomodoroBackgroundByUid(uid) {
  return pomodoroBackgrounds().find(function (item) {
    return item.uid === uid;
  }) || null;
}

export function pomodoroRingByUid(uid) {
  return pomodoroRings().find(function (item) {
    return item.uid === uid;
  }) || null;
}

export function pomodoroEnvironmentByUid(uid) {
  return pomodoroEnvironments().find(function (item) {
    return item.uid === uid;
  }) || null;
}

export function pomodoroGroupDefs() {
  return [
    {
      kind: "pomodoro",
      label: T("pomodoro.group.items"),
      items: pomodoroItems(),
      empty: T("pomodoro.empty_items"),
      add: "pomodoro",
    },
    {
      kind: "duration_mode",
      label: T("pomodoro.group.duration_modes"),
      items: pomodoroModes(),
      empty: T("pomodoro.empty_modes"),
      add: "duration_mode",
    },
    {
      kind: "background",
      label: T("pomodoro.group.backgrounds"),
      items: pomodoroBackgrounds(),
      empty: T("pomodoro.empty_backgrounds"),
      add: "background",
    },
    {
      kind: "ring",
      label: T("pomodoro.group.rings"),
      items: pomodoroRings(),
      empty: T("pomodoro.empty_rings"),
      add: "ring",
    },
    {
      kind: "environment",
      label: T("pomodoro.group.environments"),
      items: pomodoroEnvironments(),
      empty: T("pomodoro.empty_environments"),
      add: "environment",
    },
  ];
}

export function pomodoroRowSub(kind, item) {
  if (kind === "pomodoro") {
    return T("pomodoro.row.item_sub", {
      summary: item.summary || T("pomodoro.none"),
      minutes: item.total_minutes || 0,
    });
  }
  if (kind === "duration_mode") {
    return T("pomodoro.row.mode_sub", {
      summary: item.summary,
      minutes: item.total_minutes,
    });
  }
  if (kind === "background") {
    return T(item.kind === "video" ? "pomodoro.background.video" : "pomodoro.background.image") +
      " · " + formatSize(item.size);
  }
  return formatDuration(item.duration_ms) + " · " + formatSize(item.size);
}

/* 详情里的下拉框用普通尺寸（不是筛选行那种小号），菜单与框同宽。 */

export function pomoSelect(attrs, options, value, disabled) {
  return selectMarkup(attrs, options, value, "", disabled ? "is-disabled" : "");
}

/* ---------- 左侧列表 ---------- */

export function pomodoroCollapsed(kind) {
  return state.pomoCollapsed && state.pomoCollapsed[kind] === true;
}

export function renderPomodoroNav() {
  const host = qs("#pomodoro-nav");
  if (!host) return;
  const items = pomodoroItems();
  qs("#pomodoro-count").textContent = T("pomodoro.total", { count: items.length });

  const overviewActive = state.activeKind === "pomodoro_overview";
  let html =
    '<button class="pomo-overview' + (overviewActive ? " is-active" : "") +
    '" type="button" data-pomodoro-overview="1">' +
    '<span class="pomo-overview-icon" aria-hidden="true">' +
    '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/>' +
    '<rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/>' +
    '<rect x="14" y="14" width="7" height="7" rx="1.5"/></svg></span>' +
    esc(T("pomodoro.group.overview")) + "</button>";

  pomodoroGroupDefs().forEach(function (group) {
    const collapsed = pomodoroCollapsed(group.kind);
    const rows = group.items
      .map(function (item) {
        const active = state.activeKind === group.kind && state.active === item.uid;
        return (
          '<li class="pomo-row' + (active ? " is-active" : "") +
          '" draggable="true" data-pomo-row="1" data-pomo-kind="' + esc(group.kind) +
          '" data-pomo-uid="' + esc(item.uid) + '" tabindex="0">' +
          '<div class="pomo-row-body"><span class="pomo-row-name">' + esc(item.name) +
          '</span><span class="pomo-row-sub">' + esc(pomodoroRowSub(group.kind, item)) +
          "</span></div></li>"
        );
      })
      .join("");
    html +=
      '<div class="pomo-group" data-pomo-group="' + esc(group.kind) + '">' +
      '<div class="pomo-group-head">' +
      '<button class="pomo-group-toggle" type="button" data-pomo-toggle="' + esc(group.kind) +
      '" aria-expanded="' + (collapsed ? "false" : "true") + '">' +
      '<svg class="pomo-chevron' + (collapsed ? " is-collapsed" : "") +
      (state.pomoChevronTurn === group.kind
        ? collapsed
          ? " is-turning-down"
          : " is-turning-up"
        : "") +
      '" viewBox="0 0 24 24" aria-hidden="true"><path d="M9.5 5l7 7-7 7"/></svg>' +
      '<span class="pomo-group-name">' + esc(group.label) + "</span>" +
      '<span class="pomo-group-count">' + group.items.length + "</span></button>" +
      '<button class="icon-btn small pomo-group-add" type="button" data-pomo-add="' +
      esc(group.add) + '" aria-label="' + esc(T("pomodoro.add")) + '" title="' +
      esc(T("pomodoro.add")) + '">+</button></div>' +
      (collapsed
        ? ""
        : '<ul class="pomo-list">' +
          (rows || '<li class="pomo-empty">' + esc(group.empty) + "</li>") +
          "</ul>") +
      "</div>";
  });
  setPaneHTML(host, html);
  state.pomoChevronTurn = null;
}

/* ---------- 详情入口 ---------- */

export function pomodoroEmptyDetail() {
  return (
    '<div class="detail-empty">' +
    '<svg class="empty-art" viewBox="0 0 24 24" aria-hidden="true">' +
    '<path d="M12 10.4c-1.5-1.8-3.6-2.9-5.9-2.9C3.9 7.5 3 10.6 3 14c0 4.2 4 7.4 9 7.4s9-3.2 9-7.4c0-3.4-.9-6.5-3.1-6.5-2.3 0-4.4 1.1-5.9 2.9Z"/>' +
    '<path d="M12 10.2C10.9 8.1 9.1 7 6.9 6.8c.4 2.1 1.7 3.7 3.8 4.4"/>' +
    '<path d="M12 10.2c1.1-2.1 2.9-3.2 5.1-3.4-.4 2.1-1.7 3.7-3.8 4.4"/>' +
    '<path d="M12 10.2V4.9"/></svg>' +
    "<h2>" + esc(T("pomodoro.no_selection_title")) + "</h2>" +
    "<p>" + esc(T("pomodoro.no_selection_hint")) + "</p></div>"
  );
}

export function pomodoroHeader(title, sub, menuKind, uid) {
  return (
    '<header class="detail-head"><div class="detail-title"><h2>' + esc(title) +
    '</h2><div class="detail-meta"><span>' + esc(sub) + "</span></div></div>" +
    (menuKind
      ? '<div class="detail-tools"><button class="btn ghost" data-menu="pomodoro" data-pomo-menu-kind="' +
        esc(menuKind) + '" data-pomo-menu-uid="' + esc(uid) + '">' +
        esc(T("action.more")) + "</button></div>"
      : "") +
    "</header>"
  );
}

export function renderPomodoroDetail() {
  const pane = qs("#pomodoro-detail");
  if (!pane) return;
  const kind = state.activeKind;
  const uid = state.active;

  if (kind === "pomodoro_overview") {
    setPaneHTML(pane, pomodoroOverviewMarkup());
    return;
  }
  if (kind === "pomodoro" && uid) {
    const item = pomodoroItemByUid(uid);
    if (item) {
      setPaneHTML(pane, pomodoroItemMarkup(item));
      return;
    }
  }
  if (kind === "duration_mode" && uid) {
    const mode = pomodoroModeByUid(uid);
    if (mode) {
      setPaneHTML(pane, pomodoroModeMarkup(mode));
      return;
    }
  }
  if (kind === "background" && uid) {
    const background = pomodoroBackgroundByUid(uid);
    if (background) {
      setPaneHTML(pane, pomodoroBackgroundMarkup(background));
      return;
    }
  }
  if ((kind === "ring" || kind === "environment") && uid) {
    const asset = kind === "ring" ? pomodoroRingByUid(uid) : pomodoroEnvironmentByUid(uid);
    if (asset) {
      setPaneHTML(pane, pomodoroAudioMarkup(asset, kind));
      return;
    }
  }
  setPaneHTML(pane, pomodoroEmptyDetail());
}

/* ---------- 总渲染 ---------- */

/* 渲染只负责把 HTML 放进面板；停掉过期的内嵌试听、给新出现的音量滑杆绑滚轮
   这类副作用集中在这里，避免纯拼 HTML 的代码顺手改全局状态。 */
export function bindPomodoroDetailControls() {
  const kind = state.activeKind;
  if ((kind === "ring" || kind === "environment") && state.active) {
    const pane = qs("#pomodoro-detail");
    if (pane) bindWheelVolume(pane.querySelector("[data-pomo-audition-volume]"));
  }
}

export function renderPomodoros() {
  stopPomodoroAuditionIfChanged(state.activeKind, state.active);
  renderPomodoroNav();
  renderPomodoroDetail();
  bindPomodoroDetailControls();
}
