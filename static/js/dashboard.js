/* Dashboard */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml, formatBytes, timeAgo } = VL;

  function renderTaskStats(tasks) {
    const running = tasks.filter((t) => t.status === "running").length;
    const queued = tasks.filter((t) => t.status === "queued").length;
    const done = tasks.filter((t) => t.status === "completed").length;
    const failed = tasks.filter((t) => t.status === "failed").length;
    $("statActive").textContent = running;
    $("statQueued").textContent = `${queued} đang chờ`;
    $("statDone").textContent = done;
    $("statFailed").textContent = `${failed} thất bại`;
  }

  function renderRecentTasks(tasks) {
    const host = $("recentTasks");
    if (!host) return;
    const sorted = [...tasks].sort((a, b) => (b.created_at || 0) - (a.created_at || 0)).slice(0, 6);
    if (!sorted.length) {
      host.innerHTML = `<div class="empty-state" style="padding:28px 12px">
        <svg class="icon"><use href="/static/assets/icons.svg#i-clock"></use></svg>
        <h3>Chưa có tác vụ</h3>
        <p>Chọn một công cụ ở trên để bắt đầu xử lý video.</p>
      </div>`;
      return;
    }
    host.innerHTML = "";
    sorted.forEach((task) => host.appendChild(VL.taskCard(task, { titleLength: 58 })));
  }

  async function loadOutputs() {
    try {
      const data = await VL.api("/api/outputs?limit=8");
      const host = $("recentOutputs");
      $("outputSub").textContent = `${data.total} tệp trong outputs`;
      $("statOutputCount").textContent = `${data.total} tệp đầu ra`;
      if (!data.outputs.length) {
        host.innerHTML = `<div class="empty-mini">Chưa có tệp đầu ra. Kết quả xử lý sẽ xuất hiện ở đây.</div>`;
        return;
      }
      host.innerHTML = "";
      data.outputs.forEach((output) => {
        const row = document.createElement("div");
        row.className = "output-row";
        row.innerHTML = `
          <div class="o-ico">${VL.icon(output.ext === "mp3" || output.ext === "m4a" ? "music" : "film")}</div>
          <div class="o-meta">
            <div class="o-name" title="${escapeHtml(output.name)}">${escapeHtml(output.name)}</div>
            <div class="o-sub">${escapeHtml(output.size_human)} · ${escapeHtml(timeAgo(output.modified))}</div>
          </div>
          <div class="o-actions">
            <a class="btn btn-sm btn-ghost" href="${escapeHtml(output.url)}" target="_blank" rel="noopener" title="Xem">${VL.icon("eye")}</a>
            <a class="btn btn-sm btn-ghost" href="${escapeHtml(output.download_url)}" title="Tải xuống">${VL.icon("download")}</a>
            <button class="btn btn-sm btn-ghost" data-delete="${escapeHtml(output.name)}" title="Xóa tệp">${VL.icon("trash")}</button>
          </div>`;
        row.querySelector("[data-delete]").addEventListener("click", async () => {
          if (!confirm(`Xóa tệp "${output.name}"? Hành động này không thể hoàn tác.`)) return;
          try {
            await VL.api("/api/outputs/delete", { method: "POST", body: { name: output.name } });
            VL.toast("Đã xóa tệp đầu ra", "success");
            loadOutputs();
            refreshStorage();
          } catch (error) {
            VL.toast(error.message, "error");
          }
        });
        host.appendChild(row);
      });
    } catch (error) {
      $("recentOutputs").innerHTML = `<div class="empty-mini">${escapeHtml(error.message)}</div>`;
    }
  }

  async function refreshStorage() {
    const status = await VL.loadStatus();
    if (!status) return;
    $("statOutputs").textContent = formatBytes(status.sizes.outputs);
    $("statFFmpeg").textContent = status.ffmpeg.available ? "Sẵn sàng" : "Thiếu FFmpeg";
    $("statFFmpeg").style.color = status.ffmpeg.available ? "var(--success)" : "var(--danger)";
    $("statFFmpegFoot").textContent = status.ffmpeg.available
      ? `${status.opencv ? `OpenCV ${status.opencv}` : "OpenCV ?"} · ${formatBytes(status.disk.free)} trống`
      : "Mở Settings để cấu hình đường dẫn";
    const grid = $("systemGrid");
    const items = [
      ["FFmpeg", status.ffmpeg.version || "Chưa cài đặt", status.ffmpeg.available],
      ["FFprobe", status.ffprobe.version || "Chưa cài đặt", status.ffprobe.available],
      ["OpenCV", status.opencv || "Chưa cài đặt", !!status.opencv],
      ["yt-dlp", status.ytdlp || "Chưa cài đặt", !!status.ytdlp],
      ["Python", status.python, true],
      ["Ổ đĩa trống", formatBytes(status.disk.free), status.disk.free > 1024 ** 3],
      ["Uploads", formatBytes(status.sizes.uploads), true],
      ["Temp", formatBytes(status.sizes.temp), true],
    ];
    grid.innerHTML = items.map(([key, value, ok]) => `
      <div class="kv">
        <div class="k">${escapeHtml(key)}</div>
        <div class="v ${ok ? "" : "text-danger"}" style="font-size:11px">${escapeHtml(value)}</div>
      </div>`).join("");
  }

  document.getElementById("refreshTasks")?.addEventListener("click", async () => {
    await VL.pollNow();
    VL.toast("Đã làm mới danh sách tác vụ", "info");
  });

  document.querySelectorAll("[data-open-folder]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        await VL.api("/api/system/open-folder", { method: "POST", body: { target: button.dataset.openFolder } });
      } catch (error) {
        VL.toast(error.message, "error");
      }
    });
  });

  VL.subscribeTasks((tasks) => {
    renderTaskStats(tasks);
    renderRecentTasks(tasks);
  });

  (async () => {
    try {
      const data = await VL.api("/api/tasks?limit=30");
      renderTaskStats(data.tasks);
      renderRecentTasks(data.tasks);
    } catch (error) {
      $("recentTasks").innerHTML = `<div class="empty-mini">${escapeHtml(error.message)}</div>`;
    }
    loadOutputs();
    refreshStorage();
    setInterval(loadOutputs, 8000);
  })();
})();
