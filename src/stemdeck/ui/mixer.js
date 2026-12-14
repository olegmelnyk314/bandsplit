// Мікшер: синхронне відтворення стемів, solo/mute, темп без зміни тону, цикл A–B, порівняння з оригіналом.
"use strict";

class StemPlayer {
  /**
   * lanes: [{id, url, vol, mute, kind}] — kind: "stem" | "click" | "original"
   * Кожна доріжка — окремий <audio>; синхронізуємо їх з «головною» (перша доріжка).
   */
  constructor(lanes, duration) {
    this.duration = duration;
    this.rate = 1;
    this.masterVol = 1;
    this.compare = false; // A/B: чути лише оригінал
    this.loop = { on: false, a: 0, b: 0 };
    this.playing = false;
    this.listeners = new Set();
    this._raf = 0;
    this._lastSync = 0;
    this.lanes = lanes.map((l) => {
      const el = new Audio();
      el.preload = "auto";
      el.preservesPitch = true;
      el.src = l.url;
      return { ...l, el, vol: l.vol ?? 1, mute: !!l.mute, solo: false };
    });
    this.master = this.lanes[0].el;
    this.master.addEventListener("ended", () => {
      if (!this.loop.on) this.pause(true);
    });
    this.applyVolumes();
  }

  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  _emit() { const t = this.time(); this.listeners.forEach((fn) => fn(t)); }

  time() { return this.master.currentTime || 0; }

  audible(lane) {
    if (this.compare) return lane.kind === "original";
    const anySolo = this.lanes.some((l) => l.solo);
    return anySolo ? lane.solo : !lane.mute;
  }

  applyVolumes() {
    for (const l of this.lanes) {
      l.el.volume = this.audible(l) ? Math.max(0, Math.min(1, l.vol * this.masterVol)) : 0;
    }
  }

  async play() {
    let t = this.time();
    if (this.loop.on && (t < this.loop.a || t >= this.loop.b)) t = this.loop.a;
    if (t >= this.duration - 0.05) t = 0;
    this.lanes.forEach((l) => { l.el.currentTime = t; l.el.playbackRate = this.rate; });
    this.playing = true;
    try {
      await Promise.all(this.lanes.map((l) => l.el.play()));
    } catch (e) {
      console.warn("play", e);
    }
    cancelAnimationFrame(this._raf);
    this._tick();
  }

  pause(toStart = false) {
    this.playing = false;
    this.lanes.forEach((l) => l.el.pause());
    cancelAnimationFrame(this._raf);
    if (toStart) this.seek(this.loop.on ? this.loop.a : 0);
    this._emit();
  }

  toggle() { this.playing ? this.pause() : this.play(); }

  seek(t) {
    t = Math.max(0, Math.min(this.duration - 0.01, t));
    this.lanes.forEach((l) => { l.el.currentTime = t; });
    this._emit();
  }

  setRate(r) {
    this.rate = r;
    this.lanes.forEach((l) => { l.el.playbackRate = r; l.el.preservesPitch = true; });
  }

  setLoop(a, b) {
    if (b - a < 0.25) { this.loop = { on: false, a: 0, b: 0 }; this._emit(); return; }
    this.loop = { on: true, a, b };
    const t = this.time();
    if (t < a || t > b) this.seek(a);
    this._emit();
  }

  _tick() {
    const t = this.time();
    if (this.loop.on && t >= this.loop.b) {
      this.lanes.forEach((l) => { l.el.currentTime = this.loop.a; });
    } else if (this.playing && performance.now() - this._lastSync > 400) {
      // Підтягуємо доріжки, що «втекли» від головної більш ніж на 45 мс
      this._lastSync = performance.now();
      for (const l of this.lanes) {
        if (l.el === this.master) continue;
        if (Math.abs(l.el.currentTime - t) > 0.045) l.el.currentTime = t;
        if (l.el.paused && !this.master.paused) l.el.play().catch(() => {});
      }
    }
    this._emit();
    if (this.playing) this._raf = requestAnimationFrame(() => this._tick());
  }

  destroy() {
    this.pause();
    this.listeners.clear();
    this.lanes.forEach((l) => { l.el.removeAttribute("src"); l.el.load(); });
  }
}

