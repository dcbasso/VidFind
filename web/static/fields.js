/* VidFind — Custom fields: card on the video, registry in Admin and matches in Search.
   Depends on i18n.js. The AI only suggests: nothing is saved without the person saving it. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const TYPES = ["text", "number", "date", "choice", "boolean"];

  async function api(url, method = "GET", body) {
    const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "failed");
    return d;
  }
  const errText = (e) => { const k = "fld.err." + e.message; return t(k) === k ? t("fld.err.failed") : t(k); };
  const shownValue = (type, value) => (type === "boolean" ? t(value === "yes" ? "fld.yes" : "fld.no") : value);

  // ── video card ─────────────────────────────────────────────────────────────
  // draft per video: the Details tab is redrawn (language, technical data) and must not lose what was typed
  const state = { path: null, fields: [], draft: {}, suggested: {}, fromAi: new Set(), msg: "" };

  function control(f) {
    const value = f.id in state.draft ? state.draft[f.id] : f.value || "";
    const id = `fld-${f.id}`;
    if (f.type === "choice" || f.type === "boolean") {
      const options = f.type === "boolean" ? ["yes", "no"] : [...f.options];
      if (value && !options.includes(value)) options.push(value);
      return `<select class="select" id="${id}" data-field="${f.id}"><option value="">${t("fld.empty")}</option>${options.map((o) =>
        `<option value="${esc(o)}" ${o === value ? "selected" : ""}>${esc(shownValue(f.type, o))}</option>`).join("")}</select>`;
    }
    const type = f.type === "date" ? "date" : "text";
    return `<input class="input" id="${id}" data-field="${f.id}" type="${type}" ${f.type === "number" ? 'inputmode="decimal"' : ""} maxlength="500" value="${esc(value)}">`;
  }

  function paintVideo(box) {
    if (!state.fields.length) {
      box.innerHTML = `<h2>${t("fld.title")}</h2><p class="cut-note">${t("fld.none")} <a href="/admin#fields">${t("fld.define")}</a></p>`;
      return;
    }
    box.innerHTML = `<h2>${t("fld.title")}</h2><p class="cut-note">${t("fld.help")}</p>
      <form class="fld-form">
        ${state.fields.map((f) => {
          const s = state.suggested[f.id];
          return `<div class="fld-row"><label for="fld-${f.id}">${esc(f.name)}</label>${control(f)}
            ${f.source === "ai" && f.value ? `<small>${t("fld.byAi", { name: esc(f.updated_by || "—") })}</small>` : ""}
            ${s !== undefined ? `<p class="fld-suggest"><span>${t("fld.suggestion")}: <b>${esc(shownValue(f.type, s))}</b></span>
              <button type="button" class="btn btn-sm" data-use="${f.id}" aria-label="${esc(t("fld.useFor", { name: f.name }))}">${t("fld.use")}</button></p>` : ""}</div>`;
        }).join("")}
        <div class="fld-actions">
          <button type="submit" class="btn btn-primary">${t("fld.save")}</button>
          <button type="button" class="btn" data-suggest>${t("fld.suggest")}</button>
        </div>
        <p class="cut-note" role="status">${state.msg ? esc(t(state.msg)) : ""}</p>
      </form>`;
  }

  function bindVideo(box) {
    if (box.dataset.bound) return;
    box.dataset.bound = "1";
    const changed = (e) => {
      const id = e.target.dataset && e.target.dataset.field;
      if (!id) return;
      state.draft[id] = e.target.value;
      state.fromAi.delete(Number(id));
    };
    box.addEventListener("input", changed);
    box.addEventListener("change", changed);
    box.addEventListener("click", async (e) => {
      const use = e.target.closest("[data-use]");
      if (use) {
        const id = Number(use.dataset.use);
        state.draft[id] = state.suggested[id];
        state.fromAi.add(id);
        delete state.suggested[id];
        state.msg = "fld.used";
        paintVideo(box);
        return box.querySelector(`#fld-${id}`).focus();
      }
      const ask = e.target.closest("[data-suggest]");
      if (!ask) return;
      ask.disabled = true;
      const status = box.querySelector("[role=status]");
      status.textContent = t("fld.thinking");
      const path = state.path;
      try {
        const d = await api("/api/video/fields/suggest", "POST", { video_path: path });
        if (path !== state.path) return;
        state.suggested = {};
        state.fields.forEach((f) => {
          const now = f.id in state.draft ? state.draft[f.id] : f.value || "";
          if (d.suggestions[f.id] !== undefined && d.suggestions[f.id] !== now) state.suggested[f.id] = d.suggestions[f.id];
        });
        state.msg = Object.keys(state.suggested).length ? "fld.review" : "fld.noSuggestion";
        paintVideo(box);
      } catch (err) { status.textContent = errText(err); ask.disabled = false; }
    });
    box.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const d = await api("/api/video/fields", "PUT", { video_path: state.path, values: state.draft, from_ai: [...state.fromAi] });
        Object.assign(state, { fields: d.fields, draft: {}, fromAi: new Set(), msg: "fld.saved" });
        paintVideo(box);
      } catch (err) { box.querySelector("[role=status]").textContent = errText(err); }
    });
  }

  async function video(box, path) {
    if (state.path !== path) Object.assign(state, { path, fields: [], draft: {}, suggested: {}, fromAi: new Set(), msg: "" });
    bindVideo(box);
    try {
      state.fields = (await api("/api/video/fields?video_path=" + encodeURIComponent(path))).fields;
      paintVideo(box);
    } catch (e) { box.innerHTML = `<h2>${t("fld.title")}</h2><p class="cut-note">${esc(errText(e))}</p>`; }
  }

  // ── registry (Admin) ───────────────────────────────────────────────────────
  async function manager(pane, flash) {
    let fields, collections;
    try {
      [fields, collections] = await Promise.all([api("/api/fields").then((d) => d.fields), api("/api/collections").then((d) => d.collections)]);
    } catch (e) { return flash(errText(e), true); }
    const where = (f) => (f.collection_id === null ? t("fld.allColl") : f.collection_name);
    pane.innerHTML = `
      <div class="section-title">${t("fld.title")}</div>
      <p class="muted" style="margin-bottom:14px">${t("fld.intro")}</p>
      <form class="fld-new">
        <div class="grid-2">
          <div class="field"><label for="fn-name">${t("common.name")}</label><input class="input" id="fn-name" maxlength="60" required></div>
          <div class="field"><label for="fn-type">${t("fld.type")}</label><select class="select" id="fn-type">${TYPES.map((k) => `<option value="${k}">${t("fld.type." + k)}</option>`).join("")}</select></div>
          <div class="field"><label for="fn-coll">${t("coll.label")}</label><select class="select" id="fn-coll"><option value="">${t("fld.allColl")}</option>${collections.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select></div>
          <div class="field" id="fn-opts-box" hidden><label for="fn-opts">${t("fld.options")}</label><textarea class="input" id="fn-opts" rows="4"></textarea></div>
        </div>
        <div class="row" style="margin-bottom:16px">
          <button type="submit" class="btn btn-primary" id="fn-go">${t("fld.add")}</button>
          <button type="button" class="btn hidden" id="fn-cancel">${t("fld.cancel")}</button>
        </div>
      </form>
      ${!fields.length ? `<p class="muted">${t("fld.emptyList")}</p>` : `<table class="table"><thead><tr><th>${t("common.name")}</th><th>${t("fld.type")}</th><th>${t("coll.label")}</th><th>${t("fld.filled")}</th><th>${t("common.actions")}</th></tr></thead><tbody>${fields.map((f) => `
        <tr><td>${esc(f.name)}${f.options.length ? `<div class="muted">${esc(f.options.join(", "))}</div>` : ""}</td><td>${t("fld.type." + f.type)}</td><td>${esc(where(f))}</td><td>${f.videos}</td>
          <td><button type="button" class="btn btn-sm" data-edit="${f.id}" aria-label="${esc(t("fld.editName", { name: f.name }))}">${t("fld.edit")}</button>
              <button type="button" class="btn btn-sm btn-danger" data-del="${f.id}" aria-label="${esc(t("fld.removeName", { name: f.name }))}">${t("common.remove")}</button></td></tr>`).join("")}</tbody></table>`}`;
    const $ = (s) => pane.querySelector(s);
    let editing = null;
    const sync = () => { $("#fn-opts-box").hidden = $("#fn-type").value !== "choice"; };
    const reset = () => {
      editing = null; $(".fld-new").reset(); $("#fn-type").disabled = $("#fn-coll").disabled = false;
      $("#fn-go").textContent = t("fld.add"); $("#fn-cancel").classList.add("hidden"); sync();
    };
    $("#fn-type").onchange = sync;
    $("#fn-cancel").onclick = reset;
    $(".fld-new").onsubmit = async (e) => {
      e.preventDefault();
      const body = { name: $("#fn-name").value, options: $("#fn-opts").value.split("\n").map((s) => s.trim()).filter(Boolean) };
      try {
        if (editing) await api("/api/fields/" + editing.id, "PATCH", body);
        else await api("/api/fields", "POST", { ...body, type: $("#fn-type").value, collection_id: $("#fn-coll").value ? Number($("#fn-coll").value) : null });
        flash(t("fld.saved"));
        manager(pane, flash);
      } catch (err) { flash(errText(err), true); }
    };
    pane.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => {
      editing = fields.find((f) => f.id === Number(b.dataset.edit));
      $("#fn-name").value = editing.name; $("#fn-type").value = editing.type; $("#fn-coll").value = editing.collection_id || "";
      $("#fn-opts").value = editing.options.join("\n");
      $("#fn-type").disabled = $("#fn-coll").disabled = true;
      $("#fn-go").textContent = t("fld.saveField"); $("#fn-cancel").classList.remove("hidden");
      sync(); $("#fn-name").focus();
    });
    pane.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
      const f = fields.find((x) => x.id === Number(b.dataset.del));
      if (!confirm(t("fld.confirmDelete", { name: f.name, n: f.videos }))) return;
      try { await api("/api/fields/" + f.id, "DELETE"); manager(pane, flash); } catch (err) { flash(errText(err), true); }
    });
  }

  // ── Search: videos where the text appears in a field ───────────────────────
  let hitSeq = 0;
  function hideHits() { hitSeq++; const box = document.getElementById("field-hits"); if (box) box.hidden = true; }
  async function showHits(box, q, folder) {
    const mine = ++hitSeq;
    let results = [];
    try { results = (await api("/api/fields/search?" + new URLSearchParams({ q, folder: folder || "" }))).results; } catch (e) { /* the main search goes on */ }
    if (mine !== hitSeq) return;
    box.hidden = !results.length;
    if (!results.length) return;
    box.innerHTML = `<h2>${t("fld.hits", { n: results.length })}</h2><ul>${results.map((r) => `<li><a href="/video?path=${encodeURIComponent(r.video_path)}">${esc(r.video_name)}</a>
      <span>${r.fields.map((f) => `${esc(f.name)}: ${esc(f.value)}`).join(" · ")}</span></li>`).join("")}</ul>`;
  }

  window.VFFields = { video, manager, showHits, hideHits };
})();
