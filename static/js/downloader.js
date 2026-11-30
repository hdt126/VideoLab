/* Video Downloader — MP4 video or MP3 audio only */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml } = VL;
  const LABELS = {
    best: "Tốt nhất có sẵn",
    "2160": "2160p (4K)",
    "1440": "1440p (2K)",
    "1080": "1080p (Full HD)",
    "720": "720p (HD)",
    "480": "480p (SD)",
    "360": "360p",
  };
  let info = null;
  let outputType = "mp4";
  let lastRequest = null;

  function setError(message) {
    const box = $("analyzeError");
    if (!message) { box.hidden = true; box.innerHTML = ""; return; }
    box.hidden = false;
    box.innerHTML = `<div class="notice danger">${VL.icon("alert")}<span>${escapeHtml(message)}</span></div>`;
  }

  function renderQuality(heights, labels) {
    const select = $("qualitySelect");
    select.innerHTML = "";
    const best = document.createElement("option");
    best.value = "best";
    best.textContent = (labels && labels.best) || LABELS.best;
    select.appendChild(best);
    (heights || []).forEach((height) => {
      const key = String(height);
      const option = document.createElement("option");
      option.value = key;
      option.textContent = (labels && labels[key]) || LABELS[key] || `${height}p`;
      select.appendChild(option);
    });
    select.value = "best";
  }

  function updateChoice() {
    document.querySelectorAll("#outputChoices .format-choice").forEach((card) => {
      card.classList.toggle("selected", card.dataset.output === outputType);
    });
    $("qualityField").hidden = outputType !== "mp4";
    $("selectedFormat").textContent = outputType === "mp4" ? "MP4 · video + âm thanh" : "MP3 · chỉ âm thanh";
    $("downloadHint").textContent = outputType === "mp4"
      ? "MP4: giữ âm thanh, ưu tiên H.264/AAC và chất lượng tốt nhất."
      : "MP3: chỉ audio, 192 kbps. Không tạo file video.";
  }

  async function analyze() {
    const url = $("urlInput").value.trim();
    setError("");
    if (!url) {
      setError("Hãy nhập URL video.");
      $("urlInput").focus();
      return;
    }
    const button = $("analyzeBtn");
    VL.setBusy(button, true, "Đang phân tích…");
    $("resultCard").hidden = true;
    $("downloadBtn").disabled = true;
    try {
      info = await VL.api("/api/downloader/analyze", { method: "POST", body: { url } });
      $("videoTitle").textContent = info.title || "Video";
      $("videoUploader").textContent = info.uploader ? `Kênh: ${info.uploader}` : "";
      $("videoMeta").innerHTML = [
        info.duration_human ? `<span class="chip">${VL.icon("clock")} ${escapeHtml(info.duration_human)}</span>` : "",
        info.extractor ? `<span class="chip">${escapeHtml(info.extractor)}</span>` : "",
        info.view_count ? `<span class="chip">${Number(info.view_count).toLocaleString("vi-VN")} lượt xem</span>` : "",
        info.upload_date ? `<span class="chip">${escapeHtml(info.upload_date)}</span>` : "",
      ].join("");
      $("videoDescription").textContent = info.description ? VL.truncate(info.description, 220) : "";
      const thumb = $("videoThumb");
      if (info.thumbnail) {
        thumb.src = info.thumbnail;
        thumb.style.display = "block";
        thumb.onerror = () => { thumb.style.display = "none"; };
      } else {
        thumb.style.display = "none";
      }
      renderQuality(info.available_heights, info.quality_labels);
      updateChoice();
      $("resultCard").hidden = false;
      $("downloadBtn").disabled = false;
      VL.toast(`Đã phân tích: ${info.title}`, "success", "Phân tích thành công");
    } catch (error) {
      setError(error.message);
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
    }
  }

  function renderTask(task) {
    const host = $("downloadTasks");
    const existing = host.querySelector(`[data-task-id="${task.id}"]`);
    const card = VL.taskCard(task, { titleLength: 70 });
    if (task.status === "failed" && lastRequest) {
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "btn btn-sm btn-ghost mt-8";
      retry.textContent = "Thử lại";
      retry.addEventListener("click", () => startDownload(lastRequest));
      card.appendChild(retry);
    }
    if (existing) existing.replaceWith(card);
    else host.appendChild(card);
    $("downloadTaskCard").hidden = false;
  }

  async function startDownload(body) {
    lastRequest = body;
    const button = $("downloadBtn");
    VL.setBusy(button, true, "Đang bắt đầu…");
    try {
      const data = await VL.api("/api/downloader/download", { method: "POST", body });
      const task = data.task;
      VL.ingestTask(task);
      renderTask(task);
      VL.watchTask(task.id, {
        onUpdate: renderTask,
        onDone: (done) => {
          renderTask(done);
          VL.toast(done.result?.message || "Tải hoàn tất", "success", "Tải hoàn tất");
          $("downloadTaskCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
        },
        onFail: (failed) => {
          renderTask(failed);
          VL.toast(failed.error || "Tải xuống thất bại", "error", "Tải thất bại");
        },
        onCancel: renderTask,
      });
      VL.toast("Đã đưa tác vụ tải xuống vào hàng đợi", "info");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      VL.setBusy(button, false);
    }
  }

  function download() {
    if (!info) return;
    startDownload({
      url: info.url,
      title: info.title,
      output_type: outputType,
      quality: outputType === "mp4" ? $("qualitySelect").value : "best",
    });
  }

  $("analyzeBtn").addEventListener("click", analyze);
  $("urlInput").addEventListener("keydown", (event) => { if (event.key === "Enter") analyze(); });
  $("downloadBtn").addEventListener("click", download);
  document.querySelectorAll("#outputChoices .format-choice").forEach((card) => {
    card.addEventListener("click", () => {
      outputType = card.dataset.output;
      updateChoice();
    });
  });
  updateChoice();
})();
