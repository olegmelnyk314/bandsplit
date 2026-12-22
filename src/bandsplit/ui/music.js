// Музична арифметика для інтерфейсу: транспонування тональностей і акордів.
"use strict";

const SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"];
const PITCH_OF = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
// тональності, які пишуть з бемолями (F-dur, B♭-dur… / d-moll, g-moll…)
const FLAT_MAJOR = new Set([5, 10, 3, 8, 1, 6]);
const FLAT_MINOR = new Set([2, 7, 0, 5, 10, 3]);

const mod12 = (n) => ((n % 12) + 12) % 12;

function useFlats(tonic, mode) {
  if (tonic == null) return false;
  return mode === "minor" ? FLAT_MINOR.has(tonic) : FLAT_MAJOR.has(tonic);
}

function noteName(pc, flats) {
  return (flats ? FLAT_NAMES : SHARP_NAMES)[mod12(pc)];
}

/** Тональність після зсуву на semi півтонів: {key, tonic, mode}. */
function transposeKey(key, semi) {
  if (!key || key.tonic == null) return key;
  const tonic = mod12(key.tonic + semi);
  const flats = useFlats(tonic, key.mode);
  return { ...key, tonic, key: noteName(tonic, flats) + (key.mode === "minor" ? "m" : "") };
}

