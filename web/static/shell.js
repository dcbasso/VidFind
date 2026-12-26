/* VidFind — base comum das telas: tema, menu lateral e barra superior.
   Carregado como primeiro elemento do <body>: o menu já existe quando o script da página roda.
   data-page="login" aplica só o tema; dentro de um quadro (?embed=1) também. Depende de i18n.js. */
(function () {
  const THEMES = ["auto", "grafite", "lago", "ameixa", "claro", "estudio", "contraste", "sepia", "papel"];
  const OLD = { nocturne: "grafite", onedark: "grafite", ocean: "lago", palenight: "ameixa" };
  const page = document.currentScript.dataset.page || "";
  const embed = new URLSearchParams(location.search).get("embed") === "1";
  const root = document.documentElement;
  const t = (k, v) => VFI18N.t(k, v);
  const known = (id) => (THEMES.includes(id) ? id : OLD[id] || null);
  const saved = known(localStorage.getItem("vf-theme"));
  // lido antes de qualquer página gravar o idioma padrão do config.json
  const hadLang = VFI18N.hasSaved();
  let fromAccount = false;
  // "auto" é a escolha; em data-theme vai sempre um tema de verdade (claro ou grafite, como o sistema)
  const light = matchMedia("(prefers-color-scheme: light)");
  const resolve = (id) => (id === "auto" ? (light.matches ? "claro" : "grafite") : id);
  let choice = "grafite";

  function setTheme(id, remember) {
    id = known(id) || "grafite";
    choice = id;
    root.setAttribute("data-theme", resolve(id));
    if (remember) localStorage.setItem("vf-theme", id);
    const sel = document.getElementById("vf-theme-sel");
    if (sel) sel.value = id;
  }
  setTheme(saved || "grafite", !!saved);
  window.VFTheme = { list: THEMES, set: setTheme };
  light.addEventListener("change", () => { if (choice === "auto") setTheme("auto"); });

  // config.json: nome, logo próprio, tema e idioma padrão (a escolha da pessoa vale mais)
  function config(apply) {
    fetch("/api/config").then((r) => r.json()).then((cfg) => {
      if (!saved && !fromAccount && cfg.theme) setTheme(cfg.theme);
      if (cfg.lang && !VFI18N.hasSaved()) VFI18N.setLang(cfg.lang);
      apply(cfg);
    }).catch(() => {});
  }
  if (embed) return;
  if (page === "login") return config(() => {});

  const q = new URLSearchParams(location.search);
  const here = location.pathname;
  const current = here === "/video" ? "videos" : here === "/" ? q.get("tab") || "inicio" : here === "/create" ? "criar" : "";
  const tab = (id, key) =>
    `<a class="nav-item${current === id ? " active" : ""}" data-tab="${id}" href="/?tab=${id}"><span class="nav-label" data-i18n="${key}"></span></a>`;
  const link = (href, key) =>
    `<a class="vf-link${here === href ? " active" : ""}"${here === href ? ' aria-current="page"' : ""} href="${href}" data-i18n="${key}"></a>`;
  const sub = (group, key) => `<a class="nav-sub-item" data-group="${group}" href="/?tab=criar&group=${group}" data-i18n="${key}"></a>`;

  const key = (label, k) => `<div><span data-i18n="${label}"></span><kbd>${k}</kbd></div>`;
  const keys = `<div class="vf-keys">${key("shortcuts.search", "/")}${key("shortcuts.switchTab", "1–6")}${key("shortcuts.closePlayer", "Esc")}</div>`;

  const side = document.createElement("aside");
  side.id = "vf-side";
  side.innerHTML = `
    <a class="vf-logo" href="/" id="vf-logo">Vid<b>Find</b></a>
    <nav id="nav-list" data-i18n-aria="shell.nav">
      ${tab("inicio", "nav.home")}${tab("geral", "nav.search")}${tab("videos", "nav.videos")}
      <hr>
      ${tab("assistente", "nav.assistant")}
      <hr>
      ${tab("criar", "nav.create")}
      <div class="nav-sub${current === "criar" || current === "receitas" ? "" : " hidden"}" id="nav-sub-create">
        ${sub("projects", "cr.videos")}${sub("images", "cr.images")}${sub("elements", "cr.elements")}
        <a class="nav-item nav-sub-item${current === "receitas" ? " active" : ""}" data-tab="receitas" href="/?tab=receitas"><span class="nav-label" data-i18n="nav.recipes"></span></a>
      </div>
      ${link("/upload", "nav.add")}
      <hr>
      <a class="vf-link" href="/admin#collections" data-i18n="coll.title"></a>
      ${link("/admin", "nav.admin")}${link("/profile", "nav.profile")}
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
      <select id="vf-theme-sel" class="select" data-i18n-aria="cfg.theme">${THEMES.map((id) => `<option value="${id}" data-i18n="theme.${id}"></option>`).join("")}</select>
      <select id="ui-lang" class="select" data-i18n-aria="cfg.language"></select>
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

  // tema e idioma ficam na conta (valem em qualquer aparelho); o localStorage é só a cópia deste navegador
  const touched = {};
  const savePref = (prefs) => fetch("/api/me/prefs", {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(prefs),
  }).catch(() => {});
  function choose(key, value) {
    touched[key] = true;
    savePref({ [key]: value });
  }

  setTheme(choice);
  top.querySelector("#vf-theme-sel").addEventListener("change", (e) => { setTheme(e.target.value, true); choose("theme", choice); });
  top.querySelector("#ui-lang").addEventListener("change", (e) => choose("lang", e.target.value));
  top.querySelector("#logout-btn").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    location.href = "/login";
  });

  // "/" leva à busca (na tela principal quem cuida é a própria página, por causa do Acervo)
  if (page !== "index") document.addEventListener("keydown", (e) => {
    if (e.key !== "/" || e.ctrlKey || e.metaKey || e.target.closest("input, textarea, select, dialog, [contenteditable]")) return;
    e.preventDefault();
    top.querySelector("#vf-q").focus();
  });

  let me = null;
  function render() {
    VFI18N.applyStatic(skip.parentNode);
    const pill = top.querySelector("#user-pill");
    pill.hidden = !me;
    if (me) pill.textContent = `${me.name} · ${t("role." + me.role)}`;
  }
  VFI18N.switcher(top.querySelector("#ui-lang"));
  VFI18N.onChange(render);
  render();
  fetch("/api/me/prefs").then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (!d) return;
    const { theme, lang } = d.prefs;
    const upload = {};      // conta ainda sem escolha: leva a que já estava neste navegador
    if (!touched.theme) {
      if (theme) { fromAccount = true; setTheme(theme, true); }
      else if (saved) upload.theme = saved;
    }
    if (!touched.lang) {
      if (lang) { VFI18N.setLang(lang); top.querySelector("#ui-lang").value = lang; }
      else if (hadLang) upload.lang = VFI18N.lang;
    }
    if (Object.keys(upload).length) savePref(upload);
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
  fetch("/api/auth/me").then((r) => r.json()).then((d) => { me = d.user || null; render(); }).catch(() => {});
  config((cfg) => {
    const logo = side.querySelector("#vf-logo");
    // nome diferente do padrão ou logo próprio em config.json substituem o logo em texto
    if (cfg.title && cfg.title !== "VidFind") { logo.textContent = cfg.title; document.title = cfg.title; }
    if (cfg.logo_url) {
      const img = new Image();
      img.alt = cfg.title || "VidFind";
      img.onload = () => logo.replaceChildren(img);
      img.src = cfg.logo_url;
    }
  });
})();
