/* VidFind — what to watch on the video page: the original, the versions and the conversions. When the browser cannot
   open the original, uses the web copy (which VidFind creates by itself). Depends on i18n.js. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let opts, sources = [], current = "", original = "", chosen = false, pending = null, failedCopy = false, timer = 0;
  const failed = new Set();

  const nameOf = (r) => r.preset === "webcopy" ? t("cv.preset.webcopy")
    : (r.name || t(r.preset ? "cv.preset." + r.preset : "cv.custom")) + " · " + String(r.spec.cont || "").toUpperCase();

  async function list() {
    const [variants, conv] = await Promise.all([
      Promise.resolve().then(opts.variants).catch(() => []),      // init runs before the page finishes
      fetch("/api/convert?video_path=" + encodeURIComponent(opts.videoPath)).then((r) => r.json()).catch(() => ({})),
    ]);
    const rows = (conv.conversions || []).filter((r) => r.spec.kind !== "audio" && r.spec.kind !== "image");
    const copies = rows.filter((r) => r.preset === "webcopy");
    pending = copies.find((r) => ["queued", "running", "paused"].includes(r.state)) || null;
    failedCopy = !pending && !copies.some((r) => r.state === "ready") && copies.some((r) => r.state === "failed");
    const base = variants.length ? variants : [{ path: opts.videoPath }];
    sources = base.map((v) => ({ url: "/api/video?path=" + encodeURIComponent(v.path), playable: true,
      label: !v.label || v.label === "RAW" ? t("vf.original") : v.label }))
      .concat(rows.filter((r) => r.state === "ready").map((r) => ({ url: `/api/convert/${r.id}/file`,
        playable: r.playable, copy: r.preset === "webcopy", label: nameOf(r) })));
  }

  function paint() {
    const select = $("watch-select");
    $("watch-wrap").hidden = sources.length < 2;
    select.innerHTML = sources.map((s) => {
      const note = !s.playable ? t("wc.downloadOnly") : failed.has(s.url) ? t("wc.cannotOpen") : "";
      return `<option value="${esc(s.url)}"${s.url === current ? " selected" : ""}${note ? " disabled" : ""}>${esc(s.label + (note ? " — " + note : ""))}</option>`;
    }).join("");
    $("wc-status").textContent = pending ? t("wc.preparing", { n: Math.round(pending.progress || 0) })
      : failedCopy ? t("wc.failed") : "";
  }

  function use(url) {
    if (url === current) return;
    const player = opts.player, at = player.currentTime, wasPlaying = !player.paused;
    current = url;
    $("player-error")?.remove();
    player.addEventListener("loadedmetadata", () => {
      if (at) player.currentTime = at;
      opts.switched();
      if (wasPlaying) player.play().catch(() => {});
    }, { once: true });
    player.src = url;
    paint();
  }

  // nothing that exists opens: explains, offers the download and the copy
  function explain() {
    $("player-error")?.remove();
    const box = document.createElement("div");
    box.id = "player-error";
    box.className = "state-msg";
    box.innerHTML = `<p>${esc(t(pending ? "wc.wait" : "video.cannotPlay"))} <a href="${esc(original)}&download=1">${esc(t("video.downloadIt"))}</a></p>`
      + (pending ? "" : `<button type="button" class="action-btn" id="wc-make">${esc(t("wc.make"))}</button>`);
    opts.player.after(box);
    $("wc-make")?.addEventListener("click", async (e) => {
      e.currentTarget.disabled = true;
      const r = await fetch("/api/video/web-copy", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_path: opts.videoPath }) }).catch(() => null);
      if (!r || !r.ok) { $("wc-status").textContent = t("wc.failed"); return; }
      await refresh();
      explain();
    });
  }

  function fallback() {
    failed.add(current);
    const next = sources.find((s) => s.copy && !failed.has(s.url)) || sources.find((s) => s.playable && !failed.has(s.url));
    if (next) use(next.url);
    else { explain(); paint(); }
  }

  async function refresh() {
    clearTimeout(timer);
    await list();
    const copy = sources.find((s) => s.copy);
    paint();
    // the copy is preferred over the original: in an MP4 with AC-3 the original "opens", but plays muted
    if (copy && !chosen && current === original) use(copy.url);
    else if (failed.has(current)) { const next = copy || sources.find((s) => s.playable && !failed.has(s.url)); if (next) use(next.url); }
    if (pending) timer = setTimeout(refresh, 5000);
  }

  window.VFWatch = {
    init(o) {
      opts = o;
      original = current = "/api/video?path=" + encodeURIComponent(o.videoPath);
      let listed = null;
      o.player.addEventListener("error", async () => {
        if (!o.player.error || o.player.error.code !== 4) return;
        await listed;
        fallback();
      });
      o.player.src = original;
      listed = refresh();
      $("watch-select").addEventListener("change", (e) => { chosen = true; use(e.target.value); });
      VFI18N.onChange(() => refresh());
    },
    refresh,
    use(url) { chosen = true; use(url); },
    current: () => current,
  };
})();
