/* Video Converter */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml } = VL;
  const uploads = [];
  let selectedToken = null;
  const profileMap = {
    original: { crf: 18, preset: "medium", resolution: "source", fps: "source" },
    high: { crf: 18, preset: "slow", resolution: "source", fps: "source" },
    balanced: { crf: 23, preset: "medium", resolution: "source", fps: "source" },
    small: { crf: 28, preset: "veryfast", resolution: "720", fps: "source" },
    web: { crf: 23, preset: "medium", resolution: "1080", fps: "30" },
    mobile: { crf: 26, preset: "veryfast", resolution: "720", fps: "30" },
  };

  function applyProfile() {
    const preset = profileMap[$("convProfile").value];
    if (!preset) return;
    $("convResolution").value = preset.resolution;
    $("convFps").value = preset.fps;
    $("convCrf").value = String(preset.crf);
    $("convCrfValue").textContent = String(preset.crf);
    $("convPreset").value = preset.preset;
  }

  function updateStartState() {
    $("convStart").disabled = uploads.length === 0;
    const format = $("convFormat").options[$("convFormat").selectedIndex].text;
    $("convSummary").textContent = uploads.length
      ? `${uploads.length} video · ${format.split(" — ")[0]} · ${$("convResolution").selectedOptions[0].text} · FPS ${$("convFps").value === "source" ? "gốc" : $("convFps").value}`
      : "Chưa chọn video.";
  }

  function renderFiles() {
    const host = $("convFileList");
    host.innerHTML = "";
    uploads.forEach((upload) => {
      const row = VL.fileRow(upload, (item) => {
        const index = uploads.findIndex((u) => u.token === item.token);
        if (index >= 0) uploads.splice(index, 1);
        if (selectedToken === item.token) selectedToken = uploads[0]?.token || null;
        renderPreview();
        updateStartState();
      });
      if (upload.token === selectedToken) {
        row.style.borderColor = "rgba(124, 92, 255, .45)";
        row.style.background = "rgba(124, 92, 255, .07)";
      }
      row.style.cursor = "pointer";
      row.addEventListener("click", () => {
        selectedToken = upload.token;
        renderFiles();
        renderPreview();
      });
      host.appendChild(row);
    });
    updateStartState();
  }

  function renderPreview() {
    const upload = uploads.find((u) => u.token === selectedToken);
    const card = $("convPreviewCard");
    const video = $("convPreviewVideo");
    if (!upload) {
      card.hidden = true;
      video.removeAttribute("src");
      video.load();
      return;
    }
    card.hidden = false;
    $("convPreviewName").textContent = upload.name;
    const info = upload.info || {};
    $("convPreviewMeta").textContent = `${info.video?.resolution || "—"} · ${info.duration_human || "—"} · ${upload.size_human}`;
    if (video.dataset.token !== upload.token) {
      video.src = upload.url;
      video.dataset.token = upload.token;
      video.load();
    }
  }

  async function handleFiles(files) {
    if (!files.length) return;
    const progress = $("convUploadProgress");
    const bar = $("convUploadBar");
    const text = $("convUploadText");
    const pct = $("convUploadPct");
    progress.hidden = false;
    bar.style.width = "0%";
    text.textContent = `Đang tải lên ${files.length} tệp…`;
    try {
      const data = await VL.uploadFiles(files, (percent) => {
        bar.style.width = `${percent}%`;
        pct.textContent = `${percent.toFixed(0)}%`;
        text.textContent = percent >= 100 ? "Máy chủ đang kiểm tra video…" : `Đang tải lên ${files.length} tệp…`;
      });
      (data.uploads || []).forEach((upload) => uploads.push(upload));
      if (!selectedToken && uploads.length) selectedToken = uploads[0].token;
      renderFiles();
      renderPreview();
      if (data.errors && data.errors.length) {
        VL.toast(data.errors.join(" · "), "warn", "Một số tệp bị bỏ qua");
      }
      if (data.uploads && data.uploads.length) {
        VL.toast(`Đã thêm ${data.uploads.length} video`, "success");
      }
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      progress.hidden = true;
      bar.style.width = "0%";
    }
  }

  function renderTask(task) {
    const host = $("convTasks");
    const existing = host.querySelector(`[data-task-id="${task.id}"]`);
    const card = VL.taskCard(task, { titleLength: 62 });
    if (existing) existing.replaceWith(card);
    else host.appendChild(card);
    $("convTasksCard").hidden = false;
  }

  async function start() {
    if (!uploads.length) return;
    const button = $("convStart");
    const body = {
      tokens: uploads.map((u) => u.token),
      profile: $("convProfile").value,
      format: $("convFormat").value,
      resolution: $("convResolution").value,
      fps: $("convFps").value,
      bitrate: $("convBitrate").value || null,
      crf: Number($("convCrf").value),
      preset: $("convPreset").value,
      audio_mode: $("convAudioMode").value,
      audio_bitrate: $("convAudioBitrate").value,
    };
    VL.setBusy(button, true, "Đang tạo tác vụ…");
    try {
      const data = await VL.api("/api/converter/convert", { method: "POST", body });
      const tasks = data.tasks || [];
      tasks.forEach((task) => { VL.ingestTask(task); renderTask(task); });
      const ids = tasks.map((task) => task.id);
      VL.watchTasks(ids, {
        onUpdate: renderTask,
        onOneDone: (task) => renderTask(task),
        onOneFail: (task) => {
          renderTask(task);
          VL.toast(task.error || "Chuyển đổi thất bại", "error");
        },
        onAllDone: (all) => {
          const ok = all.filter((task) => task.status === "completed").length;
          VL.toast(`Hoàn tất ${ok}/${all.length} video`, ok === all.length ? "success" : "warn", "Chuyển đổi xong");
        },
      });
      $("convTasksCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
      VL.toast(`Đã đưa ${tasks.length} tác vụ vào hàng đợi`, "info");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
      updateStartState();
    }
  }

  VL.bindDropzone($("convDropzone"), $("convInput"), handleFiles);
  $("convCrf").addEventListener("input", () => { $("convCrfValue").textContent = $("convCrf").value; });
  $("convProfile").addEventListener("change", () => { applyProfile(); updateStartState(); });
  ["convFormat", "convResolution", "convFps"].forEach((id) => $(id).addEventListener("change", updateStartState));
  applyProfile();
  $("convStart").addEventListener("click", start);
  $("convAudioMode").addEventListener("change", () => {
    const disabled = $("convAudioMode").value === "mute";
    $("convAudioBitrate").disabled = disabled;
  });
  $("convFormat").addEventListener("change", () => {
    const isWebm = $("convFormat").value === "webm";
    if (isWebm) $("convAudioMode").value = "encode";
    $("convAudioMode").querySelector('option[value="copy"]').disabled = isWebm;
  });
  updateStartState();
})();
