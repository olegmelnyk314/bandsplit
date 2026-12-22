// Акорди й «текст + акорди»: доріжка акордів над хвилями, лист пісні, пошук тексту в LRCLIB.
"use strict";

const ROOT_HUES = [0, 30, 55, 85, 120, 160, 185, 205, 230, 260, 290, 325];

/** Індекс акорду, що звучить у момент t (бінарний пошук). */
function chordIndexAt(list, t) {
  let lo = 0, hi = list.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (list[mid][0] <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans >= 0 && t < list[ans][1] + 0.05 ? ans : -1;
}

function chordColor(label, alpha = 1) {
  const c = parseChord(label);
  if (!c) return `rgba(150,150,160,${alpha})`;
  const minor = /^(m(?!aj)|dim)/.test(c.suffix);
  return `hsla(${ROOT_HUES[c.root]}, ${minor ? 45 : 70}%, ${minor ? 52 : 60}%, ${alpha})`;
}

function drawChordLane(canvas, list, duration, semi, flats, current = -1, view = null) {
  const { w, h, dpr, ctx } = fitCanvas(canvas);
  ctx.clearRect(0, 0, w, h);
  ctx.font = `600 ${12 * dpr}px "Segoe UI", sans-serif`;
  ctx.textBaseline = "middle";
  const vw = viewOf(duration, view);
  const sx = (t) => ((t - vw.a) / (vw.b - vw.a)) * w;
  list.forEach(([a, b, label], i) => {
    if (b < vw.a || a > vw.b) return;
    const x0 = Math.max(-2, sx(a)), x1 = Math.min(w + 2, sx(b));
    ctx.fillStyle = chordColor(label, i === current ? 0.55 : 0.22);
    ctx.fillRect(x0 + dpr, 5 * dpr, Math.max(1, x1 - x0 - 2 * dpr), h - 10 * dpr);
    const name = chordName(label, semi, flats);
    const tw = ctx.measureText(name).width;
    if (x1 - x0 > tw + 8 * dpr) {
      ctx.fillStyle = i === current ? themeVar("--ink", "#fff") : themeVar("--text", "#e6e8f0");
      ctx.fillText(name, x0 + 5 * dpr, h / 2);
    }
  });
}

function chordRowHtml(p) {
  return `<div class="chord-row" id="chord-row">
    <div class="ctl"><div class="name">${esc(t("Акорди"))}</div>
      ${p.chords?.length ? `<div class="chord-now"><b id="chord-cur">–</b><span id="chord-next"></span></div>`
        + `<button class="tbtn sq" id="chord-set" title="${esc(t("Акорди: прості чи повні, каподастр, перерахунок"))}">${icon("settings")}</button>`
        : `<button class="btn sm" id="a-chords">${icon("sparkle")}${esc(t("Розпізнати"))}</button>`}</div>
    <div class="chord-lane" id="chord-lane"><canvas></canvas></div>
  </div>`;
}

/** Картка «Текст і акорди» (вміст підвантажується окремо). */
function sheetCardHtml(p) {
  return `<div class="card sheet-card" id="sheet-card">
    <div class="sheet-head">
      <h2>${icon("notes")} ${esc(t("Текст і акорди"))}</h2>
      <span class="sheet-src" id="sheet-src"></span>
      <div class="sheet-actions">
        <button class="btn sm feat" id="sh-find">${icon("search")}${esc(t("Знайти текст"))}</button>
        <button class="btn sm feat" id="sh-asr" title="${esc(t("Для пісень, яких немає в базі: слова розпізнаються з доріжки вокалу"))}">${icon("sparkle")}${esc(t("Розпізнати слова"))}</button>
        <span class="sheet-offset" id="sh-offset-box" hidden>
          <button class="btn sm ghost" id="sh-earlier" title="${esc(t("Текст раніше на 0.5 с"))}">−0.5 ${esc(t("с"))}</button>
          <span class="mono" id="sh-offset"></span>
          <button class="btn sm ghost" id="sh-later" title="${esc(t("Текст пізніше на 0.5 с"))}">+0.5 ${esc(t("с"))}</button>
        </span>
        <button class="btn sm feat" id="sh-links" title="${esc(t("Точні таби й акорди від людей — на сайтах"))}">${icon("external")}${esc(t("Таби на сайтах"))}</button>
      </div>
    </div>
    <div class="sheet-prog" id="sheet-prog" hidden><span id="sheet-prog-text"></span><div class="bar"><i id="sheet-prog-bar"></i></div></div>
    <div class="shapes" id="sheet-shapes" hidden></div>
    <div class="sheet-body" id="sheet-body"><p class="note">${esc(t("Завантаження…"))}</p></div>
  </div>`;
}

/** Розмір такту (3 чи 4 долі) і перша сильна доля — за тим, де змінюються акорди:
 *  акорди майже завжди міняються на початку такту. Повертає {meter, downbeat, sure}. */
function guessMeter(beats, chords) {
  if (!beats || beats.length < 16 || !chords || chords.length < 6) return null;
  const idx = (tm) => { // найближча доля
    let lo = 0, hi = beats.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (beats[m] < tm) lo = m; else hi = m; }
    return Math.abs(beats[lo] - tm) < Math.abs(beats[hi] - tm) ? lo : hi;
  };
  const changes = chords.slice(1).map((c) => idx(c[0]));
  const score = (m) => {
    let best = { s: -1, d: 0 };
    for (let d = 0; d < m; d++) {
      const hit = changes.filter((i) => ((i - d) % m + m) % m === 0).length / changes.length;
      if (hit > best.s) best = { s: hit, d };
    }
    return best;
  };
  const s3 = score(3), s4 = score(4);
  // у 4/4 зміни на кожній 2-й долі теж «влучають» у 3? ні — але 4/4 часто міняє на 1 і 3, тому 3/4 обираємо лише з запасом
  if (s3.s > s4.s + 0.15 && s3.s > 0.6) return { meter: 3, downbeat: s3.d, sure: s3.s };
  return { meter: 4, downbeat: s4.d, sure: s4.s };
}

