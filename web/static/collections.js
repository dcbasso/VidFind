/* VidFind — Collections: names for the archive folders, selection list and registry.
   Depends on i18n.js. The folder is the value sent to the API; the name is only what is shown. */
(function () {
  const PREFIX = /^(raw|4k|1080p|720p|converted)$/i;
  let list = [];
  let hidden = [];   // config.hidden_folder_segments: removed from the label while the collection has not been renamed
  const t = (k, v) => VFI18N.t(k, v);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function key(folder) {
    const parts = String(folder || "").split("/").filter((p) => p && p !== ".");
    if (parts.length && PREFIX.test(parts[0])) parts.shift();
    return parts.join("/");
  }

  async function load() {
    const r = await fetch("/api/collections").catch(() => null);
    if (r && r.ok) list = (await r.json()).collections;
    return list;
  }

  function label(folder) {
    const k = key(folder);
    const c = list.find((x) => x.folder === k);
    if (!k) return c ? c.name : t("coll.none");      // default collection, can be renamed
    if (c && c.name !== c.folder) return c.name;
    return k.split("/").filter((p) => !hidden.includes(p.toLowerCase())).join("/") || k;
  }

  async function send(url, method, body) {
    const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) {
      const code = "coll.err." + d.error;
      throw new Error(t(code) === code ? t("coll.err.failed") : t(code));
    }
    return d;
  }

  /* Fills a <select>. opts: value, empty (text key of the empty option), extra (folder not yet registered). */
  function fill(select, opts = {}) {
    let value = opts.value ?? select.value;
    if (value === "__new__") value = "";
    const items = list.filter((c) => c.folder).map((c) => [c.folder, c.name]);
    [opts.extra, value].forEach((f) => { if (f && !items.some(([v]) => v === f)) items.push([f, f]); });
    select.innerHTML = (opts.empty ? `<option value="">${esc(opts.empty === "coll.none" ? label("") : t(opts.empty))}</option>` : "")
      + items.map(([v, n]) => `<option value="${esc(v)}">${esc(n)}</option>`).join("")
      + `<option value="__new__">${esc(t("coll.new"))}</option>`;
    select.value = value;
    if (select.selectedIndex < 0) select.selectedIndex = 0;
    let previous = select.value;
    select.onchange = async () => {
      if (select.value !== "__new__") { previous = select.value; return; }
      const name = (prompt(t("coll.newPrompt")) || "").trim();
      select.value = previous;
      if (!name) return;
      try {
        const d = await send("/api/collections", "POST", { name });
        await load();
        fill(select, Object.assign({}, opts, { value: d.collection.folder }));
        select.dispatchEvent(new Event("input"));
      } catch (e) { alert(e.message); }
    };
  }

  /* Registry (Admin tab). flash(msg, error) shows the result. */
  async function manager(el, flash) {
    await load();
    el.innerHTML = `
      <div class="section-title">${t("coll.title")}</div>
      <p class="muted" style="margin-bottom:14px">${t("coll.intro")}</p>
      <form class="grid-2" data-coll="new" style="margin-bottom:18px">
        <div class="field"><label>${t("coll.name")}</label><input class="input" name="name" maxlength="200" required></div>
        <div class="field"><label>${t("coll.description")}</label><input class="input" name="description" maxlength="500"></div>
        <div><button class="btn btn-primary" type="submit">${t("coll.create")}</button></div>
      </form>
      ${list.length ? `<table class="table"><thead><tr><th>${t("coll.name")}</th><th>${t("coll.description")}</th>
        <th>${t("coll.folder")}</th><th>${t("coll.videos")}</th><th></th></tr></thead><tbody>${list.map((c) => `
        <tr data-id="${c.id}">
          <td><input class="input" name="name" maxlength="200" value="${esc(c.name)}" ${c.can_edit ? "" : "disabled"}></td>
          <td><input class="input" name="description" maxlength="500" value="${esc(c.description)}" ${c.can_edit ? "" : "disabled"}></td>
          <td class="muted"><code>${esc(c.folder || "RAW/")}</code></td>
          <td>${c.videos}</td>
          <td style="white-space:nowrap">${c.can_edit ? `<button class="btn btn-sm" type="button" data-coll="save">${t("common.save")}</button>
            ${c.videos || !c.folder ? "" : `<button class="btn btn-sm btn-danger" type="button" data-coll="delete">${t("common.remove")}</button>`}` : ""}</td>
        </tr>`).join("")}</tbody></table>` : `<div class="muted">${t("coll.empty")}</div>`}`;

    const run = async (fn, ok) => {
      try { await fn(); flash(t(ok), false); await manager(el, flash); }
      catch (e) { flash(e.message, true); }
    };
    el.querySelector("form").onsubmit = (e) => {
      e.preventDefault();
      const f = new FormData(e.target);
      run(() => send("/api/collections", "POST", Object.fromEntries(f)), "coll.created");
    };
    el.querySelectorAll("tr[data-id]").forEach((tr) => {
      const c = list.find((x) => x.id === Number(tr.dataset.id));
      const field = (n) => tr.querySelector(`[name=${n}]`).value;
      tr.querySelector("[data-coll=save]")?.addEventListener("click", () =>
        run(() => send("/api/collections/" + c.id, "PATCH", { name: field("name"), description: field("description") }), "coll.saved"));
      tr.querySelector("[data-coll=delete]")?.addEventListener("click", () => {
        if (confirm(t("coll.confirmDelete", { name: c.name }))) run(() => send("/api/collections/" + c.id, "DELETE"), "coll.deleted");
      });
    });
  }

  window.VFColl = { load, label, key, fill, manager, hide: (s) => { hidden = s.map((x) => x.toLowerCase()); } };
})();
