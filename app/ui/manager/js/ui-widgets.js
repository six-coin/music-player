import { T, applySelectValue, closeOpenSelects, esc, qs, qsa, renderSelectMarkup, state, stepSelectOption, toggleSelectOpen } from "../../shared.js";
import { auditionPlay, confirmDeleteSongs, exportSongs, openAliasEditor, replaceSource } from "./actions-songs.js";
import { selectMusic } from "./navigation.js";
import { renderSongList } from "./render-songs.js";

/* 通用控件：自绘下拉框、右键菜单、弹窗。 */
/* ---------- 自绘下拉框 ---------- */

export const MANAGER_SELECT = {
  root: "select",
  option: "select-option",
  activeClass: "active",
  value: "select-value",
  menu: "select-menu",
  arrow: "select-arrow",
};

export function selectMarkup(attrs, options, value, size, extraClass) {
  const classes =
    "select " + (size === undefined ? "small" : size) + (extraClass ? " " + extraClass : "");
  return renderSelectMarkup(attrs, options, value, MANAGER_SELECT, classes);
}

export function setSelectValue(select, value, notify) {
  applySelectValue(select, value, notify, MANAGER_SELECT);
}

export function closeSelects(except) {
  closeOpenSelects(except, MANAGER_SELECT);
}

/* 菜单按视口定位：首次运行那种矮弹窗里，绝对定位的菜单会被卡片裁掉。
   改成 fixed 之后菜单能盖在卡片外面，语言再多也展得开。 */
export function placeSelectMenu(select) {
  const menu = select.querySelector(".select-menu");
  if (!menu) return;
  const rect = select.getBoundingClientRect();
  menu.style.position = "fixed";
  menu.style.right = "auto";
  menu.style.left = "0px";
  menu.style.minWidth = rect.width + "px";
  menu.style.width = "auto";
  // 祖先元素带动画时（例如分区切换的 view-in），fixed 的包含块会变成那个
  // 祖先：先量出 left=0 时的实际视口坐标作为原点，再换算目标位置。
  const originX = menu.getBoundingClientRect().left;
  // 菜单右边缘与控件右边缘对齐（比控件宽时向左展开），再夹进视口。
  const width = menu.offsetWidth;
  const left = Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8));
  menu.style.left = left - originX + "px";
  const height = menu.offsetHeight;
  let top = rect.bottom + 6;
  if (top + height > window.innerHeight - 8 && rect.top - height - 6 > 8) {
    top = rect.top - height - 6;
  }
  menu.style.top = Math.max(8, top) + "px";
}

export function toggleSelect(select) {
  toggleSelectOpen(select, MANAGER_SELECT, placeSelectMenu);
}

export function stepSelect(select, delta) {
  stepSelectOption(select, delta, MANAGER_SELECT);
}

export function initSelects() {
  // 滚动或改窗口大小时菜单会飘走，直接收起。
  window.addEventListener("resize", function () {
    closeSelects();
  });
  window.addEventListener(
    "scroll",
    function (event) {
      if (event.target && event.target.closest && event.target.closest(".select-menu")) return;
      closeSelects();
    },
    true
  );

  document.addEventListener("click", function (event) {
    const option = event.target.closest(".select-option");
    if (option) {
      const select = option.closest(".select");
      setSelectValue(select, option.dataset.value, true);
      closeSelects();
      return;
    }
    const select = event.target.closest(".select");
    if (select) {
      if (select.classList.contains("is-disabled")) return;
      toggleSelect(select);
      return;
    }
    closeSelects();
  });

  // 捕获阶段：全局 Esc 也会关弹窗，下拉框开着时应该只收起菜单。
  document.addEventListener(
    "keydown",
    function (event) {
      const select = event.target.closest(".select");
      if (!select) return;
      if (select.classList.contains("is-disabled")) return;
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        event.stopPropagation();
        toggleSelect(select);
      } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        event.stopPropagation();
        stepSelect(select, event.key === "ArrowDown" ? 1 : -1);
      } else if (event.key === "Escape") {
        event.stopPropagation();
        closeSelects();
        select.blur();
      }
    },
    true
  );
}

export function setupSortSelect() {
  const select = qs("#songs-sort");
  if (!select) return;
  refreshSortSelect();
  if (select.dataset.bound === "1") return;
  select.dataset.bound = "1";
  select.addEventListener("selectchange", function (event) {
    state.sort = event.detail.value;
    renderSongList();
  });
}

