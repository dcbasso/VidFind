// VidFind — images in the Create tab. Uses the globals of create.html (open, api, run, msg, t, esc, canEdit).
// Only redraws the image blocks: what is being typed in the card or script is not lost.
(function () {
  "use strict";
  const POLL_MS = 3000;
  const RATIOS = ["1:1", "16:9", "9:16", "4:5", "3:2", "2:3"], SIZES = ["small", "medium", "large"];
  let draft = {};      // what was typed in the image project form survives the redraw
  let upscaleFor = null, useFor = null, upscalers = { engines: [], factors: [2] };
  let engines = [], images = [], videoOptions = { voices: {}, narration: false }, music = null, indexing = false, timer = null, signature = "", itemId = null;

  // Image enlarged in a modal dialog. Inside the main screen the frame is as tall as its content,
  // so the dialog is created in the outer page to be centered in what is visible.
  const VIEWER_CSS = `#vf-viewer { margin: auto; padding: 8px; max-width: 94vw; max-height: 94vh; overflow: hidden;
      background: var(--color-surface); color: var(--color-text); border: 1px solid var(--color-divider); border-radius: 8px; }
    #vf-viewer::backdrop { background: color-mix(in srgb, black 75%, transparent); }
    #vf-viewer img { display: block; margin: 0 auto; max-width: calc(94vw - 18px); max-height: calc(94vh - 66px); }
    #vf-viewer button { display: block; margin: 0 0 8px auto; padding: 4px 12px; cursor: pointer; font: inherit; font-size: 0.8rem;
      background: transparent; color: inherit; border: 1px solid var(--color-divider); border-radius: 6px; }`;

  function view(src, alt) {
    const doc = window.parent !== window ? window.parent.document : document;
    const old = doc.getElementById("vf-viewer");
    if (old && old.open) return;
    if (old) old.remove();
    if (!doc.getElementById("vf-viewer-css")) {
      const css = doc.createElement("style");
      css.id = "vf-viewer-css";
      css.textContent = VIEWER_CSS;
      doc.head.appendChild(css);
    }
    const dialog = doc.createElement("dialog");
    dialog.id = "vf-viewer";
    dialog.setAttribute("aria-label", alt);
    dialog.innerHTML = `<button type="button" autofocus>${esc(t("common.close"))}</button><img src="${esc(src)}" alt="${esc(alt)}">`;
    // closes on the button, Esc and a click outside the image
    dialog.addEventListener("click", (e) => { if (e.target.tagName !== "IMG") dialog.close(); });
    // the main screen shortcuts do not act while the image is open
    dialog.addEventListener("keydown", (e) => e.stopPropagation());
    dialog.addEventListener("close", () => dialog.remove());
    doc.body.appendChild(dialog);
    dialog.showModal();
  }

  // Ctrl/Cmd/Shift + click still opens the file in another tab
  document.addEventListener("click", (e) => {
    const link = e.target.closest && e.target.closest("a.zoom");
    if (!link || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    view(link.href, link.querySelector("img").alt);
  });

  const base = () => `/api/create/${open.type === "element" ? "elements" : "projects"}/${open.id}/images`;
  const engine = () => {
    const saved = localStorage.getItem("vf-img-engine");
    const ready = engines.filter((e) => e.state === "ready" && !e.video);
    return (ready.find((e) => e.id === saved) || ready[0] || {}).id;
  };
  const pending = () => images.some((i) => i.status === "queued" || i.status === "running");

  async function refresh() {
    if (!open || !open.id) return;
    const id = open.id;
    const data = await api(base());
    if (!open || open.id !== id) return;
    images = data.images; indexing = data.indexing;
    draw();
  }

  function schedule() {
    clearTimeout(timer);
    if (pending()) timer = setTimeout(() => refresh().then(schedule, schedule), POLL_MS);
  }

  async function mount() {
    clearTimeout(timer);
    signature = "";
    if (!open) return;
    if (itemId !== open.id) { images = []; itemId = open.id; upscaleFor = useFor = null; draft = {}; }
    try {
      engines = (await api("/api/create/images/engines")).engines;
      if (open.kind === "images") {
        upscalers = await api("/api/create/images/upscalers");
      } else if (open.type === "project") {
        videoOptions = await api("/api/create/video/options");
        music = (await api(`/api/create/projects/${open.id}/music`)).music;
      }
      await refresh();
    } catch (e) { msg(e.message, true); }
    schedule();
  }

  function status(img) {
    if (img.status === "queued") return t(indexing ? "cr.img.waiting" : "cr.img.queued");
    if (img.status === "running") return t("cr.img.running");
    const code = img.error.split(":")[0];
    const key = "cr.img.err." + code;
    return t(key) === key ? t("cr.img.failed") + " " + img.error : t(key);
  }

  // which archive video it came from; the link opens the original at the instant
  function origin(s) {
    const span = s.start === null || s.start === undefined ? ""
      : ` · ${Number(s.start).toFixed(1)}s${s.end ? "–" + Number(s.end).toFixed(1) + "s" : ""}`;
    const name = s.path
      ? `<a href="/video?path=${encodeURIComponent(s.path)}&t=${Math.floor(s.start || 0)}" target="_blank" rel="noopener">${esc(s.name)}</a>`
      : `${esc(s.name)} ${esc(t("cr.pick.gone"))}`;
    return `<div class="muted">${esc(t("cr.pick.source"))}: ${name}${esc(span)}</div>`;
  }

  // start, end, total and tokens of each generation (a file upload is not a process)
  function timing(img) {
    if (img.engine === "upload") return "";
    const text = `<div class="muted">${esc(VFJobs.timing(img, img.status === "running"))}</div>`;
    return img.status === "done" ? `<details><summary>${esc(t("cr.img.details"))}</summary>${text}</details>` : text;
  }

  function archiveButtons(kinds) {
    if (!canEdit()) return "";
    return `<div class="actions">${kinds.map((k) =>
      `<button class="btn btn-sm" data-act="pick-${k}">${esc(t(k === "clip" ? "cr.pick.clipBtn" : "cr.pick.frameBtn"))}</button>`).join("")}</div>`;
  }

  function card(img, extra) {
    const done = img.status === "done";
    const edit = canEdit();
    const movie = img.target === "clip" || img.target === "video";
    const file = `/api/create/images/${img.id}/file`;
    const audio = img.target === "audiobook";
    const media = audio ? `<audio src="${file}" controls preload="metadata" style="display:block;width:100%"></audio>`
      : movie ? `<video src="${file}" controls preload="metadata" style="display:block;width:100%"></video>`
      : `<a class="zoom" href="${file}" target="_blank" rel="noopener"><img src="${file}" loading="lazy" alt="${esc(img.instruction || t("cr.img.alt"))}"></a>`;
    return `<figure class="shot ${img.approved ? "approved" : ""}" data-id="${img.id}">
      ${done ? media : `<div class="shot-wait">${esc(status(img))}</div>`}
      <figcaption>${extra ? `<b>${esc(extra)}</b> ` : ""}${img.instruction ? `<span class="muted">${esc(img.instruction)}</span>` : ""}
        ${img.source ? origin(img.source) : ""}${(img.sources || []).map(origin).join("")}${timing(img)}
        <div class="actions">
          ${done && img.target === "video" ? `<a class="btn btn-sm btn-primary" href="${file}?download=1">${esc(t("cr.video.download"))}</a>` : ""}
          ${done && audio ? `<a class="btn btn-sm btn-primary" href="${file}?download=1">${esc(t("cr.video.download"))}</a>` : ""}
          ${done && edit && img.target !== "video" && !audio ? `<button class="btn btn-sm ${img.approved ? "btn-primary" : ""}" data-act="approve">${esc(t(img.approved ? "cr.approved" : "cr.img.approve"))}</button>` : ""}
          ${done && edit && img.target === "clip" ? `<button class="btn btn-sm btn-primary" data-act="continue" title="${esc(t("cr.video.continueHelp"))}">${esc(t("cr.video.continue"))}</button>` : ""}
          ${done && edit && !movie && !audio ? `<button class="btn btn-sm" data-act="adjust">${esc(t("cr.img.adjust"))}</button>` : ""}
          ${edit && img.status !== "running" ? `<button class="btn btn-sm btn-danger" data-act="delete">${esc(t("cr.remove"))}</button>` : ""}
        </div></figcaption></figure>`;
  }

  // ── Image project ──────────────────────────────────────────────────────────
  const option = (value, label, current, off) =>
    `<option value="${esc(value)}" ${value === current ? "selected" : ""} ${off ? "disabled" : ""}>${esc(label)}</option>`;

  function upscaleForm() {
    const list = [option("auto", t("cr.up.auto"), "auto")].concat(upscalers.engines.map((e) => {
      const off = e.status !== "ready";
      return option(e.id, t("cr.up.engine." + e.id) + (off ? " · " + t("cr.up.status." + e.status) : ""), "auto", off);
    }));
    return `<div class="actions">
      <label>${esc(t("cr.up.factor"))} <select class="select up-factor">${upscalers.factors.map((f) => option(String(f), f + "×", "2")).join("")}</select></label>
      <label>${esc(t("cr.up.content"))} <select class="select up-content">${["real", "drawing"].map((c) => option(c, t("cr.up." + c), "real")).join("")}</select></label>
      <label>${esc(t("cr.up.method"))} <select class="select up-engine">${list.join("")}</select></label>
      <button class="btn btn-primary btn-sm" data-act="upscale-run">${esc(t("cr.up.run"))}</button></div>
      <p class="muted">${esc(t("cr.up.help"))}</p>`;
  }

  function useForm() {
    return `<div class="actions">
      <select class="select use-element" aria-label="${esc(t("cr.use.element"))}">${option("", t("cr.use.new"), "")}
        ${elements.filter((e) => e.access !== "use").map((e) => option(String(e.id), e.name, "")).join("")}</select>
      <input class="input use-name" maxlength="120" placeholder="${esc(t("cr.flow.elementPh"))}">
      <select class="select use-kind">${Object.keys(meta.kinds).map((k) => option(k, t("cr.kind." + k), "person")).join("")}</select>
      <button class="btn btn-primary btn-sm" data-act="use-run">${esc(t("cr.use.run"))}</button></div>
      <p class="muted">${esc(t("cr.use.help"))}</p>`;
  }

  function galleryCard(img) {
    const done = img.status === "done", edit = canEdit();
    const file = `/api/create/images/${img.id}/file`;
    const parent = img.view === "elements" ? t("cr.gallery.withElements") : img.refs[0] ? t(img.view === "upscale" ? "cr.gallery.upscaled" : "cr.gallery.adjusted", { n: img.refs[0] }) : "";
    const facts = [`#${img.id}`, `${img.width}×${img.height}`, parent,
      img.view === "upscale" ? t("cr.up.engine." + img.engine) : ""].filter(Boolean).join(" · ");
    return `<figure class="shot ${img.approved ? "approved" : ""}" data-id="${img.id}">
      ${done ? `<a class="zoom" href="${file}" target="_blank" rel="noopener"><img src="${file}" loading="lazy" alt="${esc(img.instruction || t("cr.img.alt"))}"></a>`
        : `<div class="shot-wait">${esc(status(img))}</div>`}
      <figcaption><div class="muted">${esc(facts)}</div>${img.instruction ? `<span>${esc(img.instruction)}</span>` : ""}
        ${img.source ? origin(img.source) : ""}${timing(img)}
        <div class="actions">
          ${done && edit ? `<button class="btn btn-sm ${img.approved ? "btn-primary" : ""}" data-act="approve">${esc(t(img.approved ? "cr.gallery.favorite" : "cr.gallery.markFavorite"))}</button>
            <button class="btn btn-sm" data-act="adjust">${esc(t("cr.img.adjust"))}</button>
            <button class="btn btn-sm" data-act="upscale" aria-expanded="${upscaleFor === img.id}">${esc(t("cr.up.button"))}</button>
            <button class="btn btn-sm" data-act="use" aria-expanded="${useFor === img.id}">${esc(t("cr.use.button"))}</button>` : ""}
          ${done ? ["png", "jpg", "webp"].map((f) => `<a class="btn btn-sm" href="${file}?download=1&format=${f}">↓ ${f.toUpperCase()}</a>`).join("") : ""}
          ${edit && img.status !== "running" ? `<button class="btn btn-sm btn-danger" data-act="delete">${esc(t("cr.remove"))}</button>` : ""}
        </div>
        ${upscaleFor === img.id ? upscaleForm() : ""}${useFor === img.id ? useForm() : ""}
      </figcaption></figure>`;
  }

  function galleryHtml() {
    let form = "";
    if (canEdit()) {
      const ready = engines.filter((e) => !e.video);
      const upload = `<label class="btn btn-sm">${esc(t("cr.img.upload"))}<input type="file" class="img-file" accept="image/png,image/jpeg,image/webp" hidden></label>`;
      form = engine() ? `<div class="field"><label for="i-prompt">${esc(t("cr.gallery.prompt"))}</label>
          <textarea class="input" id="i-prompt" maxlength="2000" placeholder="${esc(t("cr.gallery.promptPh"))}" style="width:100%;min-height:72px"></textarea></div>
        <div class="actions">
          <label>${esc(t("cr.gallery.ratio"))} <select class="select" id="i-ratio">${RATIOS.map((r) => option(r, r, "1:1")).join("")}</select></label>
          <label>${esc(t("cr.gallery.size"))} <select class="select" id="i-size">${SIZES.map((s) => option(s, t("cr.gallery.size." + s), "medium")).join("")}</select></label>
          <label>${esc(t("cr.img.count"))} <input class="input img-count" id="i-count" type="number" min="1" max="4" value="2" style="width:70px"></label>
          <select class="select img-engine" aria-label="${esc(t("cr.img.engine"))}">${ready.filter((e) => !e.needs_reference).map((e) => option(e.id, `${e.label} · ${e.license}`, engine(), e.state !== "ready")).join("")}</select>
          <button class="btn btn-primary" data-act="generate">${esc(t("cr.img.generate"))}</button>${upload}</div>
        <p class="muted">${esc(t("cr.gallery.sizeHelp"))}</p>`
        : `${unavailable()}<div class="actions">${upload}</div>`;
      form += archiveButtons(["frame"]);
    }
    return `<div class="section-title">${esc(t("cr.gallery.title"))}</div><p class="muted">${esc(t("cr.gallery.help"))}</p>${form}
      <div class="shots">${images.map(galleryCard).join("") || `<p class="muted">${esc(t("cr.empty"))}</p>`}</div>`;
  }

  // what is missing to generate on this server, in the language of the screen
  function unavailable() {
    if (engine()) return "";
    const state = engines.some((e) => e.state === "missing_models") ? "missing_models" : "not_installed";
    return `<p class="muted">${esc(t("cr.img.state." + state))}</p>`;
  }

  function controls(withCount) {
    if (!canEdit()) return "";
    if (!engine()) return unavailable();
    const options = engines.filter((e) => !e.video).map((e) => `<option value="${e.id}" ${e.id === engine() ? "selected" : ""} ${e.state === "ready" ? "" : "disabled"}>${esc(e.label)} · ${esc(e.license)}${e.state === "ready" ? "" : " · " + esc(t("cr.img.short." + e.state))}</option>`).join("");
    return `<div class="actions"><select class="select img-engine" aria-label="${esc(t("cr.img.engine"))}">${options}</select>
      ${withCount ? `<label>${esc(t("cr.img.count"))} <input class="input img-count" type="number" min="1" max="4" value="4" style="width:70px"></label>` : ""}
      <button class="btn btn-primary btn-sm" data-act="generate">${esc(t(withCount ? "cr.img.generate" : "cr.img.frame"))}</button>
      ${open.type === "element" ? `<label class="btn btn-sm">${esc(t("cr.img.upload"))}<input type="file" class="img-file" accept="image/png,image/jpeg,image/webp" hidden></label>` : ""}
    </div>`;
  }

  function elementHtml() {
    const options = images.filter((i) => i.target === "candidate");
    const main = options.find((i) => i.approved);
    // the sheet is valid for the currently approved reference; those of an old reference disappear from here
    const sheet = images.filter((i) => i.target === "sheet" && main && i.refs[0] === main.id);
    return `<div class="section-title">${esc(t("cr.img.title"))}</div>
      <p class="muted">${esc(t("cr.img.help"))}</p>${controls(true)}${archiveButtons(["frame"])}
      <div class="shots">${options.map((i) => card(i)).join("")}</div>
      ${main ? `<div class="section-title">${esc(t("cr.img.sheet"))}</div><p class="muted">${esc(t("cr.img.sheetHelp"))}</p>
        ${canEdit() && engine() ? `<div class="actions"><button class="btn btn-sm" data-act="sheet">${esc(t(sheet.length ? "cr.img.sheetAgain" : "cr.img.sheetMake"))}</button></div>` : ""}
        <div class="shots">${sheet.map((i) => card(i, t("cr.view." + i.view))).join("")}</div>`
        : `<p class="muted">${esc(t("cr.img.needApproval"))}</p>`}`;
  }

  // animation: only on scenes (not on the cover or chapters) and from the approved frame
  function clipHtml(sid, frames) {
    if (!sid.startsWith("s")) return "";
    const clips = images.filter((i) => i.target === "clip" && i.scene_id === sid);
    const motor = engines.find((e) => e.video);
    let button = "";
    const ready = frames.filter((i) => i.status === "done");
    if (canEdit()) {
      // the block is never empty: either the button or what is missing for it to appear
      if (!motor || motor.state !== "ready") button = `<p class="muted">${esc(t("cr.video.noAnimation"))}</p>`;
      else if (ready.some((i) => i.approved) || ready.length === 1)
        button = `<div class="actions"><button class="btn btn-sm btn-primary" data-act="clip">${esc(t("cr.video.animate"))}</button><span class="muted">${esc(t("cr.video.animateHelp"))}</span></div>`;
      else button = `<p class="muted">${esc(t(ready.length ? "cr.video.pickFrame" : "cr.video.needFrame"))}</p>`;
    }
    return button || clips.length ? `${button}<div class="shots">${clips.map((i) => card(i)).join("")}</div>` : "";
  }

  function sceneHtml(sid) {
    const mine = images.filter((i) => i.target === "scene" && i.scene_id === sid);
    const label = sid.startsWith("s") ? "cr.img.scene" : "cr.img.illustration";
    const kinds = sid.startsWith("s") ? ["frame", "clip"] : ["frame"];
    const scene = sid.startsWith("s");
    const clip = clipHtml(sid, mine);
    return `<div class="block"><div class="block-title">${scene ? "2. " : ""}${esc(t(label))}</div>${controls(false)}${archiveButtons(kinds)}
      <div class="shots">${mine.map((i) => card(i)).join("")}</div></div>
      ${clip.trim() ? `<div class="block"><div class="block-title">3. ${esc(t("cr.video.animation"))}</div>${clip}</div>` : ""}`;
  }

  function videoHtml() {
    const made = images.filter((i) => i.target === "video");
    const voices = videoOptions.voices[open.data.language] || [];
    const form = canEdit() ? `<div class="actions">
        <label><input type="checkbox" id="v-narration" ${videoOptions.narration ? "checked" : "disabled"}> ${esc(t("cr.video.narration"))}</label>
        <label>${esc(t("cr.video.voice"))} <select class="select" id="v-voice" ${videoOptions.narration ? "" : "disabled"}>${voices.map((v) => `<option value="${v}">${esc(v.slice(3))}</option>`).join("")}</select></label>
        <label><input type="checkbox" id="v-subtitles" checked> ${esc(t("cr.video.subtitles"))}</label>
        <label>${esc(t("cr.video.transition"))} <select class="select" id="v-transition">
          <option value="none">${esc(t("cr.video.cut"))}</option><option value="fade">${esc(t("cr.video.fade"))}</option></select></label>
        <label><input type="checkbox" id="v-music" ${music ? "checked" : "disabled"}> ${esc(t("cr.video.useMusic"))}</label>
        <button class="btn btn-primary" data-act="video">${esc(t("cr.video.build"))}</button></div>
        ${videoOptions.narration ? "" : `<p class="muted">${esc(t("cr.video.noNarration"))}</p>`}
        <div class="actions"><label class="btn btn-sm">${esc(t(music ? "cr.video.musicReplace" : "cr.video.musicUpload"))}<input type="file" class="music-file" accept=".mp3,.m4a,.ogg,.wav,.flac,audio/*" hidden></label>
          ${music ? `<audio src="/api/create/projects/${open.id}/music?file=1&v=${Date.now()}" controls preload="none"></audio>
          <button class="btn btn-sm btn-danger" data-act="music-delete">${esc(t("cr.remove"))}</button>` : ""}</div>
        <p class="muted">${esc(t("cr.video.musicHelp"))}</p>` : "";
    return `<div class="section-title">${esc(t("cr.video.title"))}</div><p class="muted">${esc(t("cr.video.help"))}</p>${form}
      <div class="shots">${made.map((i) => card(i, "#" + i.id)).join("")}</div>`;
  }

  function audiobookHtml(enabled) {
    const made = images.filter((i) => i.target === "audiobook");
    const voices = videoOptions.voices[open.data.language] || [];
    let form = "";
    if (!enabled) form = `<p class="muted">${esc(t("cr.err.format_disabled"))}</p>`;
    else if (!videoOptions.narration) form = `<p class="muted">${esc(t("cr.video.noNarration"))}</p>`;
    else if (canEdit()) form = `<div class="actions">
        <label>${esc(t("cr.video.voice"))} <select class="select" id="a-voice">${voices.map((v) => `<option value="${v}">${esc(v.slice(3))}</option>`).join("")}</select></label>
        <select class="select" id="a-format"><option value="m4b">M4B</option><option value="mp3">MP3</option></select>
        <button class="btn btn-primary btn-sm" data-act="audiobook">${esc(t("cr.audio.build"))}</button></div>`;
    return `<div class="field"><label>${esc(t("cr.audio.title"))}</label></div><p class="muted">${esc(t("cr.audio.help"))}</p>${form}
      <div class="shots">${made.map((i) => card(i, "#" + i.id)).join("")}</div>`;
  }

  function draw() {
    const boxes = document.querySelectorAll("[data-images]");
    const next = JSON.stringify([images, engines, music, indexing, VFI18N.lang, boxes.length, upscaleFor, useFor]);
    if (next === signature && [...boxes].every((b) => b.innerHTML)) return;
    signature = next;
    boxes.forEach((box) => {
      const kind = box.dataset.images;
      // the voice and subtitle choices survive the redraw
      const keep = [...box.querySelectorAll("#v-narration, #v-voice, #v-subtitles, #v-transition, #a-voice, #a-format")].map((el) => [el.id, el.type === "checkbox" ? el.checked : el.value]);
      const html = kind === "gallery" ? galleryHtml() : kind === "element" ? elementHtml() : kind === "video" ? videoHtml() : kind === "audiobook" ? audiobookHtml(box.dataset.enabled === "1") : sceneHtml(kind);
      if (html === box.vfHtml && box.innerHTML) return;
      box.vfHtml = html;
      // the existing player goes back into place: approving or continuing does not reload the video
      const players = [...box.querySelectorAll("video, audio")];
      box.innerHTML = html;
      box.querySelectorAll("video, audio").forEach((el) => {
        const old = players.find((p) => p.getAttribute("src") === el.getAttribute("src"));
        if (old) el.replaceWith(old);
      });
      keep.forEach(([id, value]) => { const el = box.querySelector("#" + id); if (el && !el.disabled) el[el.type === "checkbox" ? "checked" : "value"] = value; });
      bind(box);
    });
  }

  async function post(body) {
    await api(base(), "POST", body);
    await refresh();
    schedule();
  }

  function bind(box) {
    const gallery = box.dataset.images === "gallery";
    const sid = gallery || box.dataset.images === "element" ? null : box.dataset.images;
    const target = gallery ? "image" : sid ? "scene" : "candidate";
    box.querySelectorAll("#i-prompt, #i-ratio, #i-size, #i-count").forEach((el) => {
      if (draft[el.id] !== undefined) el.value = draft[el.id];
      el.addEventListener("input", () => { draft[el.id] = el.value; });
    });
    const select = box.querySelector(".img-engine");
    if (select) select.onchange = () => localStorage.setItem("vf-img-engine", select.value);
    const file = box.querySelector(".img-file");
    if (file) file.onchange = () => run(async () => {
      const form = new FormData();
      form.append("file", file.files[0]);
      const r = await fetch(base() + "/upload", { method: "POST", body: form });
      if (!r.ok) throw new Error(t("cr.img.err.upload"));
      await refresh();
    });
    const track = box.querySelector(".music-file");
    if (track) track.onchange = () => run(async () => {
      const form = new FormData();
      form.append("file", track.files[0]);
      const r = await fetch(`/api/create/projects/${open.id}/music`, { method: "POST", body: form });
      if (!r.ok) throw new Error(t("cr.video.musicError"));
      music = (await r.json()).music;
      draw();
    });
    box.querySelectorAll("[data-act]").forEach((button) => button.onclick = () => run(async () => {
      const act = button.dataset.act;
      const id = Number(button.closest(".shot")?.dataset.id);
      const img = images.find((i) => i.id === id);
      if (act === "generate") {
        // the frame is based on what is saved: saves the card or script first
        if (dirty) await save();
        const count = box.querySelector(".img-count");
        if (gallery) {
          const prompt = box.querySelector("#i-prompt").value.trim();
          if (!prompt) throw new Error(t("cr.img.err.instruction_required"));
          return post({ target, instruction: prompt, ratio: box.querySelector("#i-ratio").value,
            size: box.querySelector("#i-size").value, engine: box.querySelector(".img-engine").value, count: Number(count.value) });
        }
        return post({ target, scene_id: sid, engine: engine(), count: count ? Number(count.value) : 1 });
      }
      if (act === "pick-frame" || act === "pick-clip") {
        if (dirty) await save();
        const kind = act.slice(5);
        const url = base() + "/from-video";
        return VFPick.open({ kind, onPick: async (body) => {
          await api(url, "POST", { ...body, target: sid ? (kind === "clip" ? "clip" : "scene") : target, scene_id: sid });
          await refresh();
          schedule();
        } });
      }
      if (act === "sheet") return post({ target: "sheet", engine: engine() });
      if (act === "upscale") { upscaleFor = upscaleFor === id ? null : id; useFor = null; return draw(); }
      if (act === "use") { useFor = useFor === id ? null : id; upscaleFor = null; return draw(); }
      if (act === "upscale-run") {
        const card_ = button.closest(".shot");
        await api(`/api/create/images/${id}/upscale`, "POST", { factor: Number(card_.querySelector(".up-factor").value),
          content: card_.querySelector(".up-content").value, engine: card_.querySelector(".up-engine").value });
        upscaleFor = null;
        await refresh();
        return schedule();
      }
      if (act === "use-run") {
        const card_ = button.closest(".shot");
        const chosen = card_.querySelector(".use-element").value;
        const body = chosen ? { element_id: Number(chosen) }
          : { name: card_.querySelector(".use-name").value.trim(), kind: card_.querySelector(".use-kind").value };
        const { element } = await api(`/api/create/images/${id}/use`, "POST", body);
        const known = elements.find((e) => e.id === element.id);
        if (known) known.reference = true;
        else elements.push({ id: element.id, name: element.name, kind: body.kind, access: "owner", reference: true });
        collect(); render();    // the element can already be marked in this project
        useFor = null;
        draw();
        return msg(t("cr.use.done", { name: element.name }));
      }
      if (act === "clip") {
        if (dirty) await save();
        // with a single frame, animating already approves it
        const frames = images.filter((i) => i.target === "scene" && i.scene_id === sid && i.status === "done");
        if (!frames.some((i) => i.approved)) await api(`/api/create/images/${frames[0].id}/approve`, "POST", { approved: true });
        return post({ target: "clip", scene_id: sid });
      }
      if (act === "video") {
        const choice = { narration: box.querySelector("#v-narration").checked, voice: box.querySelector("#v-voice").value,
          subtitles: box.querySelector("#v-subtitles").checked, transition: box.querySelector("#v-transition").value,
          music: box.querySelector("#v-music").checked };
        if (dirty) await save();
        await api(`/api/create/projects/${open.id}/video`, "POST", choice);
        await refresh();
        return schedule();
      }
      if (act === "audiobook") {
        const choice = { voice: box.querySelector("#a-voice").value, format: box.querySelector("#a-format").value };
        if (dirty) await save();
        await api(`/api/create/projects/${open.id}/book/audiobook`, "POST", choice);
        await refresh();
        return schedule();
      }
      if (act === "music-delete") {
        music = (await api(`/api/create/projects/${open.id}/music`, "DELETE")).music;
        return draw();
      }
      if (act === "approve") { await api(`/api/create/images/${id}/approve`, "POST", { approved: !img.approved }); return refresh(); }
      if (act === "continue") {
        if (dirty) await save();
        button.disabled = true;
        const made = await api(`/api/create/images/${id}/continue`, "POST", {});
        open = made.item;
        render();
        await refresh();
        const next = document.querySelector(`.scene[data-id="${made.scene_id}"]`);
        if (next) {
          // no notice at the top (it would pull the screen there): the field already asks what happens
          next.querySelector('[data-s="action"]').focus({ preventScroll: true });
          next.scrollIntoView({ behavior: "smooth", block: "start" });
        }
        return;
      }
      if (act === "delete") {
        if (!confirm(t("cr.img.confirmDelete"))) return;
        await api(`/api/create/images/${id}`, "DELETE");
        return refresh();
      }
      if (act === "adjust") {
        const instruction = prompt(t("cr.img.adjustPrompt"));
        if (!instruction || !instruction.trim()) return;
        return post({ target: img.target, scene_id: sid, view: gallery ? "" : img.view, engine: engine(), source_id: id, instruction });
      }
    }));
  }

  window.VFImg = { mount, redraw: () => { signature = ""; draw(); } };
})();
