// Інтерфейс StemDeck: бібліотека, черга, встановлення компонентів, мікшер.
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const STEMS = {
  vocals: { title: "Вокал", gen: "вокалу", color: "#ff5c8a" },
  guitar: { title: "Гітара", gen: "гітари", color: "#ff8a3d" },
  bass: { title: "Бас", gen: "баса", color: "#3dd6a3" },
  piano: { title: "Клавішні", gen: "клавішних", color: "#b48cff" },
  drums: { title: "Ударні", gen: "ударних", color: "#ffc531" },
  other: { title: "Інше", gen: "іншого", color: "#5aa9ff" },
  click: { title: "Метроном", color: "#9aa3b5" },
  original: { title: "Оригінал", color: "#e6e8ef" },
};
const MODELS = {
  htdemucs_6s: { title: "6 інструментів", desc: "Вокал, гітара, бас, клавішні, ударні та інше", stems: ["vocals", "guitar", "bass", "piano", "drums", "other"], badge: "рекомендовано" },
  htdemucs_ft: { title: "4 стеми — максимальна якість", desc: "Вокал, бас, ударні, інше. Найчистіший поділ, але в ~4 рази довше", stems: ["vocals", "bass", "drums", "other"] },
  htdemucs: { title: "4 стеми — швидко", desc: "Вокал, бас, ударні, інше. Для швидкого чорнового розбору", stems: ["vocals", "bass", "drums", "other"] },
};
const FEATURES = [
  ["analysis", "Темп, тональність і метроном", "BPM, тональність, клік точно в такт пісні"],
  ["drums_midi", "Ноти ударних (MIDI)", "Бочка, малий, хет — для DAW, MuseScore, Guitar Pro"],
  ["melody_midi", "Ноти мелодій (MIDI)", "Бас, гітара, клавішні, вокал"],
  ["tabs", "Таби баса й гітари", "Текстова табулатура (потрібні ноти мелодій)"],
  ["reaper", "Проєкт REAPER", "Усі доріжки й MIDI вже розкладені по треках"],
];
const STAGES = {
  decode: "Читання файлу", separate: "Поділ на інструменти", save: "Збереження доріжок",
  analysis: "Темп і тональність", drums_midi: "Ноти ударних", melody_midi: "Ноти мелодій",
  tabs: "Таби", reaper: "Проєкт REAPER", finish: "Завершення",
};
const INSTALL_STEPS = ["Інсталятор пакетів", "Python", "Робоче середовище", "PyTorch", "Demucs, librosa, basic-pitch, ffmpeg", "Перевірка"];

const S = {
  data: null, runtime: null, settings: null, install: { running: false },
  library: [], queue: [], view: "home", songId: null, jobId: null,
  song: null, player: null, search: "", menu: null,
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
    el.textContent = b.label;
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
        { label: "Скасувати", fn: () => resolve(false) },
        { label: okLabel, kind: danger ? "danger" : "primary", fn: () => resolve(true) },
      ],
    });
  });
}