/** Акорди, коли тексту ще немає: просто підряд, як грати — «Am ×2 → F → C G». */
function barsSheet(p, semi, flats, meter, downbeat) {
  const beats = p.beats || [];
  const list = p.chords || [];
  if (!list.length) return `<p class="note">${esc(t("Акорди ще не розпізнані."))}</p>`;
  const beatLen = beats.length > 8 ? (beats[beats.length - 1] - beats[0]) / (beats.length - 1) : 0;
  // зливаємо однакові акорди поспіль
  const runs = [];
  for (const c of list) {
    const last = runs[runs.length - 1];
    if (last && last.name === c[2] && c[0] - last.e < 0.3) last.e = c[1];
    else runs.push({ t: c[0], e: c[1], name: c[2] });
  }
  const barLen = beatLen * meter;
  const lenText = (r) => {
    if (!barLen) return "";
    const bars = (r.e - r.t) / barLen;
    if (bars >= 1.75) return `×${Math.round(bars)}`;
    if (bars < 0.75) return Math.round((r.e - r.t) / beatLen) <= 1 ? "¼" : "½";
    return "";
  };
  // новий рядок — після паузи без акордів або кожні ~8 тактів, на зміні акорду
  const rows = [[]];
  let rowStart = runs[0].t;
  runs.forEach((r, i) => {
    const prev = runs[i - 1];
    const gap = prev && r.t - prev.e > Math.max(1.5, barLen);
    if (rows[rows.length - 1].length && (gap || (barLen && r.t - rowStart >= barLen * 8 - 0.1))) { rows.push([]); rowStart = r.t; }
    rows[rows.length - 1].push(r);
  });
  return `<div class="chord-flow">${rows.map((row) => `<div class="cf-row">${row.map((r) => {
    const len = lenText(r);
    return `<span class="cf" data-t="${r.t}" data-e="${r.e}"><b style="color:${chordColor(r.name)}">${esc(chordName(r.name, semi, flats))}</b>${len ? `<small>${len}</small>` : ""}</span>`;
  }).join(`<i class="cf-arrow">›</i>`)}</div>`).join("")}</div>
    ${beatLen ? `<p class="note">${esc(t("Розмір {m}/4 · ×2 — два такти, ½ — пів такту. Клік по акорду — перемотати.", { m: meter }))}</p>` : ""}`;
}

