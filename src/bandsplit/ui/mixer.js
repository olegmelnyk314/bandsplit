// Мікшер: синхронне відтворення стемів, solo/mute, темп без зміни тону, зміна тону, цикл A–B, порівняння з оригіналом.
"use strict";

class StemPlayer {
  /**
   * lanes: [{id, url, vol, mute, kind}] — kind: "stem" | "original"
   * Кожна доріжка — окремий <audio>; синхронізуємо їх з «головною» (перша доріжка).
   * Звук іде через Web Audio: гучність доріжок, зміна тону (AudioWorklet), спільна гучність.
   */
  constructor(lanes, duration) {
    this.duration = duration;
    this.rate = 1;
    this.semitones = 0;
    this.masterVol = 1;
    this.compare = false; // A/B: чути лише оригінал
    this.loop = { on: false, a: 0, b: 0 };
    this.edit = { cuts: [], fadeIn: 0, fadeOut: 0 }; // міні-редактор: вирізане пропускається, краї — плавно
    this.playing = false;
    this.listeners = new Set();
    this.beforePlay = null; // async () => {} — відлік метронома перед стартом
    this._raf = 0;
    this._lastSync = 0;
    this.lanes = lanes.map((l) => {
      const el = new Audio();
      el.preload = "auto";
      el.preservesPitch = true;
      el.src = l.url;
      return { ...l, el, vol: l.vol ?? 1, mute: !!l.mute, solo: false, gain: null };
    });
    this.master = this.lanes[0].el;
    this.master.addEventListener("ended", () => {
      if (!this.loop.on) this.pause(true);
    });
    this._initAudio();
    this.applyVolumes();
  }

  _initAudio() {
    try {
      const ctx = (this.ctx = new AudioContext({ latencyHint: "interactive" }));
      this.bus = ctx.createGain();
      this.out = ctx.createGain();
      this.out.connect(ctx.destination);
      this.bus.connect(this.out);
      for (const l of this.lanes) {
        l.gain = ctx.createGain();
        ctx.createMediaElementSource(l.el).connect(l.gain);
        l.gain.connect(this.bus);
      }
      this.shifter = null;
      this.shiftLatency = 0;
      this._shifterReady = ctx.audioWorklet.addModule("pitch-worklet.js").then(() => {
        this.shifter = new AudioWorkletNode(ctx, "pitch-shifter", { outputChannelCount: [2] });
        this.shifter.port.onmessage = (e) => { if (e.data?.latency) this.shiftLatency = e.data.latency / ctx.sampleRate; };
        this.shifter.connect(this.out);
        this.setPitch(this.semitones);
      }).catch((e) => console.warn("pitch worklet", e));
    } catch (e) {
      console.warn("Web Audio недоступний — без зміни тону", e);
      this.ctx = null;
    }
  }

  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  _emit() { const t = this.time(); this.listeners.forEach((fn) => fn(t)); }

  time() { return this.master.currentTime || 0; }

  /** Затримка звуку доріжок відносно моменту часу (зсув тону додає один кадр обробки). */
  latency() { return this.semitones && this.shifter ? this.shiftLatency : 0; }

  audible(lane) {
    if (this.compare && this.lanes.some((l) => l.kind === "original")) return lane.kind === "original";
    const anySolo = this.lanes.some((l) => l.solo);
    return anySolo ? lane.solo : !lane.mute;
  }

  applyVolumes() {
    for (const l of this.lanes) {
      const v = this.audible(l) ? Math.max(0, Math.min(1, l.vol)) : 0;
      if (l.gain) { l.el.volume = 1; l.gain.gain.setTargetAtTime(v, this.ctx.currentTime, 0.01); }
      else l.el.volume = Math.max(0, Math.min(1, v * this.masterVol));
    }
    if (this.out) this.out.gain.setTargetAtTime(this.masterVol * this._fadeGain(this.time()), this.ctx.currentTime, 0.01);
  }

