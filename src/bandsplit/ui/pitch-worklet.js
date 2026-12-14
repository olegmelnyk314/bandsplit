// Зміна висоти тону без зміни темпу в реальному часі (фазовий вокодер у AudioWorklet).
// Класичний алгоритм «зсуву спектра»: кожен кадр FFT розкладаємо на частоти, множимо частоти
// на коефіцієнт і збираємо сигнал назад. Затримка — один кадр (FRAME семплів), її компенсує метроном.
"use strict";

const FRAME = 4096; // довгий кадр — точніші низькі ноти (бас); 4096 / 48 кГц ≈ 85 мс
const OSAMP = 4; // перекриття кадрів
const HOP = FRAME / OSAMP;
// Поправка гучності для зсувів −12…+12 (виміряно на синусоїдах 80–1000 Гц): після зсуву
// енергія розходиться між бінами інакше, і без поправки тон «сідає».
let GAIN = [1.497, 1.452, 1.396, 1.289, 1.277, 1.274, 1.183, 1.193, 1.183, 1.168, 1.038, 1.055, 1, 1.107, 1.133, 1.131, 1.329, 1.566, 1.602, 1.627, 1.811, 1.836, 1.878, 1.783, 1.637];

class FFT {
  constructor(n) {
    this.n = n;
    this.rev = new Uint32Array(n);
    const bits = Math.log2(n);
    for (let i = 0; i < n; i++) {
      let r = 0;
      for (let b = 0; b < bits; b++) r |= ((i >> b) & 1) << (bits - 1 - b);
      this.rev[i] = r;
    }
    this.cos = new Float64Array(n / 2);
    this.sin = new Float64Array(n / 2);
    for (let i = 0; i < n / 2; i++) {
      this.cos[i] = Math.cos((2 * Math.PI * i) / n);
      this.sin[i] = Math.sin((2 * Math.PI * i) / n);
    }
  }
  // re/im на місці; inverse — без нормування
  run(re, im, inverse) {
    const n = this.n, rev = this.rev;
    for (let i = 0; i < n; i++) {
      const j = rev[i];
      if (j > i) {
        let t = re[i]; re[i] = re[j]; re[j] = t;
        t = im[i]; im[i] = im[j]; im[j] = t;
      }
    }
    const sign = inverse ? 1 : -1;
    for (let size = 2; size <= n; size <<= 1) {
      const half = size >> 1, step = n / size;
      for (let start = 0; start < n; start += size) {
        for (let k = 0; k < half; k++) {
          const wr = this.cos[k * step], wi = sign * this.sin[k * step];
          const a = start + k, b = a + half;
          const xr = re[b] * wr - im[b] * wi;
          const xi = re[b] * wi + im[b] * wr;
          re[b] = re[a] - xr; im[b] = im[a] - xi;
          re[a] += xr; im[a] += xi;
        }
      }
    }
  }
}

class Channel {
  constructor(fft, window) {
    this.fft = fft;
    this.win = window;
    this.inFifo = new Float32Array(FRAME);
    this.outFifo = new Float32Array(FRAME);
    this.outAccum = new Float64Array(2 * FRAME);
    this.lastPhase = new Float64Array(FRAME / 2 + 1);
    this.sumPhase = new Float64Array(FRAME / 2 + 1);
    this.anaMag = new Float64Array(FRAME / 2 + 1);
    this.anaFreq = new Float64Array(FRAME / 2 + 1);
    this.synMag = new Float64Array(FRAME / 2 + 1);
    this.synFreq = new Float64Array(FRAME / 2 + 1);
    this.re = new Float64Array(FRAME);
    this.im = new Float64Array(FRAME);
    this.rover = FRAME - HOP;
  }

