import { T, esc, state } from "../../shared.js";
import { adaptationRange, pomodoroLimit, snapshotDefaults, snapshotLimits } from "./core.js";
import { adaptRow } from "./render-playlists.js";
import { settingsCard, settingsKeys, settingsRow, switchMarkup } from "./render-settings.js";
import { percent } from "./stats.js";
import { selectMarkup } from "./ui-widgets.js";

/* 设置页各分页：通用、音乐库管理器、轻量播放器、播放器与番茄钟节奏参数。 */
export function settingsGeneral() {
  const common = (state.data.settings && state.data.settings.common) || {};
  const adapt = common.adaptation || {};

  const themes = [
    ["light", T("settings.theme_light")],
    ["dark", T("settings.theme_dark")],
  ];
  const themeSeg =
    '<div class="seg" id="theme-seg">' +
    themes
      .map(function (item) {
        return (
          '<button class="seg-item' + (common.theme === item[0] ? " is-active" : "") +
          '" type="button" data-theme-value="' + item[0] + '">' + esc(item[1]) + "</button>"
        );
      })
      .join("") +
    "</div>";

  const windowRange = adaptationRange("window");
  const minPlaysRange = adaptationRange("min_plays");
  const baseRange = adaptationRange("base");
  const skipRange = adaptationRange("skip_percent");
  const retentionRange = snapshotLimits().log_retention_days || [1, 365];
  const defaultRetention = snapshotDefaults().log_retention_days ?? 30;
  const defaultBasePercent = snapshotDefaults().base_percent ?? 95;

  const adaptRow = function (key, label, unit, min, max, step, value) {
    return settingsRow(
      label,
      T("adaptation." + key + "_hint") + " · " + T("adaptation.range", { min: min, max: max }),
      '<input class="input" type="number" data-default="' + key + '" value="' +
        esc(value) + '" min="' + min + '" max="' + max + '" step="' + step +
        '" style="width:110px"><span class="adapt-unit">' + esc(unit) + "</span>"
    );
  };

  // 语言名用各自的语言书写，所以中文界面里也会看到 English (United States)。
  // 语言一多，排成一排按钮会把一行撑得很长，所以换成自绘下拉框。
  const languages = (state.data && state.data.languages) || [];
  const currentLanguage = (state.data && state.data.language) || "";
  const languageSelect = languages.length
    ? selectMarkup(
        "data-language-select",
        languages.map(function (item) {
          return { value: item.code, label: item.name };
        }),
        currentLanguage,
        "",
        "select-language"
      )
    : '<span class="path-text">' + esc(currentLanguage) + "</span>";

  // 级别用与语言同一套分段控件：四个值，点一下就切，不用展开菜单。
  const logLevels = [
    ["DEBUG", T("settings.log_level_debug")],
    ["INFO", T("settings.log_level_info")],
    ["WARNING", T("settings.log_level_warning")],
    ["ERROR", T("settings.log_level_error")],
  ];
  const currentLevel = common.log_level || "INFO";
  const logLevelSeg =
    '<div class="seg" id="log-level-seg">' +
    logLevels
      .map(function (item) {
        return (
          '<button class="seg-item' + (item[0] === currentLevel ? " is-active" : "") +
          '" type="button" data-log-level="' + item[0] + '">' + esc(item[1]) + "</button>"
        );
      })
      .join("") +
    "</div>";

  return (
    settingsCard(
      T("settings.appearance"),
      settingsRow(T("settings.theme"), T("settings.theme_hint"), themeSeg) +
        settingsRow(T("settings.language"), T("settings.language_hint"), languageSelect)
    ) +
    settingsCard(
      T("settings.adaptation_defaults"),
      adaptRow(
        "window",
        T("adaptation.window"),
        T("adaptation.times"),
        windowRange.min,
        windowRange.max,
        1,
        adapt.window
      ) +
        adaptRow(
          "min_plays",
          T("adaptation.min_plays"),
          T("adaptation.times"),
          minPlaysRange.min,
          minPlaysRange.max,
          1,
          adapt.min_plays
        ) +
        adaptRow(
          "base",
          T("adaptation.base"),
          T("adaptation.percent"),
          baseRange.min,
          baseRange.max,
          1,
          Math.round((adapt.base === undefined ? defaultBasePercent / 100 : adapt.base) * 100)
        ) +
        adaptRow(
          "skip_percent",
          T("adaptation.skip_percent"),
          T("adaptation.percent"),
          skipRange.min,
          skipRange.max,
          1,
          adapt.skip_percent
        ),
      T("settings.adaptation_hint")
    ) +
    settingsCard(
      T("settings.playback_section"),
      settingsRow(
        T("settings.record_total_plays"),
        T("settings.record_total_plays_hint"),
        switchMarkup(
          'data-setting-switch="common.record_total_plays"',
          common.record_total_plays !== false,
          T("settings.record_total_plays")
        )
      )
    ) +
    settingsPomodoro() +
    settingsCard(
      T("settings.logs_section"),
      settingsRow(T("settings.log_level"), T("settings.log_level_hint"), logLevelSeg) +
        settingsRow(
          T("settings.log_cleanup"),
          T("settings.log_cleanup_hint"),
          switchMarkup(
            'data-setting-switch="common.log_cleanup"',
            common.log_cleanup !== false,
            T("settings.log_cleanup")
          )
        ) +
        settingsRow(
          T("settings.log_retention_days"),
          T("settings.log_retention_days_hint"),
          '<input class="input" id="log-retention-days" type="number" value="' +
            esc(
              common.log_retention_days === undefined
                ? defaultRetention
                : common.log_retention_days
            ) +
            '" min="' + retentionRange[0] + '" max="' + retentionRange[1] +
            '" step="1" style="width:110px">' +
            '<span class="adapt-unit">' + esc(T("settings.days")) + "</span>"
        ),
      T("settings.logs_hint")
    )
  );
}