export function sortOptions() {
  return [
    { value: "title", label: T("songs.sort_title") },
    { value: "attention", label: T("songs.sort_attention") },
    { value: "created", label: T("songs.sort_created") },
    { value: "duration", label: T("songs.sort_duration") },
    { value: "author", label: T("songs.sort_author") },
  ];
}

/* 只重建文案，不动事件绑定：切换语言时要能再调一次，否则下拉框会一直停在
   建它时那种语言里。 */
export function refreshSortSelect() {
  const select = qs("#songs-sort");
  if (!select) return;
  const options = sortOptions();
  select.querySelector(".select-menu").innerHTML = options
    .map(function (option) {
      return (
        '<button class="select-option' + (option.value === state.sort ? " active" : "") +
        '" type="button" role="option" data-value="' + esc(option.value) + '">' +
        esc(option.label) + "</button>"
      );
    })
    .join("");
  const current = options.find(function (option) {
    return option.value === state.sort;
  }) || options[0];
  select.dataset.value = current.value;
  select.querySelector(".select-value").textContent = current.label;
}
/* ---------- 菜单 ---------- */

export function songMenuItems(music) {
  return [
    {
      label: T("audition.play"),
      onClick: function () {
        auditionPlay(music.md5);
      },
    },
    {
      label: T("action.export"),
      onClick: function () {
        exportSongs([music.md5]);
      },
    },
    {
      label: T("action.manage_aliases"),
      onClick: function () {
        openAliasEditor(music);
      },
    },
    {
      label: T("song.replace_source"),
      onClick: function () {
        replaceSource(music);
      },
    },
    {
      label: T("song.delete"),
      onClick: function () {
        confirmDeleteSongs([music.md5]);
      },
    },
  ];
}

export function closeMenu() {
  const menu = qs("#menu");
  menu.hidden = true;
  menu.innerHTML = "";
}

/* 标签用量浮窗：点列表里的「n 首」弹出歌曲清单，点外面或按 Esc 收起。 */
export function closeSongPopover() {
  const pop = qs("#song-popover");
  if (!pop) return;
  pop.hidden = true;
  pop.innerHTML = "";
  pop._anchor = null;
}

export function openSongPopover(anchor, title, songs) {
  let pop = qs("#song-popover");
  if (!pop) {
    pop = document.createElement("div");
    pop.id = "song-popover";
    pop.className = "song-popover";
    pop.hidden = true;
    document.body.appendChild(pop);
    document.addEventListener("click", function (event) {
      const node = qs("#song-popover");
      if (!node || node.hidden) return;
      if (node.contains(event.target)) return;
      if (event.target.closest && event.target.closest("[data-tag-songs]")) return;
      closeSongPopover();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") closeSongPopover();
    });
    window.addEventListener("resize", closeSongPopover);
    window.addEventListener(
      "scroll",
      function (event) {
        const node = qs("#song-popover");
        if (node && event.target && node.contains(event.target)) return;
        closeSongPopover();
      },
      true
    );
  }
  if (!pop.hidden && pop._anchor === anchor) {
    closeSongPopover();
    return;
  }
  closeMenu();
  const rows = songs
    .map(function (music) {
      return (
        '<li><button class="song-popover-item" type="button" data-popover-md5="' +
        esc(music.md5) + '"><span class="song-popover-title">' + esc(music.title) +
        "</span>" +
        (music.authors_text
          ? '<span class="song-popover-sub">' + esc(music.authors_text) + "</span>"
          : "") +
        "</button></li>"
      );
    })
    .join("");
  pop.innerHTML =
    '<div class="song-popover-head">' + esc(title) + "</div>" +
    (songs.length
      ? '<ul class="song-popover-list">' + rows + "</ul>"
      : '<p class="song-popover-empty">' + esc(T("tag.songs_empty")) + "</p>");
  pop.hidden = false;
  pop._anchor = anchor;

  const rect = anchor.getBoundingClientRect();
  const width = pop.offsetWidth;
  const height = pop.offsetHeight;
  let left = Math.min(Math.max(8, rect.left), window.innerWidth - width - 8);
  let top = rect.bottom + 6;
  if (top + height > window.innerHeight - 8 && rect.top - height - 6 > 8) {
    top = rect.top - height - 6;
  }
  top = Math.max(8, Math.min(top, window.innerHeight - height - 8));
  pop.style.left = left + "px";
  pop.style.top = top + "px";

  pop.onclick = function (event) {
    const item = event.target.closest("[data-popover-md5]");
    if (!item) return;
    const md5 = item.dataset.popoverMd5;
    closeSongPopover();
    selectMusic(md5);
  };
}

