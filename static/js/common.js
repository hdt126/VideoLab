/* VideoLab shared front-end utilities */
(function () {
  "use strict";

  const state = {
    tasks: new Map(),
    listeners: new Set(),
    polling: false,
    timer: null,
    status: null,
  };

  const ICONS = "/static/assets/icons.svg";

  function icon(name, cls = "icon") {
    return `<svg class="${cls}"><use href="${ICONS}#i-${name}"></use></svg>`;
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function csrfHeader() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? (meta.getAttribute("content") || "") : "";
  }

  async function api(path, options = {}) {
    const opts = { method: options.method || "GET", headers: { ...(options.headers || {}) }, signal: options.signal };
    const token = csrfHeader();
    if (token) opts.headers["X-CSRF-Token"] = token;
    if (options.body !== undefined) {
      if (options.body instanceof FormData) {
        opts.body = options.body;
      } else {
        opts.headers["Content-Type"] = "application/json";
        opts.body = JSON.stringify(options.body);
      }
    }
    const response = await fetch(path, opts);
    const text = await response.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); } catch { data = { error: text.slice(0, 400) }; }
    }
    if (!response.ok) {
      const message = (data && (data.error || data.message)) || `Yêu cầu thất bại (${response.status})`;
      const error = new Error(message);
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  function toast(message, type = "info", title = "") {
    const host = document.getElementById("toasts");
    if (!host) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    const iconName = type === "success" ? "check" : type === "error" ? "alert" : type === "warn" ? "alert" : "info";
    const fallbackTitle = { success: "Thành công", error: "Có lỗi xảy ra", warn: "Lưu ý", info: "Thông báo" }[type] || "Thông báo";
    el.innerHTML = `${icon(iconName)}
      <div class="toast-body">
        <div class="toast-title">${escapeHtml(title || fallbackTitle)}</div>
        <div>${escapeHtml(message)}</div>
      </div>
      <button class="toast-close" aria-label="Đóng">${icon("x")}</button>`;
    host.appendChild(el);
    const remove = () => {
      el.classList.add("out");
      setTimeout(() => el.remove(), 260);
    };
    el.querySelector(".toast-close").addEventListener("click", remove);
    setTimeout(remove, type === "error" ? 9000 : 5000);
  }

  function formatBytes(bytes) {
    if (bytes === null || bytes === undefined || isNaN(bytes)) return "—";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let value = Number(bytes);
    let i = 0;
    while (value >= 1024 && i < units.length - 1) { value /= 1024; i += 1; }
    return `${i === 0 ? Math.round(value) : value.toFixed(1)} ${units[i]}`;
  }

  function formatDuration(seconds) {
    if (seconds === null || seconds === undefined || isNaN(seconds)) return "--:--";
    const total = Math.max(0, Math.floor(Number(seconds)));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
  }

  function formatTimecode(seconds) {
    if (seconds === null || seconds === undefined || isNaN(seconds)) return "00:00:00";
    const value = Math.max(0, Number(seconds));
    const h = Math.floor(value / 3600);
    const m = Math.floor((value % 3600) / 60);
    const s = Math.floor(value % 60);
    const ms = Math.round((value - Math.floor(value)) * 1000);
    const base = `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    return ms ? `${base}.${String(ms).padStart(3, "0")}` : base;
  }

  function parseTimecode(value) {
    if (value === null || value === undefined || value === "") return 0;
    if (typeof value === "number") return Math.max(0, value);
    const text = String(value).trim().replace(",", ".");
    if (/^\d+(\.\d+)?$/.test(text)) return Math.max(0, parseFloat(text));
    const parts = text.split(":").map((part) => parseFloat(part));
    if (parts.some((n) => isNaN(n))) return NaN;
    if (parts.length === 2) return parts[0] * 60 + parts[1];
    if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
    return NaN;
  }

  function timeAgo(timestamp) {
    if (!timestamp) return "";
    const diff = Math.max(0, Date.now() / 1000 - Number(timestamp));
    if (diff < 45) return "vừa xong";
    if (diff < 3600) return `${Math.floor(diff / 60)} phút trước`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} giờ trước`;
    return `${Math.floor(diff / 86400)} ngày trước`;
  }

  function truncate(text, max = 70) {
    const value = String(text ?? "");
    return value.length > max ? `${value.slice(0, max - 1)}…` : value;
  }

  function setBusy(button, busy, busyLabel = "Đang xử lý…") {
    if (!button) return;
    if (busy) {
      button.dataset.originalHtml = button.innerHTML;
      button.disabled = true;
      button.classList.add("loading");
      button.innerHTML = `<span class="spinner"></span><span>${escapeHtml(busyLabel)}</span>`;
    } else {
      button.disabled = false;
      button.classList.remove("loading");
      if (button.dataset.originalHtml) button.innerHTML = button.dataset.originalHtml;
    }
  }

  function uploadLimit() {
    const meta = document.querySelector('meta[name="vl-max-upload"]');
    const bytes = Number(meta?.content || 0);
    if (!bytes) return null;
    const human = document.querySelector('meta[name="vl-max-upload-human"]')?.content || "";
    return { bytes, human };
  }

  function applyUploadLimit(bytes, human) {
    const size = Number(bytes);
    if (!size) return;
    const label = human || "";
    let meta = document.querySelector('meta[name="vl-max-upload"]');
    if (!meta) {
      meta = document.createElement("meta");
      meta.name = "vl-max-upload";
      document.head.appendChild(meta);
    }
    meta.content = String(size);
    let humanMeta = document.querySelector('meta[name="vl-max-upload-human"]');
    if (!humanMeta) {
      humanMeta = document.createElement("meta");
      humanMeta.name = "vl-max-upload-human";
      document.head.appendChild(humanMeta);
    }
    humanMeta.content = label;
  }

  async function refreshUploadLimit() {
    try {
      const response = await fetch("/api/status", { headers: { Accept: "application/json" } });
      if (!response.ok) return null;
      const data = await response.json();
      const limits = data.limits || {};
      if (!limits.max_upload) return null;
      applyUploadLimit(limits.max_upload, limits.max_upload_human);
      return { bytes: Number(limits.max_upload), human: limits.max_upload_human || "" };
    } catch {
      return null;
    }
  }

  function uploadFiles(files, onProgress) {
    return new Promise((resolve, reject) => {
      if (!files || !files.length) { reject(new Error("Chưa chọn tệp")); return; }
      const list = Array.from(files);
      const largest = list.reduce((max, file) => (file.size > max.size ? file : max), list[0]);
      const overhead = 1024 * list.length;
      const total = list.reduce((sum, file) => sum + file.size, 0);
      // Check the size before sending: when the request body is over the
      // server limit the connection can be cut before the 413 JSON arrives,
      // which would otherwise surface as a vague network error.
      const limit = uploadLimit();
      if (limit && (largest.size > limit.bytes || total + overhead > limit.bytes)) {
        const name = list.length > 1 ? "Các tệp đã chọn" : `"${largest.name}"`;
        const human = limit.human || formatBytes(limit.bytes);
        reject(new Error(`${name} vượt giới hạn tải lên ${human}. Hãy chọn tệp nhỏ hơn.`));
        return;
      }
      const form = new FormData();
      list.forEach((file) => form.append("files", file));
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/upload");
      const csrf = csrfHeader();
      if (csrf) xhr.setRequestHeader("X-CSRF-Token", csrf);
      xhr.upload.addEventListener("progress", (event) => {
        if (event.lengthComputable && onProgress) onProgress((event.loaded / event.total) * 100);
      });
      xhr.addEventListener("load", () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText || "{}"); } catch { data = {}; }
        if (xhr.status >= 200 && xhr.status < 300) { resolve(data); return; }
        if (xhr.status === 413) {
          // Some servers/proxies reject the body before Flask can return JSON.
          const human = limit ? (limit.human || formatBytes(limit.bytes)) : "";
          reject(new Error(data.error || `Tệp quá lớn so với giới hạn tải lên${human ? ` ${human}` : ""}. Hãy chọn tệp nhỏ hơn.`));
          return;
        }
        reject(new Error(data.error || `Tải lên thất bại (${xhr.status})`));
      });
      xhr.addEventListener("error", async () => {
        // A dropped connection is often the server/proxy cutting an oversized
        // body. Re-read the live limit so a tab opened before a settings change
        // still gets an accurate answer instead of a vague network error.
        const current = await refreshUploadLimit();
        if (current && (largest.size > current.bytes || total + overhead > current.bytes)) {
          const name = list.length > 1 ? "Các tệp đã chọn" : `"${largest.name}"`;
          const human = current.human || formatBytes(current.bytes);
          reject(new Error(`${name} vượt giới hạn tải lên ${human}. Hãy chọn tệp nhỏ hơn.`));
          return;
        }
        reject(new Error("Không kết nối được tới VideoLab"));
      });
      xhr.addEventListener("abort", () => reject(new Error("Đã hủy tải lên")));
      xhr.send(form);
    });
  }

  function bindDropzone(zone, input, onFiles, options = {}) {
    if (!zone || !input) return;
    const open = () => input.click();
    zone.addEventListener("click", (event) => {
      if (event.target.closest("button") && !event.target.closest(".dz-browse")) return;
      open();
    });
    zone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); }
    });
    ["dragenter", "dragover"].forEach((name) => zone.addEventListener(name, (event) => {
      event.preventDefault();
      event.stopPropagation();
      zone.classList.add("dragover");
    }));
    ["dragleave", "drop"].forEach((name) => zone.addEventListener(name, (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (name === "dragleave" && zone.contains(event.relatedTarget)) return;
      zone.classList.remove("dragover");
    }));
    zone.addEventListener("drop", (event) => {
      const files = Array.from(event.dataTransfer?.files || []);
      if (files.length) onFiles(files, event);
    });
    input.addEventListener("change", () => {
      const files = Array.from(input.files || []);
      if (files.length) onFiles(files);
      input.value = "";
    });
    if (!zone.hasAttribute("tabindex")) zone.tabIndex = 0;
    if (!zone.hasAttribute("role")) zone.setAttribute("role", "button");
    void options;
  }

  function fileRow(upload, onRemove) {
    const el = document.createElement("div");
    el.className = "file-item";
    el.dataset.token = upload.token;
    el.innerHTML = `
      <div class="file-ico">${icon("film")}</div>
      <div class="file-meta">
        <div class="file-name" title="${escapeHtml(upload.name)}">${escapeHtml(upload.name)}</div>
        <div class="file-sub">${escapeHtml(upload.duration_human || "")} · ${escapeHtml(upload.size_human || "")}</div>
      </div>
      <button type="button" class="file-remove" title="Bỏ chọn">${icon("x")}</button>`;
    el.querySelector(".file-remove").addEventListener("click", (event) => {
      event.stopPropagation();
      if (onRemove) onRemove(upload, el);
      el.remove();
    });
    return el;
  }

  function statusBadge(status) {
    const labels = { queued: "Đang chờ", running: "Đang chạy", completed: "Hoàn tất", failed: "Thất bại", cancelled: "Đã hủy" };
    return `<span class="status-badge ${escapeHtml(status)}"><i class="dot"></i>${labels[status] || escapeHtml(status)}</span>`;
  }

  function outputList(outputs) {
    if (!outputs || !outputs.length) return "";
    return `<div class="result-list">${outputs.map((output) => `
      <div class="result-item">
        <div class="r-ico">${icon("check")}</div>
        <div class="r-meta">
          <div class="r-name" title="${escapeHtml(output.name)}">${escapeHtml(output.label || output.name)}</div>
          <div class="r-sub">${escapeHtml(output.size_human || formatBytes(output.size))}</div>
        </div>
        <div class="r-actions">
          <a class="btn btn-sm btn-ghost" href="${escapeHtml(output.url)}" target="_blank" rel="noopener" title="Xem">${icon("eye")}</a>
          <a class="btn btn-sm btn-primary" href="${escapeHtml(output.download_url || output.url)}" title="Tải xuống">${icon("download")}</a>
        </div>
      </div>`).join("")}</div>`;
  }

  function taskCard(task, options = {}) {
    const el = document.createElement("div");
    el.className = `task-card ${task.status}`;
    el.dataset.taskId = task.id;
    const active = task.status === "queued" || task.status === "running";
    const percent = Math.max(0, Math.min(100, Number(task.progress) || 0));
    const outputs = (task.result && task.result.outputs) || [];
    el.innerHTML = `
      <div class="task-top">
        <div class="grow">
          <div class="task-title">${escapeHtml(truncate(task.label, options.titleLength || 80))}</div>
          <div class="task-sub">${escapeHtml(task.kind)} · ${escapeHtml(timeAgo(task.created_at))}</div>
        </div>
        ${statusBadge(task.status)}
        <div class="task-actions">
          ${active ? `<button type="button" class="icon-btn" data-action="cancel" title="Hủy tác vụ">${icon("x")}</button>` : `<button type="button" class="icon-btn" data-action="remove" title="Xóa khỏi danh sách">${icon("trash")}</button>`}
        </div>
      </div>
      ${active ? `<div class="progress"><div class="progress-bar ${task.status === "queued" ? "indeterminate" : ""}" style="width:${percent}%"></div></div>
        <div class="task-progress-text"><span>${escapeHtml(task.message || "")}</span><span>${percent.toFixed(0)}%</span></div>` : ""}
      ${task.status === "failed" && task.error ? `<div class="task-error">${escapeHtml(task.error)}</div>` : ""}
      ${task.status === "completed" && outputs.length && options.showResult !== false ? `<div class="task-result">${outputList(outputs)}</div>` : ""}
    `;
    const cancel = el.querySelector('[data-action="cancel"]');
    if (cancel) cancel.addEventListener("click", () => cancelTask(task.id));
    const remove = el.querySelector('[data-action="remove"]');
    if (remove) remove.addEventListener("click", () => removeTask(task.id));
    return el;
  }

  async function cancelTask(id) {
    try {
      await api(`/api/tasks/${encodeURIComponent(id)}/cancel`, { method: "POST" });
      toast("Đã gửi yêu cầu hủy tác vụ", "warn");
      pollNow();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function removeTask(id) {
    try {
      await api(`/api/tasks/${encodeURIComponent(id)}`, { method: "DELETE" });
      state.tasks.delete(id);
      renderActivity();
      pollNow();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function ingestTask(task) {
    if (!task || !task.id) return;
    state.tasks.set(task.id, task);
    renderActivity();
    updateBadge();
  }

  function watchTask(id, handlers = {}) {
    let lastStatus = null;
    const fn = (tasks) => {
      const task = tasks.find((item) => item.id === id) || state.tasks.get(id);
      if (!task) return;
      if (handlers.onUpdate) handlers.onUpdate(task);
      if (task.status !== lastStatus) {
        lastStatus = task.status;
        if (task.status === "completed" && handlers.onDone) handlers.onDone(task);
        if (task.status === "failed" && handlers.onFail) handlers.onFail(task);
        if (task.status === "cancelled" && handlers.onCancel) handlers.onCancel(task);
      }
    };
    state.listeners.add(fn);
    const existing = state.tasks.get(id);
    if (existing) fn([existing]);
    return () => state.listeners.delete(fn);
  }

  function watchTasks(ids, handlers = {}) {    const set = new Set(ids);
    const finished = new Set();
    let last = {};
    const fn = (tasks) => {
      const current = tasks.filter((task) => set.has(task.id));
      if (!current.length) return;
      current.forEach((task) => {
        if (handlers.onUpdate) handlers.onUpdate(task);
        const prev = last[task.id];
        if (prev !== task.status) {
          last[task.id] = task.status;
          if (task.status === "completed" && handlers.onOneDone) handlers.onOneDone(task);
          if (task.status === "failed" && handlers.onOneFail) handlers.onOneFail(task);
          if (task.status === "cancelled" && handlers.onOneCancel) handlers.onOneCancel(task);
        }
        if (["completed", "failed", "cancelled"].includes(task.status)) finished.add(task.id);
      });
      if (finished.size === set.size && handlers.onAllDone) {
        handlers.onAllDone(current);
        state.listeners.delete(fn);
      }
    };
    state.listeners.add(fn);
    return () => state.listeners.delete(fn);
  }

  function subscribeTasks(callback) {
    state.listeners.add(callback);
    const tasks = [...state.tasks.values()];
    if (tasks.length) {
      try { callback(tasks); } catch (error) { console.error(error); }
    }
    return () => state.listeners.delete(callback);
  }

  async function pollNow() {
    if (state.polling) return;
    state.polling = true;
    try {
      const data = await api("/api/tasks?limit=60");
      const tasks = data.tasks || [];
      const next = new Map();
      tasks.forEach((task) => next.set(task.id, task));
      state.tasks = next;
      updateBadge();
      renderActivity();
      state.listeners.forEach((listener) => {
        try { listener(tasks); } catch (error) { console.error(error); }
      });
    } catch (error) {
      /* silent: the server may be starting */
    } finally {
      state.polling = false;
    }
  }

  function updateBadge() {
    const badge = document.getElementById("activityBadge");
    if (!badge) return;
    const active = [...state.tasks.values()].filter((task) => task.status === "running" || task.status === "queued").length;
    badge.hidden = active === 0;
    badge.textContent = String(active);
  }

  function renderActivity() {
    const list = document.getElementById("activityList");
    const sub = document.getElementById("activitySub");
    if (!list) return;
    const tasks = [...state.tasks.values()].sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
    const active = tasks.filter((task) => task.status === "running" || task.status === "queued");
    const recent = tasks.filter((task) => !["running", "queued"].includes(task.status)).slice(0, 8);
    if (sub) sub.textContent = tasks.length ? `${active.length} đang chạy · ${tasks.length} tác vụ` : "Chưa có tác vụ nào";
    if (!tasks.length) {
      list.innerHTML = `<div class="empty-mini">Các tác vụ đang chạy và gần đây sẽ xuất hiện ở đây.</div>`;
      return;
    }
    list.innerHTML = "";
    [...active, ...recent].forEach((task) => {
      list.appendChild(taskCard(task, { titleLength: 64, showResult: false }));
    });
  }

  async function loadStatus() {
    try {
      const status = await api("/api/status");
      state.status = status;
      renderStatus(status);
      return status;
    } catch (error) {
      const pill = document.getElementById("toolPill");
      if (pill) pill.querySelector(".status-dot")?.classList.add("bad");
      return null;
    }
  }

  function renderStatus(status) {
    const dot = document.querySelector("#sysStatus .status-dot");
    const text = document.querySelector("#sysStatus .sys-status-text");
    const pillDot = document.querySelector("#toolPill .status-dot");
    const pillText = document.getElementById("toolPillText");
    const ok = status.ffmpeg && status.ffmpeg.available;
    [dot, pillDot].forEach((element) => {
      if (!element) return;
      element.classList.remove("loading", "bad", "warn");
      element.classList.add(ok ? "ok" : "bad");
      element.style.background = ok ? "" : "var(--danger)";
    });
    if (text) {
      text.textContent = ok
        ? `FFmpeg sẵn sàng · OpenCV ${status.opencv || "?"}`
        : "Thiếu FFmpeg – mở Settings";
      text.style.color = ok ? "" : "var(--danger)";
    }
    if (pillText) pillText.textContent = ok ? "FFmpeg OK" : "Thiếu FFmpeg";
    const pill = document.getElementById("toolPill");
    if (pill) pill.title = ok ? (status.ffmpeg.version || "FFmpeg sẵn sàng") : "Chưa tìm thấy FFmpeg";
    const warning = document.getElementById("ffmpegWarning");
    if (warning) {
      warning.hidden = ok;
      const warningText = document.getElementById("ffmpegWarningText");
      if (warningText) warningText.textContent = ok ? "" : (status.hint || "FFmpeg chưa sẵn sàng. Mở Settings để cấu hình đường dẫn executable.");
    }
    const storage = document.getElementById("storageMini");
    if (storage && status.disk && status.disk.total) {
      storage.hidden = false;
      const free = document.getElementById("storageFree");
      const meter = document.getElementById("storageMeter");
      if (free) free.textContent = `${formatBytes(status.disk.free)} trống`;
      if (meter) meter.style.width = `${Math.min(100, (status.disk.used / status.disk.total) * 100).toFixed(1)}%`;
    }
  }

  function bindTabs(root = document) {
    root.querySelectorAll("[data-tabs]").forEach((group) => {
      const buttons = group.querySelectorAll("[data-tab]");
      const scope = group.closest("[data-tab-scope]") || document;
      buttons.forEach((button) => {
        button.addEventListener("click", () => {
          buttons.forEach((item) => item.classList.toggle("active", item === button));
          scope.querySelectorAll("[data-tab-panel]").forEach((panel) => {
            panel.classList.toggle("active", panel.dataset.tabPanel === button.dataset.tab);
          });
        });
      });
    });
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(() => toast("Đã sao chép", "success"));
    } else {
      const area = document.createElement("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      try { document.execCommand("copy"); toast("Đã sao chép", "success"); } catch { toast("Không sao chép được", "error"); }
      area.remove();
    }
  }

  function init() {
    const menuBtn = document.getElementById("menuBtn");
    const backdrop = document.getElementById("sidebarBackdrop");
    const closeNav = () => document.body.classList.remove("nav-open");
    if (menuBtn) menuBtn.addEventListener("click", () => document.body.classList.toggle("nav-open"));
    if (backdrop) backdrop.addEventListener("click", closeNav);
    document.querySelectorAll(".nav-item").forEach((link) => link.addEventListener("click", closeNav));

    const activityBtn = document.getElementById("activityBtn");
    const panel = document.getElementById("activityPanel");
    const close = document.getElementById("activityClose");
    const toggle = (force) => {
      if (!panel) return;
      const open = force !== undefined ? force : !panel.classList.contains("open");
      panel.classList.toggle("open", open);
      panel.setAttribute("aria-hidden", open ? "false" : "true");
    };
    if (activityBtn) activityBtn.addEventListener("click", () => toggle());
    if (close) close.addEventListener("click", () => toggle(false));
    document.addEventListener("keydown", (event) => { if (event.key === "Escape") { toggle(false); closeNav(); } });

    const clear = document.getElementById("activityClear");
    if (clear) clear.addEventListener("click", async () => {
      const terminal = [...state.tasks.values()].filter((task) => !["running", "queued"].includes(task.status));
      if (!terminal.length) { toast("Không có lịch sử để xóa", "info"); return; }
      await Promise.allSettled(terminal.map((task) => api(`/api/tasks/${encodeURIComponent(task.id)}`, { method: "DELETE" })));
      pollNow();
    });

    const pill = document.getElementById("toolPill");
    if (pill) pill.addEventListener("click", () => { window.location.href = "/settings"; });

    bindTabs(document);
    loadStatus();
    pollNow();
    state.timer = setInterval(pollNow, 1600);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) pollNow(); });
  }

  window.VL = {
    api, toast, icon, escapeHtml, formatBytes, formatDuration, formatTimecode, parseTimecode, timeAgo, truncate,
    setBusy, uploadFiles, uploadLimit, applyUploadLimit, refreshUploadLimit, bindDropzone, fileRow, statusBadge, outputList, taskCard,
    cancelTask, removeTask, ingestTask, watchTask, watchTasks, subscribeTasks, pollNow,
    loadStatus, renderStatus, bindTabs, copyText, state,
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