/* ---------- 番茄钟 ---------- */

/* 一轮番茄钟的四个节奏参数与计时器大小。它们存在 pomodoro.json 的
   preferences 里（只有播放器读），但对用户来说就是「播放时怎么表现」，
   所以和音量、播放模式一起放在通用页。 */

export function settingsPomodoro() {
  const prefs = (state.data.pomodoro && state.data.pomodoro.preferences) || {};
  const seconds = T("pomodoro.seconds");
  const rangeHint = function (max) {
    return T("adaptation.range", { min: 0, max: max });
  };
  // 秒在界面上填，存的是毫秒；比例按百分比显示，存的是 0–1 的小数。
  const numberRow = function (key, label, hint, value, max, toMs) {
    return settingsRow(
      label,
      hint + " · " + rangeHint(max),
      '<input class="input" type="number" min="0" max="' + max + '" step="1" value="' +
        value + '" data-pomo-pref="' + key + '"' + (toMs ? ' data-pomo-seconds="1"' : "") +
        ' style="width:110px"><span class="adapt-unit">' + esc(seconds) + "</span>"
    );
  };
  const hudPercent = Math.round((Number(prefs.hud_scale) || 1) * 100);
  const duckPercent = Math.round((Number(prefs.duck_ratio) || 0) * 100);
  const duckMax = Math.round((prefs.duck_ratio_max || 0.5) * 100);

  return settingsCard(
    T("settings.pomodoro_section"),
    numberRow(
      "prep_seconds",
      T("pomodoro.pref.prep"),
      T("pomodoro.pref.prep_hint"),
      prefs.prep_seconds || 0,
      prefs.prep_seconds_max || 300,
      false
    ) +
      numberRow(
        "duck_ms",
        T("pomodoro.pref.duck"),
        T("pomodoro.pref.duck_hint"),
        Math.round((prefs.duck_ms || 0) / 1000),
        Math.round((prefs.duck_ms_max || 30000) / 1000),
        true
      ) +
      settingsRow(
        T("pomodoro.pref.duck_ratio"),
        T("pomodoro.pref.duck_ratio_hint") + " · " + rangeHint(duckMax + "%"),
        '<div class="volume-line"><input class="range" type="range" min="0" max="' + duckMax +
          '" step="1" value="' + duckPercent + '" data-pomo-pref="duck_ratio" ' +
          'data-pomo-percent="1"><span class="volume-value" data-pomo-pref-value="duck_ratio">' +
          duckPercent + "%</span></div>"
      ) +
      numberRow(
        "fade_in_ms",
        T("pomodoro.pref.fade_in"),
        T("pomodoro.pref.fade_in_hint"),
        Math.round((prefs.fade_in_ms || 0) / 1000),
        Math.round((prefs.fade_in_ms_max || 10000) / 1000),
        true
      ) +
      settingsRow(
        T("pomodoro.pref.record_minutes"),
        T("pomodoro.pref.record_minutes_hint") + " · " +
          rangeHint(prefs.record_minutes_max || 180),
        '<input class="input" type="number" min="0" max="' + (prefs.record_minutes_max || 180) +
          '" step="1" value="' + (prefs.record_minutes || 0) +
          '" data-pomo-pref="record_minutes" style="width:110px">' +
          '<span class="adapt-unit">' + esc(T("pomodoro.minutes_unit")) + "</span>"
      ) +
      settingsRow(
        T("pomodoro.item.hud_scale"),
        T("pomodoro.item.hud_scale_hint"),
        '<div class="volume-line"><input class="range" type="range" min="' +
          pomodoroLimit("hud_scale_percent", [20, 500])[0] + '" max="' +
          pomodoroLimit("hud_scale_percent", [20, 500])[1] + '" step="5" value="' + hudPercent +
          '" data-pomo-pref="hud_scale" data-pomo-percent="1">' +
          '<span class="volume-value" data-pomo-pref-value="hud_scale">' +
          hudPercent + "%</span></div>"
      ),
    T("pomodoro.pref.hint")
  );
}