const fmtDur = (s) => (s ? fmtTime(s, false) : "");
const fmtEta = (s) => (s == null ? "" : s < 60 ? `≈ ${s} с` : `≈ ${Math.floor(s / 60)} хв ${s % 60} с`);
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
      queued: "У черзі", running: `${j.stage_title || "Запуск"} · ${Math.round(j.overall)}%`,
      done: "Готово — відкрити", error: j.error || "Помилка", cancelled: "Скасовано",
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
  const songs = S.library.filter((s) => !term || s.title.toLowerCase().includes(term));
  $("#lib-count").textContent = S.library.length ? S.library.length : "";
  const libHtml = songs.length
    ? songs.map((s) => `<button class="item ${S.view === "song" && S.songId === s.id ? "active" : ""}" data-song="${esc(s.id)}">
        <div class="t">${esc(s.title)}</div>
        <div class="m"><span class="dots">${s.stems.map((id) => `<i style="background:${STEMS[id]?.color || "#888"}"></i>`).join("")}</span>
        ${[fmtDur(s.duration), s.bpm ? `${Math.round(s.bpm)} BPM` : "", s.key || ""].filter(Boolean).join(" · ")}</div>
      </button>`).join("")
    : `<div class="empty-note">${S.library.length ? "Нічого не знайдено" : "Тут з'являться розібрані пісні"}</div>`;
  if (setHtml($("#library"), libHtml)) $$("#library [data-song]").forEach((el) => (el.onclick = () => openSong(el.dataset.song)));

  // GPU
  const rt = S.runtime;
  const info = rt?.info;
  const chip = $("#gpu-chip");
  if (info) {
    setHtml(chip, `<i class="led ${info.cuda ? "on" : ""}"></i><span>${esc(info.cuda ? info.gpu_name || "GPU" : "Процесор (CPU)")}</span>`);
    chip.title = `torch ${info.torch}, demucs ${info.demucs}`;
  } else {
    setHtml(chip, `<i class="led"></i><span>Компоненти не встановлено</span>`);
  }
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
  if (!setHtml(main, html)) return;
  hydrateIcons(main);
  bindMain();
}

function viewSetup() {
  const rt = S.runtime || {};
  const gpu = rt.gpu || {};
  const st = S.install || {};
  const running = st.running;
  const step = st.step || 0;
  const pct = st.step ? (st.overall ?? ((step - 1) / (st.total || 6)) * 100) : 0;
  const steps = INSTALL_STEPS.map((name, i) => {
    const n = i + 1;
    const cls = n < step || st.done ? "done" : n === step && running ? "cur" : "";
    return `<li class="${cls}"><span class="st">${cls === "done" ? icon("check") : ""}</span>${esc(n === 4 ? `${name} (${gpu.title || ""})` : name)}</li>`;
  }).join("");
  return `<section class="view"><div class="job-card">
    <h1>Ласкаво просимо до StemDeck</h1>
    <p class="lead">Щоб розбирати треки, програмі потрібні компоненти штучного інтелекту (Demucs, PyTorch та інші).
      Вони встановлюються один раз у окрему папку й не чіпають інші програми на комп'ютері.</p>
    <div class="card">
      <h2>${icon("cpu")} Ваш комп'ютер</h2>
      <dl class="info-grid">
        <dt>Відеокарта</dt><dd>${esc(gpu.name || "NVIDIA не знайдено — працюватиме на процесорі")}</dd>
        <dt>Прискорення</dt><dd>${esc(gpu.title || "")}</dd>
        <dt>Обсяг завантаження</dt><dd>${esc(gpu.size || "")}</dd>
        <dt>Папка</dt><dd>${esc(rt.home || "")}</dd>
      </dl>
      ${running || st.done ? "" : `
        <div style="display:flex;gap:12px;align-items:center;margin-top:18px;flex-wrap:wrap">
          <button class="btn primary" id="btn-install" data-icon="download">Встановити компоненти</button>
          ${gpu.flavor !== "cpu" ? `<label class="toggle" style="padding:0"><input type="checkbox" id="force-cpu"><span class="sw"></span><span><b>Без відеокарти</b><small>лише процесор, ≈ 0.8 ГБ</small></span></label>` : ""}
        </div>`}
      ${st.error ? `<div class="alert">${esc(st.error)}</div>` : ""}
    </div>
    ${running || step ? `
      <div class="progress-row"><span>${esc(st.label || "")}</span><b>${Math.round(pct)}%</b></div>
      <div class="progress ${running ? "live" : ""}"><b style="width:${pct}%"></b></div>
      <ul class="steps">${steps}</ul>
      ${running ? `<div style="margin-top:16px"><button class="btn" id="btn-install-cancel">Скасувати</button></div>` : ""}
      <div class="log" id="install-log">${esc((st.lines || []).slice(-80).join("\n"))}</div>` : ""}
  </div></section>`;
}

function viewHome() {
  const s = S.settings;
  const model = MODELS[s.model] ? s.model : "htdemucs_6s";
  const f = s.features;
  return `<section class="view">
    <h1>Розбери трек на інструменти</h1>
    <p class="lead">Перетягніть пісню у вікно або оберіть файл — StemDeck розкладе її на окремі доріжки, визначить темп і тональність,
      запише ноти й підготує проєкт для REAPER. Слухайте кожен інструмент окремо прямо тут.</p>
    <div class="dropzone" id="dropzone">
      <div class="big-icon">${icon("upload")}</div>
      <h3>Перетягніть сюди аудіо або відео</h3>
      <p>або</p>
      <button class="btn primary" id="btn-pick">Обрати файли…</button>
      <div class="stem-preview">${MODELS[model].stems.map((id) => `<span class="stem-chip"><i style="background:${STEMS[id].color}"></i>${STEMS[id].title}</span>`).join("")}</div>
      <div class="formats">MP3 · WAV · FLAC · M4A/AAC · OGG · OPUS · WMA · AIFF · MP4 · MKV · WEBM · можна кілька файлів одразу</div>
    </div>
    <div class="options">
      <div class="card">
        <h2>${icon("sliders")} Як розділяти</h2>
        <div class="choice">${Object.entries(MODELS).map(([id, m]) => `
          <label><input type="radio" name="model" value="${id}" ${id === model ? "checked" : ""}><span class="radio"></span>
            <span><b>${esc(m.title)}${m.badge ? `<span class="badge">${m.badge}</span>` : ""}</b><small>${esc(m.desc)}</small></span></label>`).join("")}
        </div>
      </div>
      <div class="card">
        <h2>${icon("notes")} Що ще зробити</h2>
        <div class="toggles">${FEATURES.map(([key, title, desc]) => `
          <label class="toggle"><input type="checkbox" data-feature="${key}" ${f[key] ? "checked" : ""} ${key === "tabs" && !f.melody_midi ? "disabled" : ""}>
            <span class="sw"></span><span><b>${esc(title)}</b><small>${esc(desc)}</small></span></label>`).join("")}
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
    return `<li class="${done ? "done" : cur ? "cur" : ""}"><span class="st">${done ? icon("check") : ""}</span>${esc(STAGES[st] || st)}${pct}</li>`;
  }).join("");
  const elapsed = j.started ? Math.round((j.finished || Date.now() / 1000) - j.started) : 0;
  const statusText = {
    queued: "Чекає в черзі", running: j.detail || j.stage_title || "Обробка…",
    done: `Готово за ${fmtEta(elapsed).replace("≈ ", "")}`, error: "Не вдалося обробити", cancelled: "Скасовано",
  }[j.status];
  return `<section class="view"><div class="job-card">
    <h1>${esc(j.title)}</h1>
    <p class="lead" style="margin-bottom:8px">${esc(j.input)}</p>
    <div class="progress-row"><span>${esc(statusText)}${j.status === "running" && j.eta ? ` · залишилось ${fmtEta(j.eta)}` : ""}</span><b>${Math.round(j.status === "done" ? 100 : j.overall || 0)}%</b></div>
    <div class="progress ${j.status === "queued" ? "indet" : j.status === "running" ? "live" : ""}"><b style="width:${j.status === "done" ? 100 : j.overall || 0}%"></b></div>
    <ul class="steps">${steps}</ul>
    ${j.status === "error" ? `<div class="alert">${esc(j.error)}</div>` : ""}
    <div style="display:flex;gap:10px;margin-top:22px">
      ${["queued", "running"].includes(j.status) ? `<button class="btn" id="btn-cancel-job" data-icon="x">Скасувати</button>` : ""}
      ${j.status === "done" ? `<button class="btn primary" id="btn-open-done" data-icon="headphones">Відкрити мікшер</button>` : ""}
      ${j.status === "error" ? `<button class="btn" id="btn-logs" data-icon="file">Відкрити журнал</button>` : ""}
      <button class="btn ghost" id="btn-home">До головної</button>
    </div>
  </div></section>`;
}

