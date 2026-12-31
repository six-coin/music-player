import { T, esc, formatDuration, noneFirstOptions, pomodoroModeOptionsFor, pomodoroValueOptions } from "../../shared.js";
import { formatDate, pomodoroLimit } from "./core.js";
import { pomodoroStatCard } from "./render-pomodoro-overview.js";
import { pomoSelect, pomodoroBackgrounds, pomodoroEnvironments, pomodoroHeader, pomodoroModes, pomodoroOptions, pomodoroRings } from "./render-pomodoro.js";

/* 番茄分区详情：番茄钟条目与时长模式。 */
export function pomoField(label, control, hint) {
  return (
    '<div class="field-row"><span class="field-label">' + esc(label) + "</span>" +
    '<div class="field-body">' + control +
    (hint ? '<p class="detail-hint">' + esc(hint) + "</p>" : "") + "</div></div>"
  );
}

export function pomoPlaylistOptions() {
  return noneFirstOptions(pomodoroOptions().playlists, "uid", "title");
}

export function pomoBackgroundOptions() {
  return noneFirstOptions(pomodoroBackgrounds(), "uid", "name");
}

export function pomoRingOptions() {
  return noneFirstOptions(pomodoroRings(), "uid", "name");
}

export function pomoEnvironmentOptions() {
  return noneFirstOptions(pomodoroEnvironments(), "uid", "name");
}

export function pomoModeOptions() {
  return pomodoroModeOptionsFor(pomodoroModes());
}

export function pomoValueOptions(prefix, values) {
  return pomodoroValueOptions(prefix, values);
}

/* 描述：番茄钟、时长模式、背景、提示音、环境音共用同一个文本域，
   逐字符触发、420 ms 防抖后写盘。 */

export function pomoDescriptionField(id, value, attrs) {
  return pomoField(
    T("pomodoro.item.description"),
    '<textarea class="input textarea" id="' + id + '" maxlength="2000" placeholder="' +
      esc(T("pomodoro.item.description_placeholder")) + '" ' + attrs + ">" +
      esc(value || "") + "</textarea>"
  );
}

/* 一个时段只有「用哪张歌单」和「按什么顺序」：歌单选「无」就是不放，
   不再单独存一个开关——省掉「开着播放却没选歌单」这种空转状态。 */

export function pomoPhaseCard(item, phase, title) {
  const config = item[phase] || {};
  return (
    '<section class="card"><h3 class="card-title">' + esc(title) + "</h3>" +
    pomoField(
      T("pomodoro.item.playlist"),
      pomoSelect(
        'data-pomo-phase="' + phase + '" data-pomo-field="playlist"',
        pomoPlaylistOptions(),
        config.playlist || ""
      )
    ) +
    pomoField(
      T("pomodoro.item.order"),
      pomoSelect(
        'data-pomo-phase="' + phase + '" data-pomo-field="order"',
        pomoValueOptions("pomodoro.order", pomodoroOptions().orders || []),
        config.order || "shuffle"
      )
    ) +
    "</section>"
  );
}

export function pomodoroItemMarkup(item) {
  const modeOptions = pomoModeOptions();
  const backgroundOptions = pomoBackgroundOptions();
  return (
    pomodoroHeader(
      item.name,
      T("pomodoro.row.item_sub", {
        summary: item.summary || T("pomodoro.none"),
        minutes: item.total_minutes || 0,
      }),
      "pomodoro",
      item.uid
    ) +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.basic")) + "</h3>" +
    pomoField(
      T("pomodoro.item.name"),
      '<input class="input" id="pomodoro-name" value="' + esc(item.name) +
        '" maxlength="120" data-pomo-name="' + esc(item.uid) + '">'
    ) +
    pomoDescriptionField(
      "pomodoro-description",
      item.description,
      'data-pomo-description="' + esc(item.uid) + '"'
    ) +
    "</section>" +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.timing")) + "</h3>" +
    pomoField(
      T("pomodoro.item.duration_mode"),
      pomoSelect(
        'data-pomo-field="duration_mode"',
        modeOptions,
        item.duration_mode || ""
      ),
      item.summary ? T("pomodoro.item.mode_hint", { summary: item.summary }) : ""
    ) +
    "</section>" +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.background")) +
    "</h3>" +
    pomoField(
      T("pomodoro.item.background"),
      pomoSelect(
        'data-pomo-field="background"',
        backgroundOptions,
        item.background || ""
      )
    ) +
    pomoField(
      T("pomodoro.item.background_mode"),
      pomoSelect(
        'data-pomo-field="background_mode"',
        pomoValueOptions("pomodoro.bg_mode", pomodoroOptions().background_modes || []),
        item.background_mode || "cover"
      )
    ) +
    "</section>" +
    pomoPhaseCard(item, "focus", T("pomodoro.item.focus_section")) +
    pomoPhaseCard(item, "rest", T("pomodoro.item.rest_section")) +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.sound")) + "</h3>" +
    pomoField(
      T("pomodoro.item.ring"),
      pomoSelect('data-pomo-field="ring"', pomoRingOptions(), item.ring || "")
    ) +
    pomoField(
      T("pomodoro.item.environment"),
      pomoSelect(
        'data-pomo-field="environment"',
        pomoEnvironmentOptions(),
        item.environment || ""
      ),
      T("pomodoro.item.environment_hint")
    ) +
    "</section>" +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.appearance")) +
    "</h3>" +
    pomoField(
      T("pomodoro.item.font"),
      pomoSelect(
        'data-pomo-field="font"',
        pomoValueOptions("pomodoro.font", pomodoroOptions().fonts || []),
        item.font || "system"
      )
    ) +
    "</section>" +
    pomodoroStatsCard(item.stats)
  );
}

