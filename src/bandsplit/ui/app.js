// Інтерфейс BandSplit: вітання/встановлення, бібліотека, черга, мікшер, оновлення, зворотний зв'язок.
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const STEMS = {
  vocals: { title: N_("Вокал"), without: N_("Без вокалу"), color: "#ff5c8a" },
  guitar: { title: N_("Гітара"), without: N_("Без гітари"), color: "#ff8a3d" },
  bass: { title: N_("Бас"), without: N_("Без баса"), color: "#3dd6a3" },
  piano: { title: N_("Клавішні"), without: N_("Без клавішних"), color: "#b48cff" },
  drums: { title: N_("Ударні"), without: N_("Без ударних"), color: "#ffc531" },
  other: { title: N_("Інше"), without: N_("Без іншого"), color: "#5aa9ff" },
  music: { title: N_("Музика (мінус)"), without: N_("Лише голос (а капела)"), color: "#4fc3d9" },
  mix: { title: N_("Трек"), color: "#8fb3ff" },
  click: { title: N_("Метроном"), color: "#9aa3b5" },
  original: { title: N_("Оригінал"), color: "#e6e8ef" },
};
// Режим поділу = скільки доріжок × якість (host: settings.split_plan)
const SPLITS = {
  "6": { title: N_("Усі інструменти"), desc: N_("Вокал, гітара, бас, клавішні, ударні, інше. Яких у пісні немає — сховаються."), stems: ["vocals", "guitar", "bass", "piano", "drums", "other"] },
  "4": { title: N_("Вокал, бас, ударні + решта"), desc: N_("Гітари, клавішні й усе інше — разом в «Інше». Зате вокал, бас і ударні найчистіші."), stems: ["vocals", "bass", "drums", "other"] },
  "2": { title: N_("Голос і музика"), desc: N_("Для караоке й мінусовок: вокал окремо, усе інше — одна доріжка."), stems: ["vocals", "music"] },
  "1": { title: N_("Без поділу"), desc: N_("Просто трек: послухати, змінити темп і тон, вирізати зайве й зберегти. Темп, тональність і акорди теж визначаться."), stems: ["mix"] },
};
const QUALITIES = {
  fast: { title: N_("Швидко"), desc: N_("Чернетка, щоб швидко послухати. Трохи більше «просочування» між доріжками.") },
  good: { title: N_("Добре"), desc: N_("Найкращі моделі — для більшості пісень.") },
  max: { title: N_("Максимум"), desc: N_("Пісня проходить двічі зі зсувом, результат усереднюється: ще трохи чистіше, але вдвічі довше. Різницю найкраще чути в щільних міксах.") },
};
const curSplit = () => (SPLITS[S.settings?.split] ? S.settings.split : "6");
const curQuality = () => (QUALITIES[S.settings?.quality] ? S.settings.quality : "good");

const qualityNote = (gpu) => " " + (gpu ? t("На відеокарті різниця в часі — лише секунди.")
  : t("Без відеокарти «Добре» працює полегшено, щоб не чекати вдвічі-вчетверо довше. «Максимум» — повна якість, але довго."));

/** Вибір «доріжки + якість» (головна й вікно «Розібрати трек»). */
function splitPickerHtml(prefix, split, quality) {
  const gpu = S.runtime?.info?.cuda && S.settings?.device !== "cpu";
  return `<div class="sub-title">${esc(t("Доріжки"))}</div>
    <div class="choice compact">${["6", "4", "2", "1"].map((id) => [id, SPLITS[id]]).map(([id, m]) => `
      <label><input type="radio" name="${prefix}-split" value="${id}" ${id === split ? "checked" : ""}><span class="radio"></span>
        <span><b><span class="split-n">${id}</span>${esc(t(m.title))}</b><small>${esc(t(m.desc))}</small></span></label>`).join("")}</div>
    <div id="${prefix}-qbox" ${split === "1" ? "hidden" : ""}><div class="sub-title">${esc(t("Якість"))}</div>
    <div class="seg q-seg" id="${prefix}-quality">${Object.entries(QUALITIES).map(([id, q]) => `<button type="button" data-q="${id}" class="${id === quality ? "on" : ""}">${esc(t(q.title))}</button>`).join("")}</div>
    <p class="note" id="${prefix}-qnote">${esc(t(QUALITIES[quality].desc))}${esc(qualityNote(gpu))}</p></div>`;
}

function bindSplitPicker(root, prefix, onChange) {
  const gpu = S.runtime?.info?.cuda && S.settings?.device !== "cpu";
  $$(`input[name="${prefix}-split"]`, root).forEach((el) => (el.onchange = () => {
    $(`#${prefix}-qbox`, root).hidden = el.value === "1";
    onChange({ split: el.value });
  }));
  $$(`#${prefix}-quality button`, root).forEach((b) => (b.onclick = () => {
    $$(`#${prefix}-quality button`, root).forEach((x) => x.classList.toggle("on", x === b));
    $(`#${prefix}-qnote`, root).textContent = t(QUALITIES[b.dataset.q].desc) + qualityNote(gpu);
    onChange({ quality: b.dataset.q });
  }));
}

/** Як розібрано пісню — для підпису в шапці. */
function splitLabel(p) {
  if (p.split?.stems === "1") return t("Без поділу");
  const sp = p.split || { stems: p.model === "htdemucs_6s" ? "6" : "4", quality: p.model === "htdemucs" ? "fast" : "good" };
  return `${t(SPLITS[sp.stems]?.title || "")} · ${t(QUALITIES[sp.quality]?.title || "")}`;
}

const stemTitle = (id, fallback) => (STEMS[id] ? t(STEMS[id].title) : fallback || id);
/** Що поки працює як чернетка: автоматичні ноти й таби часто неточні. */
const BETA_FEATURES = ["drums_midi", "melody_midi", "tabs"];
const betaBadge = () => `<span class="badge beta" title="${esc(t("Бета: розпізнається автоматично й поки часто неточно — звіряйтеся зі слухом."))}">${esc(t("бета"))}</span>`;

const DEVICES = [
  ["auto", N_("Авто"), N_("Авто: якщо є відеокарта NVIDIA — рахує на ній (у 5–20 разів швидше), інакше на процесорі.")],
  ["cuda", N_("Відеокарта"), N_("Відеокарта (NVIDIA, CUDA): найшвидше. Нейромережа поділу дуже велика — на процесорі та сама пісня йде в рази довше.")],
  ["cpu", N_("Процесор"), N_("Процесор: працює на будь-якому комп'ютері, але повільно (кілька хвилин на пісню). Корисно, якщо відеокарта зайнята або видає помилки.")],
];

const FEATURES = [
  ["analysis", N_("Темп, тональність і метроном"), N_("BPM, тональність, клік точно в такт пісні")],
  ["drums_midi", N_("Ноти ударних (MIDI)"), N_("Бочка, малий, хет — для DAW, MuseScore, Guitar Pro")],
  ["melody_midi", N_("Ноти мелодій (MIDI)"), N_("Бас, гітара, клавішні, вокал")],
  ["tabs", N_("Таби"), N_("Бас, гітара й ударні текстом (з нот)")],
  ["reaper", N_("Проєкт REAPER"), N_("Усі доріжки й MIDI вже розкладені по треках")],
];
const STAGES = {
  decode: N_("Читання файлу"), separate: N_("Поділ на інструменти"), save: N_("Збереження доріжок"),
  analysis: N_("Темп і тональність"), chords: N_("Акорди"), drums_midi: N_("Ноти ударних"), melody_midi: N_("Ноти мелодій"),
  tabs: N_("Таби"), reaper: N_("Проєкт REAPER"), finish: N_("Завершення"),
};
const INSTALL_STEPS = [N_("Інсталятор пакетів"), "Python", N_("Робоче середовище"), "PyTorch", "Demucs, librosa, basic-pitch, ffmpeg", N_("Перевірка"), N_("Моделі поділу (≈ 160 МБ)")];

const S = {
  data: null, runtime: null, settings: null, install: { running: false }, app: {}, update: {},
  library: [], queue: [], view: "home", songId: null, jobId: null,
  song: null, player: null, search: "", menu: null, bannerHidden: false,
};

// ------------------------------------------------------------------ API ---
// У вікні програми — window.pywebview.api; у режимі розробки (--serve) — HTTP-міст.
const API_BASE = location.pathname.split("/ui/")[0];
async function api(name, ...args) {
  let res;
  if (window.pywebview && window.pywebview.api) {
    res = await window.pywebview.api[name](...args);
  } else {
    const r = await fetch(`${API_BASE}/api/${name}`, { method: "POST", body: JSON.stringify(args) });
    res = await r.json();
  }
  if (res && typeof res === "object" && !Array.isArray(res) && res.error) throw new Error(res.error);
  return res;
}

// ---------------------------------------------------------------- utils ---
function toast(text, sub = "", kind = "", action = null, ms = 6000) {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.innerHTML = `${icon(kind === "err" ? "info" : kind === "ok" ? "check" : "info")}<div class="tx">${esc(text)}${sub ? `<small>${esc(sub)}</small>` : ""}</div>`;
  if (action) {
    const b = document.createElement("button");
    b.className = "btn sm";
    b.textContent = action.label;
    b.onclick = () => { action.fn(); el.remove(); };
    el.appendChild(b);
  }
  if (kind === "err") {
    const r = document.createElement("button");
    r.className = "btn ghost sm";
    r.title = t("Повідомити про проблему");
    r.innerHTML = icon("bug");
    r.onclick = () => { el.remove(); showFeedback("bug", `${text}\n${sub}`.trim()); };
    el.appendChild(r);
  }
  const x = document.createElement("button");
  x.className = "btn ghost sm";
  x.innerHTML = icon("x");
  x.onclick = () => el.remove();
  el.appendChild(x);
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), ms);
}

