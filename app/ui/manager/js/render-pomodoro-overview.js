import { T, esc, formatDuration } from "../../shared.js";
import { formatDate, formatDateTime } from "./core.js";
import { pomodoroData, pomodoroItemByUid, pomodoroSessions } from "./render-pomodoro.js";

/* 番茄分区总览：统计卡片、最近使用/编辑与播放记录。 */
export function pomodoroStatCard(value, label) {
  return (
    '<div class="pomo-stat"><span class="pomo-stat-value">' + esc(value) +
    '</span><span class="pomo-stat-label">' + esc(label) + "</span></div>"
  );
}

export function pomodoroRecentRows(rows, edited) {
  if (!rows.length) {
    return '<li class="row-empty">' + esc(T("pomodoro.overview.empty_recent")) + "</li>";
  }
  return rows
    .map(function (row) {
      const sub = edited
        ? T("pomodoro.overview.edited_at", { time: formatDate(row.updated_at) })
        : T("pomodoro.overview.used_time", {
            focus: formatDuration(row.stats.focus_ms),
            total: formatDuration(row.stats.total_ms),
          });
      return (
        '<li class="row is-clickable" data-pomo-goto="' + esc(row.uid) + '" tabindex="0">' +
        '<div class="row-body"><span class="row-title">' + esc(row.name) +
        '</span><span class="row-sub">' + esc(row.summary || "") + " · " + esc(sub) +
        "</span></div></li>"
      );
    })
    .join("");
}

/* 播放记录：一条一行。番茄钟被删掉以后记录还在，这时直接显示记录里的 uid。 */

export function pomodoroSessionRows(rows) {
  if (!rows.length) {
    return '<li class="row-empty">' + esc(T("pomodoro.overview.empty_sessions")) + "</li>";
  }
  return rows
    .map(function (row) {
      const item = pomodoroItemByUid(row.uid);
      const range = T("pomodoro.overview.session_range", {
        start: formatDateTime(row.started_at),
        end: formatDateTime(row.ended_at),
      });
      const times = T("pomodoro.overview.session_times", {
        focus: formatDuration(row.focus_ms),
        rest: formatDuration(row.rest_ms),
      });
      return (
        '<li class="row"><div class="row-body"><span class="row-title">' +
        esc(item ? item.name : row.uid) +
        '</span><span class="row-sub">' + esc(range) + " · " + esc(times) +
        "</span></div></li>"
      );
    })
    .join("");
}

export function pomodoroSessionsCard() {
  const rows = pomodoroSessions();
  return (
    '<section class="card"><div class="card-tools"><h3 class="card-title">' +
    esc(T("pomodoro.overview.sessions")) + '</h3><span class="row-time">' +
    esc(T("pomodoro.overview.sessions_count", { count: rows.length })) + "</span></div>" +
    '<ul class="rows rows--flush">' + pomodoroSessionRows(rows) + "</ul></section>"
  );
}

export function pomodoroOverviewMarkup() {
  const data = pomodoroData();
  const overview = data.overview || {};
  const total = overview.total || {};
  const counts = overview.counts || {};
  const recentUsed = overview.recent_used || [];
  const recentEdited = overview.recent_edited || [];
  return (
    '<header class="detail-head"><div class="detail-title"><h2>' +
    esc(T("pomodoro.overview.title")) + '</h2><div class="detail-meta"><span>' +
    esc(T("pomodoro.overview.sub")) + "</span></div></div></header>" +
    '<section class="card"><div class="pomo-stat-grid">' +
    pomodoroStatCard(formatDuration(total.total_ms), T("pomodoro.stat.total")) +
    pomodoroStatCard(formatDuration(total.focus_ms), T("pomodoro.stat.focus")) +
    pomodoroStatCard(formatDuration(total.rest_ms), T("pomodoro.stat.rest")) +
    pomodoroStatCard(String(total.sessions || 0), T("pomodoro.stat.sessions")) +
    "</div></section>" +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.overview.counts")) +
    '</h3><div class="pomo-count-grid">' +
    '<span>' + esc(T("pomodoro.group.items")) + " · " + (counts.items || 0) + "</span>" +
    '<span>' + esc(T("pomodoro.group.duration_modes")) + " · " + (counts.duration_modes || 0) + "</span>" +
    '<span>' + esc(T("pomodoro.group.backgrounds")) + " · " + (counts.backgrounds || 0) + "</span>" +
    '<span>' + esc(T("pomodoro.group.rings")) + " · " + (counts.rings || 0) + "</span>" +
    '<span>' + esc(T("pomodoro.group.environments")) + " · " + (counts.environments || 0) + "</span>" +
    "</div></section>" +
    '<section class="card"><div class="card-heading"><h3 class="card-title">' +
    esc(T("pomodoro.overview.recent_used")) + "</h3></div>" +
    '<ul class="rows rows--flush">' + pomodoroRecentRows(recentUsed, false) + "</ul></section>" +
    '<section class="card"><div class="card-heading"><h3 class="card-title">' +
    esc(T("pomodoro.overview.recent_edited")) + "</h3></div>" +
    '<ul class="rows rows--flush">' + pomodoroRecentRows(recentEdited, true) + "</ul></section>" +
    // 记录会一直变长，放在最后：上面的统计不用滚很久才看得到。
    pomodoroSessionsCard()
  );
}

/* ---------- 番茄钟详情 ---------- */