export function pomodoroStatsCard(stats) {
  const data = stats || {};
  return (
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.stats")) +
    '</h3><div class="pomo-stat-grid pomo-stat-grid--small">' +
    pomodoroStatCard(formatDuration(data.focus_ms), T("pomodoro.stat.focus")) +
    pomodoroStatCard(formatDuration(data.rest_ms), T("pomodoro.stat.rest")) +
    pomodoroStatCard(formatDuration(data.total_ms), T("pomodoro.stat.total")) +
    pomodoroStatCard(String(data.sessions || 0), T("pomodoro.stat.sessions")) +
    "</div>" +
    '<p class="detail-hint">' +
    esc(
      data.last_used_at
        ? T("pomodoro.stat.last_used", { time: formatDate(data.last_used_at) })
        : T("pomodoro.never_used")
    ) +
    "</p></section>"
  );
}

/* ---------- 时长模式详情 ---------- */

export function pomoModeSegmentRow(index, minutes, focus) {
  const segmentRange = pomodoroLimit("segment_minutes", [1, 180]);
  return (
    '<div class="pomo-seg-row" data-pomo-segment-row="1" data-pomo-segment="' + index + '">' +
    '<span class="pomo-seg-type' + (focus ? " is-focus" : "") + '">' +
    esc(T(focus ? "pomodoro.mode.focus" : "pomodoro.mode.rest")) + "</span>" +
    '<input class="input pomo-seg-input" type="number" min="' + segmentRange[0] +
    '" max="' + segmentRange[1] + '" step="1" value="' +
    minutes + '" data-pomo-segment-minutes="' + index + '">' +
    '<span class="pomo-seg-unit">' + esc(T("pomodoro.mode.minutes")) + "</span>" +
    "</div>"
  );
}

/* 时长模式只支持奇数段：每一轮是「专注 + 休息」，最后一轮只有专注。
   顺序固定交替，拖拽手柄没有意义，所以这里按轮分组：整轮增删、每段改分钟数。 */

export function pomodoroModeMarkup(mode) {
  const segments = mode.segments || [];
  const rounds = Math.max(1, Math.ceil(segments.length / 2));
  const blocks = [];
  for (let round = 0; round < rounds; round += 1) {
    const focusIndex = round * 2;
    const restIndex = focusIndex + 1;
    const rows = [pomoModeSegmentRow(focusIndex, segments[focusIndex], true)];
    if (restIndex < segments.length) {
      rows.push(pomoModeSegmentRow(restIndex, segments[restIndex], false));
    }
    blocks.push(
      '<div class="pomo-round" data-pomo-round="' + round + '">' +
        '<div class="pomo-round-head"><span class="pomo-round-title">' +
        esc(T("pomodoro.mode.round", { index: round + 1 })) + "</span>" +
        (rounds > 1
          ? '<button class="icon-btn pomo-round-remove" type="button" data-pomo-remove-round="' +
            round + '" aria-label="' + esc(T("pomodoro.mode.remove_round")) + '" title="' +
            esc(T("pomodoro.mode.remove_round")) + '">×</button>'
          : "") +
        "</div>" +
        '<div class="pomo-round-rows">' + rows.join("") + "</div>" +
        "</div>"
    );
  }
  const canAdd = segments.length + 2 <= pomodoroLimit("mode_segments", [1, 99])[1];
  return (
    pomodoroHeader(
      mode.name,
      T("pomodoro.row.mode_sub", { summary: mode.summary, minutes: mode.total_minutes }),
      "duration_mode",
      mode.uid
    ) +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.basic")) + "</h3>" +
    pomoField(
      T("pomodoro.mode.name"),
      '<input class="input" id="pomodoro-mode-name" value="' + esc(mode.name) +
        '" maxlength="120" data-pomo-mode-name="' + esc(mode.uid) + '">'
    ) +
    pomoDescriptionField(
      "pomodoro-mode-description",
      mode.description,
      'data-pomo-mode-description="' + esc(mode.uid) + '"'
    ) +
    "</section>" +
    '<section class="card"><div class="card-tools"><h3 class="card-title">' +
    esc(T("pomodoro.mode.segments")) + " · " +
    esc(T("pomodoro.mode.total", { minutes: mode.total_minutes })) +
    '</h3><button class="btn soft small" type="button" data-pomo-add-round="1"' +
    (canAdd ? "" : " disabled") + ">" +
    esc(T("pomodoro.mode.add_round")) + "</button></div>" +
    '<div class="pomo-seg-list">' + blocks.join("") + "</div>" +
    '<p class="detail-hint">' + esc(T("pomodoro.mode.segments_hint")) + "</p></section>"
  );
}

/* ---------- 资源详情 ---------- */
