import { T, call, esc, qs, state, toast, watchTask } from "../../shared.js";
import { apply } from "./render-overview.js";
import { percent } from "./stats.js";
import { closeModal, modalState, openModal } from "./ui-widgets.js";

/* 导入：单文件进度、批量向导三步。 */
/* ---------- 导入 ---------- */

export async function doImport() {
  const result = await call("browse_import");
  if (!result || !result.paths || !result.paths.length) return;
  await importPaths(result.paths);
}

/* 单个文件直接导入并显示进度；多个文件进批量向导。选文件与拖入共用这一条路。 */
export async function importPaths(paths) {
  if (!paths || !paths.length) return;
  if (paths.length === 1) {
    const started = await call("start_import", paths);
    if (started && started.task_id) openImportModal(started.task_id);
    return;
  }
  const preview = await call("preview_import", paths);
  if (!preview || !preview.items.length) return;
  openWizard(preview.items);
}

/* ---------- 拖入文件导入 ---------- */

/* 整个窗口任意位置都能接收拖入的文件。真实路径由 Python 侧的 DOM drop
   监听拿到（WebView2 的 File 对象没有路径），再回调这里继续走导入流程。 */
export function isFileDrag(event) {
  const transfer = event.dataTransfer;
  if (!transfer) return false;
  const types = transfer.types ? Array.prototype.slice.call(transfer.types) : [];
  return types.indexOf("Files") !== -1;
}

export function setDropOverlay(visible) {
  const overlay = qs("#drop-overlay");
  if (!overlay) return;
  overlay.hidden = !visible;
  overlay.classList.toggle("is-visible", !!visible);
}

export function modalIsOpen() {
  const modal = qs("#modal");
  return !!modal && !modal.hidden;
}

export function bindDropImport() {
  let depth = 0;
  document.addEventListener("dragenter", function (event) {
    if (!isFileDrag(event) || modalIsOpen()) return;
    event.preventDefault();
    depth += 1;
    setDropOverlay(true);
  });
  document.addEventListener("dragover", function (event) {
    if (!isFileDrag(event) || modalIsOpen()) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    setDropOverlay(true);
  });
  document.addEventListener("dragleave", function (event) {
    if (!isFileDrag(event)) return;
    depth = Math.max(0, depth - 1);
    if (!depth) setDropOverlay(false);
  });
  document.addEventListener("drop", function (event) {
    if (isFileDrag(event)) event.preventDefault();
    depth = 0;
    setDropOverlay(false);
  });
  window.addEventListener("blur", function () {
    depth = 0;
    setDropOverlay(false);
  });
}

export async function handleDroppedFiles(paths) {
  if (!Array.isArray(paths) || !paths.length) return;
  if (modalIsOpen()) return;
  const accepted = paths.filter(function (item) {
    return /\.(mp3|m4a)$/i.test(String(item || ""));
  });
  if (!accepted.length) {
    toast(T("import.drop_unsupported"), false);
    return;
  }
  await importPaths(accepted);
}
window.handleDroppedFiles = handleDroppedFiles;

export function progressMarkup() {
  return (
    '<p class="progress-text" id="import-line"></p>' +
    '<div class="progress"><div class="progress-bar" id="import-bar"></div></div>' +
    '<div id="import-errors"></div>'
  );
}

export function openImportModal(taskId) {
  openModal({
    title: T("import.title"),
    body: progressMarkup(),
    dismissible: false,
    backdropDismissible: false,
    actions: [],
  });
  runImportTask(taskId, []);
}

export function runImportTask(taskId, tagUids) {
  watchTask(taskId, {
    onRunning: function (task) {
      const percent = task.total ? Math.round((task.done / task.total) * 100) : 0;
      qs("#import-line").textContent = T("import.running", {
        done: task.done,
        total: task.total,
        current: task.current,
      });
      qs("#import-bar").style.width = percent + "%";
    },
    onDone: function (task) {
      finishImport(task, tagUids);
    },
    onUnavailable: function () {
      qs("#import-line").textContent = T("import.failed");
      modalState.dismissible = true;
      qs("#modal-close").hidden = false;
    },
  });
}

export async function finishImport(task, tagUids) {
  qs("#import-line").textContent = T("import.done");
  qs("#import-bar").style.width = "100%";

  const summary = document.createElement("p");
  summary.className = "modal-note";
  summary.textContent = T("import.summary", {
    ok: task.imported.length,
    failed: task.errors.length,
  });
  qs("#import-errors").appendChild(summary);

  if (task.errors.length) {
    const list = document.createElement("ul");
    list.className = "report-list";
    task.errors.forEach(function (item) {
      const li = document.createElement("li");
      li.textContent = item;
      list.appendChild(li);
    });
    qs("#import-errors").appendChild(list);
  }

  // 先把「关闭」放出来，后面即使刷新状态失败，用户也不会被锁在弹窗里。
  const actions = qs("#modal-actions");
  const button = document.createElement("button");
  button.className = "btn primary";
  button.textContent = T("action.close");
  button.addEventListener("click", closeModal);
  actions.appendChild(button);
  modalState.dismissible = true;
  qs("#modal-close").hidden = false;

  let data = null;
  if (tagUids.length && task.imported.length) {
    data = await call("batch_add_tags", task.imported, tagUids, false);
  }
  if (!data) data = await call("get_state");
  if (data) apply(data);

  if (task.imported.length) {
    const selected = await call("select_item", "music", task.imported[0]);
    if (selected) apply(selected);
  }
}
/* ---------- 批量导入向导 ---------- */

export const wizard = { rows: [], tags: new Set(), step: 1 };