/** "C#m7" → {root: 1, suffix: "m7"}; "N" (без акорду) → null. */
function parseChord(label) {
  const m = /^([A-G])([#b]?)(.*)$/.exec(label || "");
  if (!m) return null;
  return { root: mod12(PITCH_OF[m[1]] + (m[2] === "#" ? 1 : m[2] === "b" ? -1 : 0)), suffix: m[3] };
}

/** Назва акорду після транспонування; flats — писати бемолями (за тональністю). */
function chordName(label, semi = 0, flats = false) {
  const c = parseChord(label);
  if (!c) return label === "N" ? "" : label;
  return noteName(c.root + semi, flats) + c.suffix;
}

/** «Am7» → «Am», «D5» → за тональністю пісні «Dm»: найпростіша заміна акорду. */
function simpleChord(label, key) {
  const c = parseChord(label);
  if (!c) return label;
  const root = noteName(c.root, false);
  if (c.suffix === "5") {
    if (key?.tonic == null) return root;
    const major = mod12(key.tonic + (key.mode === "minor" ? 3 : 0)); // паралельний мажор: ii, iii, vi — мінорні
    return root + ([2, 4, 9].includes(mod12(c.root - major)) ? "m" : "");
  }
  return root + (/^(m(?!aj)|dim)/.test(c.suffix) ? "m" : "");
}

// Аплікатури для гітари (стандартний стрій), струни від 6-ї до 1-ї; null — не грати. Те саме, що в рушії (tabs.py).
const OPEN_SHAPES = {
  C: [null, 3, 2, 0, 1, 0], D: [null, null, 0, 2, 3, 2], G: [3, 2, 0, 0, 0, 3], Dm: [null, null, 0, 2, 3, 1],
  C7: [null, 3, 2, 3, 1, 0], Cmaj7: [null, 3, 2, 0, 0, 0], D7: [null, null, 0, 2, 1, 2], Dm7: [null, null, 0, 2, 1, 1],
  Dmaj7: [null, null, 0, 2, 2, 2], Dsus4: [null, null, 0, 2, 3, 3], Dsus2: [null, null, 0, 2, 3, 0], D5: [null, null, 0, 2, 3, null],
  G7: [3, 2, 0, 0, 0, 1], Gmaj7: [3, 2, 0, 0, 0, 2], B7: [null, 2, 1, 2, 0, 2], Fmaj7: [null, null, 3, 2, 1, 0],
};
const FORMS_E = { "": [0, 2, 2, 1, 0, 0], m: [0, 2, 2, 0, 0, 0], 7: [0, 2, 0, 1, 0, 0], m7: [0, 2, 0, 0, 0, 0],
  maj7: [0, 2, 1, 1, 0, 0], sus4: [0, 2, 2, 2, 0, 0], 5: [0, 2, 2, null, null, null], aug: [0, 3, 2, 1, 1, 0] };
const FORMS_A = { "": [null, 0, 2, 2, 2, 0], m: [null, 0, 2, 2, 1, 0], 7: [null, 0, 2, 0, 2, 0], m7: [null, 0, 2, 0, 1, 0],
  maj7: [null, 0, 2, 1, 2, 0], sus4: [null, 0, 2, 2, 3, 0], sus2: [null, 0, 2, 2, 0, 0], 5: [null, 0, 2, 2, null, null],
  dim: [null, 0, 1, 2, 1, null], m7b5: [null, 0, 1, 0, 1, null] };

function chordShape(label) {
  let c = parseChord(label);
  if (!c) return null;
  const name = noteName(c.root, false) + c.suffix;
  if (OPEN_SHAPES[name]) return OPEN_SHAPES[name];
  if (!FORMS_E[c.suffix] && !FORMS_A[c.suffix]) c = parseChord(simpleChord(name));
  const opts = [[mod12(c.root - 4), FORMS_E[c.suffix]], [mod12(c.root - 9), FORMS_A[c.suffix]]].filter((o) => o[1]);
  const [fret, form] = opts.reduce((a, b) => (b[0] < a[0] ? b : a));
  return form.map((f) => (f == null ? null : fret + f));
}

/** Чи береться акорд без баре: є відкриті струни або це пауер-акорд на трьох струнах. */
function easyShape(label) {
  const s = chordShape(label);
  return !!s && Math.max(...s.filter((f) => f != null)) <= 3 && s.some((f) => f === 0);
}

/** Схема аплікатури — маленький гриф. */
function shapeSvg(label) {
  const s = chordShape(label);
  if (!s) return "";
  const used = s.filter((f) => f > 0);
  const top = used.length && Math.max(...used) > 4 ? Math.min(...used) : 1; // з якого ладу малюємо
  const X = (i) => 14 + i * 9, Y = (f) => 14 + f * 11;
  let out = "";
  for (let i = 0; i < 6; i++) out += `<path d="M${X(i)} 14V58"/>`;
  for (let f = 0; f < 5; f++) out += `<path d="M14 ${Y(f)}H59"${f === 0 && top === 1 ? ' stroke-width="3"' : ""}/>`;
  s.forEach((f, i) => {
    if (f == null) out += `<path d="M${X(i) - 2.5} 5l5 5m0-5l-5 5"/>`;
    else if (f === 0) out += `<circle cx="${X(i)}" cy="7.5" r="2.6"/>`;
    else out += `<circle class="dot" cx="${X(i)}" cy="${Y(f - top) + 5.5}" r="3.6"/>`;
  });
  if (top > 1) out += `<text x="8" y="23" text-anchor="end">${top}</text>`;
  return `<svg viewBox="-4 0 68 62" width="68" height="62" fill="none" stroke="currentColor" stroke-width="1">${out}</svg>`;
}

/** Каподастр, з яким найбільше часу звучать акорди без баре. weights: {назва: секунди}. → {capo, share} */
function bestCapo(weights) {
  const total = Object.values(weights).reduce((a, b) => a + b, 0) || 1;
  let best = { capo: 0, share: -1, score: -1 };
  for (let capo = 0; capo <= 7; capo++) {
    let ok = 0;
    for (const [name, w] of Object.entries(weights)) if (easyShape(chordName(name, -capo))) ok += w;
    const share = ok / total, score = share - capo * 0.02; // нижчий каподастр зручніший
    if (score > best.score + 1e-9) best = { capo, share, score };
  }
  return best;
}

/** Чи писати акорди бемолями для пісні з такою тональністю після зсуву. */
function songFlats(key, semi) {
  const k = transposeKey(key, semi);
  return k ? useFlats(k.tonic, k.mode) : false;
}
