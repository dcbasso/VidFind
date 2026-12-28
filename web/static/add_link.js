/* VidFind — Add > From a link (yt-dlp: YouTube, Instagram, TikTok…).
   Depends on i18n.js, collections.js, conversion.js and jobs.js. */
(function () {
  let root = null;
  const t = (k, v) => VFI18N.t(k, v);
  const shown = () => root && !root.hidden;
  const escHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ICONS = {
    play: '<path fill="currentColor" stroke="none" d="M8 5.5v13l11-6.5z"/>',
    download: '<path d="M12 4v10"/><path d="M8 11l4 4 4-4"/><path d="M5 19h14"/>',
    x: '<line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/>',
  };
  const icon = (name) => `<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;
  const loading = () => `<p class="muted">${t("q.loading")}</p>`;
  const rcpJson = async (url, method, body) => {
    const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    let data = {}; try { data = await r.json(); } catch (e) { /* no body */ }
    if (!r.ok) throw new Error(data.error || String(r.status));
    return data;
  };

  // ── Downloader (yt-dlp: YouTube, Instagram, TikTok…) ───────────────────────
  const DL_ERRORS = ["urls_required", "url_invalid", "url_not_allowed", "too_many_urls", "insufficient_scope",
    "unsupported_url", "rate_limited", "login_required", "geo_blocked", "drm", "blocked", "unavailable",
    "no_video", "too_large", "disk_full", "timeout"];
  const dl = { data: null, poll: null, defaultLang: "en", langs: { "pt-BR": "Português (Brasil)", en: "English", es: "Español" } };
  const dlErr = (code) => t("dl.err." + (DL_ERRORS.includes(code) ? code : "failed"));
  const dlActive = (d) => d.status === "queued" || d.status === "running";
  const dlForm = () => { try { return JSON.parse(localStorage.getItem("vf-dl-form") || "{}"); } catch (e) { return {}; } };

  const DL_STEPS = { convert: "transcode", transcode: "transcode", subtitle: "subtitle", translate_sub: "translate", scenes: "scenes", translate_scenes: "translate" };
  const jobActive = (j) => !!j && ["queued", "running", "canceling"].includes(j.status);

  // A single state per row: from the link in the queue to the video ready to be searched.
  function dlState(d) {
    if (d.status !== "completed") return { key: d.status, pct: d.status === "running" ? d.progress_pct || 0 : null };
    const jobs = d.videos.map((v) => v.job).filter(Boolean);
    const cur = jobs.find((j) => j.status === "running") || jobs.find(jobActive);
    if (cur) {
      const waiting = cur.status === "queued" || !cur.step;
      return { key: waiting ? "waiting" : DL_STEPS[cur.step.split(":")[0]] || "waiting", pct: waiting ? null : cur.progress_pct || 0,
        done: jobs.filter((j) => j.status === "completed").length, active: true };
    }
    const failed = jobs.find((j) => j.status === "failed");
    if (failed) return { key: failed.indexed ? "convertFailed" : "jobFailed", retryJob: failed.id };
    if (jobs.some((j) => j.status === "paused")) return { key: "paused" };
    if (jobs.some((j) => j.status === "canceled")) return { key: "jobCanceled" };
    return { key: jobs.length && (d.options.generate_subtitles || d.options.generate_scenes) ? "ready" : "completed" };
  }

  function dlRowHtml(d) {
    const st = dlState(d), pct = st.pct === null || st.pct === undefined ? null : Math.round(st.pct);
    const speed = d.status === "running" && d.speed_bps ? ` · ${(d.speed_bps / 1048576).toFixed(1)} MB/s` : "";
    const many = st.active && d.videos.length > 1 ? ` · ${t("dl.ofN", { done: st.done, n: d.videos.length })}` : "";
    return `<div class="rcp-panel">
      <div class="rcp-row"><span class="who"><b>${escHtml(d.title || d.url)}</b></span>
        <span class="rcp-badge ${st.key === "ready" ? "shared" : ""}">${t("dl.st." + st.key)}${pct !== null ? ` ${pct}%` : ""}${speed}${many}</span></div>
      <div class="rcp-ro dl-url">${d.site ? escHtml(d.site) + " · " : ""}<a href="${escHtml(d.url)}" target="_blank" rel="noopener noreferrer">${escHtml(d.url)}</a></div>
      ${pct !== null ? `<div class="dl-bar"><i style="width:${pct}%"></i></div>` : ""}
      <div class="rcp-ro">${escHtml(VFJobs.timing(d, d.status === "running"))}</div>
      ${d.status === "failed" ? `<div>${dlErr(d.error_code)}</div>${d.error_message && d.error_message !== d.error_code ? `<div class="rcp-ro">${escHtml(d.error_message)}</div>` : ""}` : ""}
      <div class="rcp-actions">
        ${d.videos.map((v) => `<a class="btn btn-secondary" href="/video?path=${encodeURIComponent(v.play_path)}">${icon("play")}${d.videos.length > 1 ? escHtml(v.name) : t("dl.open")}</a>`).join("")}
        ${dlActive(d) ? `<button class="btn btn-secondary" data-dl="cancel" data-id="${d.id}">${icon("x")}${t("dl.cancel")}</button>` : ""}
        ${d.status === "failed" || d.status === "canceled" ? `<button class="btn btn-secondary" data-dl="retry" data-id="${d.id}">${t("dl.retry")}</button>` : ""}
        ${st.retryJob ? `<button class="btn btn-secondary" data-dl="retry-job" data-id="${st.retryJob}">${t("dl.retry")}</button>` : ""}
        ${dlActive(d) ? "" : `<button class="btn btn-ghost" data-dl="remove" data-id="${d.id}">${t("dl.remove")}</button>`}
      </div></div>`;
  }

  async function dlRefresh() {
    clearTimeout(dl.poll);
    try { dl.data = await rcpJson("/api/downloads", "GET"); } catch (e) { /* keeps the last list */ }
    const box = document.getElementById("dl-list");
    if (!shown() || !box) return;
    const list = (dl.data && dl.data.downloads) || [];
    box.innerHTML = list.length ? list.map(dlRowHtml).join("") : `<div class="empty-hint">${icon("download")}<div>${t("dl.empty")}</div></div>`;
    clearTimeout(dl.poll);
    if (list.some(dlActive)) dl.poll = setTimeout(dlRefresh, 2000);
    else if (list.some((d) => dlState(d).active)) dl.poll = setTimeout(dlRefresh, 4000);
  }

  async function renderDownloader() {
    const typed = (document.getElementById("dl-urls") || {}).value || "";   // switching language does not erase the links
    root.innerHTML = loading();
    try { dl.data = await rcpJson("/api/downloads", "GET"); } catch (e) { dl.data = null; }
    if (!shown()) return;
    const f = Object.assign({ quality: "1080", folder: "", primary_lang: dl.defaultLang, extra_langs: [], subs: true, scenes: true, interval: 10 }, dlForm());
    const opt = (v, label, cur) => `<option value="${v}" ${String(v) === String(cur) ? "selected" : ""}>${label}</option>`;
    const check = (attrs, label, on) => `<label><input type="checkbox" ${attrs} ${on ? "checked" : ""}> ${label}</label>`;
    await VFColl.load();
    if (!shown()) return;
    root.innerHTML = `<div class="rcp">
      <div class="rcp-head"><h2>${t("dl.title")}</h2></div>
      <div class="rcp-ro">${t("dl.intro")}</div>
      <form class="rcp-panel rcp-form" id="dl-form">
        <label>${t("dl.urls")}<textarea class="input" id="dl-urls" rows="3" spellcheck="false" placeholder="https://www.youtube.com/watch?v=…&#10;https://www.instagram.com/reel/…&#10;https://www.tiktok.com/@…/video/…"></textarea></label>
        <div class="dl-block"><b><span>1</span>${t("dl.step1")}</b>
          <div class="dl-grid">
            <label>${t("dl.quality")}<select class="input" id="dl-quality">${["best", "2160", "1440", "1080", "720", "480"].map((q) => opt(q, q === "best" ? t("dl.best") : t("dl.upTo", { q }), f.quality)).join("")}</select></label>
            <label>${t("dl.folder")}<select class="input" id="dl-folder"></select></label>
          </div>
          <div class="dl-checks">${check('id="dl-all"', t("dl.all", { n: (dl.data && dl.data.max_items) || 25 }), false)}</div></div>
        <div class="dl-block"><b><span>2</span>${t("dl.step2")}</b>
          <div id="dl-conv"></div></div>
        <div class="dl-block"><b><span>3</span>${t("dl.step3")}</b>
          <div class="dl-checks">${check('id="dl-subs"', t("dl.subs"), f.subs)}${check('id="dl-scenes"', t("dl.scenes"), f.scenes)}</div>
          <div class="dl-grid">
            <label>${t("dl.lang")}<select class="input" id="dl-lang">${Object.entries(dl.langs).map(([k, v]) => opt(k, v, f.primary_lang)).join("")}</select></label>
            <label>${t("dl.interval")}<select class="input" id="dl-interval">${[2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => opt(n, n + " s", f.interval)).join("")}</select></label>
          </div>
          <div class="rcp-ro">${t("dl.extra")}</div>
          <div class="dl-checks" id="dl-extra">${Object.entries(dl.langs).map(([k, v]) => check(`value="${k}"`, v, f.extra_langs.includes(k))).join("")}</div></div>
        <div class="rcp-actions" style="align-items:center"><button class="btn btn-primary" id="dl-go" type="submit">${icon("download")}${t("dl.go")}</button><span class="rcp-ro" id="dl-msg" role="status"></span></div>
      </form>
      <h2 style="font-size:15px;margin:10px 0 0">${t("dl.list")}</h2>
      <div id="dl-list"></div>
    </div>`;
    const $ = (id) => document.getElementById(id);
    const checked = (id) => [...$(id).querySelectorAll("input:checked")].map((x) => x.value);
    $("dl-urls").value = typed;
    VFColl.fill($("dl-folder"), { value: f.folder || "Downloads", extra: "Downloads" });
    const sync = () => {   // the spoken language is not a translation option; without scenes, the interval does not apply
      $("dl-extra").querySelectorAll("input").forEach((x) => { x.disabled = x.value === $("dl-lang").value; if (x.disabled) x.checked = false; });
      $("dl-interval").disabled = !$("dl-scenes").checked;
    };
    $("dl-lang").onchange = $("dl-scenes").onchange = sync;
    sync();
    const conv = await VFConv.picker($("dl-conv"));
    if (!shown() || !$("dl-form")) return;
    $("dl-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const urls = $("dl-urls").value.split(/\s+/).filter(Boolean);
      const form = { quality: $("dl-quality").value, folder: $("dl-folder").value, primary_lang: $("dl-lang").value,
        extra_langs: checked("dl-extra"), subs: $("dl-subs").checked, scenes: $("dl-scenes").checked, interval: Number($("dl-interval").value) };
      localStorage.setItem("vf-dl-form", JSON.stringify(form));
      $("dl-go").disabled = true; $("dl-msg").textContent = "";
      try {
        const r = await rcpJson("/api/downloads", "POST", { urls, quality: form.quality, folder: form.folder, profile_ids: conv.selected(),
          primary_lang: form.primary_lang, extra_langs: form.extra_langs, generate_subtitles: form.subs, generate_scenes: form.scenes,
          timebox_interval: form.interval, all_items: $("dl-all").checked });
        $("dl-urls").value = ""; $("dl-msg").textContent = r.created ? t("dl.queued", { n: r.created }) : t("dl.already");
      } catch (e) { $("dl-msg").textContent = dlErr(e.message); }
      $("dl-go").disabled = false;
      dlRefresh();
    };
    $("dl-list").onclick = async (ev) => {
      const b = ev.target.closest("[data-dl]");
      if (!b) return;
      b.disabled = true;
      const act = b.dataset.dl, url = "/api/downloads/" + b.dataset.id;
      try {
        if (act === "retry-job") await rcpJson(`/api/jobs/${b.dataset.id}/retry`, "POST");
        else await (act === "remove" ? rcpJson(url, "DELETE") : rcpJson(`${url}/${act}`, "POST"));
      } catch (e) { $("dl-msg").textContent = dlErr(e.message); }
      dlRefresh();
    };
    dlRefresh();
  }

  window.VFAddLink = {
    show(el) { root = el; renderDownloader(); },
    hide() { clearTimeout(dl.poll); },
    setDefaultLang(lang) { if (lang) dl.defaultLang = lang; },
    relabel() { if (shown()) renderDownloader(); },
  };
})();
