// VidFind — imagens da aba Criar. Usa os globais de create.html (open, api, run, msg, t, esc, canEdit).
// Só redesenha os blocos de imagem: o que está sendo digitado na ficha ou no roteiro não se perde.
(function () {
  "use strict";
  const POLL_MS = 3000;
  let engines = [], images = [], indexing = false, timer = null, signature = "", itemId = null;

  const base = () => `/api/create/${open.type === "element" ? "elements" : "projects"}/${open.id}/images`;
  const engine = () => {
    const saved = localStorage.getItem("vf-img-engine");
    const ready = engines.filter((e) => e.state === "ready");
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
    return `<figure class="shot ${img.approved ? "approved" : ""}" data-id="${img.id}">
      ${done ? `<a href="/api/create/images/${img.id}/file" target="_blank" rel="noopener"><img src="/api/create/images/${img.id}/file" loading="lazy" alt="${esc(img.instruction || t("cr.img.alt"))}"></a>`
             : `<div class="shot-wait">${esc(status(img))}</div>`}
      <figcaption>${extra ? `<b>${esc(extra)}</b> ` : ""}${img.instruction ? `<span class="muted">${esc(img.instruction)}</span>` : ""}
        <div class="actions">
          ${done && edit ? `<button class="btn btn-sm ${img.approved ? "btn-primary" : ""}" data-act="approve">${esc(t(img.approved ? "cr.approved" : "cr.img.approve"))}</button>
            <button class="btn btn-sm" data-act="adjust">${esc(t("cr.img.adjust"))}</button>` : ""}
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
    const options = engines.map((e) => `<option value="${e.id}" ${e.id === engine() ? "selected" : ""} ${e.state === "ready" ? "" : "disabled"}>${esc(e.label)} · ${esc(e.license)}${e.state === "ready" ? "" : " · " + esc(t("cr.img.short." + e.state))}</option>`).join("");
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

  function sceneHtml(sid) {
    const mine = images.filter((i) => i.target === "scene" && i.scene_id === sid);
    return `<div class="field"><label>${esc(t("cr.img.scene"))}</label></div>${controls(false)}
      <div class="shots">${mine.map((i) => card(i)).join("")}</div>`;
  }

  function draw() {
    const boxes = document.querySelectorAll("[data-images]");
    const next = JSON.stringify([images, engines, indexing, VFI18N.lang, boxes.length]);
    if (next === signature && [...boxes].every((b) => b.innerHTML)) return;
    signature = next;
    boxes.forEach((box) => {
      box.innerHTML = box.dataset.images === "element" ? elementHtml() : sceneHtml(box.dataset.images);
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
