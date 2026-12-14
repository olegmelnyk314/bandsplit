// Метроном, що грає «наживо» через Web Audio: іде за справжніми долями пісні (живий темп)
// або рівним темпом, з розміром, акцентом, дробленням, відліком перед стартом і підстроюванням.
"use strict";

const METRO_DEFAULTS = {
  on: false,
  vol: 0.8,
  sound: "click", // click | wood | beep | cowbell
  accent: true, // перша доля такту голосніше й вище
  meter: 4, // долей у такті
  subdiv: 1, // 1 — чверті, 2 — восьмі, 3 — тріолі, 4 — шістнадцяті
  countIn: 0, // тактів відліку перед стартом
  mode: "song", // song — за долями пісні; steady — рівний темп
  bpm: 120, // для рівного темпу
  downbeat: 0, // яка з визначених долей — перша в такті (0…meter-1)
  nudge: 0, // мс: + пізніше, − раніше
};
const METRO_SOUNDS = { click: N_("Клік"), wood: N_("Дерев'яний"), beep: N_("Біп"), cowbell: N_("Ковбел") };

class Metronome {
  constructor(player, beats, opts = {}) {
    this.player = player;
    this.songBeats = (beats || []).filter((b) => b >= 0);
    this.o = { ...METRO_DEFAULTS, ...opts };
    if (!this.o.bpm || this.o.bpm < 20) this.o.bpm = 120;
    this.last = null;
    this.timer = 0;
    this.onBeat = null; // (рівень 0|1|2, затримка с) — для блимання індикатора
    this.ctx = player.ctx;
    if (!this.ctx) return;
    this.out = this.ctx.createGain();
    this.out.connect(this.ctx.destination);
    this.setVolume(this.o.vol);
    const n = Math.round(this.ctx.sampleRate * 0.05);
    this.noise = this.ctx.createBuffer(1, n, this.ctx.sampleRate);
    const d = this.noise.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = Math.random() * 2 - 1;
    player.beforePlay = (t) => this.countIn(t);
    player.onPause = () => this.stopCountIn();
    this.timer = setInterval(() => this._schedule(), 25);
  }

  set(patch) {
    Object.assign(this.o, patch);
    if ("vol" in patch) this.setVolume(this.o.vol);
    this.last = null;
  }

  setVolume(v) { if (this.out) this.out.gain.value = Math.max(0, Math.min(1.5, v)) ** 2 * 1.2; }

  /** Середній крок долі навколо моменту t (секунди пісні). */
  period(t = 0) {
    if (this.o.mode === "steady" || this.songBeats.length < 2) return 60 / this.o.bpm;
    const b = this.songBeats;
    let i = b.findIndex((x) => x > t);
    if (i < 0) i = b.length - 1;
    const lo = Math.max(1, i - 4), hi = Math.min(b.length - 1, i + 4);
    return (b[hi] - b[lo - 1]) / (hi - lo + 1);
  }

  /** Долі (час, номер долі) у проміжку [from, to): за піснею, з продовженням до початку й після кінця. */
  beatsIn(from, to) {
    const out = [];
    const b = this.songBeats;
    if (this.o.mode === "steady" || b.length < 2) {
      const p = 60 / this.o.bpm, anchor = b[0] || 0;
      for (let k = Math.ceil((from - anchor) / p); anchor + k * p < to; k++) out.push([anchor + k * p, k, p]);
      return out;
    }
    const first = b[0], last = b[b.length - 1];
    const pFirst = (b[Math.min(8, b.length - 1)] - first) / Math.min(8, b.length - 1);
    const pLast = (last - b[Math.max(0, b.length - 9)]) / Math.min(8, b.length - 1);
    if (from < first) for (let k = Math.ceil((from - first) / pFirst); k < 0 && first + k * pFirst < to; k++) out.push([first + k * pFirst, k, pFirst]);
    let i = Math.max(0, b.findIndex((x) => x >= from));
    if (b[b.length - 1] < from) i = b.length;
    for (; i < b.length && b[i] < to; i++) out.push([b[i], i, (b[i + 1] ?? b[i] + pLast) - b[i]]);
    if (to > last) for (let k = Math.max(1, Math.ceil((from - last) / pLast)); last + k * pLast < to; k++) out.push([last + k * pLast, b.length - 1 + k, pLast]);
    return out;
  }

  _level(index) {
    const pos = (((index - this.o.downbeat) % this.o.meter) + this.o.meter) % this.o.meter;
    return pos === 0 && this.o.accent ? 0 : 1;
  }

