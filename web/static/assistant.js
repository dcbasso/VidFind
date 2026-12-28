/* VidFind — assistant: a single chat, in the bubble on every screen and in the Ask tab.
   Depends on i18n.js. The open conversation is kept in the browser and the answer is generated on the server,
   so it follows the person from one screen to another. */
(function () {
  if (new URLSearchParams(location.search).get("embed") === "1") return;
  const t = (k, v) => VFI18N.t(k, v);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const STORE = "vf-assistant";
  const still = matchMedia("(prefers-reduced-motion: reduce)");

  const saved = (() => { try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch (e) { return {}; } })();
  const st = {
    convId: saved.convId || null, open: !!saved.open, seen: saved.seen || 0,
    models: null, modelId: Number(localStorage.getItem("vf-ask-model")) || null,
    skills: [], skillId: null, videos: null, videoId: "", convs: [],
    messages: 0, busy: false, showList: false,
  };
  const persist = () => localStorage.setItem(STORE, JSON.stringify({ convId: st.convId, open: st.open, seen: st.seen }));

  let root, fab, drawer, live, host = null, pageFolder = null, enabled = false, mounted = false, run = 0, loaded = false;
  const $ = (sel) => root.querySelector(sel);

  // video open on screen (/video page): becomes the context of the question until the person removes it
  let context = location.pathname === "/video" ? new URLSearchParams(location.search).get("path") || "" : "";
  const fileName = (p) => p.split("/").pop();

  async function getJSON(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }

  // ── Answer text ─────────────────────────────────────────────────────────────
  const videoHref = (s) => `/video?path=${encodeURIComponent(s.video_path)}&t=${Math.floor(s.start || 0)}`;
  function citeHtml(text, sources, strict) {
    const byN = new Map((sources || []).filter((s) => s.n).map((s) => [s.n, s]));
    if (!byN.size && !strict) return esc(text);
    return esc(text).replace(/\[(\d{1,3})\]/g, (m, n) => {
      const s = byN.get(Number(n));
      return s ? `<a class="vfa-cite" href="${videoHref(s)}" title="${esc(s.video_name)} @ ${esc(s.timestamp)}">${n}</a>` : "";
    });
  }
  function sourcesHtml(sources) {
    const list = (sources || []).filter((s) => s.video_path);
    const lib = (sources || []).find((s) => s.type === "library" && s.total);
    const link = lib ? `<a class="vfa-lib" href="/?tab=todos${lib.query ? "&" + esc(lib.query) : ""}">${esc(t("asst.libLink", { n: lib.total }))}</a>` : "";
    const names = lib && lib.videos ? `<ul class="vfa-names">` + lib.videos.map((v) =>
      `<li><a href="/video?path=${encodeURIComponent(v.path)}">${esc(v.name)}</a></li>`).join("") + `</ul>` : "";
    if (!list.length) return names + link;
    return names + link + `<div class="vfa-sources"><b>${esc(t("ask.sources"))}</b>` + list.map((s) =>
      `<a href="${videoHref(s)}"><span class="vfa-cite">${s.n}</span> ${esc(s.video_name)} @ ${esc(s.timestamp)} <span class="vfa-snip">— ${esc(s.text.slice(0, 110))}${s.text.length > 110 ? "…" : ""}</span></a>`
    ).join("") + `</div>`;
  }
  function metricsHtml(m) {
    if (!m) return "";
    const bits = [(m.total_ms / 1000).toFixed(1) + " s"];
    if (m.completion_tokens) bits.push(m.completion_tokens + " tok");
    if (m.tokens_per_sec) bits.push((m.estimated ? "~" : "") + m.tokens_per_sec + " tok/s");
    return `<div class="vfa-metrics" title="${esc(t("ask.metricsTip"))}">${esc(bits.join(" · "))}</div>`;
  }
  function debugHtml(d) {
    const g = d.debug;
    if (!g) return "";
    const m = d.metrics || {}, row = (k, v) => v == null || v === "" ? "" : `<div><span>${esc(k)}</span> ${esc(v)}</div>`;
    const qs = (g.queries || []).map((q) =>
      `<div class="vfa-q">${esc(q.mode)} · <code>${esc(q.query)}</code> → ${q.error ? t("asst.dbg.error") : t("asst.dbg.hits", { hits: q.hits, new: q.new, ms: q.ms })}</div>`).join("");
    return `<details class="vfa-debug"><summary>${esc(t("pf.debug"))}</summary>`
      + row(t("dbg.model"), g.model + " (" + g.provider + ")") + row("num_ctx", g.num_ctx) + row(t("dbg.queue"), t(g.queue_busy ? "mt.yes" : "mt.no"))
      + row("total", m.total_ms != null ? m.total_ms + " ms" : "") + row("1º token", m.ttft_ms != null ? m.ttft_ms + " ms" : "") + row("busca", g.search_ms != null ? g.search_ms + " ms" : "")
      + row("tokens", m.prompt_tokens != null || m.completion_tokens != null ? (m.prompt_tokens ?? "?") + " in / " + (m.completion_tokens ?? "?") + " out" + (m.estimated ? " (estimado)" : "") : "")
      + row("tokens/s", m.tokens_per_sec) + row("chamadas ao modelo", m.calls)
      + row("trechos", g.snippets != null ? g.snippets + " recuperados, " + g.cited + " citados" : "")
      + (g.tools ? row(t("dbg.agent"), (g.tools.length ? g.tools.join(" → ") : t("dbg.noTools")) + " " + t("dbg.maxSteps", { n: g.max_steps })) : "")
      + (qs ? `<div>consultas</div>${qs}` : "") + `</details>`;
  }

  // ── "Thinking": one line, with words from the trade of looking after an archive ───
  function thinking(bubble) {
    const words = t("asst.words").split("|");
    let i = Math.floor(Math.random() * words.length);
    const started = Date.now();
    bubble.className = "vfa-msg vfa-thinking";
    bubble.innerHTML = `<span class="vfa-spin" aria-hidden="true"></span><span class="vfa-word" aria-hidden="true"></span>
      <span class="vfa-sr">${esc(t("asst.working"))}</span><span class="vfa-step"></span><span class="vfa-time" aria-hidden="true"></span>`;
    const word = bubble.querySelector(".vfa-word"), time = bubble.querySelector(".vfa-time");
    let ticks = 0;
    const tick = () => {
      if (!still.matches && ticks && ticks % 3 === 0) i = (i + 1 + Math.floor(Math.random() * (words.length - 1))) % words.length;
      ticks++;
      word.textContent = words[i] + "…";
      time.textContent = Math.round((Date.now() - started) / 1000) + " s";
    };
    tick();
    const timer = setInterval(tick, 1000);
    return {
      step: (text) => { bubble.querySelector(".vfa-step").textContent = text; },
      stop: () => clearInterval(timer),
    };
  }

  // ── Messages ────────────────────────────────────────────────────────────────
  const log = () => $(".vfa-log");
  const toEnd = () => { log().scrollTop = log().scrollHeight; };
  function addMsg(role, html) {
    const el = document.createElement("div");
    el.className = "vfa-msg vfa-" + role;
    el.innerHTML = html;
    log().appendChild(el);
    toEnd();
    return el;
  }
  function notice(text) {
    const n = $(".vfa-notice");
    n.textContent = text || "";
    n.hidden = !text;
  }
  function setBusy(on) {
    st.busy = on;
    $(".vfa-send").disabled = on;
  }
  const visible = () => host ? host.isConnected && !host.classList.contains("hidden") : st.open;

  function answered(text) {
    if (visible()) { st.seen = st.messages; persist(); }
    else fab.classList.add("vfa-unread");
    live.textContent = "";
    live.textContent = t("asst.ready") + (text ? ": " + text.replace(/\[\d+\]/g, "").slice(0, 300) : "");
  }

  // reads the event stream of an answer; `mine` discards what is left over from another conversation
  async function consume(response, mine) {
    const bubble = addMsg("assistant", "");
    const wait = thinking(bubble);
    let text = "", sources = [], strict = !st.skillId, finished = false;
    const show = (html) => { wait.stop(); bubble.className = "vfa-msg vfa-assistant"; bubble.innerHTML = html; };
    const fail = (key) => { wait.stop(); bubble.className = "vfa-msg vfa-error"; bubble.textContent = t(key); };
    try {
      const reader = response.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (mine !== run) { wait.stop(); reader.cancel(); return; }
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const block = buf.slice(0, i); buf = buf.slice(i + 2);
          const ev = /^event: (.*)$/m.exec(block)?.[1];
          if (!ev) continue;                                  // ping
          const data = JSON.parse(/^data: (.*)$/m.exec(block)?.[1] || "{}");
          if (ev === "meta") {
            st.convId = data.conversation_id; persist();
            notice(data.queue_busy ? t("ask.queueBusy") : data.truncated ? t("ask.truncated") : data.model.kind === "remote" ? t("ask.remoteWarn") : "");
          } else if (ev === "tool") {
            const a = data.args || {};
            wait.step(t("ask.tool." + data.name) + (a.query ? ": " + a.query : a.script ? ": " + a.script : ""));
          } else if (ev === "sources") sources = data.sources;
          else if (ev === "token") { text += data.text; show(citeHtml(strict ? text : VFI18N.serverText(text), sources, strict)); }
          else if (ev === "done") {
            finished = true;
            show(citeHtml(data.answer, data.sources, strict) + sourcesHtml(data.sources) + metricsHtml(data.metrics) + debugHtml(data));
            st.messages++;
            answered(data.answer);
          } else if (ev === "error") { finished = true; fail(data.error === "search_failed" ? "ask.errSearch" : "ask.errModel"); answered(""); }
          toEnd();
        }
      }
      if (!finished) fail("asst.lost");
    } catch (e) {
      if (mine !== run) return wait.stop();
      fail("asst.lost");
    }
    setBusy(false);
  }

  async function openConv(id) {
    const mine = ++run;
    st.convId = id || null;
    setBusy(false);
    notice("");
    log().innerHTML = "";
    let conv = null;
    if (id) {
      try { conv = (await getJSON("/api/ai/conversations/" + id)).conversation; }
      catch (e) { st.convId = null; }
      if (mine !== run) return;
    }
    persist();
    renderTitle(conv);
    if (!conv) {
      st.messages = 0;
      addMsg("assistant", esc(t("asst.hint")));
      return;
    }
    conv.messages.forEach((m) => addMsg(m.role, m.role === "assistant"
      ? citeHtml(m.content, m.sources) + sourcesHtml(m.sources) : esc(m.content)));
    st.messages = conv.messages.length;
    const last = conv.messages[conv.messages.length - 1];
    if (conv.running) {
      setBusy(true);
      const r = await fetch(`/api/ai/conversations/${id}/stream`);
      if (mine !== run) return;
      if (r.ok) return consume(r, mine);
      return openConv(id);
    }
    if (last && last.role === "user") addMsg("error", esc(t("asst.lost")));
    else if (st.messages > st.seen && !visible()) fab.classList.add("vfa-unread");
    if (visible()) { st.seen = st.messages; persist(); }
  }

  async function send() {
    const input = $(".vfa-input");
    const question = input.value.trim();
    const model = (st.models || []).find((m) => m.id === st.modelId);
    const skill = st.skills.find((k) => k.id === st.skillId);
    if (!model || st.busy || (skill ? !st.videoId : !question)) return;
    const mine = ++run;
    setBusy(true);
    input.value = "";
    sessionStorage.removeItem(STORE);
    if (!st.convId) log().innerHTML = "";
    const video = skill && (st.videos || []).find((v) => v.video_path === st.videoId);
    addMsg("user", esc(skill ? `${skill.name} · ${video ? video.video_name : fileName(st.videoId)}${question ? " — " + question : ""}` : question));
    st.messages++;
    let r = null;
    try {
      r = await fetch(skill ? `/api/skills/${skill.id}/run` : "/api/ask", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(skill
          ? { video_path: st.videoId, instruction: question, model_id: model.id, conversation_id: st.convId, lang: VFI18N.lang }
          : { question, model_id: model.id, conversation_id: st.convId, agent: true,
              folder: host && pageFolder ? pageFolder() : "", video_path: context, lang: VFI18N.lang }),
      });
    } catch (e) { /* handled below */ }
    if (mine !== run) return;
    if (!r || !r.ok) {
      const data = r ? await r.json().catch(() => ({})) : {};
      addMsg("error", esc(t(data.error === "busy" ? "asst.busy" : data.error === "no_transcript" ? "ask.noTranscript" : "ask.errModel")));
      input.value = question;
      return setBusy(false);
    }
    await consume(r, mine);
    if (mine === run) loadConvs();
  }

  // ── Conversation list ───────────────────────────────────────────────────────
  const when = (iso) => new Date(iso).toLocaleDateString(VFI18N.locale(), { day: "2-digit", month: "short" });
  async function loadConvs() {
    try { st.convs = (await getJSON("/api/ai/conversations")).conversations || []; } catch (e) { st.convs = []; }
    renderList();
    renderTitle(st.convs.find((c) => c.id === st.convId));
  }
  function renderList() {
    $(".vfa-list ul").innerHTML = st.convs.length ? st.convs.map((c) => `
      <li${c.id === st.convId ? ' class="vfa-current"' : ""}>
        <button type="button" class="vfa-conv" data-id="${c.id}"${c.id === st.convId ? ' aria-current="true"' : ""}>
          <span>${esc(c.title)}</span><small>${esc(when(c.updated_at))}</small></button>
        <button type="button" class="vfa-icon" data-del="${c.id}" aria-label="${esc(t("asst.delete", { title: c.title }))}" title="${esc(t("asst.delete", { title: c.title }))}">🗑</button>
      </li>`).join("") : `<li class="vfa-empty">${esc(t("asst.empty"))}</li>`;
  }
  function renderTitle(conv) { $(".vfa-title").textContent = conv ? conv.title : t("asst.title"); }
  function showList(on) {
    st.showList = on;
    root.classList.toggle("vfa-listing", on);
    $(".vfa-convs").setAttribute("aria-expanded", String(on));
    if (on) loadConvs();
  }

  // ── Assembly ────────────────────────────────────────────────────────────────
  function renderContext() {
    const el = $(".vfa-context");
    el.hidden = !context || !!st.skillId;
    if (el.hidden) return;
    el.querySelector("span").textContent = t("asst.about", { name: fileName(context) });
  }

  async function pickSkill(id) {
    st.skillId = id;
    const vid = $(".vfa-video"), input = $(".vfa-input");
    $(".vfa-send").textContent = t(id ? "ask.generate" : "ask.send");
    input.placeholder = t(id ? "ask.instructionPh" : "ask.placeholder");
    vid.hidden = !id;
    renderContext();
    if (!id) { st.videoId = ""; return; }
    if (!st.videos) { try { st.videos = await getJSON("/api/videos"); } catch (e) { st.videos = []; } }
    vid.innerHTML = `<option value="">${esc(t("ask.pickVideo"))}</option>` +
      st.videos.map((v) => `<option value="${esc(v.video_path)}">${esc(v.video_name || v.video_path)}</option>`).join("");
    st.videoId = st.videoId || context;
    vid.value = st.videoId;
  }

  function skeleton() {
    const btn = (cls, label, glyph, extra = "") =>
      `<button type="button" class="vfa-icon ${cls}" aria-label="${esc(label)}" title="${esc(label)}" ${extra}>${glyph}</button>`;
    root.innerHTML = `
      <div class="vfa-head">
        ${btn("vfa-convs", t("asst.conversations"), "☰", 'aria-expanded="false"')}
        <h2 class="vfa-title">${esc(t("asst.title"))}</h2>
        ${btn("vfa-new", t("asst.new"), "＋")}
        <a class="vfa-icon vfa-expand" href="/?tab=assistente" aria-label="${esc(t("asst.expand"))}" title="${esc(t("asst.expand"))}">⤢</a>
        ${btn("vfa-min", t("asst.minimize"), "–")}
        ${btn("vfa-end", t("asst.close"), "×")}
      </div>
      <div class="vfa-body">
        <div class="vfa-list"><ul></ul></div>
        <div class="vfa-main">
          <div class="vfa-notice" role="status" hidden></div>
          <div class="vfa-log" tabindex="0" aria-label="${esc(t("asst.messages"))}"></div>
          <div class="vfa-context" hidden><span></span>${btn("vfa-nocontext", t("asst.removeContext"), "×")}</div>
          <form class="vfa-form">
            <textarea class="input vfa-input" rows="2" aria-label="${esc(t("ask.placeholder"))}" placeholder="${esc(t("ask.placeholder"))}"></textarea>
            <button type="submit" class="btn btn-primary vfa-send">${esc(t("ask.send"))}</button>
          </form>
          <div class="vfa-options">
            <select class="select vfa-model" aria-label="${esc(t("ask.model"))}" title="${esc(t("ask.model"))}"></select>
            <select class="select vfa-skill" aria-label="${esc(t("ask.skill"))}" title="${esc(t("ask.skill"))}" hidden></select>
            <select class="select vfa-video" aria-label="${esc(t("ask.video"))}" title="${esc(t("ask.video"))}" hidden></select>
          </div>
        </div>
      </div>`;
    const input = $(".vfa-input");
    input.value = sessionStorage.getItem(STORE) || "";          // the draft survives a screen change
    input.addEventListener("input", () => sessionStorage.setItem(STORE, input.value));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
    $(".vfa-form").addEventListener("submit", (e) => { e.preventDefault(); send(); });
    $(".vfa-convs").addEventListener("click", () => showList(!st.showList));
    $(".vfa-new").addEventListener("click", () => { showList(false); openConv(null); input.focus(); });
    $(".vfa-min").addEventListener("click", () => toggle(false));
    $(".vfa-end").addEventListener("click", () => { toggle(false); st.seen = 0; openConv(null); });
    $(".vfa-nocontext").addEventListener("click", () => { context = ""; renderContext(); input.focus(); });
    $(".vfa-model").addEventListener("change", (e) => {
      st.modelId = Number(e.target.value);
      localStorage.setItem("vf-ask-model", st.modelId);
      modelNotice();
    });
    $(".vfa-skill").addEventListener("change", (e) => pickSkill(Number(e.target.value) || null));
    $(".vfa-video").addEventListener("change", (e) => { st.videoId = e.target.value; });
    $(".vfa-list").addEventListener("click", async (e) => {
      const open = e.target.closest(".vfa-conv"), del = e.target.closest("[data-del]");
      if (open) { if (!host || root.clientWidth < 700) showList(false); await openConv(Number(open.dataset.id)); renderList(); }
      if (del && confirm(t("ask.confirmDelete"))) {
        await fetch("/api/ai/conversations/" + del.dataset.del, { method: "DELETE" });
        if (Number(del.dataset.del) === st.convId) openConv(null);
        loadConvs();
      }
    });
  }

  function modelNotice() {
    const m = (st.models || []).find((x) => x.id === st.modelId);
    notice(m && m.kind === "remote" ? t("ask.remoteWarn") : "");
  }

  async function fill() {
    try { st.models = (await getJSON("/api/ai/models")).models || []; } catch (e) { st.models = []; }
    try { st.skills = (await getJSON("/api/skills")).skills || []; } catch (e) { st.skills = []; }
    if (!st.models.some((m) => m.id === st.modelId)) st.modelId = st.models.length ? st.models[0].id : null;
    const model = $(".vfa-model"), skill = $(".vfa-skill");
    model.innerHTML = st.models.map((m) => `<option value="${m.id}">${esc(m.label || m.model)} · ${esc(t(m.kind === "remote" ? "ask.remote" : "ask.local"))}</option>`).join("");
    model.value = String(st.modelId);
    skill.hidden = !st.skills.length;
    skill.innerHTML = `<option value="">${esc(t("ask.freeQuestion"))}</option>` +
      st.skills.map((k) => `<option value="${k.id}" title="${esc(k.description)}">${esc(k.name)}</option>`).join("");
    renderContext();
    await openConv(st.convId);
    modelNotice();
    if (!st.models.length) { notice(t("ask.noModels")); $(".vfa-send").disabled = true; }
  }

  function load() {
    if (loaded) return;
    loaded = true;
    skeleton();
    fill();
  }

  function sync() {
    const onPage = !!host && host.isConnected;
    if (!mounted) return;
    fab.hidden = !enabled || onPage || st.open;
    drawer.hidden = onPage || !st.open;
    root.classList.toggle("vfa-page", onPage);
    document.body.classList.toggle("vfa-docked", !drawer.hidden);
    document.body.classList.toggle("vfa-has-fab", !fab.hidden);
  }

  // opens (focus on the field) or minimizes (focus returns to the bubble); the conversation goes on
  function toggle(open) {
    if (host) return $(".vfa-input").focus();
    st.open = open;
    persist();
    load();
    sync();
    if (open) {
      window.VFJobs?.close?.();
      fab.classList.remove("vfa-unread");
      st.seen = st.messages; persist();
      toEnd();
      $(".vfa-input").focus();
    } else if (!fab.hidden) fab.focus();
  }

  // ── Ask tab: the same chat, full screen ─────────────────────────────────────
  function page(el, options) {
    mount();
    host = el;
    pageFolder = options && options.folder;
    el.replaceChildren(root);
    load();
    sync();
    showList(matchMedia("(min-width: 1000px)").matches);
    fab.classList.remove("vfa-unread");
    toEnd();
  }
  function leavePage() {
    if (!host) return;
    host = null;
    drawer.appendChild(root);
    showList(false);
    sync();
  }

  function mount() {
    if (mounted) return;
    mounted = true;
    root = document.createElement("div");
    root.className = "vfa";
    drawer = document.createElement("aside");
    drawer.className = "vfa-drawer";
    drawer.setAttribute("role", "dialog");
    drawer.setAttribute("aria-label", t("asst.title"));
    drawer.hidden = true;
    drawer.appendChild(root);
    fab = document.createElement("button");
    fab.type = "button";
    fab.className = "vfa-fab";
    fab.hidden = true;
    fab.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/><path d="M8 9.5h8M8 12.5h5"/></svg>`;
    live = document.createElement("div");
    live.className = "vfa-sr";
    live.setAttribute("role", "status");
    document.body.append(drawer, fab, live);
    labels();
    fab.addEventListener("click", () => toggle(true));
    root.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || host) return;
      e.preventDefault(); e.stopPropagation();
      toggle(false);
    });
  }
  function labels() {
    fab.setAttribute("aria-label", t("asst.open"));
    fab.title = t("asst.open");
    drawer.setAttribute("aria-label", t("asst.title"));
  }

  // account preference: bubble on (default) or not; the Ask tab works either way
  function setEnabled(on) {
    enabled = on;
    document.dispatchEvent(new CustomEvent("vf:assistant", { detail: on }));
    if (!on) { st.open = false; persist(); }
    else if (st.convId && !host) load();          // to notify when the answer arrives
    sync();
  }

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "j" && enabled && mounted) {
      e.preventDefault();
      if (host) return $(".vfa-input").focus();
      toggle(!st.open);
    }
  });
  document.addEventListener("vf:jobs-open", () => { if (mounted && st.open && !host) toggle(false); });
  VFI18N.onChange(() => {
    if (!mounted) return;
    labels();
    if (!loaded) return;
    skeleton();
    if (host) showList(st.showList);
    fill();
  });

  window.VFAssistant = { page, leavePage, setEnabled };
  document.addEventListener("DOMContentLoaded", async () => {
    mount();
    let prefs = null;
    try { prefs = (await getJSON("/api/me/prefs")).prefs; } catch (e) { return; }     // no session: nothing shows up
    setEnabled(prefs.assistant !== false);
    if (enabled && st.open && !host) load();
  });
})();
