"use strict";
/* Коротке знайомство з програмою: підсвічує елементи по черзі. Можна пропустити;
   повторити — у ⚙ Налаштуваннях. Кроки, елементів яких зараз немає на екрані, пропускаються. */

const TOURS = {
  home: [
    { sel: "#dropzone", title: N_("Додайте пісню"), text: N_("Перетягніть сюди файл — аудіо або навіть відео — чи натисніть «Обрати файли». Можна кілька одразу: вони стануть у чергу.") },
    { sel: ".options .card:first-child", title: N_("Як розділити"), text: N_("Усі інструменти, вокал-бас-ударні або просто голос і музика (для караоке). Якість — швидко, добре чи максимум.") },
    { sel: ".options .card:nth-child(2)", title: N_("Що ще зробити"), text: N_("Темп і тональність, ноти, таби й проєкт REAPER. Щось не ввімкнули — зробите потім однією кнопкою, без повторного розбору.") },
    { sel: ".feature-strip", title: N_("Найцікавіше — у самій пісні"), text: N_("Текст з акордами над словами, розпізнавання слів з вокалу, мінусовки в один клік. Покажу, коли відкриєте першу пісню.") },
    { sel: "#btn-settings", title: N_("Налаштування"), text: N_("Мова, масштаб, місце під бібліотеку, відеокарта чи процесор. Тут же можна ще раз подивитися це знайомство.") },
  ],
  song: [
    { sel: "#t-play", title: N_("Слухайте"), text: N_("Пробіл — старт і пауза. Клік по хвилях — перемотати.") },
    { sel: "#lanes", title: N_("Кожен інструмент окремо"), text: N_("M — вимкнути доріжку, S — лише вона (соло). Клавіші 1–9 — соло без миші.") },
    { sel: ".tgroup:has(#t-speed)", title: N_("Повільніше — без зміни тону"), text: N_("Вчіть складне місце на 50–75 %. Або впишіть свій BPM — пісня підлаштується.") },
    { sel: ".tgroup.pitch", title: N_("Тон під ваш голос чи стрій"), text: N_("По півтону вгору й униз; акорди транспонуються разом із піснею.") },
    { sel: "#t-loop", title: N_("Цикл"), text: N_("Протягніть мишею по хвилях — виділений фрагмент крутиться по колу, поки не вийде.") },
    { sel: "#t-click", title: N_("Метроном"), text: N_("Іде за справжніми долями пісні — навіть якщо музиканти трохи «гуляють» темпом.") },
    { sel: "#t-compare", title: N_("Порівняти з оригіналом"), text: N_("Клавіша O — у тому ж місці чути вихідний трек.") },
    { sel: "#sh-find", title: N_("Текст і акорди над словами"), text: N_("Знаходить текст у відкритій базі, сам підганяє його під ваш файл і ставить акорди над словами. Поточний рядок підсвічується, як у караоке."), star: true },
    { sel: "#sh-asr", title: N_("Розпізнати слова"), text: N_("Пісні немає в базі (наприклад, своя)? Слова розпізнаються прямо з доріжки вокалу, на вашому комп'ютері."), star: true },
    { sel: "#sh-links", title: N_("Точні таби від людей"), text: N_("Один клік — пошук цієї пісні на Songsterr і Ultimate Guitar."), star: true },
    { sel: "#a-export", title: N_("Мінусовки"), text: N_("Пісня без будь-якого інструмента — у MP3, WAV чи FLAC, з вашим темпом і тоном, цілком або фрагментом.") },
  ],
};

let _tourOpen = null;