function bindMain() {
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  on("#btn-install", () => install($("#force-cpu")?.checked));
  on("#btn-install-cancel", () => api("runtime_cancel"));
  on("#btn-pick", (e) => { e.stopPropagation(); pickFiles(); });
  on("#dropzone", pickFiles);
  on("#btn-cancel-job", () => api("cancel_job", S.jobId));
  on("#btn-open-done", () => { const j = S.queue.find((x) => x.id === S.jobId); openSong(j.song_id); });
  on("#btn-logs", () => api("open_logs"));
  on("#btn-home", () => { setView("home"); renderAll(); });
  $$('input[name="model"]').forEach((el) => (el.onchange = () => saveSettings({ model: el.value })));
  $$("[data-feature]").forEach((el) => (el.onchange = () => {
    const features = { ...S.settings.features, [el.dataset.feature]: el.checked };
    if (el.dataset.feature === "melody_midi" && !el.checked) features.tabs = false;
    saveSettings({ features });
  }));
  const log = $("#install-log");
  if (log) log.scrollTop = log.scrollHeight;
}

async function saveSettings(patch) {
  S.settings = await api("save_settings", patch);
  renderAll();
}

async function install(forceCpu) {
  S.install = await api("runtime_install", !!forceCpu);
  renderMain();
}

async function pickFiles() {
  const files = await api("pick_files");
  if (files && files.length) addFiles(files);
}

async function addFiles(files) {
  if (!S.runtime?.ready) { toast("Спершу встановіть компоненти", "", "err"); return; }
  const added = await api("add_files", files, null);
  if (!added.length) { toast("Файли не додано", "Перевірте, що це аудіо або відео", "err"); return; }
  const bad = added.filter((j) => j.status === "error");
  if (bad.length) toast(`Пропущено: ${bad.map((j) => j.title).join(", ")}`, bad[0].error, "err");
  const first = added.find((j) => j.status === "queued");
  await refreshQueue();
  if (first && S.view !== "song") showJob(first.id);
  else if (first) toast(`Додано в обробку: ${added.length}`, "Прогрес видно ліворуч у розділі «Обробка»", "ok");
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
    toast("Не вдалося відкрити пісню", e.message, "err");
    return;
  }
  setView("song");
  S.songId = id;
  S.song = data;
  renderSidebar();
  renderSong();
}

function songLanes(data) {
  const p = data.project;
  const maxLevel = Math.max(...p.stems.map((s) => s.level || 0), 1e-6);
  const lanes = p.stems.map((s) => ({
    id: s.id, kind: "stem", title: STEMS[s.id]?.title || s.title, color: STEMS[s.id]?.color || s.color,
    rel: s.file, url: data.media + s.file, quiet: (s.level || 0) < maxLevel * 0.15,
  }));
  if (p.click) lanes.push({ id: "click", kind: "click", title: "Метроном", color: STEMS.click.color, rel: p.click, url: data.media + p.click, mute: true, vol: 0.7 });
  if (p.original) lanes.push({ id: "original", kind: "original", title: "Оригінал", color: STEMS.original.color, rel: p.original, url: data.media + p.original, mute: true });
  return lanes;
}