export function openMenu(anchor, items) {
  closeSongPopover();
  const menu = qs("#menu");
  menu.innerHTML = items
    .map(function (item, index) {
      return '<button class="menu-item" data-menu-index="' + index + '">' +
        esc(item.label) + "</button>";
    })
    .join("");
  menu.hidden = false;

  const width = menu.offsetWidth;
  const height = menu.offsetHeight;
  let left;
  let top;
  if (anchor && typeof anchor.x === "number") {
    left = anchor.x;
    top = anchor.y;
  } else {
    const rect = anchor.getBoundingClientRect();
    left = rect.right - width;
    top = rect.bottom + 4;
  }
  left = Math.min(Math.max(8, left), window.innerWidth - width - 8);
  top = Math.min(Math.max(8, top), window.innerHeight - height - 8);
  menu.style.left = left + "px";
  menu.style.top = top + "px";

  menu.onclick = function (event) {
    const button = event.target.closest("[data-menu-index]");
    if (!button) return;
    const item = items[Number(button.dataset.menuIndex)];
    closeMenu();
    if (item && item.onClick) item.onClick();
  };
}
/* ---------- 弹窗 ---------- */

export const modalState = { dismissible: true, backdropClosable: true, timer: null };
/* 点遮罩是否关闭：导入这类「正在干活」的弹窗必须由用户按按钮关，不能误触空白。 */

export function closeModal(after) {
  if (!modalState.dismissible) return;
  const modal = qs("#modal");
  if (modal.hidden) return;
  modalState.dismissible = true;
  qs("#app").inert = false;
  modal.classList.add("is-closing");
  window.clearTimeout(modalState.timer);
  modalState.timer = window.setTimeout(function () {
    modal.hidden = true;
    modal.classList.remove("is-closing");
    qs("#modal-body").innerHTML = "";
    qs("#modal-actions").innerHTML = "";
    // 关完再开下一个弹窗：先让淡出走完，接上的那个才会重新播一遍入场。
    if (typeof after === "function") after();
  }, 160);
}

export function openModal(options) {
  const modal = qs("#modal");
  const card = qs("#modal-card");
  const body = qs("#modal-body");
  window.clearTimeout(modalState.timer);
  modal.classList.remove("is-closing");
  closeMenu();
  closeSongPopover();
  qs("#app").inert = true;
  qs("#modal-title").textContent = options.title || "";
  body.innerHTML = options.body || "";
  // 上一步挂在这两个元素上的处理器必须一起清掉：批量导入向导换到第 3 步时，
  // 第 1 步的「删除某一行」处理器还留在 body 上，点哪都会跑一遍旧逻辑。
  body.onclick = null;
  body.oninput = null;
  qs("#modal-actions").innerHTML = "";

  (options.actions || []).forEach(function (action) {
    const button = document.createElement("button");
    button.className =
      "btn" + (action.primary ? " primary" : "") + (action.danger ? " danger" : "");
    button.textContent = action.label;
    button.addEventListener("click", function (event) {
      // 按钮是显式动作：弹窗不允许 Esc 关闭时，按钮仍然要能把它关掉。
      // 否则「必须读完的使用说明」会把首次运行卡死在这一屏。
      modalState.dismissible = true;
      action.onClick(event);
    });
    qs("#modal-actions").appendChild(button);
  });

  card.classList.toggle("wide", Boolean(options.wide));
  modalState.dismissible = options.dismissible !== false;
  modalState.backdropClosable = options.backdropDismissible !== false;
  qs("#modal-close").hidden = !modalState.dismissible;
  modal.hidden = false;
  card.focus();

  if (options.onMount) options.onMount();
}

export function trapFocus(event) {
  if (event.key !== "Tab") return;
  const card = qs("#modal-card");
  const focusables = qsa(
    "button, input, select, textarea, [tabindex]:not([tabindex='-1'])",
    card
  ).filter(function (node) {
    return !node.disabled && node.offsetParent !== null;
  });
  if (!focusables.length) return;
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}
