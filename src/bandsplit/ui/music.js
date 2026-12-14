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

/** Чи писати акорди бемолями для пісні з такою тональністю після зсуву. */
function songFlats(key, semi) {
  const k = transposeKey(key, semi);
  return k ? useFlats(k.tonic, k.mode) : false;
}