export function openWizard(items) {
  wizard.rows = items.map(function (item) {
    return {
      path: item.path,
      filename: item.filename,
      title: item.title || "",
      authors: (item.authors || []).join(", "),
    };
  });
  wizard.tags = new Set();
  wizard.step = 1;
  renderWizard();
}

export function renderWizard() {
  const step = wizard.step;
  const stepNames = {
    1: T("import.step_files"),
    2: T("import.step_tags"),
    3: T("import.step_confirm"),
  };
  let body = "";
  if (step === 1) body = wizardFiles();
  else if (step === 2) body = wizardTags();
  else body = wizardConfirm();

  const actions = [{ label: T("action.cancel"), onClick: closeModal }];
  if (step > 1) {
    actions.push({
      label: T("import.prev"),
      onClick: function () {
        wizard.step -= 1;
        renderWizard();
      },
    });
  }
  if (step < 3) {
    actions.push({
      label: T("import.next"),
      primary: true,
      onClick: function () {
        wizard.step += 1;
        renderWizard();
      },
    });
  } else {
    actions.push({ label: T("import.start"), primary: true, onClick: runWizardImport });
  }

  openModal({
    title: T("import.wizard_title"),
    body:
      '<p class="modal-note">' +
      esc(T("import.step", { current: step, total: 3 })) +
      " · " +
      esc(stepNames[step]) +
      "</p>" +
      body,
    wide: true,
    actions: actions,
    onMount: function () {
      mountWizard(step);
    },
  });
}

export function wizardFiles() {
  if (!wizard.rows.length) {
    return '<p class="row-empty">' + esc(T("import.empty")) + "</p>";
  }
  const rows = wizard.rows
    .map(function (row, index) {
      return (
        '<div class="wizard-row" data-index="' + index + '">' +
        '<div class="wizard-head"><span class="wizard-file" title="' +
        esc(row.filename) + '">' + esc(row.filename) + "</span>" +
        '<button class="icon-btn" data-remove="' + index + '" aria-label="' +
        esc(T("action.remove")) + '">×</button></div>' +
        '<div class="wizard-fields">' +
        '<input class="input" data-field="title" value="' + esc(row.title) +
        '" placeholder="' + esc(T("import.title_field")) + '">' +
        '<input class="input" data-field="authors" value="' + esc(row.authors) +
        '" placeholder="' + esc(T("import.authors_field")) + '">' +
        "</div></div>"
      );
    })
    .join("");
  return (
    '<p class="modal-note">' +
    esc(T("import.files_note", { count: wizard.rows.length })) +
    "</p>" +
    '<div class="wizard-list">' + rows + "</div>"
  );
}

export function wizardTags() {
  const groups = state.data.library.tag_groups || [];
  if (!groups.length) {
    return '<p class="row-empty">' + esc(T("batch.no_tags")) + "</p>";
  }
  const sections = groups
    .map(function (group) {
      const chips = group.tags
        .map(function (tag) {
          const on = wizard.tags.has(tag.uid);
          return (
            '<button class="chip-toggle' + (on ? " is-on" : "") + '" data-wizard-tag="' +
            esc(tag.uid) + '">' + esc(tag.name) + "</button>"
          );
        })
        .join("");
      return (
        '<div class="tag-group"><div class="tag-group-head"><span>' +
        esc(group.name) + '</span></div><div class="chips">' + chips + "</div></div>"
      );
    })
    .join("");
  return '<p class="modal-note">' + esc(T("import.tags_note")) + "</p>" + sections;
}

export function wizardConfirm() {
  const rows = wizard.rows
    .map(function (row) {
      const title = row.title.trim() || row.filename;
      const authors = row.authors.trim();
      return "<li>" + esc(title) + (authors ? " · " + esc(authors) : "") + "</li>";
    })
    .join("");
  return (
    '<p class="modal-note">' +
    esc(T("import.confirm_note", { count: wizard.rows.length })) +
    "</p>" +
    '<ul class="report-list">' + rows + "</ul>"
  );
}

export function mountWizard(step) {
  const body = qs("#modal-body");
  if (step === 1) {
    body.oninput = function (event) {
      const row = event.target.closest("[data-index]");
      const field = event.target.dataset.field;
      if (!row || !field) return;
      wizard.rows[Number(row.dataset.index)][field] = event.target.value;
    };
    body.onclick = function (event) {
      const remove = event.target.closest("[data-remove]");
      if (!remove) return;
      wizard.rows.splice(Number(remove.dataset.remove), 1);
      if (!wizard.rows.length) {
        closeModal();
        return;
      }
      renderWizard();
    };
  } else if (step === 2) {
    body.onclick = function (event) {
      const chip = event.target.closest("[data-wizard-tag]");
      if (!chip) return;
      const uid = chip.dataset.wizardTag;
      if (wizard.tags.has(uid)) wizard.tags.delete(uid);
      else wizard.tags.add(uid);
      chip.classList.toggle("is-on", wizard.tags.has(uid));
    };
  }
}

export async function runWizardImport() {
  const items = wizard.rows.map(function (row) {
    return {
      path: row.path,
      title: row.title.trim(),
      authors: row.authors
        .split(/[,，]/)
        .map(function (name) {
          return name.trim();
        })
        .filter(Boolean),
    };
  });

  const started = await call("start_import", items);
  if (!started || !started.task_id) return;

  openModal({
    title: T("import.wizard_title"),
    body: progressMarkup(),
    dismissible: false,
    backdropDismissible: false,
    actions: [],
  });
  runImportTask(started.task_id, Array.from(wizard.tags));
}
