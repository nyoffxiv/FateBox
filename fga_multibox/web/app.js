"use strict";
/* FGA Multibox: interface. Sem bibliotecas; tudo montado com textContent (nada de innerHTML com dados). */
(function () {
  const TOKEN = (document.querySelector('meta[name="token"]') || {}).content || "";
  const $ = (id) => document.getElementById(id);
  let lastLog = 0, offline = false, busy = [], current = null, settingsLoaded = false;
  const tiles = new Map(), feedIds = new Set();

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "on") for (const [ev, fn] of Object.entries(v)) el.addEventListener(ev, fn);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return el;
  }

  async function api(route, body) {
    try {
      const r = await fetch("/api/" + route, {
        method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN }, body: JSON.stringify(body || {}),
      });
      return await r.json();
    } catch (e) { return { ok: false, error: "Não consegui falar com o programa." }; }
  }
  async function getJson(url) {
    const r = await fetch(url, { headers: { "X-Token": TOKEN } });
    return r.json();
  }

  /* ---------- avisos flutuantes ---------- */
  function toast(kind, title, text) {
    const t = h("div", { class: "toast " + (kind || "info") }, h("b", {}, title), text ? h("span", {}, text) : null);
    $("toasts").append(t);
    setTimeout(() => t.remove(), kind === "error" ? 9000 : 5000);
  }
  async function act(route, body, btn, okMsg) {
    if (btn) btn.classList.add("loading");
    const r = await api(route, body);
    if (btn) btn.classList.remove("loading");
    if (!r.ok) toast("error", "Não deu certo", r.error || "Tente de novo.");
    else if (okMsg) toast("ok", okMsg);
    poll();
    return r;
  }

  /* ---------- janelas (modais) ---------- */
  function modal(title, body, actions, wide) {
    const root = $("modal-root");
    const close = () => { root.replaceChildren(); document.removeEventListener("keydown", onKey); };
    const onKey = (e) => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", onKey);
    const m = h("div", { class: "modal" + (wide ? " wide" : "") }, h("h2", {}, title), body,
      h("div", { class: "modal-actions" }, actions(close)));
    const bd = h("div", { class: "backdrop", on: { mousedown: (e) => { if (e.target === bd) close(); } } }, m);
    root.replaceChildren(bd);
    return close;
  }
  function confirmBox(title, text, okLabel, onOk, danger) {
    modal(title, h("p", {}, text), (close) => [
      h("button", { class: "btn", on: { click: close } }, "Cancelar"),
      h("button", { class: "btn " + (danger ? "danger" : "primary"), on: { click: () => { close(); onOk(); } } }, okLabel),
    ]);
  }

  /* ---------- navegação e tema ---------- */
  function showPage(name) {
    document.querySelectorAll(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + name));
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === name));
    if ((name === "config" || name === "avisos") && !settingsLoaded) loadSettings();
    try { sessionStorage.setItem("page", name); } catch (e) {}
  }
  document.querySelectorAll(".nav-item").forEach((b) => b.addEventListener("click", () => showPage(b.dataset.page)));
  function applyTheme(t) { document.documentElement.dataset.theme = t === "light" ? "light" : "dark"; }
  $("btn-theme").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    applyTheme(next); api("theme", { theme: next });
  });
  $("btn-exit").addEventListener("click", () => {
    const running = current && current.vigia.on;
    confirmBox("Sair do programa?", running
      ? "O vigia está ligado e vai parar. As janelas do jogo continuam abertas, mas ninguém mais cuidará delas."
      : "As janelas do jogo continuam abertas.", "Sair", async () => { await api("shutdown"); showOffline(); }, running);
  });
  function showOffline() { offline = true; $("offline").classList.remove("hidden"); }

  /* ---------- painel: destaque ---------- */
  const ICONS = {
    ok: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    warn: '<path d="M12 8v5M12 17h.01"/><path d="M10.3 3.9L2.6 17.5A2 2 0 0 0 4.3 20.5h15.4a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
    bad: '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5h.01"/>',
    idle: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  };
  function setIcon(el, kind) { el.innerHTML = '<svg viewBox="0 0 24 24">' + (ICONS[kind] || ICONS.idle) + "</svg>"; } // ícones fixos do próprio programa

  function summarize(s) {
    const rows = s.instances, n = rows.length;
    const count = (t) => rows.filter((r) => r.tone === t).length;
    const bad = count("bad"), warn = count("warn"), ok = count("ok");
    if (s.busy.includes("open_all")) return ["warn", "Abrindo as janelas…", "Espere sem mexer. Uma por uma, leva uns 2 minutos."];
    if (!s.ld.ok) return ["bad", "LDPlayer não encontrado", s.ld.error || "Abra “Configurações” e informe a pasta do LDPlayer."];
    if (s.vigia.on) {
      if (bad) return ["bad", bad === 1 ? "Uma janela precisa de você" : bad + " janelas precisam de você", "Abra a janela marcada em vermelho e veja o que houve. Depois clique em “Voltar a vigiar”."];
      if (warn) return ["warn", "Cuidando de uma janela…", "O programa está consertando ou conferindo. Pode esperar."];
      return ["ok", "Tudo certo, vigiando", ok + (ok === 1 ? " janela funcionando." : " janelas funcionando.") + " Pode deixar rodando."];
    }
    const open = rows.filter((r) => r.open).length;
    if (!n) return ["idle", "Nada aberto ainda", "Clique em “Abrir tudo” para começar."];
    if (!open) return ["idle", "Tudo fechado", "Clique em “Abrir tudo” para começar."];
    return ["idle", open + (open === 1 ? " janela aberta" : " janelas abertas"), "Quando todas estiverem jogando, ligue o “Vigia automático”."];
  }
  function renderHero(s) {
    const [tone, title, text] = summarize(s);
    const hero = $("hero");
    if (!hero.firstChild) {
      hero.append(h("div", { class: "hero-icon", id: "hero-icon" }), h("div", { class: "hero-text" }, h("h1", { id: "hero-title" }), h("p", { id: "hero-text" })), h("div", { class: "hero-stats", id: "hero-stats" }));
    }
    hero.className = "hero " + tone;
    if (hero.dataset.icon !== tone) { setIcon($("hero-icon"), tone); hero.dataset.icon = tone; }
    $("hero-title").textContent = title;
    $("hero-text").textContent = text;
    const st = $("hero-stats");
    const chips = [];
    if (s.vigia.on) chips.push(["ok", "Vigia ligado"]);
    if (s.vigia.on && s.vigia.only_warn) chips.push(["warn", "Só avisando"]);
    if (!s.vigia.on) chips.push(["idle", "Vigia desligado"]);
    st.replaceChildren(...chips.map(([k, t]) => h("span", { class: "chip " + k }, t)));
  }

  /* ---------- painel: janelas ---------- */
  function fmtUp(sec) {
    if (sec === null || sec === undefined) return "";
    const m = Math.floor(sec / 60);
    return m < 60 ? m + " min" : Math.floor(m / 60) + " h " + (m % 60) + " min";
  }
  function makeTile(r) {
    const refs = {};
    refs.dot = h("span", { class: "dot" });
    refs.name = h("strong");
    refs.idx = h("span", { class: "t-idx" });
    refs.chip = h("span", { class: "chip" });
    refs.detail = h("div", { class: "t-detail" });
    refs.meta = h("div", { class: "t-meta" });
    refs.actions = h("div", { class: "t-actions" },
      h("button", { class: "btn small", on: { click: () => openShot(r.index, refs.name.textContent) } }, "Ver tela"),
      refs.fix = h("button", { class: "btn small", on: { click: () => act("reset", { index: r.index }, null, "Voltando a vigiar.") } }, "Voltar a vigiar"),
      refs.test = h("button", { class: "btn small ghost", on: { click: () => confirmBox("Testar a recuperação?", "Vai fechar e reabrir o Fate nesta janela, como se ela tivesse travado.", "Testar", () => act("test_recovery", { index: r.index }, null, "Teste iniciado.")) } }, "Testar recuperação"),
      refs.freeze = h("button", { class: "btn small ghost", on: { click: () => act("demo_freeze", { index: r.index }, null, "Tela congelada de mentira.") } }, "Congelar (demo)"));
    refs.el = h("div", { class: "tile" }, h("div", { class: "tile-top" }, refs.dot, refs.name, refs.idx), refs.chip, refs.detail, refs.meta, refs.actions);
    return refs;
  }
  function renderTiles(s) {
    const grid = $("grid"), seen = new Set();
    for (const r of s.instances) {
      seen.add(r.index);
      let t = tiles.get(r.index);
      if (!t) { t = makeTile(r); tiles.set(r.index, t); }
      t.el.className = "tile " + r.tone;
      t.name.textContent = r.name || "Instância " + r.index;
      t.idx.textContent = "#" + r.index;
      t.chip.className = "chip " + r.tone;
      t.chip.textContent = r.label === "OK" ? "Funcionando" : r.label;
      t.detail.textContent = r.detail || "";
      t.detail.classList.toggle("hidden", !r.detail);
      const bits = [];
      if (r.uptime_s !== null && r.uptime_s !== undefined) bits.push("funcionando há " + fmtUp(r.uptime_s));
      if (r.restarts) bits.push(r.restarts + (r.restarts === 1 ? " conserto" : " consertos"));
      t.meta.textContent = bits.join(" · ");
      t.fix.classList.toggle("hidden", !(s.vigia.on && r.tone === "bad"));
      t.test.classList.toggle("hidden", !s.vigia.on);
      t.freeze.classList.toggle("hidden", !(s.demo && s.can_freeze && s.vigia.on));
      if (t.el.parentNode !== grid) grid.append(t.el);
    }
    for (const [i, t] of tiles) if (!seen.has(i)) { t.el.remove(); tiles.delete(i); }
    // mantém a ordem pelo número
    [...s.instances].sort((a, b) => a.index - b.index).forEach((r) => grid.append(tiles.get(r.index).el));
    $("grid-empty").classList.toggle("hidden", s.instances.length > 0);
    $("inst-count").textContent = s.instances.length ? s.instances.length + " no total" : "";
  }

  /* ---------- painel: atividade ---------- */
  function renderFeed(entries) {
    const feed = $("feed");
    const stick = feed.scrollTop + feed.clientHeight >= feed.scrollHeight - 30;
    for (const e of entries) {
      if (feedIds.has(e.id)) continue;
      feedIds.add(e.id); lastLog = Math.max(lastLog, e.id);
      feed.append(h("div", { class: "feed-line " + (e.tone || "") }, h("span", { class: "t" }, e.t), h("span", { class: "m" }, e.msg)));
    }
    while (feed.children.length > 300) feed.firstChild.remove();
    if (stick) feed.scrollTop = feed.scrollHeight;
  }

  /* ---------- painel: controles ---------- */
  function renderControls(s) {
    const sw = $("sw-vigia"), warn = $("sw-warn");
    if (document.activeElement !== sw) sw.checked = s.vigia.on;
    warn.checked = s.vigia.only_warn;
    $("vigia-title").textContent = s.vigia.on ? "Ligado, vigiando" : "Desligado";
    $("vigia-sub").textContent = s.vigia.on ? "Se uma janela travar, o programa conserta sozinho." : "Ligue depois de começar a missão em cada janela.";
    const opening = s.busy.includes("open_all");
    const anyBusy = s.busy.length > 0;
    for (const id of ["btn-open", "btn-close", "btn-arrange", "btn-refresh", "btn-clones", "btn-apply"]) $(id).disabled = anyBusy;
    $("btn-open").classList.toggle("loading", opening);
    $("btn-open").textContent = opening ? "Abrindo…" : "Abrir tudo";

    const row = $("tap-row"), key = String(s.taps.fga_play);
    if (row.dataset.k !== key) {
      row.dataset.k = key;
      row.replaceChildren(
        h("span", { class: "chip " + (s.taps.fga_play ? "ok" : "warn") }, s.taps.fga_play ? "Botão do FGA marcado" : "Botão do FGA não marcado"),
        h("button", { class: "btn small", on: { click: openCalibrate } }, s.taps.fga_play ? "Marcar de novo" : "Marcar agora"));
    }
  }
  function renderMemory(m) {
    const card = $("mem-card");
    if (!m) { $("mem-pct").textContent = "—"; $("mem-detail").textContent = "indisponível"; return; }
    card.className = "mem-card " + (m.level === "ok" ? "" : m.level === "warn" ? "warn" : "bad");
    $("mem-pct").textContent = Math.round(m.percent) + "%";
    $("mem-bar").style.width = Math.min(100, m.percent) + "%";
    $("mem-detail").textContent = m.used_gb + " de " + m.total_gb + " GB em uso" + (m.level === "ok" ? "" : m.level === "warn" ? " · alta" : " · no limite");
  }

  async function poll() {
    let s;
    try { s = await getJson("/api/state?since=" + lastLog); } catch (e) { if (!offline) setTimeout(() => { if (!offline) showOffline(); }, 0); return; }
    if (!s || !s.ok) return;
    $("offline").classList.add("hidden"); offline = false;
    current = s; busy = s.busy;
    applyTheme(s.theme);
    $("demo-banner").classList.toggle("hidden", !s.demo);
    renderHero(s); renderUpdate(s); renderNavInstances(s); renderTiles(s); renderControls(s); renderMemory(s.memory); renderFeed(s.log);
    for (const t of s.toasts) toast(t.kind, t.title, t.text);
  }
  let timer = null;
  function loop() { poll().finally(() => { timer = setTimeout(loop, 1000); }); }

  /* ---------- botões do painel ---------- */
  $("btn-open").addEventListener("click", (e) => act("open_all", {}, e.currentTarget));
  $("btn-close").addEventListener("click", () => confirmBox("Fechar todas as janelas?", current && current.vigia.on ? "O vigia está ligado: ele será desligado antes." : "Os jogos abertos serão fechados.", "Fechar tudo", () => act("close_all")));
  $("btn-arrange").addEventListener("click", (e) => act("arrange", {}, e.currentTarget));
  $("btn-refresh").addEventListener("click", (e) => act("refresh", {}, e.currentTarget, "Lista atualizada."));
  $("sw-vigia").addEventListener("change", async (e) => {
    const on = e.target.checked, r = await api("vigia", { on });
    if (!r.ok) { e.target.checked = !on; toast("error", "Não deu certo", r.error); }
    poll();
  });
  $("sw-warn").addEventListener("change", (e) => act("only_warn", { value: e.target.checked }));
  $("btn-apply").addEventListener("click", () => confirmBox("Aplicar a configuração leve?", "Muda tela, núcleos, memória e FPS de cada instância. As janelas precisam estar fechadas.", "Aplicar", () => act("apply_light", {}, null, "Configuração aplicada.")));

  $("btn-clones").addEventListener("click", () => {
    const master = h("input", { type: "number", min: "0", value: "0" }), count = h("input", { type: "number", min: "1", max: "20", value: "4" });
    modal("Criar clones", h("div", {}, h("p", {}, "Copia uma instância já pronta (a “mestre”) para criar as outras."),
      h("div", { class: "field" }, h("label", {}, "Número da instância mestre"), master),
      h("div", { class: "field" }, h("label", {}, "Quantos clones"), count)), (close) => [
      h("button", { class: "btn", on: { click: close } }, "Cancelar"),
      h("button", { class: "btn primary", on: { click: () => { close(); act("clones", { master: Number(master.value), count: Number(count.value) }, null, "Criando clones…"); } } }, "Criar")]);
  });

  $("btn-diag").addEventListener("click", () => {
    const first = current && current.instances[0] ? current.instances[0].index : 0;
    const sel = h("select", {}, ...(current ? current.instances : []).map((r) => h("option", { value: r.index }, (r.name || "Instância") + " (#" + r.index + ")")));
    if (!sel.options.length) sel.append(h("option", { value: first }, "Instância " + first));
    const out = h("ul", { class: "diag" });
    const run = async (btn) => {
      btn.classList.add("loading"); out.replaceChildren(h("li", { class: "info" }, h("span", { class: "ic" }, "…"), "Conferindo…"));
      const r = await api("diagnose", { index: Number(sel.value) });
      btn.classList.remove("loading");
      if (!r.ok) { out.replaceChildren(h("li", { class: "bad" }, h("span", { class: "ic" }, "!"), r.error)); return; }
      out.replaceChildren(...r.lines.map((l) => {
        const t = /^OK\b/.test(l) ? "ok" : /^ERRO\b/.test(l) ? "bad" : "info";
        l = l.replace(/^(OK|ERRO|INFO)\s+/, "");
        return h("li", { class: t }, h("span", { class: "ic" }, t === "ok" ? "✓" : t === "bad" ? "!" : "i"), l);
      }));
    };
    modal("Diagnóstico", h("div", {}, h("p", {}, "Confere se o programa consegue falar com a instância escolhida."), h("div", { class: "field" }, sel), out), (close) => [
      h("button", { class: "btn", on: { click: close } }, "Fechar"),
      h("button", { class: "btn primary", on: { click: (e) => run(e.currentTarget) } }, "Conferir agora")]);
  });

  /* ---------- ver tela / marcar botão ---------- */
  async function openShot(index, name) {
    const r = await api("screenshot", { index });
    if (!r.ok) return toast("error", "Não deu certo", r.error);
    modal("Tela de " + name, h("div", { class: "stage" }, h("img", { src: "data:image/png;base64," + r.png, alt: "Tela da instância" })), (close) => [h("button", { class: "btn", on: { click: close } }, "Fechar")], true);
  }
  function openCalibrate() {
    const list = (current ? current.instances : []).filter((r) => r.open || r.tone !== "idle");
    const sel = h("select", {}, ...(list.length ? list : (current ? current.instances : [])).map((r) => h("option", { value: r.index }, (r.name || "Instância") + " (#" + r.index + ")")));
    if (!sel.options.length) return toast("warn", "Nenhuma instância", "Abra uma janela do jogo primeiro.");
    const holder = h("div", {}), hint = h("p", { class: "hint" }, "Deixe o botão de play do FGA aparecendo na janela, depois clique em “Capturar tela”.");
    let point = null, saveBtn, testBtn;
    const capture = async (btn) => {
      btn.classList.add("loading");
      const r = await api("screenshot", { index: Number(sel.value) });
      btn.classList.remove("loading");
      if (!r.ok) return toast("error", "Não deu certo", r.error);
      const img = h("img", { src: "data:image/png;base64," + r.png, alt: "Tela da instância" });
      const marker = h("div", { class: "marker hidden" });
      const stage = h("div", { class: "stage" }, img, marker);
      const put = (x, y) => { point = [x, y]; marker.style.left = x * 100 + "%"; marker.style.top = y * 100 + "%"; marker.classList.remove("hidden"); saveBtn.disabled = false; };
      stage.addEventListener("click", (ev) => { const b = img.getBoundingClientRect(); put(Math.min(1, Math.max(0, (ev.clientX - b.left) / b.width)), Math.min(1, Math.max(0, (ev.clientY - b.top) / b.height))); });
      if (r.taps && r.taps.fga_play) img.addEventListener("load", () => put(r.taps.fga_play[0], r.taps.fga_play[1]), { once: true });
      holder.replaceChildren(stage); hint.textContent = "Clique em cima do botão de play do FGA, depois em “Salvar ponto”.";
    };
    saveBtn = h("button", { class: "btn primary", disabled: true, on: { click: async () => { if (!point) return; const r = await act("tap", { which: "fga_play", x: point[0], y: point[1] }, null, "Botão marcado."); if (r.ok) testBtn.disabled = false; } } }, "Salvar ponto");
    testBtn = h("button", { class: "btn", disabled: !(current && current.taps.fga_play), on: { click: () => act("test_tap", { index: Number(sel.value), which: "fga_play" }, null, "Toque enviado. O botão reagiu?") } }, "Testar toque");
    modal("Marcar o botão do FGA", h("div", {}, h("div", { class: "field" }, h("label", {}, "Instância"), sel), hint, holder), (close) => [
      h("button", { class: "btn", on: { click: close } }, "Fechar"),
      h("button", { class: "btn", on: { click: (e) => capture(e.currentTarget) } }, "Capturar tela"), testBtn, saveBtn], true);
  }

  /* ---------- configurações e avisos (montados a partir das especificações) ---------- */
  let specs = [], values = {}, inputs = {};
  function field(spec) {
    const v = values[spec.key];
    let el;
    if (spec.kind === "bool") {
      el = h("span", { class: "switch" }, h("input", { type: "checkbox", ...(v ? { checked: true } : {}) }), h("i"));
      el.get = () => el.firstChild.checked;
    } else if (spec.kind === "choice") {
      el = h("select", {}, ...spec.options.map((o) => h("option", { value: o, ...(o === v ? { selected: true } : {}) }, o)));
      el.get = () => el.value;
    } else {
      el = h("input", { type: spec.secret ? "password" : spec.kind === "int" ? "number" : "text", value: v === null || v === undefined ? "" : String(v), autocomplete: "off", spellcheck: "false" });
      el.get = () => el.value;
    }
    inputs[spec.key] = el;
    const lab = h("div", { class: "lab" }, h("b", {}, spec.label), spec.help ? h("small", {}, spec.help) : null);
    return h(spec.kind === "bool" ? "label" : "div", { class: "set-row" }, lab, el);
  }
  function renderSettings() {
    inputs = {};
    const groups = new Map();
    for (const s of specs) { if (!groups.has(s.group)) groups.set(s.group, []); groups.get(s.group).push(s); }
    const cfg = h("div", {}), nt = h("div", {});
    for (const [g, list] of groups) {
      const card = h("div", { class: "card set-group" }, h("h2", {}, g), ...list.map(field));
      (g === "Avisos" ? nt : cfg).append(card);
    }
    $("settings-root").replaceChildren(cfg);
    $("notify-root").replaceChildren(nt);
  }
  async function loadSettings() {
    const r = await getJson("/api/settings");
    if (!r.ok) return;
    specs = r.specs; values = r.values; settingsLoaded = true; renderSettings();
  }
  async function saveGroup(isNotify, btn) {
    const out = {};
    for (const s of specs) if ((s.group === "Avisos") === isNotify && inputs[s.key]) out[s.key] = inputs[s.key].get();
    const r = await act("settings", { values: out }, btn, "Salvo.");
    if (r.ok) loadSettings();
    return r;
  }
  $("btn-save").addEventListener("click", (e) => saveGroup(false, e.currentTarget));
  $("btn-save-notify").addEventListener("click", (e) => saveGroup(true, e.currentTarget));
  $("btn-test-notify").addEventListener("click", async (e) => {
    const s = await saveGroup(true, null);
    if (!s || !s.ok) return;
    const r = await act("notify_test", {}, e.currentTarget);
    if (r.ok) for (const x of r.results) toast(x.ok ? "ok" : "error", x.channel + (x.ok ? ": enviado" : ": falhou"), x.ok ? "" : "Confira os dados.");
  });


  /* ---------- ir até a quest ---------- */
  let catalog = null, instKey = "";
  function fillSelect(sel, items, value) {
    sel.replaceChildren(...items.map((i) => h("option", { value: i.id }, i.name)));
    if (items.some((i) => i.id === value)) sel.value = value;
  }
  function navTree() {
    const sec = catalog.sections.find((x) => x.id === $("nav-section").value) || catalog.sections[0];
    fillSelect($("nav-world"), sec.worlds, $("nav-world").value);
    const w = sec.worlds.find((x) => x.id === $("nav-world").value) || sec.worlds[0];
    fillSelect($("nav-quest"), w.quests.map((q) => ({ id: q.id, name: q.name + (q.sub ? " (" + q.sub + ")" : "") })), $("nav-quest").value);
  }
  async function loadCatalog() {
    const r = await api("quests");
    if (!r.ok) return;
    catalog = r;
    fillSelect($("nav-section"), r.sections, r.choice.section);
    navTree();
    $("nav-world").value = r.choice.world; navTree(); $("nav-quest").value = r.choice.quest;
  }
  function renderNavInstances(s) {
    const key = s.instances.map((r) => r.index + ":" + (r.open || r.tone !== "idle")).join(",");
    if (key === instKey) return;
    instKey = key;
    const keep = $("nav-inst").value;
    $("nav-inst").replaceChildren(h("option", { value: "all" }, "Todas as abertas"), ...s.instances.map((r) => h("option", { value: r.index }, (r.name || "Instância") + " (#" + r.index + ")")));
    if (keep) $("nav-inst").value = keep;
  }
  $("nav-section").addEventListener("change", navTree);
  $("nav-world").addEventListener("change", navTree);
  $("btn-nav-go").addEventListener("click", (e) => {
    if (!catalog) return;
    const q = $("nav-quest").selectedOptions[0].textContent, inst = $("nav-inst").value;
    confirmBox("Ir até a quest?", "Vai tocar na tela de " + (inst === "all" ? "todas as janelas abertas" : "uma janela") + " até “" + q + "”. As janelas precisam estar paradas na tela inicial do jogo, e o vigia desligado.", "Ir", () =>
      act("nav_go", { index: inst, section: $("nav-section").value, world: $("nav-world").value, quest: $("nav-quest").value }, e.currentTarget, "A caminho da quest…"));
  });
  $("btn-nav-adjust").addEventListener("click", async () => {
    await loadCatalog();
    const list = (current ? current.instances : []).filter((r) => r.open || r.tone !== "idle");
    if (!list.length) return toast("warn", "Nenhuma janela aberta", "Abra o jogo e deixe na tela que quer ajustar.");
    const instSel = h("select", {}, ...list.map((r) => h("option", { value: r.index }, (r.name || "Instância") + " (#" + r.index + ")")));
    const ptSel = h("select", {}, ...catalog.points.map((p) => h("option", { value: p.id }, p.label + (p.custom ? " ✎" : ""))));
    const where = h("p", { class: "hint" });
    const holder = h("div", {});
    let img = null, stage = null, markers = new Map(), sel = null;
    const byId = () => catalog.points.find((p) => p.id === ptSel.value);
    const drawMarkers = () => {
      if (!stage) return;
      markers.forEach((m) => m.remove()); markers.clear();
      for (const p of catalog.points) {
        const m = h("div", { class: "marker" + (p.id === ptSel.value ? "" : " dim") });
        m.style.left = (p.id === ptSel.value && sel ? sel[0] : p.x) * 100 + "%"; m.style.top = (p.id === ptSel.value && sel ? sel[1] : p.y) * 100 + "%";
        stage.append(m); markers.set(p.id, m);
      }
    };
    const refresh = () => { sel = null; where.textContent = "Tela onde ele fica: " + byId().where + ". Clique na imagem para mover."; drawMarkers(); };
    ptSel.addEventListener("change", refresh);
    const capture = async (btn) => {
      btn.classList.add("loading");
      const r = await api("screenshot", { index: Number(instSel.value) });
      btn.classList.remove("loading");
      if (!r.ok) return toast("error", "Não deu certo", r.error);
      img = h("img", { src: "data:image/png;base64," + r.png, alt: "Tela" });
      stage = h("div", { class: "stage" }, img);
      stage.addEventListener("click", (ev) => { const b = img.getBoundingClientRect(); sel = [Math.min(1, Math.max(0, (ev.clientX - b.left) / b.width)), Math.min(1, Math.max(0, (ev.clientY - b.top) / b.height))]; drawMarkers(); });
      holder.replaceChildren(stage); refresh();
    };
    const reload = async () => { await loadCatalog(); const v = ptSel.value; ptSel.replaceChildren(...catalog.points.map((p) => h("option", { value: p.id }, p.label + (p.custom ? " ✎" : "")))); ptSel.value = v; refresh(); };
    modal("Ajustar pontos do caminho", h("div", {},
      h("p", {}, "Deixe o jogo na tela do ponto, capture, escolha o ponto e clique na imagem onde ele deve tocar."),
      h("div", { class: "field" }, h("label", {}, "Janela"), instSel), h("div", { class: "field" }, h("label", {}, "Ponto"), ptSel), where, holder), (close) => [
      h("button", { class: "btn", on: { click: close } }, "Fechar"),
      h("button", { class: "btn", on: { click: (e) => capture(e.currentTarget) } }, "Capturar tela"),
      h("button", { class: "btn", on: { click: async () => { await act("nav_test_point", { index: Number(instSel.value), id: ptSel.value }, null, "Toque enviado."); } } }, "Testar toque"),
      h("button", { class: "btn ghost", on: { click: async () => { await act("nav_point_reset", { id: ptSel.value }); await reload(); } } }, "Restaurar padrão"),
      h("button", { class: "btn primary", on: { click: async () => { if (!sel) return toast("warn", "Clique na imagem", "Escolha onde o ponto fica."); const r = await act("nav_point", { id: ptSel.value, x: sel[0], y: sel[1] }, null, "Ponto salvo."); if (r.ok) await reload(); } } }, "Salvar ponto")], true);
  });


  /* ---------- atualização ---------- */
  let dismissed = "";
  function renderUpdate(s) {
    $("ver-text").textContent = "Versão " + s.version;
    const u = s.update, show = u.available && dismissed !== u.version;
    $("update-banner").classList.toggle("hidden", !show);
    if (!show) return;
    $("upd-title").textContent = "Versão " + u.version + " disponível";
    $("upd-notes").textContent = (u.notes || "").split("\n").find((l) => l.trim()) || "Há uma atualização do programa.";
    $("btn-update-now").disabled = s.busy.length > 0 || s.vigia.on;
    $("btn-update-now").title = s.vigia.on ? "Desligue o vigia antes de atualizar." : "";
  }
  $("btn-update-later").addEventListener("click", () => { dismissed = current ? current.update.version : ""; $("update-banner").classList.add("hidden"); });
  $("btn-check-update").addEventListener("click", (e) => act("check_update", {}, e.currentTarget));
  $("btn-update-now").addEventListener("click", () => confirmBox("Atualizar agora?", "O programa vai baixar a versão nova e reabrir sozinho. O Windows pode pedir permissão de novo: clique em “Sim”. As janelas do jogo continuam abertas.", "Atualizar", async () => {
    const r = await api("apply_update");
    if (!r.ok) toast("error", "Não deu certo", r.error); else toast("info", "Atualizando…", "Baixando a versão nova.");
  }));

  $("btn-report").addEventListener("click", async (e) => {
    const r = await act("report", {}, e.currentTarget);
    if (r.ok) toast("ok", "Relatório gerado", r.revealed ? "A pasta abriu com o arquivo selecionado. Mande esse arquivo." : r.path);
  });

  /* ---------- início ---------- */
  try { const p = sessionStorage.getItem("page"); if (p && document.getElementById("page-" + p)) showPage(p); } catch (e) {}
  loadCatalog();
  loop();
})();
