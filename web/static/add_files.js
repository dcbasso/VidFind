/* VidFind — Add > Upload files: a batch of videos, audio files and images.
   One file at a time, in chunks (/api/uploads); video and audio are queued as soon as they finish uploading,
   with the options of their type; an image goes straight into the archive. One failure does not stop the rest. */
const VFAddFiles = (function () {
  const EXTS = {
    video: ["mp4", "mov", "mkv", "mxf", "mpg", "mpeg", "vob", "ts", "m2ts", "mts", "avi"],
    audio: ["wav", "flac", "mp3", "m4a", "aac", "ogg", "opus"],
    image: ["jpg", "jpeg", "png", "webp", "gif"],
  };
  const KINDS = Object.keys(EXTS);
  const TAB = { video: "videos", audio: "audios", image: "imagens" };
  const $ = (id) => document.getElementById(id);
  const items = [];
  let preset = "", conv = null, running = false, nextId = 0;

  const kindOf = (name) => KINDS.find((k) => EXTS[k].includes(name.split(".").pop().toLowerCase())) || null;
  const errText = (code) => (["image_invalid", "unsupported_format", "invalid_size", "network"].includes(code) ? t("bu.err." + code) : code);

  function fmtBytes(b) {
    const u = ["B", "KB", "MB", "GB", "TB"];
    let i = 0; while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return `${b.toLocaleString(VFI18N.locale(), { maximumFractionDigits: i >= 2 ? 2 : 0 })} ${u[i]}`;
  }

  async function call(url, opts) {
    const r = await fetch(url, opts).catch((e) => { throw e.name === "AbortError" ? e : new Error("network"); });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "HTTP " + r.status);
    return data;
  }
  const post = (url, body, signal) => call(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });

  // ── list ──
  function add(files) {
    for (const file of files) {
      const key = `${file.name}|${file.size}|${file.lastModified}`;
      if (items.some((i) => i.key === key && i.status !== "done")) continue;
      const kind = kindOf(file.name);
      const bad = !kind ? "unsupported_format" : !file.size ? "invalid_size" : null;
      const it = { id: ++nextId, key, file, kind, status: bad ? "invalid" : "waiting", error: bad, pct: 0, queued: false };
      it.el = document.createElement("li");
      it.el.className = "bu-row";
      items.push(it);
      $("bu-list").appendChild(it.el);
      draw(it);
    }
    refresh();
  }

  function remove(it) {
    items.splice(items.indexOf(it), 1);
    it.el.remove();
    refresh();
  }

  function stateText(it) {
    if (it.status === "invalid" || it.status === "error") return errText(it.error);
    if (it.status === "waiting") return t(it.queued ? "bu.st.queuedUp" : "bu.st.waiting");
    if (it.status === "sending") return t("bu.st.sending", { pct: Math.floor(it.pct) });
    if (it.status === "checking") return t("bu.st.checking");
    return t(it.kind === "image" ? "bu.st.done" : "bu.st.job");
  }

  // a row is only redrawn when its state changes; progress updates in place so focus is not lost
  function draw(it) {
    const name = escHtml(it.file.name);
    const button = (act, label) => `<button type="button" class="btn btn-sm" data-act="${act}" aria-label="${t(label)}: ${name}">${t(label)}</button>`;
    const open = it.video ? `<a class="btn btn-sm" href="/${it.kind === "image" ? "image" : "video"}?path=${encodeURIComponent(it.video.play_path)}" aria-label="${t("bu.open")}: ${name}">${t("bu.open")}</a>` : "";
    const actions = { waiting: button("remove", "bu.remove"), invalid: button("remove", "bu.remove"), sending: button("cancel", "bu.cancel"),
      checking: "", error: button("retry", "bu.retry") + button("remove", "bu.remove"), done: open }[it.status];
    const note = it.note ? `<p class="bu-note">${it.note.map((k) => t(k)).join(" ")}</p>` : "";
    it.el.dataset.status = it.status;
    it.el.innerHTML = `
      <div class="bu-name"><b>${name}</b><small>${it.kind ? t("lib.kind." + it.kind) + " · " : ""}${fmtBytes(it.file.size)}</small></div>
      <div class="bu-state"><span>${escHtml(stateText(it))}</span>${it.jobId ? " " + VFJobs.link(it.jobId) : ""}
        ${it.status === "sending" ? `<progress max="100" value="${it.pct}" aria-label="${name}"></progress>` : ""}</div>
      <div class="bu-actions">${actions}</div>${note}`;
  }

  function progress(it) {
    const bar = it.el.querySelector("progress");
    if (!bar) return;
    bar.value = it.pct;
    bar.previousElementSibling.textContent = stateText(it);
  }

  const escHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  function refresh() {
    const count = (k) => items.filter((i) => i.kind === k && i.status !== "invalid").length;
    const parts = KINDS.filter(count).map((k) => t(`lib.count.${TAB[k]}.${count(k) === 1 ? "one" : "many"}`)).map((label, i) => `${count(KINDS.filter(count)[i])} ${label}`);
    const size = items.reduce((sum, i) => sum + (i.status === "invalid" ? 0 : i.file.size), 0);
    $("bu-total").textContent = parts.length ? [...parts, fmtBytes(size)].join(" · ") : "";
    $("bu-opt-video").hidden = !count("video");
    $("bu-opt-audio").hidden = !count("audio");
    $("bu-opt-priority").hidden = !count("video") && !count("audio");

    const pending = items.filter((i) => i.status === "waiting" && !i.queued).length;
    const send = $("bu-send");
    send.disabled = !pending;
    send.textContent = pending ? t(pending === 1 ? "bu.send.one" : "bu.send.many", { n: pending }) : t("bu.send.none");

    const done = items.filter((i) => i.status === "done"), failed = items.filter((i) => i.status === "error").length;
    const box = $("bu-summary");
    box.hidden = running || (!done.length && !failed);
    if (box.hidden) return;
    const kinds = [...new Set(done.map((i) => i.kind))];
    $("bu-summary-text").textContent = [t(done.length === 1 ? "bu.sum.one" : "bu.sum.many", { n: done.length }),
      failed ? t("bu.sum.failed", { n: failed }) : ""].filter(Boolean).join(" · ");
    $("bu-see").href = `/?tab=${kinds.length === 1 ? TAB[kinds[0]] : "todos"}&sort=-created`;
    $("bu-see").hidden = !done.length;
    $("bu-queue").hidden = !done.some((i) => i.jobId);
  }

  // ── upload ──
  function options(kind) {
    const p = kind === "video" ? "v" : "a";
    const selected = kind === "video" && conv ? conv.selected() : [];
    return {
      primary_lang: $(p + "-lang").value,
      extra_langs: [...document.querySelectorAll(`#${p}-extra input:checked`)].map((el) => el.value),
      profile_ids: selected,
      generate_subtitles: $(p + "-subs").checked,
      generate_scenes: kind === "video" && $("v-scenes").checked,
      timebox_interval: Number($("v-interval").value),
      priority: Number($("bu-priority").value),
    };
  }

  async function upload(it) {
    const signal = it.abort.signal;
    if (it.upload) {   // resume: the server says which chunks have already arrived
      it.upload = await call(`/api/uploads/${it.upload.id}`, { signal }).then((d) => (d.upload.status === "uploading" || d.upload.status === "completed" ? d.upload : null))
        .catch((e) => { if (e.name === "AbortError") throw e; return null; });
    }
    if (!it.upload) it.upload = (await post("/api/uploads/init", { filename: it.file.name, total_size: it.file.size, folder: $("folder-input").value }, signal)).upload;
    const { id, chunk_size: size, total_chunks: total } = it.upload;
    const received = new Set(it.upload.received_chunks || []);
    let sent = received.size * size;
    for (let idx = 0; idx < total && it.upload.status !== "completed"; idx++) {
      if (received.has(idx)) continue;
      const blob = it.file.slice(idx * size, Math.min(it.file.size, (idx + 1) * size));
      await call(`/api/uploads/${id}/chunk?index=${idx}`, { method: "PATCH", body: blob, signal });
      sent += blob.size;
      it.pct = Math.min(100, (sent / it.file.size) * 100);
      progress(it);
    }
    it.status = "checking";
    draw(it);
    try {
      const data = await call(`/api/uploads/${id}/complete`, { method: "POST" });
      it.video = data.video;
      it.probe = data.probe;
      it.webSafe = data.web_safe;
    } catch (e) {
      if (e.message !== "network") it.upload = null;   // the server refused the file: retrying starts over
      throw e;
    }
  }

  async function send(it) {
    it.abort = new AbortController();
    it.status = "sending";
    it.error = null;
    draw(it);
    refresh();
    try {
      const opts = it.kind === "image" ? null : options(it.kind);
      const hasH264 = it.kind === "video" && conv ? conv.hasH264() : false;
      if (!it.video) await upload(it);
      if (opts) {
        const mute = it.probe && !it.probe.audio;
        it.note = [mute && opts.generate_subtitles ? "bu.note.mute" : null,
          it.kind === "video" && it.webSafe === false && !hasH264 ? "bu.note.unsafe" : null].filter(Boolean);
        if (mute) opts.generate_subtitles = false;
        it.jobId = (await post("/api/jobs", { video_id: it.video.id, ...opts })).job.id;
      }
      it.status = "done";
    } catch (e) {
      if (e.name === "AbortError") {
        if (it.upload) fetch(`/api/uploads/${it.upload.id}`, { method: "DELETE" }).catch(() => {});
        return remove(it);
      }
      it.status = "error";
      it.error = e.message;
    }
    it.queued = false;
    draw(it);
    refresh();
  }

  async function run() {
    if (running) return refresh();
    running = true;
    let it;
    while ((it = items.find((i) => i.status === "waiting" && i.queued))) await send(it);
    running = false;
    refresh();
  }

  // ── screen ──
  function syncExtra(p) {
    const primary = $(p + "-lang").value;
    document.querySelectorAll(`#${p}-extra input`).forEach((cb) => {
      const same = cb.value === primary;
      cb.disabled = same;
      if (same) cb.checked = false;
      cb.parentElement.classList.toggle("disabled", same);
    });
  }

  function labels() {
    $("bu-drop-title").textContent = t("bu.drop." + (preset || "any"));
    $("bu-formats").textContent = (preset ? [preset] : KINDS).map((k) => `${t("lib.kind." + k)}: ${EXTS[k].map((e) => "." + e).join(", ")}`).join(" · ");
  }

  async function init(settings, kind) {
    preset = EXTS[kind] ? kind : "";
    const input = $("file-input"), zone = $("dropzone");
    input.accept = (preset ? [preset] : KINDS).flatMap((k) => EXTS[k].map((e) => "." + e)).join(",");
    const interval = Math.max(2, Math.min(10, parseInt(settings.default_timebox_interval || "10", 10)));
    $("v-interval").value = interval;
    $("v-interval-val").textContent = interval + "s";
    for (const p of ["v", "a"]) {
      if (settings.default_language) $(p + "-lang").value = settings.default_language;
      $(p + "-lang").addEventListener("change", () => syncExtra(p));
      syncExtra(p);
    }
    $("v-interval").addEventListener("input", (e) => { $("v-interval-val").textContent = e.target.value + "s"; });
    zone.addEventListener("click", () => input.click());
    zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("dragover"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
    zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("dragover"); add(e.dataTransfer.files); });
    input.addEventListener("change", () => { add(input.files); input.value = ""; });
    $("bu-send").addEventListener("click", () => {
      items.forEach((i) => { if (i.status === "waiting") { i.queued = true; draw(i); } });
      run();
    });
    $("bu-list").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      const it = items.find((i) => i.el.contains(b));
      if (b.dataset.act === "cancel") return it.abort.abort();
      if (b.dataset.act === "remove") return remove(it);
      it.status = "waiting";
      it.queued = true;
      draw(it);
      run();
    });
    window.addEventListener("beforeunload", (e) => { if (running) { e.preventDefault(); e.returnValue = ""; } });
    labels();
    refresh();
    conv = await VFConv.picker($("conv-picker"), {});
  }

  async function relabel() {
    labels();
    items.forEach(draw);
    refresh();
    if (conv) conv = await VFConv.picker($("conv-picker"), { selected: conv.selected() });   // keeps what was checked
  }

  return { init, relabel };
})();
