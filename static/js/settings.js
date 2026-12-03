/* Settings */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml, formatBytes } = VL;
  let loadedSettings = null;

  function toolCard(name, ok, detail) {
    return `<div class="card tool-card">
      <div class="tc-head">
        <span class="status-dot ${ok ? "" : "bad"}"></span>
        <strong>${escapeHtml(name)}</strong>
        <span class="badge ${ok ? "success" : "danger"}" style="margin-left:auto">${ok ? "OK" : "Thiếu"}</span>
      </div>
      <div class="tc-version">${escapeHtml(detail || "—")}</div>
    </div>`;
  }

  function render(status) {
    const tools = $("setTools");
    tools.innerHTML = [
      toolCard("FFmpeg", !!(status.ffmpeg && status.ffmpeg.available), status.ffmpeg?.version || status.ffmpeg?.path || "Chưa cấu hình"),
      toolCard("FFprobe", !!(status.ffprobe && status.ffprobe.available), status.ffprobe?.version || status.ffprobe?.path || "Chưa cấu hình"),
      toolCard("FFmpeg capabilities", !!(status.capabilities && status.capabilities.ok), status.capabilities?.ok ? "Encoder / decoder / filter đầy đủ" : `Thiếu: ${[...(status.capabilities?.missing_encoders || []), ...(status.capabilities?.missing_filters || [])].slice(0, 4).join(", ") || "chưa kiểm tra"}`),
      toolCard("OpenCV", !!status.opencv, status.opencv ? `opencv-python-headless ${status.opencv}` : "Chưa cài đặt"),
      toolCard("yt-dlp", !!status.ytdlp, status.ytdlp ? `phiên bản ${status.ytdlp}` : "Chưa cài đặt"),
      toolCard("Python", true, `Python ${status.python}`),
      toolCard("Ổ đĩa", status.disk.free > 1024 ** 3, `${formatBytes(status.disk.free)} trống / ${formatBytes(status.disk.total)}`),
    ].join("");

    $("setStorage").innerHTML = `
      <div class="kv"><div class="k">Uploads</div><div class="v">${formatBytes(status.sizes.uploads)}</div></div>
      <div class="kv"><div class="k">Outputs</div><div class="v">${formatBytes(status.sizes.outputs)}</div></div>
      <div class="kv"><div class="k">Temp</div><div class="v">${formatBytes(status.sizes.temp)}</div></div>
      <div class="kv"><div class="k">Ổ đĩa trống</div><div class="v">${formatBytes(status.disk.free)}</div></div>`;

    $("setPaths").innerHTML = [
      ["Thư mục dự án", status.paths.base, "base"],
      ["Uploads", status.paths.uploads, "uploads"],
      ["Outputs", status.paths.outputs, "outputs"],
      ["Temp", status.paths.temp, "temp"],
    ].map(([label, path, target]) => `
      <div class="kv">
        <div class="k">${escapeHtml(label)}</div>
        <div class="v mono" style="font-size:10px;line-height:1.5">${escapeHtml(path)}</div>
        <button class="btn btn-ghost btn-sm mt-8" data-open-folder="${target}" type="button">${VL.icon("folder")} Mở</button>
      </div>`).join("");

    VL.renderStatus(status);
  }

  function diagRow(label, value, ok) {
    let badge = "";
    if (ok === null) {
      badge = `<span class="badge">Không bắt buộc</span>`;
    } else if (ok !== undefined) {
      badge = `<span class="badge ${ok ? "success" : "danger"}">${ok ? "OK" : "Thiếu"}</span>`;
    }
    return `<div class="kv">
      <div class="k">${escapeHtml(label)}</div>
      <div class="v" style="display:flex;align-items:center;gap:8px;justify-content:space-between">${escapeHtml(value || "—")}${badge}</div>
    </div>`;
  }

  function renderLastError(last) {
    if (!last) return `<p class="hint">Chưa ghi nhận lỗi nào trong phiên này.</p>`;
    const when = last.at ? new Date(last.at).toLocaleString("vi-VN") : "—";
    const ops = { analyze: "phân tích", extract: "phân tích", download: "tải xuống", probe: "chẩn đoán sâu" };
    const context = last.context
      ? `<div class="mono" style="font-size:10px;line-height:1.5;white-space:pre-wrap;word-break:break-word;margin-top:6px">${escapeHtml(last.context)}</div>`
      : "";
    return `<div class="kv">
        <div class="k">Lỗi gần nhất</div>
        <div class="v" style="display:flex;align-items:center;gap:8px;justify-content:space-between">
          <span>${escapeHtml(last.category || "unknown")}${last.http_status ? ` · HTTP ${last.http_status}` : ""}</span>
          <span class="badge ${last.ip_blocked ? "warn" : "danger"}">${escapeHtml(ops[last.operation] || last.operation || "lỗi")}</span>
        </div>
      </div>
      <p class="hint">${escapeHtml(when)} · ${escapeHtml(last.message || "")}</p>${context}`;
  }

  function renderDiagnostics(diag) {
    const runtime = diag.js_runtime?.available
      ? `${diag.js_runtime.runtime} ${diag.js_runtime.version}`
      : "Không có runtime đạt yêu cầu";
    const cookies = diag.cookies?.configured
      ? `${diag.cookies.source === "env" ? "Render Secret File" : "cookies.txt"} · ${diag.cookies.filename}`
      : "Không dùng cookie";
    const env = [
      diag.environment?.cloud ? "Cloud" : "Local",
      diag.environment?.render ? "Render" : null,
      diag.environment?.commit ? diag.environment.commit.slice(0, 7) : null,
    ].filter(Boolean).join(" · ");
    const deno = diag.deno?.found
      ? `${diag.deno.version || "không rõ phiên bản"}${diag.deno.executes ? "" : " · không chạy được"}`
      : "Không tìm thấy";
    const node = diag.node?.found
      ? `${diag.node.version || "không rõ phiên bản"}${diag.node.executes ? "" : " · không chạy được"}`
      : "Không tìm thấy";
    const nodeOk = !!(diag.node?.found && diag.node?.meets_minimum && diag.node?.executes);
    // Node is only a fallback runtime: when Deno works it is not required, so a
    // missing Node must not look like a failure.
    const nodeBadge = nodeOk ? true : (diag.js_runtime?.available ? null : false);
    const rows = [
      diagRow("Sẵn sàng YouTube", diag.youtube_ready ? "Đủ điều kiện" : "Chưa đủ điều kiện", !!diag.youtube_ready),
      diagRow("Python", diag.python, undefined),
      diagRow("yt-dlp", diag.yt_dlp || "Chưa cài", !!diag.yt_dlp),
      diagRow("yt-dlp-ejs", diag.yt_dlp_ejs || "Chưa cài", !!diag.yt_dlp_ejs),
      diagRow("Deno", deno, !!diag.deno?.found && !!diag.deno?.meets_minimum && !!diag.deno?.executes),
      diagRow("Node", node, nodeBadge),
      diagRow("Runtime đang dùng", runtime, !!diag.js_runtime?.available),
      diagRow("Cookie", cookies, diag.cookies?.configured ? true : undefined),
      diagRow("Môi trường", env, undefined),
    ];
    const warnings = (diag.warnings || []).map((text) => `<p class="hint">${escapeHtml(text)}</p>`).join("");
    $("setYtDiag").innerHTML = rows.join("") + warnings + (warnings ? "" : `<p class="hint">Không có cảnh báo.</p>`)
      + `<div class="stack-sm mt-16"><p class="hint" style="font-weight:650">Chẩn đoán lỗi</p>${renderLastError(diag.last_error)}</div>`;
  }

  async function loadDiagnostics(force = false) {
    const box = $("setYtDiag");
    if (force) box.innerHTML = `<p class="hint">Đang kiểm tra…</p>`;
    try {
      const data = await VL.api(`/api/downloader/diagnostics${force ? "?refresh=1" : ""}`);
      renderDiagnostics(data.diagnostics);
    } catch (error) {
      box.innerHTML = `<p class="hint">Không kiểm tra được: ${escapeHtml(error.message)}</p>`;
    }
  }

  async function runProbe() {
    const button = $("setYtDiagProbe");
    const box = $("setYtProbe");
    VL.setBusy(button, true, "Đang chạy…");
    box.innerHTML = `<p class="hint">Đang gửi một yêu cầu thử tới YouTube (có thể mất 10–30 giây)…</p>`;
    try {
      const data = await VL.api("/api/downloader/diagnostics/probe", { method: "POST", body: {} });
      const probe = data.probe;
      const badge = probe.ok
        ? `<span class="badge success">OK</span>`
        : `<span class="badge ${probe.ip_blocked ? "warn" : "danger"}">${escapeHtml(probe.category || "lỗi")}</span>`;
      const lines = (probe.lines || []).map((line) =>
        `<div class="mono" style="font-size:10px;line-height:1.5;white-space:pre-wrap;word-break:break-word">${escapeHtml(line)}</div>`
      ).join("");
      box.innerHTML = `<div class="kv">
          <div class="k">Chẩn đoán sâu</div>
          <div class="v" style="display:flex;align-items:center;gap:8px;justify-content:space-between">
            <span>${escapeHtml(probe.title || probe.message || "")}</span>${badge}
          </div>
        </div>
        <p class="hint">${escapeHtml(String(probe.elapsed_ms || 0))} ms${probe.http_status ? ` · HTTP ${probe.http_status}` : ""} · ${escapeHtml(probe.checked_at || "")}</p>
        ${probe.ok ? "" : `<p class="hint">${escapeHtml(probe.message || "")}</p>`}
        ${lines
          ? `<details><summary class="hint">Chi tiết kỹ thuật (đã làm sạch cookie/token)</summary>${lines}</details>`
          : `<p class="hint">Không có dòng chẩn đoán nào được ghi.</p>`}`;
      if (!probe.ok) {
        VL.toast(probe.message || "YouTube từ chối yêu cầu", "error");
        // Keep the "Lỗi gần nhất" block in sync with the probe just run.
        loadDiagnostics();
      }
    } catch (error) {
      box.innerHTML = `<p class="hint">Không chạy được chẩn đoán sâu: ${escapeHtml(error.message)}</p>`;
    } finally {
      VL.setBusy(button, false);
    }
  }

  function fill(settings) {
    loadedSettings = settings;
    $("setWorkers").value = settings.max_workers;
    $("setResourceMode").value = settings.resource_mode || "balanced";
    $("setThreads").value = settings.cpu_threads ?? 0;
    $("setMaxUpload").value = settings.max_upload_mb ?? 12288;
    $("setAllowLocal").checked = !!settings.allow_local_urls;
    $("setCrf").value = settings.default_crf;
    $("setPreset").value = settings.default_preset;
    $("setAudio").value = settings.audio_bitrate;
    $("setCleanup").value = settings.cleanup_hours;
    $("setOutputRetention").value = settings.output_retention_hours ?? 168;
    $("setFfmpegDir").value = settings.ffmpeg_dir || "";
    $("setPort").value = settings.port;
    $("setOpenBrowser").checked = !!settings.open_browser;
  }

  async function load(force = false) {
    try {
      const data = await VL.api("/api/status");
      render(data);
      fill(data.settings);
      const upload = data.limits || {};
      VL.applyUploadLimit(upload.max_upload, upload.max_upload_human);
      if (force) VL.toast("Đã kiểm tra lại công cụ", "success");
    } catch (error) {
      VL.toast(error.message, "error");
    }
  }

  async function save() {
    const button = $("setSave");
    const body = {
      max_workers: Number($("setWorkers").value),
      resource_mode: $("setResourceMode").value,
      cpu_threads: Number($("setThreads").value),
      max_upload_mb: Number($("setMaxUpload").value),
      allow_local_urls: $("setAllowLocal").checked,
      default_crf: Number($("setCrf").value),
      default_preset: $("setPreset").value,
      audio_bitrate: $("setAudio").value,
      cleanup_hours: Number($("setCleanup").value),
      output_retention_hours: Number($("setOutputRetention").value),
      ffmpeg_dir: $("setFfmpegDir").value.trim(),
      port: Number($("setPort").value),
      open_browser: $("setOpenBrowser").checked,
    };
    const portChanged = loadedSettings && Number(loadedSettings.port) !== body.port;
    VL.setBusy(button, true, "Đang lưu…");
    try {
      const data = await VL.api("/api/settings", { method: "POST", body });
      fill(data.settings);
      render(data.status);
      VL.applyUploadLimit(data.max_upload_bytes, data.max_upload_human);
      const hints = [];
      if (portChanged) hints.push("Đã lưu. Khởi động lại VideoLab để áp dụng cổng mới.");
      if (data.notice) hints.push(data.notice);
      $("setSaveHint").textContent = hints.length
        ? hints.join(" ")
        : `Đã lưu lúc ${new Date().toLocaleTimeString("vi-VN")}.`;
      if (data.notice) VL.toast(data.notice, "warn");
      else VL.toast(portChanged ? "Đã lưu. Cần khởi động lại để đổi cổng." : "Đã lưu cài đặt", "success");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
    }
  }

  async function cleanup(scope) {
    const hours = Math.max(1, Number(scope === "outputs" ? $("setOutputRetention").value : $("setCleanHours").value) || 24);
    const message = scope === "outputs"
      ? "Xóa các file output cũ hơn thời gian lưu đã chọn? Hành động này không thể hoàn tác."
      : "Xóa các tệp upload cũ hơn số giờ đã chọn? Hành động này không thể hoàn tác.";
    if ((scope === "uploads" || scope === "outputs") && !confirm(message)) return;
    try {
      const body = { scope, hours };
      if (scope === "outputs") body.confirm = true;
      const data = await VL.api("/api/system/cleanup", { method: "POST", body });
      VL.toast(data.message || "Đã dọn dẹp", "success");
      load();
    } catch (error) {
      VL.toast(error.message, "error");
    }
  }

  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-open-folder]");
    if (!button) return;
    try {
      await VL.api("/api/system/open-folder", { method: "POST", body: { target: button.dataset.openFolder } });
    } catch (error) {
      VL.toast(error.message, "error");
    }
  });

  $("setRefresh").addEventListener("click", () => load(true));
  $("setYtDiagRefresh").addEventListener("click", () => loadDiagnostics(true));
  $("setYtDiagProbe").addEventListener("click", runProbe);
  $("setSave").addEventListener("click", save);
  $("cleanTemp").addEventListener("click", () => cleanup("temp"));
  $("cleanUploads").addEventListener("click", () => cleanup("uploads"));
  $("cleanOutputs").addEventListener("click", () => cleanup("outputs"));
  load();
  loadDiagnostics();
})();
