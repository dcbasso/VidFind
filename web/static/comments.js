/* Comentários no instante do vídeo e status de revisão (página do vídeo). */
window.VFComments = (() => {
  const t = (k, v) => VFI18N.t(k, v);
  const el = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  let ctx = null, data = null, showResolved = false, replyTo = null;

  const marks = () => (data ? data.comments : []).filter((c) => c.time != null && !c.resolved_at);
  const when = (iso) => new Date(iso).toLocaleString(VFI18N.lang, { dateStyle: "short", timeStyle: "short" });
  const say = (key) => { el("comment-msg").textContent = key ? t(key) : ""; };

  async function api(url, method, body) {
    const r = await fetch(url, { method: method || "GET", headers: { "Content-Type": "application/json" },
                                 body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }

  function item(c, root) {
    const time = c.time != null
      ? `<button type="button" class="cm-time" data-act="seek" aria-label="${esc(t("cm.goto", { t: ctx.clock(Math.floor(c.time)) }))}">${ctx.clock(Math.floor(c.time))}</button>` : "";
    const btn = (act, key) => `<button type="button" class="cm-act" data-act="${act}">${t(key)}</button>`;
    return `<li class="cm${c.resolved_at ? " done" : ""}" data-id="${c.id}">
      <p class="cm-head">${time}<b>${esc(c.author || t("cm.someone"))}</b><span class="cut-note">${esc(when(c.created_at))}</span></p>
      <p class="cm-body">${esc(c.body)}</p>
      ${c.resolved_at ? `<p class="cut-note">✓ ${esc(t("cm.resolvedBy", { name: c.resolved_by || t("cm.someone") }))}</p>` : ""}
      <p class="cm-actions">${root ? btn("reply", "cm.reply") + btn("resolve", c.resolved_at ? "cm.reopen" : "cm.resolve") : ""}
        ${root && c.time != null ? btn("cut", "cm.cut") : ""}${c.can_delete ? btn("delete", "cm.delete") : ""}</p>
      ${root && c.replies.length ? `<ul class="cm-replies">${c.replies.map((r) => item(r, false)).join("")}</ul>` : ""}
      ${root && replyTo === c.id ? `<form class="cm-reply" data-id="${c.id}">
        <textarea rows="2" maxlength="2000" aria-label="${esc(t("cm.replyPh"))}" placeholder="${esc(t("cm.replyPh"))}"></textarea>
        <div class="cut-row"><button type="submit" class="action-btn">${t("cm.reply")}</button></div></form>` : ""}
    </li>`;
  }

  function redraw() {
    if (!ctx) return;
    showAt();
    if (!data) return;
    const count = el("comments-count");
    count.hidden = !data.open;
    count.textContent = data.open;
    count.setAttribute("aria-label", t("cm.open", { n: data.open }));
    el("review-wrap").hidden = false;
    el("review-status").value = data.review ? data.review.status : "";
    el("review-status").dataset.status = el("review-status").value;
    el("review-wrap").title = data.review && data.review.updated_by
      ? t("rv.by", { name: data.review.updated_by, when: when(data.review.updated_at) }) : "";
    const resolved = data.comments.filter((c) => c.resolved_at).length;
    el("comment-resolved-label").textContent = t("cm.showResolved", { n: resolved });
    el("comment-resolved").closest("label").hidden = !resolved;
    const shown = data.comments.filter((c) => showResolved || !c.resolved_at);
    const draft = document.querySelector(".cm-reply textarea")?.value;
    el("comment-list").innerHTML = shown.map((c) => item(c, true)).join("")
      || `<li class="state-msg"><p>${t("cm.empty")}</p></li>`;
    const reply = document.querySelector(".cm-reply textarea");
    if (reply && draft) reply.value = draft;
    ctx.redrawn();
  }

  async function load() {
    if (!ctx || !ctx.videoPath) return;
    try { data = await api(`/api/video/comments?video_path=${encodeURIComponent(ctx.videoPath)}`); }
    catch (e) {                                  // fora do catálogo: não dá para comentar
      el("comment-form").hidden = true;
      el("comment-list").innerHTML = `<li class="state-msg"><p>${t(e.message === "404" ? "cm.noCatalog" : "cm.error")}</p></li>`;
      return;
    }
    redraw();
  }

  async function change(url, method, body) {
    say();
    try { data = await api(url, method, body); }
    catch (e) { say("cm.error"); return false; }
    redraw();
    return true;
  }

  const find = (id) => (data ? data.comments.flatMap((c) => [c, ...c.replies]) : []).find((c) => c.id === id);
  const focusOn = (id, act) => document.querySelector(`.cm[data-id="${id}"] [data-act="${act}"]`)?.focus();

  function showAt() {
    el("comment-at").textContent = t("cm.at", { t: ctx.clock(Math.floor(ctx.player.currentTime || 0)) });
  }

  /* vindo de um marcador da linha do tempo: mostra o comentário e vai ao instante */
  function open(id) {
    const c = find(id);
    if (!c) return;
    if (c.time != null) ctx.seek(c.time);
    const li = document.querySelector(`.cm[data-id="${id}"]`);
    if (!li) return;
    li.scrollIntoView({ block: "nearest" });
    li.querySelector("[data-act]")?.focus();
  }

  function init(options) {
    ctx = options;
    const body = el("comment-body");
    ctx.player.addEventListener("timeupdate", showAt);
    // ao começar a escrever o vídeo pausa: o comentário fica no instante que a pessoa está vendo
    body.addEventListener("input", () => { if (!ctx.player.paused && el("comment-timed").checked) ctx.player.pause(); });
    el("pane-comments").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && e.target.tagName === "TEXTAREA") {
        e.preventDefault();
        e.target.form.requestSubmit();
      }
    });
    el("comment-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!body.value.trim()) { say("cm.needText"); body.focus(); return; }
      const time = el("comment-timed").checked ? Math.round((ctx.player.currentTime || 0) * 10) / 10 : null;
      if (await change("/api/video/comments", "POST", { video_path: ctx.videoPath, body: body.value, time })) {
        body.value = "";
        el("comment-timed").checked = true;
        say("cm.sent");
      }
    });
    el("comment-resolved").addEventListener("change", (e) => { showResolved = e.target.checked; redraw(); });
    el("comment-list").addEventListener("submit", async (e) => {
      e.preventDefault();
      const form = e.target, parent = Number(form.dataset.id), text = form.querySelector("textarea").value;
      if (!text.trim()) return;
      replyTo = null;
      if (await change("/api/video/comments", "POST", { video_path: ctx.videoPath, body: text, parent_id: parent })) {
        say("cm.sent");
        focusOn(parent, "reply");
      } else replyTo = parent;
    });
    el("comment-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-act]");
      if (!btn) return;
      const id = Number(btn.closest(".cm").dataset.id), c = find(id), act = btn.dataset.act;
      if (act === "seek") return ctx.seek(c.time);
      if (act === "cut") return ctx.cutFrom(c);
      if (act === "reply") {
        replyTo = replyTo === id ? null : id;
        redraw();
        return document.querySelector(".cm-reply textarea")?.focus();
      }
      if (act === "resolve") {
        const done = !c.resolved_at;
        if (await change(`/api/video/comments/${id}`, "PATCH", { resolved: done })) {
          say(done ? "cm.resolved" : "cm.reopened");
          if (done && !showResolved) el("comment-body").focus(); else focusOn(id, "resolve");
        }
      } else if (act === "delete") {
        if (!confirm(t(c.replies && c.replies.length ? "cm.confirmThread" : "cm.confirm"))) return;
        if (await change(`/api/video/comments/${id}`, "DELETE")) { say("cm.deleted"); el("comment-body").focus(); }
      }
    });
    el("review-status").addEventListener("change", async (e) => {
      const ok = await change("/api/video/review", "PUT", { video_path: ctx.videoPath, status: e.target.value });
      if (!ok) { alert(t("cm.error")); redraw(); }
    });
    showAt();
    load();
  }

  return { init, load, redraw, marks, open };
})();
