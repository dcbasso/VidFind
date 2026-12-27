/* VidFind — áudios que o Conversor tirou de vídeos: um item por vídeo, faixa e trecho, com os formatos dentro.
   Usado na aba Áudios do vídeo e no menu Áudios. Depende de i18n.js. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const size = (n) => (n == null ? "" : n < 1048576 ? Math.round(n / 1024) + " KB" : (n / 1048576).toLocaleString(VFI18N.locale(), { maximumFractionDigits: 1 }) + " MB");
  const clock = (s) => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");
  const url = (f, download) => `/api/convert/${f.id}/file${download ? "?download=1" : ""}`;

  function langName(code) {
    if (!code || code === "und") return "";
    try { return new Intl.DisplayNames([VFI18N.locale()], { type: "language" }).of(code) || code; } catch (e) { return code; }
  }

  function title(g) {
    const clip = g.start || g.end != null ? t("va.clip", { a: clock(g.start || 0), b: g.end != null ? clock(g.end) : "…" }) : t("va.full");
    return [t("va.track", { n: g.track }), langName(g.language), clip].filter(Boolean).join(" · ");
  }

  function card(g, source) {
    const play = g.files.find((f) => f.playable);
    const name = `${g.video_name} — ${title(g)}`;
    return `<li class="va-item">
      <b>${esc(source ? name : title(g))}</b>
      ${source ? `<span class="va-note">${t("va.from")} <a href="/video?path=${encodeURIComponent(g.video_path)}">${esc(g.video_name)}</a></span>` : ""}
      ${play ? `<audio controls preload="metadata" src="${url(play)}" aria-label="${esc(name)}"></audio>` : `<span class="va-note">${t("va.noPlay")}</span>`}
      <ul>${g.files.map((f) => {
        const fmt = String(f.spec.fmt).toUpperCase();
        const rate = ["mp3", "m4a", "opus"].includes(f.spec.fmt) ? f.spec.abr + " kbps" : "";   // distingue dois MP3
        return `<li><span>${esc([fmt, rate, size(f.size_bytes)].filter(Boolean).join(" · "))}</span>
          <a class="btn btn-secondary" href="${url(f, true)}" download aria-label="${esc(t("vp.download") + " " + fmt + " — " + name)}">${t("vp.download")}</a>
          ${f.can_delete ? `<button type="button" class="btn btn-danger" data-va-del="${f.id}" aria-label="${esc(t("common.delete") + " " + fmt + " — " + name)}">${t("common.delete")}</button>` : ""}</li>`;
      }).join("")}</ul></li>`;
  }

  async function fetchItems(params) {
    const r = await fetch("/api/convert/extracted?" + new URLSearchParams(params)).then((res) => (res.ok ? res.json() : null)).catch(() => null);
    return r ? r.items : null;
  }

  const html = (items, source) => `<ul class="va-list">${items.map((g) => card(g, source)).join("")}</ul>`;

  // o botão de excluir funciona onde quer que a lista esteja; `reload` redesenha
  function bind(box, reload) {
    box.addEventListener("click", async (e) => {
      const button = e.target.closest("[data-va-del]");
      if (!button || !confirm(t("va.confirm"))) return;
      await fetch("/api/convert/" + button.dataset.vaDel, { method: "DELETE" }).catch(() => null);
      reload();
    });
  }

  window.VFExtracted = { fetch: fetchItems, html, bind };
})();