function sheetLinesHtml(sheet, semi, flats) {
  if (!sheet.lines?.length) return `<p class="note">${esc(t("У тексті немає рядків."))}</p>`;
  return `<div class="lines">${sheet.lines.map((ln, i) => {
    const chords = (ln.chords || []).map((m) => `<b style="left:${m.pos}ch;color:${chordColor(m.c)}">${esc(chordName(m.c, semi, flats))}</b>`).join("");
    return `<div class="sl ${ln.inst ? "inst" : ""}" data-i="${i}" ${ln.t != null ? `data-t="${ln.t}" data-e="${ln.e}"` : ""}>
      ${chords ? `<div class="ch">${chords}</div>` : ""}${ln.text ? `<div class="tx">${esc(ln.text)}</div>` : ""}</div>`;
  }).join("")}</div>`;
}

/** Підключає доріжку акордів і лист до плеєра. Повертає update(t) для щокадрового оновлення. */
function bindSheet(player, data, metro, prefs, savePrefs) {
  const p = data.project;
  const lane = $("#chord-lane canvas");
  let list = [], semi = 0, flats = false, cur = -2, sheet = null, activeEl = null;
  const simple = () => !!S.settings.simple_chords;
  const show = (c) => (simple() ? simpleChord(c, p.key) : c);
  // з каподастром на N-му ладу беремо аплікатури на N півтонів нижче, ніж звучить
  const retune = () => {
    semi = player.semitones - (prefs.capo || 0);
    flats = songFlats(p.key, semi);
    list = [];
    for (const [a, b, c] of p.chords || []) {
      const name = show(c), last = list[list.length - 1];
      if (last && last[2] === name && a - last[1] < 0.05) last[1] = b; else list.push([a, b, name]);
    }
  };
  retune();
  const weights = () => {
    const w = {};
    for (const [a, b, c] of list) if (c !== "N") w[c] = (w[c] || 0) + b - a;
    return w;
  };
  const renderShapes = () => {
    const box = $("#sheet-shapes");
    if (!box) return;
    const top = Object.entries(weights()).sort((a, b) => b[1] - a[1]).slice(0, 12);
    box.hidden = !top.length;
    box.innerHTML = top.map(([c]) => `<div class="shape" data-c="${esc(c)}"><b style="color:${chordColor(c)}">${esc(chordName(c, semi, flats))}</b>${shapeSvg(chordName(c, semi))}</div>`).join("")
      + (prefs.capo ? `<span class="badge">${esc(t("Каподастр: {n} лад", { n: prefs.capo }))}</span>` : "");
  };

  const drawLane = () => lane && drawChordLane(lane, list, p.duration, semi, flats, cur, S.zoomView?.id === data.id ? S.zoomView : null);
  const renderBody = () => {
    const body = $("#sheet-body");
    if (!body) return;
    activeEl = null;
    if (sheet && sheet.lines) {
      const lines = sheet.lines.map((ln) => ({ ...ln, chords: (ln.chords || []).map((m) => ({ ...m, c: show(m.c) })) }));
      body.innerHTML = sheetLinesHtml({ ...sheet, lines }, semi, flats) +
        (sheet.synced ? "" : `<p class="note">${esc(t("Цей текст без часу рядків — акорди над словами не розставлено."))}</p>`);
    } else {
      body.innerHTML = barsSheet({ ...p, chords: list }, semi, flats, metro.o.meter, metro.o.downbeat) +
        `<p class="note">${esc(list.length ? t("Знайдіть текст пісні — акорди стануть над словами.") : "")}</p>`;
    }
    $$("[data-t]", body).forEach((el) => (el.onclick = () => player.seek(+el.dataset.t)));
  };
  const showSource = () => {
    const src = sheet?.source;
    $("#sheet-src").textContent = src?.asr ? t("розпізнано з вокалу — слова можуть бути з помилками")
      : src?.track ? `${src.artist} — ${src.track} · LRCLIB` : "";
    const box = $("#sh-offset-box");
    box.hidden = !sheet?.synced || !!src?.asr; // у розпізнаного тексту час кожного слова вже точний
    if (sheet?.synced) $("#sh-offset").textContent = `${sheet.offset > 0 ? "+" : ""}${(+sheet.offset).toFixed(1)} ${t("с")}`;
  };

  if (p.sheet) {
    fetch(data.media + p.sheet).then((r) => r.json()).then((s) => { sheet = s; renderBody(); showSource(); }).catch(() => renderBody());
  } else renderBody();

  const refresh = () => { retune(); cur = -2; renderBody(); renderShapes(); update(player.time(), true); };
  S.onPitch = refresh;
  renderShapes();
  S.onMeter = () => { if (!sheet) renderBody(); };

  const run = async (args, msg) => {
    const r = await api("sheet_make", data.id, ...args).catch((e) => ({ error: e.message }));
    if (r.error) toast(t("Не вдалося"), r.error, "err");
    else if (r.started) toast(msg, args[3] ? "" : t("Це займе до хвилини."), "", null, 4000);
  };
  const recount = () => run([null, null, true, null, true, true], t("Визначаю темп і акорди наново…"));
  $("#a-recount")?.addEventListener("click", (e) => { e.currentTarget.disabled = true; recount(); });
  $("#chord-set") && ($("#chord-set").onclick = (e) => { e.stopPropagation(); chordMenu(); });
  function chordMenu() {
    openMenu($("#chord-set"), (menu) => {
      menu.classList.add("metro-menu", "chord-menu");
      const best = bestCapo(Object.fromEntries(Object.entries(weights()).map(([c, w]) => [chordName(c, player.semitones), w])));
      const seg = (k, opts, v) => `<div class="seg" data-k="${k}">${opts.map(([x, l]) => `<button data-v="${x}" class="${x === v ? "on" : ""}">${esc(l)}</button>`).join("")}</div>`;
      menu.innerHTML = `<div class="sub">${esc(t("Назви акордів"))}</div>
        <div class="row">${seg("simple", [[0, t("Повні: Am7, D5")], [1, t("Прості: Am, D")]], simple() ? 1 : 0)}</div>
        <p class="hint">${esc(t("D5 — пауер-акорд: лише корінь і квінта, без мажору чи мінору. «Прості» покажуть звичайний акорд за тональністю пісні."))}</p>
        <div class="sub">${esc(t("Каподастр"))}</div>
        <div class="row">${seg("capo", [0, 1, 2, 3, 4, 5, 6, 7].map((n) => [n, n ? String(n) : t("без")]), prefs.capo || 0)}</div>
        <p class="hint">${esc(best.share < 0.05 ? t("Акорди показуються так, як їх брати з каподастром на цьому ладу.")
          : best.capo ? t("Порада: з каподастром на {n} ладу {p}% пісні грається без баре.", { n: best.capo, p: Math.round(best.share * 100) })
          : t("Порада: каподастр не потрібен — без нього найзручніше."))}</p>
        <button class="mi" id="ch-recount">${icon("refresh")}${esc(t("Визначити темп і акорди наново"))}</button>`;
      $$(".seg button", menu).forEach((b) => (b.onclick = (e) => {
        e.stopPropagation();
        $$("button", b.parentElement).forEach((x) => x.classList.toggle("on", x === b));
        if (b.parentElement.dataset.k === "capo") { prefs.capo = +b.dataset.v; savePrefs(); }
        else { S.settings.simple_chords = b.dataset.v === "1"; api("save_settings", { simple_chords: S.settings.simple_chords }).catch(() => {}); }
        refresh();
      }));
      $("#ch-recount", menu).onclick = () => { closeMenu(); recount(); };
    });
  }
  $("#a-chords")?.addEventListener("click", () => run([null, null, true], t("Розпізнаю акорди…")));
  const asr = () => asrDialog(data, (lang) => run([null, null, false, lang], t("Розпізнаю слова…")));
  $("#sh-find").onclick = () => lyricsSearch(data, (id) => run([id, null, false], t("Розставляю акорди над текстом…")), asr);
  $("#sh-asr").onclick = asr;
  $("#sh-earlier").onclick = () => run([null, (sheet?.offset || 0) - 0.5, false], t("Зсуваю текст…"));
  $("#sh-later").onclick = () => run([null, (sheet?.offset || 0) + 0.5, false], t("Зсуваю текст…"));
  $("#sh-links").onclick = (e) => {
    e.stopPropagation();
    const q = encodeURIComponent([p.artist, p.track || p.title].filter(Boolean).join(" "));
    openMenu($("#sh-links"), (menu) => {
      menu.innerHTML = `<div class="sub">${esc(t("Відкрити пошук у браузері"))}</div>
        <button class="mi" data-u="https://www.songsterr.com/?pattern=${q}">${icon("tab")}Songsterr<small>${esc(t("таби з програвачем"))}</small></button>
        <button class="mi" data-u="https://www.ultimate-guitar.com/search.php?search_type=title&value=${q}">${icon("notes")}Ultimate Guitar<small>${esc(t("акорди й таби"))}</small></button>`;
      $$("[data-u]", menu).forEach((b) => (b.onclick = () => { closeMenu(); api("open_url", b.dataset.u); }));
    });
  };

  const update = (tm, force = false) => {
    const lt = tm - player.latency(); // що зараз реально чути
    const i = chordIndexAt(list, lt);
    if (i !== cur || force) {
      cur = i;
      drawLane();
      const nowEl = $("#chord-cur"), nextEl = $("#chord-next");
      if (nowEl) {
        nowEl.textContent = i >= 0 ? chordName(list[i][2], semi, flats) : "–";
        nowEl.style.color = i >= 0 ? chordColor(list[i][2]) : "";
        const nx = list[i + 1] || (i < 0 ? list.find((c) => c[0] > lt) : null);
        nextEl.textContent = nx ? `→ ${chordName(nx[2], semi, flats)}` : "";
      }
      $$("#sheet-shapes .shape").forEach((el) => el.classList.toggle("now", i >= 0 && el.dataset.c === list[i][2]));
    }
    // підсвітка рядка / такту і прокрутка листа
    const body = $("#sheet-body");
    if (!body) return;
    let found = null;
    for (const el of body.querySelectorAll("[data-t]")) {
      if (+el.dataset.t <= lt + 0.15) found = el; else break;
    }
    if (found && lt > +found.dataset.e + 4 && !found.classList.contains("bar")) found = null;
    if (found !== activeEl) {
      activeEl?.classList.remove("now");
      found?.classList.add("now");
      activeEl = found;
      if (found && player.playing) {
        const top = found.offsetTop - body.offsetTop - body.clientHeight * 0.35;
        body.scrollTo({ top, behavior: "smooth" });
      }
    }
  };
  requestAnimationFrame(() => drawLane());
  return { update, drawLane };
}