function renderSong() {
  const data = S.song;
  const p = data.project;
  const lanes = songLanes(data);
  if (S.player) S.player.destroy();
  const player = (S.player = new StemPlayer(lanes, p.duration));
  const key = p.key?.key ? `${p.key.key} · ${p.key.key_name}` : null;
  const modelTitle = MODELS[p.model]?.title || p.model;

  const main = $("#main");
  _htmlCache.delete(main);
  main.innerHTML = `<section class="view song">
    <div class="song-head">
      <div style="min-width:0">
        <h1 title="${esc(p.title)}">${esc(p.title)}</h1>
        <div class="meta">
          <span>${icon("clock")}${fmtDur(p.duration)}</span>
          ${p.bpm ? `<span title="Темп (оцінка)">${icon("metronome")}${p.bpm} BPM</span>` : ""}
          ${key ? `<span title="Тональність (оцінка, певність ${Math.round((p.key.confidence || 0) * 100)}%)">${icon("key")}${esc(key)}</span>` : ""}
          <span title="Модель поділу">${icon("sliders")}${esc(modelTitle)}</span>
          <span>${icon("cpu")}${p.device === "cuda" ? "GPU" : "CPU"} · ${Math.round(Object.values(p.timings || {}).reduce((a, b) => a + b, 0))} с</span>
        </div>
      </div>
      <div class="head-actions">
        <button class="btn" id="a-folder" data-icon="folder">Папка</button>
        ${p.reaper ? `<button class="btn" id="a-reaper" data-icon="daw">REAPER</button>` : ""}
        <button class="btn primary" id="a-export" data-icon="download">Експорт міксу</button>
        <button class="btn ghost icon-btn" id="a-more" data-icon="more" title="Ще"></button>
      </div>
    </div>

    <div class="transport">
      <button class="play" id="t-play" title="Відтворення (пробіл)">${icon("play")}</button>
      <div class="time" id="t-time">0:00.0 <small>/ ${fmtTime(p.duration)}</small></div>
      <div class="tgroup" title="Швидкість без зміни тону">
        <label>Темп</label>
        <input type="range" id="t-speed" min="0.5" max="1.25" step="0.05" value="1" style="width:96px" title="Подвійний клік — 100%">
        <span class="speed-val" id="t-speed-val">100%</span>
        <button class="tbtn" data-speed="0.5">50%</button><button class="tbtn" data-speed="0.75">75%</button>
      </div>
      <div class="tgroup">
        <button class="tbtn" id="t-loop" title="Цикл (L). Протягніть мишею по хвилі, щоб виділити фрагмент">${icon("loop")}<span id="t-loop-label">Цикл</span></button>
        <button class="tbtn" id="t-loop-clear" title="Прибрати цикл" hidden>${icon("x")}</button>
      </div>
      ${p.click ? `<button class="tbtn" id="t-click" title="Метроном (K)">${icon("metronome")}Клік</button>` : ""}
      <button class="tbtn" id="t-compare" title="Порівняти з оригіналом (O)">${icon("compare")}Оригінал</button>
      <div class="tgroup" style="margin-left:auto" title="Загальна гучність">
        ${icon("headphones")}<input type="range" id="t-master" min="0" max="1" step="0.01" value="1" style="width:80px">
      </div>
    </div>

    <div class="tracks-wrap" id="tracks">
      <div class="ruler-row"><div class="hint">${p.beats?.length ? "такти" : "час"}</div><div class="ruler" id="ruler"><canvas></canvas></div></div>
      <div class="lanes" id="lanes">
        ${lanes.map((l, i) => `
          <div class="lane ${l.quiet ? "quiet" : ""}" data-i="${i}" style="--c:${l.color}">
            <div class="ctl">
              <div class="name">${esc(l.title)}<small></small></div>
              <div class="row">
                <button class="ms m" title="Вимкнути (mute)">M</button>
                <button class="ms s" title="Соло — слухати лише цю доріжку${i < 9 ? ` (${i + 1})` : ""}">S</button>
                <input type="range" min="0" max="1" step="0.01" value="${l.vol ?? 1}" title="Гучність">
              </div>
            </div>
            <div class="wave"><canvas class="base"></canvas><div class="played"><canvas class="full"></canvas></div></div>
          </div>`).join("")}
        <div class="overlay-area" id="overlay"><div class="loop-region" id="loop-region" hidden></div><div class="playhead" id="playhead"></div></div>
      </div>
      ${filesSection(data)}
      <div class="shortcuts">
        <span><span class="kbd">Пробіл</span> старт/пауза</span><span><span class="kbd">←</span><span class="kbd">→</span> ±5 с</span>
        <span><span class="kbd">L</span> цикл</span><span><span class="kbd">1</span>–<span class="kbd">9</span> соло</span>
        <span><span class="kbd">K</span> метроном</span><span><span class="kbd">O</span> оригінал</span><span>Протягніть по хвилі — виділити фрагмент для циклу</span>
      </div>
    </div>
  </section>`;
  hydrateIcons(main);
  bindSong(player, data, lanes);
}

