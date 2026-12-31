import { T, call, esc, prettyKey, qs, qsa, state, toast } from "../../shared.js";
import { apply } from "./render-overview.js";
import { settingsAbout } from "./render-settings-about.js";
import { settingsGeneral, settingsManager, settingsPlayer, settingsSimple } from "./render-settings-tabs.js";

/* 设置页公共骨架：卡片/开关控件、快捷键录制、分页分发与写回工具。
   分页内容在 render-settings-tabs.js，关于与数据目录在 render-settings-about.js。 */
/* ---------- 设置 ---------- */

export function settingsRow(title, hint, control) {
  return (
    '<div class="settings-row"><div class="settings-row-main">' +
    '<div class="settings-row-title">' + esc(title) + "</div>" +
    (hint
      ? '<p class="settings-row-hint">' + esc(hint) + "</p>"
      : "") +
    '</div><div class="settings-row-control">' + control + "</div></div>"
  );
}

export function settingsCard(title, body, hint) {
  return (
    '<section class="card"><div class="card-heading"><h3 class="card-title">' +
    esc(title) + "</h3>" +
    (hint ? '<p class="card-hint">' + esc(hint) + "</p>" : "") +
    "</div>" + body + "</section>"
  );
}

export function switchMarkup(attr, on, label) {
  return (
    '<button class="switch" type="button" role="switch" ' + attr + ' aria-checked="' +
    (on ? "true" : "false") + '"' + (label ? ' aria-label="' + esc(label) + '"' : "") +
    '><span class="switch-knob"></span></button>'
  );
}

/* ---------- 快捷键 ---------- */

/* 动作清单与出厂键都来自快照：后端是唯一的真相，前端不另抄一份表。 */

export function keyMeta() {
  return (state.data && state.data.keys) || {};
}

export function keyActions(group) {
  return (keyMeta().actions || {})[group] || [];
}

export function keyDefaults(group) {
  return (keyMeta().defaults || {})[group] || {};
}

export function currentKey(group, action) {
  const section = (state.data && state.data.settings && state.data.settings[group]) || {};
  return (section.keys || {})[action] || keyDefaults(group)[action] || "";
}

export function keyRow(group, action) {
  const spec = currentKey(group, action);
  const fallback = keyDefaults(group)[action] || "";
  return settingsRow(
    T("keys." + group + "." + action),
    "",
    '<button class="keycap" type="button" data-key-group="' + esc(group) +
      '" data-key-action="' + esc(action) + '">' +
      esc(prettyKey(spec)) + "</button>" +
      '<button class="btn ghost small" data-key-reset="' + esc(group + ":" + action) +
      '" title="' + esc(T("settings.keys_reset_to", { key: prettyKey(fallback) })) + '"' +
      (spec === fallback ? " disabled" : "") + ">" +
      esc(T("settings.keys_reset")) + "</button>"
  );
}

export function settingsKeys(group) {
  const actions = keyActions(group);
  if (!actions.length) return "";
  const notes = {
    manager: T("settings.keys_fixed"),
    simple: T("settings.keys_simple_hint"),
    player: T("settings.keys_player_hint"),
  };
  const hint = T("settings.keys_hint") + (notes[group] ? " · " + notes[group] : "");
  return settingsCard(
    T("settings.keys_section"),
    actions
      .map(function (action) {
        return keyRow(group, action);
      })
      .join("") +
      '<div class="settings-actions"><button class="btn ghost small" data-key-reset-all="' +
      esc(group) + '">' + esc(T("settings.keys_reset_all")) + "</button></div>",
    hint
  );
}

/* 录制中的那一行：按键只服务录制，全局快捷键让路。 */

export function beginKeyCapture(node) {
  endKeyCapture();
  state.recording = {
    group: node.dataset.keyGroup,
    action: node.dataset.keyAction,
    node: node,
  };
  node.classList.add("is-recording");
  node.textContent = T("settings.keys_recording");
}

export function endKeyCapture() {
  const recording = state.recording;
  state.recording = null;
  if (!recording || !recording.node) return;
  recording.node.classList.remove("is-recording");
  recording.node.textContent = prettyKey(currentKey(recording.group, recording.action));
}

/* 只换这一行的显示：整页重绘会把设置页的滚动位置弹回顶部。 */

export function paintKeyRow(node, group, action) {
  if (!node) return;
  node.textContent = prettyKey(currentKey(group, action));
  const reset = node.parentNode ? node.parentNode.querySelector("[data-key-reset]") : null;
  if (reset) reset.disabled = currentKey(group, action) === keyDefaults(group)[action];
}

