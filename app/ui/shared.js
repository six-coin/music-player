/* 两个界面共用的基础设施：DOM 选择器、JS 桥、文案、格式化、主题、Toast、
   快捷键写法、通用下拉框 / 拖拽排序 / 任务轮询辅助。 */
/* 两个页面各自的 state 字段不同，但 strings 与「调用失败怎么提示」是共用的：
   state 放在这里由页面 core.js 往里补字段，失败处理通过 onCallError 注册。 */
export const state = { strings: {} };

export let callErrorHandler = null;

export function onCallError(handler) {
  callErrorHandler = handler;
}

export function qs(selector, root) {
  return (root || document).querySelector(selector);
}

export function qsa(selector, root) {
  return Array.prototype.slice.call((root || document).querySelectorAll(selector));
}

export function esc(text) {
  return String(text === undefined || text === null ? "" : text).replace(/[&<>"']/g, function (ch) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
  });
}

export function bridge() {
  return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
}

export function delay(ms) {
  return new Promise(function (resolve) {
    window.setTimeout(resolve, ms);
  });
}

export async function call(method) {
  const api = bridge();
  if (!api) return null;
  const args = Array.prototype.slice.call(arguments, 1);
  try {
    return await api[method].apply(api, args);
  } catch (error) {
    console.error(method, error);
    // 管理器把失败弹成 Toast；播放器只记控制台。管理器在 core.js 里注册处理函数。
    if (callErrorHandler) callErrorHandler(method, error);
    return null;
  }
}

/* ---------- 文案 ---------- */

export function T(key, values) {
  const template = state.strings[key];
  if (template === undefined) return key;
  if (!values) return template;
  return template.replace(/\{(\w+)\}/g, function (match, name) {
    return Object.prototype.hasOwnProperty.call(values, name) ? String(values[name]) : match;
  });
}

export async function loadStrings() {
  const table = await call("get_strings");
  state.strings = table || {};
}

export function applyStrings() {
  qsa("[data-i18n]").forEach(function (node) {
    node.textContent = T(node.dataset.i18n);
  });
  qsa("[data-i18n-placeholder]").forEach(function (node) {
    node.setAttribute("placeholder", T(node.dataset.i18nPlaceholder));
  });
  qsa("[data-i18n-title]").forEach(function (node) {
    node.setAttribute("title", T(node.dataset.i18nTitle));
  });
}

/* ---------- 格式化 ---------- */

export function pad(value) {
  return value < 10 ? "0" + value : String(value);
}