// ------------------------------------------------------------- малювання ---
function fitCanvas(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(1, Math.round(canvas.clientWidth * dpr));
  const h = Math.max(1, Math.round(canvas.clientHeight * dpr));
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  return { w, h, dpr, ctx: canvas.getContext("2d") };
}

function drawWave(canvas, peaks, color, alpha = 1, widthPx = null) {
  if (widthPx) canvas.style.width = widthPx + "px";
  const { w, h, dpr, ctx } = fitCanvas(canvas);
  ctx.clearRect(0, 0, w, h);
  if (!peaks || !peaks.length) return;
  const mid = h / 2;
  const bar = Math.max(1, Math.round(2 * dpr));
  const gap = Math.max(1, Math.round(1 * dpr));
  const step = bar + gap;
  const n = Math.floor(w / step);
  let maxPeak = 0;
  for (const p of peaks) if (p > maxPeak) maxPeak = p;
  const norm = maxPeak > 0 ? Math.min(4, 0.95 / maxPeak) : 1; // тихі доріжки трохи підсилюємо візуально
  ctx.globalAlpha = alpha;
  ctx.fillStyle = color;
  for (let i = 0; i < n; i++) {
    const from = Math.floor((i / n) * peaks.length);
    const to = Math.max(from + 1, Math.floor(((i + 1) / n) * peaks.length));
    let v = 0;
    for (let k = from; k < to; k++) if (peaks[k] > v) v = peaks[k];
    const amp = Math.max(dpr, Math.sqrt(Math.min(1, v * norm)) * (mid - 6 * dpr));
    ctx.fillRect(i * step, mid - amp, bar, amp * 2);
  }
  ctx.globalAlpha = 1;
}

function drawRuler(canvas, duration, beats) {
  const { w, h, dpr, ctx } = fitCanvas(canvas);
  ctx.clearRect(0, 0, w, h);
  const x = (t) => (t / duration) * w;
  ctx.font = `${11 * dpr}px "Segoe UI", sans-serif`;
  ctx.textBaseline = "middle";
  if (beats && beats.length > 8) {
    // Такти: кожні 4 долі, підпис — номер такту (з проріджуванням, щоб не злипалось)
    const barPx = x(beats[Math.min(4, beats.length - 1)]) - x(beats[0]);
    const every = Math.max(1, Math.ceil((34 * dpr) / Math.max(1, barPx)));
    for (let i = 0; i < beats.length; i++) {
      const bx = Math.round(x(beats[i])) + 0.5;
      const isBar = i % 4 === 0;
      const barNo = i / 4 + 1;
      ctx.strokeStyle = isBar ? "rgba(255,255,255,.28)" : "rgba(255,255,255,.08)";
      if (!isBar && barPx < 26 * dpr) continue;
      ctx.beginPath();
      ctx.moveTo(bx, isBar ? h * 0.45 : h * 0.72);
      ctx.lineTo(bx, h);
      ctx.stroke();
      if (isBar && (barNo - 1) % every === 0) {
        ctx.fillStyle = "rgba(200,206,220,.75)";
        ctx.fillText(String(barNo), bx + 4 * dpr, h * 0.38);
      }
    }
  } else {
    const stepS = duration > 300 ? 30 : duration > 120 ? 15 : 5;
    for (let t = 0; t < duration; t += stepS) {
      const bx = Math.round(x(t)) + 0.5;
      ctx.strokeStyle = "rgba(255,255,255,.25)";
      ctx.beginPath(); ctx.moveTo(bx, h * 0.5); ctx.lineTo(bx, h); ctx.stroke();
      ctx.fillStyle = "rgba(200,206,220,.75)";
      ctx.fillText(fmtTime(t, false), bx + 4 * dpr, h * 0.32);
    }
  }
}

function fmtTime(t, tenths = true) {
  if (!isFinite(t)) t = 0;
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  return tenths ? `${m}:${s.toFixed(1).padStart(4, "0")}` : `${m}:${String(Math.floor(s)).padStart(2, "0")}`;
}

/** Номер такту для моменту t (за сіткою долей), для підписів циклу. */
function barAt(t, beats) {
  if (!beats || beats.length < 8) return null;
  let i = 0;
  while (i < beats.length - 1 && beats[i + 1] <= t) i++;
  return Math.floor(i / 4) + 1;
}
