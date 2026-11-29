/* Video Information */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const { escapeHtml } = VL;
  let info = null;

  function kv(key, value, mono = false) {
    return `<div class="kv"><div class="k">${escapeHtml(key)}</div><div class="v ${mono ? "mono" : ""}">${escapeHtml(value ?? "—")}</div></div>`;
  }

  function render(data) {
    info = data;
    $("viEmpty").hidden = true;
    $("viContent").hidden = false;
    $("viCopy").disabled = false;
    $("viFileName").textContent = data.name || "—";
    $("viFormatBadge").textContent = (data.format || "unknown").toUpperCase();
    const video = $("viVideo");
    if (video.dataset.token !== data._token) {
      video.src = data._url;
      video.dataset.token = data._token;
      video.load();
    }

    $("viBadges").innerHTML = [
      `<span class="chip">${escapeHtml(data.duration_human)}</span>`,
      `<span class="chip">${escapeHtml(data.size_human)}</span>`,
      data.video ? `<span class="chip">${escapeHtml(data.video.resolution)}</span>` : "",
      data.video ? `<span class="chip">${escapeHtml(data.video.fps_human)} fps</span>` : "",
      data.audio.length ? `<span class="chip">${data.audio.length} audio</span>` : "",
      data.subtitles.length ? `<span class="chip">${data.subtitles.length} phụ đề</span>` : "",
    ].join("");

    $("viOverview").innerHTML = [
      kv("Định dạng", data.format),
      kv("Tên định dạng", data.format_long),
      kv("Thời lượng", data.duration_human),
      kv("Dung lượng", data.size_human),
      kv("Bitrate tổng", data.bitrate_human),
      kv("Số luồng", String(data.stream_count)),
      kv("Chương", String(data.chapters)),
      kv("Xoay", data.rotation ? `${data.rotation}°` : "0°"),
    ].join("");

    if (data.video) {
      const v = data.video;
      $("viVideoStream").innerHTML = [
        kv("Codec", v.codec), kv("Profile", v.profile || "—"),
        kv("Độ phân giải", v.resolution), kv("FPS", v.fps_human),
        kv("Bitrate", v.bitrate_human), kv("Pixel format", v.pix_fmt),
        kv("Color space", v.color_space), kv("Số khung", v.frames ? String(v.frames) : "—"),
        kv("Hiển thị", `${v.display_width}×${v.display_height}`), kv("Xoay", v.rotation ? `${v.rotation}°` : "0°"),
      ].join("");
    } else {
      $("viVideoStream").innerHTML = `<div class="empty-mini">Không có luồng video.</div>`;
    }

    $("viAudioCount").textContent = String(data.audio.length);
    if (data.audio.length) {
      $("viAudioList").innerHTML = `<div class="table-wrap"><table class="table">
        <thead><tr><th>#</th><th>Codec</th><th>Kênh</th><th>Sample rate</th><th>Bitrate</th><th>Ngôn ngữ</th></tr></thead>
        <tbody>${data.audio.map((a, i) => `<tr>
          <td>${i + 1}</td><td>${escapeHtml(a.codec)}</td><td>${a.channels || "—"}</td>
          <td class="num">${a.sample_rate ? `${a.sample_rate} Hz` : "—"}</td><td class="num">${escapeHtml(a.bitrate_human)}</td>
          <td>${escapeHtml(a.language)}${a.title ? ` · ${escapeHtml(a.title)}` : ""}</td>
        </tr>`).join("")}</tbody></table></div>`;
    } else {
      $("viAudioList").innerHTML = `<div class="empty-mini">Không có âm thanh.</div>`;
    }

    $("viSubCount").textContent = String(data.subtitles.length);
    if (data.subtitles.length) {
      $("viSubList").innerHTML = `<div class="table-wrap"><table class="table">
        <thead><tr><th>#</th><th>Codec</th><th>Loại</th><th>Ngôn ngữ</th><th>Tiêu đề</th><th>Cờ</th></tr></thead>
        <tbody>${data.subtitles.map((s) => `<tr>
          <td>${s.relative_index + 1}</td><td>${escapeHtml(s.codec)}</td>
          <td>${s.bitmap ? '<span class="badge warn">Hình ảnh</span>' : '<span class="badge success">Văn bản</span>'}</td>
          <td>${escapeHtml(s.language)}</td><td>${escapeHtml(s.title || "—")}</td>
          <td>${s.forced ? '<span class="badge">Forced</span> ' : ""}${s.default ? '<span class="badge accent">Default</span>' : ""}</td>
        </tr>`).join("")}</tbody></table></div>`;
    } else {
      $("viSubList").innerHTML = `<div class="empty-mini">Không có phụ đề.</div>`;
    }
  }

  async function handleFiles(files) {
    if (!files.length) return;
    const progress = $("viUploadProgress");
    progress.hidden = false;
    $("viUploadBar").style.width = "0%";
    try {
      const data = await VL.uploadFiles([files[0]], (percent) => {
        $("viUploadBar").style.width = `${percent}%`;
        $("viUploadPct").textContent = `${percent.toFixed(0)}%`;
        $("viUploadText").textContent = percent >= 100 ? "FFprobe đang phân tích…" : "Đang tải lên…";
      });
      const upload = (data.uploads || [])[0];
      if (!upload) throw new Error((data.errors || ["Không tải lên được video"])[0]);
      const payload = { ...upload.info, name: upload.name, _token: upload.token, _url: upload.url };
      render(payload);
      try {
        const thumb = await VL.api("/api/media/thumbnail", { method: "POST", body: { token: upload.token } });
        $("viThumb").src = thumb.thumbnail;
        $("viThumbWrap").hidden = false;
      } catch (_) {
        $("viThumbWrap").hidden = true;
      }
      VL.toast("Đã phân tích video", "success");
    } catch (error) {
      VL.toast(error.message, "error");
    } finally {
      progress.hidden = true;
    }
  }

  $("viCopy").addEventListener("click", () => {
    if (!info) return;
    const lines = [
      `Tệp: ${info.name}`,
      `Định dạng: ${info.format}`,
      `Thời lượng: ${info.duration_human}`,
      `Dung lượng: ${info.size_human}`,
      `Bitrate: ${info.bitrate_human}`,
    ];
    if (info.video) {
      lines.push(`Video: ${info.video.codec} · ${info.video.resolution} · ${info.video.fps_human} fps · ${info.video.bitrate_human}`);
    }
    if (info.audio.length) lines.push(`Audio: ${info.audio.map((a) => `${a.codec} ${a.channels}ch`).join(", ")}`);
    if (info.subtitles.length) lines.push(`Phụ đề: ${info.subtitles.map((s) => s.codec).join(", ")}`);
    VL.copyText(lines.join("\n"));
  });

  VL.bindDropzone($("viDropzone"), $("viInput"), handleFiles);
})();
