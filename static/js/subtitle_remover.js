/* Subtitle Remover */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml } = VL;
  let upload = null;
  let editor = null;
  let controller = null;
  let duration = 0;
  let tracks = [];

  function updateTrackState() {
    const checked = document.querySelectorAll("#srTrackList input[type=checkbox]:checked").length;
    $("srRemoveTracks").disabled = checked === 0;
    $("srRemoveTracks").innerHTML = `${VL.icon("trash")} Xóa ${checked || ""} track đã chọn`;
  }

  function renderTracks(list) {
    tracks = list || [];
    const host = $("srTrackList");
    $("srTrackCount").textContent = `${tracks.length} track`;
    if (!tracks.length) {
      host.innerHTML = `<div class="notice warn">${VL.icon("alert")}<span>Video không có track phụ đề rời. Chuyển sang tab “Phụ đề gắn cứng” nếu chữ nằm trong hình ảnh.</span></div>`;
      updateTrackState();
      return;
    }
    host.innerHTML = "";
    tracks.forEach((track) => {
      const row = document.createElement("label");
      row.className = "track-row";
      row.style.cursor = "pointer";
      const flags = [
        track.bitmap ? `<span class="badge warn">Hình ảnh</span>` : `<span class="badge success">Văn bản</span>`,
        track.forced ? `<span class="badge">Forced</span>` : "",
        track.default ? `<span class="badge accent">Default</span>` : "",
      ].join(" ");
      row.innerHTML = `
        <input type="checkbox" class="checkbox" value="${track.relative_index}">
        <div class="track-main">
          <div class="track-name">Track #${track.relative_index + 1} · ${escapeHtml(track.language || "und")} ${track.title ? `· ${escapeHtml(track.title)}` : ""}</div>
          <div class="track-sub">Codec: ${escapeHtml(track.codec)} · stream index ${escapeHtml(String(track.stream_index))}</div>
        </div>
        <div class="flex" style="gap:5px">${flags}</div>`;
      row.querySelector("input").addEventListener("change", updateTrackState);
      host.appendChild(row);
    });
    updateTrackState();
  }

  function renderChips(regions) {
    const host = $("srRegionChips");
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
        editor.setRegions(editor.getRegions().filter((_, i) => i !== index));
      });
      host.appendChild(chip);
    });
    $("srRegionCount").textContent = `${regions.length} vùng`;
    $("srRemoveHard").disabled = !upload || regions.length === 0;
  }

  function setupEditor() {
    if (!editor) {
      editor = new VL.RegionEditor($("srVideo"), $("srCanvas"), {
        onChange: renderChips,
      });
      controller = new VL.VideoController($("srVideo"), {
        playBtn: $("srPlay"), seek: $("srSeek"), timeLabel: $("srTime"),
      });
    }
    editor.setRegions([]);
  }

  function updateRangeHint() {
    const start = VL.parseTimecode($("srStart").value);
    const end = VL.parseTimecode($("srEnd").value);
    $("srRangeHint").textContent = (!isNaN(start) && !isNaN(end) && end > start)
      ? `Xử lý ${VL.formatTimecode(start)} → ${VL.formatTimecode(end)} (${VL.formatDuration(end - start)}).`
      : "Khoảng thời gian chưa hợp lệ.";
  }

  function renderFile() {
    const host = $("srFileList");
    host.innerHTML = "";
    if (!upload) {
      $("srWorkspace").hidden = true;
      return;
    }
    host.appendChild(VL.fileRow(upload, () => {
      upload = null;
      duration = 0;
      $("srVideo").removeAttribute("src");
      $("srVideo").load();
      if (editor) editor.setRegions([]);
      renderFile();
    }));
    $("srWorkspace").hidden = false;
    renderTracks(upload.info?.subtitles || []);
    setupEditor();
    const video = $("srVideo");
    video.src = upload.url;
    video.dataset.token = upload.token;
    video.load();
    video.onloadedmetadata = () => {
      duration = Number.isFinite(video.duration) ? video.duration : (upload.info?.duration || 0);
      $("srStart").value = VL.formatTimecode(0);
      $("srEnd").value = VL.formatTimecode(duration);
      $("srSeek").max = duration;
      updateRangeHint();
    };
    if (!(upload.info?.subtitles || []).length) {
      document.querySelector('[data-tab="burned"]')?.click();
    }
  }

  async function handleFiles(files) {
    if (!files.length) return;
    const progress = $("srUploadProgress");
    progress.hidden = false;
    $("srUploadBar").style.width = "0%";
    try {
      const data = await VL.uploadFiles([files[0]], (percent) => {
        $("srUploadBar").style.width = `${percent}%`;
        $("srUploadPct").textContent = `${percent.toFixed(0)}%`;
        $("srUploadText").textContent = percent >= 100 ? "Máy chủ đang kiểm tra video…" : "Đang tải lên…";
      });
      upload = (data.uploads || [])[0] || null;
      if (!upload) throw new Error((data.errors || ["Không tải lên được video"])[0]);
      renderFile();
      VL.toast("Đã tải video lên", "success");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      progress.hidden = true;
    }
  }

  function renderTask(task) {
    const host = $("srTasks");
    const existing = host.querySelector(`[data-task-id="${task.id}"]`);
    const card = VL.taskCard(task, { titleLength: 62 });
    if (existing) existing.replaceWith(card);
    else host.appendChild(card);
    $("srTaskCard").hidden = false;
  }

  function renderResult(task) {
    const result = task.result || {};
    const outputs = result.outputs || [];
    const isTrack = Array.isArray(result.removed_tracks);
    const title = isTrack
      ? `Đã xóa ${result.removed_tracks.length} track phụ đề`
      : `Đã xử lý ${result.processed_frames || 0} khung hình`;
    const sub = isTrack
      ? `Còn lại ${result.remaining_tracks ?? "?"} track · container ${(outputs[0]?.name || "").split(".").pop() || ""}`
      : `${result.regions || 0} vùng · ${result.method || ""} · ${result.temporal ? "temporal smoothing" : "không temporal"}`;
    $("srResultBody").innerHTML = `
      <div class="result-hero">
        <div class="rh-icon">${VL.icon("check")}</div>
        <div class="grow"><h3>${escapeHtml(title)}</h3><p>${escapeHtml(sub)}</p></div>
      </div>
      ${!isTrack && outputs[0] ? `<div class="video-stage mt-12"><video src="${escapeHtml(outputs[0].url)}" controls preload="metadata" playsinline></video></div>` : ""}
      <div class="mt-12">${VL.outputList(outputs)}</div>`;
    $("srResultCard").hidden = false;
    $("srResultCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function watch(task) {
    VL.ingestTask(task);
    renderTask(task);
    VL.watchTask(task.id, {
      onUpdate: renderTask,
      onDone: (done) => {
        renderTask(done);
        renderResult(done);
        VL.toast("Xử lý phụ đề hoàn tất", "success");
      },
      onFail: (failed) => {
        renderTask(failed);
        VL.toast(failed.error || "Xử lý thất bại", "error");
      },
      onCancel: renderTask,
    });
    $("srTaskCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function removeTracks() {
    if (!upload) return;
    const indices = [...document.querySelectorAll("#srTrackList input[type=checkbox]:checked")].map((input) => Number(input.value));
    if (!indices.length) return;
    const button = $("srRemoveTracks");
    VL.setBusy(button, true, "Đang xử lý…");
    $("srResultCard").hidden = true;
    try {
      const data = await VL.api("/api/subtitle-remover/remove-tracks", {
        method: "POST",
        body: { token: upload.token, indices, container: $("srContainer").value },
      });
      watch(data.task);
      VL.toast("Đã đưa tác vụ xóa track vào hàng đợi", "info");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
      updateTrackState();
    }
  }

  async function removeHard() {
    if (!upload || !editor) return;
    const regions = editor.getRegions();
    if (!regions.length) { VL.toast("Hãy chọn vùng phụ đề", "warn"); return; }
    const start = VL.parseTimecode($("srStart").value);
    const end = VL.parseTimecode($("srEnd").value);
    if (isNaN(start) || isNaN(end) || end <= start) { VL.toast("Khoảng thời gian không hợp lệ", "error"); return; }
    const button = $("srRemoveHard");
    VL.setBusy(button, true, "Đang khởi động…");
    $("srResultCard").hidden = true;
    try {
      const data = await VL.api("/api/subtitle-remover/remove-hardsub", {
        method: "POST",
        body: {
          token: upload.token,
          regions,
          start,
          end,
          normalized: true,
          method: $("srMethod").value,
          dilate: Number($("srDilate").value),
          radius: 3,
          temporal: $("srTemporal").checked,
          temporal_strength: 0.45,
        },
      });
      watch(data.task);
      VL.toast("Đã đưa tác vụ xóa phụ đề cứng vào hàng đợi", "info");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
      renderChips(editor.getRegions());
    }
  }

  VL.bindDropzone($("srDropzone"), $("srInput"), handleFiles);
  $("srSelectAll").addEventListener("click", () => {
    document.querySelectorAll("#srTrackList input[type=checkbox]").forEach((input) => { input.checked = true; });
    updateTrackState();
  });
  $("srSelectNone").addEventListener("click", () => {
    document.querySelectorAll("#srTrackList input[type=checkbox]").forEach((input) => { input.checked = false; });
    updateTrackState();
  });
  $("srRemoveTracks").addEventListener("click", removeTracks);
  $("srRemoveHard").addEventListener("click", removeHard);
  $("srUndo").addEventListener("click", () => editor && editor.undo());
  $("srClear").addEventListener("click", () => editor && editor.clear());
  $("srDeleteRegion").addEventListener("click", () => editor && editor.removeSelected());
  $("srDilate").addEventListener("input", () => { $("srDilateValue").textContent = `${$("srDilate").value} px`; });
  $("srFullRange").addEventListener("click", () => {
    $("srStart").value = VL.formatTimecode(0);
    $("srEnd").value = VL.formatTimecode(duration);
    updateRangeHint();
  });
  document.querySelectorAll("[data-sr-set]").forEach((button) => {
    button.addEventListener("click", () => {
      const time = $("srVideo").currentTime || 0;
      $(button.dataset.srSet === "start" ? "srStart" : "srEnd").value = VL.formatTimecode(time);
      updateRangeHint();
    });
  });
  ["srStart", "srEnd"].forEach((id) => $(id).addEventListener("change", updateRangeHint));
  updateTrackState();
})();