function filesSection(data) {
  const p = data.project;
  const midi = p.midi || [];
  const tabs = p.tabs || [];
  const stemRows = p.stems.map((s) => `<div class="file-row"><i style="background:${STEMS[s.id]?.color}"></i>
      <div class="fn">${esc(STEMS[s.id]?.title || s.id)}<small>${esc(s.file)}</small></div>
      <button class="btn sm ghost" data-reveal="${esc(s.file)}" title="Показати в Провіднику">${icon("folder")}</button></div>`).join("");
  return `<div class="files">
    <div class="card"><h2>${icon("music")} Доріжки (WAV)</h2>${stemRows}
      <p class="note">Перетягуйте файли прямо з Провідника у свою DAW.</p></div>
    <div class="card"><h2>${icon("notes")} Ноти (MIDI)</h2>
      ${midi.length ? midi.map((m) => `<div class="file-row"><i style="background:${STEMS[m.stem]?.color}"></i>
        <div class="fn">${esc(STEMS[m.stem]?.title || m.stem)}<small>${m.notes} нот · ${esc(m.file)}</small></div>
        <button class="btn sm" data-open="${esc(m.file)}" title="Відкрити в програмі за замовчуванням (MuseScore, Guitar Pro…)">${icon("external")}</button>
        <button class="btn sm ghost" data-reveal="${esc(m.file)}" title="Показати в Провіднику">${icon("folder")}</button></div>`).join("")
        : `<p class="note">Ноти не створювались (увімкніть «Ноти» перед обробкою).</p>`}
      ${midi.length ? `<p class="note">Автоматична чернетка. Ноти відкриваються в MuseScore (безкоштовно) як партитура.</p>` : ""}</div>
    <div class="card"><h2>${icon("tab")} Таби</h2>
      ${tabs.length ? tabs.map((t) => `<div class="file-row"><i style="background:${STEMS[t.stem]?.color}"></i>
        <div class="fn">${esc(STEMS[t.stem]?.title || t.stem)}<small>${esc(t.file)}</small></div>
        <button class="btn sm" data-tab="${esc(t.file)}" data-title="${esc(STEMS[t.stem]?.title || t.stem)}">Переглянути</button></div>`).join("")
        : `<p class="note">${p.model === "htdemucs_6s" ? "Табів немає (потрібні «Ноти мелодій» і «Таби»)." : "Для гітарних табів оберіть режим «6 інструментів»."}</p>`}</div>
    ${p.reaper ? `<div class="card"><h2>${icon("daw")} REAPER</h2>
      <div class="file-row"><i style="background:#8b6cff"></i><div class="fn">${esc(p.reaper)}<small>${p.stems.length} доріжок${midi.length ? ` + ${midi.length} MIDI` : ""}${p.bpm ? `, темп ${p.bpm}` : ""}</small></div>
        <button class="btn sm" data-open="${esc(p.reaper)}">${icon("external")} Відкрити</button></div>
      <p class="note">Метроном і оригінал додані вимкненими. Щоб MIDI зазвучало, додайте на доріжку інструмент (наприклад, ReaSynth або барабанний VST).</p></div>` : ""}
  </div>`;
}

