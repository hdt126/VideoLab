/* Video Cutter */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml } = VL;
  let upload = null;
  let duration = 0;

  function updateState() {
    $("cutStart").disabled = !upload || !duration;
    $("cutHint").textContent = upload
      ? `${upload.name} · ${VL.formatDuration(duration)} · ${upload.size_human}`
      : "Chưa chọn video.";
  }

  function updateVisual() {
    const start = Number($("cutStartRange").value) || 0;
    const end = Number($("cutEndRange").value) || 0;
    const left = duration ? (start / duration) * 100 : 0;
    const width = duration ? ((end - start) / duration) * 100 : 0;
    const selection = $("cutSelection");
    selection.style.left = `${Math.max(0, left)}%`;
    selection.style.width = `${Math.max(0, width)}%`;
    $("cutStartPct").textContent = `${left.toFixed(0)}%`;
    $("cutEndPct").textContent = `${(duration ? (end / duration) * 100 : 0).toFixed(0)}%`;
    $("cutStartInput").value = VL.formatTimecode(start);
    $("cutEndInput").value = VL.formatTimecode(end);
    $("cutDurationLabel").textContent = `${VL.formatDuration(Math.max(0, end - start))} (${Math.max(0, end - start).toFixed(1)} giây)`;
  }

  function clampRange(changed) {
    let start = Number($("cutStartRange").value) || 0;
    let end = Number($("cutEndRange").value) || 0;
    const minGap = 0.1;
    if (end - start < minGap) {
      if (changed === "start") start = Math.max(0, end - minGap);
      else end = Math.min(duration, start + minGap);
    }
    start = Math.max(0, Math.min(duration, start));
    end = Math.max(0, Math.min(duration, end));
    $("cutStartRange").value = start;
    $("cutEndRange").value = end;
    return { start, end };
  }

  function setDuration(value) {
    duration = Math.max(0, Number(value) || 0);
    $("cutStartRange").max = duration;
    $("cutEndRange").max = duration;
    $("cutStartRange").value = 0;
    $("cutEndRange").value = duration;
    updateVisual();
    updateState();
  }

  function renderFile() {
    const host = $("cutFileList");
    host.innerHTML = "";
    if (!upload) {
      $("cutEditorCard").hidden = true;
      return;
    }
    host.appendChild(VL.fileRow(upload, () => {
      upload = null;
      duration = 0;
      const video = $("cutVideo");
      video.removeAttribute("src");
      video.load();
      renderFile();
      updateState();
    }));
    $("cutEditorCard").hidden = false;
    $("cutFileName").textContent = upload.name;
    $("cutSourceDuration").textContent = upload.info?.duration_human || "—";
    const video = $("cutVideo");
    if (video.dataset.token !== upload.token) {
      video.src = upload.url;
      video.dataset.token = upload.token;
      video.load();
    }
    updateState();
  }

  async function handleFiles(files) {
    if (!files.length) return;
    const file = files[0];
    const progress = $("cutUploadProgress");
    progress.hidden = false;
    $("cutUploadBar").style.width = "0%";
    try {
      const data = await VL.uploadFiles([file], (percent) => {
        $("cutUploadBar").style.width = `${percent}%`;
        $("cutUploadPct").textContent = `${percent.toFixed(0)}%`;
        $("cutUploadText").textContent = percent >= 100 ? "Máy chủ đang kiểm tra video…" : "Đang tải lên…";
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
    const host = $("cutTasks");
    const existing = host.querySelector(`[data-task-id="${task.id}"]`);
    const card = VL.taskCard(task, { titleLength: 62 });
    if (existing) existing.replaceWith(card);
    else host.appendChild(card);
    $("cutTaskCard").hidden = false;
  }

  function renderResult(task) {
    const result = task.result || {};
    const outputs = result.outputs || [];
    const body = $("cutResultBody");
    const requested = Number(result.duration) || 0;
    const actual = Number(result.actual_duration) || requested;
    const expanded = result.mode === "copy" && actual > requested + 0.05;
    body.innerHTML = `
      <div class="result-hero">
        <div class="rh-icon">${VL.icon("check")}</div>
        <div class="grow">
          <h3>Đã cắt ${escapeHtml(VL.formatDuration(actual))}</h3>
          <p>${escapeHtml(VL.formatTimecode(result.start || 0))} → ${escapeHtml(VL.formatTimecode(result.end || 0))} · ${escapeHtml(result.mode === "copy" ? "stream copy" : "mã hóa chính xác")}</p>
          ${expanded ? `<p class="hint mt-8">Bạn yêu cầu ${escapeHtml(VL.formatDuration(requested))}; chế độ copy bắt đầu từ keyframe gần nhất nên clip thực tế dài ${escapeHtml(actual.toFixed(2))} giây.</p>` : ""}
        </div>
      </div>
      ${outputs[0] ? `<div class="video-stage mt-12"><video src="${escapeHtml(outputs[0].url)}" controls preload="metadata" playsinline></video></div>` : ""}
      <div class="mt-12">${VL.outputList(outputs)}</div>
    `;
    $("cutResultCard").hidden = false;
    $("cutResultCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function cut() {
    if (!upload) return;
    const start = VL.parseTimecode($("cutStartInput").value);
    const end = VL.parseTimecode($("cutEndInput").value);
    if (isNaN(start) || isNaN(end)) {
      VL.toast("Thời gian không hợp lệ. Dùng định dạng HH:MM:SS hoặc số giây.", "error");
      return;
    }
    if (end <= start) {
      VL.toast("Thời điểm kết thúc phải lớn hơn thời điểm bắt đầu", "error");
      return;
    }
    const button = $("cutStart");
    const body = {
      token: upload.token,
      start,
      end,
      mode: document.querySelector('input[name="cutMode"]:checked')?.value || "accurate",
      container: $("cutContainer").value,
    };
    VL.setBusy(button, true, "Đang cắt…");
    $("cutResultCard").hidden = true;
    try {
      const data = await VL.api("/api/cutter/cut", { method: "POST", body });
      const task = data.task;
      VL.ingestTask(task);
      renderTask(task);
      VL.watchTask(task.id, {
        onUpdate: renderTask,
        onDone: (done) => {
          renderTask(done);
          renderResult(done);
          VL.toast("Cắt video hoàn tất", "success");
        },
        onFail: (failed) => {
          renderTask(failed);
          VL.toast(failed.error || "Cắt video thất bại", "error");
        },
        onCancel: renderTask,
      });
      VL.toast("Đã đưa tác vụ cắt vào hàng đợi", "info");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
      updateState();
    }
  }

  VL.bindDropzone($("cutDropzone"), $("cutInput"), handleFiles);

  $("cutVideo").addEventListener("loadedmetadata", () => {
    const value = $("cutVideo").duration;
    if (Number.isFinite(value) && value > 0) setDuration(value);
  });

  $("cutStartRange").addEventListener("input", () => {
    const { start } = clampRange("start");
    updateVisual();
    if ($("cutVideo").readyState >= 1) $("cutVideo").currentTime = Math.min(start, duration);
  });
  $("cutEndRange").addEventListener("input", () => {
    clampRange("end");
    updateVisual();
  });
  $("cutStartInput").addEventListener("change", () => {
    let value = VL.parseTimecode($("cutStartInput").value);
    if (isNaN(value)) value = 0;
    $("cutStartRange").value = Math.max(0, Math.min(duration, value));
    clampRange("start");
    updateVisual();
  });
  $("cutEndInput").addEventListener("change", () => {
    let value = VL.parseTimecode($("cutEndInput").value);
    if (isNaN(value)) value = duration;
    $("cutEndRange").value = Math.max(0, Math.min(duration, value));
    clampRange("end");
    updateVisual();
  });
  document.querySelectorAll("[data-set]").forEach((button) => {
    button.addEventListener("click", () => {
      const time = $("cutVideo").currentTime || 0;
      if (button.dataset.set === "start") {
        $("cutStartRange").value = Math.min(time, Number($("cutEndRange").value) - 0.1);
      } else {
        $("cutEndRange").value = Math.max(time, Number($("cutStartRange").value) + 0.1);
      }
      clampRange(button.dataset.set);
      updateVisual();
    });
  });
  $("cutStart").addEventListener("click", cut);
  updateState();
})();