function modal({ title, body, wide = false, buttons = [] }) {
  const root = $("#modal-root");
  root.innerHTML = `<div class="modal-back"><div class="modal ${wide ? "wide" : ""}">
    <header><h2>${esc(title)}</h2><button class="btn ghost icon-btn" data-close>${icon("x")}</button></header>
    <div class="body"></div><footer></footer></div></div>`;
  const back = $(".modal-back", root);
  if (typeof body === "string") $(".body", root).innerHTML = body;
  else $(".body", root).appendChild(body);
  const foot = $("footer", root);
  if (!buttons.length) foot.remove();
  buttons.forEach((b) => {
    const el = document.createElement("button");
    el.className = `btn ${b.kind || ""}`;
    el.innerHTML = (b.icon ? icon(b.icon) : "") + esc(b.label);
    el.onclick = async () => { if ((await b.fn?.()) !== false) close(); };
    foot.appendChild(el);
  });
  const close = () => { root.innerHTML = ""; document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  back.addEventListener("mousedown", (e) => { if (e.target === back) close(); });
  $("[data-close]", root).onclick = close;
  return { root: $(".modal", root), close };
}

function confirmBox(title, text, okLabel, danger = false) {
  return new Promise((resolve) => {
    modal({
      title, body: `<p class="muted" style="margin:0 0 6px">${esc(text)}</p>`,
      buttons: [
        { label: t("Скасувати"), fn: () => resolve(false) },
        { label: okLabel, kind: danger ? "danger" : "primary", fn: () => resolve(true) },
      ],
    });
  });
}

const fmtDur = (s) => (s ? fmtTime(s, false) : "");
const fmtEta = (s) => (s == null ? "" : s < 60 ? t("≈ {s} с", { s }) : t("≈ {m} хв {s} с", { m: Math.floor(s / 60), s: s % 60 }));
function setRangeFill(el) {
  const p = ((el.value - el.min) / (el.max - el.min)) * 100;
  el.style.setProperty("--p", `${p}%`);
}

// -------------------------------------------------------------- sidebar ---
const _htmlCache = new Map();
/** Оновлює innerHTML лише якщо вміст змінився (інакше губляться кліки й наведення). */
function setHtml(el, html) {
  if (_htmlCache.get(el) === html) return false;
  _htmlCache.set(el, html);
  el.innerHTML = html;
  return true;
}

function renderSidebar() {
  // Черга
  const q = S.queue;
  $("#queue-box").hidden = !q.length;
  $("#btn-clear-queue").hidden = !q.some((j) => !["queued", "running"].includes(j.status));
  const queueHtml = q.map((j) => {
    const st = {
      queued: t("У черзі"), running: `${STAGES[j.stage] ? t(STAGES[j.stage]) : t("Запуск…")} · ${Math.round(j.overall)}%`,
      done: t("Готово — відкрити"), error: j.error || t("Помилка"), cancelled: t("Скасовано"),
    }[j.status];
    const cls = j.status === "error" ? "err" : j.status === "done" ? "ok" : "";
    const active = S.view === "job" && S.jobId === j.id ? "active" : "";
    return `<button class="item ${cls} ${active}" data-job="${j.id}" title="${esc(j.input)}">
      <div class="t">${esc(j.title)}</div><div class="m">${esc(st)}</div>
      ${j.status === "running" || j.status === "queued" ? `<div class="bar"><b style="width:${j.overall || 0}%"></b></div>` : ""}
    </button>`;
  }).join("");
  if (setHtml($("#queue"), queueHtml)) $$("#queue [data-job]").forEach((el) => (el.onclick = () => {
    const job = S.queue.find((j) => j.id === +el.dataset.job);
    if (job?.status === "done" && job.song_id) openSong(job.song_id);
    else showJob(job.id);
  }));

  // Бібліотека
  const term = S.search.trim().toLowerCase();
  const sort = LIB_SORTS[localStorage.getItem("bs.sort")] ? localStorage.getItem("bs.sort") : "new";
  const songs = S.library.filter((s) => !term || s.title.toLowerCase().includes(term)).sort(LIB_SORTS[sort].fn);
  $("#lib-sort").textContent = t(LIB_SORTS[sort].short) + " ▾";
  $("#lib-count").textContent = S.library.length ? S.library.length : "";
  const libHtml = songs.length
    ? songs.map((s) => `<button class="item ${S.view === "song" && S.songId === s.id ? "active" : ""}" data-song="${esc(s.id)}">
        <div class="t">${esc(s.title)}</div>
        <span class="item-more" data-more="${esc(s.id)}" title="${esc(t("Дії з піснею (або правий клік)"))}">⋯</span>
        <div class="m"><span class="dots">${s.stems.map((id) => `<i style="background:${STEMS[id]?.color || "#888"}"></i>`).join("")}</span>
        ${[fmtDur(s.duration), s.bpm ? `${Math.round(s.bpm)} BPM` : "", s.key || ""].filter(Boolean).join(" · ")}</div>
      </button>`).join("")
    : `<div class="empty-note">${S.library.length ? t("Нічого не знайдено") : t("Тут з'являться розібрані пісні")}</div>`;
  if (setHtml($("#library"), libHtml)) $$("#library [data-song]").forEach((el) => {
    el.onclick = (e) => {
      if (e.target.closest(".item-more")) { e.stopPropagation(); const r = e.target.getBoundingClientRect(); songMenu(el.dataset.song, r.right, r.bottom); return; }
      openSong(el.dataset.song);
    };
    el.oncontextmenu = (e) => { e.preventDefault(); songMenu(el.dataset.song, e.clientX, e.clientY); };
  });

  // GPU
  const info = S.runtime?.info;
  const chip = $("#gpu-chip");
  if (info) {
    // що реально рахуватиме: з налаштуванням «Процесор» — процесор, навіть якщо відеокарта є
    const gpuOn = info.cuda && S.settings?.device !== "cpu";
    setHtml(chip, `<i class="led ${gpuOn ? "on" : ""}"></i><span>${esc(gpuOn ? info.gpu_name || "GPU" : t("Процесор (CPU)"))}</span>`);
    chip.title = `${gpuOn ? t("Поділ — на відеокарті") : info.cuda ? t("Поділ — на процесорі (обрано в налаштуваннях)") : t("Поділ — на процесорі")} · torch ${info.torch}, demucs ${info.demucs}`;
  } else {
    setHtml(chip, `<i class="led"></i><span>${esc(t("Компоненти не встановлено"))}</span>`);
  }
  renderBanner();
}

// ------------------------------------------------------------- оновлення ---
function busyJobs() { return S.queue.some((j) => ["queued", "running"].includes(j.status)); }

/** Одна дія «Оновити»: завантажити → одразу встановити й перезапуститись. */
async function startUpdate() {
  if (busyJobs()) { toast(t("Зачекайте завершення обробки."), t("Оновлення почнеться, щойно черга звільниться — або натисніть ще раз пізніше."), "err"); return; }
  S.autoApply = true;
  S.bannerHidden = false;
  if (S.update?.status === "ready") return applyUpdate();
  try { S.update = await api("update_download"); } catch (e) { S.autoApply = false; toast(t("Не вдалося"), e.message, "err"); }
  renderBanner();
}

async function applyUpdate() {
  S.autoApply = false;
  if (busyJobs()) { toast(t("Зачекайте завершення обробки."), "", "err"); renderBanner(); return; }
  try {
    await api("update_apply");
    document.body.innerHTML = `<div class="restarting">${icon("refresh")}<p>${esc(t("Оновлюю й перезапускаю…"))}</p></div>`;
  } catch (e) { toast(t("Не вдалося оновити"), e.message, "err"); }
}

// ---------------------------------------------------------------- банер ---
function renderBanner() {
  const u = S.update || {};
  if (u.status === "ready" && S.autoApply) { applyUpdate(); return; }
  if (u.status === "error") S.autoApply = false;
  const el = $("#banner");
  let html = "";
  const skipped = S.settings?.skipped_version && S.settings.skipped_version === u.version;
  if (["available", "downloading", "ready", "error"].includes(u.status) && u.version && !skipped && !S.bannerHidden) {
    const notes = u.notes ? `<button class="link" id="b-notes">${esc(t("Що нового?"))}</button>` : "";
    let actions;
    if (u.status === "downloading") {
      actions = `<span class="muted">${esc(t("Завантажую оновлення…"))}</span><div class="mini-progress"><b style="width:${u.progress || 0}%"></b></div><span class="muted">${Math.round(u.progress || 0)}%</span>`;
    } else if (u.status === "ready") {
      actions = `<button class="btn sm primary" id="b-apply">${icon("refresh")}${esc(t("Оновити й перезапустити"))}</button>`;
    } else if (!u.can_apply) {
      actions = `<button class="btn sm primary" id="b-page">${icon("external")}${esc(t("Сторінка завантаження"))}</button>`;
    } else {
      actions = `<button class="btn sm primary" id="b-download">${icon("refresh")}${esc(t("Оновити зараз"))}</button>`;
    }
    const err = u.status === "error" && u.error ? `<span class="b-err">${esc(u.error)}</span>` : "";
    html = `<div class="banner">${icon("sparkle")}<div class="b-text"><b>${esc(t("Доступна нова версія {v}", { v: u.version }))}</b>
      <span class="muted">${esc(t("у вас {v}", { v: u.current }))}</span> ${notes} ${err}</div>
      <div class="b-actions">${actions}
      ${u.status !== "downloading" ? `<button class="btn sm ghost" id="b-later">${esc(t("Пізніше"))}</button>` : ""}</div></div>`;
  } else if (S.app?.frozen && !S.app.installed && S.runtime?.ready && !S.bannerHidden) {
    html = `<div class="banner calm">${icon("info")}<div class="b-text"><b>${esc(t("Програму запущено без встановлення"))}</b>
      <span class="muted">${esc(t("Встановіть, щоб з'явився ярлик на робочому столі й працювали оновлення."))}</span></div>
      <div class="b-actions"><button class="btn sm primary" id="b-install">${esc(t("Встановити"))}</button>
      <button class="btn sm ghost" id="b-later">${esc(t("Пізніше"))}</button></div></div>`;
  }
  if (!setHtml(el, html)) return;
  el.hidden = !html;
  const on = (sel, fn) => { const b = $(sel, el); if (b) b.onclick = fn; };
  on("#b-download", startUpdate);
  on("#b-apply", applyUpdate);
  on("#b-page", () => api("open_url", u.page));
  on("#b-notes", () => modal({
    title: t("Що нового у версії {v}", { v: u.version }),
    body: `<div class="notes">${esc(u.notes)}</div>`, wide: true,
    buttons: [{ label: t("Відкрити на GitHub"), fn: () => api("open_url", u.page) }, { label: t("Закрити"), kind: "primary" }],
  }));
  on("#b-later", () => { S.bannerHidden = true; renderBanner(); });
  on("#b-install", async () => {
    try { S.app = await api("install_app", true); toast(t("BandSplit встановлено"), t("Ярлик — на робочому столі й у меню «Пуск»."), "ok"); renderBanner(); }
    catch (e) { toast(t("Не вдалося встановити"), e.message, "err"); }
  });
}

// ---------------------------------------------------------------- views ---
function setView(name) {
  if (S.view === "song" && name !== "song" && S.player) {
    S.player.destroy();
    S.player = null;
  }
  S.view = name;
  closeMenu();
}

function renderMain() {
  if (!S.runtime?.ready && S.view !== "setup") setView("setup");
  const main = $("#main");
  let html;
  if (S.view === "setup") html = viewSetup();
  else if (S.view === "home") html = viewHome();
  else if (S.view === "job") html = viewJob();
  else return; // мікшер будується окремо (renderSong)
  // перемальовування (наприклад, після перемикача) не повинне кидати прокрутку на самий верх
  const scroller = main.querySelector(".view");
  const keep = scroller && scroller.dataset.v === S.view ? scroller.scrollTop : 0;
  if (!setHtml(main, html)) return;
  const nv = main.querySelector(".view");
  if (nv) { nv.dataset.v = S.view; if (keep) nv.scrollTop = keep; }
  hydrateIcons(main);
  bindMain();
  if (S.view === "home" && S.runtime?.ready) maybeTour("home");
}

function langPills() {
  return `<div class="lang-pills">${icon("globe")}${LANGS.map(([code, name]) =>
    `<button class="${I18N.lang === code ? "on" : ""}" data-lang="${code}">${name}</button>`).join("")}</div>`;
}

function viewSetup() {
  const rt = S.runtime || {};
  const gpu = rt.gpu || {};
  const st = S.install || {};
  const running = st.running;
  const step = st.step || 0;
  const pct = st.step ? (st.overall ?? ((step - 1) / (st.total || 7)) * 100) : 0;
  const reinstall = !!S.app?.installed || !!rt.info;
  const hasGpu = gpu.flavor && gpu.flavor !== "cpu";

  if (!running && !step && !st.error) {
    // ---- вітання: одна велика кнопка ----
    return `<section class="view"><div class="welcome">
      ${langPills()}
      <img class="welcome-logo" src="logo.png" alt="">
      <h1>${esc(reinstall ? t("Потрібно оновити компоненти") : t("Привіт! Це BandSplit"))}</h1>
      <p class="lead">${esc(t("Розбирає пісню на вокал, гітару, бас, клавішні й ударні. Слухайте кожен інструмент окремо, сповільнюйте, вчіть партії."))}</p>
      <ul class="welcome-points">
        <li>${icon("check")}<span>${esc(t("Натисніть одну кнопку — далі все само."))}</span></li>
        <li>${icon("check")}<span>${esc(hasGpu
          ? t("Знайдено відеокарту {gpu} — розбір пісні займатиме менше хвилини.", { gpu: gpu.name })
          : t("Відеокарти NVIDIA не знайдено — програма працюватиме на процесорі (пісня розбирається кілька хвилин)."))}</span></li>
        <li>${icon("check")}<span>${esc(t("Завантажиться {size} (один раз). Зазвичай це 5–15 хвилин.", { size: gpu.size || "" }))}</span></li>
      </ul>
      <button class="btn primary huge" id="btn-install">${icon("download")}${esc(reinstall ? t("Оновити компоненти") : t("Встановити"))}</button>
      <details class="advanced"><summary>${esc(t("Додатково"))}</summary>
        ${hasGpu ? `<label class="toggle"><input type="checkbox" id="force-cpu"><span class="sw"></span><span><b>${esc(t("Без відеокарти"))}</b><small>${esc(t("лише процесор, {size}", { size: gpu.cpu_size || "" }))}</small></span></label>` : ""}
        ${S.app?.frozen && !S.app.running_installed ? `<label class="toggle"><input type="checkbox" id="desktop-link" checked><span class="sw"></span><span><b>${esc(t("Ярлик на робочому столі"))}</b><small>${esc(S.app.install_dir || "")}</small></span></label>` : ""}
        <dl class="info-grid">
          <dt>${esc(t("Відеокарта"))}</dt><dd>${esc(gpu.name || t("немає NVIDIA"))}</dd>
          <dt>${esc(t("Прискорення"))}</dt><dd>${esc(gpu.title || "")}</dd>
          <dt>${esc(t("Потрібно місця"))}</dt><dd>${esc(gpu.disk || "")}</dd>
          <dt>${esc(t("Папка компонентів"))}</dt><dd>${esc(rt.home || "")}</dd>
        </dl>
      </details>
    </div></section>`;
  }

  // ---- процес встановлення ----
  const steps = INSTALL_STEPS.map((name, i) => {
    const n = i + 1;
    const cls = n < step || st.done ? "done" : n === step && running ? "cur" : n === step && st.error ? "fail" : "";
    const label = n === 4 ? `${name} (${gpu.title || ""})` : t(name);
    return `<li class="${cls}"><span class="st">${cls === "done" ? icon("check") : cls === "fail" ? icon("x") : ""}</span>${esc(label)}</li>`;
  }).join("");
  return `<section class="view"><div class="job-card">
    <h1>${esc(st.error ? t("Встановлення не завершилось") : t("Встановлюю BandSplit…"))}</h1>
    <p class="lead">${esc(st.error ? t("Нічого страшного — вже завантажене збережено. Виправте причину нижче й натисніть «Спробувати ще раз».") : t("Можна займатися іншими справами. Не закривайте програму й не вимикайте інтернет."))}</p>
    ${st.error ? `<div class="alert">${esc(st.error)}</div>
      <div style="display:flex;gap:10px;margin:16px 0 8px;flex-wrap:wrap">
        <button class="btn primary" id="btn-install">${icon("refresh")}${esc(t("Спробувати ще раз"))}</button>
        ${/Smart App Control/.test(st.error) ? `<button class="btn" id="btn-sac">${icon("settings")}${esc(t("Відкрити налаштування Windows"))}</button>` : ""}
        <button class="btn" id="btn-report">${icon("bug")}${esc(t("Повідомити про проблему"))}</button>
      </div>` : ""}
    ${step ? `
      <div class="progress-row"><span>${esc(st.label || "")}</span><b>${Math.round(pct)}%</b></div>
      <div class="progress ${running ? "live" : ""}"><b style="width:${pct}%"></b></div>
      <ul class="steps">${steps}</ul>` : ""}
    ${running ? `<div style="margin-top:16px"><button class="btn" id="btn-install-cancel">${esc(t("Скасувати"))}</button></div>` : ""}
    <details class="advanced" ${st.error ? "open" : ""}><summary>${esc(t("Технічні подробиці"))}</summary>
      <div class="log" id="install-log">${esc((st.lines || []).slice(-80).join("\n"))}</div></details>
  </div></section>`;
}

function viewHome() {
  const s = S.settings;
  const f = s.features;
  return `<section class="view">
    <h1>${esc(t("Розбери трек на інструменти"))}</h1>
    <p class="lead">${esc(t("Перетягніть пісню у вікно або оберіть файл — BandSplit розкладе її на окремі доріжки, визначить темп і тональність, запише ноти й підготує проєкт для REAPER. Слухайте кожен інструмент окремо прямо тут."))}</p>
    <div class="dropzone" id="dropzone">
      <div class="big-icon">${icon("upload")}</div>
      <h3>${esc(t("Перетягніть сюди аудіо або відео"))}</h3>
      <p>${esc(t("або"))}</p>
      <button class="btn primary" id="btn-pick">${esc(t("Обрати файли…"))}</button>
      <div class="stem-preview" id="stem-preview">${SPLITS[curSplit()].stems.map((id) => `<span class="stem-chip"><i style="background:${STEMS[id].color}"></i>${esc(stemTitle(id))}</span>`).join("")}</div>
      <div class="formats">MP3 · WAV · FLAC · M4A/AAC · OGG · OPUS · WMA · AIFF · MP4 · MKV · WEBM · ${esc(t("можна кілька файлів одразу"))}</div>
    </div>
    <div class="feature-strip">${[
      ["search", t("Текст і акорди над словами"), t("знаходить текст і сам ставить акорди — як караоке")],
      ["sparkle", t("Слова з вокалу"), t("для пісень, яких немає в базі, — розпізнає локально")],
      ["external", t("Точні таби від людей"), t("один клік — пошук на Songsterr і Ultimate Guitar")],
      ["download", t("Мінусовки"), t("без будь-якого інструмента, з вашим темпом і тоном")],
    ].map(([ic, title, sub]) => `<div class="fs-item">${icon(ic)}<span><b>${esc(title)}</b><small>${esc(sub)}</small></span></div>`).join("")}</div>
    <div class="options">
      <div class="card">
        <h2>${icon("sliders")} ${esc(t("Як розділяти"))}</h2>
        ${splitPickerHtml("home", curSplit(), curQuality())}
      </div>
      <div class="card">
        <h2>${icon("notes")} ${esc(t("Що ще зробити"))}</h2>
        <div class="toggles">${FEATURES.map(([key, title, desc]) => `
          <label class="toggle"><input type="checkbox" data-feature="${key}" ${f[key] ? "checked" : ""} ${key === "tabs" && !f.melody_midi && !f.drums_midi ? "disabled" : ""}>
            <span class="sw"></span><span><b>${esc(t(title))}${BETA_FEATURES.includes(key) ? betaBadge() : ""}</b><small>${esc(t(desc))}</small></span></label>`).join("")}
        </div>
      </div>
    </div>
  </section>`;
}

function viewJob() {
  const j = S.queue.find((x) => x.id === S.jobId);
  if (!j) { setView("home"); return viewHome(); }
  const stages = j.stages?.length ? j.stages : ["decode", "separate", "save", "finish"];
  const steps = stages.map((st, i) => {
    const done = j.status === "done" || (j.status === "running" && i < j.stage_index);
    const cur = j.status === "running" && i === j.stage_index;
    const pct = cur && j.pct > 0 && j.pct < 100 ? `<span class="pc">${Math.round(j.pct)}%</span>` : "";
    return `<li class="${done ? "done" : cur ? "cur" : ""}"><span class="st">${done ? icon("check") : ""}</span>${esc(STAGES[st] ? t(STAGES[st]) : st)}${pct}</li>`;
  }).join("");
  const elapsed = j.started ? Math.round((j.finished || Date.now() / 1000) - j.started) : 0;
  const statusText = {
    queued: t("Чекає в черзі"), running: j.detail || (STAGES[j.stage] ? t(STAGES[j.stage]) : t("Обробка…")),
    done: t("Готово за {t}", { t: fmtEta(elapsed).replace("≈ ", "") }), error: t("Не вдалося обробити"), cancelled: t("Скасовано"),
  }[j.status];
  return `<section class="view"><div class="job-card">
    <h1>${esc(j.title)}</h1>
    <p class="lead" style="margin-bottom:8px">${esc(j.input)}</p>
    <div class="progress-row"><span>${esc(statusText)}${j.status === "running" && j.eta ? ` · ${esc(t("залишилось {t}", { t: fmtEta(j.eta) }))}` : ""}</span><b>${Math.round(j.status === "done" ? 100 : j.overall || 0)}%</b></div>
    <div class="progress ${j.status === "queued" ? "indet" : j.status === "running" ? "live" : ""}"><b style="width:${j.status === "done" ? 100 : j.overall || 0}%"></b></div>
    <ul class="steps">${steps}</ul>
    ${j.status === "error" ? `<div class="alert">${esc(j.error)}</div>` : ""}
    <div style="display:flex;gap:10px;margin-top:22px;flex-wrap:wrap">
      ${["queued", "running"].includes(j.status) ? `<button class="btn" id="btn-cancel-job">${icon("x")}${esc(t("Скасувати"))}</button>` : ""}
      ${j.status === "done" ? `<button class="btn primary" id="btn-open-done">${icon("headphones")}${esc(t("Відкрити мікшер"))}</button>` : ""}
      ${j.status === "error" ? `<button class="btn" id="btn-report">${icon("bug")}${esc(t("Повідомити про цю помилку"))}</button>
        <button class="btn ghost" id="btn-logs">${icon("file")}${esc(t("Журнал"))}</button>` : ""}
      <button class="btn ghost" id="btn-home">${esc(t("До головної"))}</button>
    </div>
  </div></section>`;
}

function bindMain() {
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  on("#btn-install", () => install($("#force-cpu")?.checked, $("#desktop-link") ? $("#desktop-link").checked : true));
  on("#btn-install-cancel", () => api("runtime_cancel"));
  on("#btn-sac", () => api("open_app_control"));
  on("#btn-pick", (e) => { e.stopPropagation(); pickFiles(); });
  on("#dropzone", pickFiles);
  on("#btn-cancel-job", () => api("cancel_job", S.jobId));
  on("#btn-open-done", () => { const j = S.queue.find((x) => x.id === S.jobId); openSong(j.song_id); });
  on("#btn-logs", () => api("open_logs"));
  on("#btn-home", () => { setView("home"); renderAll(); });
  on("#btn-report", () => {
    const j = S.view === "job" ? S.queue.find((x) => x.id === S.jobId) : null;
    showFeedback("bug", j ? `${j.title}${j.input.match(/\.[^.\\/]+$/)?.[0] || ""}: ${j.error}` : S.install?.error || "");
  });
  $$("[data-lang]").forEach((b) => (b.onclick = () => setLanguage(b.dataset.lang)));
  if ($('input[name="home-split"]')) bindSplitPicker(document, "home", (patch) => api("save_settings", patch).then((r) => {
    S.settings = r;
    const pv = $("#stem-preview");
    if (pv && patch.split) pv.innerHTML = SPLITS[curSplit()].stems.map((id) => `<span class="stem-chip"><i style="background:${STEMS[id].color}"></i>${esc(stemTitle(id))}</span>`).join("");
  }));
  $$("[data-feature]").forEach((el) => (el.onchange = () => {
    const features = { ...S.settings.features, [el.dataset.feature]: el.checked };
    if (["melody_midi", "drums_midi"].includes(el.dataset.feature) && !features.melody_midi && !features.drums_midi) features.tabs = false;
    saveSettings({ features });
  }));
  const log = $("#install-log");
  if (log) log.scrollTop = log.scrollHeight;
}

async function setLanguage(lang) {
  S.settings = await api("set_language", lang);
  await loadLang(S.settings.lang);
  _htmlCache.clear();
  S.runtime = await api("runtime_status"); // підписи відеокарти/розмірів — новою мовою
  if (S.view === "song" && S.song) renderSong();
  renderAll();
}

async function saveSettings(patch) {
  S.settings = await api("save_settings", patch);
  renderAll();
}

async function install(forceCpu, desktop) {
  S.install = await api("runtime_install", !!forceCpu, desktop !== false);
  renderMain();
}

async function pickFiles() {
  const files = await api("pick_files");
  if (files && files.length) queueFiles(files);
}

/** Файли додали не з головного екрана — спершу спитати, як розбирати (режим і що ще зробити). */
function queueFiles(files) {
  if (!S.runtime?.ready) { toast(t("Спершу встановіть компоненти"), "", "err"); return; }
  if (S.view === "home") { addFiles(files); return; }
  const st = S.settings;
  const choice = { split: curSplit(), quality: curQuality() };
  const feats = { ...st.features };
  const names = files.map((f) => String(f).split(/[\\/]/).pop());
  const body = document.createElement("div");
  body.className = "start-dlg";
  body.innerHTML = `<p class="muted" style="margin:0 0 12px">${esc(names.length === 1 ? names[0] : t("Файлів: {n}", { n: names.length }) + " — " + names.slice(0, 3).join(", ") + (names.length > 3 ? "…" : ""))}</p>
    ${splitPickerHtml("sd", choice.split, choice.quality)}
    <div class="sub-title">${esc(t("Що ще зробити"))}</div>
    <div class="toggles compact">${FEATURES.map(([key, title]) => `
      <label class="toggle"><input type="checkbox" data-sd-feature="${key}" ${feats[key] ? "checked" : ""}><span class="sw"></span>
        <span><b>${esc(t(title))}${BETA_FEATURES.includes(key) ? betaBadge() : ""}</b></span></label>`).join("")}</div>`;
  const { close } = modal({
    title: t("Розібрати трек"), body,
    buttons: [
      { label: t("Скасувати"), kind: "ghost" },
      { label: t("Почати"), kind: "primary", icon: "play", fn: async () => {
        S.settings = await api("save_settings", { ...choice, features: feats });
        addFiles(files);
      } },
    ],
  });
  bindSplitPicker(body, "sd", (patch) => Object.assign(choice, patch));
  const tabsBox = $('[data-sd-feature="tabs"]', body);
  const syncTabs = () => { const off = !feats.melody_midi && !feats.drums_midi; tabsBox.disabled = off; if (off) { feats.tabs = false; tabsBox.checked = false; } };
  $$("[data-sd-feature]", body).forEach((el) => (el.onchange = () => { feats[el.dataset.sdFeature] = el.checked; syncTabs(); }));
  syncTabs();
  return close;
}

async function addFiles(files) {
  if (!S.runtime?.ready) { toast(t("Спершу встановіть компоненти"), "", "err"); return; }
  const added = await api("add_files", files, null);
  if (!added.length) { toast(t("Файли не додано"), t("Перевірте, що це аудіо або відео"), "err"); return; }
  const bad = added.filter((j) => j.status === "error");
  if (bad.length) toast(t("Пропущено: {names}", { names: bad.map((j) => j.title).join(", ") }), bad[0].error, "err");
  const first = added.find((j) => j.status === "queued");
  await refreshQueue();
  if (first && S.view !== "song") showJob(first.id);
  else if (first) toast(t("Додано в обробку: {n}", { n: added.length }), t("Прогрес видно ліворуч у розділі «Обробка»"), "ok");
}

function showJob(id) {
  setView("job");
  S.jobId = id;
  renderAll();
}

async function refreshQueue() {
  S.queue = await api("poll").then((r) => r.queue || S.queue);
  renderSidebar();
}

// ---------------------------------------------------------------- song ---
async function openSong(id) {
  let data;
  try {
    data = await api("get_song", id);
  } catch (e) {
    toast(t("Не вдалося відкрити пісню"), e.message, "err");
    return;
  }
  setView("song");
  S.songId = id;
  S.song = data;
  renderSidebar();
  renderSong();
}

/** Темп у цьому місці пісні: медіана інтервалів між ~8 сусідніми долями. */
function localBpm(beats, tm) {
  if (!beats || beats.length < 9) return 0;
  let lo = 0, hi = beats.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (beats[m] < tm) lo = m; else hi = m; }
  const a = Math.max(0, lo - 4), b = Math.min(beats.length - 1, a + 8);
  const d = [];
  for (let i = Math.max(0, b - 8) + 1; i <= b; i++) d.push(beats[i] - beats[i - 1]);
  d.sort((x, y) => x - y);
  const med = d[d.length >> 1];
  return med > 0.15 ? 60 / med : 0;
}

/** Інструменти, яких у пісні, схоже, немає (модель усе одно видає доріжку — там лише просочування). */
function absentStems(p) {
  const maxLevel = Math.max(...p.stems.map((s) => s.level || 0), 1e-6);
  // старі пісні без перевірки присутності — орієнтуємося на загальну гучність
  return p.stems.filter((s) => s.present === false || (s.present == null && (s.level || 0) < maxLevel * 0.12)).map((s) => s.id);
}

function songLanes(data) {
  const p = data.project;
  const maxLevel = Math.max(...p.stems.map((s) => s.level || 0), 1e-6);
  const absent = absentStems(p);
  // «Відсутні» доріжки ховаємо з екрана, але НЕ зі звуку: разом усі доріжки = оригінал,
  // тож «мікс без змін» звучить так само гучно й повно, як оригінал. Сховані — в кінці (клавіші 1–9 не зсуваються).
  const showAll = S.showAbsent === data.id;
  const order = showAll ? p.stems : [...p.stems.filter((s) => !absent.includes(s.id)), ...p.stems.filter((s) => absent.includes(s.id))];
  const lanes = order.map((s) => ({
    id: s.id, kind: "stem", title: stemTitle(s.id, s.title), color: STEMS[s.id]?.color || s.color,
    rel: s.file, url: data.media + s.file, quiet: absent.includes(s.id) || (s.level || 0) < maxLevel * 0.15,
    hidden: !showAll && absent.includes(s.id),
  }));
  // без поділу доріжка — сам оригінал: другий раз його не вантажимо
  if (p.original && !p.stems.some((s) => s.file === p.original)) lanes.push({ id: "original", kind: "original", title: stemTitle("original"), color: STEMS.original.color, rel: p.original, url: data.media + p.original, mute: true });
  return lanes;
}

function renderSong() {
  const data = S.song;
  const p = data.project;
  const lanes = songLanes(data);
  S.metro?.destroy();
  if (S.player) S.player.destroy();
  const player = (S.player = new StemPlayer(lanes, p.duration));
  const key = p.key?.key ? `${p.key.key} · ${keyName(p.key)}` : null;

  const main = $("#main");
  _htmlCache.delete(main);
  main.innerHTML = `<section class="view song">
    <div class="song-head">
      <div style="min-width:0">
        <h1 title="${esc(p.title)}">${esc(p.title)}</h1>
        <div class="meta">
          <span>${icon("clock")}${fmtDur(p.duration)}</span>
          ${p.bpm ? `<span title="${esc(t("Середній темп пісні. Темп у кожному місці — біля таймера під час відтворення."))}">${icon("metronome")}${p.steady ? +p.bpm.toFixed(1) : `≈ ${Math.round(p.bpm)}`} BPM${p.meter && p.meter !== 4 ? ` · ${p.meter}/4` : ""}</span>` : ""}
          ${key ? `<span id="m-key" title="${esc(t("Тональність (оцінка, певність {p}%)", { p: Math.round((p.key.confidence || 0) * 100) }))}">${icon("key")}<b>${esc(key)}</b></span>` : ""}
          <span title="${esc(t("Як розібрано"))}: ${esc(splitLabel(p))}${p.split?.shifts > 1 ? ` (${esc(t("{n} проходи", { n: p.split.shifts }))})` : ""}">${icon("sliders")}${p.split?.stems === "1" ? esc(t("Без поділу")) : `${esc(t("Інструментів: {n}", { n: p.stems.length - absentStems(p).length }))} · ${esc(t(QUALITIES[(p.split || {}).quality || (p.model === "htdemucs" ? "fast" : "good")].title))}`}</span>
          <span>${icon("cpu")}${p.device === "cuda" ? "GPU" : "CPU"} · ${t("{n} с", { n: Math.round(Object.values(p.timings || {}).reduce((a, b) => a + b, 0)) })}</span>
        </div>
      </div>
      <div class="head-actions">
        <button class="btn" id="a-folder">${icon("folder")}${esc(t("Папка"))}</button>
        ${p.reaper ? `<button class="btn" id="a-reaper">${icon("daw")}REAPER</button>` : ""}
        <button class="btn primary" id="a-export">${icon("download")}${esc(t("Експорт міксу"))}</button>
        <button class="btn ghost icon-btn" id="a-more" title="${esc(t("Ще"))}">${icon("more")}</button>
      </div>
    </div>

    <div class="transport">
      <button class="play" id="t-play" title="${esc(t("Відтворення (пробіл)"))}">${icon("play")}</button>
      <div class="time" id="t-time">0:00.0 <small>/ ${fmtTime(p.duration)}</small></div>
      ${(p.beats || []).length > 8 ? `<div class="live-bpm" id="t-live-bpm" title="${esc(t("Темп у цьому місці пісні (з урахуванням вашої швидкості). Живі музиканти трохи прискорюються й сповільнюються — тут видно, як саме."))}"><span>♩</span><b id="t-live-bpm-v">–</b><small>BPM</small></div>` : ""}
      <div class="tgroup" title="${esc(t("Швидкість без зміни тону"))}">
        <label>${esc(t("Темп"))}</label>
        <input type="range" id="t-speed" min="0.4" max="1.5" step="0.01" value="1" style="width:84px" title="${esc(t("Подвійний клік — 100%"))}">
        <span class="speed-val" id="t-speed-val">100%</span>
        ${p.bpm ? `<input type="number" class="bpm-input" id="t-bpm" min="${Math.ceil(p.bpm * 0.4)}" max="${Math.floor(p.bpm * 1.5)}" step="1"
          title="${esc(t("Свій темп: впишіть BPM — пісня підлаштується (оригінал ≈ {bpm})", { bpm: Math.round(p.bpm) }))}"><span class="bpm-unit">BPM</span>` : ""}
        <button class="tbtn" data-speed="0.5">50%</button><button class="tbtn" data-speed="0.75">75%</button>
      </div>
      <div class="tgroup">
        <button class="tbtn" id="t-loop" title="${esc(t("Цикл (L). Протягніть мишею по хвилі, щоб виділити фрагмент"))}">${icon("loop")}<span id="t-loop-label">${esc(t("Цикл"))}</span></button>
        <button class="tbtn sq" id="t-trainer" title="${esc(t("Тренажер: щоразу трохи швидше"))}">${icon("sparkle")}</button>
        <button class="tbtn" id="t-loop-clear" title="${esc(t("Прибрати цикл"))}" hidden>${icon("x")}</button>
      </div>
      <div class="tgroup pitch" title="${esc(t("Зміна тону без зміни темпу, у півтонах ([ і ])"))}">
        <label>${esc(t("Тон"))}</label>
        <button class="tbtn sq" id="t-pitch-down" title="${esc(t("На півтону нижче ([)"))}">−</button>
        <span class="speed-val pitch-val" id="t-pitch-val" title="${esc(t("Клік — повернути оригінальний тон"))}">0</span>
        <button class="tbtn sq" id="t-pitch-up" title="${esc(t("На півтону вище (])"))}">+</button>
      </div>
      <div class="tgroup metro">
        <button class="tbtn" id="t-click" title="${esc(t("Метроном (K)"))}">${icon("metronome")}<span>${esc(t("Клік"))}</span><i class="beat-led"></i></button>
        <button class="tbtn sq" id="t-metro-set" title="${esc(t("Налаштування метронома"))}">${icon("settings")}</button>
      </div>
      <button class="tbtn sq" id="t-compare" title="${esc(t("Порівняти з оригіналом (O)"))}">${icon("compare")}</button>
      <div class="tgroup master-vol" title="${esc(t("Загальна гучність"))}">
        ${icon("headphones")}<label>${esc(t("Гучність"))}</label>
        <input type="range" id="t-master" min="0" max="1" step="0.01" value="1">
        <span class="speed-val" id="t-master-val">100%</span>
      </div>
    </div>

    ${(p.analysis || 1) < 2 && p.original ? `<div class="tip-bar">${icon("lightbulb")}<span>${esc(t("Цю пісню розібрано старішою версією. Темп і акорди тепер визначаються точніше — можна перерахувати, доріжки не зміняться."))}</span>
      <button class="btn sm primary" id="a-recount">${icon("refresh")}${esc(t("Перерахувати"))}</button></div>` : ""}
    <div class="edit-bar" id="edit-bar">
      <span class="eb-title">${icon("scissors")}${esc(t("Редагування"))}</span>
      <button class="ebtn" id="ed-snap" title="${esc(t("Прив'язка виділення до долей пісні. Вимкніть, щоб виділяти вільно."))}">${icon("magnet")}${esc(t("До долей"))}</button>
      <button class="ebtn" id="ed-cut" title="${esc(t("Вирізати виділене (Delete)"))}">${icon("scissors")}${esc(t("Вирізати"))}</button>
      <button class="ebtn" id="ed-crop" title="${esc(t("Залишити лише виділене, решту прибрати"))}">${icon("crop")}${esc(t("Лише виділене"))}</button>
      <button class="ebtn sq" id="ed-undo" title="${esc(t("Скасувати правку (Ctrl+Z)"))}">${icon("undo")}</button>
      <span class="eb-info" id="ed-info"></span>
      <button class="ebtn ghost" id="ed-reset" hidden>${esc(t("Скинути правки"))}</button>
    </div>
    <div class="shortcuts">
      <span><span class="kbd">${esc(t("Пробіл"))}</span> ${esc(t("старт/пауза"))}</span><span><span class="kbd">←</span><span class="kbd">→</span> ±5 ${esc(t("с"))}</span>
      <span><span class="kbd">L</span> ${esc(t("цикл"))}</span><span><span class="kbd">1</span>–<span class="kbd">9</span> ${esc(t("соло"))}</span>
      <span><span class="kbd">K</span> ${esc(t("метроном"))}</span><span><span class="kbd">O</span> ${esc(t("оригінал"))}</span><span><span class="kbd">[</span><span class="kbd">]</span> ${esc(t("тон"))}</span>
      <span><span class="kbd">+</span><span class="kbd">−</span><span class="kbd">0</span> ${esc(t("зум"))}</span><span><span class="kbd">V</span><span class="kbd">H</span> ${esc(t("виділення / рука"))}</span>
      <span><span class="kbd">Del</span> ${esc(t("вирізати"))}</span><span><span class="kbd">Ctrl</span>+<span class="kbd">Z</span> ${esc(t("скасувати"))}</span>
    </div>
    <div class="tracks-wrap" id="tracks">
      <div class="ruler-row"><div class="hint zoom-ctl">
          <button class="zbtn" id="z-out" title="${esc(t("Віддалити (−)"))}">−</button>
          <button class="zbtn" id="z-in" title="${esc(t("Наблизити (+). Або Ctrl + коліщатко над хвилями"))}">+</button>
          <button class="zbtn wide" id="z-fit" title="${esc(t("Уся пісня (0)"))}">${esc(t("Уся"))}</button>
          <span class="zsep"></span>
          <button class="zbtn ico" id="cur-sel" title="${esc(t("Виділення: протягніть, щоб виділити фрагмент (V)"))}"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4v16M20 4v16"/><path d="M8 12h8M8 12l3-3M8 12l3 3M16 12l-3-3M16 12l-3 3"/></svg></button>
          <button class="zbtn ico" id="cur-hand" title="${esc(t("Рука: тягніть, щоб рухати наближену пісню (H). Середня кнопка миші — завжди рука"))}"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 11V6a2 2 0 0 0-4 0v5"/><path d="M14 10V4a2 2 0 0 0-4 0v6"/><path d="M10 10.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/></svg></button>
        </div><div class="ruler" id="ruler"><canvas></canvas><div class="zoom-bar" id="zoom-bar" hidden><i></i></div></div></div>
      <div class="lanes" id="lanes">
        ${chordRowHtml(p)}
        ${lanes.map((l, i) => `
          <div class="lane ${l.quiet ? "quiet" : ""}" data-i="${i}" style="--c:${l.color}${l.hidden ? ";display:none" : ""}">
            <div class="ctl">
              <div class="name">${esc(l.title)}<small data-quiet="${esc(t("майже тиша"))}"></small></div>
              <div class="row">
                <button class="ms m" title="${esc(t("Вимкнути (mute)"))}">M</button>
                <button class="ms s" title="${esc(t("Соло — слухати лише цю доріжку"))}${i < 9 ? ` (${i + 1})` : ""}">S</button>
                <input type="range" min="0" max="1" step="0.01" value="${l.vol ?? 1}" title="${esc(t("Гучність"))}">
              </div>
            </div>
            <div class="wave"><canvas class="base"></canvas><div class="played"><canvas class="full"></canvas></div></div>
          </div>`).join("")}
        <div class="overlay-area" id="overlay"><div class="loop-region" id="loop-region" hidden></div><div class="playhead" id="playhead"></div></div>
      </div>
      ${absentNote(data)}
      ${sheetCardHtml(p)}
      ${filesSection(data)}
    </div>
  </section>`;
  bindSong(player, data, lanes);
  maybeTour("song");
}

function absentNote(data) {
  const absent = absentStems(data.project);
  if (!absent.length) return "";
  const names = absent.map((id) => stemTitle(id)).join(", ");
  const shown = S.showAbsent === data.id;
  return `<div class="absent-note">${icon("info")}<span>${esc(shown
    ? t("Показано також доріжки інструментів, яких у треку, схоже, немає: {names}.", { names })
    : t("Сховано з екрана — у треку їх, схоже, немає: {names}. У міксі вони звучать, тож разом усе = оригінал.", { names }))}</span>
    <button class="btn sm ghost" id="a-absent">${esc(shown ? t("Сховати") : t("Показати"))}</button></div>`;
}

function filesSection(data) {
  const p = data.project;
  const midi = p.midi || [];
  const tabs = p.tabs || [];
  const reveal = esc(t("Показати в Провіднику"));
  const stemRows = p.stems.map((s) => `<div class="file-row"><i style="background:${STEMS[s.id]?.color}"></i>
      <div class="fn">${esc(stemTitle(s.id))}<small>${esc(s.file)}</small></div>
      <button class="btn sm ghost" data-reveal="${esc(s.file)}" title="${reveal}">${icon("folder")}</button></div>`).join("");
  return `<div class="files">
    <div class="card"><h2>${icon("music")} ${esc(t("Доріжки (WAV)"))}</h2>${stemRows}
      <p class="note">${esc(t("Перетягуйте файли прямо з Провідника у свою DAW."))}</p></div>
    ${p.split?.stems === "1" ? "" : `<div class="card"><h2>${icon("notes")} ${esc(t("Ноти (MIDI)"))}${betaBadge()}</h2>
      ${midi.length ? midi.map((m) => `<div class="file-row"><i style="background:${STEMS[m.stem]?.color}"></i>
        <div class="fn">${esc(stemTitle(m.stem))}<small>${esc(t("{n} нот", { n: m.notes }))} · ${esc(m.file)}</small></div>
        <button class="btn sm" data-open="${esc(m.file)}" title="${esc(t("Відкрити в програмі за замовчуванням (MuseScore, Guitar Pro…)"))}">${icon("external")}</button>
        <button class="btn sm ghost" data-reveal="${esc(m.file)}" title="${reveal}">${icon("folder")}</button></div>`).join("")
        : `<p class="note">${esc(t("Ноти ще не створювались."))}</p>
           <button class="btn sm primary extra-btn" data-extra="drums_midi,melody_midi">${icon("notes")}${esc(t("Створити ноти"))}</button>`}
      ${midi.length && !midi.some((m) => m.stem !== "drums") ? `<button class="btn sm extra-btn" data-extra="melody_midi">${icon("notes")}${esc(t("Додати ноти мелодій"))}</button>` : ""}
      ${midi.length ? `<p class="note">${esc(t("Автоматична чернетка. Ноти відкриваються в MuseScore (безкоштовно) як партитура."))}</p>` : ""}</div>
    <div class="card"><h2>${icon("tab")} ${esc(t("Таби"))}${betaBadge()}</h2>
      ${tabs.length ? tabs.map((tb) => `<div class="file-row"><i style="background:${STEMS[tb.stem]?.color}"></i>
        <div class="fn">${esc(stemTitle(tb.stem))}<small>${esc(tb.file)}</small></div>
        <button class="btn sm" data-tab="${esc(tb.file)}" data-title="${esc(stemTitle(tb.stem))}">${esc(t("Переглянути"))}</button></div>`).join("")
        + `<p class="note">${esc(t("Бета: таби пишуться автоматично з нот і поки часто виходять дивними. Беріть їх як підказку й перевіряйте на слух."))}</p>`
        : `<p class="note">${esc(p.stems.some((s) => s.id === "guitar") ? t("Табів ще немає — можна створити зараз, без повторного розбору.") : t("Таби для баса можна створити зараз. Гітарні — лише в режимі «Усі інструменти» (тут гітара в «Іншому»)."))}</p>
           ${p.stems.some((s) => ["bass", "guitar", "drums"].includes(s.id) && s.present !== false) ? `<button class="btn sm primary extra-btn" data-extra="tabs">${icon("tab")}${esc(t("Створити таби"))}</button>` : ""}`}
      ${tabs.length && midi.some((m) => m.stem === "drums") && !tabs.some((tb) => tb.stem === "drums") ? `<button class="btn sm extra-btn" data-extra="tabs">${icon("tab")}${esc(t("Додати таби ударних"))}</button>` : ""}
      ${tabs.length && midi.length && (p.tabs_version || 1) < 3 ? `<div class="file-row"><div class="fn">${esc(t("Є новий, зручніший варіант табів"))}<small>${esc(t("акорди для початківців + ноти без стрибків по грифу"))}</small></div>
        <button class="btn sm primary" id="a-tabs-upd">${icon("refresh")}${esc(t("Оновити таби"))}</button></div>` : ""}</div>`}
    ${p.reaper ? `<div class="card"><h2>${icon("daw")} REAPER</h2>
      <div class="file-row"><i style="background:#8b6cff"></i><div class="fn">${esc(p.reaper)}<small>${esc(t("{n} доріжок", { n: p.stems.filter((s) => s.present !== false).length }))}${midi.length ? ` + ${midi.length} MIDI` : ""}${p.bpm ? `, ${esc(t("темп"))} ${p.bpm}` : ""}</small></div>
        <button class="btn sm" data-open="${esc(p.reaper)}">${icon("external")} ${esc(t("Відкрити"))}</button></div>
      <p class="note">${esc(t("Метроном і оригінал додані вимкненими. Щоб MIDI зазвучало, додайте на доріжку інструмент (наприклад, ReaSynth або барабанний VST)."))}</p>
      <button class="btn sm ghost extra-btn" data-extra="reaper" title="${esc(t("Перезібрати проєкт з усіма доріжками й нотами, які є зараз"))}">${icon("refresh")}${esc(t("Оновити проєкт"))}</button></div>`
    : `<div class="card"><h2>${icon("daw")} REAPER</h2>
      <p class="note">${esc(t("Проєкт ще не створювався: усі доріжки (і ноти, якщо є) по треках, темп пісні."))}</p>
      <button class="btn sm primary extra-btn" data-extra="reaper">${icon("daw")}${esc(t("Створити проєкт REAPER"))}</button></div>`}
  </div>`;
}

function bindSong(player, data, lanes) {
  const p = data.project;
  const prefs = { ...(p.prefs || {}) };
  let prefsTimer = 0;
  const savePrefs = () => { clearTimeout(prefsTimer); prefsTimer = setTimeout(() => api("save_song_prefs", data.id, prefs).then((r) => { p.prefs = r; }).catch(() => {}), 700); };
  let sheetUi = null;
  // розмір такту: що обрав користувач, інакше — визначений рушієм, а в старих піснях — за зміною акордів
  const guess = prefs.meter ? null : p.meter ? { meter: p.meter, downbeat: p.downbeat || 0 } : guessMeter(p.beats, p.chords);
  const metro = (S.metro = new Metronome(player, p.beats, {
    ...(S.settings.metronome || {}), meter: prefs.meter || guess?.meter || 4,
    downbeat: prefs.downbeat != null ? prefs.downbeat : guess?.downbeat || 0, nudge: prefs.nudge || 0,
    mode: prefs.mode === "steady" || (p.beats || []).length < 8 ? "steady" : "song", bpm: prefs.bpm || p.bpm || 120,
  }));
  $("#a-absent")?.addEventListener("click", () => {
    S.showAbsent = S.showAbsent === data.id ? null : data.id;
    renderSong();
  });
  const laneEls = $$("#lanes .lane");
  const overlay = $("#overlay");
  // ---- міні-редактор: правки не змінюють файли — діють при відтворенні й експорті ----
  const edit = (S.songEdit = { cuts: [], snap: true, ...(p.prefs?.edit || {}) });
  const editHist = [];
  const editLayer = document.createElement("div");
  editLayer.className = "edit-layer";
  overlay.prepend(editLayer);
  let editSig = "";
  function drawEdits(fx, w) {
    const sig = JSON.stringify([edit.cuts, view.a, view.b, w]);
    if (sig === editSig) return;
    editSig = sig;
    const parts = edit.cuts.filter(([a, b]) => b > view.a && a < view.b).map(([a, b]) => {
      const x0 = Math.max(0, fx(a)), x1 = Math.min(w, fx(b));
      return `<div class="cut-region" style="left:${x0}px;width:${Math.max(2, x1 - x0)}px"></div>`;
    });
    editLayer.innerHTML = parts.join("");
  }
  const playhead = $("#playhead");
  const loopEl = $("#loop-region");
  const playBtn = $("#t-play");
  const timeEl = $("#t-time");
  const ctlW = () => laneEls[0]?.querySelector(".ctl").offsetWidth || 232;

  // --- зум: видиме вікно {a, b} у секундах ---
  if (S.zoomView?.id !== data.id) S.zoomView = { id: data.id, a: 0, b: p.duration };
  const view = S.zoomView;
  const MIN_SPAN = Math.min(p.duration, 3);
  const setView = (a, span) => {
    span = Math.max(MIN_SPAN, Math.min(p.duration, span));
    a = Math.max(0, Math.min(p.duration - span, a));
    view.a = a; view.b = a + span;
    requestAnimationFrame(draw);
  };
  const zoomAt = (factor, t) => {
    const span = view.b - view.a, ns = Math.max(MIN_SPAN, Math.min(p.duration, span / factor));
    const at = t ?? (player.time() >= view.a && player.time() <= view.b ? player.time() : (view.a + view.b) / 2);
    setView(at - ((at - view.a) / span) * ns, ns);
  };

  // --- хвилі ---
  const draw = () => {
    const waveW = laneEls[0]?.querySelector(".wave").clientWidth || 0;
    overlay.style.left = ctlW() + "px";
    laneEls.forEach((el, i) => {
      const l = lanes[i];
      const peaks = data.peaks[l.id] || [];
      drawWave(el.querySelector("canvas.base"), peaks, l.color, 0.38, null, view, p.duration);
      el.querySelector(".played").style.setProperty("--full-w", waveW + "px");
      drawWave(el.querySelector("canvas.full"), peaks, l.color, 1, waveW, view, p.duration);
    });
    drawRuler($("#ruler canvas"), p.duration, p.beats, metro.o.meter, metro.o.downbeat, view);
    const zb = $("#zoom-bar"), zoomed = view.b - view.a < p.duration - 0.01;
    zb.hidden = !zoomed;
    if (zoomed) {
      const th = $("i", zb);
      th.style.left = (view.a / p.duration) * 100 + "%";
      th.style.width = Math.max(1.5, ((view.b - view.a) / p.duration) * 100) + "%";
    }
    $("#z-fit").classList.toggle("on", zoomed);
    sheetUi?.drawLane();
    update(player.time());
  };
  const ro = new ResizeObserver(() => requestAnimationFrame(draw));
  ro.observe($("#lanes"));

  // --- стан доріжок ---
  const syncLanes = () => {
    laneEls.forEach((el, i) => {
      const l = player.lanes[i];
      el.classList.toggle("off", !player.audible(l));
      el.querySelector(".ms.m").classList.toggle("on", l.mute);
      el.querySelector(".ms.s").classList.toggle("on", l.solo);
    });
    $("#t-compare").classList.toggle("on", player.compare);
    $("#t-click").classList.toggle("on", metro.o.on);
    player.applyVolumes();
  };
  laneEls.forEach((el, i) => {
    const l = player.lanes[i];
    el.querySelector(".ms.m").onclick = () => { l.mute = !l.mute; syncLanes(); };
    el.querySelector(".ms.s").onclick = (e) => {
      if (!e.ctrlKey && !l.solo) player.lanes.forEach((x) => { if (x !== l) x.solo = false; }); // Ctrl — кілька соло
      l.solo = !l.solo;
      syncLanes();
    };
    const vol = el.querySelector('input[type="range"]');
    setRangeFill(vol);
    vol.oninput = () => { l.vol = +vol.value; setRangeFill(vol); player.applyVolumes(); };
    vol.ondblclick = () => { vol.value = 1; vol.oninput(); };
  });
  syncLanes();

  const liveBpmEl = $("#t-live-bpm-v");
  // --- відтворення й час ---
  const x2t = (clientX, rect) => view.a + Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)) * (view.b - view.a);
  const update = (tm) => {
    // під час відтворення вікно зуму «перегортається» слідом за курсором
    const span = view.b - view.a;
    if (player.playing && span < p.duration - 0.01 && (tm > view.b || tm < view.a)) {
      setView(tm - span * 0.05, span);
      return;
    }
    sheetUi?.update(tm);
    const w = overlay.clientWidth;
    const fx = (t) => ((t - view.a) / span) * w;
    playhead.style.left = fx(tm) + "px";
    playhead.hidden = tm < view.a || tm > view.b;
    timeEl.innerHTML = `${fmtTime(tm)} <small>/ ${fmtTime(p.duration)}</small>`;
    if (liveBpmEl) {
      const v = localBpm(p.beats, tm);
      const txt = v ? String(Math.round(v * player.rate)) : "–";
      if (liveBpmEl.textContent !== txt) liveBpmEl.textContent = txt;
    }
    const frac = Math.max(0, Math.min(1, (tm - view.a) / span)) * 100;
    laneEls.forEach((el) => (el.querySelector(".played").style.width = frac + "%"));
    // лише коли стан змінився: якщо міняти іконку щокадру, клік «губиться» (натиснули на стару, відпустили на нову)
    const want = player.playing ? "pause" : "play";
    if (playBtn.dataset.st !== want) { playBtn.dataset.st = want; playBtn.innerHTML = icon(want); }
    drawEdits(fx, w);
    const L = player.loop;
    const vis = L.b > L.a && L.b > view.a && L.a < view.b;
    loopEl.hidden = !vis;
    if (vis) {
      const x0 = Math.max(0, fx(L.a)), x1 = Math.min(w, fx(L.b));
      loopEl.style.left = x0 + "px";
      loopEl.style.width = x1 - x0 + "px";
      loopEl.classList.toggle("off", !L.on);
    }
  };
  player.on(update);
  playBtn.onclick = () => player.toggle();

  const editUi = () => {
    const has = player.loop.b > player.loop.a;
    $("#ed-snap").classList.toggle("on", !!edit.snap);
    $("#ed-snap").disabled = (p.beats || []).length < 8;
    $("#ed-cut").disabled = !has;
    $("#ed-crop").disabled = !has;
    $("#ed-undo").disabled = !editHist.length;
    const removed = edit.cuts.reduce((acc, [a, b]) => acc + (b - a), 0);
    const any = edit.cuts.length;
    $("#ed-info").textContent = any ? t("Вирізано {n} · лишилось {len}", { n: fmtTime(removed, false), len: fmtTime(p.duration - removed, false) }) : t("Виділіть фрагмент на хвилях");
    $("#ed-reset").hidden = !any;
  };
  const saveEdit = (push = true) => {
    if (push) editHist.push(JSON.stringify(prefs.edit || { cuts: [], snap: edit.snap }));
    if (editHist.length > 50) editHist.shift();
    prefs.edit = { cuts: edit.cuts, snap: edit.snap };
    savePrefs();
    player.setEdit(edit);
    editUi();
    update(player.time());
  };
  const addCut = (a, b) => {
    a = Math.max(0, a); b = Math.min(p.duration, b);
    if (b - a < 0.05) return;
    const all = [...edit.cuts, [a, b]].sort((x, y) => x[0] - y[0]);
    const merged = [];
    for (const c of all) { if (merged.length && c[0] <= merged.at(-1)[1]) merged.at(-1)[1] = Math.max(merged.at(-1)[1], c[1]); else merged.push([...c]); }
    edit.cuts = merged.map(([x, y]) => [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000]);
  };
  const cutSel = () => {
    const L = player.loop;
    if (!(L.b > L.a)) return;
    const before = JSON.stringify(prefs.edit || edit);
    addCut(L.a, L.b);
    player.setLoop(0, 0);
    editHist.push(before);
    saveEdit(false);
    updateLoopUi();
    toast(t("Вирізано"), t("Ctrl+Z — повернути"), "", null, 2500);
  };
  const cropSel = () => {
    const L = player.loop;
    if (!(L.b > L.a)) return;
    const before = JSON.stringify(prefs.edit || edit);
    addCut(0, L.a);
    addCut(L.b, p.duration);
    player.setLoop(0, 0);
    editHist.push(before);
    saveEdit(false);
    updateLoopUi();
    player.seek(L.a);
  };
  const undoEdit = () => {
    const prev = editHist.pop();
    if (!prev) return;
    Object.assign(edit, { cuts: [] }, JSON.parse(prev));
    saveEdit(false);
  };
  $("#ed-snap").onclick = () => { edit.snap = !edit.snap; saveEdit(false); };
  $("#ed-cut").onclick = cutSel;
  $("#ed-crop").onclick = cropSel;
  $("#ed-undo").onclick = undoEdit;
  $("#ed-reset").onclick = async () => {
    if (!(await confirmBox(t("Скинути правки?"), t("Усі вирізані шматки повернуться."), t("Скинути")))) return;
    editHist.push(JSON.stringify(prefs.edit || edit));
    Object.assign(edit, { cuts: [] });
    saveEdit(false);
  };
  player.setEdit(edit);
  player.on(() => { const has = player.loop.b > player.loop.a; if ($("#ed-cut").disabled === has) editUi(); });
  editUi();
  // клік по доріжці акордів — перемотати
  $("#chord-lane").onmousedown = (e) => { e.preventDefault(); startDrag(e, $("#chord-lane").getBoundingClientRect()); };

  // режим курсора: «виділення» (протягування — цикл) або «рука» (протягування — рух наближеної пісні)
  let cursorMode = localStorage.getItem("bs.cursor") === "hand" ? "hand" : "select";
  const setCursor = (m) => {
    cursorMode = m;
    localStorage.setItem("bs.cursor", m);
    $("#cur-sel").classList.toggle("on", m === "select");
    $("#cur-hand").classList.toggle("on", m === "hand");
    $("#tracks").classList.toggle("hand", m === "hand");
  };
  setCursor(cursorMode);
  $("#cur-sel").onclick = () => setCursor("select");
  $("#cur-hand").onclick = () => setCursor("hand");

  // рука: тягнути — рухати вікно зуму; клік без руху — перемотати
  const startPan = (e, rect) => {
    const a0 = view.a, span = view.b - view.a;
    let moved = false;
    $("#tracks").classList.add("grabbing");
    const move = (ev) => {
      if (Math.abs(ev.clientX - e.clientX) > 4) moved = true;
      if (moved && span < p.duration - 0.01) setView(a0 - ((ev.clientX - e.clientX) / rect.width) * span, span);
    };
    const up = (ev) => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      $("#tracks").classList.remove("grabbing");
      if (!moved && ev.button === 0) player.seek(x2t(e.clientX, rect));
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };

  // клік — перемотати, протягування — виділити цикл (або рух, якщо обрано руку / середня кнопка)
  const snapT = (tm) => {
    if (!edit.snap || (p.beats || []).length < 8) return tm;
    let best = tm, d = Infinity;
    for (const b of p.beats) { const x = Math.abs(b - tm); if (x < d) { d = x; best = b; } else if (b > tm) break; }
    if (Math.abs(tm) < d) best = 0;
    if (Math.abs(p.duration - tm) < Math.min(d, Math.abs(best - tm))) best = p.duration;
    return best;
  };
  const startDrag = (e, rect) => {
    if (e.button === 1 || cursorMode === "hand") return startPan(e, rect);
    const tc = x2t(e.clientX, rect);
    const t0 = snapT(tc);
    let moved = false;
    const move = (ev) => {
      if (Math.abs(ev.clientX - e.clientX) > 4) moved = true;
      if (moved) {
        const t1 = snapT(x2t(ev.clientX, rect));
        player.loop = { on: true, a: Math.min(t0, t1), b: Math.max(t0, t1) };
        update(player.time());
      }
    };
    const up = (ev) => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      if (moved) {
        const t1 = snapT(x2t(ev.clientX, rect));
        player.setLoop(Math.min(t0, t1), Math.max(t0, t1));
        if (!player.playing) player.seek(player.loop.a);
      } else {
        player.seek(tc);
      }
      updateLoopUi();
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
  laneEls.forEach((el) => {
    const wave = el.querySelector(".wave");
    wave.onmousedown = (e) => { if (e.button === 0 || e.button === 1) { e.preventDefault(); startDrag(e, wave.getBoundingClientRect()); } };
  });
  $("#ruler").onmousedown = (e) => {
    e.preventDefault();
    if (e.target.closest("#zoom-bar")) return;
    startDrag(e, $("#ruler").getBoundingClientRect());
  };

  // зум: кнопки, Ctrl + коліщатко (навколо курсора), Shift + коліщатко / тачпад убік — прокрутка
  $("#z-in").onclick = () => zoomAt(2);
  $("#z-out").onclick = () => zoomAt(0.5);
  $("#z-fit").onclick = () => setView(0, p.duration);
  const onWheel = (e) => {
    const rect = $("#ruler").getBoundingClientRect();
    if (e.clientX < rect.left) return; // над панеллю керування доріжками — звичайна прокрутка
    if (e.ctrlKey) {
      e.preventDefault();
      zoomAt(Math.pow(1.0018, -e.deltaY), x2t(e.clientX, rect));
    } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      if (view.b - view.a >= p.duration - 0.01) return;
      e.preventDefault();
      const d = (e.shiftKey ? e.deltaY : e.deltaX) || e.deltaY;
      setView(view.a + (d / rect.width) * (view.b - view.a), view.b - view.a);
    }
  };
  $("#lanes").addEventListener("wheel", onWheel, { passive: false });
  $("#ruler").addEventListener("wheel", onWheel, { passive: false });
  // смуга під лінійкою: перетягніть, щоб прокрутити наближену пісню
  $("#zoom-bar").onmousedown = (e) => {
    e.preventDefault();
    e.stopPropagation();
    const bar = $("#zoom-bar").getBoundingClientRect();
    const span = view.b - view.a;
    const thumb = $("#zoom-bar i").getBoundingClientRect();
    const grab = e.target.tagName === "I" ? e.clientX - thumb.left : thumb.width / 2;
    const move = (ev) => setView(((ev.clientX - grab - bar.left) / bar.width) * p.duration, span);
    move(e);
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };

  const updateLoopUi = () => {
    const L = player.loop;
    const has = L.b > L.a;
    $("#t-loop").classList.toggle("on", L.on);
    $("#t-loop-clear").hidden = !has;
    if (has) {
      const ba = barAt(L.a, p.beats, metro.o.meter, metro.o.downbeat), bb = barAt(L.b, p.beats, metro.o.meter, metro.o.downbeat);
      $("#t-loop-label").textContent = ba ? t("Такти {a}–{b}", { a: ba, b: bb }) : `${fmtTime(L.a, false)}–${fmtTime(L.b, false)}`;
    } else {
      $("#t-loop-label").textContent = t("Цикл");
    }
    update(player.time());
  };
  $("#t-loop").onclick = () => {
    const L = player.loop;
    if (L.b > L.a) player.loop.on = !L.on;
    else if (p.beats?.length > 8) {
      // без виділення — цикл на 4 такти від поточного місця
      const tm = player.time();
      const m = metro.o.meter, db = metro.o.downbeat;
      let i = p.beats.findIndex((b) => b > tm) - 1;
      i = Math.max(0, i - ((((i - db) % m) + m) % m));
      const a = p.beats[i], b = p.beats[Math.min(p.beats.length - 1, i + 4 * m)] ?? p.duration;
      player.setLoop(a, b);
    } else {
      const tm = player.time();
      player.setLoop(tm, Math.min(p.duration, tm + 10));
    }
    updateLoopUi();
  };
  $("#t-loop-clear").onclick = () => { player.loop = { on: false, a: 0, b: 0 }; updateLoopUi(); };

  // темп
  const speed = $("#t-speed");
  const bpmIn = $("#t-bpm");
  const setSpeed = (v) => {
    v = Math.max(0.4, Math.min(1.5, +v));
    speed.value = v;
    player.setRate(+v);
    $("#t-speed-val").textContent = Math.round(v * 100) + "%";
    if (bpmIn && document.activeElement !== bpmIn) bpmIn.value = Math.round(p.bpm * v);
    setRangeFill(speed);
    $$("[data-speed]").forEach((b) => b.classList.toggle("on", +b.dataset.speed === +v));
    $("#t-speed-val").classList.toggle("muted", +v === 1);
  };
  speed.oninput = () => setSpeed(+speed.value);
  speed.ondblclick = () => setSpeed(1);
  $$("[data-speed]").forEach((b) => (b.onclick = () => setSpeed(+b.dataset.speed)));
  if (bpmIn) {
    // свій BPM: швидкість = вписаний темп / темп пісні
    const applyBpm = () => { const v = +bpmIn.value; if (v > 0) setSpeed(v / p.bpm); bpmIn.value = Math.round(p.bpm * +speed.value); };
    bpmIn.onchange = applyBpm;
    bpmIn.onkeydown = (e) => { if (e.key === "Enter" || e.key === "Escape") { applyBpm(); bpmIn.blur(); } e.stopPropagation(); };
    bpmIn.onwheel = (e) => { e.preventDefault(); bpmIn.value = +bpmIn.value + (e.deltaY < 0 ? 1 : -1); applyBpm(); };
    bpmIn.onfocus = () => bpmIn.select();
  }
  setSpeed(1);

  // тренажер: цикл щоразу трохи швидше — від повільного до потрібного темпу
  const trainer = (S.trainer = { from: 60, to: 100, step: 5, every: 2, ...(S.trainer || {}), on: false, count: 0 });
  const trainerUi = () => $("#t-trainer").classList.toggle("on", trainer.on);
  player.onLoop = () => {
    if (!trainer.on || ++trainer.count % trainer.every) return;
    const next = Math.min(trainer.to, Math.round(+speed.value * 100) + trainer.step);
    setSpeed(next / 100);
    if (next >= trainer.to) { trainer.on = false; trainerUi(); toast(t("Тренажер: темп {p}% досягнуто", { p: next }), "", "ok", null, 4000); }
  };
  $("#t-trainer").onclick = (e) => {
    e.stopPropagation();
    if (trainer.on) { trainer.on = false; trainerUi(); return; }
    openMenu($("#t-trainer"), (menu) => {
      menu.classList.add("metro-menu");
      const num = (k, label, min, max, st, unit) => `<div class="row"><label>${esc(label)}</label><input type="number" data-n="${k}" min="${min}" max="${max}" step="${st}" value="${trainer[k]}"> ${esc(unit)}</div>`;
      menu.innerHTML = `<div class="sub">${esc(t("Тренажер складного місця"))}</div>
        <p class="hint">${esc(t("Виділіть фрагмент мишею на хвилі. Він гратиме по колу й сам поступово пришвидшуватиметься."))}</p>
        ${num("from", t("Почати з"), 40, 150, 5, "%")}${num("to", t("Дійти до"), 40, 150, 5, "%")}
        ${num("step", t("Додавати"), 1, 25, 1, "%")}${num("every", t("Кожні"), 1, 16, 1, t("повт."))}
        <div class="row"><button class="btn primary sm" id="tr-go">${icon("play")}${esc(t("Почати"))}</button></div>`;
      $$("[data-n]", menu).forEach((i) => (i.onchange = () => { trainer[i.dataset.n] = Math.max(+i.min, Math.min(+i.max, Math.round(+i.value) || +i.min)); i.value = trainer[i.dataset.n]; }));
      $("#tr-go", menu).onclick = () => {
        closeMenu();
        if (!player.loop.on) $("#t-loop").click(); // нічого не виділено — цикл на 4 такти від поточного місця
        trainer.on = true; trainer.count = 0;
        trainer.to = Math.max(trainer.to, trainer.from);
        setSpeed(trainer.from / 100);
        trainerUi();
        player.seek(player.loop.a);
        if (!player.playing) player.play();
      };
    });
  };

  const master = $("#t-master");
  setRangeFill(master);
  master.oninput = () => {
    player.masterVol = +master.value; setRangeFill(master); player.applyVolumes();
    $("#t-master-val").textContent = Math.round(master.value * 100) + "%";
  };

  // --- акорди й текст ---
  sheetUi = bindSheet(player, data, metro, prefs, savePrefs);

  // --- тон ---
  const setPitch = (v) => {
    v = Math.max(-12, Math.min(12, Math.round(v)));
    player.setPitch(v);
    prefs.pitch = v;
    $("#t-pitch-val").textContent = v > 0 ? `+${v}` : String(v);
    $("#t-pitch-val").classList.toggle("muted", v === 0);
    $(".tgroup.pitch").classList.toggle("on", v !== 0);
    const nk = transposeKey(p.key, v);
    $("#t-pitch-val").title = v && nk?.key ? `${t("Зараз")}: ${nk.key} · ${t("клік — повернути оригінальний тон")}` : t("Клік — повернути оригінальний тон");
    const mk = $("#m-key b");
    if (mk && p.key?.key) mk.textContent = v ? `${nk.key} · ${keyName(nk)} (${t("оригінал")}: ${p.key.key})` : `${p.key.key} · ${keyName(p.key)}`;
    S.onPitch?.(v);
  };
  $("#t-pitch-down").onclick = () => { setPitch(player.semitones - 1); savePrefs(); };
  $("#t-pitch-up").onclick = () => { setPitch(player.semitones + 1); savePrefs(); };
  $("#t-pitch-val").onclick = () => { setPitch(0); savePrefs(); };
  setPitch(prefs.pitch || 0);

  // --- метроном ---
  const led = $("#t-click .beat-led");
  metro.onBeat = (level, delay) => setTimeout(() => {
    led.className = `beat-led l${level}`;
    setTimeout(() => (led.className = "beat-led"), 110);
  }, delay * 1000);
  const saveMetro = () => {
    const { on, vol, sound, accent, subdiv, countIn } = metro.o;
    S.settings.metronome = { on, vol, sound, accent, subdiv, countIn };
    api("save_metronome", S.settings.metronome).catch(() => {});
  };
  const toggleClick = () => { metro.set({ on: !metro.o.on }); saveMetro(); syncLanes(); };
  $("#t-metro-set").onclick = (e) => { e.stopPropagation(); metroMenu(metro, p, prefs, () => { savePrefs(); saveMetro(); syncLanes(); draw(); updateLoopUi(); S.onMeter?.(); }); };
  const toggleCompare = () => { player.compare = !player.compare; syncLanes(); };
  $("#t-click").onclick = toggleClick;
  $("#t-compare").onclick = toggleCompare;
  if (!player.lanes.some((l) => l.kind === "original")) $("#t-compare").hidden = true;

  // дії
  $("#a-folder").onclick = () => api("reveal", data.id, "");
  $("#a-reaper") && ($("#a-reaper").onclick = () => api("open_file", data.id, p.reaper).catch((e) => toast(t("Не вдалося відкрити REAPER"), e.message, "err")));
  $("#a-export").onclick = (e) => { e.stopPropagation(); exportMenu(player, data, lanes); };
  $("#a-more").onclick = (e) => { e.stopPropagation(); moreMenu(data); };
  $$("[data-reveal]").forEach((b) => (b.onclick = () => api("reveal", data.id, b.dataset.reveal)));
  $$("[data-open]").forEach((b) => (b.onclick = () => api("open_file", data.id, b.dataset.open).catch((e) => toast(t("Не вдалося відкрити файл"), e.message, "err"))));
  $$("[data-tab]").forEach((b) => (b.onclick = () => showTab(data, b.dataset.tab, b.dataset.title)));
  // доробити пісню без повторного поділу: ноти, таби, REAPER
  $$("[data-extra]").forEach((b) => (b.onclick = async () => {
    $$("[data-extra]").forEach((x) => (x.disabled = true));
    b.dataset.label = b.innerHTML;
    b.innerHTML = `${icon("refresh")}${esc(t("Запускаю…"))}`;
    const r = await api("make_extras", data.id, b.dataset.extra.split(",")).catch((err) => ({ error: err.message }));
    if (r.error) { toast(t("Не вдалося"), r.error, "err"); $$("[data-extra]").forEach((x) => (x.disabled = false)); b.innerHTML = b.dataset.label; }
    else S.extrasBtn = b.dataset.extra;
  }));
  $("#a-tabs-upd")?.addEventListener("click", async (e) => {
    e.currentTarget.disabled = true;
    const r = await api("sheet_make", data.id, null, null, false, null, true).catch((err) => ({ error: err.message }));
    if (r.error) toast(t("Не вдалося"), r.error, "err");
    else toast(t("Оновлюю таби…"), "", "", null, 3000);
  });

  // клавіатура
  S.songKeys = (e) => {
    if (S.view !== "song" || $("#modal-root").children.length) return;
    const typing = e.target.closest?.("textarea, select, input:not([type=range]):not([type=checkbox]):not([type=radio])");
    if (typing) return;
    if (e.target.matches?.("input[type=range]") && e.code !== "Space") return; // стрілки — повзунку
    if (e.code === "Space" && e.target.matches?.("button, input")) e.target.blur(); // щоб пробіл не «натиснув» кнопку ще раз
    const k = e.key.toLowerCase();
    if ((e.ctrlKey || e.metaKey) && e.code === "KeyZ") { e.preventDefault(); $("#ed-undo").click(); return; }
    if (e.ctrlKey || e.metaKey) return;
    if (e.code === "Space") { e.preventDefault(); player.toggle(); }
    else if (e.key === "Delete" || e.key === "Backspace") { if (!$("#ed-cut").disabled) $("#ed-cut").click(); }
    else if (e.key === "ArrowLeft") player.seek(player.time() - 5);
    else if (e.key === "ArrowRight") player.seek(player.time() + 5);
    else if (e.key === "Home") player.seek(player.loop.on ? player.loop.a : 0);
    else if (e.code === "KeyL" || k === "l") $("#t-loop").click();
    else if (e.code === "KeyK" || k === "k") toggleClick();
    else if (e.code === "KeyO" || k === "o") toggleCompare();
    else if (e.key === "+" || e.key === "=" || e.code === "NumpadAdd") zoomAt(2);
    else if (e.key === "-" || e.code === "NumpadSubtract") zoomAt(0.5);
    else if (e.key === "0" || e.code === "Numpad0") setView(0, p.duration);
    else if (e.code === "KeyH" || k === "h") setCursor("hand");
    else if (e.code === "KeyV" || k === "v") setCursor("select");
    else if (e.code === "BracketLeft") $("#t-pitch-down").click();
    else if (e.code === "BracketRight") $("#t-pitch-up").click();
    else if (/^[1-9]$/.test(e.key)) { const el = laneEls[+e.key - 1]; el?.querySelector(".ms.s").click(); }
  };
  update(0);
}

/** Панель налаштувань метронома. apply() — зберегти й перемалювати. */
function metroMenu(metro, p, prefs, apply) {
  const hasBeats = (p.beats || []).length > 8;
  const seg = (name, opts, cur) => `<div class="seg" data-k="${name}">${opts.map(([v, l]) =>
    `<button data-v="${v}" class="${String(v) === String(cur) ? "on" : ""}">${esc(l)}</button>`).join("")}</div>`;
  openMenu($("#t-metro-set"), (menu) => {
    menu.classList.add("metro-menu");
    const o = metro.o;
    const bpmShown = o.mode === "steady" ? o.bpm : Math.round(60 / metro.period(S.player?.time() || 0) * 10) / 10;
    menu.innerHTML = `
      <div class="sub">${esc(t("Звук"))}</div>
      <div class="row">${seg("sound", Object.entries(METRO_SOUNDS).map(([k, v]) => [k, t(v)]), o.sound)}</div>
      <div class="row"><label>${esc(t("Гучність"))}</label><input type="range" id="mm-vol" min="0" max="1.5" step="0.05" value="${o.vol}"></div>
      <div class="sub">${esc(t("Ритм"))}</div>
      <div class="row"><label>${esc(t("Долей у такті"))}</label>${seg("meter", [2, 3, 4, 5, 6, 7].map((n) => [n, String(n)]), o.meter)}</div>
      <div class="row"><label>${esc(t("Дроблення"))}</label>${seg("subdiv", [[1, "♩"], [2, "♪♪"], [3, "3"], [4, "♬♬"]], o.subdiv)}</div>
      <div class="row"><label class="chk"><input type="checkbox" id="mm-accent" ${o.accent ? "checked" : ""}> ${esc(t("Акцент на першу долю такту"))}</label></div>
      <div class="row"><label>${esc(t("Відлік перед стартом"))}</label>${seg("countIn", [[0, t("немає")], [1, t("1 такт")], [2, t("2 такти")]], o.countIn)}</div>
      <div class="sub">${esc(t("Темп"))}</div>
      <div class="row">${seg("mode", [["song", t("За піснею")], ["steady", t("Рівний")]], o.mode)}</div>
      ${hasBeats ? `<div class="row"><label>${esc(t("Темп пісні"))}</label><button class="btn sm" data-scale="0.5" title="${esc(t("Програма почула темп удвічі швидшим, ніж треба"))}">÷2</button>
        <span class="mono">${Math.round(p.bpm)}</span><button class="btn sm" data-scale="2" title="${esc(t("Програма почула темп удвічі повільнішим, ніж треба"))}">×2</button></div>` : ""}
      <div class="row" id="mm-steady" ${o.mode === "steady" ? "" : "hidden"}>
        <label>BPM</label><input type="number" id="mm-bpm" min="20" max="300" step="0.5" value="${o.bpm}">
        <button class="btn sm" id="mm-tap" title="${esc(t("Натискайте в такт музиці"))}">${esc(t("Тап"))}</button>
      </div>
      <p class="hint" id="mm-mode-hint">${esc(o.mode === "song"
        ? (hasBeats ? t("Клік іде за долями, знайденими в пісні: якщо музиканти прискорюються, метроном теж (≈ {bpm} BPM тут).", { bpm: bpmShown }) : t("У цій пісні долі не визначено — лише рівний темп."))
        : t("Рівний темп від першої долі пісні — зручно перевірити, чи «пливе» гурт."))}</p>
      ${hasBeats ? `<div class="sub">${esc(t("Підгонка"))}</div>
      <div class="row"><label>${esc(t("Перша доля такту"))}</label>
        <button class="btn sm" id="mm-db-prev">‹</button><span class="mono" id="mm-db">${o.downbeat + 1}</span><button class="btn sm" id="mm-db-next">›</button>
        <span class="hint-inline">${esc(t("зсуває такти на лінійці"))}</span></div>` : ""}
      <div class="row"><label>${esc(t("Раніше / пізніше"))}</label><input type="range" id="mm-nudge" min="-150" max="150" step="5" value="${o.nudge}"><span class="mono" id="mm-nudge-v">${o.nudge > 0 ? "+" : ""}${o.nudge} ${esc(t("мс"))}</span></div>`;
    $$(".seg[data-k] button", menu).forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      const k = b.parentElement.dataset.k;
      const v = ["sound", "mode"].includes(k) ? b.dataset.v : +b.dataset.v;
      $$("button", b.parentElement).forEach((x) => x.classList.toggle("on", x === b));
      metro.set({ [k]: v });
      if (k === "meter") { prefs.meter = v; if (metro.o.downbeat >= v) { metro.set({ downbeat: 0 }); prefs.downbeat = 0; $("#mm-db") && ($("#mm-db").textContent = "1"); } }
      if (k === "mode") {
        prefs.mode = v;
        $("#mm-steady", menu).hidden = v !== "steady";
        if (v === "song" && !hasBeats) { metro.set({ mode: "steady" }); prefs.mode = "steady"; }
      }
      if (k === "sound") metro.play(metro.ctx.currentTime + 0.02, 0);
      apply();
    }));
    $$("[data-scale]", menu).forEach((b) => (b.onclick = async () => {
      closeMenu();
      const r = await api("sheet_make", S.song.id, null, null, false, null, true, false, +b.dataset.scale).catch((err) => ({ error: err.message }));
      if (r.error) toast(t("Не вдалося"), r.error, "err");
      else toast(t("Змінюю темп пісні…"), "", "", null, 3000);
    }));
    const vol = $("#mm-vol", menu);
    setRangeFill(vol);
    vol.oninput = () => { metro.set({ vol: +vol.value }); setRangeFill(vol); };
    vol.onchange = apply;
    $("#mm-accent", menu).onchange = (e) => { metro.set({ accent: e.target.checked }); apply(); };
    const bpm = $("#mm-bpm", menu);
    bpm.onchange = () => { const v = Math.max(20, Math.min(300, +bpm.value || 120)); bpm.value = v; metro.set({ bpm: v }); prefs.bpm = v; apply(); };
    const taps = [];
    $("#mm-tap", menu).onclick = (e) => {
      e.stopPropagation();
      const now = performance.now();
      if (taps.length && now - taps[taps.length - 1] > 2000) taps.length = 0;
      taps.push(now);
      if (taps.length >= 3) {
        const iv = (taps[taps.length - 1] - taps[Math.max(0, taps.length - 8)]) / (Math.min(taps.length, 8) - 1);
        bpm.value = Math.round(60000 / iv * 2) / 2;
        bpm.onchange();
      }
    };
    const db = (d) => {
      const v = (((metro.o.downbeat + d) % metro.o.meter) + metro.o.meter) % metro.o.meter;
      metro.set({ downbeat: v }); prefs.downbeat = v; $("#mm-db", menu).textContent = v + 1; apply();
    };
    $("#mm-db-prev", menu) && ($("#mm-db-prev", menu).onclick = (e) => { e.stopPropagation(); db(-1); });
    $("#mm-db-next", menu) && ($("#mm-db-next", menu).onclick = (e) => { e.stopPropagation(); db(1); });
    const nudge = $("#mm-nudge", menu);
    setRangeFill(nudge);
    nudge.oninput = () => { metro.set({ nudge: +nudge.value }); prefs.nudge = +nudge.value; setRangeFill(nudge); $("#mm-nudge-v", menu).textContent = `${nudge.value > 0 ? "+" : ""}${nudge.value} ${t("мс")}`; };
    nudge.onchange = apply;
    nudge.ondblclick = () => { nudge.value = 0; nudge.oninput(); apply(); };
  });
}

function exportMenu(player, data, lanes) {
  const p = data.project;
  const stems = lanes.filter((l) => l.kind === "stem");
  const fmt = S.settings.export_format || "mp3";
  const current = () => {
    const g = {};
    if (player.compare && p.original) return { [p.original]: 1 }; // зараз чути оригінал
    player.lanes.forEach((l) => { if (l.kind !== "original" && player.audible(l)) g[l.rel] = l.vol; });
    return g;
  };
  const without = (id) => Object.fromEntries(stems.filter((s) => s.id !== id).map((s) => [s.rel, 1]));
  const items = [
    { label: t("Як зараз чути"), hint: t("з урахуванням M/S і гучності"), gains: current, name: t("мій мікс") },
    ...(p.original ? [{ label: t("Оригінал без поділу"), hint: t("лише свій темп, тон і фрагмент"), gains: () => ({ [p.original]: 1 }), name: t("оригінал") }] : []),
    ...(stems.length > 1 ? [t("Мінуси (без однієї партії)")] : []),
    ...stems.filter((s) => !s.quiet && stems.length > 1).map((s) => {
      const label = STEMS[s.id]?.without ? t(STEMS[s.id].without) : `- ${s.title}`;
      return { label, gains: () => without(s.id), name: label.toLowerCase() };
    }),
  ];
  // фрагмент: уся пісня / виділений цикл / свої межі; темп і тон — як зараз чути
  const lp = player.loop;
  let range = lp.on ? "loop" : "all";
  const changed = Math.abs(player.rate - 1) > 1e-3 || player.semitones !== 0;
  let withFx = changed;
  const ed = S.songEdit || {};
  const hasEdit = !!ed.cuts?.length;
  let withEdit = hasEdit;
  const parseT = (s) => {
    const m = String(s).trim().replace(",", ".").match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/);
    return m ? (+(m[1] || 0)) * 60 + +m[2] : NaN;
  };
  const fxText = [Math.abs(player.rate - 1) > 1e-3 ? `${t("темп")} ${Math.round(player.rate * 100)}%` : "",
    player.semitones ? `${t("тон")} ${player.semitones > 0 ? "+" : ""}${player.semitones}` : ""].filter(Boolean).join(", ");
  openMenu($("#a-export"), (menu) => {
    menu.classList.add("export-menu");
    menu.innerHTML = `<div class="sub">${esc(t("Що зберегти"))}</div>
      <div style="padding:2px 8px 6px"><div class="seg" id="ex-range">
        <button data-r="all">${esc(t("Уся пісня"))}</button>
        <button data-r="loop" ${lp.on ? "" : `disabled title="${esc(t("Спершу виділіть цикл на хвилі"))}"`}>${esc(t("Цикл"))}</button>
        <button data-r="custom">${esc(t("Свій фрагмент"))}</button></div>
        <div class="ex-custom" id="ex-custom" hidden>
          <label>${esc(t("з"))} <input id="ex-from" class="ex-time" value="${fmtTime(lp.on ? lp.a : player.time())}"></label>
          <label>${esc(t("до"))} <input id="ex-to" class="ex-time" value="${fmtTime(lp.on ? lp.b : Math.min(p.duration, player.time() + 15))}"></label>
          <span class="muted">${esc(t("хв:сек"))}</span></div>
        ${changed ? `<label class="chk ex-fx"><input type="checkbox" id="ex-fx" checked> ${esc(t("Як зараз: {fx}", { fx: fxText }))}</label>` : ""}
        ${hasEdit ? `<label class="chk ex-fx"><input type="checkbox" id="ex-edit" checked> ${esc(t("З моїми правками (без вирізаного)"))}</label>` : ""}
      </div><hr>
      <div class="sub">${esc(t("Формат"))}</div>
      <div style="padding:2px 8px 8px"><div class="seg">${["mp3", "wav", "flac"].map((f) => `<button data-fmt="${f}" class="${f === fmt ? "on" : ""}">${f.toUpperCase()}</button>`).join("")}</div></div><hr>` +
      items.map((it, i) => typeof it === "string" ? `<div class="sub">${esc(it)}</div>` :
        `<button class="mi" data-i="${i}">${icon("download")}${esc(it.label)}${it.hint ? `<small>${esc(it.hint)}</small>` : ""}</button>`).join("");
    const syncRange = () => {
      $$("[data-r]", menu).forEach((x) => x.classList.toggle("on", x.dataset.r === range));
      $("#ex-custom", menu).hidden = range !== "custom";
    };
    $$("[data-r]", menu).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); if (!b.disabled) { range = b.dataset.r; syncRange(); } }));
    $("#ex-fx", menu)?.addEventListener("change", (e) => (withFx = e.target.checked));
    $("#ex-edit", menu)?.addEventListener("change", (e) => (withEdit = e.target.checked));
    syncRange();
    $$("[data-fmt]", menu).forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      S.settings.export_format = b.dataset.fmt;
      api("save_settings", { export_format: b.dataset.fmt });
      $$("[data-fmt]", menu).forEach((x) => x.classList.toggle("on", x === b));
    }));
    $$(".mi", menu).forEach((b) => (b.onclick = async () => {
      const it = items[+b.dataset.i];
      const opts = { rate: withFx ? player.rate : 1, semitones: withFx ? player.semitones : 0 };
      if (withEdit) opts.edit = { cuts: ed.cuts };
      if (range === "loop") Object.assign(opts, { start: lp.a, end: lp.b });
      if (range === "custom") {
        const a = parseT($("#ex-from", menu).value), z = parseT($("#ex-to", menu).value);
        if (!(a >= 0) || !(z > a + 0.2) || a >= p.duration) {
          toast(t("Перевірте межі фрагмента"), t("Наприклад: з 0:05 до 0:17"), "err");
          return;
        }
        Object.assign(opts, { start: a, end: Math.min(z, p.duration) });
      }
      closeMenu();
      const gains = it.gains();
      if (!Object.keys(gains).length) { toast(t("Немає жодної ввімкненої доріжки"), "", "err"); return; }
      const r = await api("export_mix", data.id, gains, it.name, S.settings.export_format || "mp3", opts).catch((e) => ({ error: e.message }));
      if (r.error) toast(t("Не вдалося почати експорт"), r.error, "err");
      else toast(t("Зводжу мікс…"), r.name, "", null, 3000);
    }));
  });
}

const LIB_SORTS = {
  new: { label: N_("Спочатку нові"), short: N_("нові"), fn: (a, b) => (b.created || "").localeCompare(a.created || "") },
  old: { label: N_("Спочатку старі"), short: N_("старі"), fn: (a, b) => (a.created || "").localeCompare(b.created || "") },
  name: { label: N_("За назвою"), short: N_("А–Я"), fn: (a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base", numeric: true }) },
  bpm: { label: N_("За темпом"), short: "BPM", fn: (a, b) => (a.bpm || 0) - (b.bpm || 0) },
  dur: { label: N_("За тривалістю"), short: N_("довжина"), fn: (a, b) => (a.duration || 0) - (b.duration || 0) },
};

/** Меню в довільній точці екрана (правий клік по пісні в бібліотеці). */
function floatMenu(x, y, build) {
  closeMenu();
  const menu = document.createElement("div");
  menu.className = "menu float";
  build(menu);
  document.body.appendChild(menu);
  S.menu = menu;
  menu.addEventListener("mousedown", (e) => e.stopPropagation());
  const r = menu.getBoundingClientRect();
  const z = uiZoom();
  menu.style.left = Math.max(8, Math.min(x, innerWidth - r.width - 8)) / z + "px";
  menu.style.top = Math.max(8, Math.min(y, innerHeight - r.height - 8)) / z + "px";
}

function songMenu(id, x, y) {
  const song = S.library.find((s) => s.id === id);
  if (!song) return;
  floatMenu(x, y, (menu) => {
    menu.innerHTML = `<div class="sub">${esc(song.title)}</div>
      <button class="mi" data-a="open">${icon("play")}${esc(t("Відкрити"))}</button>
      <button class="mi" data-a="rename">${icon("file")}${esc(t("Перейменувати"))}</button>
      <button class="mi" data-a="folder">${icon("folder")}${esc(t("Відкрити папку пісні"))}</button><hr>
      <button class="mi" data-a="delete" style="color:var(--err)">${icon("trash")}${esc(t("Видалити в Кошик"))}</button>`;
    $('[data-a="open"]', menu).onclick = () => { closeMenu(); openSong(id); };
    $('[data-a="folder"]', menu).onclick = () => { closeMenu(); api("reveal", id, ""); };
    $('[data-a="rename"]', menu).onclick = () => { closeMenu(); renameSong(song); };
    $('[data-a="delete"]', menu).onclick = () => { closeMenu(); deleteSong(id, song.title); };
  });
}

function renameSong(song) {
  const { root, close } = modal({
    title: t("Перейменувати пісню"),
    body: `<input class="text-input" id="rn-title" spellcheck="false" maxlength="120" value="${esc(song.title)}">
      <p class="note">${esc(t("Змінюється лише назва в бібліотеці; файли й папка лишаються на місці."))}</p>`,
    buttons: [
      { label: t("Скасувати"), kind: "ghost" },
      { label: t("Зберегти"), kind: "primary", fn: () => save() },
    ],
  });
  const inp = $("#rn-title", root);
  const save = async () => {
    try {
      S.library = await api("rename_song", song.id, inp.value);
      if (S.song?.id === song.id) { await openSong(song.id); }
      renderSidebar();
    } catch (e) { toast(t("Не вдалося перейменувати"), e.message, "err"); return false; }
  };
  inp.onkeydown = async (e) => { if (e.key === "Enter") { if ((await save()) !== false) close(); } };
  setTimeout(() => { inp.focus(); inp.select(); }, 30);
}

async function deleteSong(id, title) {
  if (!(await confirmBox(t("Видалити пісню?"), t("«{title}» разом з усіма доріжками буде переміщено в Кошик Windows (звідти можна відновити).", { title }), t("Видалити"), true))) return;
  try {
    const wasOpen = S.view === "song" && S.song?.id === id;
    if (wasOpen) { S.player?.pause(); S.player?.destroy(); S.player = null; }
    S.library = await api("delete_song", id);
    if (wasOpen) setView("home");
    renderAll();
    toast(t("Переміщено в Кошик"), title, "ok");
  } catch (e) { toast(t("Не вдалося видалити"), e.message, "err"); }
}

function moreMenu(data) {
  openMenu($("#a-more"), (menu) => {
    menu.innerHTML = `<button class="mi" data-a="folder">${icon("folder")}${esc(t("Відкрити папку пісні"))}</button>
      <button class="mi" data-a="delete" style="color:var(--err)">${icon("trash")}${esc(t("Видалити в Кошик"))}</button>`;
    $('[data-a="folder"]', menu).onclick = () => { closeMenu(); api("reveal", data.id, ""); };
    $('[data-a="delete"]', menu).onclick = () => { closeMenu(); deleteSong(data.id, data.project.title); };
  });
}

function openMenu(anchor, build) {
  closeMenu();
  const menu = document.createElement("div");
  menu.className = "menu";
  build(menu);
  anchor.parentElement.appendChild(menu);
  S.menu = menu;
  // не виходити за межі області пісні (вона обрізає все, що вилазить)
  const r = menu.getBoundingClientRect();
  const box = (anchor.closest("main") || document.body).getBoundingClientRect();
  const lo = Math.max(8, box.left + 8), hi = Math.min(innerWidth, box.right) - 8;
  if (r.left < lo) menu.style.transform = `translateX(${(lo - r.left) / uiZoom()}px)`;
  else if (r.right > hi) menu.style.transform = `translateX(${(hi - r.right) / uiZoom()}px)`;
  menu.addEventListener("mousedown", (e) => e.stopPropagation());
}
function closeMenu() { S.menu?.remove(); S.menu = null; }

async function showTab(data, rel, title) {
  try {
    const text = await api("read_text", data.id, rel);
    const body = document.createElement("div");
    body.innerHTML = `<p class="beta-note">${betaBadge()} ${esc(t("Таби створено автоматично — це чернетка, вона може бути неточною або незручною для гри."))}</p>`;
    const pre = document.createElement("pre");
    pre.className = "tabtext";
    pre.textContent = text;
    body.appendChild(pre);
    modal({
      title: t("Таби — {name}", { name: title }), body, wide: true,
      buttons: [
        { label: t("Копіювати"), fn: async () => { await navigator.clipboard.writeText(text); toast(t("Скопійовано"), "", "ok", null, 2000); return false; } },
        { label: t("Відкрити файл"), fn: () => api("open_file", data.id, rel) },
        { label: t("Закрити"), kind: "primary" },
      ],
    });
  } catch (e) { toast(t("Не вдалося відкрити таби"), e.message, "err"); }
}

// ------------------------------------------------------ зворотний зв'язок ---
function showFeedback(kind = "bug", context = "") {
  const body = document.createElement("div");
  body.innerHTML = `
    <div class="seg" id="fb-kind" style="margin-bottom:14px">
      <button data-k="bug">${icon("bug")}${esc(t("Щось не працює"))}</button>
      <button data-k="idea">${icon("lightbulb")}${esc(t("Ідея / побажання"))}</button>
    </div>
    <div class="field"><label>${esc(t("Коротко (заголовок)"))}</label><input id="fb-title" maxlength="120"></div>
    <div class="field"><label id="fb-desc-label"></label><textarea id="fb-desc" rows="6"></textarea></div>
    ${context ? `<div class="field"><label>${esc(t("Повідомлення про помилку"))}</label><div class="log small">${esc(context)}</div></div>` : ""}
    <label class="toggle" style="padding:4px 0"><input type="checkbox" id="fb-tech" checked><span class="sw"></span>
      <span><b>${esc(t("Додати технічні дані"))}</b><small>${esc(t("Версія, Windows, відеокарта й останні рядки журналу. Ім'я користувача й шляхи приховуються."))}</small></span></label>
    <p class="note">${esc(t("Звіт відкриється на GitHub — там його побачить розробник і відповість. Потрібен безкоштовний акаунт GitHub. Немає акаунта? Натисніть «Скопіювати» й надішліть текст автору в месенджер."))}</p>
    <details class="advanced"><summary>${esc(t("Що саме буде надіслано"))}</summary><div class="log small" id="fb-preview"></div></details>`;
  let k = kind;
  const setKind = (v) => {
    k = v;
    $$("#fb-kind button", body).forEach((b) => b.classList.toggle("on", b.dataset.k === v));
    $("#fb-desc-label", body).textContent = v === "bug" ? t("Що сталося? Що ви робили перед цим?") : t("Що хочеться додати чи змінити?");
  };
  $$("#fb-kind button", body).forEach((b) => (b.onclick = () => { setKind(b.dataset.k); refresh(); }));
  setKind(kind);
  const collect = () => api("bug_report", k, $("#fb-title", body).value, $("#fb-desc", body).value, $("#fb-tech", body).checked, context);
  let timer = null;
  const refresh = () => { clearTimeout(timer); timer = setTimeout(async () => { try { $("#fb-preview", body).textContent = (await collect()).body; } catch (e) { /* ignore */ } }, 250); };
  ["#fb-title", "#fb-desc"].forEach((sel) => ($(sel, body).oninput = refresh));
  $("#fb-tech", body).onchange = refresh;
  refresh();
  const need = () => {
    if (!$("#fb-desc", body).value.trim() && !context) { $("#fb-desc", body).focus(); toast(t("Опишіть, будь ласка, що сталося"), "", "err", null, 3000); return false; }
    return true;
  };
  modal({
    title: t("Повідомити про проблему"), body, wide: true,
    buttons: [
      { label: t("Скопіювати"), icon: "copy", fn: async () => {
        if (!need()) return false;
        const r = await collect();
        await navigator.clipboard.writeText(`${r.title}\n\n${r.body}`);
        toast(t("Скопійовано"), t("Тепер вставте текст у повідомлення автору."), "ok", null, 4000);
        return false;
      } },
      { label: t("Відкрити GitHub і надіслати"), kind: "primary", icon: "external", fn: async () => {
        if (!need()) return false;
        const r = await collect();
        if (r.truncated) { try { await navigator.clipboard.writeText(r.body); } catch { /* без буфера — лишається скорочений текст */ } }
        await api("open_url", r.url);
        toast(t("Відкрито в браузері"), r.truncated
          ? t("Повний текст звіту також у буфері обміну — вставте його в issue (Ctrl+V), якщо чогось бракує.")
          : t("Перевірте текст і натисніть «Submit new issue»."), "ok", null, 9000);
      } },
    ],
  });
  setTimeout(() => $("#fb-title", body)?.focus(), 50);
}

// ------------------------------------------------------------- settings ---
function fmtSize(bytes) {
  return bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} ${t("ГБ")}` : `${Math.round(bytes / 1024 ** 2)} ${t("МБ")}`;
}

/** Масштаб усього інтерфейсу: «авто» — за розміром вікна, або обраний у налаштуваннях. */
const SCALES = [0.8, 0.9, 1, 1.15, 1.3];
function autoScale() {
  // 1360×800 — розмір, під який зроблено макет; менше вікно — дрібніше, більше — трохи крупніше
  const z = Math.min(innerWidth / 1360, innerHeight / 800);
  return Math.min(1.15, Math.max(0.8, Math.round(z * 20) / 20));
}
function curScale() {
  const s = S.settings?.scale;
  return s === "auto" || s == null ? autoScale() : +s;
}
function uiZoom() { return S.zoom || 1; }
const THEMES = { studio: N_("Студія"), light: N_("Світла"), neon: N_("Неон") };
function applyTheme() {
  const th = S.settings?.theme || "studio";
  if (th === "studio") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = th;
  window.dispatchEvent(new Event("resize")); // хвилі, лінійку й акорди перемалювати новими кольорами
}
function applyScale() {
  const z = curScale();
  if (z === S.zoom) return;
  S.zoom = z;
  document.documentElement.style.zoom = z === 1 ? "" : String(z);
  document.documentElement.style.setProperty("--z", String(z));
  window.dispatchEvent(new Event("resize")); // перемалювати хвилі під новий розмір
}
let scaleTimer = 0;
window.addEventListener("resize", (e) => {
  if (!e.isTrusted || S.settings?.scale !== "auto") return;
  clearTimeout(scaleTimer);
  scaleTimer = setTimeout(applyScale, 150);
});
async function setScale(v, announce = true) {
  S.settings = await api("save_settings", { scale: v });
  applyScale();
  $$("#set-scale button").forEach((x) => x.classList.toggle("on", x.dataset.v === String(v)));
  if (announce) toast(t("Масштаб {n}%", { n: Math.round(curScale() * 100) }), v === "auto" ? t("Авто — за розміром вікна") : t("Ctrl+0 — автоматично"), "", null, 2000);
}
// Ctrl + / Ctrl − / Ctrl 0 — працює завжди, навіть якщо щось не влазить на екран
document.addEventListener("keydown", (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
  const up = e.key === "=" || e.key === "+" || e.code === "NumpadAdd";
  const down = e.key === "-" || e.code === "NumpadSubtract";
  const reset = e.key === "0" || e.code === "Numpad0";
  if (!up && !down && !reset) return;
  e.preventDefault();
  e.stopPropagation();
  if (reset) return void setScale("auto");
  const z = curScale();
  const next = up ? SCALES.find((v) => v > z + 0.001) : [...SCALES].reverse().find((v) => v < z - 0.001);
  if (next) setScale(next);
}, true);

function showSettings() {
  const s = S.settings;
  const info = S.runtime?.info;
  const u = S.update || {};
  const body = document.createElement("div");
  body.innerHTML = `
    <div class="field"><label>${esc(t("Мова"))}</label>
      <div class="seg" id="set-lang">${[["auto", t("Як у Windows")], ...LANGS].map(([v, name]) => `<button data-v="${v}" class="${(s.language || "auto") === v ? "on" : ""}">${esc(name)}</button>`).join("")}</div></div>
    <div class="field"><label>${esc(t("Папка бібліотеки (куди зберігаються розібрані пісні)"))}</label>
      <div class="path"><input id="set-lib" value="${esc(s.library_resolved)}" readonly><button class="btn" id="set-lib-pick">${esc(t("Змінити…"))}</button></div></div>
    <div class="field"><label>${esc(t("Оформлення"))}</label>
      <div class="theme-pick" id="set-theme">${Object.entries(THEMES).map(([k, name]) =>
        `<button data-v="${k}" class="${(s.theme || "studio") === k ? "on" : ""}"><i class="${k}"></i>${esc(t(name))}</button>`).join("")}</div></div>
    <div class="field"><label>${esc(t("Масштаб інтерфейсу"))}</label>
      <div class="seg" id="set-scale">${[["auto", t("Авто ({n}%)", { n: Math.round(autoScale() * 100) })], ...SCALES.map((v) => [v, `${Math.round(v * 100)}%`])].map(([v, name]) =>
        `<button data-v="${v}" class="${String(s.scale ?? "auto") === String(v) ? "on" : ""}">${esc(name)}</button>`).join("")}</div>
      <p class="note" style="margin:6px 0 0">${esc(t("Авто підбирає масштаб під розмір вікна. Клавіші: Ctrl + і Ctrl − — більше / менше, Ctrl 0 — авто."))}</p></div>
    <div class="field"><label>${esc(t("Місце під бібліотеку"))} <span class="muted" id="set-usage"></span></label>
      <div class="seg" id="set-limit">${[0, 2, 5, 10, 20, 50].map((v) => `<button data-v="${v}" class="${(s.library_limit_gb ?? 5) === v ? "on" : ""}">${esc(v ? `${v} ${t("ГБ")}` : t("Без ліміту"))}</button>`).join("")}</div>
      <p class="note">${esc(t("Коли бібліотека перевищує ліміт, пісні, які найдовше не відкривали, після обробки нової переміщуються в Кошик Windows (звідти можна відновити)."))}</p></div>
    <div class="field"><label>${esc(t("Обчислення"))}</label>
      <div class="seg" id="set-device">${DEVICES.map(([v, name, tip]) => `<button data-v="${v}" class="${s.device === v ? "on" : ""}" title="${esc(t(tip))}">${esc(t(name))}</button>`).join("")}</div>
      <p class="note" id="set-device-note">${esc(t((DEVICES.find((d) => d[0] === s.device) || DEVICES[0])[2]))}</p></div>
    <div class="card" style="padding:14px;margin-bottom:12px">
      <h2 style="font-size:14px">${icon("refresh")} ${esc(t("Оновлення"))}</h2>
      <label class="toggle" style="padding:2px 0 8px"><input type="checkbox" id="set-upd" ${s.check_updates !== false ? "checked" : ""}><span class="sw"></span>
        <span><b>${esc(t("Перевіряти оновлення автоматично"))}</b><small>${esc(t("Раз на кілька годин програма дивиться на GitHub, чи вийшла нова версія. Нічого про вас не надсилається."))}</small></span></label>
      <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
        <button class="btn sm" id="set-upd-check">${esc(t("Перевірити зараз"))}</button>
        <span class="muted" id="set-upd-status" style="font-size:12.5px">${esc(updateStatusText(u))}</span>
        <button class="btn sm primary" id="set-upd-go" ${["available", "ready"].includes(u.status) && u.can_apply ? "" : "hidden"}>${icon("refresh")}${esc(t("Оновити зараз"))}</button>
      </div>
    </div>
    <div class="card" style="padding:14px">
      <h2 style="font-size:14px">${icon("cpu")} ${esc(t("Компоненти"))}</h2>
      ${info ? `<dl class="info-grid">
        <dt>${esc(t("Прискорення"))}</dt><dd>${info.cuda ? esc(info.gpu_name) + " (CUDA)" : esc(t("Процесор"))}</dd>
        <dt>PyTorch</dt><dd>${esc(info.torch)}</dd><dt>Demucs</dt><dd>${esc(info.demucs)}</dd>
        <dt>${esc(t("Встановлено"))}</dt><dd>${esc(info.installed_at)}</dd><dt>${esc(t("Папка"))}</dt><dd>${esc(S.runtime.home)}</dd></dl>` : `<p class='muted'>${esc(t("Не встановлено"))}</p>`}
      <div style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap">
        <button class="btn sm" id="set-reinstall">${esc(t("Перевстановити компоненти"))}</button>
        <button class="btn sm ghost" id="set-logs">${esc(t("Журнал програми"))}</button>
        <button class="btn sm ghost" id="set-tour">${icon("sparkle")}${esc(t("Показати знайомство ще раз"))}</button>
        <button class="btn sm ghost" id="set-report">${icon("bug")}${esc(t("Повідомити про проблему"))}</button>
      </div>
    </div>
    <div class="field set-danger"><label>${esc(t("Видалення"))}</label>
      <p class="note" style="margin:0 0 8px">${esc(t("Програма стоїть у вашій папці користувача ({path}) — так їй не потрібні права адміністратора, а оновлення ставляться без запитань Windows.", { path: S.app?.install_dir || "AppData\\Local\\Programs\\BandSplit" }))}</p>
      <button class="btn sm danger" id="set-uninstall" ${S.app?.running_installed ? "" : `disabled title="${esc(t("Доступно у встановленій програмі"))}"`}>${icon("trash")}${esc(t("Видалити BandSplit…"))}</button>
    </div>
    <p class="muted" style="font-size:12px;margin:16px 0 0">BandSplit ${esc(S.data.version)} · ${esc(t("поділ — Demucs (Meta AI), ноти — basic-pitch (Spotify)"))} ·
      <a href="#" id="set-repo">github.com/${esc(S.data.repo)}</a></p>`;
  const m = modal({ title: t("Налаштування"), body, buttons: [{ label: t("Готово"), kind: "primary" }] });
  $$("#set-lang button", body).forEach((b) => (b.onclick = async () => { m.close(); await setLanguage(b.dataset.v); showSettings(); }));
  $("#set-lib-pick", body).onclick = async () => {
    const dir = await api("pick_library_dir");
    if (dir) { S.settings = await api("save_settings", { library_dir: dir }); $("#set-lib", body).value = S.settings.library_resolved; await reloadLibrary(); }
  };
  $$("#set-theme button", body).forEach((b) => (b.onclick = async () => {
    S.settings = await api("save_settings", { theme: b.dataset.v });
    applyTheme();
    $$("#set-theme button", body).forEach((x) => x.classList.toggle("on", x === b));
  }));
  $$("#set-scale button", body).forEach((b) => (b.onclick = async () => {
    await setScale(b.dataset.v === "auto" ? "auto" : +b.dataset.v, false);
  }));
  $$("#set-limit button", body).forEach((b) => (b.onclick = async () => {
    S.settings = await api("save_settings", { library_limit_gb: +b.dataset.v });
    $$("#set-limit button", body).forEach((x) => x.classList.toggle("on", x === b));
  }));
  api("library_usage").then((u) => { const el = $("#set-usage", body); if (el) el.textContent = `· ${t("зараз {size}, пісень: {n}", { size: fmtSize(u.total), n: u.count })}`; }).catch(() => {});
  $$("#set-device button", body).forEach((b) => (b.onclick = async () => {
    S.settings = await api("save_settings", { device: b.dataset.v });
    $$("#set-device button", body).forEach((x) => x.classList.toggle("on", x === b));
    $("#set-device-note", body).textContent = t(DEVICES.find((d) => d[0] === b.dataset.v)[2]);
    renderSidebar();
  }));
  $("#set-upd", body).onchange = async (e) => { S.settings = await api("save_settings", { check_updates: e.target.checked }); };
  $("#set-upd-check", body).onclick = async () => {
    $("#set-upd-status", body).textContent = t("Перевіряю…");
    S.update = await api("update_check").catch((e) => ({ status: "error", error: e.message }));
    S.bannerHidden = false;
    if (S.settings.skipped_version) S.settings = await api("save_settings", { skipped_version: "" });
    $("#set-upd-status", body).textContent = updateStatusText(S.update);
    $("#set-upd-go", body).hidden = !(["available", "ready"].includes(S.update.status) && S.update.can_apply);
    renderBanner();
  };
  $("#set-upd-go", body).onclick = () => { m.close(); startUpdate(); };
  $("#set-logs", body).onclick = () => api("open_logs");
  $("#set-report", body).onclick = () => { m.close(); showFeedback("bug"); };
  $("#set-uninstall", body).onclick = async () => {
    const ok = await confirmBox(t("Видалити BandSplit?"),
      t("Будуть видалені програма, ярлики й завантажені компоненти (PyTorch, моделі — кілька ГБ). Розібрані пісні залишаться в папці {path} — їх можна видалити вручну.", { path: S.settings.library_resolved || "" }),
      t("Видалити"));
    if (!ok) return;
    try {
      await api("uninstall_app");
      document.body.innerHTML = `<div class="restarting"><b>${esc(t("Видаляю BandSplit…"))}</b><span>${esc(t("Вікно зараз закриється."))}</span></div>`;
    } catch (err) { toast(t("Не вдалося"), err.message, "err"); }
  };
  $("#set-repo", body).onclick = (e) => { e.preventDefault(); api("open_url", `https://github.com/${S.data.repo}`); };
  $("#set-tour", body).onclick = async () => {
    S.settings = await api("save_settings", { tour: { home: false, song: false } });
    $("#modal-root").innerHTML = "";
    if (S.view === "song") { startTour("song", () => api("save_settings", { tour: { song: true } }).then((r) => { S.settings = r; })); }
    else { if (S.view !== "home") { setView("home"); renderAll(); } else maybeTour("home"); }
  };
  $("#set-reinstall", body).onclick = async () => {
    if (!(await confirmBox(t("Перевстановити компоненти?"), t("Поточні компоненти буде видалено й завантажено заново. Бібліотека пісень не зміниться."), t("Перевстановити")))) return;
    try {
      S.runtime = await api("runtime_remove");
      S.install = { running: false };
      setView("setup");
      renderAll();
    } catch (e) { toast(t("Не вдалося"), e.message, "err"); }
  };
}

function updateStatusText(u) {
  if (!u || !u.status || u.status === "idle") return t("Ще не перевірялось");
  if (u.status === "checking") return t("Перевіряю…");
  if (u.status === "none") return t("У вас остання версія ({v})", { v: u.current });
  if (u.status === "error") return u.error || t("Не вдалося");
  return t("Доступна нова версія {v}", { v: u.version });
}

async function reloadLibrary() {
  S.library = await api("list_library");
  renderSidebar();
}

// ---------------------------------------------------------------- poll ---
async function poll() {
  let r;
  try { r = await api("poll"); } catch (e) { return; }
  let rerenderMain = false;
  if (r.queue) { S.queue = r.queue; if (S.view === "job") rerenderMain = true; }
  if (r.library) S.library = r.library;
  if (r.install) { S.install = r.install; if (S.view === "setup") rerenderMain = true; }
  if (r.update) S.update = r.update;
  for (const ev of r.events || []) {
    if (ev.type === "dropped") queueFiles(ev.files);
    else if (ev.type === "runtime") {
      S.runtime = await api("runtime_status");
      if (S.runtime.ready && S.view === "setup") { setView("home"); toast(t("Готово! Програму встановлено"), t("Перетягніть пісню у вікно, щоб почати."), "ok", null, 9000); }
      rerenderMain = true;
    } else if (ev.type === "job_done") {
      if (S.view === "job" && S.queue.find((j) => j.id === S.jobId)?.song_id === ev.song_id) { openSong(ev.song_id); rerenderMain = false; }
      else toast(t("Готово: {title}", { title: ev.title }), t("Пісня з'явилась у бібліотеці"), "ok", { label: t("Відкрити"), fn: () => openSong(ev.song_id) });
    } else if (ev.type === "library_cleaned") {
      toast(t("Звільнено місце"), t("Бібліотека перевищила {gb} ГБ — у Кошик переміщено: {names}", { gb: ev.limit_gb, names: ev.titles.join(", ") }), "", { label: t("Налаштування"), fn: () => showSettings() }, 12000);
    } else if (ev.type === "mix_done") {
      toast(t("Мікс збережено"), ev.name, "ok", { label: t("Показати"), fn: () => api("reveal_path", ev.path) }, 9000);
    } else if (ev.type === "sheet_done") {
      if (S.view === "song" && S.song?.id === ev.song_id) {
        const tm = S.player?.time() || 0;
        await openSong(ev.song_id);
        S.player?.seek(tm);
        toast(t("Готово"), "", "ok", null, 3000);
      }
    } else if (ev.type === "extras_progress") {
      const b = S.view === "song" && S.song?.id === ev.song_id ? $(`[data-extra="${S.extrasBtn}"]`) : null;
      const what = { drums_midi: t("ноти ударних"), melody_midi: t("ноти мелодій"), tabs: t("таби"), reaper: "REAPER" }[ev.stage] || "";
      if (b) b.innerHTML = `${icon("refresh")}${esc(what)}${ev.detail ? ` · ${esc(ev.detail)}` : ""} · ${Math.round(ev.pct || 0)}%`;
    } else if (ev.type === "extras_done") {
      S.extrasBtn = null;
      if (S.view === "song" && S.song?.id === ev.song_id) {
        const tm = S.player?.time() || 0;
        await openSong(ev.song_id);
        S.player?.seek(tm);
      }
      toast(t("Готово"), ev.what.map((w) => ({ drums_midi: t("ноти ударних"), melody_midi: t("ноти мелодій"), tabs: t("таби"), reaper: "REAPER" }[w])).join(", "), "ok", null, 4000);
    } else if (ev.type === "extras_error") {
      S.extrasBtn = null;
      if (S.view === "song" && S.song?.id === ev.song_id) renderSong();
      toast(t("Не вдалося доробити"), ev.error, "err");
    } else if (ev.type === "sheet_progress") {
      sheetProgress(ev);
    } else if (ev.type === "sheet_error") {
      const pr = $("#sheet-prog");
      if (pr) pr.hidden = true;
      toast(t("Не вдалося розпізнати акорди / текст"), ev.error, "err");
    } else if (ev.type === "mix_error") {
      toast(t("Помилка експорту"), ev.error, "err");
    }
  }
  renderSidebar();
  if (rerenderMain && S.view !== "song") renderMain();
}

function renderAll() { renderSidebar(); renderMain(); }

// ------------------------------------------------------------ drag&drop ---
function setupDnD() {
  let depth = 0;
  const overlay = $("#drop-overlay");
  window.addEventListener("dragenter", (e) => { if (e.dataTransfer?.types?.includes("Files")) { depth++; overlay.hidden = false; } });
  window.addEventListener("dragleave", () => { depth = Math.max(0, depth - 1); if (!depth) overlay.hidden = true; });
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => {
    e.preventDefault();
    depth = 0;
    overlay.hidden = true;
    // У режимі --serve (без pywebview) повних шляхів немає — підказуємо
    if (!window.pywebview) toast(t("Перетягування працює лише у вікні програми"), "", "err");
  });
}

// ----------------------------------------------------------------- start ---
async function start() {
  hydrateIcons();
  setupDnD();
  $("#btn-add").onclick = () => (S.runtime?.ready ? pickFiles() : toast(t("Спершу встановіть компоненти"), "", "err"));
  // логотип — на головний екран (там видно режим поділу й функції)
  $(".brand").onclick = () => { if (S.runtime?.ready) { setView("home"); renderAll(); } };
  $("#btn-settings").onclick = showSettings;
  $("#btn-feedback").onclick = () => showFeedback("bug");
  $("#btn-clear-queue").onclick = async () => { await api("clear_finished"); await refreshQueue(); };
  $("#search").oninput = (e) => { S.search = e.target.value; renderSidebar(); };
  document.addEventListener("mousedown", () => closeMenu());
  $("#lib-clear").onclick = async () => {
    if (!S.library.length) return;
    const u = await api("library_usage").catch(() => ({ total: 0, count: S.library.length }));
    if (!(await confirmBox(t("Очистити бібліотеку?"), t("Усі пісні ({n}, {size}) буде переміщено в Кошик Windows — звідти їх можна відновити.", { n: u.count, size: fmtSize(u.total) }), t("Очистити"), true))) return;
    if (S.view === "song") { S.player?.pause(); S.player?.destroy(); S.player = null; setView("home"); }
    S.library = await api("clear_library").catch((err) => { toast(t("Не вдалося"), err.message, "err"); return S.library; });
    renderAll();
    toast(t("Бібліотеку очищено"), t("Пісні — у Кошику Windows"), "ok");
  };
  $("#lib-sort").onclick = (e) => {
    e.stopPropagation();
    const r = e.currentTarget.getBoundingClientRect();
    const cur = localStorage.getItem("bs.sort") || "new";
    floatMenu(r.left, r.bottom + 6, (menu) => {
      menu.innerHTML = `<div class="sub">${esc(t("Сортування"))}</div>` + Object.entries(LIB_SORTS).map(([k, v]) =>
        `<button class="mi ${k === cur ? "on" : ""}" data-sort="${k}">${k === cur ? icon("check") : `<span style="width:16px"></span>`}${esc(t(v.label))}</button>`).join("");
      $$("[data-sort]", menu).forEach((b) => (b.onclick = () => { localStorage.setItem("bs.sort", b.dataset.sort); closeMenu(); renderSidebar(); }));
    });
  };
  document.addEventListener("keydown", (e) => S.songKeys?.(e));

  const d = (S.data = await api("init"));
  S.runtime = d.runtime;
  S.settings = d.settings;
  applyScale();
  S.install = d.install || { running: false };
  S.library = d.library;
  S.queue = d.queue;
  S.app = d.app || {};
  S.update = d.update || {};
  await loadLang(S.settings.lang);
  applyTheme();
  setView(S.runtime.ready ? "home" : "setup");
  renderAll();
  setInterval(poll, 500);
  window.addEventListener("error", (e) => console.error(e.error || e.message));
}

let started = false;
const boot = () => { if (!started) { started = true; start().catch((e) => { document.body.innerHTML = `<pre style="padding:30px;color:#ff8a8a">${esc(e.stack || e)}</pre>`; }); } };
if (window.pywebview?.api) boot();
else {
  window.addEventListener("pywebviewready", boot);
  // режим розробки в браузері: HTTP-міст
  setTimeout(() => { if (!window.pywebview) boot(); }, 600);
}