function bindSong(player, data, lanes) {
  const p = data.project;
  const laneEls = $$("#lanes .lane");
  const overlay = $("#overlay");
  const playhead = $("#playhead");
  const loopEl = $("#loop-region");
  const playBtn = $("#t-play");
  const timeEl = $("#t-time");
  const ctlW = () => laneEls[0]?.querySelector(".ctl").offsetWidth || 232;

  // --- хвилі ---
  const draw = () => {
    const waveW = laneEls[0]?.querySelector(".wave").clientWidth || 0;
    overlay.style.left = ctlW() + "px";
    laneEls.forEach((el, i) => {
      const l = lanes[i];
      const peaks = data.peaks[l.id] || [];
      drawWave(el.querySelector("canvas.base"), peaks, l.color, 0.38);
      el.querySelector(".played").style.setProperty("--full-w", waveW + "px");
      drawWave(el.querySelector("canvas.full"), peaks, l.color, 1, waveW);
    });
    drawRuler($("#ruler canvas"), p.duration, p.beats);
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
    $("#t-click")?.classList.toggle("on", !!player.lanes.find((l) => l.kind === "click" && !l.mute));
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

  // --- відтворення й час ---
  const x2t = (clientX, rect) => Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)) * p.duration;
  const update = (t) => {
    const w = overlay.clientWidth;
    playhead.style.left = (t / p.duration) * w + "px";
    timeEl.innerHTML = `${fmtTime(t)} <small>/ ${fmtTime(p.duration)}</small>`;
    const frac = (t / p.duration) * 100;
    laneEls.forEach((el) => (el.querySelector(".played").style.width = frac + "%"));
    playBtn.innerHTML = icon(player.playing ? "pause" : "play");
    const L = player.loop;
    loopEl.hidden = !(L.b > L.a);
    if (L.b > L.a) {
      loopEl.style.left = (L.a / p.duration) * w + "px";
      loopEl.style.width = ((L.b - L.a) / p.duration) * w + "px";
      loopEl.classList.toggle("off", !L.on);
    }
  };
  player.on(update);
  playBtn.onclick = () => player.toggle();

  // клік — перемотати, протягування — виділити цикл
  const startDrag = (e, rect) => {
    const t0 = x2t(e.clientX, rect);
    let moved = false;
    const move = (ev) => {
      if (Math.abs(ev.clientX - e.clientX) > 4) moved = true;
      if (moved) {
        const t1 = x2t(ev.clientX, rect);
        player.loop = { on: true, a: Math.min(t0, t1), b: Math.max(t0, t1) };
        update(player.time());
      }
    };
    const up = (ev) => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      if (moved) {
        const t1 = x2t(ev.clientX, rect);
        player.setLoop(Math.min(t0, t1), Math.max(t0, t1));
        if (!player.playing) player.seek(player.loop.a);
      } else {
        player.seek(t0);
      }
      updateLoopUi();
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
  laneEls.forEach((el) => {
    const wave = el.querySelector(".wave");
    wave.onmousedown = (e) => { if (e.button === 0) { e.preventDefault(); startDrag(e, wave.getBoundingClientRect()); } };
  });
  $("#ruler").onmousedown = (e) => { e.preventDefault(); startDrag(e, $("#ruler").getBoundingClientRect()); };

  const updateLoopUi = () => {
    const L = player.loop;
    const has = L.b > L.a;
    $("#t-loop").classList.toggle("on", L.on);
    $("#t-loop-clear").hidden = !has;
    if (has) {
      const ba = barAt(L.a, p.beats), bb = barAt(L.b, p.beats);
      $("#t-loop-label").textContent = ba ? `Такти ${ba}–${bb}` : `${fmtTime(L.a, false)}–${fmtTime(L.b, false)}`;
    } else {
      $("#t-loop-label").textContent = "Цикл";
    }
    update(player.time());
  };
  $("#t-loop").onclick = () => {
    const L = player.loop;
    if (L.b > L.a) player.loop.on = !L.on;
    else if (p.beats?.length > 8) {
      // без виділення — цикл на 4 такти від поточного місця
      const t = player.time();
      let i = p.beats.findIndex((b) => b > t) - 1;
      i = Math.max(0, i - (i % 4));
      const a = p.beats[i], b = p.beats[Math.min(p.beats.length - 1, i + 16)] ?? p.duration;
      player.setLoop(a, b);
    } else {
      const t = player.time();
      player.setLoop(t, Math.min(p.duration, t + 10));
    }
    updateLoopUi();
  };
  $("#t-loop-clear").onclick = () => { player.loop = { on: false, a: 0, b: 0 }; updateLoopUi(); };

  // темп
  const speed = $("#t-speed");
  const setSpeed = (v) => {
    speed.value = v;
    player.setRate(+v);
    $("#t-speed-val").textContent = Math.round(v * 100) + "%";
    setRangeFill(speed);
    $$("[data-speed]").forEach((b) => b.classList.toggle("on", +b.dataset.speed === +v));
    $("#t-speed-val").classList.toggle("muted", +v === 1);
  };
  speed.oninput = () => setSpeed(+speed.value);
  speed.ondblclick = () => setSpeed(1);
  $$("[data-speed]").forEach((b) => (b.onclick = () => setSpeed(+b.dataset.speed)));
  setSpeed(1);

  const master = $("#t-master");
  setRangeFill(master);
  master.oninput = () => { player.masterVol = +master.value; setRangeFill(master); player.applyVolumes(); };

  const toggleClick = () => { const c = player.lanes.find((l) => l.kind === "click"); if (c) { c.mute = !c.mute; syncLanes(); } };
  const toggleCompare = () => { player.compare = !player.compare; syncLanes(); };
  $("#t-click") && ($("#t-click").onclick = toggleClick);
  $("#t-compare").onclick = toggleCompare;

  // дії
  $("#a-folder").onclick = () => api("reveal", data.id, "");
  $("#a-reaper") && ($("#a-reaper").onclick = () => api("open_file", data.id, p.reaper).catch((e) => toast("Не вдалося відкрити REAPER", e.message, "err")));
  $("#a-export").onclick = (e) => { e.stopPropagation(); exportMenu(player, data, lanes); };
  $("#a-more").onclick = (e) => { e.stopPropagation(); moreMenu(data); };
  $$("[data-reveal]").forEach((b) => (b.onclick = () => api("reveal", data.id, b.dataset.reveal)));
  $$("[data-open]").forEach((b) => (b.onclick = () => api("open_file", data.id, b.dataset.open).catch((e) => toast("Не вдалося відкрити файл", e.message, "err"))));
  $$("[data-tab]").forEach((b) => (b.onclick = () => showTab(data, b.dataset.tab, b.dataset.title)));

  // клавіатура
  S.songKeys = (e) => {
    if (S.view !== "song" || e.target.closest?.("input, textarea, select") || $("#modal-root").children.length) return;
    if (e.code === "Space") { e.preventDefault(); player.toggle(); }
    else if (e.key === "ArrowLeft") player.seek(player.time() - 5);
    else if (e.key === "ArrowRight") player.seek(player.time() + 5);
    else if (e.key === "Home") player.seek(player.loop.on ? player.loop.a : 0);
    else if (e.key.toLowerCase() === "l" || e.key.toLowerCase() === "д") $("#t-loop").click();
    else if (e.key.toLowerCase() === "k" || e.key.toLowerCase() === "л") toggleClick();
    else if (e.key.toLowerCase() === "o" || e.key.toLowerCase() === "щ") toggleCompare();
    else if (/^[1-9]$/.test(e.key)) { const el = laneEls[+e.key - 1]; el?.querySelector(".ms.s").click(); }
  };
  update(0);
}