/** Вікно пошуку тексту в LRCLIB. onPick(id) — вибрано варіант. */
async function lyricsSearch(data, onPick, onAsr) {
  const p = data.project;
  const { close } = modal({
    title: t("Знайти текст пісні"),
    wide: true,
    body: `<p class="muted" style="margin:0 0 10px">${esc(t("Пошук у відкритій базі текстів LRCLIB. Відправляється лише рядок пошуку."))}</p>
      <div class="lyr-search"><input id="lyr-q" spellcheck="false" placeholder="${esc(t("Виконавець і назва пісні"))}">
      <button class="btn primary" id="lyr-go">${icon("search")}${esc(t("Шукати"))}</button></div>
      <div id="lyr-res" class="lyr-res"><p class="note">${esc(t("Шукаю…"))}</p></div>
      <p class="muted lyr-asr">${esc(t("Немає в базі (наприклад, ваша власна пісня)?"))} <a href="#" id="lyr-asr">${esc(t("Розпізнати слова з вокалу"))}</a></p>`,
  });
  $("#lyr-asr").onclick = (e) => { e.preventDefault(); close(); onAsr(); };
  const q = $("#lyr-q"), res = $("#lyr-res");
  const fmt = (s) => (s ? fmtTime(s, false) : "");
  const go = async (query) => {
    res.innerHTML = `<p class="note">${esc(t("Шукаю…"))}</p>`;
    const r = await api("lyrics_search", data.id, query).catch((e) => ({ error: e.message }));
    if (r.error) { res.innerHTML = `<p class="note err">${esc(r.error)}</p>`; return; }
    if (!query) q.value = r.query;
    if (!r.results.length) {
      res.innerHTML = `<p class="note">${esc(t("Нічого не знайдено. Допишіть виконавця або перевірте назву."))}</p>`;
      return;
    }
    res.innerHTML = r.results.map((x, i) => {
      const dd = x.duration && p.duration ? Math.abs(x.duration - p.duration) : null;
      return `<button class="lyr-item" data-i="${i}">
        <div><b>${esc(x.artist)} — ${esc(x.track)}</b><small>${esc(x.album || "")}</small><em>${esc(x.preview)}</em></div>
        <div class="lyr-meta">${x.synced ? `<span class="badge ok">${esc(t("з часом рядків"))}</span>` : `<span class="badge">${esc(t("лише текст"))}</span>`}
          <span class="${dd != null && dd > 10 ? "warn" : ""}" title="${esc(t("Тривалість у базі / у вашому файлі"))}">${fmt(x.duration)} / ${fmt(p.duration)}</span></div>
      </button>`;
    }).join("");
    $$(".lyr-item", res).forEach((b) => (b.onclick = () => { close(); onPick(r.results[+b.dataset.i].id); }));
  };
  $("#lyr-go").onclick = () => go(q.value);
  q.onkeydown = (e) => { if (e.key === "Enter") go(q.value); };
  go("");
  setTimeout(() => q.focus(), 50);
}

