// VidFind — ebook na aba Criar. Usa os globais de create.html (open, api, run, msg, save, t, esc, canEdit, meta).
(function () {
  "use strict";
  let cfg = { enabled: false, formats: [], all_formats: [], templates: [] };

  async function load() { cfg = await api("/api/create/ebook"); }
  const blank = () => ({ author: "", template: "illustrated", chapters: [] });

  function chapterCard(c, n) {
    const ro = canEdit() ? "" : "disabled";
    return `<div class="card chapter-box ${c.approved ? "approved" : ""}" data-cid="${esc(c.id || "")}" style="margin-top:12px">
      <div class="section-title">${esc(t("cr.book.chapter", { n }))}</div>
      <div class="field"><label>${esc(t("cr.s.title"))}</label><input class="input" data-c="title" data-f="x" value="${esc(c.title)}" ${ro}></div>
      <div class="field"><label>${esc(t("cr.book.summary"))}</label><textarea class="input" data-c="summary" data-f="x" ${ro}>${esc(c.summary)}</textarea></div>
      <div class="field"><label>${esc(t("cr.book.text"))}</label><textarea class="input chapter-text" data-c="text" data-f="x" maxlength="20000" ${ro}>${esc(c.text)}</textarea></div>
      <div class="actions">
        <label><input type="checkbox" data-c="approved" data-f="x" ${c.approved ? "checked" : ""} ${ro}> ${esc(t("cr.approved"))}</label>
        ${canEdit() ? `<input class="input grow ask" maxlength="2000" placeholder="${esc(t("cr.book.askPh"))}">
          <button class="btn btn-sm write">${esc(t(c.text ? "cr.book.rewrite" : "cr.book.write"))}</button>
          <button class="btn btn-sm btn-danger remove">${esc(t("cr.remove"))}</button>` : ""}
      </div>
      ${open.id && c.id ? `<div data-images="${esc(c.id)}"></div>` : ""}</div>`;
  }

  function html() {
    const d = open.data;
    if (d.output === "video") return "";
    if (!cfg.enabled) return `<div class="card" style="margin-top:12px"><p class="muted">${esc(t("cr.err.ebook_disabled"))}</p></div>`;
    const book = d.book || (d.book = blank());
    const ro = canEdit() ? "" : "disabled";
    const exports = cfg.all_formats.filter((f) => f !== "audiobook").map((f) => cfg.formats.includes(f)
      ? `<button class="btn btn-sm export" data-fmt="${f}">${f.toUpperCase()}</button>`
      : `<button class="btn btn-sm" disabled title="${esc(t("cr.err.format_disabled"))}">${f.toUpperCase()}</button>`).join("");
    return `<div class="card" id="book" style="margin-top:12px">
        <div class="section-title">${esc(t("cr.book.title"))}</div>
        <p class="muted">${esc(t("cr.book.help"))}</p>
        <div class="grid-2">
          <div class="field"><label>${esc(t("cr.book.author"))}</label><input class="input" id="b-author" data-f="x" maxlength="120" value="${esc(book.author)}" ${ro}></div>
          <div class="field"><label>${esc(t("cr.book.template"))}</label><select class="select" id="b-template" data-f="x" ${ro}>
            ${cfg.templates.map((v) => `<option value="${v}" ${v === book.template ? "selected" : ""}>${esc(t("cr.template." + v))}</option>`).join("")}</select></div>
        </div>
        ${canEdit() ? (meta.models.length ? `<div class="actions">
          <label>${esc(t("cr.book.chapters"))} <input class="input" type="number" id="b-count" min="1" max="30" value="5" style="width:80px"></label>
          <label>${esc(t("cr.book.words"))} <input class="input" type="number" id="b-words" min="80" max="1500" step="50" value="300" style="width:90px"></label>
          <select class="select" id="b-model">${meta.models.map((m) => `<option value="${m.id}">${esc(m.label)}</option>`).join("")}</select>
          <button class="btn btn-primary" id="b-outline">${esc(t("cr.book.outline"))}</button>
          <button class="btn" id="b-add">${esc(t("cr.book.add"))}</button></div>`
          : `<p class="muted">${esc(t("cr.err.no_model"))}</p><div class="actions"><button class="btn" id="b-add">${esc(t("cr.book.add"))}</button></div>`) : ""}
        <div class="actions"><span>${esc(t("cr.book.export"))}</span> ${exports}</div>
        <p class="muted">${esc(t("cr.book.exportHelp"))}</p>
        ${open.id ? `<div data-images="audiobook" data-enabled="${cfg.formats.includes("audiobook") ? 1 : 0}"></div>` : ""}
        ${open.id ? `<div class="field"><label>${esc(t("cr.book.cover"))}</label></div><div data-images="cover"></div>` : ""}
      </div>
      ${book.chapters.map((c, i) => chapterCard(c, i + 1)).join("")}`;
  }

  // Só sobrescreve o que está na tela: com o ebook escondido, os capítulos continuam como estavam.
  function collect() {
    const root = document.getElementById("book");
    if (!root || !open || !open.data.book) return;
    const book = open.data.book;
    book.author = document.getElementById("b-author").value;
    book.template = document.getElementById("b-template").value;
    book.chapters = [...document.querySelectorAll(".chapter-box")].map((box, i) => {
      const get = (k) => box.querySelector(`[data-c="${k}"]`);
      return { id: box.dataset.cid || null, elements: book.chapters[i]?.elements || [], title: get("title").value,
        summary: get("summary").value, text: get("text").value, approved: get("approved").checked };
    });
  }

  async function download(fmt) {
    const r = await fetch(`/api/create/projects/${open.id}/book/export/${fmt}`);
    if (!r.ok) throw new Error(errText(await r.json().catch(() => ({ error: "generic" }))));
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await r.blob());
    link.download = `${open.name}.${fmt}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  }

  function bind(redraw) {
    if (!document.getElementById("book")) return;
    const url = (suffix) => `/api/create/projects/${open.id}/book${suffix}`;
    const model = () => (document.getElementById("b-model") ? Number(document.getElementById("b-model").value) : undefined);
    const click = (el, fn) => { if (el) el.onclick = () => run(fn); };
    click(document.getElementById("b-add"), async () => {
      collect();
      open.data.book.chapters.push({ id: null, title: "", summary: "", text: "", elements: [...open.data.element_ids], approved: false });
      dirty = true; redraw();
    });
    click(document.getElementById("b-outline"), async () => {
      const count = Number(document.getElementById("b-count").value), chosen = model();
      collect();
      const written = open.data.book.chapters.some((c) => c.text);
      if (written && !confirm(t("cr.book.confirmReplace"))) return;
      await save();
      msg(t("cr.writing"));
      open = (await api(url("/outline"), "POST", { count, model_id: chosen, replace: written })).item;
      redraw(); msg(t("cr.book.outlined"));
    });
    document.querySelectorAll(".export").forEach((b) => click(b, async () => { if (dirty) await save(); await download(b.dataset.fmt); }));
    document.querySelectorAll(".chapter-box").forEach((box, i) => {
      click(box.querySelector(".remove"), async () => {
        if (!confirm(t("cr.book.confirmRemove"))) return;
        collect(); open.data.book.chapters.splice(i, 1); dirty = true; redraw();
      });
      click(box.querySelector(".write"), async () => {
        const ask = box.querySelector(".ask").value, words = Number(document.getElementById("b-words")?.value) || 300, chosen = model();
        await save();
        const cid = open.data.book.chapters[i].id;
        msg(t("cr.writing"));
        open = (await api(url(`/chapters/${cid}/write`), "POST", { words, instruction: ask, model_id: chosen })).item;
        redraw(); msg(t("cr.book.written"));
      });
    });
  }

  // liberação (só o admin vê), junto da liberação da área Criar
  function accessHtml() {
    return `<p style="margin-top:8px"><label><input type="checkbox" id="eb-editors" ${cfg.editors ? "checked" : ""}> ${esc(t("cr.book.allowEditors"))}</label></p>
      <div class="actions"><span>${esc(t("cr.book.allowFormats"))}</span> ${cfg.all_formats.map((f) =>
        `<label><input type="checkbox" class="eb-fmt" value="${f}" ${cfg.formats.includes(f) ? "checked" : ""}> ${f.toUpperCase()}</label>`).join(" ")}</div>`;
  }
  function bindAccess() {
    const patch = (body) => run(async () => { Object.assign(cfg, await api("/api/create/ebook", "PATCH", body)); msg(t("cr.saved")); });
    const editors = document.getElementById("eb-editors");
    if (editors) editors.onchange = () => patch({ editors: editors.checked });
    document.querySelectorAll(".eb-fmt").forEach((c) => c.onchange = () =>
      patch({ formats: [...document.querySelectorAll(".eb-fmt:checked")].map((x) => x.value) }));
  }

  window.VFBook = { load, html, collect, bind, accessHtml, bindAccess, blank };
})();
