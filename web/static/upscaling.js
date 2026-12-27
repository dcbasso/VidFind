/* Upscaling: fields of the Cuts tab (/video) and engine management in /admin. */
(function () {
  const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  async function api(method, body) {
    const r = await fetch("/api/upscaling", { method: method || "GET", headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || String(r.status));
    return d;
  }
  const name = (id) => t("up.e." + id);
  const when = (id) => t("up.e." + id + ".when");
  const size = (h) => ({ 1080: "FHD (1080p)", 1440: "2K (1440p)", 2160: "4K (2160p)", 4320: "8K (4320p)" })[h] || h + "p";
  function state(e) {
    if (e.status === "ready") return t(e.runs_on === "nvidia" ? "up.st.readyGpu" : "up.st.readyCpu");
    const s = t("up.st." + e.status, { n: e.min_vram });
    return e.status !== "coming_soon" && !e.implemented ? `${s} · ${t("up.st.coming_soon")}` : s;
  }

  /* Fields inside `box`. `value()` = null when not upscaling. `onChange` receives true/false. */
  async function fields(box, onChange) {
    let data;
    try { data = await api(); } catch (e) { return { value: () => null, set() {}, redraw() {} }; }
    let cur = { height: 0, content: "real", engine: "auto", sharpen: false };
    const opt = (v, label, sel, off) => `<option value="${v}" ${String(v) === String(sel) ? "selected" : ""} ${off ? "disabled" : ""}>${esc(label)}</option>`;
    const slow = (id) => id !== "lanczos" && (data.engines.find((e) => e.id === id) || {}).runs_on === "cpu";
    function redraw() {
      const fits = data.engines.filter((e) => e.content.includes(cur.content));
      if (!fits.some((e) => e.id === cur.engine && e.status === "ready")) cur.engine = "auto";
      const picked = cur.engine === "auto" ? data.auto[cur.content] : cur.engine;
      box.innerHTML = `<div class="cut-row">
          <label><span>${t("up.size")}</span><select data-up="height">${opt(0, t("up.none"), cur.height)}${data.heights.map((h) => opt(h, size(h), cur.height)).join("")}</select></label>
          ${cur.height ? `<label><span>${t("up.content")}</span><select data-up="content">${["real", "drawing"].map((c) => opt(c, t("up.c." + c), cur.content)).join("")}</select></label>
          <label><span>${t("up.engine")}</span><select data-up="engine">${opt("auto", t("up.auto", { name: name(data.auto[cur.content]) }), cur.engine)}
            ${fits.map((e) => opt(e.id, e.status === "ready" ? name(e.id) : `${name(e.id)} (${state(e)})`, cur.engine, e.status !== "ready")).join("")}</select></label>
          <label><input type="checkbox" data-up="sharpen" ${cur.sharpen ? "checked" : ""}><span>${t("up.sharpen")}</span></label>` : ""}
        </div>
        ${cur.height ? `<div class="cut-note">${esc(when(picked))}</div>${cur.height === 4320 ? `<div class="cut-note">${esc(t("up.eightK"))}</div>` : ""}${slow(picked) ? `<div class="cut-note">${esc(t("up.slowCpu"))}</div>` : ""}
        <details class="cut-note"><summary>${t("up.which")}</summary>${data.engines.map((e) =>
          `<p><b>${esc(name(e.id))}</b> · ${esc(state(e))}<br>${esc(when(e.id))}</p>`).join("")}
          ${data.engines.some((e) => ["not_installed", "needs_gpu"].includes(e.status)) ? `<p>${esc(t("up.askAdmin"))}</p>` : ""}</details>` : ""}`;
      if (onChange) onChange(!!cur.height);
    }
    box.addEventListener("change", (e) => {
      const k = e.target.dataset.up;
      if (!k) return;
      cur[k] = k === "sharpen" ? e.target.checked : k === "height" ? Number(e.target.value) : e.target.value;
      redraw();
    });
    redraw();
    return {
      value: () => (cur.height ? { ...cur } : null),
      set(op) { cur = op ? { ...cur, height: op.height, engine: op.engine, sharpen: op.sharpen } : { ...cur, height: 0 }; redraw(); },
      redraw,
    };
  }

  /* Admin: state of each engine, global default and what is turned on. */
  async function manager(box) {
    let data, msg = "";
    // how to leave the "disabled" state: the command to run on the server
    const flags = { rtx_vsr: " --rtx-vsr", seedvr2: " --seedvr2" };
    function help(status, prefix) {
      const off = data.engines.filter((e) => e.status === status);
      if (!off.length) return "";
      const extra = off.map((e) => flags[e.id] || "").join("");
      return `<p class="muted">${esc(t("up.how." + status))}<br><code>${esc(prefix + "scripts/install.sh --upscaling" + extra)}</code></p>`;
    }
    function render() {
      const hw = data.hardware;
      const card = !hw.tested ? t("up.hw.untested") : hw.nvidia ? t("up.hw.gpu", { name: hw.name, n: hw.vram_gb }) : t("up.hw.none");
      box.innerHTML = `<div class="section-title">${t("up.title")}</div><p class="muted">${esc(card)}</p>
        <div class="field"><label for="up-default">${t("up.default")}</label><select class="select" id="up-default">
          <option value="auto">${esc(t("up.autoBest"))}</option>
          ${data.engines.map((e) => `<option value="${e.id}" ${data.default === e.id ? "selected" : ""} ${e.status !== "ready" && data.default !== e.id ? "disabled" : ""}>${esc(name(e.id))}</option>`).join("")}</select>
          <p class="muted">${esc(t("up.autoNow", { real: name(data.auto.real), drawing: name(data.auto.drawing) }))}</p></div>
        ${data.engines.map((e) => `<label class="up-item"><input type="checkbox" value="${e.id}" ${e.status === "disabled_admin" ? "" : "checked"} ${e.id === "lanczos" ? "disabled" : ""}>
          <span><b>${esc(name(e.id))}</b> <em class="up-state${e.status === "ready" ? " on" : ""}">${esc(state(e))}</em><small>${esc(when(e.id))}</small></span></label>`).join("")}
        ${help("not_installed", "")}
        ${help("needs_gpu", "sudo scripts/install-nvidia.sh && ")}
        <p class="muted" role="status">${esc(msg)}</p>`;
    }
    async function save(body) {
      try { data = await api("PATCH", body); msg = t("set.saved"); }
      catch (e) { msg = t(e.message === "engine_unavailable" ? "up.unavailable" : "set.error"); }
      render();
    }
    box.addEventListener("change", (ev) => {
      if (ev.target.id === "up-default") return save({ default: ev.target.value });
      const off = [...box.querySelectorAll(".up-item input:not(:checked)")].map((x) => x.value);
      save({ disabled: off });
    });
    try { data = await api(); render(); } catch (e) { box.textContent = t("set.error"); }
  }

  const css = document.createElement("style");
  css.textContent = `
    .up-item { display: flex; flex-direction: row; gap: 8px; align-items: flex-start; padding: 8px 0; border-bottom: 1px solid var(--color-neutral-800); text-transform: none; letter-spacing: normal; }
    .up-item input { accent-color: var(--color-accent); margin-top: 3px; }
    .up-item small { display: block; color: var(--color-neutral-400); font-size: 12px; }
    .up-state { font-size: 12px; font-style: normal; color: var(--color-neutral-400); }
    .up-state.on { color: var(--color-accent); }`;
  document.head.appendChild(css);
  window.VFUp = { fields, manager, size };
})();
