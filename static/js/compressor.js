/* Video Compressor */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml, formatBytes } = VL;
  let upload = null;

  function updateState() {
    $("compStart").disabled = !upload;
    $("compHint").textContent = upload
      ? `${upload.name} · ${upload.size_human} · ${upload.info?.video?.resolution || "—"}`
      : "Chưa chọn video.";
  }

  function renderFile() {
    const host = $("compFileList");
    host.innerHTML = "";
    if (!upload) { $("compPreviewCard").hidden = true; return; }
    const row = VL.fileRow(upload, () => {
      upload = null;
      $("compPreviewVideo").removeAttribute("src");
      $("compPreviewVideo").load();
      renderFile();
      updateState();
    });
    host.appendChild(row);
    $("compPreviewCard").hidden = false;
    $("compPreviewName").textContent = upload.name;
    $("compPreviewMeta").textContent = `${upload.info?.video?.resolution || "—"} · ${upload.info?.duration_human || "—"} · ${upload.size_human}`;
    const video = $("compPreviewVideo");
    if (video.dataset.token !== upload.token) {
      video.src = upload.url;
      video.dataset.token = upload.token;
      video.load();
    }
    updateState();
  }

  async function handleFiles(files) {
    if (!files.length) return;
    if (files.length > 1) VL.toast("Chỉ nhận tệp đầu tiên cho công cụ nén", "warn");
    const file = files[0];
    const progress = $("compUploadProgress");
    progress.hidden = false;
    $("compUploadBar").style.width = "0%";
    $("compUploadText").textContent = "Đang tải lên…";
    try {
      const data = await VL.uploadFiles([file], (percent) => {
        $("compUploadBar").style.width = `${percent}%`;
        $("compUploadPct").textContent = `${percent.toFixed(0)}%`;
        $("compUploadText").textContent = percent >= 100 ? "Máy chủ đang kiểm tra video…" : "Đang tải lên…";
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
    const host = $("compTasks");
    const existing = host.querySelector(`[data-task-id="${task.id}"]`);
    const card = VL.taskCard(task, { titleLength: 62 });
    if (existing) existing.replaceWith(card);
    else host.appendChild(card);
    $("compTaskCard").hidden = false;
  }

  function renderResult(task) {
    const result = task.result || {};
    const body = $("compResultBody");
    const before = result.before_size || 0;
    const after = result.after_size || 0;
    const savings = Number(result.savings_percent || 0);
    const beforePct = 100;
    const afterPct = before > 0 ? Math.max(1, (after / before) * 100) : 0;
    const good = savings > 0;
    body.innerHTML = `
      <div class="result-hero" style="${good ? "" : "border-color:rgba(251,191,36,.24);background:rgba(251,191,36,.06)"}">
        <div class="rh-icon" style="${good ? "" : "background:rgba(251,191,36,.14);color:#fcd34d"}">${VL.icon(good ? "check" : "alert")}</div>
        <div class="grow">
          <h3>${good ? `Giảm ${savings.toFixed(1)}% dung lượng` : "Không giảm được dung lượng"}</h3>
          <p>${escapeHtml(result.before_human || formatBytes(before))} → ${escapeHtml(result.after_human || formatBytes(after))} · ${escapeHtml(result.codec || "libx264")} · CRF ${escapeHtml(result.crf ?? "—")} · ${escapeHtml(result.bitrate || "auto")} · ${escapeHtml(result.quality || "")}</p>
        </div>
        <div class="savings" style="${good ? "" : "color:var(--warning)"}">${savings.toFixed(0)}%</div>
      </div>
      <div class="size-compare">
        <div class="sc-item">
          <div class="flex-between text-xs"><span class="muted">Trước</span><span class="mono">${escapeHtml(result.before_human || formatBytes(before))}</span></div>
          <div class="sc-bar"><i style="width:${beforePct}%"></i></div>
        </div>
        <div class="sc-item">
          <div class="flex-between text-xs"><span class="muted">Sau</span><span class="mono">${escapeHtml(result.after_human || formatBytes(after))}</span></div>
          <div class="sc-bar after"><i style="width:${afterPct}%"></i></div>
        </div>
      </div>
      <div class="mt-16">${VL.outputList(result.outputs)}</div>
      ${good ? "" : `<div class="notice warn mt-12">${VL.icon("alert")}<span>Video nguồn có thể đã được nén tối ưu. Hãy thử mức nén mạnh hơn hoặc hạ độ phân giải.</span></div>`}
    `;
    $("compResultCard").hidden = false;
    $("compResultCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function start() {
    if (!upload) return;
    const button = $("compStart");
    const body = {
      token: upload.token,
      quality: $("compQuality").value,
      resolution: $("compResolution").value,
      audio_bitrate: $("compAudio").value,
      preset: $("compPreset").value,
      vcodec: $("compCodec").value,
      bitrate: $("compBitrate").value || null,
      crf: $("compCustomCrf").checked ? Number($("compCrf").value) : null,
    };
    VL.setBusy(button, true, "Đang bắt đầu…");
    $("compResultCard").hidden = true;
    try {
      const data = await VL.api("/api/compressor/compress", { method: "POST", body });
      const task = (data.tasks && data.tasks[0]) || data.task;
      if (!task) throw new Error("Máy chủ không trả về tác vụ nén");
      VL.ingestTask(task);
      renderTask(task);
      VL.watchTask(task.id, {
        onUpdate: renderTask,
        onDone: (done) => {
          renderTask(done);
          renderResult(done);
          VL.toast(`Nén xong: giảm ${done.result?.savings_percent ?? 0}%`, "success");
        },
        onFail: (failed) => {
          renderTask(failed);
          VL.toast(failed.error || "Nén thất bại", "error");
        },
        onCancel: renderTask,
      });
      VL.toast("Đã đưa tác vụ nén vào hàng đợi", "info");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
      updateState();
    }
  }

  VL.bindDropzone($("compDropzone"), $("compInput"), handleFiles);
  $("compCrf").addEventListener("input", () => { $("compCrfValue").textContent = $("compCrf").value; });
  $("compCustomCrf").addEventListener("change", () => {
    $("compCrf").disabled = !$("compCustomCrf").checked;
    $("compQuality").disabled = $("compCustomCrf").checked;
  });
  $("compStart").addEventListener("click", start);
  updateState();
})();
