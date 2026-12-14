// Переклади: ключ — український текст, словники ru.json / en.json (спільні з Python).
"use strict";

const I18N = { lang: "uk", table: {} };
const LANGS = [
  ["uk", "Українська"],
  ["ru", "Русский"],
  ["en", "English"],
];

/** Переклад рядка; {name} у тексті замінюється на vars.name. */
function t(text, vars) {
  let out = I18N.table[text] || text;
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return out;
}
/** Позначка для рядків, що перекладаються пізніше через t(змінна). */
const N_ = (s) => s;

async function loadLang(lang) {
  I18N.lang = ["uk", "ru", "en"].includes(lang) ? lang : "uk";
  document.documentElement.lang = I18N.lang;
  I18N.table = {};
  if (I18N.lang !== "uk") {
    try {
      const r = await fetch(`i18n/${I18N.lang}.json`, { cache: "no-store" });
      I18N.table = await r.json();
    } catch (e) {
      console.warn("i18n", e);
    }
  }
  translateStatic();
}

/** Статичні тексти з index.html: data-t (текст), data-t-ph (placeholder), data-t-title (підказка). */
function translateStatic(root = document) {
  root.querySelectorAll("[data-t]").forEach((el) => {
    el.dataset.t0 ??= el.dataset.t;
    const target = el.querySelector(":scope > .tx") || el;
    target.textContent = t(el.dataset.t0);
  });
  root.querySelectorAll("[data-t-ph]").forEach((el) => (el.placeholder = t(el.dataset.tPh)));
  root.querySelectorAll("[data-t-title]").forEach((el) => (el.title = t(el.dataset.tTitle)));
}

// Назви нот для тональності (рахуємо з project.key.tonic/mode — тож мова змінюється і для старих пісень)
const NOTE_NAMES = {
  uk: ["До", "До♯", "Ре", "Мі♭", "Мі", "Фа", "Фа♯", "Соль", "Ля♭", "Ля", "Сі♭", "Сі"],
  ru: ["До", "До♯", "Ре", "Ми♭", "Ми", "Фа", "Фа♯", "Соль", "Ля♭", "Ля", "Си♭", "Си"],
  en: ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"],
};
function keyName(key) {
  if (!key || key.tonic == null) return key?.key_name || "";
  const names = NOTE_NAMES[I18N.lang] || NOTE_NAMES.uk;
  return `${names[key.tonic]} ${key.mode === "minor" ? t("мінор") : t("мажор")}`;
}
