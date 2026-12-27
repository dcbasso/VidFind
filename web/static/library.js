/* VidFind — Library (All, Videos, Audio and Images): filters by technical data, grid with preview and table.
   Filtering and pages come from /api/library. Depends on i18n.js, collections.js and jobs.js. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  // filter key → label; those of the first row are always visible
  const MAIN = [["kind", "lib.kind"], ["quality", "aq.filter"], ["rights", "rt.filter"], ["folder", "coll.label"], ["tag", "lib.tag"], ["resolution", "lib.resolution"], ["audio", "lib.audio"], ["status", "lib.status"], ["review", "rv.label"]];
  const MORE = [["fpsmode", "lib.fpsmode"], ["vcodec", "lib.vcodec"], ["acodec", "lib.acodec"], ["alang", "lib.alang"], ["slang", "lib.slang"], ["lang", "lib.lang"], ["role", "rt.role"], ["field", "fld.filter"]];
  const KEYS = [...MAIN, ...MORE].map(([k]) => k);
  const SORTS = ["name", "-name", "-created", "created", "-duration", "duration", "-size", "size", "-resolution", "resolution"];
  const RES = ["4k", "fhd", "hd", "sd", "vertical"];
  const COLUMNS = [["name", "lib.col.name"], [null, "coll.label"], ["duration", "lib.col.duration"], ["resolution", "lib.resolution"],
    [null, "lib.col.codec"], [null, "lib.col.fps"], [null, "lib.col.bitrate"], [null, "lib.audio"], ["size", "lib.col.size"], [null, "lib.status"]];

  // each menu is the Library with a fixed type, without the filters that do not apply to it
  const SECTIONS = { todos: { kind: "", hide: [] }, videos: { kind: "video", hide: ["kind"] },
    audios: { kind: "audio", hide: ["kind", "resolution", "fpsmode", "audio", "vcodec", "slang"] },
    imagens: { kind: "image", hide: ["kind", "quality", "role", "fpsmode", "audio", "vcodec", "acodec", "alang", "slang", "lang"] } };
  let section = "todos";
  let root, h, data = null, items = [], seq = 0, timer = null, previewTimer = null, fieldNames = {};
  const state = { q: "", sort: "name", page: 1 };
  let account = {};                     // sort orders saved in the account: valid on any computer
  const savedSort = () => {
    const value = account["sort_" + section] || localStorage.getItem("vf-sort-" + section);
    return SORTS.includes(value) ? value : "name";
  };
  function saveSort(value) {
    localStorage.setItem("vf-sort-" + section, value);
    account["sort_" + section] = value;
    fetch("/api/me/prefs", { method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ["sort_" + section]: value }) }).catch(() => null);
  }
  const picked = new Set();
  let view = localStorage.getItem("vf-lib-view") === "table" ? "table" : "grid";

  const $ = (s) => root.querySelector(s);
  const esc = (s) => h.escHtml(s);
  const num = (n) => Number(n || 0).toLocaleString(VFI18N.locale());

  function langName(code) {
    if (code === "und") return t("lib.und");
    try { return new Intl.DisplayNames([VFI18N.locale()], { type: "language" }).of(code) || code; } catch (e) { return code; }
  }
  function label(key, value) {
    if (key === "kind") return t("lib.kind." + value);
    if (key === "fpsmode") return t("lib.fpsmode." + value);
    if (key === "quality") return t("aq.issue." + value);
    if (key === "rights") return t("rt.state." + value);
    if (key === "role") return t("rt.role." + value);
    if (key === "folder") return VFColl.label(value);
    if (key === "resolution") return t("lib.res." + value);
    if (key === "audio") return t("lib.audio." + value);
    if (key === "status") return t("lib.st." + value);
    if (key === "review") return t("rv." + value);
    if (key === "field") {                        // "<field>:<value>"
      const id = value.slice(0, value.indexOf(":")), v = value.slice(value.indexOf(":") + 1);
      return `${fieldNames[id] || "?"}: ${v === "yes" || v === "no" ? t("fld." + v) : v}`;
    }
    if (key === "vcodec" || key === "acodec") return value.toUpperCase();
    if (key === "alang" || key === "slang" || key === "lang") return langName(value);
    return value;
  }
  const clock = (sec) => {
    if (sec == null) return "";
    const s = Math.round(sec), p = (n) => String(n).padStart(2, "0");
    return (s >= 3600 ? Math.floor(s / 3600) + ":" + p(Math.floor((s % 3600) / 60)) : Math.floor(s / 60)) + ":" + p(s % 60);
  };
  const channels = (a) => ({ 1: "1.0", 2: "2.0", 6: "5.1", 8: "7.1" }[a.channels] || (a.channels ? a.channels + "ch" : ""));
  const audioText = (tech) => tech.audio.length
    ? tech.audio.map((a) => [(a.codec || "?").toUpperCase(), channels(a), a.language || ""].filter(Boolean).join(" ")).join(" · ")
    : t("lib.audio.0");
  const rate = (bps) => (bps ? (bps / 1e6).toLocaleString(VFI18N.locale(), { maximumFractionDigits: 1 }) + " Mb/s" : "");
  const isAudio = (v) => /\.(wav|flac|mp3|m4a|aac|ogg|opus)$/i.test(v.raw_path || v.video_path || "");
  const isImage = (v) => /\.(jpe?g|png|webp|gif)$/i.test(v.raw_path || v.video_path || "");
  const WAVE = '<svg class="lib-wave" viewBox="0 0 48 24" aria-hidden="true"><path d="M3 10v4M9 6v12M15 2v20M21 8v8M27 4v16M33 9v6M39 6v12M45 10v4" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>';
  const khz = (a) => (a.sample_rate ? num(a.sample_rate / 1000) + " kHz" : "");
  const href = (v) => "/video?path=" + encodeURIComponent(v.video_path);
  const thumb = (v) => `<img loading="lazy" alt="" src="/api/video/thumbnail?video_path=${encodeURIComponent(v.video_path)}" onerror="this.remove()">`;

  function statusHtml(v) {
    if (!v.job_status || v.job_status === "completed") return "";
    return `<span class="lib-job ${v.status}">${esc(t("job.st." + v.job_status))}${v.status === "processing" ? ` ${Math.round(v.job_progress || 0)}%` : ""}
      ${v.job_id ? VFJobs.link(v.job_id) : ""}${v.status === "processing" && v.job_step ? `<small>${esc(VFI18N.stepLabel({ label: v.job_step }))}</small>` : ""}</span>`;
  }
  const check = (v, i) => v.video_id
    ? `<input type="checkbox" class="lib-pick" data-pick="${i}" title="${t("mv.pick")}" aria-label="${t("mv.pick")}: ${esc(v.video_name)}" ${picked.has(v.video_path) ? "checked" : ""}>` : "";

  // ── fixed structure (only changes with the language): the fields keep focus while filtering ──
  const addLink = () => `<a class="btn btn-primary lib-add" href="/upload${SECTIONS[section].kind ? "?kind=" + SECTIONS[section].kind : ""}">${t("bu.add." + section)}</a>`;

  function skeleton() {
    const select = ([key, name]) => SECTIONS[section].hide.includes(key) ? "" : `<label class="lib-field"><span>${t(name)}</span><select class="input" data-filter="${key}"></select></label>`;
    root.innerHTML = `
      <div class="lib-filters">
        <label class="lib-field lib-search"><span>${t("lib.search")}</span>
          <input class="input" id="lib-q" type="search" autocomplete="off" placeholder="${t("lib.searchPh")}" value="${esc(state.q)}"></label>
        ${MAIN.map(select).join("")}
        <details class="lib-more"><summary></summary><div class="lib-filters">${MORE.map(select).join("")}</div></details>
      </div>
      <div class="lib-toolbar">
        <p class="lib-count" role="status"></p>
        <button type="button" class="btn btn-ghost" data-lib="clear">${t("lib.clear")}</button>
        <span class="lib-spacer"></span>
        ${addLink()}
        <label class="lib-field lib-inline"><span>${t("lib.sort")}</span>
          <select class="input" id="lib-sort">${SORTS.map((s) => `<option value="${s}">${t("lib.sort." + s)}</option>`).join("")}</select></label>
        <div class="lib-views" role="group" aria-label="${t("lib.view")}">
          <button type="button" class="btn" data-view="grid">${t("lib.grid")}</button>
          <button type="button" class="btn" data-view="table">${t("lib.table")}</button>
        </div>
      </div>
      <details class="lib-help"><summary>${t("lib.helpTitle")}</summary><p>${t("lib.help")}</p></details>
      <p class="lib-note" hidden></p>
      <div class="lib-move"></div>
      <div class="lib-results"></div>
      <nav class="lib-pager" aria-label="${t("lib.pages")}"></nav>`;
    $("#lib-sort").value = state.sort;
    markView();
  }

  function markView() {
    root.querySelectorAll("[data-view]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === view)));
  }

  function fillFilters() {
    KEYS.forEach((key) => {
      const select = $(`[data-filter="${key}"]`), counts = data.facets[key] || {};
      if (!select) return;
      const values = Object.keys(counts);
      if (state[key] && !values.includes(state[key])) values.push(state[key]);
      values.sort(key === "resolution" ? (a, b) => RES.indexOf(a) - RES.indexOf(b) : (a, b) => label(key, a).localeCompare(label(key, b)));
      select.innerHTML = `<option value="">${t("lib.any")}</option>` +
        values.map((v) => `<option value="${esc(v)}">${esc(label(key, v))} (${num(counts[v] || 0)})</option>`).join("");
      select.value = state[key] || "";
      if (key === "field") select.closest("label").hidden = !values.length;   // without a list field, the filter does not show
    });
    const extra = MORE.filter(([k]) => state[k]).length;
    $(".lib-more > summary").textContent = t("lib.more") + (extra ? ` (${extra})` : "");
  }

  // ── results ──
  function reviewHtml(v) {
    const parts = [v.review ? `<span class="lib-review" data-status="${v.review}">${t("rv." + v.review)}</span>` : "",
      v.open_comments ? `<a href="${href(v)}">${t("cm.open", { n: v.open_comments })}</a>` : ""].filter(Boolean);
    return parts.length ? `<p class="lib-facts lib-reviewline">${parts.join(" ")}</p>` : "";
  }

  // audio taken from a video has no subtitles of its own: the speech is the video's
  const extracted = (v) => !!v.source && isAudio(v) && !v.segment_count;

  // where the audio or frame came from; for a frame, the link goes to the instant
  function originHtml(v) {
    const s = v.source;
    if (!s) return "";
    const at = isImage(v) && s.time != null;
    return `<p class="lib-facts">${t("va.from")} <a href="/video?path=${encodeURIComponent(s.video_path)}${at ? "&t=" + Math.floor(s.time) : ""}">${esc(s.video_name)}</a>${at ? " · " + clock(Math.floor(s.time)) : ""}</p>`;
  }

  function waveHtml(v) {
    const peaks = v.peaks || [];
    if (!peaks.length) return WAVE;
    const bars = peaks.map((p, i) => { const height = Math.max(2, p * 0.8); return `M${i + .5} ${50 - height / 2}v${height}`; }).join("");
    return `<svg class="lib-peaks" viewBox="0 0 ${peaks.length} 100" preserveAspectRatio="none" aria-hidden="true"><path d="${bars}"/></svg>`;
  }

  function card(v, i) {
    const tc = v.tech;
    const facts = tc && isAudio(v) ? tc.audio.slice(0, 1).flatMap((a) => [(a.codec || "?").toUpperCase(), khz(a), channels(a)]).filter(Boolean) : tc ? [tc.width && `${tc.width}×${tc.height}`, tc.video_codec && tc.video_codec.toUpperCase(), tc.fps && (tc.fps_mode === "vfr" ? t("lib.vfrBadge") + " (" + num(tc.fps_min) + "–" + num(tc.fps_max) + ")" : `${num(tc.fps)} fps`),
      tc.audio.length === 1 ? t("lib.tracks.one") : tc.audio.length ? t("lib.tracks.many", { n: tc.audio.length }) : t("lib.audio.0")].filter(Boolean) : [t("lib.noTech")];
    const vp = encodeURIComponent(v.video_path);
    if (isImage(v)) return imageCard(v, i, tc);
    return `<li class="lib-card">
      <a class="lib-thumb" href="${href(v)}" tabindex="-1" aria-hidden="true" data-preview="${i}">${isAudio(v) ? waveHtml(v) + `<span class="lib-badge res">${t("lib.kind.audio")}</span>` : thumb(v)}
        ${tc && tc.resolution ? `<span class="lib-badge res">${t("lib.badge." + tc.resolution)}</span>` : ""}
        ${tc && tc.duration != null ? `<span class="lib-badge time">${clock(tc.duration)}</span>` : ""}</a>
      <div class="lib-body">
        <div class="lib-titleline">${check(v, i)}<h2><a href="${href(v)}">${esc(v.video_name)}</a></h2></div>
        <p class="lib-facts">${facts.map(esc).join(" · ")}</p>
        ${(v.formats || []).length > 1 ? `<p class="lib-facts">${v.formats.map((f) => f.toUpperCase()).join(" · ")}</p>` : ""}
        ${originHtml(v)}
        <p class="lib-facts">${esc(VFColl.label(v.folder))}${extracted(v) ? "" : ` · ${v.segment_count} ${t(v.segment_count === 1 ? "videos.segmentsOne" : "videos.segmentsMany")}`}</p>
        ${(v.tags || []).length ? `<div class="vtags">${v.tags.map((n) => `<span>${esc(n)}</span>`).join("")}</div>` : ""}
        ${reviewHtml(v)}
        ${statusHtml(v)}
        <div class="lib-actions">
          <button type="button" class="btn btn-primary" data-action="play" data-idx="${i}">${h.icon("play")}${t(isAudio(v) ? "btn.listen" : "btn.play")}</button>
          ${extracted(v) ? "" : `<a class="btn btn-secondary" href="/api/subtitle?video_path=${vp}" download>SRT</a>
          <a class="btn btn-secondary" href="/api/transcript/txt?video_path=${vp}" download>TXT</a>`}
          <button type="button" class="btn btn-secondary" data-action="download" data-idx="${i}">${h.icon("download")}${t(isAudio(v) ? "lib.kind.audio" : "btn.video")}</button>
        </div>
      </div></li>`;
  }

  function imageCard(v, i, tc) {
    const facts = tc ? [`${tc.width}×${tc.height}`, String(tc.container || "").toUpperCase(), tc.size && h.fmtBytes(tc.size)].filter(Boolean) : [t("lib.noTech")];
    return `<li class="lib-card">
      <a class="lib-thumb" href="${href(v)}" tabindex="-1" aria-hidden="true">${thumb(v)}<span class="lib-badge res">${t("lib.kind.image")}</span></a>
      <div class="lib-body">
        <div class="lib-titleline">${check(v, i)}<h2><a href="${href(v)}">${esc(v.video_name)}</a></h2></div>
        <p class="lib-facts">${facts.map(esc).join(" · ")}</p>
        ${originHtml(v)}
        <p class="lib-facts">${esc(VFColl.label(v.folder))}</p>
        ${(v.tags || []).length ? `<div class="vtags">${v.tags.map((n) => `<span>${esc(n)}</span>`).join("")}</div>` : ""}
        <div class="lib-actions">
          <a class="btn btn-primary" href="${href(v)}">${t("img.open")}</a>
          <a class="btn btn-secondary" href="/api/video?path=${encodeURIComponent(v.video_path)}&download=1">${h.icon("download")}${t("img.download")}</a>
        </div>
      </div></li>`;
  }

  function row(v, i) {
    const tc = v.tech || { audio: [] };
    return `<tr>
      <td>${check(v, i)}</td>
      <th scope="row"><a href="${href(v)}">${esc(v.video_name)}</a></th>
      <td>${esc(VFColl.label(v.folder))}</td>
      <td>${clock(tc.duration) || "—"}</td>
      <td>${tc.width ? `${tc.width}×${tc.height}` : "—"}</td>
      <td>${tc.video_codec ? esc(tc.video_codec.toUpperCase()) : "—"}</td>
      <td>${tc.fps_mode === "vfr" ? `${num(tc.fps_min)}–${num(tc.fps_max)} <small>${t("lib.vfrBadge")}</small>` : tc.fps ? num(tc.fps) : "—"}</td>
      <td>${rate(tc.bit_rate) || "—"}</td>
      <td>${v.tech ? esc(audioText(tc)) : "—"}</td>
      <td>${tc.size ? h.fmtBytes(tc.size) : "—"}</td>
      <td>${statusHtml(v) || t("lib.st.ready")}${reviewHtml(v)}</td>
      <td class="lib-rowactions">${isImage(v)
        ? `<a class="btn btn-secondary" href="/api/video?path=${encodeURIComponent(v.video_path)}&download=1" aria-label="${t("img.download")}: ${esc(v.video_name)}">${h.icon("download")}</a>` : `
        <button type="button" class="btn btn-secondary" data-action="play" data-idx="${i}" aria-label="${t(isAudio(v) ? "btn.listen" : "btn.play")}: ${esc(v.video_name)}">${h.icon("play")}</button>
        <button type="button" class="btn btn-secondary" data-action="download" data-idx="${i}" aria-label="${t(isAudio(v) ? "lib.kind.audio" : "btn.video")}: ${esc(v.video_name)}">${h.icon("download")}</button>`}
      </td></tr>`;
  }

  function table() {
    const current = state.sort.replace("-", ""), desc = state.sort.startsWith("-");
    const head = COLUMNS.map(([sort, name]) => !sort ? `<th scope="col">${t(name)}</th>`
      : `<th scope="col"${current === sort ? ` aria-sort="${desc ? "descending" : "ascending"}"` : ""}>
          <button type="button" data-sort="${sort}">${t(name)}${current === sort ? (desc ? " ↓" : " ↑") : ""}</button></th>`).join("");
    return `<div class="lib-tablewrap" tabindex="0" role="region" aria-label="${t("lib.table")}">
      <table class="lib-table"><thead><tr><th scope="col"><span class="vf-sr">${t("mv.pick")}</span></th>${head}
      <th scope="col"><span class="vf-sr">${t("lib.col.actions")}</span></th></tr></thead>
      <tbody>${items.map(row).join("")}</tbody></table></div>`;
  }

  function results() {
    $(".lib-results").innerHTML = !items.length ? `<div class="lib-empty"><p>${t("lib.none." + section)}</p>${query().toString().replace(/(^|&)(sort|page)=[^&]*/g, "") ? "" : addLink()}</div>`
      : view === "table" ? table() : `<ul class="lib-grid">${items.map(card).join("")}</ul>`;
  }

  function paint() {
    fillFilters();
    $(".lib-count").textContent = `${num(data.total)} ${t(`lib.count.${section}.${data.total === 1 ? "one" : "many"}`)}`;
    const note = $(".lib-note");
    note.hidden = !data.without_tech;
    if (data.without_tech) note.textContent = t("lib.pending", { n: data.without_tech });
    results();
    moveBar();
    $(".lib-pager").innerHTML = data.pages < 2 ? "" : `
      <button type="button" class="btn" data-page="${data.page - 1}" ${data.page <= 1 ? "disabled" : ""}>${t("lib.prev")}</button>
      <span>${t("lib.pageOf", { n: data.page, total: data.pages })}</span>
      <button type="button" class="btn" data-page="${data.page + 1}" ${data.page >= data.pages ? "disabled" : ""}>${t("lib.next")}</button>`;
  }

  // ── selection and collection change ──
  async function moveBar(msg) {
    const bar = $(".lib-move");
    bar.innerHTML = `<button type="button" class="btn btn-secondary" data-move="all">${t("lib.selectPage")}</button>`
      + (picked.size ? `<span>${t("mv.selected", { n: picked.size })}</span><select class="input" id="move-to" aria-label="${t("mv.to")}"></select>
        <button type="button" class="btn btn-primary" data-move="go">${t("mv.move")}</button>
        <button type="button" class="btn" data-move="convert">${t("mv.convert")}</button>
        <button type="button" class="btn btn-ghost" data-move="clear">${t("mv.clear")}</button>` : `<span>${t("mv.hint")}</span>`)
      + `<span role="status">${esc(msg || "")}</span>`;
    if (!picked.size) return;
    await VFColl.load();
    if ($("#move-to")) VFColl.fill($("#move-to"), { empty: "coll.none" });
  }

  async function move(what) {
    if (what === "convert") {           // the converter checks the type and the batch limit
      sessionStorage.setItem("vf-cv-batch", JSON.stringify([...picked]));
      location.href = "/convert?batch=new";
      return;
    }
    if (what === "clear") picked.clear();
    if (what === "all") items.forEach((v) => { if (v.video_id) picked.add(v.video_path); });
    if (what !== "go") { results(); return moveBar(); }
    const folder = $("#move-to").value, target = (await VFColl.load()).find((c) => c.folder === folder);
    const r = target && await fetch("/api/videos/move", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ video_paths: [...picked], collection_id: target.id }) }).catch(() => null);
    if (!r || !r.ok) return moveBar(t(r && r.status === 409 ? "mv.busy" : "mv.failed"));
    picked.clear();
    load();
  }

  // ── loading: the state is in the URL, so a ready-made filter can be saved or sent ──
  function query() {
    const p = new URLSearchParams();
    if (state.q) p.set("q", state.q);
    KEYS.forEach((k) => { if (state[k]) p.set(k, state[k]); });
    if (state.sort !== "name") p.set("sort", state.sort);
    if (state.page > 1) p.set("page", state.page);
    return p;
  }

  async function load() {
    if (root.hidden) return;
    const mine = ++seq, p = query();
    history.replaceState(null, "", "/?" + new URLSearchParams([["tab", section], ...p]));
    if (SECTIONS[section].kind) p.set("kind", SECTIONS[section].kind);
    $(".lib-results").setAttribute("aria-busy", "true");
    const [r, defs] = await Promise.all([fetch("/api/library?" + p).then((res) => (res.ok ? res.json() : null)).catch(() => null),
      fetch("/api/fields").then((res) => (res.ok ? res.json() : null)).catch(() => null), VFColl.load()]);
    fieldNames = Object.fromEntries(((defs && defs.fields) || []).map((f) => [f.id, f.name]));
    if (mine !== seq || root.hidden) return;
    $(".lib-results").removeAttribute("aria-busy");
    if (!r) { $(".lib-results").innerHTML = `<p class="lib-empty">${t("error.videos")}</p>`; return; }
    data = r;
    items = r.items;
    state.page = r.page;
    paint();
  }
  const change = (values) => {
    if (values.sort) saveSort(values.sort);
    Object.assign(state, { page: 1 }, values);
    load();
  };

  // ── preview on hover (muted; respects "reduce motion") ──
  function preview(box) {
    const v = items[+box.dataset.preview];
    if (!v || isAudio(v) || isImage(v) || v.status !== "ready" || box.querySelector("video")) return;
    const video = document.createElement("video");
    Object.assign(video, { muted: true, loop: true, playsInline: true, preload: "metadata", src: "/api/video?path=" + encodeURIComponent(v.video_path) });
    video.addEventListener("loadedmetadata", () => { if (video.duration > 20) video.currentTime = video.duration * 0.1; });
    video.addEventListener("error", () => video.remove());
    box.appendChild(video);
    video.play().catch(() => video.remove());
  }
  function stopPreview() {
    clearTimeout(previewTimer);
    root.querySelectorAll(".lib-thumb video").forEach((v) => { v.pause(); v.removeAttribute("src"); v.load(); v.remove(); });
  }

  function init(el, helpers) {
    root = el;
    h = helpers;
    const q = new URLSearchParams(location.search);
    if (SECTIONS[q.get("tab")]) {
      section = q.get("tab");
      state.q = q.get("q") || "";
      KEYS.forEach((k) => { if (q.get(k) && !SECTIONS[section].hide.includes(k)) state[k] = q.get(k); });
      state.page = Number(q.get("page")) || 1;
    }
    state.sort = SORTS.includes(q.get("sort")) ? q.get("sort") : savedSort();
    fetch("/api/me/prefs").then((r) => (r.ok ? r.json() : null)).then((d) => {
      account = (d && d.prefs) || {};
      const sort = savedSort();
      if (!q.get("sort") && sort !== state.sort) { state.sort = sort; $("#lib-sort").value = sort; load(); }
    }).catch(() => null);
    skeleton();

    root.addEventListener("input", (e) => {
      if (e.target.id !== "lib-q") return;
      clearTimeout(timer);
      timer = setTimeout(() => change({ q: e.target.value.trim() }), 280);
    });
    root.addEventListener("change", (e) => {
      const el = e.target;
      if (el.dataset.filter) change({ [el.dataset.filter]: el.value });
      else if (el.id === "lib-sort") change({ sort: el.value });
      else if (el.dataset.pick != null) {
        const path = items[+el.dataset.pick].video_path;
        if (el.checked) picked.add(path); else picked.delete(path);
        moveBar();
      }
    });
    root.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.action) return b.dataset.action === "play" ? h.play(items[+b.dataset.idx]) : h.download(b, items[+b.dataset.idx]);
      if (b.dataset.move) return move(b.dataset.move);
      if (b.dataset.page) return change({ page: +b.dataset.page });
      if (b.dataset.sort) return change({ sort: state.sort === b.dataset.sort ? "-" + b.dataset.sort : b.dataset.sort });
      if (b.dataset.view) {
        view = b.dataset.view;
        localStorage.setItem("vf-lib-view", view);
        markView();
        return results();
      }
      if (b.dataset.lib === "clear") {
        KEYS.forEach((k) => { delete state[k]; });
        $("#lib-q").value = "";
        change({ q: "" });
      }
    });
    if (matchMedia("(hover: hover)").matches && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      root.addEventListener("mouseover", (e) => {
        const box = e.target.closest(".lib-thumb");
        if (!box || box.contains(e.relatedTarget)) return;
        previewTimer = setTimeout(() => preview(box), 400);
      });
      root.addEventListener("mouseout", (e) => {
        const box = e.target.closest(".lib-thumb");
        if (box && !box.contains(e.relatedTarget)) stopPreview();
      });
      document.addEventListener("keydown", (e) => { if (e.key === "Escape") stopPreview(); });
    }
  }

  window.VFLibrary = {
    init,
    show(next) {
      if (next !== section) {             // another menu: starts without the previous one's filters or selection
        stopPreview();
        section = next;
        KEYS.forEach((k) => { delete state[k]; });
        Object.assign(state, { q: "", page: 1, sort: savedSort() });
        picked.clear();
        data = null;
        skeleton();
      }
      root.hidden = false;
      load();
    },
    hide() { stopPreview(); root.hidden = true; },
    relabel() { skeleton(); if (data && !root.hidden) paint(); },
    focusSearch() { $("#lib-q").focus(); },
  };
})();