function startTour(name, onDone) {
  if (_tourOpen) _tourOpen();
  const steps = (TOURS[name] || []).filter((s) => {
    const el = document.querySelector(s.sel);
    return el && el.getClientRects().length;
  });
  if (!steps.length) return;
  let i = 0;
  const root = document.createElement("div");
  root.className = "tour";
  root.innerHTML = `<div class="tour-catch"></div><div class="tour-spot"></div>
    <div class="tour-card" role="dialog" aria-live="polite">
      <div class="tour-step"></div><h3></h3><p></p>
      <footer><button class="btn sm ghost tour-skip">${esc(t("Пропустити"))}</button><span class="grow"></span>
        <button class="btn sm tour-back">${esc(t("Назад"))}</button><button class="btn sm primary tour-next"></button></footer>
    </div>`;
  document.body.appendChild(root);
  const spot = root.querySelector(".tour-spot");
  const card = root.querySelector(".tour-card");

  const place = () => {
    const el = document.querySelector(steps[i].sel);
    if (!el) return;
    const z = parseFloat(document.documentElement.style.zoom) || 1;
    const r = el.getBoundingClientRect();
    const vw = window.innerWidth / z, vh = window.innerHeight / z;
    const pad = 6;
    const box = { x: r.left / z - pad, y: r.top / z - pad, w: r.width / z + pad * 2, h: r.height / z + pad * 2 };
    // великий елемент (доріжки, зона додавання) — підсвічуємо лише видиму частину
    box.y = Math.max(4, box.y); box.h = Math.min(box.h, vh - box.y - 4);
    Object.assign(spot.style, { left: `${box.x}px`, top: `${box.y}px`, width: `${box.w}px`, height: `${box.h}px` });
    const cw = card.offsetWidth, ch = card.offsetHeight, gap = 14, m = 10;
    const clampX = (x) => Math.min(vw - cw - m, Math.max(m, x));
    const clampY = (y) => Math.min(vh - ch - m, Math.max(m, y));
    const cx = box.x + box.w / 2 - cw / 2, cy = box.y + box.h / 2 - ch / 2;
    const spots = [
      [clampX(cx), box.y + box.h + gap, box.y + box.h + gap + ch <= vh - m], // знизу
      [clampX(cx), box.y - ch - gap, box.y - ch - gap >= m], // згори
      [box.x + box.w + gap, clampY(cy), box.x + box.w + gap + cw <= vw - m], // праворуч
      [box.x - cw - gap, clampY(cy), box.x - cw - gap >= m], // ліворуч
    ];
    const [left, top] = spots.find((c) => c[2]) || [vw - cw - m * 2, vh - ch - m * 2]; // ніде не влазить — у кут
    Object.assign(card.style, { left: `${left}px`, top: `${top}px` });
  };
  const show = () => {
    const s = steps[i];
    const el = document.querySelector(s.sel);
    const r0 = el?.getBoundingClientRect();
    // високий елемент — до верху екрана (щоб картка вмістилась поруч), інакше — просто в поле зору
    if (r0 && r0.height > window.innerHeight * 0.55) el.scrollIntoView({ block: "start" });
    else if (r0 && (r0.top < 0 || r0.bottom > window.innerHeight)) el.scrollIntoView({ block: "center" });
    root.querySelector(".tour-step").textContent = `${i + 1} / ${steps.length}`;
    root.querySelector("h3").innerHTML = (s.star ? `<span class="tour-star">★</span>` : "") + esc(t(s.title));
    root.querySelector("p").textContent = t(s.text);
    root.querySelector(".tour-back").hidden = i === 0;
    root.querySelector(".tour-next").textContent = i === steps.length - 1 ? t("Зрозуміло") : t("Далі");
    card.classList.toggle("star", !!s.star);
    place();
    requestAnimationFrame(place);
  };
  const close = () => {
    root.remove();
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("resize", place);
    _tourOpen = null;
  };
  const finish = () => { close(); onDone?.(); };
  const go = (d) => { i += d; if (i >= steps.length) finish(); else { i = Math.max(0, i); show(); } };
  const onKey = (e) => {
    e.stopPropagation();
    if (e.key === "Escape") { e.preventDefault(); finish(); }
    else if (e.key === "ArrowRight" || e.key === "Enter" || e.key === " ") { e.preventDefault(); go(1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); go(-1); }
  };
  root.querySelector(".tour-skip").onclick = finish;
  root.querySelector(".tour-back").onclick = () => go(-1);
  root.querySelector(".tour-next").onclick = () => go(1);
  root.querySelector(".tour-catch").onclick = () => go(1);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("resize", place);
  _tourOpen = close;
  show();
}

/** Показати знайомство один раз (позначка — у налаштуваннях). */
function maybeTour(name) {
  if (S.settings?.tour?.[name] || _tourOpen || $("#modal-root")?.children.length) return;
  setTimeout(() => {
    if (S.settings?.tour?.[name] || _tourOpen) return;
    startTour(name, () => api("save_settings", { tour: { [name]: true } }).then((r) => { S.settings = r; }).catch(() => {}));
  }, 600);
}