export function renderSettings(animate) {
  // 重绘会换掉正在录制的那一行，录制状态先收干净。
  endKeyCapture();
  qsa(".settings-tab").forEach(function (tab) {
    tab.classList.toggle("is-active", tab.dataset.settings === state.settingsTab);
  });
  const body = qs("#settings-body");
  if (!state.data) return;
  if (state.settingsTab === "manager") body.innerHTML = settingsManager();
  else if (state.settingsTab === "simple") body.innerHTML = settingsSimple();
  else if (state.settingsTab === "player") body.innerHTML = settingsPlayer();
  else if (state.settingsTab === "about") body.innerHTML = settingsAbout();
  else body.innerHTML = settingsGeneral();

  if (animate) {
    body.classList.remove("is-entering");
    void body.offsetWidth;
    body.classList.add("is-entering");
  }
}

export function settingValue(path) {
  return path.split(".").reduce(function (node, key) {
    return node && typeof node === "object" ? node[key] : undefined;
  }, state.data.settings);
}

export async function patchSetting(path, value) {
  const parts = path.split(".");
  const patch = {};
  let node = patch;
  parts.forEach(function (key, index) {
    if (index === parts.length - 1) node[key] = value;
    else {
      node[key] = {};
      node = node[key];
    }
  });
  const data = await call("update_settings", patch);
  if (!data) return;
  if (data.ok === false) {
    apply(data);
    return;
  }
  // 开关和滑块本身就是最终状态，不需要重绘；重绘会把正在播的过渡直接换掉，
  // 也会把设置页的滚动位置弹回顶部。
  if (data.settings) state.data.settings = data.settings;
  if (data.status) state.data.status = data.status;

  // 后端可能夹取数值（比如 base 上限 0.99），这时输入框要跟着回正。
  let actual = data.settings;
  parts.forEach(function (key) {
    actual = actual && typeof actual === "object" ? actual[key] : undefined;
  });
  if (actual !== value) apply(data);
}

/* 番茄钟的偏好不在 settings.json 里：写 pomodoro.json 的 preferences，快照里的
   pomodoro 节整段换掉。界面不重绘——滑块与输入框本身就是最终状态，重绘会把
   设置页的滚动位置弹回顶部。后端夹取过值时再把控件回正。 */

export async function patchPomodoroPref(key, value) {
  const patch = {};
  patch[key] = value;
  const data = await call("set_pomodoro_preferences", patch);
  if (!data || !data.pomodoro) return;
  if (data.ok === false && data.message) {
    toast(data.message, false);
    return;
  }
  state.data.pomodoro = data.pomodoro;
  const actual = (data.pomodoro.preferences || {})[key];
  const input = qs('[data-pomo-pref="' + key + '"]');
  if (actual === undefined || !input) return;
  const shown = input.dataset.pomoPercent
    ? Math.round(actual * 100)
    : input.dataset.pomoSeconds
      ? Math.round(actual / 1000)
      : actual;
  if (String(input.value) !== String(shown)) input.value = shown;
  const label = qs('[data-pomo-pref-value="' + key + '"]');
  if (label) label.textContent = shown + "%";
}

export async function browseImportDir() {
  const picked = await call("browse_folder");
  if (!picked || !picked.path) return;
  const data = await call("update_settings", { import: { dir: picked.path } });
  if (data) apply(data);
}

export async function refreshStatus() {
  const data = await call("refresh_status");
  if (data) apply(data);
}

export async function saveKey(group, action, spec, node) {
  endKeyCapture();
  const data = await call("set_shortcut", group, action, spec);
  if (!data) return;
  if (data.ok === false) {
    if (data.reason === "conflict") {
      toast(
        T("settings.keys_conflict", {
          key: prettyKey(spec),
          action: T("keys." + group + "." + (data.action || "")),
        }),
        false
      );
    } else if (data.reason === "unsupported") {
      toast(T("settings.keys_console_unsupported"), false);
    } else {
      toast(T("settings.keys_invalid"), false);
    }
    return;
  }
  if (data.settings) state.data.settings = data.settings;
  if (data.keys) state.data.keys = data.keys;
  paintKeyRow(node, group, action);
}

export async function resetKeyGroup(group) {
  const patch = {};
  patch[group] = { keys: keyDefaults(group) };
  const data = await call("update_settings", patch);
  if (!data) return;
  if (data.settings) state.data.settings = data.settings;
  renderSettings();
  toast(T("settings.keys_reset_done"));
}
