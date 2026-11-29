/* Text Remover */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml } = VL;
  let upload = null;
  let editor = null;
  let controller = null;
  let duration = 0;

  function updateState() {
    const regions = editor ? editor.getRegions() : [];
    const ready = !!upload && regions.length > 0;
    $("trStartBtn").disabled = !ready;
    $("trPreviewBtn").disabled = !ready;
    $("trRegionCount").textContent = `${regions.length} vùng`;
    if (!upload) $("trActionHint").textContent = "Tải video và chọn ít nhất một vùng chữ.";
    else if (!regions.length) $("trActionHint").textContent = "Kéo chuột trên video để chọn vùng chữ cần xóa.";
    else $("trActionHint").textContent = `Sẵn sàng xử lý ${regions.length} vùng · ${VL.formatDuration(duration)} video.`;
  }

  function renderChips(regions) {
    const host = $("trRegionChips");
    host.innerHTML = "";
    regions.forEach((region, index) => {
      const chip = document.createElement("span");
      chip.className = "region-chip";
      chip.innerHTML = `Vùng ${index + 1} · ${(region.w * 100).toFixed(0)}×${(region.h * 100).toFixed(0)}%
        <button type="button" title="Xóa vùng">${VL.icon("x")}</button>`;
      chip.addEventListener("click", (event) => {
        if (event.target.closest("button")) return;
        editor.selected = index;
        editor.redraw();
      });
      chip.querySelector("button").addEventListener("click", (event) => {
        event.stopPropagation();
        const next = editor.getRegions().filter((_, i) => i !== index);
        editor.setRegions(next);
      });
      host.appendChild(chip);
    });
    updateState();
  }

  function updateRangeHint() {
    const start = VL.parseTimecode($("trStart").value);
    const end = VL.parseTimecode($("trEnd").value);
    if (isNaN(start) || isNaN(end) || end <= start) {
      $("trRangeHint").textContent = "Khoảng thời gian chưa hợp lệ.";
      return;
    }
    $("trRangeHint").textContent = `Xử lý ${VL.formatTimecode(start)} → ${VL.formatTimecode(end)} (${VL.formatDuration(end - start)}).`;
  }

  function resetPreview() {
    const preview = $("trPreview");
    preview.hidden = true;
    preview.innerHTML = "";
  }

  function setupEditor() {
    if (!editor) {
      editor = new VL.RegionEditor($("trVideo"), $("trCanvas"), {
        onChange: (regions) => { renderChips(regions); updateState(); },
      });
      controller = new VL.VideoController($("trVideo"), {
        playBtn: $("trPlay"), seek: $("trSeek"), timeLabel: $("trTime"),
      });
    }
    editor.setRegions([]);
  }

  function renderFile() {
    const host = $("trFileList");
    host.innerHTML = "";
    if (!upload) {
      $("trEditorCard").hidden = true;
      if (editor) editor.setRegions([]);
      return;
    }
    host.appendChild(VL.fileRow(upload, () => {
      upload = null;
      duration = 0;
      $("trVideo").removeAttribute("src");
      $("trVideo").load();
      if (editor) editor.setRegions([]);
      renderFile();
      updateState();
    }));
    $("trEditorCard").hidden = false;
    setupEditor();
    const video = $("trVideo");
    video.src = upload.url;
    video.dataset.token = upload.token;
    video.load();
    video.onloadedmetadata = () => {
      duration = Number.isFinite(video.duration) ? video.duration : (upload.info?.duration || 0);
      $("trStart").value = VL.formatTimecode(0);
      $("trEnd").value = VL.formatTimecode(duration);
      $("trSeek").max = duration;
      updateRangeHint();
      updateState();
    };
    resetPreview();
    updateRangeHint();
    updateState();
  }

  async function handleFiles(files) {
    if (!files.length) return;
    const progress = $("trUploadProgress");
    progress.hidden = false;
    $("trUploadBar").style.width = "0%";
    try {
      const data = await VL.uploadFiles([files[0]], (percent) => {
        $("trUploadBar").style.width = `${percent}%`;
        $("trUploadPct").textContent = `${percent.toFixed(0)}%`;
        $("trUploadText").textContent = percent >= 100 ? "Máy chủ đang kiểm tra video…" : "Đang tải lên…";
      });
      upload = (data.uploads || [])[0] || null;
      if (!upload) throw new Error((data.errors || ["Không tải lên được video"])[0]);
      renderFile();
      VL.toast("Đã tải video lên. Hãy kéo chuột để chọn vùng chữ.", "success");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      progress.hidden = true;
    }
  }

  function renderTask(task) {
    const host = $("trTasks");
    const existing = host.querySelector(`[data-task-id="${task.id}"]`);
    const card = VL.taskCard(task, { titleLength: 62 });
    if (existing) existing.replaceWith(card);
    else host.appendChild(card);
    $("trTaskCard").hidden = false;
  }

  function renderResult(task) {
    const result = task.result || {};
    const outputs = result.outputs || [];
    const body = $("trResultBody");
    body.innerHTML = `
      <div class="result-hero">
        <div class="rh-icon">${VL.icon("check")}</div>
        <div class="grow">
          <h3>Đã xử lý ${escapeHtml(String(result.processed_frames || 0))} khung hình</h3>
          <p>${escapeHtml(String(result.regions || 0))} vùng · ${escapeHtml(result.method || "")} · ${result.temporal ? "Optical Flow temporal" : "không temporal"} · giữ âm thanh gốc</p>
        </div>
      </div>
      ${outputs[0] ? `<div class="video-stage mt-12"><video src="${escapeHtml(outputs[0].url)}" controls preload="metadata" playsinline></video></div>` : ""}
      <div class="mt-12">${VL.outputList(outputs)}</div>
    `;
    $("trResultCard").hidden = false;
    $("trResultCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function preview() {
    if (!upload || !editor) return;
    const regions = editor.getRegions();
    if (!regions.length) { VL.toast("Hãy chọn vùng chữ trước", "warn"); return; }
    const video = $("trVideo");
    video.pause();
    const time = Math.min(Math.max(0, video.currentTime || 0), Math.max(0, duration - 0.05));
    const button = $("trPreviewBtn");
    VL.setBusy(button, true, "Đang tạo…");
    try {
      const data = await VL.api("/api/text-remover/preview", {
        method: "POST",
        body: {
          token: upload.token,
          time,
          regions,
          normalized: true,
          method: $("trMethod").value,
          dilate: Number($("trDilate").value),
          radius: Number($("trRadius").value),
        },
      });
      const box = $("trPreview");
      box.hidden = false;
      box.innerHTML = `
        <figure><img src="${data.before}" alt="Trước khi xóa"><figcaption>Trước · ${escapeHtml(VL.formatTimecode(data.time))}</figcaption></figure>
        <figure><img src="${data.after}" alt="Sau khi xóa"><figcaption>Sau khi inpaint · ${escapeHtml(data.width)}×${escapeHtml(data.height)}</figcaption></figure>`;
      VL.toast("Đã tạo ảnh xem trước", "success");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
    }
  }

  function getRange() {
    const start = VL.parseTimecode($("trStart").value);
    const end = VL.parseTimecode($("trEnd").value);
    if (isNaN(start) || isNaN(end)) throw new Error("Thời gian không hợp lệ. Dùng HH:MM:SS hoặc số giây.");
    if (end <= start) throw new Error("Thời điểm kết thúc phải lớn hơn thời điểm bắt đầu.");
    return { start, end };
  }

  async function start() {
    if (!upload || !editor) return;
    const regions = editor.getRegions();
    if (!regions.length) { VL.toast("Hãy chọn ít nhất một vùng chữ", "warn"); return; }
    let range;
    try { range = getRange(); } catch (error) { VL.toast(error.message, "error"); return; }
    const button = $("trStartBtn");
    const body = {
      token: upload.token,
      regions,
      start: range.start,
      end: range.end,
      normalized: true,
      method: $("trMethod").value,
      dilate: Number($("trDilate").value),
      radius: Number($("trRadius").value),
      temporal: $("trTemporal").checked,
      temporal_strength: Number($("trStrength").value),
      crf: Number($("trCrf").value),
      preset: $("trPreset").value,
    };
    VL.setBusy(button, true, "Đang khởi động…");
    $("trResultCard").hidden = true;
    try {
      const data = await VL.api("/api/text-remover/process", { method: "POST", body });
      const task = data.task;
      VL.ingestTask(task);
      renderTask(task);
      VL.watchTask(task.id, {
        onUpdate: renderTask,
        onDone: (done) => {
          renderTask(done);
          renderResult(done);
          VL.toast("Xóa chữ hoàn tất", "success");
        },
        onFail: (failed) => {
          renderTask(failed);
          VL.toast(failed.error || "Xử lý thất bại", "error");
        },
        onCancel: renderTask,
      });
      VL.toast("Đã đưa tác vụ xóa chữ vào hàng đợi", "info");
      $("trTaskCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
      updateState();
    }
  }

  VL.bindDropzone($("trDropzone"), $("trInput"), handleFiles);
  $("trUndo").addEventListener("click", () => editor && editor.undo());
  $("trClear").addEventListener("click", () => {
    if (editor) { editor.clear(); resetPreview(); }
  });
  $("trDeleteRegion").addEventListener("click", () => editor && editor.removeSelected());
  $("trPreviewBtn").addEventListener("click", preview);
  $("trStartBtn").addEventListener("click", start);
  $("trFullRange").addEventListener("click", () => {
    $("trStart").value = VL.formatTimecode(0);
    $("trEnd").value = VL.formatTimecode(duration);
    updateRangeHint();
  });
  document.querySelectorAll("[data-tr-set]").forEach((button) => {
    button.addEventListener("click", () => {
      const time = $("trVideo").currentTime || 0;
      $(button.dataset.trSet === "start" ? "trStart" : "trEnd").value = VL.formatTimecode(time);
      updateRangeHint();
    });
  });
  ["trStart", "trEnd"].forEach((id) => $(id).addEventListener("change", updateRangeHint));
  $("trDilate").addEventListener("input", () => { $("trDilateValue").textContent = `${$("trDilate").value} px`; });
  $("trRadius").addEventListener("input", () => { $("trRadiusValue").textContent = `${$("trRadius").value} px`; });
  $("trStrength").addEventListener("input", () => { $("trStrengthValue").textContent = Number($("trStrength").value).toFixed(2); });
  $("trTemporal").addEventListener("change", () => {
    $("trStrength").disabled = !$("trTemporal").checked;
  });
  updateState();
})();
