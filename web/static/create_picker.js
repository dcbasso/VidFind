// VidFind — pick a frame or an excerpt of an archive video (Create area). Uses t, esc and api from create.html.
(function () {
  "use strict";
  const CSS = `#vf-pick { margin: auto; padding: 14px; width: min(920px, 94vw); max-height: 92vh; overflow: auto;
      background: var(--color-surface); color: var(--color-text); border: 1px solid var(--color-divider); border-radius: 8px; font-size: 13px; }
    #vf-pick::backdrop { background: color-mix(in srgb, black 70%, transparent); }
    #vf-pick header, #vf-pick .pick-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 8px 0; }
    #vf-pick header { justify-content: space-between; margin-top: 0; }
    #vf-pick input { font: inherit; color: inherit; background: transparent; border: 1px solid var(--color-divider); border-radius: 6px; padding: 5px 8px; }
    #vf-pick input[type=search] { width: 100%; box-sizing: border-box; }
    #vf-pick input[type=number] { width: 90px; }
    #vf-pick button { font: inherit; cursor: pointer; color: inherit; background: transparent; border: 1px solid var(--color-divider); border-radius: 6px; padding: 5px 10px; }
    #vf-pick button.go { border-color: var(--color-accent); color: var(--color-accent); font-weight: 600; }
    #vf-pick button:disabled { opacity: .5; cursor: default; }
    #vf-pick .pick-list { max-height: 180px; overflow: auto; display: flex; flex-direction: column; gap: 4px; margin: 8px 0; }
    #vf-pick .pick-list button { text-align: left; }
    #vf-pick video { display: block; width: 100%; max-height: 46vh; background: black; }
    #vf-pick .muted { opacity: .7; }
    #vf-pick .err { color: var(--color-err, #f87171); }`;
  const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

  /* kind: "frame" | "clip". onPick receives {video_path, time} or {video_path, start, end}. */
  function open({ kind, onPick }) {
    const doc = window.parent !== window ? window.parent.document : document;
    const old = doc.getElementById("vf-pick");
    if (old && old.open) return;
    if (old) old.remove();
    if (!doc.getElementById("vf-pick-css")) {
      const css = doc.createElement("style");
      css.id = "vf-pick-css";
      css.textContent = CSS;
      doc.head.appendChild(css);
    }
    const clip = kind === "clip";
    const dialog = doc.createElement("dialog");
    dialog.id = "vf-pick";
    dialog.innerHTML = `<header><b>${esc(t(clip ? "cr.pick.titleClip" : "cr.pick.titleFrame"))}</b>
        <button type="button" data-do="close">${esc(t("common.close"))}</button></header>
      <p class="muted">${esc(t(clip ? "cr.pick.helpClip" : "cr.pick.helpFrame"))}</p>
      <input type="search" placeholder="${esc(t("cr.pick.search"))}" aria-label="${esc(t("cr.pick.search"))}" autofocus>
      <div class="pick-list"></div>
      <div class="pick-player" hidden>
        <b class="pick-name"></b>
        <video controls preload="metadata"></video>
        <div class="pick-row">${clip
          ? `<button type="button" data-do="start">${esc(t("cr.pick.markStart"))}</button>
             <label>${esc(t("cr.pick.from"))} <input type="number" min="0" step="0.1" name="start" value="0"></label>
             <button type="button" data-do="end">${esc(t("cr.pick.markEnd"))}</button>
             <label>${esc(t("cr.pick.to"))} <input type="number" min="0" step="0.1" name="end" value="5"></label>` : ""}
          <button type="button" class="go" data-do="use">${esc(t(clip ? "cr.pick.useClip" : "cr.pick.useFrame"))}</button></div>
      </div>
      <p class="err" role="alert"></p>`;
    const $q = (sel) => dialog.querySelector(sel);
    const list = $q(".pick-list"), video = $q("video"), error = $q(".err");
    let videos = [], shown = [], chosen = null, timer = null, turn = 0;

    function draw(rows) {
      shown = rows.slice(0, 60);
      list.innerHTML = shown.length ? shown.map((r, i) => `<button type="button" data-row="${i}">${esc(r.video_name)}
          ${r.start === undefined ? "" : `<span class="muted">· ${clock(r.start)} · ${esc(r.text)}</span>`}</button>`).join("")
        : `<span class="muted">${esc(t("cr.pick.none"))}</span>`;
    }

    // by name and by what appears in the scene (scenes index, which already tells the instant)
    async function search() {
      const q = $q("input[type=search]").value.trim(), mine = ++turn;
      const byName = videos.filter((v) => (v.video_name || "").toLowerCase().includes(q.toLowerCase()));
      if (!q) return draw(byName);
      let hits = [];
      try { hits = (await api("/api/search/scenes?limit=20&q=" + encodeURIComponent(q))).hits; } catch (e) { error.textContent = e.message; }
      if (mine !== turn) return;
      draw([...byName, ...hits.map((h) => ({ video_path: h.video_path, video_name: h.video_name, start: Number(h.start) || 0,
        text: String(h.description || "").replace(/<\/?mark>/g, "").slice(0, 110) }))]);
    }

    function pick(row) {
      chosen = row;
      error.textContent = "";
      $q(".pick-player").hidden = false;
      $q(".pick-name").textContent = row.video_name;
      const at = row.start || 0;
      video.src = "/api/video?path=" + encodeURIComponent(row.video_path);
      video.onloadedmetadata = () => { video.currentTime = at; };
      if (clip) { $q("[name=start]").value = at.toFixed(1); $q("[name=end]").value = (at + 5).toFixed(1); }
    }

    async function use(button) {
      const body = { video_path: chosen.video_path };
      if (clip) {
        body.start = Number($q("[name=start]").value);
        body.end = Number($q("[name=end]").value);
        if (!(body.end - body.start >= 0.5 && body.end - body.start <= 60)) { error.textContent = t("cr.pick.range"); return; }
      } else {
        video.pause();
        body.time = video.currentTime;
      }
      button.disabled = true;
      try { await onPick(body); dialog.close(); }
      catch (e) { error.textContent = e.message; button.disabled = false; }
    }

    dialog.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.row !== undefined) return pick(shown[Number(b.dataset.row)]);
      if (b.dataset.do === "close") return dialog.close();
      if (b.dataset.do === "start" || b.dataset.do === "end") $q(`[name=${b.dataset.do}]`).value = video.currentTime.toFixed(1);
      if (b.dataset.do === "use") use(b);
    });
    $q("input[type=search]").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 300); });
    // the main screen shortcuts do not act while the dialog is open
    dialog.addEventListener("keydown", (e) => e.stopPropagation());
    dialog.addEventListener("close", () => { video.pause(); dialog.remove(); });
    doc.body.appendChild(dialog);
    dialog.showModal();
    api("/api/videos").then((rows) => { videos = rows.filter((v) => !/\.(wav|flac|mp3|m4a|aac|ogg|opus|jpe?g|png|webp|gif)$/i.test(v.raw_path || v.video_path)); search(); }, (e) => { error.textContent = e.message; });
  }

  window.VFPick = { open };
})();