  _schedule() {
    const pl = this.player;
    if (!this.ctx || !this.o.on || !pl.playing || pl.master.paused) { this.last = null; return; }
    const t = pl.time(), rate = pl.rate || 1, now = this.ctx.currentTime;
    const ahead = 0.15 * rate;
    if (this.last == null || t < this.last - 0.25 || t > this.last + 1) this.last = t - 0.02; // перемотка / цикл
    const to = Math.min(t + ahead, pl.loop.on ? pl.loop.b : Infinity);
    if (to <= this.last) return;
    const lat = pl.latency() + this.o.nudge / 1000;
    // беремо долю трохи раніше, щоб не загубити дроблення між нею й наступною
    for (const [bt, idx, per] of this.beatsIn(this.last - per0(this), to)) {
      for (let s = 0; s < this.o.subdiv; s++) {
        const x = bt + (per * s) / this.o.subdiv;
        if (x <= this.last || x > to) continue;
        const when = now + (x - t) / rate + lat;
        if (when < now - 0.01) continue;
        const level = s === 0 ? this._level(idx) : 2;
        this.play(Math.max(now, when), level);
        this.onBeat?.(level, Math.max(0, when - now), s === 0 ? idx : null);
      }
    }
    this.last = to;
    function per0(m) { return m.period(t) * 1.01; }
  }

  /** Відлік перед стартом: N тактів у поточному темпі (з урахуванням швидкості відтворення). */
  countIn(t) {
    if (!this.ctx || !this.o.on || !this.o.countIn) return Promise.resolve();
    const p = this.period(t) / (this.player.rate || 1);
    const n = this.o.countIn * this.o.meter;
    const start = this.ctx.currentTime + 0.08;
    this._countNodes = [];
    for (let k = 0; k < n; k++) {
      const level = k % this.o.meter === 0 && this.o.accent ? 0 : 1;
      this._countNodes.push(this.play(start + k * p, level));
      this.onBeat?.(level, start + k * p - this.ctx.currentTime, null);
    }
    // доріжки стартують рівно на наступну долю після відліку
    const wait = (start + n * p - this.ctx.currentTime - this.player.latency()) * 1000;
    return new Promise((r) => setTimeout(r, Math.max(0, wait)));
  }

  /** Пауза під час відліку — заглушити вже заплановані удари. */
  stopCountIn() {
    for (const g of this._countNodes || []) {
      try { g.gain.cancelScheduledValues(0); g.gain.value = 0; g.disconnect(); } catch (e) { /* уже відзвучав */ }
    }
    this._countNodes = [];
  }

  /** Один удар. level: 0 — акцент, 1 — доля, 2 — дроблення. */
  play(when, level) {
    const ctx = this.ctx;
    const amp = [1, 0.62, 0.32][level];
    const env = ctx.createGain();
    env.connect(this.out);
    env.gain.setValueAtTime(0, when);
    env.gain.linearRampToValueAtTime(amp, when + 0.001);
    const sound = this.o.sound;
    if (sound === "click") {
      const src = ctx.createBufferSource();
      src.buffer = this.noise;
      const bp = ctx.createBiquadFilter();
      bp.type = "bandpass";
      bp.frequency.value = [3200, 2200, 1700][level];
      bp.Q.value = 4;
      src.connect(bp).connect(env);
      env.gain.exponentialRampToValueAtTime(0.001, when + 0.03);
      src.start(when);
      src.stop(when + 0.05);
      const g2 = ctx.createGain(); // підсилення: смуговий фільтр «з'їдає» гучність
      env.disconnect();
      env.connect(g2).connect(this.out);
      g2.gain.value = 3.5;
      return env;
    }
    const freqs = { wood: [1250, 950, 800], beep: [1760, 1320, 990], cowbell: [800, 560, 560] }[sound] || [1000, 800, 600];
    const dur = { wood: 0.05, beep: 0.07, cowbell: 0.18 }[sound] || 0.06;
    const oscs = sound === "cowbell" ? [freqs[level], freqs[level] * 1.48] : [freqs[level]];
    for (const f of oscs) {
      const o = ctx.createOscillator();
      o.type = sound === "wood" ? "triangle" : sound === "cowbell" ? "square" : "sine";
      o.frequency.setValueAtTime(f, when);
      if (sound === "wood") o.frequency.exponentialRampToValueAtTime(f * 0.7, when + dur);
      const g = ctx.createGain();
      g.gain.value = sound === "cowbell" ? 0.25 : 0.8;
      o.connect(g).connect(env);
      o.start(when);
      o.stop(when + dur + 0.02);
    }
    env.gain.exponentialRampToValueAtTime(0.001, when + dur);
    return env;
  }

  destroy() {
    clearInterval(this.timer);
    this.player.beforePlay = null;
    this.player.onPause = null;
    try { this.out?.disconnect(); } catch (e) { /* вже від'єднано */ }
  }
}