  /** Правки міні-редактора: {cuts: [[a, b]...], fade_in, fade_out} у секундах пісні. */
  setEdit(e) {
    this.edit = {
      cuts: (e?.cuts || []).map((c) => [+c[0], +c[1]]).sort((x, y) => x[0] - y[0]),
      fadeIn: Math.max(0, +e?.fade_in || 0), fadeOut: Math.max(0, +e?.fade_out || 0),
    };
    this.applyVolumes();
    this._emit();
  }

  /** Початок і кінець того, що лишилось після вирізання країв. */
  keepBounds() {
    let s = 0, e = this.duration;
    for (const [a, b] of this.edit.cuts) if (a <= s + 0.02) s = Math.max(s, b);
    for (const [a, b] of [...this.edit.cuts].reverse()) if (b >= e - 0.02) e = Math.min(e, a);
    return [s, Math.max(s, e)];
  }

  cutAt(t) { return this.edit.cuts.find(([a, b]) => t >= a && t < b - 0.005); }

  _fadeGain(t) {
    const { fadeIn, fadeOut } = this.edit;
    if (!fadeIn && !fadeOut) return 1;
    const [s, e] = this.keepBounds();
    let g = 1;
    if (fadeIn > 0 && t < s + fadeIn) g = Math.min(g, Math.max(0, (t - s) / fadeIn));
    if (fadeOut > 0 && t > e - fadeOut) g = Math.min(g, Math.max(0, (e - t) / fadeOut));
    return Math.sin((g * Math.PI) / 2) ** 2;
  }

  /** Зміна тону в півтонах (−12…+12). 0 — обробку повністю вимикаємо (жодних артефактів і затримки). */
  setPitch(semi) {
    this.semitones = Math.max(-12, Math.min(12, Math.round(semi || 0)));
    if (!this.ctx || !this.shifter) return;
    this.shifter.parameters.get("semitones").setValueAtTime(this.semitones, this.ctx.currentTime);
    try { this.bus.disconnect(); } catch (e) { /* ще не під'єднано */ }
    this.bus.connect(this.semitones ? this.shifter : this.out);
  }