/** Підтвердження розпізнавання слів: мова й чесний розмір завантаження. */
async function asrDialog(data, onGo) {
  const [en, multi] = await Promise.all([api("asr_status", "en"), api("asr_status", "multi")]).catch(() => [{}, {}]);
  const size = (st) => (st.download_mb ? t("один раз завантажиться модель розпізнавання мови Whisper (≈ {mb} МБ)", { mb: st.download_mb }) : t("вже завантажено"));
  let lang = "en";
  const { root } = modal({
    title: t("Розпізнати слова з вокалу"),
    body: `<p class="muted" style="margin:0 0 12px">${esc(t("Програма прослухає доріжку вокалу й запише слова з часом кожного слова — акорди стануть точно над ними. Усе працює на вашому комп'ютері, пісня нікуди не відправляється."))}</p>
      <div class="asr-langs">
        <label class="asr-lang"><input type="radio" name="asr-lang" value="en" checked><div><b>${esc(t("Англійська"))}</b><small>${esc(t("найточніше для англійських пісень"))} · ${esc(size(en))}</small></div></label>
        <label class="asr-lang"><input type="radio" name="asr-lang" value="multi"><div><b>${esc(t("Інша мова (українська, російська…)"))}</b><small>${esc(t("мову визначить сама, але помилок більше"))} · ${esc(size(multi))}</small></div></label>
      </div>
      <p class="note">${esc(t("Розпізнавання — приблизне: у співі, особливо з гітарним дисторшном, частина слів буде з помилками. Займає 1–3 хвилини (з відеокартою NVIDIA — швидше)."))}</p>`,
    buttons: [
      { label: t("Скасувати"), kind: "ghost" },
      { label: t("Розпізнати"), kind: "primary", icon: "sparkle", fn: () => onGo(lang) },
    ],
  });
  $$("input[name=asr-lang]", root).forEach((r) => (r.onchange = () => (lang = r.value)));
}

/** Прогрес розпізнавання слів у картці листа. */
function sheetProgress(ev) {
  const box = $("#sheet-prog");
  if (!box || S.song?.id !== ev.song_id) return;
  const labels = {
    asr_setup: t("Готую розпізнавання…"),
    asr_model: t("Завантажую модель розпізнавання (один раз)…"),
    asr_vocals: t("Виділяю голос із треку…"),
    asr: t("Розпізнаю слова…"),
    analysis: t("Визначаю темп…"),
    chords: t("Розпізнаю акорди…"),
    lyrics: t("Розставляю акорди над текстом…"),
  };
  box.hidden = false;
  $("#sheet-prog-text").textContent = `${labels[ev.stage] || ""}${ev.pct != null ? ` ${Math.round(ev.pct)}%` : ""}`;
  $("#sheet-prog-bar").style.width = `${ev.pct ?? 5}%`;
}
