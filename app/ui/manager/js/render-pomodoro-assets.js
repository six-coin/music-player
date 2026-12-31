import { T, esc, formatDuration } from "../../shared.js";
import { formatSize, snapshotDefaults } from "./core.js";
import { pomoDescriptionField, pomoField } from "./render-pomodoro-detail.js";
import { pomodoroHeader } from "./render-pomodoro.js";
import { settingValue } from "./render-settings.js";

/* 番茄分区资源详情：背景、提示音与环境音。 */
export function pomodoroBackgroundMarkup(background) {
  const preview = background.exists
    ? background.kind === "video"
      ? '<video src="' + esc(background.url) + '" controls muted preload="metadata"></video>'
      : '<img src="' + esc(background.url) + '" alt="">'
    : '<p class="row-empty">' + esc(T("pomodoro.background.missing")) + "</p>";
  return (
    pomodoroHeader(
      background.name,
      T(background.kind === "video" ? "pomodoro.background.video" : "pomodoro.background.image") +
        " · " + formatSize(background.size),
      "background",
      background.uid
    ) +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.basic")) + "</h3>" +
    pomoField(
      T("pomodoro.asset.name"),
      '<input class="input" id="pomodoro-asset-name" value="' + esc(background.name) +
        '" maxlength="120" data-pomo-asset-name="' + esc(background.uid) +
        '" data-pomo-asset-kind="background">'
    ) +
    pomoDescriptionField(
      "pomodoro-asset-description",
      background.description,
      'data-pomo-asset-description="' + esc(background.uid) +
        '" data-pomo-asset-kind="background"'
    ) +
    "</section>" +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.background.preview")) +
    '</h3><div class="pomo-preview">' + preview + "</div></section>" +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.asset.info")) + "</h3>" +
    pomoField(
      T("pomodoro.asset.format"),
      '<span class="path-text">' +
        esc(
          T(
            background.kind === "video"
              ? "pomodoro.background.video"
              : "pomodoro.background.image"
          )
        ) +
        "</span>"
    ) +
    (background.kind === "video"
      ? pomoField(
          T("pomodoro.asset.dimensions"),
          '<span class="path-text">' + background.width + " × " + background.height + "</span>"
        )
      : "") +
    pomoField(
      T("pomodoro.asset.duration"),
      '<span class="path-text">' + esc(formatDuration(background.duration_ms)) + "</span>"
    ) +
    pomoField(
      T("pomodoro.asset.size"),
      '<span class="path-text">' + esc(formatSize(background.size)) + "</span>"
    ) +
    pomoField(T("pomodoro.asset.file"), '<span class="path-text">' + esc(background.file) + "</span>") +
    "</section>"
  );
}

export function pomodoroAuditionMarkup(asset) {
  const configured = Number(settingValue("audition.volume"));
  const volume = Number.isFinite(configured) ? Math.min(1, Math.max(0, configured)) : (snapshotDefaults().audition_volume ?? 0.2);
  return (
    '<div class="pomo-audition" data-pomo-audition="1" data-audition-url="' + esc(asset.url) +
    '" data-audition-uid="' + esc(asset.uid) + '">' +
    '<button class="icon-btn pomo-audition-toggle" type="button" data-pomo-audition-toggle="1" ' +
    'data-playing="false" aria-label="' + esc(T("pomodoro.audition.play")) + '">' +
    '<svg class="icon-play" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>' +
    '<svg class="icon-pause" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4h4v16H7zM13 4h4v16h-4z"/></svg>' +
    "</button>" +
    '<span class="pomo-audition-time" data-pomo-audition-current>0:00</span>' +
    '<input class="range pomo-audition-seek" type="range" min="0" max="1000" value="0" ' +
    'data-pomo-audition-seek="1" aria-label="' + esc(T("pomodoro.audition.seek")) + '">' +
    '<span class="pomo-audition-time" data-pomo-audition-total>' +
    esc(formatDuration(asset.duration_ms)) + "</span>" +
    '<input class="range pomo-audition-vol" type="range" min="0" max="100" step="1" value="' +
    Math.round(volume * 100) +
    '" data-pomo-audition-volume="1" aria-label="' +
    esc(T("pomodoro.audition.volume")) + '">' +
    "</div>"
  );
}

export function pomodoroAudioMarkup(asset, kind) {
  const title = T(kind === "ring" ? "pomodoro.group.rings" : "pomodoro.group.environments");
  return (
    pomodoroHeader(asset.name, title + " · " + formatDuration(asset.duration_ms), kind, asset.uid) +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.item.basic")) + "</h3>" +
    pomoField(
      T("pomodoro.asset.name"),
      '<input class="input" id="pomodoro-asset-name" value="' + esc(asset.name) +
        '" maxlength="120" data-pomo-asset-name="' + esc(asset.uid) +
        '" data-pomo-asset-kind="' + esc(kind) + '">'
    ) +
    pomoDescriptionField(
      "pomodoro-asset-description",
      asset.description,
      'data-pomo-asset-description="' + esc(asset.uid) +
        '" data-pomo-asset-kind="' + esc(kind) + '"'
    ) +
    "</section>" +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.audition.title")) +
    '</h3><div class="pomo-audition-host" id="pomodoro-audition-host">' +
    (asset.exists ? pomodoroAuditionMarkup(asset) : '<p class="row-empty">' +
      esc(T("pomodoro.asset.missing")) + "</p>") +
    "</div></section>" +
    '<section class="card"><h3 class="card-title">' + esc(T("pomodoro.asset.info")) + "</h3>" +
    pomoField(T("pomodoro.asset.format"), '<span class="path-text">' + esc(asset.ext) + "</span>") +
    pomoField(
      T("pomodoro.asset.duration"),
      '<span class="path-text">' + esc(formatDuration(asset.duration_ms)) + "</span>"
    ) +
    pomoField(
      T("pomodoro.asset.size"),
      '<span class="path-text">' + esc(formatSize(asset.size)) + "</span>"
    ) +
    pomoField(T("pomodoro.asset.file"), '<span class="path-text">' + esc(asset.file) + "</span>") +
    "</section>"
  );
}

/* ---------- 总渲染 ---------- */