export function settingsImport() {
  const section = (state.data.settings && state.data.settings.import) || {};
  const status = state.data.status || {};
  const ffmpegStatus = status.ffmpeg || { available: false, path: "" };
  const probeStatus = status.ffprobe || { available: false, path: "" };

  const statusLine = function (info, label) {
    return (
      '<span class="status-dot' + (info.available ? " is-ok" : "") + '"></span>' +
      esc(info.available ? T("settings.detected") : T("settings.not_detected")) +
      (info.path ? '<span class="path-text">' + esc(info.path) + "</span>" : "")
    );
  };

  return (
    settingsCard(
      T("settings.import_section"),
      settingsRow(
        T("settings.import_dir"),
        T("settings.import_dir_hint"),
        '<input class="input" id="import-dir" value="' + esc(section.dir || "") +
          '" placeholder="' + esc(T("settings.import_dir_placeholder")) + '">' +
          '<button class="btn ghost small" data-action="browse_import_dir">' +
          esc(T("action.browse")) + "</button>" +
          '<button class="btn ghost small" data-action="clear_import_dir">' +
          esc(T("action.clear_field")) + "</button>"
      )
    ) +
    settingsCard(
      T("settings.ffmpeg"),
      settingsRow(T("settings.ffmpeg_binary"), "", statusLine(ffmpegStatus)) +
        settingsRow(T("settings.ffprobe_binary"), "", statusLine(probeStatus)) +
        '<div class="settings-actions"><button class="btn ghost small" ' +
        'data-action="refresh_status">' + esc(T("settings.refresh")) + "</button></div>"
    )
  );
}

export function settingsSimple() {
  const section = (state.data.settings && state.data.settings.simple) || {};
  return (
    settingsCard(
      T("settings.simple_section"),
      settingsRow(
          T("settings.play_order"),
          T("settings.simple_order_hint"),
          selectMarkup(
            'data-setting-select="simple.order"',
            [
              { value: "shuffle", label: T("settings.order_shuffle") },
              { value: "list_loop", label: T("settings.order_list_loop") },
            ],
            section.order || "shuffle",
            ""
          )
        ) +
        settingsRow(
          T("settings.default_playlist"),
          T("settings.default_playlist_hint"),
          '<button class="btn ghost small" data-action="goto_default">' +
            esc(T("settings.goto")) + "</button>"
        ),
      T("settings.simple_hint")
    ) + settingsKeys("simple")
  );
}

