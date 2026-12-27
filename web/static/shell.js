/* VidFind — common base of the screens: theme, side menu and top bar.
   Loaded as the first element of <body>: the menu already exists when the page script runs.
   data-page="login" applies only the theme; inside a frame (?embed=1) too. Depends on i18n.js. */
(function () {
  const THEMES = ["auto", "grafite", "lago", "ameixa", "claro", "estudio", "contraste", "sepia", "papel"];
  const OLD = { nocturne: "grafite", onedark: "grafite", ocean: "lago", palenight: "ameixa" };
  const page = document.currentScript.dataset.page || "";
  const embed = new URLSearchParams(location.search).get("embed") === "1";
  const root = document.documentElement;
  const t = (k, v) => VFI18N.t(k, v);
  const known = (id) => (THEMES.includes(id) ? id : OLD[id] || null);
  const saved = known(localStorage.getItem("vf-theme"));
  // read before any page saves the default language from config.json
  const hadLang = VFI18N.hasSaved();
  let fromAccount = false;
  // "auto" is the choice; data-theme always gets a real theme (claro or grafite, like the system)
  const light = matchMedia("(prefers-color-scheme: light)");
  const resolve = (id) => (id === "auto" ? (light.matches ? "claro" : "grafite") : id);
  let choice = "grafite";

  function setTheme(id, remember) {
    id = known(id) || "grafite";
    choice = id;
    root.setAttribute("data-theme", resolve(id));
    if (remember) localStorage.setItem("vf-theme", id);
    syncQuick();
  }
  function syncQuick() {
    const set = (name, value) => document.querySelectorAll(`#vf-quick input[name="${name}"]`)
      .forEach((i) => { i.checked = i.value === value; });
    set("vf-theme", choice);
    set("vf-lang", VFI18N.lang);
  }
  setTheme(saved || "grafite", !!saved);
  window.VFTheme = { list: THEMES, set: setTheme };
  light.addEventListener("change", () => { if (choice === "auto") setTheme("auto"); });

  // config.json: name, own logo, default theme and language (the person's choice takes precedence)
  function config(apply) {
    fetch("/api/config").then((r) => r.json()).then((cfg) => {
      if (!saved && !fromAccount && cfg.theme) setTheme(cfg.theme);
      if (cfg.lang && !VFI18N.hasSaved()) VFI18N.setLang(cfg.lang);
      apply(cfg);
    }).catch(() => {});
  }
  // Quick settings: a gear that opens a panel (not a "menu": it has choice controls)
  const GEAR = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3h.1a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8v.1a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z"/></svg>';
  // the sample uses its own data-theme: the colors come from theme.css, nothing repeated here
  const swatch = (id) => `<span class="vf-sw" aria-hidden="true">${(id === "auto" ? ["claro", "grafite"] : [id])
    .map((th) => `<span data-theme="${th}"><i></i></span>`).join("")}</span>`;
  const option = (name, value, html, attrs) =>
    `<label${attrs || ""}><input type="radio" name="${name}" value="${value}">${html}</label>`;
  const savePref = (prefs) => fetch("/api/me/prefs", {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(prefs),
  });
  const touched = {};

  function quickSettings(signedIn) {
    const box = document.createElement("div");
    box.className = "vf-quick-wrap";
    box.innerHTML = `
      <button type="button" class="btn" id="vf-quick-btn" aria-expanded="false" aria-controls="vf-quick"
              data-i18n-title="quick.title" data-i18n-aria="quick.title">${GEAR}</button>
      <div id="vf-quick" role="dialog" aria-labelledby="vf-quick-title" hidden>
        <h2 id="vf-quick-title" data-i18n="quick.title"></h2>
        ${signedIn ? `<fieldset class="vf-themes"><legend data-i18n="cfg.theme"></legend>${THEMES.map((id) =>
          option("vf-theme", id, `${swatch(id)}<span data-i18n="theme.${id}"></span>`)).join("")}</fieldset>` : ""}
        <fieldset class="vf-langs"><legend data-i18n="cfg.language"></legend>${VFI18N.langs.map((l) =>
          option("vf-lang", l.id, `<span>${l.label}</span>`, ` lang="${l.id}"`)).join("")}</fieldset>
        ${signedIn ? `<label class="vf-toggle" hidden><input type="checkbox" id="vf-quick-assistant"><span data-i18n="quick.assistant"></span></label>` : ""}
      </div>`;
    const btn = box.querySelector("#vf-quick-btn");
    const panel = box.querySelector("#vf-quick");
    function open(on) {
      panel.hidden = !on;
      btn.setAttribute("aria-expanded", String(on));
      document.body.classList.toggle("vf-quick-open", on);
      if (on) (panel.querySelector("input:checked") || panel.querySelector("input")).focus();
    }
    btn.addEventListener("click", () => open(panel.hidden));
    document.addEventListener("click", (e) => { if (!panel.hidden && !box.contains(e.target)) open(false); });
    box.addEventListener("focusout", (e) => { if (e.relatedTarget && !box.contains(e.relatedTarget)) open(false); });
    box.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || panel.hidden) return;
      e.preventDefault(); e.stopPropagation();
      open(false); btn.focus();
    });
    panel.addEventListener("change", (e) => {
      const { name, value } = e.target;
      if (name === "vf-theme") setTheme(value, true);
      else if (name === "vf-lang") VFI18N.setLang(value);
      else {
        const on = e.target.checked;
        window.VFAssistant.setEnabled(on);
        savePref({ assistant: on }).then((r) => { if (!r.ok) throw r; })
          .catch(() => window.VFAssistant.setEnabled(!on));
        return;
      }
      const key = name.slice(3);
      touched[key] = true;
      if (signedIn) savePref({ [key]: value }).catch(() => {});
    });
    // the assistant bubble notifies when it is turned on or off (also from Profile)
    document.addEventListener("vf:assistant", (e) => {
      const input = box.querySelector("#vf-quick-assistant");
      if (!input) return;
      input.closest("label").hidden = false;
      input.checked = e.detail;
    });
    return box;
  }

  if (embed) return;
  if (page === "login") {
    // no account yet: only the language (the account theme applies after signing in)
    document.addEventListener("DOMContentLoaded", () => {
      const slot = document.getElementById("vf-quick-slot");
      slot.append(quickSettings(false));
      VFI18N.applyStatic(slot);
      syncQuick();
      VFI18N.onChange(() => { VFI18N.applyStatic(slot); syncQuick(); });
    });
    return config(() => {});
  }

  const q = new URLSearchParams(location.search);
  const here = location.pathname;
  const ofItem = here === "/image" ? "imagens" : /\.(wav|flac|mp3|m4a|aac|ogg|opus)$/i.test(q.get("path") || "") ? "audios" : "videos";
  const current = here === "/video" || here === "/image" ? ofItem : here === "/" ? q.get("tab") || "inicio" : here === "/create" ? "criar" : "";
  const tab = (id, key) =>
    `<a class="nav-item${current === id ? " active" : ""}" data-tab="${id}" href="/?tab=${id}"><span class="nav-label" data-i18n="${key}"></span></a>`;
  const link = (href, key) =>
    `<a class="vf-link${here === href ? " active" : ""}"${here === href ? ' aria-current="page"' : ""} href="${href}" data-i18n="${key}"></a>`;
  const sub = (group, key) => `<a class="nav-sub-item" data-group="${group}" href="/?tab=criar&group=${group}" data-i18n="${key}"></a>`;

  const key = (label, k) => `<div><span data-i18n="${label}"></span><kbd>${k}</kbd></div>`;
  const keys = `<div class="vf-keys">${key("shortcuts.search", "/")}${key("shortcuts.switchTab", "1–8")}${key("shortcuts.closePlayer", "Esc")}</div>`;

  const side = document.createElement("aside");
  side.id = "vf-side";
  side.innerHTML = `
    <a class="vf-logo" href="/" id="vf-logo">Vid<b>Find</b></a>
    <nav id="nav-list" data-i18n-aria="shell.nav">
      ${tab("inicio", "nav.home")}${tab("geral", "nav.search")}
      <hr>
      ${tab("todos", "nav.all.items")}${tab("videos", "nav.videos")}${tab("audios", "nav.audios")}${tab("imagens", "nav.images")}
      <hr>
      ${tab("assistente", "nav.assistant")}
      <hr>
      ${tab("criar", "nav.create")}
      <div class="nav-sub${current === "criar" || current === "receitas" ? "" : " hidden"}" id="nav-sub-create">
        ${sub("projects", "cr.videos")}${sub("images", "cr.images")}${sub("elements", "cr.elements")}
        <a class="nav-item nav-sub-item${current === "receitas" ? " active" : ""}" data-tab="receitas" href="/?tab=receitas"><span class="nav-label" data-i18n="nav.recipes"></span></a>
      </div>
      ${link("/convert", "nav.convert")}
      ${link("/upload", "nav.add")}
      <hr>
      <a class="vf-link" href="/admin#collections" data-i18n="coll.title"></a>
      ${link("/queue", "nav.queue")}${link("/admin", "nav.admin")}${link("/profile", "nav.profile")}
    </nav>${page === "index" ? keys : ""}`;

  const top = document.createElement("header");
  top.id = "vf-top";
  top.innerHTML = `
    <button type="button" class="btn" id="vf-menu" aria-controls="vf-side" aria-expanded="false" data-i18n="shell.menu"></button>
    <span id="vf-page-tools"></span>
    <form id="vf-search" role="search" action="/" method="get">
      <input type="hidden" name="tab" value="geral">
      <input type="search" class="input" id="vf-q" name="q" autocomplete="off" data-i18n-ph="top.searchPh" data-i18n-aria="top.search">
    </form>
    <div class="vf-right">
      <a id="user-pill" class="badge" href="/profile" data-i18n-title="admin.myProfile" hidden></a>
      <button type="button" class="btn" id="logout-btn" data-i18n="nav.logout"></button>
    </div>`;

  const skip = document.createElement("a");
  skip.className = "vf-skip";
  skip.href = "#vf-main";
  skip.setAttribute("data-i18n", "shell.skip");
  document.body.prepend(skip, side, top);
  document.body.classList.add("vf-shell");

  const menu = top.querySelector("#vf-menu");
  function showMenu(on) {
    document.body.classList.toggle("vf-open", on);
    menu.setAttribute("aria-expanded", String(on));
    if (on) (side.querySelector(".active") || side.querySelector("a")).focus();
  }
  menu.addEventListener("click", () => showMenu(!document.body.classList.contains("vf-open")));
  side.addEventListener("click", (e) => { if (e.target.closest("a")) showMenu(false); });
  document.addEventListener("click", (e) => {
    if (document.body.classList.contains("vf-open") && !side.contains(e.target) && e.target !== menu) showMenu(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && document.body.classList.contains("vf-open")) { showMenu(false); menu.focus(); }
  });

  // theme and language are stored in the account (valid on any device); localStorage is only this browser's copy
  setTheme(choice);
  top.querySelector("#user-pill").before(quickSettings(true));
  top.querySelector("#logout-btn").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    location.href = "/login";
  });

  // "/" goes to search (on the main screen the page itself handles it, because of the Library)
  if (page !== "index") document.addEventListener("keydown", (e) => {
    if (e.key !== "/" || e.ctrlKey || e.metaKey || e.target.closest("input, textarea, select, dialog, [contenteditable]")) return;
    e.preventDefault();
    top.querySelector("#vf-q").focus();
  });

  // "Admin" only for administrators; Queue and Creative area according to what the admin allowed
  const item = (href) => side.querySelector(`a[href="${href}"]`);
  item("/admin").hidden = true;
  function applyAccess() {
    if (!me || !me.access) return;
    item("/admin").hidden = me.role !== "admin";
    item("/queue").hidden = !me.access.queue;
    if (me.access.create) return;
    // Recipes lives inside Create: without the Creative area, it moves up to the main menu
    const sub = side.querySelector("#nav-sub-create");
    const recipes = sub.querySelector('[data-tab="receitas"]');
    if (recipes) { recipes.classList.remove("nav-sub-item"); sub.before(recipes); }
    side.querySelector('#nav-list > [data-tab="criar"]').hidden = true;
    sub.querySelectorAll("[data-group]").forEach((a) => { a.hidden = true; });
  }

  let me = null;
  function render() {
    VFI18N.applyStatic(skip.parentNode);
    const pill = top.querySelector("#user-pill");
    pill.hidden = !me;
    if (me) pill.textContent = `${me.name} · ${t("role." + me.role)}`;
  }
  VFI18N.onChange(() => { render(); syncQuick(); });
  render();
  syncQuick();
  fetch("/api/me/prefs").then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (!d) return;
    const { theme, lang } = d.prefs;
    const upload = {};      // account without a choice yet: takes the one that was already in this browser
    if (!touched.theme) {
      if (theme) { fromAccount = true; setTheme(theme, true); }
      else if (saved) upload.theme = saved;
    }
    if (!touched.lang) {
      if (lang) VFI18N.setLang(lang);
      else if (hadLang) upload.lang = VFI18N.lang;
    }
    if (Object.keys(upload).length) savePref(upload).catch(() => {});
  }).catch(() => {});
  document.addEventListener("DOMContentLoaded", () => {
    const main = document.querySelector("main, .container, [role=main]");
    if (main) {
      main.id = main.id || "vf-main";
      if (main.tagName !== "MAIN") main.setAttribute("role", "main");
      skip.href = "#" + main.id;
    }
    render();
  });
  fetch("/api/auth/me").then((r) => r.json()).then((d) => { me = d.user || null; render(); applyAccess(); }).catch(() => {});
  config((cfg) => {
    const logo = side.querySelector("#vf-logo");
    // a non-default name or own logo in config.json replace the text logo
    if (cfg.title && cfg.title !== "VidFind") { logo.textContent = cfg.title; document.title = cfg.title; }
    if (cfg.logo_url) {
      const img = new Image();
      img.alt = cfg.title || "VidFind";
      img.onload = () => logo.replaceChildren(img);
      img.src = cfg.logo_url;
    }
  });
})();
