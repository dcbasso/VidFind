/* Áudio na página do item (dentro de Gerenciar): baixar ou guardar uma faixa em outro formato e,
   nos vídeos, trocar ou somar faixa usando um áudio do acervo. O original nunca é alterado. */
window.VFAudio = (() => {
  const FORMATS = [["wav", "WAV 16 bits"], ["wav24", "WAV 24 bits"], ["flac", "FLAC"], ["mp3", "MP3 192 kbps"], ["m4a", "M4A (AAC) 192 kbps"], ["opus", "Opus 128 kbps"]];
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let ctx = null, sounds = null, box = null;

  const value = (sel) => box.querySelector(sel).value;
  const say = (msg, html) => { const el = box.querySelector("#au-msg"); if (html) el.innerHTML = msg; else el.textContent = msg; };

  function exportQuery() {
    return new URLSearchParams({ video_path: ctx.videoPath, track: value("#au-track"), format: value("#au-format"),
                                 mono: box.querySelector("#au-mono").checked ? "1" : "0" });
  }

  async function post(url, body, button) {
    button.disabled = true;
    say(t("au.working"));
    try {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.error || "generic");
      say(`${esc(t("au.saved"))} <a href="/video?path=${encodeURIComponent(data.video.video_path)}">${esc(data.video.name)}</a>`, true);
    } catch (e) {
      const key = "au.err." + e.message;
      say(t(key) === key ? t("au.err.generic") : t(key));
    }
    button.disabled = false;
  }

  function draw() {
    if (!ctx) return;
    const tech = ctx.getTech(), tracks = (tech && tech.status === "ok" && tech.audio) || [];
    box.hidden = !tech || tech.status !== "ok" || (!tracks.length && ctx.isAudio);
    if (box.hidden) return;
    const exportPart = !tracks.length ? "" : `
      <h3>${t("au.export")}</h3>
      <p class="cut-note">${t("au.exportHelp")}</p>
      <div class="cut-row">
        <label ${tracks.length > 1 ? "" : "hidden"}>${t("au.track")} <select id="au-track">${tracks.map((a, i) =>
          `<option value="${i + 1}">${i + 1} · ${esc(a.language || a.codec || "")}</option>`).join("")}</select></label>
        <label>${t("au.format")} <select id="au-format">${FORMATS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></label>
        <label><input type="checkbox" id="au-mono"> ${t("au.mono")}</label>
      </div>
      <div class="cut-row">
        <button type="button" class="action-btn" id="au-download">↓ ${t("au.download")}</button>
        <button type="button" class="action-btn" id="au-save">${t("au.save")}</button>
      </div>`;
    const swapPart = ctx.isAudio ? "" : `
      <h3>${t("au.swap")}</h3>
      <p class="cut-note">${t("au.swapHelp")}</p>
      <div class="cut-row">
        <label>${t("au.sound")} <select id="au-sound"><option value="">${t("au.pick")}</option>${(sounds || []).map(s =>
          `<option value="${esc(s.video_path)}">${esc(s.video_name)}</option>`).join("")}</select></label>
        <label>${t("au.mode")} <select id="au-mode"><option value="add">${t("au.mode.add")}</option><option value="replace">${t("au.mode.replace")}</option></select></label>
        <label>${t("au.lang")} <input type="text" id="au-lang" class="cut-time" maxlength="3" placeholder="por"></label>
        <button type="button" class="action-btn" id="au-apply">${t("au.apply")}</button>
      </div>
      ${sounds && !sounds.length ? `<p class="cut-note">${t("au.noSounds")} <a href="/upload">${t("au.upload")}</a></p>` : ""}`;
    box.innerHTML = exportPart + swapPart + `<p class="cut-note" id="au-msg" role="status"></p>`;
    box.querySelector("#au-download")?.addEventListener("click", () => {
      const a = document.createElement("a");
      a.href = `/api/audio/export?${exportQuery()}`;
      a.download = "";
      a.click();
      say(t("au.preparing"));
    });
    box.querySelector("#au-save")?.addEventListener("click", e => {
      const q = Object.fromEntries(exportQuery());
      post("/api/audio/save", { ...q, mono: q.mono === "1" }, e.currentTarget);
    });
    box.querySelector("#au-apply")?.addEventListener("click", e => {
      if (!value("#au-sound")) return say(t("au.pickFirst"));
      post("/api/audio/track", { video_path: ctx.videoPath, audio_path: value("#au-sound"), mode: value("#au-mode"), language: value("#au-lang") }, e.currentTarget);
    });
  }

  return {
    init(options) {
      ctx = options;
      box = options.box;
      VFI18N.onChange(draw);
    },
    async open() {
      draw();
      if (!ctx.isAudio && sounds === null) {
        try { sounds = (await fetch("/api/library?kind=audio&per_page=200").then(r => r.json())).items || []; }
        catch (e) { sounds = []; }
        draw();
      }
    },
  };
})();
