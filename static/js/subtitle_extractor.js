/* Subtitle Extractor */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml } = VL;
  let upload = null;
  let tracks = [];

  function updateState() {
    const checked = [...document.querySelectorAll("#seTrackList input[type=checkbox]:checked")].filter((input) => !input.disabled).length;
    $("seStart").disabled = !checked;
    $("seStart").innerHTML = `${VL.icon("extract")} Trích xuất ${checked || ""} track`;
  }

  function renderTracks(list) {
    tracks = list || [];
    $("seTracksCard").hidden = false;
    $("seTrackCount").textContent = `${tracks.length} track`;
    const host = $("seTrackList");
    if (!tracks.length) {
      host.innerHTML = `<div class="notice warn">${VL.icon("alert")}<span>Video không chứa track phụ đề nào. Với phụ đề cháy sẵn trong hình, cần OCR (không được hỗ trợ trong phiên bản này).</span></div>`;
      updateState();
      return;
    }
    host.innerHTML = "";
    tracks.forEach((track) => {
      const row = document.createElement("label");
      row.className = "track-row";
      row.style.cursor = track.bitmap ? "not-allowed" : "pointer";
      const flags = [
        track.bitmap ? `<span class="badge warn">Hình ảnh — không hỗ trợ</span>` : `<span class="badge success">Văn bản</span>`,
        track.forced ? `<span class="badge">Forced</span>` : "",
        track.default ? `<span class="badge accent">Default</span>` : "",
      ].join(" ");
      row.innerHTML = `
        <input type="checkbox" class="checkbox" value="${track.relative_index}" ${track.bitmap ? "disabled" : "checked"}>
        <div class="track-main">
          <div class="track-name">Track #${track.relative_index + 1} · ${escapeHtml(track.language || "und")} ${track.title ? `· ${escapeHtml(track.title)}` : ""}</div>
          <div class="track-sub">Codec: ${escapeHtml(track.codec)} · stream ${escapeHtml(String(track.stream_index))}</div>
        </div>
        <div class="flex" style="gap:5px">${flags}</div>`;
      row.querySelector("input").addEventListener("change", updateState);
      host.appendChild(row);
    });
    updateState();
  }

  function renderFile() {
    const host = $("seFileList");
    host.innerHTML = "";
    if (!upload) {
      $("seTracksCard").hidden = true;
      return;
    }
    host.appendChild(VL.fileRow(upload, () => {
      upload = null;
      tracks = [];
      renderFile();
    }));
    renderTracks(upload.info?.subtitles || []);
  }

  async function handleFiles(files) {
    if (!files.length) return;
    const progress = $("seUploadProgress");
    progress.hidden = false;
    $("seUploadBar").style.width = "0%";
    try {
      const data = await VL.uploadFiles([files[0]], (percent) => {
        $("seUploadBar").style.width = `${percent}%`;
        $("seUploadPct").textContent = `${percent.toFixed(0)}%`;
        $("seUploadText").textContent = percent >= 100 ? "Máy chủ đang kiểm tra video…" : "Đang tải lên…";
      });
      upload = (data.uploads || [])[0] || null;
      if (!upload) throw new Error((data.errors || ["Không tải lên được video"])[0]);
      renderFile();
      VL.toast("Đã đọc thông tin phụ đề", "success");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      progress.hidden = true;
    }
  }

  function renderTask(task) {
    const host = $("seTasks");
    const existing = host.querySelector(`[data-task-id="${task.id}"]`);
    const card = VL.taskCard(task, { titleLength: 62 });
    if (existing) existing.replaceWith(card);
    else host.appendChild(card);
    $("seTaskCard").hidden = false;
  }

  function renderResult(task) {
    const result = task.result || {};
    $("seResultBody").innerHTML = `
      <div class="result-hero">
        <div class="rh-icon">${VL.icon("check")}</div>
        <div class="grow">
          <h3>Đã trích xuất ${result.tracks?.length || 0} track</h3>
          <p>Định dạng ${escapeHtml((result.format || "").toUpperCase())} · ${result.outputs?.length > 1 ? "đóng gói ZIP" : "tệp đơn"}</p>
        </div>
      </div>
      <div class="mt-12">${VL.outputList(result.outputs)}</div>`;
    $("seResultCard").hidden = false;
    $("seResultCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function start() {
    if (!upload) return;
    const indices = [...document.querySelectorAll("#seTrackList input[type=checkbox]:checked")].filter((input) => !input.disabled).map((input) => Number(input.value));
    if (!indices.length) return;
    const button = $("seStart");
    VL.setBusy(button, true, "Đang trích xuất…");
    $("seResultCard").hidden = true;
    try {
      const data = await VL.api("/api/subtitle-extractor/extract", {
        method: "POST",
        body: { token: upload.token, indices, format: $("seFormat").value },
      });
      const task = data.task;
      VL.ingestTask(task);
      renderTask(task);
      VL.watchTask(task.id, {
        onUpdate: renderTask,
        onDone: (done) => {
          renderTask(done);
          renderResult(done);
          VL.toast("Trích xuất phụ đề hoàn tất", "success");
        },
        onFail: (failed) => {
          renderTask(failed);
          VL.toast(failed.error || "Trích xuất thất bại", "error");
        },
        onCancel: renderTask,
      });
      VL.toast("Đã đưa tác vụ trích xuất vào hàng đợi", "info");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
      updateState();
    }
  }

  VL.bindDropzone($("seDropzone"), $("seInput"), handleFiles);
  $("seSelectAll").addEventListener("click", () => {
    document.querySelectorAll("#seTrackList input[type=checkbox]").forEach((input) => { if (!input.disabled) input.checked = true; });
    updateState();
  });
  $("seSelectNone").addEventListener("click", () => {
    document.querySelectorAll("#seTrackList input[type=checkbox]").forEach((input) => { input.checked = false; });
    updateState();
  });
  $("seStart").addEventListener("click", start);
  updateState();
})();
