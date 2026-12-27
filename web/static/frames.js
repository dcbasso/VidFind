/* VidFind — video Frames tab: saves as an image the frame where the player stopped. Depends on i18n.js. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const $ = (id) => document.getElementById(id);
  const clock = (s) => Math.floor(s / 60) + ":" + (s % 60).toFixed(2).padStart(5, "0");
  let ctx = null, frames = null, busy = false;

  // "1:02.5" or "62.5"; empty or unreadable returns null
  function seconds(text) {
    const s = text.trim().replace(",", ".");
    if (!/^(\d+:)*\d+(\.\d+)?$/.test(s)) return null;
    return s.split(":").reduce((sum, part) => sum * 60 + Number(part), 0);
  }

  function paint() {
    if (!frames) return;
    $("sh-list").innerHTML = !frames.length ? `<li class="cut-note">${t("sh.none")}</li>` : frames.map((f) => {
      const page = "/image?path=" + encodeURIComponent(f.video_path), label = `${clock(f.time)} · ${f.width}×${f.height}`;
      return `<li><a href="${page}"><img loading="lazy" alt="${esc(f.name)}" src="/api/video/thumbnail?video_path=${encodeURIComponent(f.video_path)}"></a>
        <span>${esc(label)}</span>
        <span class="row"><button type="button" class="action-btn" data-go="${f.time}" aria-label="${esc(t("sh.goTo", { t: clock(f.time) }))}">${t("sh.go")}</button>
        <a class="action-btn" href="/api/video?path=${encodeURIComponent(f.video_path)}&download=1" download aria-label="${esc(t("vp.download") + " " + f.name)}">↓ ${t("vp.download")}</a></span></li>`;
    }).join("");
  }

  async function load() {
    const r = await fetch("/api/video/frames?video_path=" + encodeURIComponent(ctx.videoPath))
      .then((res) => (res.ok ? res.json() : null)).catch(() => null);
    if (!r) { $("sh-msg").textContent = t("error.videos"); return; }
    frames = r.frames;
    paint();
  }

  async function capture(time) {
    if (busy) return;
    if (time === null || time === undefined) { $("sh-msg").textContent = t("sh.err.time_invalid"); return; }
    busy = true;
    $("sh-go").disabled = $("sh-now").disabled = true;
    $("sh-msg").textContent = t("sh.working");
    const r = await fetch("/api/video/frame", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ video_path: ctx.videoPath, time, format: $("sh-format").value }) }).catch(() => null);
    const data = r ? await r.json().catch(() => ({})) : {};
    if (r && r.ok) {
      $("sh-msg").innerHTML = `${esc(t("sh.done", { t: clock(time) }))} <a href="/image?path=${encodeURIComponent(data.image.video_path)}">${esc(t("img.open"))}</a>`;
      await load();
    } else {
      const key = "sh.err." + data.error;
      $("sh-msg").textContent = t(t(key) === key ? "sh.err.generic" : key);
    }
    busy = false;
    $("sh-go").disabled = $("sh-now").disabled = false;
  }

  window.VFFrames = {
    load,
    init(options) {
      ctx = options;
      const follow = () => { if (document.activeElement !== $("sh-time")) $("sh-time").value = clock(ctx.player.currentTime || 0); };
      follow();
      ["pause", "seeked"].forEach((e) => ctx.player.addEventListener(e, follow));
      $("sh-form").addEventListener("submit", (e) => { e.preventDefault(); capture(seconds($("sh-time").value)); });
      $("sh-now").addEventListener("click", () => {       // the button under the player: stops and saves what is on screen
        ctx.player.pause();
        const time = ctx.player.currentTime || 0;
        $("sh-time").value = clock(time);
        ctx.show();
        capture(time);
      });
      $("sh-list").addEventListener("click", (e) => {
        const b = e.target.closest("[data-go]");
        if (b) ctx.seek(Number(b.dataset.go));
      });
      VFI18N.onChange(paint);
    },
  };
})();
