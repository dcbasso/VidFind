/* Perfis de conversão: seletor usado no Downloader, no Upload e na importação, e a gestão em /profile. */
(function () {
  const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const KEY = "vf-conv";
  const ERRORS = ["name_invalid", "too_many_profiles", "insufficient_scope"];
  const CODEC = { h264: "H.264", h265: "H.265" };

  async function api(url, method, body) {
    const r = await fetch(url, { method: method || "GET", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(t("conv.err." + (ERRORS.includes(d.error) ? d.error : "failed")));
    return d;
  }
  const height = (h) => (h ? t("conv.upTo", { h }) : t("conv.original"));
  function summary(s) {
    return [CODEC[s.codec], height(s.height), s.crf === null || s.crf === undefined ? t("conv.q." + s.quality) : "CRF " + s.crf,
      s.fps ? s.fps + " fps" : "", s.audio_kbps + " kbps"].filter(Boolean).join(" · ");
  }

  /* Seletor. `selected()` devolve os ids; a última escolha fica no navegador.
     `rawSafe`: true/false se já se sabe que o original toca no navegador; null se ainda não dá para saber. */
  async function picker(box, opts) {
    opts = opts || {};
    let data;
    try { data = await api("/api/conversion-profiles"); }
    catch (e) { box.textContent = e.message; return { selected: () => { throw e; }, setRawSafe() {} }; }
    let rawSafe = opts.rawSafe === undefined ? null : opts.rawSafe, saved = null;
    try { saved = JSON.parse(localStorage.getItem(KEY)); } catch (e) { /* sem escolha salva */ }
    const known = data.profiles.map((p) => p.id);
    const on = opts.selected || (Array.isArray(saved) ? saved.filter((i) => known.includes(i)) : data.default_ids);
    box.innerHTML = `<div class="conv-list">${data.profiles.map((p) => `
      <label class="conv-item"><input type="checkbox" value="${p.id}" ${on.includes(p.id) ? "checked" : ""}>
        <span><b>${esc(p.name)}</b><small>${esc(summary(p.spec))}</small></span></label>`).join("")}</div>
      <div class="conv-hint" role="status"></div>
      <a class="conv-link" href="/profile#conversion" target="_blank" rel="noopener">${t("conv.manage")}</a>`;
    const hint = box.querySelector(".conv-hint");
    const selected = () => [...box.querySelectorAll("input:checked")].map((x) => Number(x.value));
    function sync() {
      const ids = selected(), h264 = data.profiles.some((p) => ids.includes(p.id) && p.spec.codec === "h264");
      hint.textContent = h264 ? t("conv.each") : rawSafe === false ? t("conv.unsafe") : rawSafe ? t("conv.usesOriginal") : t("conv.maybeUnsafe");
      hint.classList.toggle("warn", !h264 && rawSafe !== true);
      box.querySelectorAll("input:not(:checked)").forEach((x) => { x.disabled = ids.length >= data.max_per_video; });
    }
    box.onchange = () => { localStorage.setItem(KEY, JSON.stringify(selected())); sync(); };
    sync();
    return { selected, setRawSafe(v) { rawSafe = v; sync(); } };
  }

  /* Gestão dos perfis pessoais. */
  async function manager(box) {
    let data, editing = null;      // editing: null | { id?, name, spec }
    const opt = (v, label, cur) => `<option value="${v}" ${String(v) === String(cur) ? "selected" : ""}>${label}</option>`;
    const sel = (key, labels, cur) => `<div class="field"><label for="cv-${key}">${t("conv.f." + key)}</label>
      <select class="select" id="cv-${key}">${data.options[key].map((v) => opt(v, labels(v), cur)).join("")}</select></div>`;

    function form() {
      const s = editing.spec, auto = s.crf === null || s.crf === undefined;
      return `<form id="cv-form" class="conv-form">
        <div class="field"><label for="cv-name">${t("conv.f.name")}</label><input class="input" id="cv-name" maxlength="60" required value="${esc(editing.name)}"></div>
        <div class="grid-2">${sel("codec", (v) => CODEC[v], s.codec)}${sel("height", height, s.height)}</div>
        <div class="conv-hint" id="cv-codec-hint"></div>
        ${sel("quality", (v) => t("conv.q." + v), s.quality)}
        <details ${auto && s.speed === "medium" && !s.fps && s.audio_kbps === 128 ? "" : "open"}><summary>${t("conv.advanced")}</summary>
          <div class="grid-2">${sel("speed", (v) => t("conv.s." + v), s.speed)}${sel("fps", (v) => (v ? t("conv.upToFps", { n: v }) : t("conv.original")), s.fps)}</div>
          <div class="grid-2">${sel("audio_kbps", (v) => v + " kbps", s.audio_kbps)}
            <div class="field"><label for="cv-crf">${t("conv.f.crf")}</label><input class="input" id="cv-crf" type="number" step="1"
              min="${data.options.crf[0]}" max="${data.options.crf[1]}" value="${auto ? "" : s.crf}"></div></div>
          <div class="conv-hint">${t("conv.crfHelp")}</div>
        </details>
        <div class="row" style="gap:8px"><button class="btn btn-primary" type="submit">${t("conv.save")}</button>
          <button class="btn" type="button" data-cv="cancel">${t("conv.cancel")}</button></div></form>`;
    }

    function render(msg) {
      box.innerHTML = data.profiles.map((p) => `<div class="conv-row"><span><b>${esc(p.name)}</b><small>${esc(summary(p.spec))}</small></span>
          <span class="conv-acts">${p.system ? `<small>${t("conv.system")}</small>` : `<button class="btn" data-cv="edit" data-id="${p.id}">${t("conv.edit")}</button>
            <button class="btn" data-cv="delete" data-id="${p.id}">${t("conv.delete")}</button>`}
            <button class="btn" data-cv="copy" data-id="${p.id}">${t("conv.copy")}</button></span></div>`).join("")
        + `<div class="conv-hint" role="status">${esc(msg || "")}</div>`
        + (editing ? form() : `<button class="btn btn-primary" data-cv="new">${t("conv.new")}</button>`);
      const f = box.querySelector("#cv-form");
      if (!f) return;
      const $ = (id) => f.querySelector("#cv-" + id);
      const sync = () => {
        $("codec-hint").textContent = $("codec").value === "h265" ? t("conv.h265Help") : "";
        $("crf").placeholder = data.options.crf_by_quality[$("codec").value][$("quality").value];
      };
      f.onchange = sync;
      sync();
      f.onsubmit = async (e) => {
        e.preventDefault();
        const num = (id) => Number($(id).value);
        const spec = { codec: $("codec").value, height: num("height"), quality: $("quality").value, speed: $("speed").value,
          fps: num("fps"), audio_kbps: num("audio_kbps"), crf: $("crf").value === "" ? null : num("crf") };
        editing = { ...editing, name: $("name").value, spec };
        await act(async () => {
          await api("/api/conversion-profiles" + (editing.id ? "/" + editing.id : ""), editing.id ? "PATCH" : "POST", { name: editing.name, spec });
          editing = null;
          return t("conv.saved");
        });
      };
    }
    async function act(fn) {
      let msg;
      try { msg = await fn(); data = await api("/api/conversion-profiles"); } catch (e) { msg = e.message; }
      render(msg);
    }
    box.onclick = (e) => {
      const b = e.target.closest("[data-cv]");
      if (!b) return;
      const p = data.profiles.find((x) => x.id === Number(b.dataset.id));
      const what = b.dataset.cv;
      if (what === "new") editing = { name: "", spec: { codec: "h264", height: 1080, quality: "balanced", crf: null, speed: "medium", fps: 0, audio_kbps: 128 } };
      if (what === "edit") editing = { id: p.id, name: p.name, spec: p.spec };
      if (what === "cancel") editing = null;
      if (what === "copy") return act(async () => { await api(`/api/conversion-profiles/${p.id}/duplicate`, "POST"); return t("conv.copied"); });
      if (what === "delete") {
        if (!confirm(t("conv.confirmDelete", { name: p.name }))) return;
        return act(async () => { await api("/api/conversion-profiles/" + p.id, "DELETE"); return t("conv.deleted"); });
      }
      render();
      const name = box.querySelector("#cv-name");
      if (name) name.focus();
    };
    try { data = await api("/api/conversion-profiles"); render(); } catch (e) { box.textContent = e.message; }
  }

  const css = document.createElement("style");
  css.textContent = `
    .conv-list { display: flex; flex-wrap: wrap; gap: 8px; }
    .conv-list label.conv-item { display: flex; flex-direction: row; align-items: flex-start; gap: 8px; padding: 8px 10px; border: 1px solid var(--color-neutral-700); border-radius: var(--radius-md, 6px); cursor: pointer; font-size: 13px; text-transform: none; letter-spacing: normal; }
    .conv-list label.conv-item:has(input:checked) { border-color: var(--color-accent); }
    .conv-item input { accent-color: var(--color-accent); margin-top: 2px; }
    .conv-item b, .conv-row b { display: block; font-weight: 500; }
    .conv-item small, .conv-row small { color: var(--color-neutral-400); font-size: 12px; }
    .conv-hint { font-size: 12px; color: var(--color-neutral-400); margin: 6px 0; }
    .conv-hint.warn { color: var(--color-accent-200, var(--color-accent)); }
    .conv-link { font-size: 12px; color: var(--color-accent); }
    .conv-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 0; border-bottom: 1px solid var(--color-neutral-800); }
    .conv-acts { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
    .conv-form { margin-top: 12px; }
    .conv-form summary { cursor: pointer; margin: 6px 0 10px; font-size: 13px; }`;
  document.head.appendChild(css);
  window.VFConv = { picker, manager };
})();
