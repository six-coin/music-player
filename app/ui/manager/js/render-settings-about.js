import { T, applyStrings, call, esc, loadStrings, qs, state, toast } from "../../shared.js";
import { renderMarkdown } from "./markdown.js";
import { apply } from "./render-overview.js";
import { renderSettings, settingsCard, settingsRow } from "./render-settings.js";
import { closeModal, openModal } from "./ui-widgets.js";

/* 设置页「关于」：版本、使用手册、恢复默认与数据目录。 */
export function settingsAbout() {
  const data = state.data || {};
  const next = data.data_dir_next || "";
  // 输入框显示的是「重启后生效的落点」，没有待生效的值就是当前目录。
  const shown = next || data.data_dir || "";

  return settingsCard(
    T("about.title"),
    // 和「导入 · 默认导入目录」同一种处理：说明放左边，输入框和按钮并排在右边。
    settingsRow(
      T("about.data_dir"),
      dataDirHint(data),
      '<input class="input path-input" id="data-dir" spellcheck="false" value="' +
        esc(shown) + '">' +
        '<button class="btn ghost small" data-action="about_data_dir">' +
        esc(T("about.data_dir_change")) + "</button>" +
        '<button class="btn ghost small" data-action="about_data_dir_reset">' +
        esc(T("about.data_dir_reset")) + "</button>" +
        (next
          ? '<button class="btn ghost small" data-action="about_data_dir_restart">' +
            esc(T("about.data_dir_restart")) + "</button>"
          : "")
    ) +
      settingsRow(
        T("about.readme"),
        T("about.readme_hint"),
        '<button class="btn ghost small" data-action="about_readme">' +
          esc(T("about.readme")) + "</button>"
      ) +
      settingsRow(
        T("about.reset"),
        T("about.reset_hint"),
        '<button class="btn danger-ghost small" data-action="about_reset">' +
          esc(T("about.reset")) + "</button>"
      ) +
      settingsRow(
        T("about.version"),
        "",
        '<span class="path-text">' + esc(data.version || "") + "</span>"
      )
  );
}

export function confirmFixOrphans() {
  openModal({
    title: T("settings.clean_orphans"),
    body: '<p class="modal-note">' + esc(T("settings.clean_orphans_confirm")) + "</p>",
    actions: [
      { label: T("action.cancel"), onClick: closeModal },
      {
        label: T("settings.clean_orphans"),
        danger: true,
        onClick: async function () {
          const data = await call("fix_issues", "orphan_file");
          if (!data) return;
          closeModal();
          apply(data);
        },
      },
    ],
  });
}

export function confirmClearStats() {
  openModal({
    title: T("settings.clear_stats"),
    body: '<p class="modal-note">' + esc(T("settings.clear_stats_confirm")) + "</p>",
    actions: [
      { label: T("action.cancel"), onClick: closeModal },
      {
        label: T("settings.clear_stats"),
        danger: true,
        onClick: async function () {
          const data = await call("clear_all_stats");
          if (!data) return;
          closeModal();
          apply(data);
        },
      },
    ],
  });
}

/* ---------- 关于 ---------- */

export function openAboutReadme() {
  call("get_readme").then(function (data) {
    const body =
      data && data.markdown
        ? renderMarkdown(data.markdown)
        : '<p class="modal-note">' + esc(T("about.readme_missing")) + "</p>";
    openModal({
      title: T("about.readme_title"),
      body: body,
      wide: true,
      actions: [{ label: T("action.close"), primary: true, onClick: closeModal }],
    });
  });
}

export function confirmResetSettings() {
  openModal({
    title: T("about.reset"),
    body: '<p class="modal-note">' + esc(T("about.reset_confirm")) + "</p>",
    actions: [
      { label: T("action.cancel"), onClick: closeModal },
      {
        label: T("about.reset"),
        danger: true,
        onClick: async function () {
          const data = await call("reset_settings");
          closeModal();
          if (!data) return;
          await loadStrings();
          applyStrings();
          apply(data);
          renderSettings();
          toast(data.message || T("about.reset_done"));
        },
      },
    ],
  });
}

export async function applyDataDir(raw) {
  const value = String(raw || "").trim();
  if (!value) {
    renderSettings();
    return;
  }
  const data = await call("set_data_dir", value);
  if (!data) return;
  apply(data);
  renderSettings();
}

export async function changeDataDir() {
  const input = qs("#data-dir");
  const current = String(state.data.data_dir_next || state.data.data_dir || "").trim();
  const typed = input ? input.value.trim() : "";
  // 输入框改过就按输入的落点走，没改过才去选目录。
  if (typed && typed !== current) {
    await applyDataDir(typed);
    return;
  }
  const picked = await call("browse_folder");
  if (!picked || !picked.path) return;
  await applyDataDir(picked.path);
}

export async function resetDataDir() {
  const data = await call("reset_data_dir");
  if (!data) return;
  apply(data);
  renderSettings();
}

/** 立即重启：数据目录的搬迁只发生在启动早期，改完目录必须真重启一次。 */

export async function restartApp() {
  const data = await call("restart_app");
  if (data && data.message) toast(data.message, data.ok === false);
  // 成功时后端会直接关掉窗口，这一页不会再有下文。
}

/** 数据目录下面那一行：待生效的落点、上次迁移的结果，或者一句默认说明。 */

export function dataDirHint(data) {
  const status = data.data_dir_status || {};
  if (data.data_dir_next) {
    return status.status === "failed"
      ? T("about.data_dir_pending_failed", { path: data.data_dir_next })
      : T("about.data_dir_pending", { path: data.data_dir_next });
  }
  if (status.status === "done" && status.warnings && status.warnings.length) {
    return T("about.data_dir_migrated_warnings", { count: status.moved, path: data.data_dir });
  }
  if (status.status === "done" && status.moved > 0) {
    return T("about.data_dir_migrated", { count: status.moved, path: data.data_dir });
  }
  return T("about.data_dir_hint");
}
