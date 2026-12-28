/* VidFind — jobs side panel and clickable job number. Depends on i18n.js.
   Any element with data-job="<id>" opens the panel on that job. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ACTIVE = ["running", "queued", "paused", "canceling"];

  const CSS = `
    .vfj-link { background: none; border: 0; padding: 0; font: inherit; cursor: pointer;
      color: var(--color-accent); text-decoration: underline; }
    .vfj-tab { position: fixed; right: 0; top: 50%; transform: translateY(-50%); z-index: 90; writing-mode: vertical-rl;
      background: var(--color-surface); color: var(--color-text); border: 1px solid var(--color-divider); border-right: 0;
      border-radius: 8px 0 0 8px; padding: 10px 5px; font: 600 12px var(--font-body, sans-serif); cursor: pointer; }
    .vfj-tab b { color: var(--color-accent); }
    .vfj-panel { position: fixed; top: 0; right: 0; bottom: 0; width: min(360px, 100vw); z-index: 95; overflow-y: auto;
      background: var(--color-surface); color: var(--color-text); border-left: 1px solid var(--color-divider);
      box-shadow: -8px 0 24px rgba(0,0,0,.35); padding: 14px; font-size: 13px; line-height: 1.45; }
    .vfj-panel[hidden], .vfj-tab[hidden] { display: none; }
    .vfj-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
    .vfj-item { border: 1px solid var(--color-divider); border-radius: 8px; padding: 10px; margin-bottom: 8px; }
    .vfj-item.sel { border-color: var(--color-accent); }
    .vfj-row { display: flex; gap: 8px; align-items: center; justify-content: space-between; flex-wrap: wrap; }
    .vfj-item a { color: var(--color-accent); overflow-wrap: anywhere; }
    .vfj-muted { opacity: .7; font-size: 12px; }
    .vfj-bar { height: 5px; border-radius: 999px; background: var(--color-divider); overflow: hidden; margin: 5px 0; }
    .vfj-bar i { display: block; height: 100%; background: var(--color-accent); }
    .vfj-btn { background: none; color: inherit; border: 1px solid var(--color-divider); border-radius: 6px;
      padding: 3px 9px; font: inherit; font-size: 12px; cursor: pointer; }
    .vfj-err { color: var(--color-err, #f87171); font-size: 12px; overflow-wrap: anywhere; }`;

  // start, end, total and tokens: the same text for job, step, generation and download
  const when = (iso) => iso ? new Date(iso).toLocaleString(VFI18N.locale()) : "—";
  function took(from, to) {
    const s = Math.max(0, Math.round((to - Date.parse(from)) / 1000));
    const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
    return (h ? h + " h " : "") + (h || m ? m + " min " : "") + (s % 60) + " s";
  }
  function timing(x, running) {
    const end = x.finished_at ? Date.parse(x.finished_at) : running ? Date.now() : null;
    const i = x.prompt_tokens || 0, o = x.completion_tokens || 0;
    return t("jobs.timing", { start: when(x.started_at), end: when(x.finished_at),
      total: x.started_at && end ? took(x.started_at, end) : "—",
      tokens: i || o ? t("jobs.tokens", { i, o }) : "—" });
  }
  // the job adds up the tokens of its steps
  function jobTiming(j) {
    const sum = (k) => (j.steps || []).reduce((a, s) => a + (s[k] || 0), 0);
    return timing({ ...j, prompt_tokens: sum("prompt_tokens"), completion_tokens: sum("completion_tokens") }, j.status === "running");
  }
  const createLabel = (c) => t("jobs.create." + (c.view === "upscale" ? "upscale" : c.engine === "archive" ? (c.target === "clip" ? "archive" : "frame") : c.target));
  const rank = (s) => s === "running" ? 0 : s === "queued" ? 1 : 2;
  // jobs and Create area generations in a single list: what is in progress first, then the newest
  const merge = (list, made) => [...list, ...made.map((c) => ({ ...c, creation: true }))].sort((a, b) =>
    rank(a.status) - rank(b.status) || String(b.created_at).localeCompare(String(a.created_at)));

  let creations = [];
  let tab, panel, jobs = [], selected = null, extra = null, timer = null, tech = null;
  const expanded = new Set();

  const link = (id, text) => `<button type="button" class="vfj-link" data-job="${Number(id)}">${esc(text || "#" + id)}</button>`;
  // writes the text into an element, turning each "#123" into a clickable number
  function message(el, text) { el.innerHTML = esc(text).replace(/#(\d+)/g, (m, id) => link(id)); }

  async function getJSON(url) {
    try { const r = await fetch(url); return r.ok ? await r.json() : null; } catch (e) { return null; }
  }

  async function refresh() {
    clearTimeout(timer);
    if (!document.hidden) {
      const data = await getJSON("/api/jobs?limit=30");
      if (data) {
        jobs = data.jobs || [];
        creations = data.creations || [];
        tech = data.tech || null;
        // old job, outside the recent list: fetches only it
        extra = null;
        if (selected && !jobs.some((j) => j.id === selected)) {
          const one = await getJSON("/api/jobs/" + selected);
          extra = one && one.job;
        }
        render();
      }
    }
    timer = setTimeout(refresh, panel.hidden ? 15000 : 3000);
  }

  function actions(j) {
    const b = (act, key) => `<button type="button" class="vfj-btn" data-act="${act}" data-id="${j.id}">${esc(t(key))}</button>`;
    return [["queued", "running"].includes(j.status) ? b("pause", "q.pause") : "",
      j.status === "paused" ? b("resume", "q.resume") : "",
      ["failed", "canceled"].includes(j.status) ? b("retry", "q.retry") : "",
      ["queued", "running", "paused"].includes(j.status) ? b("cancel", "q.cancel") : ""].join("");
  }

  function item(j) {
    const pct = Math.round(j.progress_pct || 0);
    const open = expanded.has(j.id);
    const steps = open ? (j.steps || []).map((s) => `<div class="vfj-row vfj-muted"><span>${esc(VFI18N.stepLabel(s))}</span>
      <span>${esc(s.status === "failed" ? t("job.stepFailed") : Math.round(s.progress_pct || 0) + "%")}</span></div>
      <div class="vfj-muted">${esc(timing(s, s.status === "running"))}</div>`).join("") : "";
    const name = j.play_path ? `<a href="/video?path=${encodeURIComponent(j.play_path)}">${esc(j.video_name)}</a>` : esc(j.video_name);
    return `<div class="vfj-item${j.id === selected ? " sel" : ""}" data-item="${j.id}">
      <div class="vfj-row"><b>#${j.id}</b><span class="vfj-muted">${esc(t("job.st." + j.status))} · ${pct}%</span></div>
      <div>${name}</div>
      ${j.current_step ? `<div class="vfj-muted">${esc(VFI18N.stepLabel({ label: j.current_step }))}</div>` : ""}
      <div class="vfj-bar"><i style="width:${pct}%"></i></div>
      ${j.error_message ? `<div class="vfj-err">${esc(VFI18N.serverText(j.error_message))}</div>` : ""}
      <div class="vfj-muted">${esc(jobTiming(j))}</div>
      ${steps}
      <div class="vfj-row" style="justify-content:flex-start;margin-top:6px">
        <button type="button" class="vfj-btn" data-act="steps" data-id="${j.id}">${esc(t(open ? "jobs.hideSteps" : "jobs.steps"))}</button>${actions(j)}
      </div>
    </div>`;
  }

  function creationItem(c) {
    return `<div class="vfj-item">
      <div class="vfj-row"><b>${esc(createLabel(c))}</b><span class="vfj-muted">${esc(t("job.st." + c.status))}</span></div>
      <div><a href="/create" target="_top">${esc(c.item_name)}</a></div>
      ${c.error ? `<div class="vfj-err">${esc(c.error)}</div>` : ""}
      <div class="vfj-muted">${esc(timing(c, c.status === "running"))}</div>
      ${c.status === "queued" ? `<div class="vfj-row" style="justify-content:flex-start;margin-top:6px">
        <button type="button" class="vfj-btn" data-act="drop" data-id="${c.id}">${esc(t("q.cancel"))}</button></div>` : ""}
    </div>`;
  }

  // technical data reading in progress (new or old archive)
  function techLine() {
    if (!tech || tech.done >= tech.total) return "";
    return `<div class="vfj-item"><div>${esc(t("jobs.tech", { done: tech.done, total: tech.total }))}</div>
      <div class="vfj-bar"><i style="width:${Math.round(100 * tech.done / tech.total)}%"></i></div>
      ${tech.errors ? `<div class="vfj-muted">${esc(t("jobs.techErrors", { errors: tech.errors }))}</div>` : ""}</div>`;
  }

  function render() {
    const active = [...jobs, ...creations].filter((j) => ACTIVE.includes(j.status)).length;
    tab.innerHTML = `${esc(t("jobs.tab"))}${active ? ` <b>${active}</b>` : ""}`;
    tab.setAttribute("aria-label", `${t("jobs.tab")}${active ? ` ${active}` : ""} — ${t("jobs.title")}`);
    if (panel.hidden) return;
    const list = merge(extra ? [extra, ...jobs] : jobs, creations);
    const top = panel.scrollTop;
    panel.innerHTML = `<div class="vfj-head"><b>${esc(t("jobs.title"))}</b>
        <button type="button" class="vfj-btn" data-act="close">${esc(t("jobs.close"))}</button></div>
      ${techLine()}
      ${list.length ? list.map((x) => x.creation ? creationItem(x) : item(x)).join("") : `<div class="vfj-muted">${esc(t("q.none"))}</div>`}`;
    panel.scrollTop = top;
  }

  function show(visible) {
    if (visible) document.dispatchEvent(new Event("vf:jobs-open"));     // the assistant gets out of the way
    panel.hidden = !visible;
    tab.hidden = visible;
    render();
    refresh();
  }

  async function open(id) {
    selected = id ? Number(id) : null;
    if (selected) expanded.add(selected);
    document.dispatchEvent(new Event("vf:jobs-open"));
    panel.hidden = false;
    tab.hidden = true;
    render();
    await refresh();
    const el = selected && panel.querySelector(`[data-item="${selected}"]`);
    if (el) el.scrollIntoView({ block: "nearest" });
  }

  async function act(name, id) {
    if (name === "close") return show(false);
    if (name === "steps") { expanded.has(id) ? expanded.delete(id) : expanded.add(id); return render(); }
    if (name === "cancel" && !confirm(t("jobs.confirmCancel", { id }))) return;
    const r = await (name === "drop" ? fetch(`/api/create/images/${id}`, { method: "DELETE" })
      : fetch(`/api/jobs/${id}/${name}`, { method: "POST" })).catch(() => null);
    if (!r || !r.ok) alert(t("q.updateError"));
    refresh();
  }

  function start() {
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.appendChild(style);
    tab = document.createElement("button");
    tab.type = "button";
    tab.className = "vfj-tab";
    panel = document.createElement("aside");
    panel.className = "vfj-panel";
    panel.hidden = true;
    document.body.append(tab, panel);
    tab.addEventListener("click", () => show(true));
    panel.addEventListener("click", (e) => {
      const b = e.target.closest("[data-act]");
      if (b) act(b.dataset.act, Number(b.dataset.id));
    });
    // in the capture phase: the number may be inside a card that is also clickable
    document.addEventListener("click", (e) => {
      const b = e.target.closest("[data-job]");
      if (!b) return;
      e.preventDefault();
      e.stopPropagation();
      open(b.dataset.job);
    }, true);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) show(false); });
    VFI18N.onChange(render);
    render();
    refresh();
  }

  window.VFJobs = { open, close: () => panel && !panel.hidden && show(false), link, message, timing, jobTiming, merge, createLabel };
  document.addEventListener("DOMContentLoaded", start);
})();