  async play() {
    if (this.ctx?.state === "suspended") await this.ctx.resume().catch(() => {});
    let t = this.time();
    if (this.loop.on && (t < this.loop.a || t >= this.loop.b)) t = this.loop.a;
    if (t >= this.duration - 0.05) t = 0;
    if (this.edit.cuts.length) {
      const [s, e] = this.keepBounds();
      if (t < s || t >= e - 0.05) t = s;
      const c = this.cutAt(t);
      if (c) t = c[1];
    }
    this.lanes.forEach((l) => { l.el.currentTime = t; l.el.playbackRate = this.rate; });
    this.playing = true;
    const token = (this._playToken = (this._playToken || 0) + 1);
    if (this.beforePlay) {
      this._emit();
      await this.beforePlay(t);
      // натиснули стоп під час відліку (або стоп і знову пуск — тоді діє новий відлік)
      if (!this.playing || token !== this._playToken) return;
    }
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
    this._playToken = (this._playToken || 0) + 1;
    this.onPause?.();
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
    const cut = this.playing && this.edit.cuts.length ? this.cutAt(t) : null;
    if (this.edit.fadeIn || this.edit.fadeOut) this.out?.gain.setTargetAtTime(this.masterVol * this._fadeGain(t), this.ctx.currentTime, 0.015);
    if (cut) {
      // вирізаний шматок — перестрибуємо; вирізано до кінця — стоп на початку того, що лишилось
      if (cut[1] >= this.duration - 0.05 && !this.loop.on) { this.pause(); this.seek(this.keepBounds()[0]); return; }
      const to = cut[1] >= this.duration - 0.05 ? this.loop.a : cut[1];
      this.lanes.forEach((l) => { l.el.currentTime = to; });
    } else if (this.loop.on && t >= this.loop.b) {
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
    this.ctx?.close().catch(() => {});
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

/** Вікно перегляду (зум): {a, b} у секундах; null — уся пісня. */
function viewOf(duration, view) {
  return view && view.b > view.a ? { a: view.a, b: view.b } : { a: 0, b: duration };
}

function drawWave(canvas, peaks, color, alpha = 1, widthPx = null, view = null, duration = 0) {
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
  const vw = duration ? viewOf(duration, view) : { a: 0, b: 1 };
  const f0 = duration ? vw.a / duration : 0, f1 = duration ? vw.b / duration : 1;
  const norm = maxPeak > 0 ? Math.min(4, 0.95 / maxPeak) : 1; // тихі доріжки трохи підсилюємо візуально
  // Лінійна шкала (не корінь): видно, де тихіше, а де голосніше. Світла «тінь» — пік,
  // насичений стовпчик — середній рівень у цьому шматочку.
  ctx.fillStyle = color;
  const room = mid - 4 * dpr;
  for (let i = 0; i < n; i++) {
    const from = Math.min(peaks.length - 1, Math.floor((f0 + (i / n) * (f1 - f0)) * peaks.length));
    const to = Math.max(from + 1, Math.floor((f0 + ((i + 1) / n) * (f1 - f0)) * peaks.length));
    let v = 0, sum = 0;
    for (let k = from; k < to; k++) { if (peaks[k] > v) v = peaks[k]; sum += peaks[k]; }
    const avg = sum / (to - from);
    const peak = Math.max(dpr * 0.5, Math.min(1, v * norm) * room);
    const body = Math.max(dpr * 0.5, Math.min(1, avg * norm) * 0.85 * room);
    ctx.globalAlpha = alpha * 0.35;
    ctx.fillRect(i * step, mid - peak, bar, peak * 2);
    ctx.globalAlpha = alpha;
    ctx.fillRect(i * step, mid - body, bar, body * 2);
  }
  ctx.globalAlpha = 1;
}

function drawRuler(canvas, duration, beats, meter = 4, downbeat = 0, view = null) {
  const { w, h, dpr, ctx } = fitCanvas(canvas);
  ctx.clearRect(0, 0, w, h);
  const vw = viewOf(duration, view);
  const x = (t) => ((t - vw.a) / (vw.b - vw.a)) * w;
  ctx.font = `${11 * dpr}px "Segoe UI", sans-serif`;
  ctx.textBaseline = "middle";
  if (beats && beats.length > 8) {
    // Такти: кожні 4 долі, підпис — номер такту (з проріджуванням, щоб не злипалось)
    const barPx = x(beats[Math.min(meter, beats.length - 1)]) - x(beats[0]);
    const every = Math.max(1, Math.ceil((34 * dpr) / Math.max(1, barPx)));
    for (let i = 0; i < beats.length; i++) {
      if (beats[i] < vw.a - 1 || beats[i] > vw.b + 1) continue;
      const bx = Math.round(x(beats[i])) + 0.5;
      const pos = i - downbeat;
      const isBar = ((pos % meter) + meter) % meter === 0;
      const barNo = Math.floor(pos / meter) + 1;
      ctx.strokeStyle = isBar ? "rgba(255,255,255,.28)" : "rgba(255,255,255,.08)";
      if (!isBar && barPx < 26 * dpr) continue;
      ctx.beginPath();
      ctx.moveTo(bx, isBar ? h * 0.45 : h * 0.72);
      ctx.lineTo(bx, h);
      ctx.stroke();
      if (isBar && barNo >= 1 && (barNo - 1) % every === 0) {
        ctx.fillStyle = "rgba(200,206,220,.75)";
        ctx.fillText(String(barNo), bx + 4 * dpr, h * 0.38);
      }
    }
  } else {
    const span = vw.b - vw.a;
    const stepS = span > 300 ? 30 : span > 120 ? 15 : span > 40 ? 5 : span > 12 ? 2 : 1;
    for (let t = Math.ceil(vw.a / stepS) * stepS; t < vw.b; t += stepS) {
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
function barAt(t, beats, meter = 4, downbeat = 0) {
  if (!beats || beats.length < 8) return null;
  let i = 0;
  while (i < beats.length - 1 && beats[i + 1] <= t) i++;
  return Math.max(1, Math.floor((i - downbeat) / meter) + 1);
}
