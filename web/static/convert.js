/* VidFind — Converter (video, audio and image). Steps: media → outputs → conversion. The URL keeps where the person is:
   /convert (my conversions) · ?new&kind=video|audio|image (choose) · ?path=… (outputs) · ?path=…&view=files (results).
   Batch (several files of the same type): ?batch=new (outputs; the files come from sessionStorage) · ?batch=<id> (results). */
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const CODEC = { orig: "", h264: "H.264", hevc: "H.265", h265: "H.265", av1: "AV1", vp9: "VP9", vp8: "VP8", prores: "ProRes 422",
    mpeg2video: "MPEG-2", mpeg4: "MPEG-4", aac: "AAC", mp3: "MP3", opus: "Opus", flac: "FLAC", pcm: "PCM", ac3: "AC-3", eac3: "E-AC-3" };
  const codec = (c) => CODEC[c] || (String(c).startsWith("pcm_") ? "PCM" : String(c || "").toUpperCase());
  const AFMT = { wav: "WAV 16 bits", wav24: "WAV 24 bits", flac: "FLAC", mp3: "MP3", m4a: "M4A (AAC)", opus: "Opus" };
  const IFMT = { jpg: "JPEG", png: "PNG", webp: "WebP", tiff: "TIFF", avif: "AVIF" };
  const LOSSLESS = ["wav", "wav24", "flac"];
  const KINDS = { video: "cv.video", audio: "cv.audio", image: "cv.image" };
  const kindOf = (spec) => spec.kind || "video";          // old profiles are video ones
  const fmtOf = (spec) => ({ audio: AFMT[spec.fmt], image: IFMT[spec.fmt] })[kindOf(spec)] || spec.cont.toUpperCase();
  const BATCH_KEY = "vf-cv-batch", MAX_BATCH = 50;
  const chosenPaths = () => { try { return JSON.parse(sessionStorage.getItem(BATCH_KEY)) || []; } catch (e) { return []; } };
  const RES = { 4320: "8K", 2160: "4K", 1440: "1440p", 1080: "1080p", 720: "720p", 480: "480p" };

  let S = { page: "home" };
  let poll = null, checkTimer = null, checkSeq = 0, planSeq = 0, dragFrom = null;

  function size(n) {
    if (n == null) return "";
    const units = ["KB", "MB", "GB", "TB"];
    let v = n / 1024, i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return v.toLocaleString(VFI18N.locale(), { maximumFractionDigits: v < 10 ? 1 : 0 }) + " " + units[i];
  }
  const clock = (s) => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s % 60).padStart(2, "0"); };
  const errText = (code) => { const k = "cv.err." + code, s = t(k); return s === k ? t("cv.err.generic", { code }) : s; };

  async function api(url, method, body) {
    const r = await fetch(url, method ? { method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) } : undefined);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || String(r.status));
    return d;
  }
  function fail(e) { const b = $("cv-msg"); b.textContent = errText(e.message); b.className = "alert alert-err"; }
  const clearMsg = () => { $("cv-msg").className = "alert hidden"; };

  // what a setting produces, in the language of the screen
  function describe(spec, tracks) {
    if (kindOf(spec) === "audio") return describeAudio(spec);
    if (kindOf(spec) === "image") return describeImage(spec);
    const out = [spec.cont.toUpperCase()];
    if (spec.vcodec === "orig") out.push(t("cv.copyVideo"));
    else {
      out.push(codec(spec.vcodec));
      out.push(spec.res === "orig" ? t("cv.origSize") : spec.res === "custom" ? spec.w + "×" + spec.h : RES[spec.res]);
      if (spec.fps === "cfr") out.push(t("cv.fpsCfr"));
      else if (spec.fps !== "orig") out.push(spec.fps + " fps");
      if (spec.vcodec !== "prores") out.push(/^\d+$/.test(spec.rate) ? spec.rate + " Mbps" : t("cv.q." + spec.rate));
    }
    if (spec.acodec === "none") out.push(t("cv.noAudio"));
    else {
      out.push(spec.acodec === "orig" ? t("cv.copyAudio") : codec(spec.acodec));
      if (tracks && tracks.length) out.push(t(tracks.length === 1 ? "cv.oneTrack" : "cv.nTracks", { n: tracks.length }) +
        " (" + tracks.map((x) => (x.lang === "und" ? "?" : x.lang.toUpperCase())).join(", ") + ")");
    }
    if (spec.subs && spec.subs !== "none") out.push(t("cv.subsAs." + spec.subs));
    return out.join(" · ");
  }
  function describeAudio(spec) {
    const out = [AFMT[spec.fmt]];
    if (!LOSSLESS.includes(spec.fmt)) out.push(spec.abr + " kbps");
    if (spec.ch !== "orig") out.push(spec.ch === "1" ? "Mono" : t("cv.stereo"));
    if (spec.sr !== "orig" && spec.fmt !== "opus") out.push(spec.sr + " kHz");
    if (spec.track > 1) out.push(t("cv.trackN", { n: spec.track }));
    const start = Number(spec.start) || 0, end = spec.end == null || spec.end === "" ? null : Number(spec.end);
    if (start || end !== null) out.push(t("cv.cut", { from: clock(start), to: end === null ? t("au.toEnd") : clock(end) }));
    if (Number(spec.fade_in) || Number(spec.fade_out)) out.push("fade");
    if (spec.normalize) out.push(spec.normalize + " LUFS");
    return out.join(" · ");
  }
  function describeImage(spec) {
    const out = [IFMT[spec.fmt], spec.res === "orig" ? t("cv.origSize")
      : t("cv.upTo", { size: spec.res === "custom" ? spec.w + "×" + spec.h : spec.res + " px" })];
    if (!["png", "tiff"].includes(spec.fmt)) out.push(t("cv.q." + spec.quality));
    out.push(t("cv.meta." + spec.meta));
    return out.join(" · ");
  }
  const itemName = (x) => x.name || (x.preset ? t("cv.preset." + x.preset) : t("cv.custom"));

  // ── navigation ─────────────────────────────────────────────
  function go(params, replace) {
    const q = new URLSearchParams(params).toString().replace(/=(?=&|$)/g, "");
    history[replace ? "replaceState" : "pushState"](null, "", "/convert" + (q ? "?" + q : ""));
    route();
  }

  async function route() {
    clearTimeout(poll); clearMsg();
    const q = new URLSearchParams(location.search), path = q.get("path"), batch = q.get("batch");
    try {
      if (batch === "new") {
        if (!S.batch || S.batch.id) {
          $("cv-body").innerHTML = `<p class="muted">${t("common.loading")}</p>`;
          if (!(await openBatch(chosenPaths()))) return;
        }
        S.page = "outputs";
      } else if (batch) {
        S = { page: "results", batch: { id: batch }, selected: new Set(), viewer: null, notice: S.notice };
        await loadResults();
      } else if (path) {
        const view = q.get("view") === "files" ? "results" : "outputs";
        if (!S.info || S.path !== path) {
          S = { page: view, path, queue: [], form: null, selected: new Set(), viewer: null, out: null };
          $("cv-body").innerHTML = `<p class="muted">${t("common.loading")}</p>`;
          const [info, mine] = await Promise.all([
            api("/api/convert/source?video_path=" + encodeURIComponent(path)), api("/api/convert/profiles")]);
          S.info = info; S.profiles = mine.profiles; S.out = info.kind;
          await describeProfiles();
        }
        S.page = view;
        if (view === "results") await loadResults();
      } else if (q.has("new")) {
        S = { page: "pick", kind: KINDS[q.get("kind")] ? q.get("kind") : "video", search: "", next: 1, videos: [],
          multi: q.has("multi"), chosen: new Set(q.has("multi") ? chosenPaths() : []) };
        await loadVideos();
      } else {
        S = { page: "home" };
        S.rows = (await api("/api/convert")).conversions;
        if (S.rows.some(active)) poll = setTimeout(route, 4000);
      }
    } catch (e) { $("cv-body").innerHTML = ""; fail(e); return; }
    render();
  }
  const active = (r) => r.state === "queued" || r.state === "running";

  // ── batch ──
  const plan = (items, paths) => api("/api/convert/plan", "POST", { video_paths: paths || S.batch.videos.map((v) => v.video_path), items });
  const queueItems = () => S.queue.map((q) => q.preset ? { preset: q.preset } : { spec: q.spec, name: q.name });

  async function openBatch(paths) {
    S = { page: "outputs", queue: [], form: null };
    if (!paths.length) { go({ new: "", multi: "" }, true); return false; }
    const found = (await api("/api/convert/plan", "POST", { video_paths: paths.slice(0, MAX_BATCH) })).videos;
    if (new Set(found.map((v) => v.kind)).size > 1) throw new Error("mixed_kinds");
    // the screen uses the first readable file as the format reference; each file is checked in the plan
    let info = null, first = null, error = null;
    for (const v of found) {
      try { info = await api("/api/convert/source?video_path=" + encodeURIComponent(v.video_path)); first = v.video_path; break; }
      catch (e) { error = e; }
    }
    if (!info) throw error;
    info.original_tracks = [];
    if (info.audios) info.source = { ...info.source, subs: [], transcripts: [] };
    const profiles = (await api("/api/convert/profiles")).profiles;
    S = { page: "outputs", batch: { videos: found }, path: first, queue: [], form: null, out: info.kind, info, profiles, plan: null };
    await describeProfiles();
    return true;
  }

  async function replan() {
    if (!S.batch) return;
    const mine = ++planSeq, state = S;
    state.plan = null;
    if (!state.queue.length) return;
    try {
      const p = await plan(queueItems());
      if (mine === planSeq && state === S) { S.plan = p; render(); }
    } catch (e) { fail(e); }
  }
  const skips = (errors) => Object.entries(errors).map(([code, n]) => t("cv.skipped", { n, why: errText(code) })).join(" ");

  // each saved profile may or may not apply to this original: the server says
  async function describeProfiles() {
    const fits = S.profiles.filter((p) => S.info.outputs.includes(kindOf(p.spec)));
    if (S.batch) { S.mine = fits; return; }          // in a batch, the plan says what applies to each file
    S.mine = await Promise.all(fits.map(async (p) => {
      try { const c = await api("/api/convert/check", "POST", { video_path: S.path, spec: p.spec }); return { ...p, estimate: c.estimate_bytes }; }
      catch (e) { return { ...p, error: e.message }; }
    }));
  }

  async function loadVideos() {
    const state = S, page = S.next, d = await api("/api/library?" + new URLSearchParams({ kind: S.kind, q: S.search, page, sort: "recent" }));
    if (state !== S) return;                         // the person has already changed type or screen
    S.videos = page === 1 ? d.items : S.videos.concat(d.items);
    S.next = d.page < d.pages ? d.page + 1 : 0;
  }

  async function loadResults() {
    // most recent request first; within it, in the order it was assembled
    // in a batch, in the order the files were chosen
    S.rows = S.batch ? (await api("/api/convert?batch=" + encodeURIComponent(S.batch.id))).conversions.sort((a, b) => a.id - b.id)
      : (await api("/api/convert?video_path=" + encodeURIComponent(S.path))).conversions
        .sort((a, b) => ((b.job_id || 0) - (a.job_id || 0)) || String(b.created_at).localeCompare(String(a.created_at)) || (a.id - b.id));
    S.selected.forEach((id) => { if (!S.rows.some((r) => r.id === id && r.state === "ready")) S.selected.delete(id); });
    clearTimeout(poll);
    if (S.rows.some(active)) poll = setTimeout(async () => {
      try { await loadResults(); render(); } catch (e) { fail(e); }
    }, 2000);
  }

  // ── drawing ────────────────────────────────────────────────
  function render() {
    // on redraw, focus returns to the same control
    const key = document.activeElement && document.activeElement.dataset.k;
    const head = { home: ["cv.home", "cv.homeHelp"], pick: ["cv.pick", "cv.pickHelp"], outputs: ["cv.outputs", "cv.outputsHelp"], results: ["cv.results", "cv.resultsHelp"] }[S.page];
    $("cv-title").textContent = S.batch && S.page !== "pick" ? t(S.page === "results" ? "cv.batch" : "cv.batchOutputs")
      : S.info && S.page === "results" ? S.info.video.name : t(head[0]);
    $("cv-help").textContent = t(S.batch && S.page !== "pick" ? (S.page === "results" ? "cv.batchHelp" : "cv.batchOutputsHelp") : head[1]);
    $("cv-head-actions").innerHTML = S.page === "home"
      ? `<button type="button" class="btn btn-primary" data-act="new" data-k="new">${t("cv.new")}</button>`
      : `<button type="button" class="btn" data-act="home" data-k="home">${t("cv.backHome")}</button>`;
    renderSteps();
    if (S.page === "results") renderResults();
    else $("cv-body").innerHTML = { home: homeHtml, pick: pickHtml, outputs: outputsHtml }[S.page]();
    if (key) { const el = document.querySelector(`[data-k="${CSS.escape(key)}"]`); if (el && !el.disabled) el.focus(); }
  }

  function renderSteps() {
    const n = { pick: 1, outputs: 2, results: 3 }[S.page];
    $("cv-steps").classList.toggle("hidden", !n);
    if (!n) return;
    $("cv-steps").innerHTML = ["cv.stepMedia", "cv.stepOutputs", "cv.stepRun"].map((label, i) => `<li class="${i < n ? "done" : ""}">
      <button type="button" data-act="step" data-n="${i + 1}" data-k="step${i}" ${i + 1 === n ? 'aria-current="step"' : ""} ${i === 0 || (i === 1 && (S.path || S.batch)) || (i === 2 && (S.batch ? S.batch.id : S.path)) || i + 1 === n ? "" : "disabled"}>${i + 1}. ${t(label)}</button></li>`).join("");
  }

  function homeHtml() {
    const groups = new Map();
    S.rows.forEach((r) => { const key = r.batch ? "#" + r.batch : r.play_path; if (!groups.has(key)) groups.set(key, []); groups.get(key).push(r); });
    if (!groups.size) return `<p class="cv-empty muted">${t("cv.homeEmpty")}</p>`;
    return `<ul class="cv-list">${[...groups].map(([path, rows]) => {
      const run = rows.filter(active).length, ready = rows.filter((r) => r.state === "ready").length;
      const batch = rows[0].batch;
      const name = batch ? t("cv.batchName", { n: new Set(rows.map((r) => r.play_path)).size, date: new Date(rows[0].created_at).toLocaleString(VFI18N.locale(), { dateStyle: "short", timeStyle: "short" }) }) : rows[0].video_name;
      return `<li class="cv-item"><div class="cv-name"><b>${esc(name)}</b><span>${esc(t("cv.counts", { ready, running: run }))}</span></div>
        <button type="button" class="btn" data-act="open" ${batch ? `data-batch="${esc(batch)}"` : `data-path="${esc(path)}"`} data-k="open${esc(path)}">${t("cv.open")}</button></li>`;
    }).join("")}</ul>`;
  }

  function pickHtml() {
    const kinds = `<div class="cv-chips" role="group" aria-label="${esc(t("cv.mediaType"))}">${Object.entries(KINDS).map(([k, label]) =>
      `<button type="button" class="btn" data-act="kind" data-kind="${k}" data-k="kind${k}" aria-pressed="${k === S.kind}">${t(label)}</button>`).join("")}</div>`;
    const multi = `<div class="cv-bar cv-multi"><button type="button" class="btn" data-act="multi" data-k="multi" aria-pressed="${S.multi}">${t("cv.multi")}</button>
      ${S.multi ? `<span role="status">${esc(t("cv.chosen", { n: S.chosen.size, max: MAX_BATCH }))}</span>
        <span class="cv-chips"><button type="button" class="btn" data-act="all" data-k="all">${t("cv.selectShown")}</button>
        <button type="button" class="btn btn-primary" data-act="batch" data-k="batch" ${S.chosen.size ? "" : "disabled"}>${t("cv.next")}</button></span>` : ""}</div>`;
    return `${kinds}${multi}<form id="cv-search" role="search"><input type="search" class="input" id="cv-q" data-k="q" value="${esc(S.search)}" placeholder="${esc(t("cv.search"))}" aria-label="${esc(t("cv.search"))}"></form>
      <div class="cv-grid">${S.videos.map((v) => `<button type="button" class="cv-pick" data-act="${S.multi ? "choose" : "open-new"}" ${S.multi ? `aria-pressed="${S.chosen.has(v.video_path)}"` : ""} data-path="${esc(v.video_path)}" data-k="v${esc(v.video_path)}">
        ${S.kind === "audio" ? "" : `<span class="cv-thumb"><img loading="lazy" alt="" src="/api/video/thumbnail?video_path=${encodeURIComponent(v.video_path)}" onerror="this.remove()"></span>`}
        <b>${S.multi && S.chosen.has(v.video_path) ? "✓ " : ""}${esc(v.video_name)}</b></button>`).join("")}</div>
      ${S.videos.length ? "" : `<p class="cv-empty muted">${t("cv.noItems")}</p>`}
      ${S.next ? `<p><button type="button" class="btn" data-act="more" data-k="more">${t("cv.more")}</button></p>` : ""}`;
  }

  function factsOf(src) {
    const tracks = () => src.tracks.map((a) => `${codec(a.codec)}${a.language ? " (" + a.language + ")" : ""}`).join(", ");
    if (src.kind === "image") return [["cv.format", src.ext.toUpperCase()], ["cv.dimensions", `${src.width}×${src.height}`],
      ["cv.location", t(src.gps ? "cv.hasGps" : "cv.noGps")], ["cv.size", size(src.size)]];
    const video = src.kind === "video" ? [["cv.video", `${codec(src.vcodec)} · ${src.width}×${src.height}`], ["fr.label", VFI18N.fpsText(src) || "?"]] : [];
    const subs = src.kind === "video" ? [["cv.subs", subSources().map((x) => x[1]).join(", ") || t("cv.noSubsShort")]] : [];
    return [["cv.container", src.ext.toUpperCase()], ...video, ["cv.audio", src.tracks.length ? tracks() : t("cv.noAudio")],
      ...subs, ["cv.duration", clock(src.duration)], ["cv.size", size(src.size)]];
  }

  // available subtitles: the ones VidFind transcribed and the ones already in the file
  function subSources(burn) {
    const src = S.info.source;
    return [...(src.transcripts || []).map((x) => ["t:" + x.key, t("cv.subTranscript", { lang: x.lang || "?" })]),
      ...(src.subs || []).filter((x) => !burn || x.text).map((x) => ["o" + x.n, t("cv.subOriginal", { n: x.n, lang: x.language || "?" })])];
  }

  function filesHtml() {
    return `<section class="card box cv-orig" aria-labelledby="cv-orig-title">
      <h2 class="section-title" id="cv-orig-title">${esc(t("cv.batchFiles", { n: S.batch.videos.length }))}</h2>
      <ul class="cv-files">${S.batch.videos.map((v, i) => `<li><span>${esc(v.name)}</span>
        <button type="button" class="btn" data-act="unfile" data-i="${i}" data-k="unfile${i}" aria-label="${esc(t("cv.remove", { name: v.name }))}" ${S.batch.videos.length > 1 ? "" : "disabled"}>✕</button></li>`).join("")}</ul></section>`;
  }

  function originalHtml() {
    const src = S.info.source, shown = localStorage.getItem("vf-cv-player") !== "0";
    const url = "/api/video?path=" + encodeURIComponent(S.info.video.play_path);
    const media = src.kind === "image" ? `<img class="cv-video" src="${url}" alt="${esc(S.info.video.name)}">`
      : src.kind === "audio" ? `<audio class="cv-audio" controls preload="metadata" src="${url}"></audio>`
      : `<video class="cv-video" controls preload="metadata" src="${url}"></video>`;
    const toggle = src.kind === "image" ? (shown ? "cv.hideImage" : "cv.showImage") : (shown ? "cv.hidePlayer" : "cv.showPlayer");
    return `<section class="card box cv-orig" aria-labelledby="cv-orig-title">
      <div class="cv-bar"><h2 class="section-title" id="cv-orig-title">${t("cv.original")}</h2>
        <button type="button" class="btn" data-act="player" data-k="player" aria-expanded="${shown}">${t(toggle)}</button></div>
      ${shown ? `${media}<p class="cv-note hidden" id="cv-noplay">${t("cv.noPlay")}</p>` : ""}
      <p><b>${esc(S.info.video.name)}</b></p>
      <dl class="cv-tech">${factsOf(src).map(([k, v]) => `<dt>${t(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
      ${src.fps_mode === "vfr" ? `<p class="cv-warn">${t("fr.warn")} (${t("fr.odd", { n: src.fps_irregular })})</p>` : ""}</section>`;
  }

  function outputsHtml() {
    const inQueue = (p) => S.queue.some((q) => q.preset === p);
    const toggle = S.info.outputs.length > 1 ? `<div class="cv-chips" role="group" aria-label="${esc(t("cv.outputKind"))}">${S.info.outputs.map((k) =>
      `<button type="button" class="btn" data-act="out" data-kind="${k}" data-k="out${k}" aria-pressed="${k === S.out}">${t(k === "video" ? "cv.video" : "cv.audioOnly")}</button>`).join("")}</div>` : "";
    const presets = S.info.presets.filter((p) => kindOf(p.spec) === S.out).map((p) => `<button type="button" class="btn" data-act="preset" data-key="${p.key}" data-k="preset${p.key}"
      ${(p.error && !S.batch) || inQueue(p.key) ? "disabled" : ""} title="${esc(p.error && !S.batch ? errText(p.error) : describe(p.spec, p.spec.acodec === "none" ? [] : S.info.original_tracks))}">+ ${t("cv.preset." + p.key)}</button>`).join("");
    const saved = S.mine.filter((p) => kindOf(p.spec) === S.out);
    const mine = saved.length ? `<h3 class="cv-note">${t("cv.mine")}</h3><ul class="cv-list">${saved.map((p) => `<li class="cv-item">
      <div class="cv-name"><b>${esc(p.name)}</b><span class="${p.error ? "cv-warn" : ""}">${esc(p.error ? errText(p.error) : describe(p.spec) + (S.batch ? "" : " · ~" + size(p.estimate)))}</span></div>
      <button type="button" class="btn" data-act="use" data-id="${p.id}" data-k="use${p.id}" ${p.error ? "disabled" : ""}>+ ${t("cv.use")}</button>
      <button type="button" class="btn" data-act="edit" data-id="${p.id}" data-k="edit${p.id}">${t("common.edit")}</button>
      <button type="button" class="btn btn-danger" data-act="drop" data-id="${p.id}" data-k="drop${p.id}">${t("common.delete")}</button></li>`).join("")}</ul>` : "";
    const queue = S.queue.map((q, i) => `<li class="cv-item" draggable="true" data-i="${i}">
      <span aria-hidden="true">≡</span><b>${i + 1}</b>
      <div class="cv-name"><b>${esc(itemName(q))}</b><span>${esc(describe(q.spec, q.spec.acodec === "none" ? [] : q.tracks || S.info.original_tracks))}${S.batch ? "" : " · ~" + size(q.estimate)}</span>
        ${S.batch && S.plan && S.plan.items[i] ? `<span>${esc(t("cv.fits", { n: S.plan.items[i].fits, total: S.batch.videos.length, size: size(S.plan.items[i].estimate_bytes) }))}</span>
          <span class="cv-warn">${esc(skips(S.plan.items[i].errors))}</span>` : ""}</div>
      <button type="button" class="btn" data-act="up" data-i="${i}" data-k="up${i}" aria-label="${esc(t("cv.moveUp", { name: itemName(q) }))}" ${i ? "" : "disabled"}>↑</button>
      <button type="button" class="btn" data-act="down" data-i="${i}" data-k="down${i}" aria-label="${esc(t("cv.moveDown", { name: itemName(q) }))}" ${i < S.queue.length - 1 ? "" : "disabled"}>↓</button>
      <button type="button" class="btn" data-act="remove" data-i="${i}" data-k="remove${i}" aria-label="${esc(t("cv.remove", { name: itemName(q) }))}">✕</button></li>`).join("");
    const planned = S.plan ? S.plan.items : [];
    const total = S.batch ? planned.reduce((a, x) => a + x.estimate_bytes, 0) : S.queue.reduce((a, q) => a + q.estimate, 0);
    const files = S.batch ? planned.reduce((a, x) => a + x.fits, 0) : S.queue.length;
    const summary = !S.queue.length ? t("cv.keeps") : !S.batch ? t("cv.total", { size: size(total) })
      : S.sending || (S.plan ? t("cv.batchTotal", { n: files, size: size(total) }) : t("cv.checking"));
    return `<div class="cv-cols">${S.batch ? filesHtml() : originalHtml()}
      <section class="cv-out" aria-labelledby="cv-out-title"><h2 class="section-title" id="cv-out-title">${t("cv.toMake")}</h2>
        ${toggle}
        <div class="cv-chips">${presets}
          <button type="button" class="btn" data-act="custom" data-k="custom" aria-expanded="${!!S.form}">${t("cv.custom")}…</button></div>
        ${mine}
        ${S.form ? { video: formHtml, audio: audioFormHtml, image: imageFormHtml }[S.out]() : ""}
        ${S.queue.length ? `<ol class="cv-list" aria-label="${esc(t("cv.order"))}">${queue}</ol>` : `<p class="cv-empty muted">${t("cv.queueEmpty")}</p>`}
        <div class="cv-bar"><span class="muted" role="status">${esc(summary)}</span>
          <button type="button" class="btn btn-primary" data-act="start" data-k="start" ${S.queue.length && files && !S.busy ? "" : "disabled"}>${t("cv.start")}</button></div>
      </section></div>`;
  }

  // ── custom settings ────────────────────────────────────────
  const tracksNow = () => S.form.tracks || S.info.original_tracks;

  // fields of a form: select, text and number bound to S.form.spec
  function fields() {
    const x = S.form.spec;
    const sel = (key, label, pairs, off) => `<label>${esc(label)}<select class="select" data-f="${key}" data-k="f-${key}" ${off ? "disabled" : ""}>${pairs.map(([v, l, no]) =>
      `<option value="${v}" ${String(x[key]) === String(v) ? "selected" : ""} ${no ? "disabled" : ""}>${esc(l)}</option>`).join("")}</select></label>`;
    const num = (key, label, extra) => `<label>${esc(label)}<input type="number" class="input" data-f="${key}" data-k="f-${key}" value="${x[key] ?? ""}" ${extra || 'min="64" step="2"'}></label>`;
    const time = (key, label, hint) => `<label>${esc(label)}<input type="text" class="input" data-time="${key}" data-k="f-${key}" value="${x[key] == null ? "" : clock(x[key])}" placeholder="${esc(hint)}"></label>`;
    return { sel, num, time };
  }
  const group = (legend, body) => `<fieldset><legend>${legend}</legend><div class="cv-fields">${body}</div></fieldset>`;

  function customBox(body) {
    const f = S.form;
    return `<div class="card box cv-custom" role="group" aria-labelledby="cv-form-title">
      <h3 class="section-title" id="cv-form-title">${t(f.id ? "cv.editProfile" : "cv.customProfile")}</h3>
      ${body}
      <div id="cv-check" role="status">${checkHtml()}</div>
      <label>${t("cv.profileName")}<input type="text" class="input" id="cv-pname" data-k="pname" maxlength="60" value="${esc(f.name)}"></label>
      <div class="cv-chips">
        <button type="button" class="btn btn-primary" data-act="add" data-k="add" ${f.check && !f.check.error ? "" : "disabled"}>${t("cv.addToList")}</button>
        <button type="button" class="btn" data-act="save" data-k="save" ${canSave() ? "" : "disabled"}>${t(f.id ? "cv.saveChanges" : "cv.saveProfile")}</button>
        <button type="button" class="btn" data-act="custom" data-k="cancel">${t("common.cancel")}</button></div></div>`;
  }

  function audioFormHtml() {
    const x = S.form.spec, src = S.info.source, { sel, num, time } = fields();
    const lossy = !LOSSLESS.includes(x.fmt);
    const output = sel("fmt", t("cv.format"), Object.entries(AFMT))
      + (src.tracks.length > 1 && !S.batch ? sel("track", t("cv.sourceTrack"), src.tracks.map((a, i) => [i + 1, `${i + 1} · ${a.language || codec(a.codec)}`])) : "")
      + sel("abr", t("cv.abr"), ["96", "128", "192", "256", "320"].map((v) => [v, v + " kbps"]), !lossy)
      + sel("ch", t("cv.ch"), [["orig", t("cv.asOriginal")], ["2", t("cv.stereo")], ["1", "Mono"]])
      + sel("sr", t("cv.sr"), [["orig", t("cv.asOriginal")], ["44.1", "44.1 kHz"], ["48", "48 kHz"], ["96", "96 kHz", x.fmt === "mp3"]], x.fmt === "opus");
    const adjust = time("start", t("au.start"), "0:00") + time("end", t("au.end"), t("au.toEnd"))
      + num("fade_in", t("au.fadeIn"), 'min="0" max="30" step="0.5"') + num("fade_out", t("au.fadeOut"), 'min="0" max="30" step="0.5"')
      + sel("normalize", t("au.normalize"), [["", t("au.norm.none")], ["-23", "-23 LUFS · TV"], ["-16", "-16 LUFS · podcast"], ["-14", "-14 LUFS · streaming"]]);
    return customBox(group(t("cv.output"), output) + group(t("au.adjust"), adjust) + `<p class="cv-note">${t("cv.adjustHelp")}</p>`);
  }

  function imageFormHtml() {
    const x = S.form.spec, { sel, num } = fields();
    const output = sel("fmt", t("cv.format"), S.info.formats.map((f) => [f, IFMT[f]]))
      + sel("res", t("cv.maxSize"), [["orig", t("cv.origSize")], ...["3840", "2560", "1920", "1280", "640"].map((v) => [v, v + " px"]), ["custom", t("cv.otherRes")]])
      + (x.res === "custom" ? num("w", t("cv.width"), 'min="16" step="1"') + num("h", t("cv.height"), 'min="16" step="1"') : "")
      + sel("quality", t("cv.quality"), [["high", t("cv.q.high")], ["balanced", t("cv.q.balanced")], ["economy", t("cv.q.economy")]], ["png", "tiff"].includes(x.fmt))
      + (x.fmt === "jpg" ? sel("bg", t("cv.bg"), [["white", t("cv.white")], ["black", t("cv.black")]]) : "");
    const meta = sel("meta", t("cv.metadata"), ["keep", "nogps", "none"].map((v) => [v, t("cv.meta." + v)]));
    return customBox(group(t("cv.output"), output) + group(t("cv.privacy"), meta) + `<p class="cv-note">${t("cv.imageHelp")}</p>`);
  }

  function formHtml() {
    const f = S.form, x = f.spec, src = S.info.source, ok = S.info.compat[x.cont], { sel, num } = fields();
    const fits = (list, v, label) => [v, list.includes(v) ? label : label + " — " + t("cv.notIn", { cont: x.cont.toUpperCase() }), !list.includes(v)];
    const copy = x.vcodec === "orig", mute = x.acodec === "none", keep = x.acodec === "orig";
    const burn = x.subs === "burn";
    const video = sel("vcodec", t("cv.vcodec"), ["orig", "h264", "h265", "av1", "vp9", "prores"].map((c) => fits(burn ? ok.video.filter((v) => v !== "orig") : ok.video, c,
        c === "orig" ? (S.batch ? t("cv.copyVideo") : t("cv.keepCodec", { codec: codec(src.vcodec) })) : codec(c))))
      + sel("res", t("cv.res"), [["orig", S.batch ? t("cv.origSize") : t("cv.keepRes", { h: src.height })], ...["4320", "2160", "1440", "1080", "720", "480"].map((r) => [r, RES[r]]), ["custom", t("cv.otherRes")]], copy)
      + (!copy && x.res === "custom" ? num("w", t("cv.width")) + num("h", t("cv.height")) : "")
      + sel("fps", t("cv.fps"), [["orig", t("cv.fpsKeep")], ["cfr", t("cv.fpsCfr")], ...["24", "25", "30", "50", "60"].map((v) => [v, v])], copy)
      + sel("rate", t("cv.rate"), [["high", t("cv.q.high")], ["balanced", t("cv.q.balanced")], ["economy", t("cv.q.economy")], ...["4", "8", "16", "50"].map((v) => [v, v + " Mbps"])], copy || x.vcodec === "prores");
    const audio = sel("acodec", t("cv.acodec"), ["orig", "aac", "mp3", "opus", "flac", "pcm", "none"].map((c) => fits(ok.audio.concat(c === "orig" ? ["orig"] : []), c, c === "orig" ? t("cv.asOriginal") : c === "none" ? t("cv.noAudio") : codec(c))))
      + sel("abr", t("cv.abr"), ["96", "128", "192", "256", "320"].map((v) => [v, v + " kbps"]), keep || mute || x.acodec === "flac" || x.acodec === "pcm")
      + sel("ch", t("cv.ch"), [["orig", t("cv.asOriginal")], ["2", t("cv.stereo")], ["1", "Mono"]], keep || mute)
      + sel("sr", t("cv.sr"), [["orig", t("cv.asOriginal")], ["44.1", "44.1 kHz"], ["48", "48 kHz"], ["96", "96 kHz"]], keep || mute || x.acodec === "opus");
    const sources = S.batch ? [] : [...src.tracks.map((a, i) => ["o" + a.n, t("cv.fromOriginal", { n: i + 1 })]), ...S.info.audios.map((a) => ["a" + a.id, t("cv.fromArchive", { name: a.name })])];
    const langs = ["pt", "en", "es", "und"];
    const list = tracksNow();
    const tracks = mute || !sources.length ? "" : `<fieldset><legend>${t("cv.tracks")}</legend>
      ${list.map((tr, i) => `<div class="cv-track"><b>${i + 1}</b>
        <label class="origin">${t("cv.origin")}<select class="select" data-track="${i}" data-field="src" data-k="ts${i}">${sources.map(([v, l]) => `<option value="${v}" ${v === tr.src ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
        <label class="lang">${t("cv.lang")}<select class="select" data-track="${i}" data-field="lang" data-k="tl${i}">${langs.map((l) => `<option value="${l}" ${l === tr.lang ? "selected" : ""}>${t("cv.lang." + l)}</option>`).join("")}</select></label>
        <label class="delay">${t("cv.delay")}<input type="number" class="input" step="50" data-track="${i}" data-field="delay" data-k="td${i}" value="${tr.delay}"></label>
        <button type="button" class="btn" data-act="tdef" data-i="${i}" data-k="tdef${i}" aria-pressed="${!i}">${i ? t("cv.makeDefault") : "★ " + t("cv.default")}</button>
        <button type="button" class="btn" data-act="tup" data-i="${i}" data-k="tup${i}" aria-label="${esc(t("cv.moveUp", { name: t("cv.trackN", { n: i + 1 }) }))}" ${i ? "" : "disabled"}>↑</button>
        <button type="button" class="btn" data-act="tdown" data-i="${i}" data-k="tdown${i}" aria-label="${esc(t("cv.moveDown", { name: t("cv.trackN", { n: i + 1 }) }))}" ${i < list.length - 1 ? "" : "disabled"}>↓</button>
        <button type="button" class="btn" data-act="tdel" data-i="${i}" data-k="tdel${i}" aria-label="${esc(t("cv.remove", { name: t("cv.trackN", { n: i + 1 }) }))}">✕</button></div>`).join("")}
      <button type="button" class="btn" data-act="tadd" data-k="tadd" ${list.length >= S.info.max_tracks ? "disabled" : ""}>+ ${t("cv.addTrack")}</button>
      <p class="cv-note">${t("cv.tracksHelp")}</p></fieldset>`;
    return customBox(group(t("cv.output"), sel("cont", t("cv.container"), ["mp4", "mkv", "mov", "webm"].map((c) => [c, c.toUpperCase()])))
      + group(t("cv.video"), video) + `<p class="cv-note">${t("cv.fpsHelp")}</p>` + group(t("cv.audio"), audio) + tracks + subsHtml());
  }

  function subsHtml() {
    const x = S.form.spec, { sel } = fields(), burn = x.subs === "burn", list = subSources(burn), src = S.info.source;
    const general = burn ? [["auto", t("cv.subAuto")]] : [["all", t("cv.subAll")]];
    if (S.batch || (src.subs || []).length) general.push(["orig", t(burn ? "cv.subFirstOriginal" : "cv.subOnlyOriginal")]);
    const none = !S.batch && !subSources().length;
    let body = sel("subs", t("cv.subsMode"), [["none", t("cv.subs.none")], ["embed", t("cv.subs.embed"), none], ["burn", t("cv.subs.burn"), none]]);
    if (x.subs !== "none") body += sel("sub_src", t("cv.subSrc"), [...general, ...list]);
    if (burn) body += sel("sub_size", t("cv.subSize"), ["small", "medium", "large"].map((v) => [v, t("cv.size." + v)]))
      + sel("sub_color", t("cv.subColor"), [["white", t("cv.white")], ["yellow", t("cv.yellow")]])
      + sel("sub_bg", t("cv.subBg"), [["outline", t("cv.outline")], ["box", t("cv.box")]])
      + sel("sub_pos", t("cv.subPos"), [["bottom", t("cv.bottom")], ["top", t("cv.top")]]);
    return group(t("cv.subs"), body) + `<p class="cv-note">${t(none ? "cv.noSubsHelp" : S.batch ? "cv.subBatchHelp" : "cv.subHelp")}</p>`;
  }

  // the profile only stores the format; "nothing changes" on this original does not prevent saving
  const canSave = () => { const f = S.form; return !!f.name.trim() && !!f.check && (!f.check.error || f.check.error === "nothing_changes"); };

  function checkHtml() {
    const f = S.form, c = f.check;
    if (!c) return `<p class="cv-note">${t("cv.checking")}</p>`;
    if (c.error) return `<p class="cv-warn">${esc(errText(c.error))}</p>`;
    if (S.batch) {
      return `<p>${esc(describe(c.spec))} · ${esc(t("cv.fits", { n: c.fits, total: S.batch.videos.length, size: size(c.estimate_bytes) }))}</p>
        <p class="cv-warn">${esc(skips(c.errors))}</p>`;
    }
    if (S.out !== "video") {
      return `<p>${esc(t("cv.willMake", { what: describe(c.spec), size: size(c.estimate_bytes) }))}</p>
        <p class="cv-note">${esc([c.playable ? "" : t("cv.n.download"), S.info.source.animated ? t("cv.n.animated") : "",
          c.spec.fmt === "tiff" && c.spec.meta !== "none" ? t("cv.n.tiffMeta") : ""].filter(Boolean).join(" "))}</p>`;
    }
    const notes = [c.copy_video ? t("cv.n.copy") : "", c.spec.subs === "embed" ? t("cv.n.embed") : c.spec.subs === "burn" ? t("cv.n.burn") : "", c.upscale ? t("cv.n.upscale") : "", c.playable ? "" : t("cv.n.download"),
      f.spec.acodec !== "none" && tracksNow().length > 1 ? t("cv.n.tracks") : ""].filter(Boolean).join(" ");
    return `<p>${esc(t("cv.willMake", { what: describe(c.spec, c.spec.acodec === "none" ? [] : tracksNow()), size: size(c.estimate_bytes) }))}</p><p class="cv-note">${esc(notes)}</p>`;
  }

  function changed() {       // fixes what the container does not accept and asks the server
    const f = S.form, x = f.spec;
    if (S.out === "video") {
      if (x.subs === "burn" && x.sub_src === "all") x.sub_src = "auto";
      if (x.subs === "embed" && x.sub_src === "auto") x.sub_src = "all";
      fixVideo(x);
    }
    if (x.fmt === "mp3" && x.sr === "96") x.sr = "orig";
    f.check = null;
    render();
    clearTimeout(checkTimer);
    const seq = ++checkSeq;
    checkTimer = setTimeout(async () => {
      let res;
      try {
        if (S.batch) {                               // checked on every file
          const item = (await plan([{ spec: x }])).items[0];
          res = item.fits ? item : { error: Object.keys(item.errors)[0] };
        } else res = await api("/api/convert/check", "POST", { video_path: S.path, spec: x, tracks: f.tracks });
      }
      catch (e) { res = { error: e.message }; }
      if (seq === checkSeq && S.form === f) { f.check = res; render(); }
    }, 250);
  }
  function fixVideo(x) {
    const ok = S.info.compat[x.cont];
    if (!ok.video.includes(x.vcodec) || (x.subs === "burn" && x.vcodec === "orig")) x.vcodec = ok.video.find((c) => c !== "orig");
    if (x.acodec !== "none" && x.acodec !== "orig" && !ok.audio.includes(x.acodec)) x.acodec = ok.audio.find((c) => c !== "orig");
    // copying the audio does not work if some track (from the original or the archive) does not fit the container
    const external = tracksNow().some((tr) => { const a = S.info.audios.find((y) => "a" + y.id === tr.src); return a && !a.copy.includes(x.cont); });
    if (x.acodec === "orig" && (!ok.audio.includes("orig") || external)) x.acodec = ok.audio.find((c) => c !== "orig");
  }
  function editTracks(fn) { const list = tracksNow().map((x) => ({ ...x })); fn(list); S.form.tracks = list; changed(); }

  // what actually came out; with non-square pixels (DVD) the displayed width differs from the stored one
  const outputText = (i) => [`${i.width}×${i.height}` + (i.display_width && i.display_width !== i.width ? ` (${i.display_width}×${i.height})` : ""),
    VFI18N.fpsText(i)].filter(Boolean).join(" · ");

  // ── results ────────────────────────────────────────────────
  function renderResults() {
    if (!$("cv-rows")) $("cv-body").innerHTML = `<p class="muted" id="cv-status" role="status"></p><progress class="cv-progress hidden" id="cv-total" max="100"></progress><div id="cv-viewer"></div><ul class="cv-list" id="cv-rows"></ul><p class="cv-chips" id="cv-actions" style="margin-top:12px"></p>`;
    const running = S.rows.some(active);
    const count = (state) => S.rows.filter((r) => r.state === state).length;
    $("cv-status").textContent = !S.rows.length ? t("cv.noResults") : S.batch
      ? [t("cv.batchCount", { n: count("ready"), total: S.rows.length }), count("failed") ? t("cv.batchFailed", { n: count("failed") }) : "", S.notice || ""].filter(Boolean).join(" · ")
      : t(running ? "cv.running" : "cv.allDone");
    const bar = $("cv-total");
    bar.classList.toggle("hidden", !(S.batch && running));
    bar.value = S.rows.reduce((a, r) => a + (r.state === "ready" ? 100 : r.state === "running" ? r.progress : 0), 0) / (S.rows.length || 1);
    bar.setAttribute("aria-label", t("cv.batchProgress"));
    const file = (r, dl) => `/api/convert/${r.id}/file${dl ? "?download=1" : ""}`;
    $("cv-rows").innerHTML = S.rows.map((r) => {
      const name = S.batch ? r.video_name + " — " + itemName(r) : itemName(r), ready = r.state === "ready";
      return `<li class="cv-item">
        <input type="checkbox" data-sel="${r.id}" data-k="sel${r.id}" aria-label="${esc(t("cv.select", { name }))}" ${S.selected.has(r.id) ? "checked" : ""} ${ready ? "" : "disabled"}>
        <div class="cv-name"><b>${esc(name)}</b><span>${esc(describe(r.spec, r.tracks))} · ${ready ? size(r.size_bytes) : "~" + size(r.estimate_bytes)}</span>
          ${ready && r.info && r.info.width ? `<span>${esc(outputText(r.info))}</span>` : ""}
          ${r.error ? `<span class="cv-err">${esc(VFI18N.serverText(r.error).slice(-200))}</span>` : ""}
          ${r.state === "running" ? `<progress class="cv-progress" max="100" value="${r.progress}" aria-label="${esc(name)}"></progress>` : ""}</div>
        <span class="cv-state ${r.state}">${t("cv.st." + r.state)}${r.state === "running" ? " " + Math.round(r.progress) + "%" : ""}${ready && !r.playable ? " · " + t("cv.onlyDownload") : ""}</span>
        ${ready && r.playable ? `<button type="button" class="btn" data-act="watch" data-id="${r.id}" data-k="watch${r.id}">${t({ audio: "cv.listen", image: "cv.view" }[kindOf(r.spec)] || "vf.watch")}</button>` : ""}
        ${ready ? `<a class="btn" href="${file(r, true)}" download data-k="dl${r.id}">${t("vp.download")}</a>` : ""}
        ${r.can_delete && r.state !== "running" ? `<button type="button" class="btn btn-danger" data-act="del" data-id="${r.id}" data-k="del${r.id}" aria-label="${esc(t("common.delete") + " " + name)}">${t("common.delete")}</button>` : ""}</li>`;
    }).join("");
    $("cv-actions").innerHTML = `<button type="button" class="btn" data-act="dlsel" data-k="dlsel" ${S.selected.size ? "" : "disabled"}>${t("cv.downloadSel", { n: S.selected.size })}</button>
      ${S.batch ? `<button type="button" class="btn" data-act="selready" data-k="selready" ${count("ready") ? "" : "disabled"}>${t("cv.selectReady")}</button>
        <button type="button" class="btn btn-danger" data-act="stop" data-k="stop" ${running ? "" : "disabled"}>${t("cv.cancelRest")}</button>`
      : `<button type="button" class="btn" data-act="another" data-k="another">${t("cv.addOutputs")}</button>`}`;
    // the preview stays outside the list: progress updates do not restart the video
    const box = $("cv-viewer"), row = S.rows.find((r) => r.id === S.viewer);
    if (!row) box.innerHTML = "";
    else if (box.dataset.id !== String(row.id) || !box.firstChild) {
      box.innerHTML = `<div class="cv-bar"><b>${esc(itemName(row))}</b><button type="button" class="btn" data-act="close" data-k="close">${t("common.close")}</button></div>
        ${kindOf(row.spec) === "image" ? `<img class="cv-video" src="${file(row)}" alt="${esc(itemName(row))}">`
          : kindOf(row.spec) === "audio" ? `<audio class="cv-audio" controls autoplay src="${file(row)}"></audio>`
          : `<video controls autoplay src="${file(row)}"></video>`}`;
    }
    box.dataset.id = row ? row.id : "";
  }

  // ── events ─────────────────────────────────────────────────
  const item = (extra) => ({ preset: null, name: "", tracks: null, ...extra });

  const ACTIONS = {
    new: () => go({ new: "" }),
    kind: (el) => go({ new: "", kind: el.dataset.kind }, true),
    out: (el) => { S.out = el.dataset.kind; S.form = null; render(); },
    home: () => go({}),
    step: (el) => go(el.dataset.n === "1" ? { new: "", kind: S.info ? S.info.kind : S.kind || "video", ...(S.batch ? { multi: "" } : {}) }
      : S.batch ? { batch: el.dataset.n === "2" ? "new" : S.batch.id }
      : el.dataset.n === "2" ? { path: S.path } : { path: S.path, view: "files" }),
    open: (el) => go(el.dataset.batch ? { batch: el.dataset.batch } : { path: el.dataset.path, view: "files" }),
    multi: () => { S.multi = !S.multi; S.chosen.clear(); render(); },
    choose: (el) => {
      const path = el.dataset.path;
      if (S.chosen.has(path)) S.chosen.delete(path); else if (S.chosen.size < MAX_BATCH) S.chosen.add(path);
      render();
    },
    all: () => { S.videos.forEach((v) => { if (S.chosen.size < MAX_BATCH) S.chosen.add(v.video_path); }); render(); },
    batch: () => { sessionStorage.setItem(BATCH_KEY, JSON.stringify([...S.chosen])); S = { page: "home" }; go({ batch: "new" }); },
    unfile: async (el) => {
      S.batch.videos.splice(Number(el.dataset.i), 1);
      sessionStorage.setItem(BATCH_KEY, JSON.stringify(S.batch.videos.map((v) => v.video_path)));
      render(); await replan(); if (S.form) changed();
    },
    selready: () => { S.rows.forEach((r) => { if (r.state === "ready") S.selected.add(r.id); }); renderResults(); },
    stop: async () => {
      if (!confirm(t("cv.confirmCancel"))) return;
      const jobs = [...new Set(S.rows.filter((r) => active(r) && r.job_id).map((r) => r.job_id))];
      for (const id of jobs) await fetch(`/api/jobs/${id}/cancel`, { method: "POST" });
      await loadResults(); render(); $("cv-title").focus();
    },
    "open-new": (el) => go({ path: el.dataset.path }),
    more: async () => { await loadVideos(); render(); },
    player: () => { localStorage.setItem("vf-cv-player", localStorage.getItem("vf-cv-player") === "0" ? "1" : "0"); render(); },
    preset: (el) => { const p = S.info.presets.find((x) => x.key === el.dataset.key); S.queue.push(item({ preset: p.key, spec: p.spec, estimate: p.estimate_bytes })); render(); return replan(); },
    use: (el) => { const p = S.mine.find((x) => x.id === Number(el.dataset.id)); S.queue.push(item({ name: p.name, spec: p.spec, estimate: p.estimate })); render(); return replan(); },
    custom: () => { if (S.form) { S.form = null; render(); } else { S.form = { id: null, name: "", spec: { ...S.info.bases[S.out] }, tracks: null }; changed(); } },
    edit: (el) => { const p = S.mine.find((x) => x.id === Number(el.dataset.id)); S.form = { id: p.id, name: p.name, spec: { ...S.info.bases[S.out], ...p.spec }, tracks: null }; changed(); },
    drop: async (el) => {
      const p = S.mine.find((x) => x.id === Number(el.dataset.id));
      if (!confirm(t("cv.confirmProfile", { name: p.name }))) return;
      await api("/api/convert/profiles/" + p.id, "DELETE");
      S.profiles = S.profiles.filter((x) => x.id !== p.id); S.mine = S.mine.filter((x) => x.id !== p.id); render();
    },
    add: () => { const f = S.form; S.queue.push(item({ name: f.name.trim(), spec: f.check.spec, tracks: f.tracks, estimate: f.check.estimate_bytes })); S.form = null; render(); return replan(); },
    save: async () => {
      const f = S.form;
      await api("/api/convert/profiles" + (f.id ? "/" + f.id : ""), f.id ? "PATCH" : "POST", { name: f.name.trim(), spec: f.spec });
      S.profiles = (await api("/api/convert/profiles")).profiles; await describeProfiles(); S.form = null; render();
    },
    up: (el) => move(Number(el.dataset.i), -1),
    down: (el) => move(Number(el.dataset.i), 1),
    remove: (el) => { S.queue.splice(Number(el.dataset.i), 1); render(); return replan(); },
    tadd: () => editTracks((l) => l.push({ src: S.info.audios.length ? "a" + S.info.audios[0].id : "o1", lang: "und", delay: 0 })),
    tdel: (el) => editTracks((l) => l.splice(Number(el.dataset.i), 1)),
    tdef: (el) => editTracks((l) => l.unshift(...l.splice(Number(el.dataset.i), 1))),
    tup: (el) => editTracks((l) => { const i = Number(el.dataset.i); [l[i - 1], l[i]] = [l[i], l[i - 1]]; }),
    tdown: (el) => editTracks((l) => { const i = Number(el.dataset.i); [l[i + 1], l[i]] = [l[i], l[i + 1]]; }),
    start: async () => {
      if (S.batch) return startBatch();
      S.busy = true; render();
      try {
        await api("/api/convert", "POST", { video_path: S.path, items: S.queue.map((q) => q.preset ? { preset: q.preset } : { spec: q.spec, tracks: q.tracks, name: q.name }) });
        S.queue = []; go({ path: S.path, view: "files" });
      } finally { S.busy = false; if (S.page === "outputs") render(); }
    },
    watch: (el) => { S.viewer = Number(el.dataset.id); renderResults(); $("cv-viewer").scrollIntoView({ block: "nearest" }); },
    close: () => { S.viewer = null; renderResults(); },
    another: () => go({ path: S.path }),
    del: async (el) => {
      if (!confirm(t("cv.confirmDelete"))) return;
      await api("/api/convert/" + el.dataset.id, "DELETE");
      if (S.viewer === Number(el.dataset.id)) S.viewer = null;
      await loadResults(); render(); $("cv-title").focus();
    },
    dlsel: () => [...S.selected].forEach((id, i) => setTimeout(() => {
      const a = document.createElement("a"); a.href = `/api/convert/${id}/file?download=1`; a.download = ""; document.body.append(a); a.click(); a.remove();
    }, i * 700)),
  };
  function move(i, step) { const [x] = S.queue.splice(i, 1); S.queue.splice(i + step, 0, x); render(); return replan(); }

  // one request per file: those the plan refused are left out, and one failure does not bring down the others
  async function startBatch() {
    const state = S, id = Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");
    state.busy = true;
    try {
      const items = queueItems(), found = await plan(items);
      const todo = found.videos.map((v) => ({ path: v.video_path, items: items.filter((_, i) => !v.errors[i]) })).filter((v) => v.items.length);
      let sent = 0, failed = 0, last = null;
      for (const [i, v] of todo.entries()) {
        state.sending = t("cv.sending", { n: i + 1, total: todo.length });
        if (S === state) render();
        try { await api("/api/convert", "POST", { video_path: v.path, items: v.items, batch: id }); sent++; }
        catch (e) { failed++; last = e; }
      }
      if (!sent) throw last || new Error("no_items");
      if (S !== state) return;
      S.notice = failed ? t("cv.notSent", { n: failed, why: errText(last.message) }) : "";
      go({ batch: id });
    } finally { state.busy = false; state.sending = ""; if (S === state) render(); }
  }

  const root = document.querySelector(".container");
  root.addEventListener("click", async (e) => {
    const el = e.target.closest("[data-act]");
    if (!el || el.disabled) return;
    clearMsg();
    try { await ACTIONS[el.dataset.act](el); } catch (err) { fail(err); }
  });
  root.addEventListener("change", (e) => {
    const el = e.target;
    if (el.dataset.f) { S.form.spec[el.dataset.f] = el.type === "number" ? Number(el.value) : el.value; changed(); }
    else if (el.dataset.time) {          // "1:02.5", "62.5" or empty
      const text = el.value.trim().replace(",", ".");
      const secs = text ? text.split(":").reduce((sum, part) => sum * 60 + Number(part), 0) : null;
      S.form.spec[el.dataset.time] = Number.isNaN(secs) ? text : secs; changed();
    }
    else if (el.dataset.track !== undefined) editTracks((l) => { l[Number(el.dataset.track)][el.dataset.field] = el.dataset.field === "delay" ? Number(el.value) || 0 : el.value; });
    else if (el.dataset.sel) { const id = Number(el.dataset.sel); el.checked ? S.selected.add(id) : S.selected.delete(id); renderResults(); document.querySelector(`[data-k="sel${id}"]`).focus(); }
  });
  root.addEventListener("input", (e) => {
    if (e.target.id !== "cv-pname") return;
    S.form.name = e.target.value;
    root.querySelector('[data-act="save"]').disabled = !canSave();
  });
  root.addEventListener("submit", async (e) => {
    if (e.target.id !== "cv-search") return;
    e.preventDefault();
    S.search = $("cv-q").value; S.next = 1;
    try { await loadVideos(); render(); } catch (err) { fail(err); }
  });
  // the player reports when the browser cannot open the original
  root.addEventListener("error", (e) => { if (e.target.closest && e.target.closest(".cv-orig") && $("cv-noplay")) $("cv-noplay").classList.remove("hidden"); }, true);
  root.addEventListener("dragstart", (e) => { const li = e.target.closest && e.target.closest("li[data-i]"); if (li) { dragFrom = Number(li.dataset.i); e.dataTransfer.setData("text/plain", ""); } });
  root.addEventListener("dragover", (e) => { if (dragFrom !== null && e.target.closest("li[data-i]")) e.preventDefault(); });
  root.addEventListener("drop", (e) => {
    const li = e.target.closest("li[data-i]");
    if (!li || dragFrom === null) return;
    e.preventDefault();
    const [x] = S.queue.splice(dragFrom, 1); S.queue.splice(Number(li.dataset.i), 0, x); dragFrom = null; render(); replan();
  });
  root.addEventListener("dragend", () => { dragFrom = null; });

  addEventListener("popstate", route);
  VFI18N.init();
  VFI18N.applyStatic();
  VFI18N.onChange(() => { VFI18N.applyStatic(); $("cv-body").innerHTML = ""; render(); });
  fetch("/api/config").then((r) => r.json()).then((c) => { if (!VFI18N.hasSaved() && c.lang) VFI18N.setLang(c.lang); }).catch(() => {});
  route();
})();
