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
      $("setSaveHint").textContent = portChanged
        ? "Đã lưu. Khởi động lại VideoLab để áp dụng cổng mới."
        : `Đã lưu lúc ${new Date().toLocaleTimeString("vi-VN")}.`;
      VL.toast(portChanged ? "Đã lưu. Cần khởi động lại để đổi cổng." : "Đã lưu cài đặt", "success");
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
  $("setSave").addEventListener("click", save);
  $("cleanTemp").addEventListener("click", () => cleanup("temp"));
  $("cleanUploads").addEventListener("click", () => cleanup("uploads"));
  $("cleanOutputs").addEventListener("click", () => cleanup("outputs"));
  load();
})();