  process(input, output, ratio, gain) {
    this.gain = gain;
    const latency = FRAME - HOP;
    const expct = (2 * Math.PI * HOP) / FRAME;
    const half = FRAME / 2;
    for (let i = 0; i < input.length; i++) {
      this.inFifo[this.rover] = input[i];
      output[i] = this.outFifo[this.rover - latency];
      this.rover++;
      if (this.rover < FRAME) continue;
      this.rover = latency;
      const { re, im, win } = this;
      for (let k = 0; k < FRAME; k++) { re[k] = this.inFifo[k] * win[k]; im[k] = 0; }
      this.fft.run(re, im, false);
      // аналіз: справжня частота кожного біна з різниці фаз між кадрами
      for (let k = 0; k <= half; k++) {
        const mag = 2 * Math.hypot(re[k], im[k]);
        const phase = Math.atan2(im[k], re[k]);
        let d = phase - this.lastPhase[k];
        this.lastPhase[k] = phase;
        d -= k * expct;
        let qpd = Math.trunc(d / Math.PI);
        qpd += qpd >= 0 ? qpd & 1 : -(qpd & 1);
        d -= Math.PI * qpd;
        this.anaMag[k] = mag;
        this.anaFreq[k] = k + (OSAMP * d) / (2 * Math.PI); // у бінах
      }
      // зсув
      this.synMag.fill(0);
      this.synFreq.fill(0);
      for (let k = 0; k <= half; k++) {
        const idx = Math.round(k * ratio);
        if (idx > half) break;
        if (this.anaMag[k] > this.synMag[idx]) { // в один бін — найсильніша складова, без «бриніння»
          this.synMag[idx] = this.anaMag[k];
          this.synFreq[idx] = this.anaFreq[k] * ratio;
        }
      }
      const g = this.gain;
      if (g !== 1) for (let k = 0; k <= half; k++) this.synMag[k] *= g;
      // синтез
      for (let k = 0; k <= half; k++) {
        const d = (this.synFreq[k] - k) * ((2 * Math.PI) / OSAMP) + k * expct;
        this.sumPhase[k] += d;
        const mag = this.synMag[k];
        re[k] = mag * Math.cos(this.sumPhase[k]);
        im[k] = mag * Math.sin(this.sumPhase[k]);
      }
      for (let k = half + 1; k < FRAME; k++) { re[k] = re[FRAME - k]; im[k] = -im[FRAME - k]; }
      this.fft.run(re, im, true);
      const norm = 1 / (half * OSAMP) * (2 / 3); // 2/3 — компенсація суми квадратів вікна Ганна при 4× перекритті
      for (let k = 0; k < FRAME; k++) this.outAccum[k] += win[k] * re[k] * norm;
      for (let k = 0; k < HOP; k++) this.outFifo[k] = this.outAccum[k];
      this.outAccum.copyWithin(0, HOP);
      this.outAccum.fill(0, 2 * FRAME - HOP);
      this.inFifo.copyWithin(0, HOP);
    }
  }
}

class PitchShifter extends AudioWorkletProcessor {
  static get parameterDescriptors() {
    return [{ name: "semitones", defaultValue: 0, minValue: -12, maxValue: 12, automationRate: "k-rate" }];
  }
  constructor() {
    super();
    this.fft = new FFT(FRAME);
    this.win = new Float64Array(FRAME);
    for (let k = 0; k < FRAME; k++) this.win[k] = 0.5 - 0.5 * Math.cos((2 * Math.PI * k) / FRAME);
    this.ch = [];
    this.port.postMessage({ latency: FRAME - HOP });
  }
  process(inputs, outputs, params) {
    const input = inputs[0], output = outputs[0];
    const semi = Math.max(-12, Math.min(12, Math.round(params.semitones[0])));
    const ratio = Math.pow(2, semi / 12);
    const gain = GAIN[semi + 12];
    for (let c = 0; c < output.length; c++) {
      if (!this.ch[c]) this.ch[c] = new Channel(this.fft, this.win);
      const src = input[c] || input[0];
      if (!src) { output[c].fill(0); continue; }
      this.ch[c].process(src, output[c], ratio, gain);
    }
    return true;
  }
}

registerProcessor("pitch-shifter", PitchShifter);