function exportMenu(player, data, lanes) {
  const p = data.project;
  const stems = lanes.filter((l) => l.kind === "stem");
  const fmt = S.settings.export_format || "mp3";
  const current = () => {
    const g = {};
    player.lanes.forEach((l) => { if (l.kind !== "original" && player.audible(l)) g[l.rel] = l.vol; });
    return g;
  };
  const without = (id) => Object.fromEntries(stems.filter((s) => s.id !== id).map((s) => [s.rel, 1]));
  const items = [
    { label: "Як зараз чути", hint: "з урахуванням M/S і гучності", gains: current, name: "мій мікс" },
    "Мінуси (без однієї партії)",
    ...stems.filter((s) => !s.quiet).map((s) => {
      const gen = STEMS[s.id]?.gen || s.title.toLowerCase();
      return { label: `Без ${gen}`, gains: () => without(s.id), name: `без ${gen}` };
    }),
  ];
  openMenu($("#a-export"), (menu) => {
    menu.innerHTML = `<div class="sub">Формат</div>
      <div style="padding:2px 8px 8px"><div class="seg">${["mp3", "wav", "flac"].map((f) => `<button data-fmt="${f}" class="${f === fmt ? "on" : ""}">${f.toUpperCase()}</button>`).join("")}</div></div><hr>` +
      items.map((it, i) => typeof it === "string" ? `<div class="sub">${esc(it)}</div>` :
        `<button class="mi" data-i="${i}">${icon("download")}${esc(it.label)}${it.hint ? `<small>${esc(it.hint)}</small>` : ""}</button>`).join("");
    $$("[data-fmt]", menu).forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      S.settings.export_format = b.dataset.fmt;
      api("save_settings", { export_format: b.dataset.fmt });
      $$("[data-fmt]", menu).forEach((x) => x.classList.toggle("on", x === b));
    }));
    $$(".mi", menu).forEach((b) => (b.onclick = async () => {
      const it = items[+b.dataset.i];
      closeMenu();
      const gains = it.gains();
      if (!Object.keys(gains).length) { toast("Немає жодної ввімкненої доріжки", "", "err"); return; }
      const r = await api("export_mix", data.id, gains, it.name, S.settings.export_format || "mp3").catch((e) => ({ error: e.message }));
      if (r.error) toast("Не вдалося почати експорт", r.error, "err");
      else toast("Зводжу мікс…", r.name, "", null, 3000);
    }));
  });
}

function moreMenu(data) {
  openMenu($("#a-more"), (menu) => {
    menu.innerHTML = `<button class="mi" data-a="folder">${icon("folder")}Відкрити папку пісні</button>
      <button class="mi" data-a="delete" style="color:var(--err)">${icon("trash")}Видалити в Кошик</button>`;
    $('[data-a="folder"]', menu).onclick = () => { closeMenu(); api("reveal", data.id, ""); };
    $('[data-a="delete"]', menu).onclick = async () => {
      closeMenu();
      if (!(await confirmBox("Видалити пісню?", `«${data.project.title}» разом з усіма доріжками буде переміщено в Кошик Windows (звідти можна відновити).`, "Видалити", true))) return;
      try {
        S.library = await api("delete_song", data.id);
        setView("home");
        renderAll();
        toast("Переміщено в Кошик", data.project.title, "ok");
      } catch (e) { toast("Не вдалося видалити", e.message, "err"); }
    };
  });
}

function openMenu(anchor, build) {
  closeMenu();
  const menu = document.createElement("div");
  menu.className = "menu";
  build(menu);
  anchor.parentElement.appendChild(menu);
  S.menu = menu;
  menu.addEventListener("mousedown", (e) => e.stopPropagation());
}
function closeMenu() { S.menu?.remove(); S.menu = null; }

async function showTab(data, rel, title) {
  try {
    const text = await api("read_text", data.id, rel);
    const pre = document.createElement("pre");
    pre.className = "tabtext";
    pre.textContent = text;
    modal({
      title: `Таби — ${title}`, body: pre, wide: true,
      buttons: [
        { label: "Копіювати", fn: async () => { await navigator.clipboard.writeText(text); toast("Скопійовано", "", "ok", null, 2000); return false; } },
        { label: "Відкрити файл", fn: () => api("open_file", data.id, rel) },
        { label: "Закрити", kind: "primary" },
      ],
    });
  } catch (e) { toast("Не вдалося відкрити таби", e.message, "err"); }
}

