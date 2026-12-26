/* VidFind — Adicionar > Pasta de rede (arquivos copiados por Samba para a pasta de entrada).
   Depende de i18n.js, collections.js, conversion.js e jobs.js. */
(function () {
  const t = (k, v) => VFI18N.t(k, v);
  const esc = (s) => String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
  function fmtBytes(b) {
    if (!b) return "0 B";
    const u = ["B","KB","MB","GB","TB"];
    let i = 0; while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return `${b.toFixed(i >= 2 ? 2 : 0)} ${u[i]}`;
  }
  function say(text, bad) {
    const el = document.getElementById("msg-box");
    el.textContent = text;
    el.className = "alert " + (bad ? "alert-err" : "alert-ok");
  }
  const fill = () => VFColl.fill(document.getElementById("inbox-folder"), { empty: "inbox.keepSub" });

        document.getElementById("inbox-interval").addEventListener("input", (e) => {
      document.getElementById("inbox-interval-val").textContent = e.target.value + "s";
    });
    async function loadInbox() {
      const data = await fetch("/api/inbox").then(r => r.json());
      document.getElementById("inbox-path-label").textContent = t("inbox.path", { path: data.inbox_path });
      const list = document.getElementById("inbox-list");
      if (!data.files || !data.files.length) {
        list.innerHTML = `<div class="muted">${t("inbox.none", { dir: "<code>" + esc(data.inbox_subdir) + "</code>" })}</div>`;
        return;
      }
      list.innerHTML = `<table class="table">
        <thead><tr><th></th><th>${t("inbox.file")}</th><th>${t("inbox.sub")}</th><th>${t("inbox.size")}</th><th>${t("common.status")}</th></tr></thead>
        <tbody>${data.files.map(f => `
          <tr>
            <td><input type="checkbox" class="inbox-cb" value="${esc(f.rel_path)}" ${f.status === "ready" ? "" : "disabled"}></td>
            <td>${esc(f.name)}</td>
            <td class="muted">${esc(f.subfolder || "—")}</td>
            <td>${fmtBytes(f.size)}</td>
            <td><span class="badge ${f.status === "ready" ? "badge-completed" : "badge-paused"}">${t(f.status === "ready" ? "inbox.ready" : "inbox.copying")}</span></td>
          </tr>`).join("")}
        </tbody></table>`;
    }

    let inboxConv = null;
    async function importInboxSelected() {
      if (!inboxConv) return;
      const files = [...document.querySelectorAll(".inbox-cb:checked")].map(el => el.value);
      if (!files.length) { say(t("inbox.pick"), true); return; }
      const primary_lang = document.getElementById("inbox-primary-lang").value;
      const extra_langs = [...document.querySelectorAll("#inbox-extra-langs input:checked")].map(el => el.value).filter(l => l !== primary_lang);

      const r = await fetch("/api/inbox/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          files,
          folder: document.getElementById("inbox-folder").value,
          primary_lang,
          extra_langs,
          profile_ids: inboxConv.selected(),
          timebox_interval: parseInt(document.getElementById("inbox-interval").value, 10),
          priority: parseInt(document.getElementById("inbox-priority").value, 10),
          generate_subtitles: document.getElementById("inbox-subs").checked,
          generate_scenes: document.getElementById("inbox-scenes").checked,
        }),
      });
      const data = await r.json();
      if (!r.ok) { say(t("inbox.error", { error: data.error || "" }), true); return; }
      say(t("inbox.done", { n: data.jobs.length }), false);
      VFJobs.message(document.getElementById("msg-box"), t("inbox.done", { n: data.jobs.length }) + " " + data.jobs.map(j => "#" + j.id).join(" "));
      loadInbox();
    }

  async function picker() {
    const box = document.getElementById("inbox-conv");
    const chosen = inboxConv && inboxConv.selected();
    inboxConv = await VFConv.picker(box, chosen ? { selected: chosen } : {});
  }
  document.getElementById("inbox-rescan").addEventListener("click", loadInbox);
  document.getElementById("inbox-import-btn").addEventListener("click", importInboxSelected);

  window.VFAddFolder = {
    async show() { await VFColl.load(); fill(); loadInbox(); if (!inboxConv) picker(); },
    async relabel() { fill(); loadInbox(); if (inboxConv) picker(); },
  };
})();
