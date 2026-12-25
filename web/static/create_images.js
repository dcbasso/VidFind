// VidFind — imagens da aba Criar. Usa os globais de create.html (open, api, run, msg, t, esc, canEdit).
// Só redesenha os blocos de imagem: o que está sendo digitado na ficha ou no roteiro não se perde.
(function () {
  "use strict";
  const POLL_MS = 3000;
  let engines = [], images = [], videoOptions = { voices: {}, narration: false }, music = null, indexing = false, timer = null, signature = "", itemId = null;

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
    if (itemId !== open.id) { images = []; itemId = open.id; }
    try {
      engines = (await api("/api/create/images/engines")).engines;
      if (open.type === "project") {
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

  function card(img, extra) {
    const done = img.status === "done";
    const edit = canEdit();
    const movie = img.target === "clip" || img.target === "video";
    const file = `/api/create/images/${img.id}/file`;
    const audio = img.target === "audiobook";
    const media = audio ? `<audio src="${file}" controls preload="metadata" style="display:block;width:100%"></audio>`
      : movie ? `<video src="${file}" controls preload="metadata" style="display:block;width:100%"></video>`
      : `<a href="${file}" target="_blank" rel="noopener"><img src="${file}" loading="lazy" alt="${esc(img.instruction || t("cr.img.alt"))}"></a>`;
    return `<figure class="shot ${img.approved ? "approved" : ""}" data-id="${img.id}">
      ${done ? media : `<div class="shot-wait">${esc(status(img))}</div>`}
      <figcaption>${extra ? `<b>${esc(extra)}</b> ` : ""}${img.instruction ? `<span class="muted">${esc(img.instruction)}</span>` : ""}
        <div class="actions">
          ${done && img.target === "video" ? `<a class="btn btn-sm btn-primary" href="${file}?download=1">${esc(t("cr.video.download"))}</a>` : ""}
          ${done && audio ? `<a class="btn btn-sm btn-primary" href="${file}?download=1">${esc(t("cr.video.download"))}</a>` : ""}
          ${done && edit && img.target !== "video" && !audio ? `<button class="btn btn-sm ${img.approved ? "btn-primary" : ""}" data-act="approve">${esc(t(img.approved ? "cr.approved" : "cr.img.approve"))}</button>` : ""}
          ${done && edit && !movie && !audio ? `<button class="btn btn-sm" data-act="adjust">${esc(t("cr.img.adjust"))}</button>` : ""}
          ${edit && img.status !== "running" ? `<button class="btn btn-sm btn-danger" data-act="delete">${esc(t("cr.remove"))}</button>` : ""}
        </div></figcaption></figure>`;
  }

  // o que falta para gerar neste servidor, na língua da tela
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
    // a folha vale para a referência aprovada agora; as de uma referência antiga somem daqui
    const sheet = images.filter((i) => i.target === "sheet" && main && i.refs[0] === main.id);
    return `<div class="section-title">${esc(t("cr.img.title"))}</div>
      <p class="muted">${esc(t("cr.img.help"))}</p>${controls(true)}
      <div class="shots">${options.map((i) => card(i)).join("")}</div>
      ${main ? `<div class="section-title">${esc(t("cr.img.sheet"))}</div><p class="muted">${esc(t("cr.img.sheetHelp"))}</p>
        ${canEdit() && engine() ? `<div class="actions"><button class="btn btn-sm" data-act="sheet">${esc(t(sheet.length ? "cr.img.sheetAgain" : "cr.img.sheetMake"))}</button></div>` : ""}
        <div class="shots">${sheet.map((i) => card(i, t("cr.view." + i.view))).join("")}</div>`
        : `<p class="muted">${esc(t("cr.img.needApproval"))}</p>`}`;
  }

  // animação: só nas cenas (não na capa nem nos capítulos) e a partir do quadro aprovado
  function clipHtml(sid, frames) {
    if (!sid.startsWith("s")) return "";
    const clips = images.filter((i) => i.target === "clip" && i.scene_id === sid);
    const motor = engines.find((e) => e.video);
    let button = "";
    if (canEdit() && frames.some((i) => i.approved)) {
      button = motor && motor.state === "ready"
        ? `<div class="actions"><button class="btn btn-sm" data-act="clip">${esc(t("cr.video.animate"))}</button><span class="muted">${esc(t("cr.video.animateHelp"))}</span></div>`
        : `<p class="muted">${esc(t("cr.video.noAnimation"))}</p>`;
    }
    return `${button}<div class="shots">${clips.map((i) => card(i)).join("")}</div>`;
  }

  function sceneHtml(sid) {
    const mine = images.filter((i) => i.target === "scene" && i.scene_id === sid);
    const label = sid.startsWith("s") ? "cr.img.scene" : "cr.img.illustration";
    return `<div class="field"><label>${esc(t(label))}</label></div>${controls(false)}
      <div class="shots">${mine.map((i) => card(i)).join("")}</div>${clipHtml(sid, mine)}`;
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
    const next = JSON.stringify([images, engines, music, indexing, VFI18N.lang, boxes.length]);
    if (next === signature && [...boxes].every((b) => b.innerHTML)) return;
    signature = next;
    boxes.forEach((box) => {
      const kind = box.dataset.images;
      // as escolhas de voz e legenda sobrevivem ao redesenho
      const keep = [...box.querySelectorAll("#v-narration, #v-voice, #v-subtitles, #v-transition, #a-voice, #a-format")].map((el) => [el.id, el.type === "checkbox" ? el.checked : el.value]);
      box.innerHTML = kind === "element" ? elementHtml() : kind === "video" ? videoHtml() : kind === "audiobook" ? audiobookHtml(box.dataset.enabled === "1") : sceneHtml(kind);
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
    const sid = box.dataset.images === "element" ? null : box.dataset.images;
    const target = sid ? "scene" : "candidate";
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
        // o quadro parte do que está salvo: grava a ficha ou o roteiro antes
        if (dirty) await save();
        const count = box.querySelector(".img-count");
        return post({ target, scene_id: sid, engine: engine(), count: count ? Number(count.value) : 1 });
      }
      if (act === "sheet") return post({ target: "sheet", engine: engine() });
      if (act === "clip") {
        if (dirty) await save();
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
      if (act === "delete") {
        if (!confirm(t("cr.img.confirmDelete"))) return;
        await api(`/api/create/images/${id}`, "DELETE");
        return refresh();
      }
      if (act === "adjust") {
        const instruction = prompt(t("cr.img.adjustPrompt"));
        if (!instruction || !instruction.trim()) return;
        return post({ target: img.target, scene_id: sid, view: img.view, engine: engine(), source_id: id, instruction });
      }
    }));
  }

  window.VFImg = { mount, redraw: () => { signature = ""; draw(); } };
})();