// ------------------------------------------------------------- settings ---
function showSettings() {
  const s = S.settings;
  const info = S.runtime?.info;
  const body = document.createElement("div");
  body.innerHTML = `
    <div class="field"><label>Папка бібліотеки (куди зберігаються розібрані пісні)</label>
      <div class="path"><input id="set-lib" value="${esc(s.library_resolved)}" readonly><button class="btn" id="set-lib-pick">Змінити…</button></div></div>
    <div class="field"><label>Обчислення</label>
      <div class="seg" id="set-device">${[["auto", "Авто"], ["cuda", "Відеокарта"], ["cpu", "Процесор"]].map(([v, t]) => `<button data-v="${v}" class="${s.device === v ? "on" : ""}">${t}</button>`).join("")}</div></div>
    <div class="card" style="padding:14px">
      <h2 style="font-size:14px">${icon("cpu")} Компоненти</h2>
      ${info ? `<dl class="info-grid">
        <dt>Прискорення</dt><dd>${info.cuda ? esc(info.gpu_name) + " (CUDA)" : "Процесор"}</dd>
        <dt>PyTorch</dt><dd>${esc(info.torch)}</dd><dt>Demucs</dt><dd>${esc(info.demucs)}</dd>
        <dt>Встановлено</dt><dd>${esc(info.installed_at)}</dd><dt>Папка</dt><dd>${esc(S.runtime.home)}</dd></dl>` : "<p class='muted'>Не встановлено</p>"}
      <div style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap">
        <button class="btn sm" id="set-reinstall">Перевстановити компоненти</button>
        <button class="btn sm ghost" id="set-logs">Журнал програми</button>
      </div>
    </div>
    <p class="muted" style="font-size:12px;margin:16px 0 0">StemDeck ${esc(S.data.version)} · поділ — Demucs (Meta AI), ноти — basic-pitch (Spotify)</p>`;
  const m = modal({ title: "Налаштування", body, buttons: [{ label: "Готово", kind: "primary" }] });
  $("#set-lib-pick", body).onclick = async () => {
    const dir = await api("pick_library_dir");
    if (dir) { S.settings = await api("save_settings", { library_dir: dir }); $("#set-lib", body).value = S.settings.library_resolved; await reloadLibrary(); }
  };
  $$("#set-device button", body).forEach((b) => (b.onclick = async () => {
    S.settings = await api("save_settings", { device: b.dataset.v });
    $$("#set-device button", body).forEach((x) => x.classList.toggle("on", x === b));
  }));
  $("#set-logs", body).onclick = () => api("open_logs");
  $("#set-reinstall", body).onclick = async () => {
    if (!(await confirmBox("Перевстановити компоненти?", "Поточні компоненти буде видалено й завантажено заново. Бібліотека пісень не зміниться.", "Перевстановити"))) return;
    try {
      S.runtime = await api("runtime_remove");
      S.install = { running: false };
      m.close();
      setView("setup");
      renderAll();
    } catch (e) { toast("Не вдалося", e.message, "err"); }
  };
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
  for (const ev of r.events || []) {
    if (ev.type === "dropped") addFiles(ev.files);
    else if (ev.type === "runtime") {
      S.runtime = await api("runtime_status");
      if (S.runtime.ready && S.view === "setup") { setView("home"); toast("Компоненти встановлено", "Можна розбирати треки!", "ok"); }
      rerenderMain = true;
    } else if (ev.type === "job_done") {
      if (S.view === "job" && S.queue.find((j) => j.id === S.jobId)?.song_id === ev.song_id) { openSong(ev.song_id); rerenderMain = false; }
      else toast(`Готово: ${ev.title}`, "Пісня з'явилась у бібліотеці", "ok", { label: "Відкрити", fn: () => openSong(ev.song_id) });
    } else if (ev.type === "mix_done") {
      toast("Мікс збережено", ev.name, "ok", { label: "Показати", fn: () => api("reveal_path", ev.path) }, 9000);
    } else if (ev.type === "mix_error") {
      toast("Помилка експорту", ev.error, "err");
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
    if (!window.pywebview) toast("Перетягування працює лише у вікні програми", "", "err");
  });
}

// ----------------------------------------------------------------- start ---
async function start() {
  hydrateIcons();
  setupDnD();
  $("#btn-add").onclick = () => (S.runtime?.ready ? pickFiles() : toast("Спершу встановіть компоненти", "", "err"));
  $("#btn-settings").onclick = showSettings;
  $("#btn-clear-queue").onclick = async () => { await api("clear_finished"); await refreshQueue(); };
  $("#search").oninput = (e) => { S.search = e.target.value; renderSidebar(); };
  document.addEventListener("mousedown", () => closeMenu());
  document.addEventListener("keydown", (e) => S.songKeys?.(e));

  const d = (S.data = await api("init"));
  S.runtime = d.runtime;
  S.settings = d.settings;
  S.install = d.install || { running: false };
  S.library = d.library;
  S.queue = d.queue;
  setView(S.runtime.ready ? "home" : "setup");
  renderAll();
  setInterval(poll, 500);
}

let started = false;
const boot = () => { if (!started) { started = true; start().catch((e) => { document.body.innerHTML = `<pre style="padding:30px;color:#ff8a8a">${esc(e.stack || e)}</pre>`; }); } };
if (window.pywebview?.api) boot();
else {
  window.addEventListener("pywebviewready", boot);
  // режим розробки в браузері: HTTP-міст
  setTimeout(() => { if (!window.pywebview) boot(); }, 600);
}
