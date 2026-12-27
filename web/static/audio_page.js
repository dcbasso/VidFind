/* VidFind — page of an audio item: the same model as the video page, with the waveform in place of the picture.
   The Details tab gets the source and file data; the Files tab gets the audio formats. Depends on i18n.js. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const $ = (id) => document.getElementById(id);
  const num = (n) => Number(n).toLocaleString(VFI18N.locale(), { maximumFractionDigits: 1 });
  const size = (n) => (n == null ? "" : n < 1048576 ? Math.round(n / 1024) + " KB" : num(n / 1048576) + " MB");
  const clock = (s) => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");
  let path = "", item = null, tech = null;

  const group = (id, key, inner) => `<div class="meta-group" id="${id}"><h2 data-i18n="${key}">${t(key)}</h2>${inner}</div>`;
  const row = (k, v) => `<div class="meta-row"><span class="meta-label">${esc(t(k))}</span><span class="meta-value">${esc(v)}</span></div>`;

  // the waveform moves up to where the picture would be; the formats go at the start of the Files tab
  function layout() {
    document.querySelector(".vp-main").prepend(document.querySelector(".tl-box"));
    $("pane-files").insertAdjacentHTML("afterbegin",
      group("ap-files", "vf.versions", `<ul class="vf-list"></ul><p class="cut-note" role="status"></p>`));
  }

  // blocks at the start of the Details tab; the video page rewrites the tab, so they are redrawn every time
  function details(box) {
    box.innerHTML = group("ap-origin", "ap.origin", "<div></div>") + group("ap-facts", "ap.facts", "<div></div>");
    $("ap-origin").hidden = true;
    paintFacts();
    paintItem();
  }

  function paintFacts() {
    const box = document.querySelector("#ap-facts > div");
    if (!box) return;
    const a = tech && tech.status === "ok" && tech.audio[0];
    if (!a) { box.innerHTML = `<p class="cut-note">${t("aq.pending")}</p>`; return; }
    const c = tech.container;
    box.innerHTML = [c.duration != null && row("ap.duration", clock(c.duration)),
      a.codec && row("video.metaCodec", a.codec.toUpperCase()),
      (a.channel_layout || a.channels) && row("video.metaChannels", a.channel_layout || a.channels),
      a.sample_rate && row("video.metaSampleRate", num(a.sample_rate / 1000) + " kHz"),
      c.size != null && row("ap.size", size(c.size))].filter(Boolean).join("");
  }

  function paintItem() {
    if (!item) return;
    const src = item.source, part = item.extracted;
    if ($("ap-origin")) $("ap-origin").hidden = !src;
    if (src && $("ap-origin")) {
      const at = part ? Math.floor(part.start || 0) : 0;
      const href = `/video?path=${encodeURIComponent(src.video_path)}${at ? "&t=" + at : ""}`;
      const what = !part ? "" : [t("va.track", { n: part.track }), part.start || part.end != null
        ? t("va.clip", { a: clock(part.start || 0), b: part.end != null ? clock(part.end) : "…" }) : t("va.full")].join(" · ");
      document.querySelector("#ap-origin > div").innerHTML =
        `<a href="${href}" tabindex="-1" aria-hidden="true"><img class="ap-thumb" alt="" src="/api/video/thumbnail?video_path=${encodeURIComponent(src.video_path)}" onerror="this.remove()"></a>
         <p><a href="${href}">${esc(src.name)}</a></p><p class="cut-note">${esc(what)}</p>`;
    }
    document.querySelector("#ap-files ul").innerHTML = item.files.map((f) => {
      const fmt = f.fmt.toUpperCase(), rate = ["mp3", "m4a", "opus"].includes(f.fmt) && f.abr ? f.abr + " kbps" : "";
      return `<li><div class="vf-name"><b>${esc(fmt)}</b><span class="cut-note">${esc([rate, size(f.size_bytes)].filter(Boolean).join(" · "))}</span></div>
        <a class="action-btn" href="${esc(f.url)}" download aria-label="${esc(t("vp.download") + " " + fmt)}">↓ ${t("vp.download")}</a>
        ${f.can_delete ? `<button type="button" class="action-btn danger" data-ap-del="${f.id}" aria-label="${esc(t("common.delete") + " " + fmt)}">${t("common.delete")}</button>` : ""}</li>`;
    }).join("");
  }

  async function load() {
    const r = await fetch("/api/audio/item?video_path=" + encodeURIComponent(path)).then((res) => (res.ok ? res.json() : null)).catch(() => null);
    if (!r) { document.querySelector("#ap-files p").textContent = t("error.videos"); return; }
    item = r;
    document.body.classList.toggle("vp-derived", !!r.extracted);
    paintItem();
  }

  window.VFAudioPage = {
    init(videoPath) {
      path = videoPath;
      layout();
      $("ap-files").addEventListener("click", async (e) => {
        const b = e.target.closest("[data-ap-del]");
        if (!b || !confirm(t("va.confirm"))) return;
        await fetch("/api/convert/" + b.dataset.apDel, { method: "DELETE" }).catch(() => null);
        load();
      });
      VFI18N.onChange(() => { paintFacts(); paintItem(); });
      load();
    },
    tech(value) { tech = value; paintFacts(); },
    details,
  };
})();
