/* Audio on the item page. Files tab: download or save a track in another format. Manage, on videos:
   replace or add a track using an audio item from the archive. The original is never changed. */
window.VFAudio = (() => {
  const FORMATS = [["wav", "WAV 16 bits"], ["wav24", "WAV 24 bits"], ["flac", "FLAC"], ["mp3", "MP3 192 kbps"], ["m4a", "M4A (AAC) 192 kbps"], ["opus", "Opus 128 kbps"]];
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let ctx = null, sounds = null, box = null, out = null;

  const value = (sel) => (out.querySelector(sel) || box.querySelector(sel)).value;
  const say = (area, msg, html) => { const el = area.querySelector("[data-au-msg]"); if (html) el.innerHTML = msg; else el.textContent = msg; };

  // "1:02.5", "62.5" or empty
  function seconds(text) {
    const s = text.trim().replace(",", ".");
    if (!s) return "";
    return s.split(":").reduce((sum, part) => sum * 60 + Number(part), 0);
  }
  const clock = (s) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
  function exportQuery() {
    return new URLSearchParams({ video_path: ctx.videoPath, track: value("#au-track"), format: value("#au-format"),
                                 mono: out.querySelector("#au-mono").checked ? "1" : "0",
                                 start: seconds(value("#au-start")), end: seconds(value("#au-end")),
                                 fade_in: value("#au-fadein"), fade_out: value("#au-fadeout"), normalize: value("#au-norm") });
  }

  async function post(area, url, body, button) {
    button.disabled = true;
    say(area, t("au.working"));
    try {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.error || "generic");
      say(area, `${esc(t("au.saved"))} <a href="/video?path=${encodeURIComponent(data.video.video_path)}">${esc(data.video.name)}</a>`, true);
    } catch (e) {
      const key = "au.err." + e.message;
      say(area, t(key) === key ? t("au.err.generic") : t(key));
    }
    button.disabled = false;
  }

  // a newly uploaded audio item may still have no technical data: it has at least one track
  function audioTracks() {
    const tech = ctx.getTech();
    return tech && tech.status === "ok" ? tech.audio : ctx.isAudio ? [{}] : [];
  }

  function drawExport() {
    if (!ctx) return;
    const tracks = audioTracks();
    out.hidden = !tracks.length;
    if (out.hidden) return;
    out.innerHTML = `
      <h2>${t("au.export")}</h2>
      <p class="cut-note">${t("au.exportHelp")}</p>
      <div class="cut-row">
        <label ${tracks.length > 1 ? "" : "hidden"}>${t("au.track")} <select id="au-track">${tracks.map((a, i) =>
          `<option value="${i + 1}">${i + 1} · ${esc(a.language || a.codec || "")}</option>`).join("")}</select></label>
        <label>${t("au.format")} <select id="au-format">${FORMATS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></label>
        <label><input type="checkbox" id="au-mono"> ${t("au.mono")}</label>
      </div>
      <details class="vf-adjust"><summary>${t("au.adjust")}</summary>
      <p class="cut-note">${t("au.adjustHelp")}</p>
      <div class="cut-row">
        <label>${t("au.start")} <input type="text" class="cut-time" id="au-start" placeholder="0:00"></label>
        <button type="button" class="action-btn" data-now="#au-start">${t("au.now")}</button>
        <label>${t("au.end")} <input type="text" class="cut-time" id="au-end" placeholder="${t("au.toEnd")}"></label>
        <button type="button" class="action-btn" data-now="#au-end">${t("au.now")}</button>
      </div>
      <div class="cut-row">
        <label>${t("au.fadeIn")} <input type="number" class="cut-time" id="au-fadein" min="0" max="30" step="0.5"></label>
        <label>${t("au.fadeOut")} <input type="number" class="cut-time" id="au-fadeout" min="0" max="30" step="0.5"></label>
        <label>${t("au.normalize")} <select id="au-norm"><option value="">${t("au.norm.none")}</option>
          <option value="-23">-23 LUFS · TV</option><option value="-16">-16 LUFS · podcast</option><option value="-14">-14 LUFS · streaming</option></select></label>
      </div>
      </details>
      <div class="cut-row">
        <button type="button" class="action-btn" id="au-download">↓ ${t("au.download")}</button>
        <button type="button" class="action-btn" id="au-save">${t("au.save")}</button>
      </div>
      <p class="cut-note" data-au-msg role="status"></p>`;
    out.querySelectorAll("[data-now]").forEach(b => b.addEventListener("click", () => {
      out.querySelector(b.dataset.now).value = clock(ctx.now());
    }));
    out.querySelector("#au-download").addEventListener("click", async e => {
      const button = e.currentTarget, q = Object.fromEntries(exportQuery());
      button.disabled = true;
      say(out, t("au.queuing"));
      try {                                  // goes to the queue, through the Converter
        const spec = { kind: "audio", fmt: q.format, track: q.track, ch: q.mono === "1" ? "1" : "orig", abr: q.format === "opus" ? "128" : "192",
                       start: q.start, end: q.end, fade_in: q.fade_in, fade_out: q.fade_out, normalize: q.normalize };
        const r = await fetch("/api/convert", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ video_path: q.video_path, items: [{ spec }] }) });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data.error);
        say(out, `${esc(t("au.queued"))} <a href="/convert?path=${encodeURIComponent(q.video_path)}&view=files">${esc(t("au.follow"))}</a>`, true);
      } catch (err) {
        const key = ["au.err.", "cv.err."].map(k => k + err.message).find(k => t(k) !== k);
        say(out, t(key || "au.err.generic"));
      }
      button.disabled = false;
    });
    out.querySelector("#au-save").addEventListener("click", e => {
      const q = Object.fromEntries(exportQuery());
      post(out, "/api/audio/save", { ...q, mono: q.mono === "1" }, e.currentTarget);
    });
  }

  function draw() {
    if (!ctx) return;
    box.hidden = ctx.isAudio || (!audioTracks().length && ctx.getTech()?.status !== "ok");
    if (box.hidden) return;
    const swapPart = ctx.isAudio ? "" : `
      <h3>${t("au.swap")}</h3>
      <p class="cut-note">${t("au.swapHelp")}</p>
      <div class="cut-row">
        <label>${t("au.sound")} <select id="au-sound"><option value="">${t("au.pick")}</option>${(sounds || []).map(s =>
          `<option value="${esc(s.video_path)}">${esc(s.video_name)}</option>`).join("")}</select></label>
        <label>${t("au.mode")} <select id="au-mode"><option value="add">${t("au.mode.add")}</option><option value="replace">${t("au.mode.replace")}</option></select></label>
        <label>${t("au.lang")} <input type="text" id="au-lang" class="cut-time" maxlength="3" placeholder="por"></label>
        <button type="button" class="action-btn" id="au-apply">${t("au.apply")}</button>
      </div>
      ${sounds && !sounds.length ? `<p class="cut-note">${t("au.noSounds")} <a href="/upload">${t("au.upload")}</a></p>` : ""}`;
    box.innerHTML = swapPart + `<p class="cut-note" data-au-msg role="status"></p>`;
    box.querySelector("#au-apply")?.addEventListener("click", e => {
      if (!value("#au-sound")) return say(box, t("au.pickFirst"));
      post(box, "/api/audio/track", { video_path: ctx.videoPath, audio_path: value("#au-sound"), mode: value("#au-mode"), language: value("#au-lang") }, e.currentTarget);
    });
  }

  // ── Details: embedded metadata, track role and rights ────────────────────
  const section = (title, inner) => `<div class="meta-group"><h2>${esc(title)}</h2>${inner}</div>`;
  const line = (label, v) => `<div class="meta-row"><span class="meta-label">${esc(label)}</span><span class="meta-value">${esc(v)}</span></div>`;
  const errorText = (code) => t("rt.err." + code) === "rt.err." + code ? t("rt.err.generic") : t("rt.err." + code);

  async function put(url, body, msg) {
    msg.textContent = t("rt.saving");
    try {
      const r = await fetch(url, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.error);
      msg.textContent = t("rt.saved");
    } catch (e) { msg.textContent = errorText(e.message); }
  }

  // ── Who speaks ──────────────────────────────────────────────────────
  let voices = null, poll = null;
  const who = (v) => v.name || t("sp.person", { n: v.id });
  const busy = (job) => job && ["queued", "running", "paused", "canceling"].includes(job.status);

  async function loadVoices() {
    clearTimeout(poll);
    try {
      const r = await fetch(`/api/audio/speakers?video_path=${encodeURIComponent(ctx.videoPath)}`);
      voices = r.ok ? await r.json() : null;
    } catch (e) { voices = null; }
    ctx.voicesChanged();
    drawVoices();
    if (voices && busy(voices.job)) poll = setTimeout(loadVoices, 4000);
  }

  function speakerAt(start, end) {
    if (!voices || voices.status !== "ok") return "";
    const overlap = {};
    voices.turns.forEach(x => {
      const o = Math.min(end, x.end) - Math.max(start, x.start);
      if (o > 0) overlap[x.speaker] = (overlap[x.speaker] || 0) + o;
    });
    const best = Object.keys(overlap).sort((a, b) => overlap[b] - overlap[a])[0];
    const found = voices.speakers.find(v => String(v.id) === best);
    return found ? who(found) : "";
  }

  function drawVoices() {
    const el = document.getElementById("sp-box");
    if (!el || !voices || el.contains(document.activeElement) && document.activeElement.matches("input")) return;
    const job = voices.job;
    const list = voices.status !== "ok" ? "" : !voices.speakers.length ? `<p class="cut-note">${t("sp.nobody")}</p>` :
      `<form id="sp-names">${voices.speakers.map(v => `<label class="rt-field">${esc(t("sp.person", { n: v.id }))} · ${clock(v.seconds)}
        <input name="${v.id}" maxlength="60" value="${esc(v.name)}" placeholder="${esc(t("sp.name"))}"></label>`).join("")}
        <button type="submit" class="action-btn">${t("rt.save")}</button></form>`;
    el.innerHTML = section(t("sp.title"), `<p class="cut-note">${t("sp.help")}</p>${list}
      <div class="cut-row">
        <label>${t("sp.count")} <select id="sp-count"><option value="0">${t("sp.auto")}</option>${[1,2,3,4,5,6,7,8,9,10].map(n => `<option>${n}</option>`).join("")}</select></label>
        <button type="button" class="action-btn" id="sp-run" ${busy(job) ? "disabled" : ""}>${t(voices.status === "ok" ? "sp.again" : "sp.run")}</button>
      </div>
      <p class="cut-note" id="sp-msg" role="status">${busy(job) ? esc(t("sp.running", { pct: Math.round(job.progress_pct || 0) }))
        : job && job.status === "failed" ? t("sp.failed") : ""}</p>`);
    el.querySelector("#sp-run").addEventListener("click", async e => {
      e.currentTarget.disabled = true;
      const r = await fetch("/api/audio/speakers", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: ctx.videoPath, count: Number(el.querySelector("#sp-count").value) }) }).catch(() => null);
      if (!r || !r.ok) el.querySelector("#sp-msg").textContent = t("sp.failed");
      else loadVoices();
    });
    el.querySelector("#sp-names")?.addEventListener("submit", async e => {
      e.preventDefault();
      document.activeElement.blur();
      await fetch("/api/audio/speakers/names", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: ctx.videoPath, names: Object.fromEntries(new FormData(e.target)) }) }).catch(() => null);
      loadVoices();
    });
  }

  async function details(target) {
    let data;
    try {
      const r = await fetch(`/api/audio/info?video_path=${encodeURIComponent(ctx.videoPath)}`);
      if (!r.ok) return;
      data = await r.json();
    } catch (e) { return; }
    const tracks = audioTracks();
    const meta = [...Object.entries(data.tags), ...Object.entries(data.ixml).map(([k, v]) => ["iXML " + k, Array.isArray(v) ? v.filter(Boolean).join(", ") : v])];
    const rights = data.rights;
    const field = (key, type = "text") => `<label class="rt-field">${t("rt." + key)}<input type="${type}" name="${key}" maxlength="200" value="${esc(rights[key])}"></label>`;
    target.innerHTML =
      (tracks.length ? `<div id="sp-box"></div>` : "")
      + section(t("rt.embedded"), meta.length ? meta.map(([k, v]) => line(k, v)).join("") : `<p class="cut-note">${t("rt.noMeta")}</p>`)
      + (!tracks.length ? "" : section(t("rt.roles"), `<form id="rt-tracks">${tracks.map((a, i) => {
          const info = data.tracks[i + 1] || {};
          return `<fieldset class="rt-track" data-position="${i + 1}"><legend>${esc(t("aq.track", { n: i + 1 }))}</legend>
            <label>${t("rt.role")}<select name="role"><option value="">${t("rt.role.none")}</option>${data.roles.map(x =>
              `<option value="${x}" ${info.role === x ? "selected" : ""}>${t("rt.role." + x)}</option>`).join("")}</select></label>
            <label>${t("au.lang")}<input name="language" maxlength="3" value="${esc(info.language || "")}" placeholder="${esc(a.language || "por")}"></label>
            <label>${t("rt.note")}<input name="note" maxlength="200" value="${esc(info.note || "")}"></label></fieldset>`;
        }).join("")}<button type="submit" class="action-btn">${t("rt.save")}</button> <span class="cut-note" role="status"></span></form>`))
      + section(t("rt.title"), `<p class="cut-note">${t("rt.help")}</p>
          ${rights.state === "expired" || rights.state === "expiring" ? `<p class="rt-warn">${t("rt.state." + rights.state)}</p>` : ""}
          <form id="rt-rights">${field("author")}${field("holder")}${field("isrc")}${field("license")}${field("valid_until", "date")}
            <label class="rt-field">${t("rt.usage_notes")}<textarea name="usage_notes" rows="3" maxlength="2000">${esc(rights.usage_notes)}</textarea></label>
            <button type="submit" class="action-btn">${t("rt.save")}</button> <span class="cut-note" role="status"></span></form>
          ${!ctx.isAudio ? "" : `<h3>${t("rt.usedIn")}</h3><p class="cut-note">${rights.used_in.length ? rights.used_in.map(v =>
            `<a href="/video?path=${encodeURIComponent(v.video_path)}">${esc(v.name)}</a>`).join(", ") : t("rt.notUsed")}</p>`}`);
    drawVoices();
    target.querySelector("#rt-tracks")?.addEventListener("submit", e => {
      e.preventDefault();
      const items = [...e.target.querySelectorAll(".rt-track")].map(f => ({ position: Number(f.dataset.position),
        ...Object.fromEntries([...f.querySelectorAll("[name]")].map(x => [x.name, x.value])) }));
      put("/api/audio/tracks", { video_path: ctx.videoPath, tracks: items }, e.target.querySelector("[role=status]"));
    });
    target.querySelector("#rt-rights").addEventListener("submit", e => {
      e.preventDefault();
      put("/api/video/rights", { video_path: ctx.videoPath, rights: Object.fromEntries(new FormData(e.target)) }, e.target.querySelector("[role=status]"));
    });
  }

  return {
    details, speakerAt,
    init(options) {
      ctx = options;
      box = options.box;
      out = options.exportBox;
      VFI18N.onChange(() => { draw(); if (out.firstElementChild) drawExport(); });
      if (ctx.videoPath) loadVoices();
    },
    // mounted only once, so what the person filled in is not erased
    exportPanel() { if (!out.firstElementChild) drawExport(); },
    async open() {
      draw();
      if (!ctx.isAudio && sounds === null) {
        try { sounds = (await fetch("/api/library?kind=audio&per_page=200").then(r => r.json())).items || []; }
        catch (e) { sounds = []; }
        draw();
      }
    },
  };
})();