export function formatDuration(ms) {
  const total = Math.max(0, Math.round((ms || 0) / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  return hours > 0 ? hours + ":" + pad(minutes) + ":" + pad(seconds) : minutes + ":" + pad(seconds);
}

/* ---------- 主题 ---------- */

export function applyTheme(theme) {
  if (!theme) return;
  document.documentElement.dataset.theme = theme;
  try {
    window.localStorage.setItem("theme", theme);
  } catch (error) {
    /* 写不了就只影响下次首帧，忽略 */
  }
}

/* ---------- 快捷键写法 ---------- */

/* 写法与 app/keymap.py 一致：Ctrl → Alt → Shift → 主键。设置页录下来的组合
   原样交给后端，后端用同一个函数认，所以两边不会各说各话。 */
export const KEY_PRETTY = {
  ArrowLeft: "←",
  ArrowRight: "→",
  ArrowUp: "↑",
  ArrowDown: "↓",
  Escape: "Esc",
  Delete: "Del",
  PageUp: "PgUp",
  PageDown: "PgDn",
};

export const MODIFIER_KEYS = ["Control", "Shift", "Alt", "Meta"];

export function keySpec(event) {
  const raw = event.key === " " || event.key === "Spacebar" ? "Space" : event.key;
  if (!raw || MODIFIER_KEYS.indexOf(raw) !== -1) return "";
  const parts = [];
  if (event.ctrlKey) parts.push("Ctrl");
  if (event.altKey) parts.push("Alt");
  if (event.shiftKey) parts.push("Shift");
  parts.push(raw.length === 1 && /[a-z]/i.test(raw) ? raw.toUpperCase() : raw);
  return parts.join("+");
}

export function prettyKey(spec) {
  return String(spec || "")
    .split("+")
    .map(function (part) {
      return KEY_PRETTY[part] || part;
    })
    .join("+");
}

export function matchKey(event, spec) {
  return !!spec && keySpec(event) === spec;
}

/* ---------- 状态栏 Toast ----------
   底部居中的圆角黑条，界面上唯一的临时提示出口。容器底边固定、条目往上堆，
   所以新的一条从下面出来时，已有的会自己上移一格；最多同时三条。 */

/** 记下每条现在的位置，等 DOM 改完再按位移补动画。 */
export function toastSnapshot(root) {
  const map = new Map();
  for (const node of root.children) map.set(node, node.getBoundingClientRect().top);
  return map;
}

/** 把「被顶上去」的位移反向补回来再归零：看起来是往上挪了一格，而不是跳一格。 */
export function toastSettle(map) {
  for (const entry of map) {
    const node = entry[0];
    if (!node.isConnected) continue;
    const delta = entry[1] - node.getBoundingClientRect().top;
    if (!delta) continue;
    node.style.transition = "none";
    node.style.transform = "translateY(" + delta + "px)";
    // 强制回流：否则下一帧的 transition 会从同一个值开始，等于没动。
    void node.offsetHeight;
    node.style.transition = "transform 0.2s var(--ease)";
    node.style.transform = "";
  }
}

/** 让一条原地脱离文档流再飘走，后面的条目不会跟着往下掉。 */
export function toastRetire(node) {
  if (!node.isConnected) return;
  const rect = node.getBoundingClientRect();
  const size = getComputedStyle(node);
  const ghost = node.cloneNode(true);
  ghost.classList.remove("is-entering", "is-leaving");
  ghost.style.position = "fixed";
  ghost.style.left = rect.left + "px";
  ghost.style.top = rect.top + "px";
  // 宽高要写死：离开容器后它是一块普通的 div，会撑满整行。取「用过的」布局尺寸，
  // 不量矩形——进场动画带着 scale(0.96)，量出来小 4%，字会挤成两行。
  ghost.style.width = size.width;
  ghost.style.height = size.height;
  ghost.style.margin = "0";
  ghost.style.pointerEvents = "none";
  // 层次也要跟着搬：在容器里靠 .toast-root 的 z-index 压住弹窗，脱出来以后
  // 自己就是 auto，会掉到弹窗后面——退场那 0.2 秒看起来像钻到弹窗底下消失。
  const root = node.parentElement;
  ghost.style.zIndex = root ? getComputedStyle(root).zIndex : "";
  ghost.style.animation = "toast-out 0.2s ease forwards";
  document.body.appendChild(ghost);
  window.setTimeout(function () {
    ghost.remove();
  }, 240);
  node.remove();
}

export function toastDismiss(node) {
  if (!node.isConnected || node.classList.contains("is-leaving")) return;
  const map = toastSnapshot(node.parentElement);
  toastRetire(node);
  toastSettle(map);
}

/** 弹一条状态。``ok`` 为 false 时是错误样式，停留更久。 */
export function toast(message, ok) {
  const root = qs("#toastRoot");
  const text = String(message === undefined || message === null ? "" : message).trim();
  if (!root || !text) return;

  const map = toastSnapshot(root);
  while (root.children.length >= 3) toastRetire(root.firstElementChild);

  const node = document.createElement("div");
  node.className = "toast" + (ok === false ? " error" : "");
  node.textContent = text;
  node.classList.add("is-entering");
  root.appendChild(node);
  toastSettle(map);

  window.setTimeout(function () {
    toastDismiss(node);
  }, ok === false ? 4200 : 2600);
}

/* ---------- 滚轮调音量 ---------- */

/* 每格 1%。range 自己不吃滚轮，这里补上并挡掉页面滚动；
   停手 400ms 后补一次 change，复用控件原有的「写回配置」逻辑。 */
export function bindWheelVolume(input) {
  if (!input) return;
  let timer = null;
  input.addEventListener(
    "wheel",
    function (event) {
      event.preventDefault();
      const step = event.deltaY < 0 ? 1 : -1;
      const min = Number(input.min) || 0;
      const max = Number(input.max) || 100;
      const next = Math.min(max, Math.max(min, Number(input.value) + step));
      if (next === Number(input.value)) return;
      input.value = String(next);
      input.dispatchEvent(new Event("input", { bubbles: true }));
      window.clearTimeout(timer);
      timer = window.setTimeout(function () {
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }, 400);
    },
    { passive: false }
  );
}

/* ---------- 自绘下拉框（两个页面共用实现，类名由 cfg 决定） ---------- */

export function renderSelectMarkup(attrs, options, value, cfg, rootClass) {
  const current = options.find(function (item) {
    return item.value === value;
  });
  const menu = options
    .map(function (option) {
      return (
        '<button class="' + cfg.option + (option.value === value ? " " + cfg.activeClass : "") +
        '" type="button" role="option" data-value="' + esc(option.value) + '">' +
        esc(option.label) + "</button>"
      );
    })
    .join("");
  return (
    '<div class="' + rootClass + '" ' + attrs +
    ' role="combobox" tabindex="0" aria-expanded="false" aria-haspopup="listbox" data-value="' +
    esc(value) + '"><span class="' + cfg.value + '">' + esc(current ? current.label : "") +
    '</span><svg class="' + cfg.arrow + '" viewBox="0 0 12 12" aria-hidden="true">' +
    '<path d="M2.5 4.5L6 8l3.5-3.5"/></svg>' +
    '<div class="' + cfg.menu + '" role="listbox">' + menu + "</div></div>"
  );
}

export function applySelectValue(select, value, notify, cfg) {
  select.dataset.value = value;
  const option = select.querySelector("." + cfg.option + '[data-value="' + value + '"]');
  const label = select.querySelector("." + cfg.value);
  if (label) label.textContent = option ? option.textContent : value;
  select.querySelectorAll("." + cfg.option).forEach(function (node) {
    node.classList.toggle(cfg.activeClass, node.dataset.value === value);
  });
  if (notify) {
    select.dispatchEvent(
      new CustomEvent("selectchange", { bubbles: true, detail: { value: value } })
    );
  }
}

export function closeOpenSelects(except, cfg) {
  qsa("." + cfg.root + ".open").forEach(function (select) {
    if (select === except) return;
    select.classList.remove("open");
    select.setAttribute("aria-expanded", "false");
  });
}

export function toggleSelectOpen(select, cfg, onOpen) {
  const open = select.classList.contains("open");
  closeOpenSelects(select, cfg);
  select.classList.toggle("open", !open);
  select.setAttribute("aria-expanded", String(!open));
  if (!open && onOpen) onOpen(select);
}

export function stepSelectOption(select, delta, cfg) {
  const options = qsa("." + cfg.option, select);
  if (!options.length) return;
  let index = options.findIndex(function (node) {
    return node.dataset.value === select.dataset.value;
  });
  if (index === -1) index = 0;
  index = Math.min(options.length - 1, Math.max(0, index + delta));
  applySelectValue(select, options[index].dataset.value, true, cfg);
}

/* ---------- 拖拽排序 ---------- */

/* 列表拖拽排序：命中 options.row 的行可以互相拖动，松手时把新顺序交给
   options.commit。传了 options.handle 时只有按住手柄才能拖；传了 options.scope
   时只在 scope(row) 容器内排序（分组列表）；options.accept(source, target) 可以
   限制哪些行之间允许互换。 */
export function bindDragSort(list, options) {
  if (!list) return;
  const selector = options.row;
  const keyOf = options.key;
  const commit = options.commit;
  const handle = options.handle || "";
  const allow = options.allow || null;
  const scope = options.scope || null;
  const accept = options.accept || null;
  let dragging = null;
  let draggingRow = null;

  const clear = function () {
    draggingRow = null;
    qsa(selector, list).forEach(function (node) {
      node.classList.remove("is-dragging", "drop-before", "drop-after");
      if (handle) node.draggable = false;
    });
  };

  if (handle) {
    list.addEventListener("mousedown", function (event) {
      const grip = event.target.closest(handle);
      const row = grip ? grip.closest(selector) : null;
      if (row) row.draggable = true;
    });
    list.addEventListener("mouseup", clear);
  }

  list.addEventListener("dragstart", function (event) {
    const row = event.target.closest(selector);
    // 不是本列表的行就直接走开：同一个容器上可能绑着两套排序（歌单详情里
    // 曲目和条件行各一套），在这里 preventDefault 会把对方的拖动一起取消。
    if (!row) return;
    // 列表被搜索过滤过时不允许拖：这时 DOM 里只有一部分行，按它排会把
    // 没显示出来的那些甩到末尾去。
    if (allow && !allow()) {
      event.preventDefault();
      return;
    }
    dragging = keyOf(row);
    draggingRow = row;
    row.classList.add("is-dragging");
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", dragging);
    }
  });

  list.addEventListener("dragover", function (event) {
    const row = event.target.closest(selector);
    if (!row || dragging === null) return;
    if (accept && draggingRow && !accept(draggingRow, row)) return;
    event.preventDefault();
    qsa(selector, list).forEach(function (node) {
      node.classList.remove("drop-before", "drop-after");
    });
    const rect = row.getBoundingClientRect();
    row.classList.add(event.clientY > rect.top + rect.height / 2 ? "drop-after" : "drop-before");
  });

  list.addEventListener("drop", function (event) {
    const row = event.target.closest(selector);
    if (!row || dragging === null) return;
    if (accept && draggingRow && !accept(draggingRow, row)) return;
    event.preventDefault();
    const after = row.classList.contains("drop-after");
    const moved = dragging;
    const source = draggingRow;
    dragging = null;
    const container = scope ? scope(row) : list;
    const nodes = qsa(selector, container || list);
    const from = nodes.indexOf(source);
    const target = nodes.indexOf(row);
    // 落在自己身上（包括「拖到自己的上一条」这种手抖）什么都不做：
    // 先把源摘掉再按目标找位置，会把「自己」算成找不到、甩到末尾去。
    if (from === -1 || target === -1 || from === target) {
      draggingRow = null;
      return;
    }
    let index = target + (after ? 1 : 0);
    if (from < index) index -= 1;
    draggingRow = null;
    if (index === from) return;
    const keys = nodes.map(function (node) {
      return keyOf(node);
    });
    keys.splice(from, 1);
    keys.splice(index, 0, moved);
    commit(keys, source);
  });

  list.addEventListener("dragend", clear);
}

/* ---------- 后台任务轮询 ---------- */

/* 轮询 ``poll_task``：运行中交给 onRunning；结束交给 onDone；连续 3 次拿不到
   任务才认为桥接断了，调用 onUnavailable 让页面自己解锁。 */
export function watchTask(taskId, handlers) {
  let misses = 0;
  async function poll() {
    const task = await call("poll_task", taskId);
    if (!task) {
      misses += 1;
      if (misses < 3) {
        window.setTimeout(poll, 500);
        return;
      }
      if (handlers.onUnavailable) handlers.onUnavailable();
      return;
    }
    if (task.state === "running") {
      if (handlers.onRunning) handlers.onRunning(task);
      window.setTimeout(poll, 300);
      return;
    }
    if (handlers.onDone) handlers.onDone(task);
  }
  poll();
}

/* ---------- 列表过滤 ---------- */

/* 按输入框内容过滤 ``rowSelector`` 行（行上要有 ``data-name``）。 */
export function filterPickRows(input, list, rowSelector) {
  if (!input || !list) return;
  const query = input.value.trim().toLowerCase();
  qsa(rowSelector || ".pick-row", list).forEach(function (row) {
    row.hidden = Boolean(query) && row.dataset.name.indexOf(query) === -1;
  });
}

/* ---------- 番茄钟下拉选项 ---------- */

/* 第一项是「无」，其余从记录数组按字段映射成 {value, label}。 */
export function noneFirstOptions(items, valueKey, labelKey) {
  return [{ value: "", label: T("pomodoro.none") }].concat(
    (items || []).map(function (item) {
      return { value: item[valueKey], label: item[labelKey] };
    })
  );
}

/* ``{value, label}`` 列表：label 用 ``prefix + "." + value`` 查语言包。 */
export function pomodoroValueOptions(prefix, values) {
  return (values || []).map(function (value) {
    return { value: value, label: T(prefix + "." + value) };
  });
}

/* 时长模式：名称 · 分段摘要。 */
export function pomodoroModeOptionsFor(modes) {
  return (modes || []).map(function (mode) {
    return { value: mode.uid, label: mode.name + " · " + mode.summary };
  });
}
