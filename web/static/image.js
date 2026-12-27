/* VidFind — page of an archive image. Depends on i18n.js, collections.js and fields.js. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  const path = new URLSearchParams(location.search).get("path") || "";
  const vp = encodeURIComponent(path);
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (n) => Number(n).toLocaleString(VFI18N.locale(), { maximumFractionDigits: 1 });
  const bytes = (n) => (n >= 1048576 ? num(n / 1048576) + " MB" : num(n / 1024) + " KB");
  const EXIF = ["taken", "make", "model", "lens", "exposure", "aperture", "focal", "iso", "software", "artist", "copyright", "description"];
  let data = null, tags = [];

  async function api(url, method, body) {
    const r = await fetch(url, { method: method || "GET", headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(d.error || r.status), { status: r.status });
    return d;
  }
  const rows = (list) => list.map(([k, v]) => `<div class="meta-row"><span class="meta-label">${esc(k)}</span><span class="meta-value">${esc(v)}</span></div>`).join("");

  function paint() {
    const i = data.image;
    document.title = "VidFind · " + data.name;
    $("img-name").textContent = data.name;
    $("img-summary").textContent = `${i.width}×${i.height} · ${i.format} · ${bytes(i.size)}`;
    $("img-folder").textContent = data.folder || "RAW";
    $("img-orig").textContent = `${i.format} · ${i.width}×${i.height} · ${bytes(i.size)}`;
    $("img-file").innerHTML = rows([[t("img.format"), i.format + (i.animated ? " · " + t("img.animated") : "")],
      [t("img.dimensions"), `${i.width}×${i.height} (${num(i.width * i.height / 1e6)} MP)`], [t("img.mode"), i.mode],
      [t("img.size"), bytes(i.size)], [t("img.added"), new Date(data.created_at).toLocaleString(VFI18N.locale())]]);
    const shot = EXIF.filter((k) => i.exif[k]).map((k) => [t("img.exif." + k),
      k === "taken" ? i.exif[k].replace(/^(\d{4}):(\d\d):/, "$1-$2-") : i.exif[k]]);
    if (i.gps) shot.push([t("img.gps"), `${i.gps.lat}, ${i.gps.lon}`]);
    $("img-shot").innerHTML = shot.length ? rows(shot) : `<p class="cut-note">${t("img.noExif")}</p>`;
    const from = data.source;
    $("img-source").hidden = !from;
    if (from) {
      const at = from.time == null ? "" : Math.floor(from.time / 60) + ":" + String(Math.floor(from.time % 60)).padStart(2, "0");
      const href = `/video?path=${encodeURIComponent(from.video_path)}&t=${Math.floor(from.time || 0)}`;
      $("img-source").querySelector("div").innerHTML = `<p><a href="${href}">${esc(from.name)}</a></p><p class="cut-note">${esc(at)}</p>`;
    }
    const state = data.rights.state;
    $("rt-state").textContent = state === "expired" || state === "expiring" ? t("rt.state." + state) : t("rt.help");
  }

  // versions generated in the Converter
  let made = [];
  function paintMade() {
    $("img-conv-box").hidden = !made.length;
    $("img-conv").innerHTML = made.map((r) => {
      const name = r.name || t(r.preset ? "cv.preset." + r.preset : "cv.custom");
      return `<li><div class="vf-name"><b>${esc(name)}</b><span class="cut-note">${esc(r.spec.fmt.toUpperCase() + " · " + bytes(r.size_bytes))}</span></div>
        <a class="action-btn" href="/api/convert/${r.id}/file?download=1" download aria-label="${esc(t("img.download") + " " + name)}">↓ ${t("img.download")}</a></li>`;
    }).join("");
  }

  function paintTags() {
    $("img-tags").innerHTML = tags.map((g) =>
      `<button type="button" class="action-btn" data-tag="${g.id}" aria-label="${esc(t("img.tagRemove", { name: g.name }))}">${esc(g.name)} ×</button>`).join("");
  }
  const fail = (e) => { $("org-msg").textContent = e.status === 409 ? t("mv.busy") : t("img.failed"); };

  async function start() {
    try {
      data = await api("/api/image/info?video_path=" + vp);
    } catch (e) {
      $("img-error").hidden = false;
      $("img-error").textContent = t(e.status === 404 ? "img.notFound" : "img.failed");
      return;
    }
    const file = "/api/video?path=" + vp;
    $("img").src = file;
    $("img").alt = data.name;
    $("img-full").href = file;
    $("img-download").href = file + "&download=1";
    api("/api/video/comments?video_path=" + vp).then((d) => {
      $("review-wrap").hidden = false;
      $("review-status").value = $("review-status").dataset.status = d.review ? d.review.status : "";
    }).catch(() => {});
    $("img-convert").href = "/convert?path=" + vp;
    api("/api/convert?video_path=" + vp).then((d) => { made = d.conversions.filter((r) => r.state === "ready"); paintMade(); }).catch(() => {});
    $("img-grid").hidden = false;
    Object.entries(data.rights).forEach(([k, v]) => { const f = $("rt-rights").elements[k]; if (f) f.value = v; });
    paint();
    VFFields.video($("fields-box"), path);
    const colls = await VFColl.load();
    VFColl.fill($("img-coll"), { empty: "coll.none" });
    $("img-coll").value = VFColl.key(data.folder);
    $("img-coll").addEventListener("change", async () => {
      const target = colls.find((c) => c.folder === $("img-coll").value);
      if (!target) return;
      try { await api("/api/videos/move", "POST", { video_paths: [data.path], collection_id: target.id }); $("org-msg").textContent = t("img.saved"); }
      catch (e) { fail(e); }
    });
    api("/api/video/tags?video_path=" + vp).then((d) => { tags = d.tags; paintTags(); }).catch(fail);
    api("/api/tags").then((d) => { $("tag-options").innerHTML = d.tags.map((g) => `<option value="${esc(g.name)}">`).join(""); }).catch(() => {});
    // the button only shows for those who can delete
    api("/api/video/delete-preview?video_path=" + vp).then(() => { $("img-delete").hidden = false; }).catch(() => {});
  }

  $("tag-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("tag-input").value.trim();
    if (!name) return;
    try { tags = (await api("/api/video/tags", "POST", { video_path: path, name })).tags; $("tag-input").value = ""; paintTags(); }
    catch (err) { fail(err); }
  });
  $("img-tags").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-tag]");
    if (!b) return;
    try { tags = (await api(`/api/video/tags?video_path=${vp}&tag_id=${b.dataset.tag}`, "DELETE")).tags; paintTags(); $("tag-input").focus(); }
    catch (err) { fail(err); }
  });
  $("rt-rights").addEventListener("submit", async (e) => {
    e.preventDefault();
    const out = e.target.querySelector("[role=status]");
    try {
      data.rights = (await api("/api/video/rights", "PUT", { video_path: path, rights: Object.fromEntries(new FormData(e.target)) })).rights;
      out.textContent = t("img.saved");
      paint();
    } catch (err) { out.textContent = t("img.failed"); }
  });
  $("img-delete").addEventListener("click", () => {
    $("del-title").textContent = t("del.title", { name: data.name });
    $("del-msg").textContent = "";
    $("del-dialog").showModal();
  });
  $("del-cancel").addEventListener("click", () => $("del-dialog").close());
  $("del-confirm").addEventListener("click", async () => {
    try { await api("/api/video?video_path=" + vp, "DELETE"); location.href = "/?tab=imagens"; }
    catch (e) { $("del-msg").textContent = t("img.failed"); }
  });

  const tabs = [...document.querySelectorAll(".detail-tab")];
  function showTab(tab) {
    tabs.forEach((x) => {
      const on = x === tab;
      x.classList.toggle("active", on);
      x.setAttribute("aria-selected", String(on));
      x.tabIndex = on ? 0 : -1;
      $("pane-" + x.dataset.pane).classList.toggle("hidden", !on);
    });
  }
  tabs.forEach((x) => x.addEventListener("click", () => showTab(x)));
  document.querySelector(".detail-tab-bar").addEventListener("keydown", (e) => {
    const i = tabs.indexOf(e.target), step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (i < 0 || !step) return;
    e.preventDefault();
    const next = tabs[(i + step + tabs.length) % tabs.length];
    next.focus();
    showTab(next);
  });
  $("files-open").addEventListener("click", () => { showTab($("tab-files")); $("tab-files").focus(); });
  $("vp-wide").addEventListener("click", (e) => {
    const on = $("img-grid").classList.toggle("wide");
    e.currentTarget.setAttribute("aria-pressed", String(on));
    e.currentTarget.dataset.i18n = on ? "vp.narrow" : "vp.wide";
    e.currentTarget.textContent = t(e.currentTarget.dataset.i18n);
  });
  $("manage-open").addEventListener("click", () => $("manage-dialog").showModal());
  $("manage-close").addEventListener("click", () => $("manage-dialog").close());
  $("review-status").addEventListener("change", async (e) => {
    try { await api("/api/video/review", "PUT", { video_path: path, status: e.target.value }); e.target.dataset.status = e.target.value; }
    catch (err) { $("img-error").hidden = false; $("img-error").textContent = t("img.failed"); }
  });

  VFI18N.applyStatic();
  VFI18N.onChange(() => { VFI18N.applyStatic(); if (data) { paint(); paintTags(); paintMade(); } });
  start();
})();
