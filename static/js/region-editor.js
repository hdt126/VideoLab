/* Interactive region selection overlay for Text Remover / Subtitle Remover */
(function () {
  "use strict";

  class RegionEditor {
    constructor(video, canvas, options = {}) {
      this.video = video;
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.regions = [];
      this.selected = -1;
      this.drag = null;
      this.enabled = true;
      this.onChange = options.onChange || (() => {});
      canvas.tabIndex = 0;
      this._bind();
      this._syncSize();
      this.redraw();
    }

    _syncSize() {
      const width = this.video.videoWidth || 0;
      const height = this.video.videoHeight || 0;
      if (width && height && (this.canvas.width !== width || this.canvas.height !== height)) {
        this.canvas.width = width;
        this.canvas.height = height;
        this.redraw();
      }
    }

    _bind() {
      this.video.addEventListener("loadedmetadata", () => this._syncSize());
      this.canvas.addEventListener("pointerdown", (event) => this._down(event));
      this.canvas.addEventListener("pointermove", (event) => this._move(event));
      this.canvas.addEventListener("pointerup", (event) => this._up(event));
      this.canvas.addEventListener("pointercancel", (event) => this._up(event));
      this.canvas.addEventListener("keydown", (event) => {
        if (event.key === "Delete" || event.key === "Backspace") {
          event.preventDefault();
          this.removeSelected();
        } else if (event.key === "Escape") {
          this.selected = -1;
          this.redraw();
          this.onChange(this.getRegions(), "select");
        }
      });
    }

    _point(event) {
      const rect = this.canvas.getBoundingClientRect();
      const x = (event.clientX - rect.left) / Math.max(1, rect.width);
      const y = (event.clientY - rect.top) / Math.max(1, rect.height);
      return { x: Math.min(1, Math.max(0, x)), y: Math.min(1, Math.max(0, y)) };
    }

    _hit(point) {
      for (let i = this.regions.length - 1; i >= 0; i -= 1) {
        const r = this.regions[i];
        if (point.x >= r.x && point.x <= r.x + r.w && point.y >= r.y && point.y <= r.y + r.h) return i;
      }
      return -1;
    }

    _down(event) {
      if (!this.enabled) return;
      event.preventDefault();
      this.canvas.focus();
      this.canvas.setPointerCapture?.(event.pointerId);
      const point = this._point(event);
      const hit = this._hit(point);
      if (hit >= 0) {
        this.selected = hit;
        this.drag = null;
        this.redraw();
        this.onChange(this.getRegions(), "select");
        return;
      }
      this.selected = -1;
      this.drag = { start: point, current: point };
      this.redraw();
    }

    _move(event) {
      if (!this.enabled) return;
      const point = this._point(event);
      if (this.drag) {
        this.drag.current = point;
        this.redraw();
        return;
      }
      const hit = this._hit(point);
      this.canvas.style.cursor = hit >= 0 ? "pointer" : "crosshair";
    }

    _up(event) {
      if (!this.drag) return;
      const point = this._point(event);
      const start = this.drag.start;
      this.drag = null;
      const x = Math.min(start.x, point.x);
      const y = Math.min(start.y, point.y);
      const w = Math.abs(point.x - start.x);
      const h = Math.abs(point.y - start.y);
      if (w > 0.004 && h > 0.004) {
        this.regions.push({ x, y, w, h });
        this.selected = this.regions.length - 1;
        this.onChange(this.getRegions(), "add");
      }
      this.redraw();
    }

    _rectToCanvas(r) {
      return { x: r.x * this.canvas.width, y: r.y * this.canvas.height, w: r.w * this.canvas.width, h: r.h * this.canvas.height };
    }

    redraw() {
      const ctx = this.ctx;
      if (!ctx) return;
      ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
      const scale = Math.max(0.75, this.canvas.width / 1100);
      this.regions.forEach((region, index) => {
        const r = this._rectToCanvas(region);
        const active = index === this.selected;
        ctx.save();
        ctx.fillStyle = active ? "rgba(124, 92, 255, 0.28)" : "rgba(124, 92, 255, 0.16)";
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.lineWidth = Math.max(1.5, 2.2 * scale);
        ctx.strokeStyle = active ? "#c4b5fd" : "#8b7bff";
        ctx.setLineDash(active ? [] : [8 * scale, 5 * scale]);
        ctx.strokeRect(r.x, r.y, r.w, r.h);
        ctx.setLineDash([]);
        const label = String(index + 1);
        const size = Math.max(13, Math.round(15 * scale));
        ctx.font = `700 ${size}px "Segoe UI", sans-serif`;
        const padding = Math.max(4, 6 * scale);
        const textWidth = ctx.measureText(label).width;
        const boxW = textWidth + padding * 2;
        const boxH = size + padding * 1.4;
        const bx = Math.min(Math.max(r.x, 2), this.canvas.width - boxW - 2);
        const by = Math.min(Math.max(r.y, 2), this.canvas.height - boxH - 2);
        ctx.fillStyle = active ? "#7c5cff" : "rgba(30, 35, 55, 0.92)";
        ctx.fillRect(bx, by, boxW, boxH);
        ctx.fillStyle = "#fff";
        ctx.fillText(label, bx + padding, by + boxH - padding * 1.1);
        ctx.restore();
      });
      if (this.drag) {
        const start = this.drag.start;
        const current = this.drag.current;
        const x = Math.min(start.x, current.x) * this.canvas.width;
        const y = Math.min(start.y, current.y) * this.canvas.height;
        const w = Math.abs(current.x - start.x) * this.canvas.width;
        const h = Math.abs(current.y - start.y) * this.canvas.height;
        ctx.save();
        ctx.fillStyle = "rgba(34, 211, 238, 0.18)";
        ctx.strokeStyle = "#22d3ee";
        ctx.lineWidth = Math.max(1.5, 2 * scale);
        ctx.setLineDash([6 * scale, 4 * scale]);
        ctx.fillRect(x, y, w, h);
        ctx.strokeRect(x, y, w, h);
        ctx.restore();
      }
    }

    getRegions() {
      return this.regions.map((r) => ({
        x: Number(r.x.toFixed(5)),
        y: Number(r.y.toFixed(5)),
        w: Number(r.w.toFixed(5)),
        h: Number(r.h.toFixed(5)),
      }));
    }

    setRegions(regions) {
      this.regions = (regions || []).map((r) => ({
        x: Math.max(0, Math.min(1, Number(r.x) || 0)),
        y: Math.max(0, Math.min(1, Number(r.y) || 0)),
        w: Math.max(0, Math.min(1, Number(r.w) || 0)),
        h: Math.max(0, Math.min(1, Number(r.h) || 0)),
      }));
      this.selected = this.regions.length ? this.regions.length - 1 : -1;
      this.redraw();
      this.onChange(this.getRegions(), "set");
    }

    removeSelected() {
      if (this.selected < 0 || this.selected >= this.regions.length) return;
      this.regions.splice(this.selected, 1);
      this.selected = this.regions.length ? Math.min(this.selected, this.regions.length - 1) : -1;
      this.redraw();
      this.onChange(this.getRegions(), "remove");
    }

    undo() {
      if (!this.regions.length) return;
      this.regions.pop();
      this.selected = this.regions.length ? this.regions.length - 1 : -1;
      this.redraw();
      this.onChange(this.getRegions(), "remove");
    }

    clear() {
      this.regions = [];
      this.selected = -1;
      this.redraw();
      this.onChange(this.getRegions(), "clear");
    }

    setEnabled(value) {
      this.enabled = !!value;
      this.canvas.style.cursor = this.enabled ? "crosshair" : "default";
      this.canvas.style.opacity = this.enabled ? "1" : "0.55";
    }
  }

  VL.RegionEditor = RegionEditor;

  class VideoController {
    constructor(video, options = {}) {
      this.video = video;
      this.playBtn = options.playBtn;
      this.seek = options.seek;
      this.timeLabel = options.timeLabel;
      this.seeking = false;
      this._bind();
      this.update();
    }

    _bind() {
      if (this.playBtn) this.playBtn.addEventListener("click", () => {
        if (this.video.paused) this.video.play().catch(() => {});
        else this.video.pause();
      });
      this.video.addEventListener("play", () => this.updateIcon());
      this.video.addEventListener("pause", () => this.updateIcon());
      this.video.addEventListener("ended", () => this.updateIcon());
      this.video.addEventListener("timeupdate", () => this.update());
      this.video.addEventListener("loadedmetadata", () => {
        if (this.seek) {
          this.seek.max = this.video.duration || 0;
          this.seek.value = this.video.currentTime || 0;
        }
        this.update();
      });
      if (this.seek) {
        this.seek.addEventListener("pointerdown", () => { this.seeking = true; });
        this.seek.addEventListener("pointerup", () => { this.seeking = false; });
        this.seek.addEventListener("input", () => {
          this.video.currentTime = Number(this.seek.value) || 0;
          this.updateLabel();
        });
      }
      this.video.addEventListener("click", () => {
        if (this.video.paused) this.video.play().catch(() => {});
        else this.video.pause();
      });
      this.updateIcon();
    }

    update() {
      if (!this.seeking && this.seek) this.seek.value = this.video.currentTime || 0;
      this.updateLabel();
    }

    updateLabel() {
      if (this.timeLabel) {
        this.timeLabel.textContent = `${VL.formatTimecode(this.video.currentTime || 0)} / ${VL.formatTimecode(this.video.duration || 0)}`;
      }
    }

    updateIcon() {
      if (!this.playBtn) return;
      this.playBtn.innerHTML = VL.icon(this.video.paused ? "play" : "pause");
      this.playBtn.title = this.video.paused ? "Phát" : "Tạm dừng";
    }
  }

  VL.VideoController = VideoController;
})();