export function settingsPlayer() {
  const section = (state.data.settings && state.data.settings.player) || {};
  const volume = Math.round((section.volume === undefined ? (snapshotDefaults().player_volume ?? 0.2) : section.volume) * 100);

  return (
    settingsCard(
      T("settings.player_section"),
      settingsRow(
        T("settings.volume"),
        T("settings.volume_hint"),
        '<div class="volume-line"><input class="range" id="player-volume" type="range" ' +
          'min="0" max="100" step="1" value="' + volume + '">' +
          '<span class="volume-value" id="player-volume-value">' + volume + "%</span></div>"
      ) +
        settingsRow(
          T("settings.play_order"),
          T("settings.player_order_hint"),
          selectMarkup(
            'data-setting-select="player.order"',
            [
              { value: "shuffle", label: T("settings.order_shuffle") },
              { value: "list_loop", label: T("settings.order_list_loop") },
              { value: "repeat_one", label: T("settings.order_repeat_one") },
            ],
            section.order || "shuffle",
            ""
          )
        ) +
        settingsRow(
          T("settings.remember_progress"),
          T("settings.remember_progress_hint"),
          switchMarkup(
            'data-setting-switch="player.remember_progress"',
            section.remember_progress !== false,
            T("settings.remember_progress")
          )
        )
    ) + settingsKeys("player")
  );
}

/* 「音乐库管理器」页：只属于管理器的几件事——试听、导入、维护。
   维护卡片里放完整性检查、孤儿文件、统计与目录，还有调试状态。 */

export function settingsManager() {
  const data = state.data || {};
  const audition = (data.settings || {}).audition || {};
  const auditionVolume = Math.round((audition.volume ?? snapshotDefaults().audition_volume ?? 0.2) * 100);
  const debugOn = ((data.settings || {}).common || {}).debug === true;

  return (
    settingsCard(
      T("settings.audition"),
      settingsRow(
        T("settings.audition_volume"),
        T("settings.audition_volume_hint"),
        '<div class="volume-line"><input class="range" id="audition-default" type="range" ' +
          'min="0" max="100" step="1" value="' + auditionVolume + '">' +
          '<span class="volume-value" id="audition-default-value">' + auditionVolume + "%</span></div>"
      )
    ) +
    settingsImport() +
    settingsCard(
      T("settings.maintenance_section"),
      settingsRow(
        T("settings.check"),
        T("settings.check_hint"),
        '<button class="btn ghost small" data-action="integrity">' +
          esc(T("settings.check_quick")) + "</button>" +
          '<button class="btn ghost small" data-action="integrity_deep">' +
          esc(T("settings.check_deep")) + "</button>"
      ) +
        settingsRow(
          T("settings.clean_orphans"),
          T("settings.clean_orphans_hint"),
          '<button class="btn ghost small" data-action="fix_orphans">' +
            esc(T("settings.clean_orphans")) + "</button>"
        ) +
        settingsRow(
          T("settings.clear_stats"),
          T("settings.clear_stats_hint"),
          '<button class="btn danger-ghost small" data-action="clear_stats">' +
            esc(T("settings.clear_stats")) + "</button>"
        ) +
        settingsRow(
          T("settings.dirs"),
          T("settings.dirs_hint"),
          '<button class="btn ghost small" data-action="data_dir">' +
            esc(T("settings.data_dir")) + "</button>" +
            '<button class="btn ghost small" data-action="log_dir">' +
            esc(T("settings.log_dir")) + "</button>"
        ) +
        settingsRow(
          T("settings.debug"),
          T("settings.debug_hint"),
          switchMarkup('data-setting-switch="common.debug"', debugOn, T("settings.debug"))
        )
    ) + settingsKeys("manager")
  );
}
