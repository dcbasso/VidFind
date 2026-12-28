/* Home: what to review, open comments and what arrived recently (GET /api/home). */
window.VFHome = (() => {
  const t = (k, v) => VFI18N.t(k, v);
  let root = null, esc = String, data = null, seq = 0;

  const videoUrl = (path, extra) => "/video?" + new URLSearchParams({ path, ...extra });
  const thumb = (path) => `<img class="vthumb" loading="lazy" alt="" src="/api/video/thumbnail?video_path=${encodeURIComponent(path)}" onerror="this.remove()">`;
  const isAudio = (path) => /\.(wav|flac|mp3|m4a|aac|ogg|opus)$/i.test(path || "");
  // audio has no frame to show: the same waveform icon as the Library
  const WAVE = '<svg class="lib-wave" viewBox="0 0 48 24" aria-hidden="true"><path d="M3 10v4M9 6v12M15 2v20M21 8v8M27 4v16M33 9v6M39 6v12M45 10v4" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>';
  const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const when = (iso) => new Date(iso).toLocaleDateString(VFI18N.locale(), { day: "2-digit", month: "2-digit", year: "numeric" });

  function card(v) {
    const facts = [VFColl.label(v.folder), v.duration != null ? clock(v.duration) : "", v.created_at ? when(v.created_at) : ""].filter(Boolean);
    return `<li><a class="home-card" href="${videoUrl(v.video_path)}">
      <span class="home-thumb">${isAudio(v.video_path) ? WAVE : thumb(v.video_path)}</span>
      <b>${esc(v.video_name)}</b>
      <span class="home-facts">${facts.map(esc).join(" · ")}</span>
      <span class="home-badges">${v.review ? `<span class="lib-review" data-status="${v.review}">${t("rv." + v.review)}</span>` : ""}
        ${v.open_comments ? `<span class="home-facts">${t("cm.open", { n: v.open_comments })}</span>` : ""}
        ${v.status !== "ready" ? `<span class="home-facts">${t("lib.st." + v.status)}</span>` : ""}</span>
    </a></li>`;
  }

  function comment(c) {
    const extra = { tab: "comments", ...(c.time != null ? { t: Math.floor(c.time) } : {}) };
    return `<li><a class="home-comment" href="${videoUrl(c.video_path, extra)}">
      <span class="home-time">${c.time != null ? clock(c.time) : "—"}</span>
      <span><b>${esc(c.video_name)}</b><span class="home-body">${esc(c.body)}</span>
      <span class="home-facts">${esc(c.author || t("cm.someone"))} · ${esc(when(c.created_at))}${c.replies ? " · " + t("home.replies", { n: c.replies }) : ""}</span></span>
    </a></li>`;
  }

  function section(id, title, total, items, list, empty, more) {
    return `<section class="home-section" aria-labelledby="${id}">
      <div class="home-title"><h2 id="${id}">${t(title)}${total ? ` <span class="home-count">${total}</span>` : ""}</h2>${more || ""}</div>
      ${items.length ? list : `<p class="home-empty">${t(empty)}</p>`}
    </section>`;
  }

  function redraw() {
    if (!root || !data) return;
    const all = (review) => `<a href="/?tab=todos&review=${review}">${t("rv." + review)} →</a>`;
    root.innerHTML =
      section("home-review", "home.toReview", data.to_review_total, data.to_review,
        `<ul class="home-grid">${data.to_review.map(card).join("")}</ul>`, "home.noReview",
        data.to_review_total > data.to_review.length ? `<span class="home-links">${all("changes")} ${all("review")}</span>` : "")
      + section("home-comments", "home.comments", data.comments_total, data.comments,
        `<ul class="home-list">${data.comments.map(comment).join("")}</ul>`, "home.noComments")
      + section("home-recent", "home.recent", 0, data.recent,
        `<ul class="home-grid">${data.recent.map(card).join("")}</ul>`, "home.noRecent",
        `<a href="/?tab=todos&sort=-created">${t("home.seeAll")}</a>`);
  }

  async function show() {
    const mine = ++seq;
    if (!data) root.innerHTML = `<p class="home-empty" role="status">${t("video.loading")}</p>`;
    try {
      const [r] = await Promise.all([fetch("/api/home"), VFColl.load()]);
      if (!r.ok) throw new Error(r.status);
      const fresh = await r.json();
      if (mine !== seq) return;
      data = fresh;
      redraw();
    } catch (e) { root.innerHTML = `<p class="home-empty" role="alert">${t("error.server")}</p>`; }
  }

  return { init(el, helpers) { root = el; esc = helpers.escHtml; }, show, redraw };
})();
