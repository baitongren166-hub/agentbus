// agentbus 主界面。数据来自本地服务 /api/events（SSE）；应用窗口和 Claude 右侧浏览器是同一个页面、同一份数据。
(() => {
  const { U, icon, robot, esc, avatar, brandMark, STATE, LEVEL, BILLING, money, mins, clock, costText, resetText } = AB;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];

  // 悬浮窗管“现在”，主窗口管“细看和设置”：左栏里没有和悬浮窗重复的页
  const NAV = [["log", "记录", "clock"], ["base", "基地", "base"], ["report", "消耗", "spend"], ["focus", "专注", "capsule"], ["memory", "记忆", "skills"], ["settings", "设置", "settings"]];
  const PAGES = [...NAV, ["desk"], ["rota"], ["office"], ["hero"], ["feishu"]];
  const UNDER = { desk: "log", rota: "base", office: "base", hero: "base", feishu: "settings" };
  const CAT_IC = { coord: "🧭", writing: "✍️", editing: "📝", lang: "🌐", visual: "🎨", av: "🎬", computer: "🖱️", research: "🔎",
    assets: "🧺", dev: "💻", office: "📊", ops: "📣", edu: "🎓", ideation: "💡" };
  const SEATS = [[20, 62], [50, 62], [80, 62], [20, 97.5], [50, 97.5], [80, 97.5]]; // 办公室 6 个工位（x%, 底边 y%）
  const MAX_SEATS = SEATS.length;

  let S = null, CAT = null, es = null, dragging = null;
  let route = { page: "log", id: null }, painted = {};
  const prevState = new Map();
  const ui = { q: "", qAgent: "", openRun: null, batch: null, openCat: null };
  let questsCache = { t: 0, key: "", list: [] };
  const catName = Object.create(null);

  // ---------- 数据 ----------
  // 页面藏起来 20 秒（比如右侧浏览器收起）就换到空页面 sleep.html，省掉立绘和动画图层的内存；再显示时它会跳回来。
  // 应用里的主窗口关掉就直接销毁了（见 app/src-tauri/src/main.rs），用不到这个
  let sleepT = null;
  const sleepSoon = () => { clearTimeout(sleepT); sleepT = setTimeout(() => { es && es.close(); location.replace("/sleep.html" + (location.hash || "#log")); }, 20000); };
  document.addEventListener("visibilitychange", () => (document.hidden ? sleepSoon() : clearTimeout(sleepT)));
  if (document.hidden) sleepSoon(); // 应用启动 / 重新加载时主窗口本来就藏着：不会再收到“藏起来”的事件
  function connect() {
    es && es.close();
    es = new EventSource("/api/events");
    es.onmessage = e => { $("#live").classList.remove("down"); onState(JSON.parse(e.data)); };
    es.onerror = () => $("#live").classList.add("down");
  }
  const api = async (path, body) => {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const j = await r.json().catch(() => ({}));
    if (!r.ok) toast(j.error || "没成功，再试一次", "close");
    return r.ok ? j : null;
  };
  async function quests(force) {
    const key = S ? S.project : "";
    if (force || key !== questsCache.key || Date.now() - questsCache.t > 8000) questsCache = { t: Date.now(), key, list: (await api("/api/quests")) || [] };
    return questsCache.list;
  }
  const A = id => (S.agents.find(a => a.id === id) || { id, name: (S.names || {})[id] || id, color: "#999", jobs: {}, acts: [], state: "off" });
  const office = () => S.agents.filter(a => a.place === "office");
  // 基地显示哪间办公室：主人点选的；没选（自动）就是正在干活的那间，没人干活就是主位那间
  ui.baseOffice = (() => { try { return localStorage.getItem("baseOffice") || null; } catch { return null; } })();
  const baseOffice = () => {
    const L = (S && S.offices) || [];
    return (ui.baseOffice && L.find(o => o.id === ui.baseOffice)) || L.find(o => o.active) || L.find(o => o.id === S.lead) || L[0] || null;
  };
  const seatsOf = o => o?.lineup ? o.lineup.office.map(A) : office();                     // 工位上的：这间办公室的战备
  const loungeOf = o => o ? S.agents.filter(a => (a.installed || a.direct || a.open_via?.length) && a.billing !== "manual" && a.id !== o.agent && a.id !== "claude" && !o.lineup.office.includes(a.id)) : lounge();
  const lounge = () => S.agents.filter(a => a.place === "lounge" && (a.installed || a.direct || a.open_via?.length));
  const recruits = () => S.agents.filter(a => !a.installed && !a.direct && !a.open_via?.length);

  function toast(text, ic = "check") {
    $$(".toast").forEach(t => t.remove());
    const t = document.createElement("div"); t.className = "toast"; t.innerHTML = icon(ic) + esc(text);
    document.body.appendChild(t); setTimeout(() => t.remove(), 2400);
  }  // 基地场景里谁戴「主位」的帽子：看的是哪间办公室，就是那间的主人（不是全局最近在统筹的那位）
  const viewLead = () => { const bo = baseOffice(); return bo ? bo.agent : S.lead; };
  const leadSeated = () => { const bo = baseOffice(); return !!(bo && A(bo.agent).installed); }; // 主位坐第一个工位
  const lineupMax = () => MAX_SEATS - (leadSeated() ? 1 : 0); // 战备能坐几个人


  function onState(s) {
    if (ui.lock && Date.now() < ui.lock.until) { const x = s.agents.find(a => a.id === ui.lock.id); if (x) x.jobs = { ...ui.lock.jobs }; }
    const first = !S, projChanged = S && S.project !== s.project;
    for (const a of s.agents) if (!STATE[a.state]) a.state = "off";
    S = s; ABFig.feed(s);
    applySkin(s.settings);
    I18N.sync(s.settings.lang); // 语言和服务端存的不一样就重新加载
    // 第一次打开：先自动装配（看本机有哪些 agent、各自适合干什么），再接新手引导
    if (first && !s.settings.setup_done) setTimeout(() => setupWizard(), 600);
    else if (first && !s.settings.tour_done) setTimeout(() => { if (tourI < 0) tourStart(); }, 900);
    const qn = $(`.nav[data-page="log"]`), b = qn.querySelector(".badge");
    if (s.running.length) (b || qn.appendChild(Object.assign(document.createElement("span"), { className: "badge" }))).textContent = s.running.length; else b && b.remove();
    $(`.nav[data-page="settings"]`).classList.toggle("dot", !!s.update?.available);
    if (first || projChanged) go(); else if (!dragging) paint();
    if (route.page === "chat" && s.chat_rev !== ui.chatRev) { ui.chatRev = s.chat_rev; loadChat(); }
  }

  // ---------- 路由 ----------
  function go() {
    const [p, id] = (location.hash || "#log").slice(1).split("/");
    const to = { quests: "log", team: "base" }[p] || p; // 旧链接
    route = { page: PAGES.some(x => x[0] === to) ? to : "log", id: id ? decodeURIComponent(id) : null };
    $$(".nav").forEach(n => { const on = n.dataset.page === (UNDER[route.page] || route.page); n.classList.toggle("on", on); on ? n.setAttribute("aria-current", "page") : n.removeAttribute("aria-current"); });
    document.body.dataset.page = route.page;
    painted = {};
    $("#page").innerHTML = "";
    $("#main").scrollTop = 0;
    if (S) paint();
  }
  window.addEventListener("hashchange", () => { ui.openCat = null; closePop(); go(); });
  for (const [id, label, ic] of NAV) { const n = $(`.nav[data-page="${id}"]`); n.innerHTML = icon(ic) + `<span>${label}</span>`; }

  let logView = null;
  function pLog() {
    shell('<div id="log"></div>');
    const root = $("#log");
    if (!root._log) root._log = logView = new ABMain.Log(root, S, route.id); else root._log.sync(S);
  }
  function workbench() {
    const k=route.page,sp={report:"spend"}[k]||k;
    shell(`<div class="dk-whole ${["focus","report"].includes(k)?"ac-whole":""}">${k==="memory"?'<div id="main-ask" class="ask-main"></div>':""}<div id="main-desk"></div>${k==="focus"?'<div id="focus-more"></div>':""}</div>`);
    const root=$("#main-desk");
    if(k==="memory")ABDesk.mount($("#main-ask"),S,"ask","",true);
    const fresh=!root.dataset.opened,add=k==="desk"&&route.id==="new";
    ABDesk.mount(root,S,sp,fresh&&!add?route.id||"":"",true);
    root.dataset.opened="1";
    if(k==="focus"&&!$("#focus-more")._fh)$("#focus-more")._fh=new ABMain.Focus($("#focus-more"));
    if(fresh&&add){let n=0;const t=setInterval(()=>{const b=root.querySelector('[data-dk="new"]');if(b){b.click();clearInterval(t);}else if(++n>40||!root.isConnected)clearInterval(t);},80);}
  }
  function paint() { Promise.resolve(({ log:pLog, base:pTeam, rota:pRota, desk:workbench, focus:workbench,memory:workbench, office: pOffice, hero: pHero, report: workbench, feishu: pFeishu, settings: pSettings })[route.page]()).then(() => tick()); }
  function part(key, el, html) { if (el && painted[key] !== html) { painted[key] = html; el.innerHTML = html; return true; } return false; }
  // 设置和它的子页共用一列导航：当前在哪、怎么去别的页，一直看得见
  const SET_TABS = [["hud", "悬浮窗"], ["general", "通用"], ["connect", "接入"], ["wallet", "供应商"], ["sched", "调度"], ["chat", "聊天室"], ["about", "关于"]];
  const SET_NAV = [["界面", ["hud", "general"]], ["协作", ["connect", "wallet", "sched", "chat", "feishu"]], ["其他", ["about"]]];
  const TEAM_NAV = [["base", "全部队员"], ["rota", "排班"], ["office", "办公室"]];
  function subNav() {
    const at = route.page;
    if (at !== "settings" && at !== "feishu") return "";
    const link = (href, t, on) => `<a href="#${href}" class="${on ? "on" : ""}" ${on ? 'aria-current="page"' : ""}>${t}</a>`, name = Object.fromEntries([...SET_TABS, ["feishu", "飞书"]]);
    return `<nav class="sidenav" aria-label="设置导航">${SET_NAV.map(([h, l]) => `<span>${h}</span>` + l.map(k => k === "feishu" ? link(k, name[k], at === k) : link("settings/" + k, name[k], at === "settings" && setTab() === k)).join("")).join("")}</nav>`;
  }
  const teamNav = () => `<nav class="seg team-nav" aria-label="队员">${TEAM_NAV.map(([k, t]) => `<a href="#${k}" class="${route.page === k ? "on" : ""}" ${route.page === k ? 'aria-current="page"' : ""}>${t}</a>`).join("")}</nav>`;
  // 设置看哪一组：地址里指定的优先（悬浮窗「手动配置」会直接跳到 #settings/connect），否则是上次看的
  function setTab() {
    const known = t => SET_TABS.some(x => x[0] === t);
    if (known(route.id)) { ui.setTab = route.id; try { localStorage.setItem("setTab", route.id); } catch {} }
    ui.setTab ??= (() => { try { const t = localStorage.getItem("setTab"); return known(t) ? t : "hud"; } catch { return "hud"; } })();
    return ui.setTab;
  }
  function shell(html) {
    if (painted.__shell) return;
    const nav = subNav();
    $("#page").innerHTML = nav ? `<div class="withnav">${nav}<div class="sub-main">${html}</div></div>` : html;
    painted.__shell = true;
    const on = $(".sidenav .on"); if (on) on.parentElement.scrollLeft = on.offsetLeft - 60;
  }

  // ---------- 小组件 ----------
  const ringAv = (a, size) => `<span class="ring ${a.state === "working" ? "working" : ""}">${avatar(a, size)}${AB.statusDots(a, "sdot")}</span>`;
  const agentStatus = a => a.observed_only ? AB.externalStatus(a) : a.client_label ? a.state === "working" ? `${STATE[a.state].t} · ${a.client_label}` : a.state === "queued" ? STATE[a.state].t : a.client_label : STATE[a.state].t;
  const statePill = a => `<span class="pill"><i class="dot" style="background:${STATE[a.state].c}"></i>${esc(agentStatus(a))}</span>`;
  const quotaPill = a => a.quota_text ? `<span class="pill ${a.billing === "deepseek" ? "gold" : a.billing === "codex" ? "hp" : ""}">${a.billing === "deepseek" ? icon("coin") : a.billing === "codex" ? icon("bolt") : ""}${esc(a.quota_text)}</span>` : "";
  const label = k => k.startsWith("cat:") ? (catName[k.slice(4)] || k.slice(4)) : k.slice(4);
  function skillPills(a, n = 3) {
    return Object.entries(a.jobs || {}).filter(([, v]) => v !== "avoid").sort((x, y) => (x[1] === "prefer" ? -1 : 1) - (y[1] === "prefer" ? -1 : 1)).slice(0, n)
      .map(([k, v]) => `<span class="pill ${v === "prefer" ? "accent" : ""}">${v === "prefer" ? icon("star") : ""}${esc(label(k))}${k.startsWith("cat:") ? "·整类" : ""}</span>`).join("");
  }
  const hpClass = left => left <= 15 ? "low" : left <= 40 ? "mid" : "";
  const pose = st => ({ working: 0, manual: 0, break: 1, queued: 1 }[st] ?? 2);

  // 一个人坐在工位/沙发上：角色层在后（会动），桌子/沙发层在前（不动）
  // 休息室里每人隔一阵换个沙发动作（同一时段同一个人动作不变，重绘不会乱跳）
  const sofaPose = a => (Math.floor(Date.now() / 14000) + [...a.id].reduce((n, c) => n + c.charCodeAt(0), 0)) % 5;
  function figureHTML(a, where) {
    const p = where === "sofa" ? (a.state === "break" ? 1 : 2) : pose(a.state);
    if (where === "sofa" && a.frames && a.frames.sofa) { // 沙发 5 个动作（扩展素材），休息室里轮着换
      const i = sofaPose(a);
      return `<div class="lz s5" data-sofa="${i}" style="background-image:url(${esc(a.frames.sofa)});background-size:500% 100%;background-position:${i * 25}% 0"></div>`;
    }
    if (where === "sofa" && a.lounge_art) { // 休息室专属躺姿：玩手机 / 睡觉
      const f = a.state === "break" || a.state === "manual" ? 0 : 1;
      return `<div class="lz f${f}" style="background-image:url(${esc(a.lounge_art)})">${a.api && a.generic ? brandMark(a, "bd-lz") : ""}${f ? `<span class="lz-z"><i>z</i><i>z</i><i>Z</i></span>` : `<span class="lz-glow"></span>`}</div>`;
    }
    if (a.char && S.art.desk) {
      const front = where === "sofa" ? S.art.sofa : p === 1 ? (S.art.desk_nomug || S.art.desk) : p === 2 ? (S.art.desk_sleep || S.art.desk) : (S.art.desk_work || S.art.desk);
      // API 队员：耳机圆牌上和电脑背面叠厂商图标（随角色一起动）
      const fit = (a.frames && a.frames.acts_fit) || {}; // 动作表里的人比工位那格小一圈，按角色放大、平移对齐
      const acts = where !== "sofa" && a.frames && a.frames.acts ? `<div class="act-l" style="background-image:url(${esc(a.frames.acts)});scale:${fit.scale || 1};translate:${((fit.dx || 0) / 5.12).toFixed(2)}% 0"></div>` : "";
      return `<div class="lay v2">${acts}<div class="ch p${p}" style="background-image:url(${esc(a.char)})">${a.api && a.generic ? brandMark(a, "bd-ch") : ""}</div>${front ? `<img class="fr" src="${esc(front)}" alt="" draggable="false">` : ""}${a.api && p === 0 && where !== "sofa" ? brandMark(a, "bd-lid") : ""}</div>`;
    }
    if (a.desk && where !== "sofa") return `<div class="lay old"><div class="ch p${p}" style="background-image:url(${esc(a.desk)})"></div></div>`;
    return `<div class="lay bare">${a.avatar ? `<img class="bust" src="${esc(a.avatar)}" alt="" draggable="false">` : robot(a.color)}</div>`;
  }

  // ---------- 基地 ----------
  function mateHTML(a) {
    const typing = a.state === "working" ? `<div class="typing" title="${esc((a.acts[0] && a.acts[0].plain) || a.task || "")}"><i></i><i></i><i></i></div>` : "";
    return `<div class="mate ${a.state}" data-drag="1" data-agent="${esc(a.id)}" title="${esc(a.name)} · ${esc(agentStatus(a))}${a.task ? "\n" + esc(a.task) : ""}">
      ${typing}${figureHTML(a, "desk")}
      ${a.state === "off" && !a.coordinating ? `<div class="zzz"><i>z</i><i>z</i><i>Z</i></div>` : ""}
      <div class="tag ${a.id === viewLead() ? "lead" : ""}"><b><i class="dot" style="background:${STATE[a.state].c}"></i>${esc(a.name)}${a.id === viewLead() ? `<em>主位</em>` : ""}</b>${a.quota_text ? `<small>${esc(a.quota_text)}</small>` : ""}</div></div>`;
  }
  const openBtns = (a, cls = "") => `${a.open && a.open.app ? `<button class="btn ${cls} primary" data-open="${esc(a.id)}" data-how="app">${icon("open")}打开桌面端</button>` : ""}${a.open && a.open.cli ? `<button class="btn ${cls}" data-open="${esc(a.id)}" data-how="cli">${icon("quests")}打开 CLI</button>` : ""}`;
  // 部署：桌面版 / 命令行版各一行，装没装、打开、安装（或从桌面版接上）、卸载。招募弹窗和队员页共用
  const canRecruit = a => !a.sealed && !!(a.install || a.get_url || (a.deploy && ((a.deploy.app && (a.deploy.app.have || a.deploy.app.url)) || (a.deploy.cli && a.deploy.cli.how))));
  function deployPanel(a) {
    const d = a.deploy; if (!d || (!d.app && !d.cli)) return "";
    const row = (part, t, x, btns) => `<div class="dp-r"><div class="dp-t"><b>${t}</b><span>${esc(x.name || "")}</span></div><span class="pill ${x.have ? "ok" : ""}">${x.have ? "已装" : "没装"}</span><div class="dp-b">${btns}</div></div>`;
    const app = d.app && row("app", "桌面版", d.app, d.app.have
      ? `<button class="btn sm" data-open="${esc(a.id)}" data-how="app">${icon("open")}打开</button>${d.app.can_remove ? `<button class="btn sm ghost" data-dp-rm="${esc(a.id)}" data-part="app">卸载</button>` : ""}`
      : d.app.url ? `<button class="btn sm primary" data-geturl="${esc(d.app.url)}">${icon("plus")}去官网下载</button>` : `<span class="small muted">官网自行下载</span>`);
    const c = d.cli, link = c && c.how === "link";
    const cli = c && row("cli", "命令行版", c, c.have
      ? `<button class="btn sm" data-open="${esc(a.id)}" data-how="cli">${icon("quests")}打开</button>${c.can_remove ? `<button class="btn sm ghost" data-dp-rm="${esc(a.id)}" data-part="cli">${link ? "断开" : "卸载"}</button>` : ""}`
      : c.how ? (c.needs ? `<span class="small warn">要先装${esc(c.needs.name)}</span>` : `<button class="btn sm primary" data-dp-cli="${esc(a.id)}">${icon("plus")}${link ? "从桌面版接上" : "一键安装"}</button>`)
      : `<span class="small muted">没有一键安装</span>`);
    return `<div class="dp"><div class="dp-h">部署</div>${app || ""}${cli || ""}${c && !c.have ? `<p class="small muted dp-n">派活、聊天室要用命令行版；装好或接上后会自动来休息室报到</p>` : ""}</div>`;
  }
  function pRota() {
    shell(`<div class="head"><div><h1>基地</h1></div>${teamNav()}
        <div class="act"><div class="offpick" id="offpick"></div></div></div>
      <p class="page-note">拖人进办公室上阵，拖回休息室歇着。点一个人看他的状态。</p>
      <div class="rota">
        <div class="scene-wrap"><div class="scene" id="scene"><div class="board" id="board"></div>
          ${SEATS.map(([x, y], i) => `<div class="seat ${i >= 3 ? "front" : ""}" data-seat="${i}" style="left:${x}%;top:${y}%"></div>`).join("")}</div></div>
        <div class="card lounge-card" id="lounge"></div>
      </div>`);
    const bo = baseOffice(), off = seatsOf(bo);
    part("offpick", $("#offpick"), (S.offices || []).length > 0 ? `<span class="op-q" tabindex="0">?<span class="op-tip"><b>选办公室</b>选中一间，查看它的主位和队员。自动跟随正在工作的办公室，绿点表示有活跃窗口。</span></span>`
      + `<button class="op ${!ui.baseOffice ? "on" : ""}" data-bo="" title="自动：显示正在干活的办公室">自动</button>` + (S.offices || []).map(o =>
      `<button class="op tile ${bo && bo.id === o.id ? "cur" : ""}" data-bo="${esc(o.id)}" title="${esc(o.name)}${o.active ? " · 有窗口在干活" : ""}">${avatar(A(o.agent), 24)}${o.active ? "<i></i>" : ""}</button>`).join("") : "");
    // 看某间办公室时：第一个工位坐这间的主人（不能拖、不能被换下），战备从第二个工位往后坐
    const lead=leadSeated()?A(bo.agent):null;
    const shown=(lead?[lead,...off]:off).slice(0,MAX_SEATS);
    $$(".seat[data-seat]").forEach((seat, i) => {
      const a = shown[i];
      seat.classList.toggle("lead-desk", !!lead && i === 0);
      const key = a ? JSON.stringify([a.id, a.state, a.client_label, a.quota_text, a.char, a.desk, S.art.desk, S.art.desk_work, (a.acts[0] || {}).plain, viewLead() === a.id]) : "empty";
      if (seat.dataset.key === key) return;
      const was = seat.dataset.agent;
      seat.dataset.key = key; seat.dataset.agent = a ? a.id : "";
      seat.innerHTML = a ? mateHTML(a) : `<div class="slot">${icon("plus")}<span>空工位</span></div>`;
      if (lead && i === 0) seat.querySelector(".mate")?.removeAttribute("data-drag"); // 主位的座位不能拖
      if (a && was !== undefined && was !== a.id) seat.querySelector(".mate").classList.add("drop-in");
    });
    for (const a of S.agents) { const prev = prevState.get(a.id); if (prev === "working" && a.state !== "working") cheer(a.id); prevState.set(a.id, a.state); }
    const doing = S.running.filter(r=>!bo||r.frm===bo.agent).map(r => ({ n: A(r.agent).name, t: r.task }));
    part("board", $("#board"), `<h3>今日任务</h3>` + (doing.length ? `<ul>${doing.slice(0, 4).map(d => `<li><b>${esc(d.n)}</b> ${esc(d.t)}</li>`).join("")}</ul>` : `<div class="none">还没有进行中的任务</div>`));
    const lo = loungeOf(bo);
    part("lounge", $("#lounge"), `<div class="lounge-head"><h2>${icon("sofa")}休息室</h2><span>拖进办公室上阵 · 拖回来休息</span><a class="more" href="#base">全部队员 ${icon("chev")}</a></div>
      <div class="lounge-room ${S.art.lounge ? "art" : ""}" ${S.art.lounge ? `style="background-image:url(${esc(S.art.lounge)})"` : ""}>
        <div class="sofas">${lo.map(a => `<div class="couch ${a.state}" data-drag="1" data-agent="${esc(a.id)}" title="${esc(a.name)} · ${esc(agentStatus(a))}">${figureHTML(a, "sofa")}
          <div class="tag"><b><i class="dot" style="background:${STATE[a.state].c}"></i>${esc(a.name)}</b></div></div>`).join("")}
          ${recruits().length ? `<a class="couch recruit" href="#base" data-recruit-list title="还没安装的 agent，点一下招募"><span class="rc">${icon("plus")}</span><div class="tag"><b>招募</b><small>${recruits().length} 位</small></div></a>` : ""}
          ${!lo.length ? `<div class="empty">休息室空空的</div>` : ""}</div></div>`);
  }

  document.addEventListener("click", async e => {
    const button = e.target.closest("[data-dispatch-action]");
    if (!button) return;
    e.preventDefault(); e.stopPropagation();
    const agent = button.dataset.dispatchAgent;
    if (button.dataset.dispatchAction === "login") {
      const result = await api("/api/login", { agent });
      if (result) toast(result.note || "已打开 CLI 登录", "open");
    } else if (button.dataset.dispatchAction === "desktop" && await askBox(
      `要改用 ${A(agent).name} 桌面端吗？`, "确认后打开应用。请在桌面端继续交代这单任务。", "打开桌面端")) {
      if (await api("/api/open", { agent, how: "app" })) toast(`正在打开 ${A(agent).name} 桌面端`, "open");
    }
  }, true);
  function cheer(id) {
    const m = $(`.mate[data-agent="${CSS.escape(id)}"]`); if (!m) return;
    m.classList.add("cheer");
    const p = document.createElement("div"); p.className = "done-pop"; p.innerHTML = icon("check"); m.appendChild(p);
    setTimeout(() => { m.classList.remove("cheer"); p.remove(); }, 2300);
  }
  // 活人感：办公室里的人隔一阵换个动作（办公动作表 6 格：0 看邻座 1 接活 2 交成果 3 喝茶 4 埋头干 5 卡住想）——
  // 干活的偶尔埋头苦干 / 卡住想一想，歇着的喝茶、看看邻座；沙发上的人轮着换 5 个动作
  setInterval(() => {
    if (!S || route.page !== "rota" || document.hidden) return;
    for (const m of $$(".mate")) {
      const a = A(m.dataset.agent), l = m.querySelector(".act-l"), fr = m.querySelector(".fr");
      if (!l || m.dataset.act || Math.random() > .35) continue;
      const pick = a.state === "working" ? [4, 5] : a.state === "break" || a.state === "queued" ? [3, 0, 3] : [];
      if (!pick.length) continue;
      const i = pick[Math.floor(Math.random() * pick.length)], meta = ((a.frames || {}).acts_meta || [])[i] || {};
      const old = fr && fr.getAttribute("src");
      m.dataset.act = i;
      l.style.backgroundPosition = `${i * 20}% 0`;
      if (fr) fr.src = meta.desk === "clear" ? (S.art.desk_nomug || S.art.desk) : (S.art.desk_sleep || S.art.desk);
      setTimeout(() => { delete m.dataset.act; if (fr && old) fr.src = old; }, 5000 + Math.random() * 4000);
    }
    for (const c of $$(".lz.s5")) { const a = A(c.closest("[data-agent]").dataset.agent), i = sofaPose(a); if (c.dataset.sofa !== String(i)) { c.dataset.sofa = i; c.style.backgroundPosition = `${i * 25}% 0`; } }
  }, 4000);
  setInterval(() => { const idle = $$(".mate.off, .mate.break, .couch.off, .couch.break"); if (!idle.length) return;
    const m = idle[Math.floor(Math.random() * idle.length)]; m.classList.add("stretch"); setTimeout(() => m.classList.remove("stretch"), 1700); }, 7000);
  const tick = () => document.querySelectorAll("[data-since]").forEach(e => (e.textContent = clock(Date.now() / 1000 - Number(e.dataset.since))));
  setInterval(tick, 1000);

  // 拖动：休息室 ↔ 工位，工位之间互换位置。用指针事件自己实现：应用窗口里 HTML5 拖放会被外壳（接管文件拖入）拦掉，拖不动
  let drag = null;
  document.addEventListener("pointerdown", e => {
    if (e.button !== 0) return;
    const el = e.target.closest("[data-agent][data-drag]");
    if (el&&!el.closest(".base-auto")) drag = { el, id: el.dataset.agent, x: e.clientX, y: e.clientY, moved: false };
  });
  document.addEventListener("click",e=>{
    const seat=e.target.closest(".base-auto .seat");
    if(!seat||!S)return;
    const job=S.running.find(r=>r.agent===seat.dataset.agent&&r.desk_group);
    if(job){e.preventDefault();e.stopPropagation();location.hash="#desk/"+encodeURIComponent(job.id);}
  },true);
  const dropTarget = e => { const t = document.elementFromPoint(e.clientX, e.clientY); return t && t.closest(".seat, .lounge-room"); };
  document.addEventListener("pointermove", e => {
    if (!drag) return;
    if (!drag.moved) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
      drag.moved = true; dragging = drag.id; closePop();
      const r = drag.el.getBoundingClientRect(), g = drag.el.cloneNode(true);
      g.classList.add("drag-ghost"); g.style.width = r.width + "px"; g.style.height = r.height + "px";
      drag.dx = e.clientX - r.left; drag.dy = e.clientY - r.top; drag.ghost = g;
      document.body.appendChild(g); drag.el.classList.add("dragging"); document.body.classList.add("is-dragging");
    }
    e.preventDefault();
    drag.ghost.style.transform = `translate(${e.clientX - drag.dx}px, ${e.clientY - drag.dy}px) rotate(-3deg) scale(1.04)`;
    const t = dropTarget(e);
    $$(".over").forEach(x => x !== t && x.classList.remove("over"));
    if (t) t.classList.add("over");
  });
  document.addEventListener("pointerup", async e => {
    const d = drag; drag = null;
    if (!d || !d.moved) return;
    const t = dropTarget(e);
    d.ghost.remove(); d.el.classList.remove("dragging"); document.body.classList.remove("is-dragging");
    $$(".over").forEach(x => x.classList.remove("over"));
    setTimeout(() => (dragging = null), 60); // 松手后紧跟着的 click 不当成点角色
    if (t) await dropOn(t, d.id);
    setTimeout(paint, 80);
  });
  async function dropOn(t, id) {
    const a = A(id), bo = baseOffice();
    if (bo) return dropOffice(bo, t, id);
    if (t.classList.contains("lounge-room")) { if (a.place === "office" && await api("/api/move", { agent: id, place: "lounge" })) toast(`${a.name} 去休息室了`, "sofa"); return; }
    const i = Number(t.dataset.seat), off = office(), occupant = off[i], from = off.findIndex(x => x.id === id);
    if (occupant && occupant.id === id) return;
    if (a.place === "office" && from >= 0) {
      await api("/api/move", { agent: id, place: "office", index: Math.min(i, off.length - 1) });
      if (occupant) await api("/api/move", { agent: occupant.id, place: "office", index: from });
      toast(occupant ? `${a.name} 和 ${occupant.name} 换了位置` : `${a.name} 换了个工位`, "star");
      return;
    }
    if (occupant) {
      await api("/api/move", { agent: occupant.id, place: "lounge" });
      await api("/api/move", { agent: id, place: "office", index: i });
      toast(`${a.name} 换下了 ${occupant.name}`, "star");
      return;
    }
    if (off.length >= MAX_SEATS) { toast("工位满了，拖到某个人身上就能换下他", "team"); return; }
    await api("/api/move", { agent: id, place: "office", index: Math.min(i, off.length) });
    toast(`${a.name} 上阵！`, "star");
  }
  // 基地上拖动 = 调这间办公室的战备（上场、换下、互换位置、回休息室）
  async function dropOffice(bo, t, id) {
    const a = A(id), m = [...bo.lineup.office], from = m.indexOf(id);
    if (t.classList.contains("lounge-room")) {
      if (from < 0) return;
      m.splice(from, 1); if (await api("/api/office/lineup", { office: bo.id, members: m })) toast(`${a.name} 去休息室了`, "sofa");
      return;
    }
    const shift = leadSeated() ? 1 : 0;
    if (shift && Number(t.dataset.seat) === 0) { toast("第一个工位是主位的，换不了", "team"); return; }
    const i = Number(t.dataset.seat) - shift, occupant = m[i];
    if (occupant === id) return;
    if (from >= 0) { // 战备里换位置
      if (occupant) { m[i] = id; m[from] = occupant; } else { m.splice(from, 1); m.splice(Math.min(i, m.length), 0, id); }
      if (await api("/api/office/lineup", { office: bo.id, members: m })) toast(occupant ? `${a.name} 和 ${A(occupant).name} 换了位置` : `${a.name} 换了个工位`, "star");
      return;
    }
    if (occupant) m[i] = id;
    else if (m.length >= lineupMax()) { toast("工位满了，拖到某个人身上就能换下他", "team"); return; }
    else m.splice(Math.min(i, m.length), 0, id);
    if (await api("/api/office/lineup", { office: bo.id, members: m })) toast(occupant ? `${a.name} 换下了 ${A(occupant).name}` : `${a.name} 进了 ${bo.name} 的战备`, "star");
  }
  document.addEventListener("click", e => { // 基地顶上选办公室（空 = 自动跟着正在干活的那间）
    const b = e.target.closest("[data-bo]"); if (!b) return;
    ui.baseOffice = b.dataset.bo || null;
    try { ui.baseOffice ? localStorage.setItem("baseOffice", ui.baseOffice) : localStorage.removeItem("baseOffice"); } catch {}
    painted = { __shell: painted.__shell }; $$(".seat").forEach(x => (x.dataset.key = "")); paint(); onState(S);
  });
  // 休息室能横着滑：鼠标滚轮也能左右翻
  document.addEventListener("wheel", e => {
    const so = e.target.closest(".sofas"); if (!so || so.scrollWidth <= so.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
    so.scrollLeft += e.deltaY; e.preventDefault();
  }, { passive: false });


  // ---------- 队员 ----------
  // 特性小标注：主位 / 分身 / 可分身 / 网页版 / 没招募，再带一两个关键能力
  const CAP_TAG = { computer: "操控电脑", image: "生图", browser: "浏览器", vision: "看图" };
  // 全身立绘（美术素材里那套 01_DeepSeek…）：卡片用小图，战备页用大图
  const lihui = (a, big) => a.lihui ? `<img class="lh" src="${esc(big ? a.lihui : a.lihui.replace("/lihui/", "/lihui/sm/"))}" alt="" draggable="false" loading="lazy">` : "";
  // 卡片上直接打开桌面版 / 命令行（小图标按钮）
  const openIcons = (a, cls) => a.sealed || !a.open ? "" : `${a.open.app ? `<button class="${cls}" data-open="${esc(a.id)}" data-how="app" title="打开桌面版">${icon("open")}</button>` : ""}${a.open.cli ? `<button class="${cls}" data-open="${esc(a.id)}" data-how="cli" title="打开命令行">${icon("quests")}</button>` : ""}`;
  // ---------- 基地：全部 agent，一人一张卡；模型、强度、分身都在卡上直接调 ----------
  const place = (a, cls = "btn sm ghost") => a.place === "office" ? `<button class="${cls}" data-move="lounge" data-id="${esc(a.id)}" title="现在在岗，点一下去休息">去休息</button>` : `<button class="${cls}" data-move="office" data-id="${esc(a.id)}" title="现在在休息室，点一下上阵">上阵</button>`;
  // 模型按钮 + 强度档位。档位要问过这家 agent 才知道，没问到之前先显示现在这一档
  function dials(a) {
    const b = a.brain;
    if (!b || !b.switch) return `<p class="fa-none">${a.billing === "manual" ? "模型在它自己的应用里选" : b?.name ? esc(b.name) : "模型由它自己定，这里改不了"}</p>`;
    const o = (ui.brains || {})[a.id], x = o ? effOf(o) : null, now = b.effort || x?.eff, nm = e => window.I18N && I18N.lang === "en" ? e[0].toUpperCase() + e.slice(1) : (o?.names || {})[e] || e;
    const effs = x?.effs || [];
    return `<div class="fa-dial"><button class="fa-m" data-bmenu="${esc(a.id)}" data-bview="models" title="换模型">${b.name || x?.model ? `<span data-notr>${esc(b.name || x?.m?.name || short(x.model))}</span>` : "<span>默认</span>"}${icon("down")}</button>
      ${effs.length > 1 ? `<div class="seg fa-e" role="group" aria-label="思考强度">${effs.map(e => `<button class="${e === now ? "on" : ""}" aria-pressed="${e === now}" data-eff="${esc(e)}" data-id="${esc(a.id)}">${esc(nm(e))}</button>`).join("")}</div>` : `<span class="fa-none">${!o ? esc(b.effort_name || "") : !x.model && (o.models || []).some(m => m.efforts?.length > 1) ? "选定模型后可以调强度" : "这个模型不分强度"}</span>`}</div>`;
  }
  function agentCard(a) {
    const from = a.clone_of && A(a.clone_of), href = `#hero/${encodeURIComponent(a.id)}`;
    return `<article class="fa ${a.state === "working" ? "busy" : ""} ${ui.newClone === a.id ? "fresh" : ""}" data-fa="${esc(a.id)}" data-key="fa-${esc(a.id)}" style="--c:${esc(a.color)}">
      <a class="fa-art" href="${href}" title="${esc(a.name)} · 职能、账号和额度" tabindex="-1">${ABFig.big(a)}</a>${a.lihui ? `<div class="fa-lh" aria-hidden="true">${lihui(a)}</div>` : ""}
      <div class="fa-b"><header><a href="${href}"><b>${esc(a.name)}</b></a>${S.lead === a.id ? `<span class="tr lead">主位</span>` : ""}<small class="${a.state === "working" ? "run" : ""}">${esc(agentStatus(a))}</small>${from ? `<button class="ib" data-clone-x="${esc(a.id)}" title="解散这个分身" aria-label="解散 ${esc(a.name)}">${icon("close")}</button>` : ""}</header>
        <p class="fa-sub">${[from ? `${esc(from.name)} 的分身` : esc(a.vendor || ""), a.sealed ? "封印中，不接活" : "", a.quota_text ? esc(a.quota_text) : ""].filter(Boolean).join(" · ")}</p>
        ${dials(a)}
        <footer class="fa-act">${a.billing === "manual" ? "" : place(a, "fa-add")}${a.cloneable ? `<button class="fa-add" data-clone-new="${esc(a.id)}">${icon("plus")}加一个分身</button>` : ""}${openIcons(a, "ib")}</footer>
      </div></article>`;
  }
  function pTeam() {
    shell(`<div class="head"><div><h1>基地</h1></div>${teamNav()}<div class="act"><button class="btn sm" data-apiwiz>${icon("plug")}接入 API</button></div></div><div id="team"></div>`);
    const r = recruits(), own = S.agents.filter(a => !a.clone_of && !r.includes(a)).flatMap(a => [a, ...S.agents.filter(k => k.clone_of === a.id)]);
    const seats = office().length, one = own.filter(a => !a.clone_of).length;
    const first = !$("#team")._html;
    AB.paint($("#team"), `<div class="section-t"><h2>${one} 个 agent${own.length > one ? `，${own.length - one} 个分身` : ""}</h2><span>${seats} / ${MAX_SEATS} 个工位有人</span></div><div class="fas">${own.map(agentCard).join("")}</div>`
      + (r.length ? `<div class="section-t"><h2>可招募</h2><span>装好就会自己来报到</span></div><div class="fa-new">${r.map(a => `<button ${canRecruit(a) ? `data-recruit="${esc(a.id)}"` : a.get_url ? `data-geturl="${esc(a.get_url)}"` : "disabled"}>${avatar(a, 30)}<b>${esc(a.name)}</b>${icon("plus")}</button>`).join("")}</div>` : ""));
    if (first) ABMotion.enter($$(".fa, .fa-new"));
    showClone(); loadDials();
  }
  // 新分身一出现就滚到它那儿、亮一下
  function showClone() {
    const c = ui.newClone && $$("[data-fa]").find(x => x.dataset.fa === ui.newClone); if (!c) return;
    c.scrollIntoView({ block: "nearest", behavior: "smooth" });
    clearTimeout(ui.cloneT); ui.cloneT = setTimeout(() => { ui.newClone = null; }, 1700);
  }
  $("#main").addEventListener("scroll", () => { const p = $("#pop"); if (p && p.classList.contains("bp") && route.page === "base") closePop(); }, { passive: true });
  // 逐个问清每家有哪些强度档位，问到一个补一个
  let dialing = false;
  async function loadDials() {
    const need = () => S.agents.find(a => a.brain?.switch && !(ui.brains || {})[a.id]);
    if (dialing || !need()) return;
    dialing = true;
    for (let a; (a = need());) { await brainOf(a.id); if (route.page !== "base") break; pTeam(); }
    dialing = false;
  }
  document.addEventListener("click", async e => {
    const b = e.target.closest("[data-eff]"); if (!b) return;
    const a = A(b.dataset.id); if (b.classList.contains("on")) return;
    for (const x of b.parentElement.children) x.classList.toggle("on", x === b); // 先亮起来，存失败再退回去
    if (!await setBrain(a, { effort: b.dataset.eff })) { const t = $("#team"); if (t) t._html = ""; if (route.page === "base") pTeam(); }
  });
  document.addEventListener("click", async e => {
    const mv = e.target.closest("[data-move]"); if (!mv) return;
    e.preventDefault(); e.stopPropagation();
    const a = A(mv.dataset.id);
    if (mv.dataset.move === "office" && office().length >= MAX_SEATS) { toast("工位满了，先让一位去休息", "team"); return; }
    if (await api("/api/move", { agent: a.id, place: mv.dataset.move })) toast(mv.dataset.move === "office" ? `${a.name} 上阵！` : `${a.name} 去休息室了`, "star");
  }, true);
  document.addEventListener("click", e => { // 点办公室/休息室里的人 → 快查卡（和悬浮窗同款）
    const m = e.target.closest(".mate, .couch[data-agent]"); if (!m || dragging) return;
    // 再点一次同一个角色 = 收起（按下时弹窗已经被“点外面收起”关掉了，这里就别再打开）
    if (ui.qcClosed && ui.qcClosed.id === m.dataset.agent && Date.now() - ui.qcClosed.t < 500) return (ui.qcClosed = null);
    quickCard(m.dataset.agent, m);
  });
  async function quickCard(id, anchor) {
    closePop();
    const a = A(id);
    const pop = document.createElement("div"); pop.className = "pop qc"; pop.id = "pop"; pop.dataset.agent = id;
    document.body.appendChild(pop);
    const place = () => {
      // 右边放得下放右边，再试左边，都不行就放上面或下面——不盖住角色，这样再点一次角色能收起
      const r = anchor.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
      let left, top;
      if (r.right + 10 + w <= innerWidth - 12) left = r.right + 10;
      else if (r.left - 10 - w >= 12) left = r.left - w - 10;
      if (left != null) top = Math.max(12, Math.min(r.top + r.height / 2 - h / 2, innerHeight - h - 12));
      else {
        left = Math.max(12, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 12));
        const below = innerHeight - r.bottom - 10, above = r.top - 10;
        top = below >= h || below >= above ? r.bottom + 8 : Math.max(12, r.top - h - 8);
        pop.style.maxHeight = Math.max(below, above) - 16 + "px";
      }
      pop.style.left = left + "px"; pop.style.top = top + "px";
    };
    const draw = (list, bill) => {
      const run = S.running.find(r => r.agent === a.id);
      const day = new Date().toISOString().slice(0, 10);
      const today = (list || []).filter(q => q.agent === a.id && q.done && q.done.slice(0, 10) === day);
      const b = ((bill && bill.per_agent) || []).find(x => x.agent === a.id) || {};
      const used = a.billing === "deepseek" ? money(b.cny || 0) : a.billing === "codex" ? (b.runs ? AB.pct(b.weekly) : "—") : "—";
      pop.innerHTML = `<div class="qc-h">${ringAv(a, 48)}<div><b>${esc(a.name)}</b><span>${esc(a.vendor || "")} · ${a.place === "office" ? "上阵中" : "休息室"}</span><span class="row-pills">${quotaPill(a)}</span></div>
          <button class="ib" data-qc-x aria-label="关闭">${icon("close")}</button></div>
        <div class="qc-now">${run ? `<span class="t" data-since="${run.start}"></span><b>${esc(run.task)}</b>` : `<b>${esc(agentStatus(a))}</b>`}${a.acts[0] ? `<span>${run ? "" : "上一步："}${esc(a.acts[0].plain)}</span>` : ""}</div>
        <div class="qc-stats"><div><span>今天</span><b>${list ? today.length + " 个" : "…"}</b></div><div><span>用时</span><b>${list ? mins(today.reduce((s, q) => s + (q.seconds || 0), 0)) : "…"}</b></div><div><span>${S.batch ? "本批消耗" : "项目消耗"}</span><b>${bill ? used : "…"}</b></div></div>
        ${skillPills(a) ? `<div class="qc-skills">${skillPills(a)}</div>` : ""}
        ${a.installed && a.billing !== "manual" && a.brain ? `<div class="qc-brain">${brainBtn(a)}</div>` : ""}
        <div class="qc-act">${openBtns(a, "sm")}${a.installed ? (a.place === "office" ? `<button class="btn sm" data-move="lounge" data-id="${esc(a.id)}">${icon("sofa")}去休息</button>` : `<button class="btn sm primary" data-move="office" data-id="${esc(a.id)}">${icon("star")}上阵</button>`) : canRecruit(a) ? `<button class="btn sm primary" data-recruit="${esc(a.id)}">${icon("plus")}招募</button>` : a.get_url ? `<button class="btn sm primary" data-geturl="${esc(a.get_url)}">${icon("plus")}去官网下载</button>` : ""}
          ${a.installed && !a.sealed && S.lead !== a.id ? `<button class="btn sm" data-lead="${esc(a.id)}">${icon("star")}设为主位</button>` : ""}<a class="btn sm ghost" href="#hero/${encodeURIComponent(a.id)}">完整战备 ${icon("chev")}</a></div>`;
      tick(); place();
    };
    draw(null, null);
    pop.addEventListener("click", e => { if (e.target.closest("[data-qc-x], a")) closePop(); });
    const [list, bill] = await Promise.all([quests(), api("/api/bill?batch=" + encodeURIComponent(S.batch || ""))]);
    if ($("#pop") === pop) draw(list, bill);
  }


  // ---------- 主位：一键打开、设为主位 ----------
  document.addEventListener("click", async e => {
    const o = e.target.closest("[data-open]"), l = e.target.closest("[data-lead]");
    if (o) { e.preventDefault(); e.stopPropagation(); if (await api("/api/open", { agent: o.dataset.open, how: o.dataset.how })) toast(`正在打开 ${A(o.dataset.open).name}${o.dataset.how === "cli" ? " 命令行" : ""}`, "open"); }
    if (l) { e.preventDefault(); e.stopPropagation(); if (await api("/api/lead", { agent: l.dataset.lead })) toast(`${A(l.dataset.lead).name} 坐上主位`, "star"); }
  }, true);

  // ---------- 招募（一键安装）----------
  document.addEventListener("click", e => {  // 没有一键安装命令的（反重力）：打开官网下载页，装好桌面端就会来报到
    const g = e.target.closest("[data-geturl]");
    if (!g) return;
    e.preventDefault(); e.stopPropagation();
    api("/api/open-url", { url: g.dataset.geturl }).then(r => r && toast("已打开官网下载页，装好后会自动来休息室报到", "open"));
  }, true);
  document.addEventListener("click", e => {
    const r = e.target.closest("[data-recruit]"), l = e.target.closest("[data-recruit-list]");
    if (!r && !l) return;
    e.preventDefault(); e.stopPropagation();
    if (r) return recruit(r.dataset.recruit);
    const list = recruits().filter(canRecruit);
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal"><h2>招募新队员</h2>
      <button class="rc-api" data-apiwiz><span class="rc-api-ic">${icon("plug")}</span><span><b>接入 API</b><small>官方 API 或中转都行：填 key → 选模型 → 直接上岗，不用安装</small></span>${icon("chev")}</button>
      <p class="muted small" style="margin-top:14px">或者装桌面版 / 命令行版，装好就会来休息室报到：</p>
      <div class="rc-list">${list.map(a => `<button class="pa" data-recruit="${esc(a.id)}">${avatar(a, 40)}<span class="nm">${esc(a.name)}<small>${esc(a.vendor || "")}${a.deploy && a.deploy.app && a.deploy.app.have ? " · 已装桌面版，还差命令行版" : ""}</small></span>${icon("chev")}</button>`).join("") || `<p class="muted">没有可以招募的了</p>`}</div>
      <div class="modal-act"><button class="btn ghost" id="rc-x">关闭</button></div></div></div>`;
    $("#rc-x").onclick = () => ($("#layer").innerHTML = "");
    $("#sheet-bg").onclick = ev => { if (ev.target.id === "sheet-bg") $("#layer").innerHTML = ""; };
  }, true);
  // ---------- 接入 API：一步步来 ①选来源 ②填 key 测连接 ③选模型上岗 ----------
  const BRAND_IMG = ["deepseek", "moonshot", "zhipu", "openai", "opencode-go"];
  const brandAv = (pid, name, color, size = 34) => BRAND_IMG.includes(pid) ? `<span class="av brand" style="--s:${size}px"><img src="assets/brands/${pid}.png" alt=""></span>`
    : `<span class="av letter" style="--s:${size}px;--c:${esc(color || "#888")}"><b>${esc((name || "?").slice(0, 1))}</b></span>`;
  async function apiWizard(opt = {}) {
    const w = await walletData(true);
    const st = { tab: "official", step: 1, provider: null, base: "", name: "", key: "", fp: null, test: null, model: "", aname: "", q: "" };
    const COLORS = { deepseek: "#4d6bfe", zhipu: "#3a5cf5", moonshot: "#16191e", qwen: "#615ced", siliconflow: "#7c3aed", openrouter: "#6467f2", openai: "#10a37f", xai: "#111", "opencode-go": "#2b2b2b" };
    const found = w.found.filter(f => !f.added).concat(w.found.filter(f => f.added));
    const close = () => ($("#layer").innerHTML = "");
    const body = () => {
      if (st.step === 1) return `<div class="seg wz-tabs">${[["official", "官方 API"], ["relay", "中转"], ["local", `本机已有${found.length ? " " + found.length : ""}`]].map(([k, t]) => `<button class="${st.tab === k ? "on" : ""}" data-wt="${k}">${t}</button>`).join("")}</div>
        ${st.tab === "official" ? `<div class="pv-grid">${Object.entries(w.presets).filter(([k]) => k !== "custom").map(([k, v]) => `<button class="pv" data-pv="${esc(k)}">${brandAv(k, v.name, COLORS[k])}<b>${esc(v.name)}</b></button>`).join("")}</div>`
        : st.tab === "relay" ? `<p class="small muted">中转站会给你一个地址和一个 key，填进来就行。</p>
          <label class="fld"><span>中转地址</span><input class="inp" id="wz-base" placeholder="https://某某中转.com/v1" value="${esc(st.base)}"></label>
          <label class="fld"><span>起个名字</span><input class="inp" id="wz-name" placeholder="比如：MatrixAll 中转" value="${esc(st.name)}"></label>
          <div class="wz-act"><span></span><button class="btn primary" data-wrelay>下一步</button></div>`
        : found.length ? `<p class="small muted">这台电脑上别的工具里已经有的 key，选一个直接用（不复制、不显示 key）。</p><div class="lk-list">${found.map(f => `<button class="lk" data-wfp="${esc(f.fp)}">${brandAv(f.provider, f.name, COLORS[f.provider], 30)}<span><b>${esc(f.name)}</b><small>${esc(f.from)}${f.models ? " · " + f.models + " 个模型" : ""}${f.added ? " · 已在供应商" : ""}</small></span>${icon("chev")}</button>`).join("")}</div>`
        : `<p class="small muted wz-empty">这台电脑上没找到现成的 key，换「官方 API」或「中转」自己填一个。</p>`}`;
      if (st.step === 2) {
        const t = st.test;
        return `<div class="wz-who">${brandAv(st.provider, st.name, COLORS[st.provider], 40)}<div><b>${esc(st.name)}</b><small>${esc(st.base)}</small></div><button class="lnk small" data-wback>改</button></div>
          <label class="fld"><span>API key</span><input class="inp" id="wz-key" type="password" autocomplete="off" placeholder="sk-…" value="${esc(st.key)}"></label>
          <p class="small muted">key 会存进这台电脑的${esc(((S.platform || {}).keystore) || "钥匙串")}，不会写进任何文件。</p>
          ${t ? `<div class="wz-test ${t.ok ? "ok" : "bad"}">${t.ok ? `✓ 连上了${t.models.length ? `，有 ${t.models.length} 个模型` : "（这个地址不给列模型，下一步手动填）"}` : "✗ " + esc(t.error || "连不上")}</div>` : ""}
          <div class="wz-act"><button class="btn ghost" data-wback>上一步</button><button class="btn ${t && t.ok ? "" : "primary"}" data-wtest>${t ? "再测一次" : "测试连接"}</button>${t && t.ok ? `<button class="btn primary" data-wnext>下一步</button>` : ""}</div>`;
      }
      const ms = (st.test.models || []).filter(m => !st.q || m.toLowerCase().includes(st.q));
      return `<div class="wz-who">${brandAv(st.provider, st.name, COLORS[st.provider], 40)}<div><b>${esc(st.name)}</b><small>✓ 已连上</small></div></div>
        <label class="fld"><span>选一个模型</span>${(st.test.models || []).length ? `${st.test.models.length > 8 ? `<label class="search">${icon("search")}<input id="wz-q" placeholder="搜模型" value="${esc(st.q)}"></label>` : ""}
          <div class="md-list">${ms.map(m => `<button class="dd-it ${st.model === m ? "on" : ""}" data-wm="${esc(m)}"><b>${esc(m)}</b></button>`).join("") || `<p class="small muted">没找到</p>`}</div>`
          : `<input class="inp" id="wz-model" placeholder="模型名，比如 deepseek-chat" value="${esc(st.model)}">`}</label>
        <label class="fld"><span>队员名字（可选）</span><input class="inp" id="wz-aname" placeholder="${esc(st.name)} ${esc((st.model || "").split("/").pop())}" value="${esc(st.aname)}"></label>
        <div class="wz-act"><button class="btn ghost" data-wsave>只存进供应商</button><button class="btn primary" data-wgo ${st.model ? "" : "disabled"}>${icon("star")}上岗</button></div>`;
    };
    const draw = () => {
      const m = $("#wz-m"); if (!m) return;
      m.querySelector(".wz-steps").innerHTML = ["选来源", "填 key", "选模型"].map((t, i) => `<span class="${st.step === i + 1 ? "on" : st.step > i + 1 ? "done" : ""}"><i>${st.step > i + 1 ? "✓" : i + 1}</i>${t}</span>`).join("<em></em>");
      m.querySelector(".wz-body").innerHTML = body();
      const k = $("#wz-key"); if (k) { k.oninput = () => { st.key = k.value; }; k.onkeydown = e => { if (e.key === "Enter") m.querySelector("[data-wtest]").click(); }; if (!st.key) k.focus(); }
      const q = $("#wz-q"); if (q) q.oninput = () => { st.q = q.value.trim().toLowerCase(); const pos = q.value.length; draw(); const n = $("#wz-q"); n.focus(); n.setSelectionRange(pos, pos); };
      const mi = $("#wz-model"); if (mi) mi.oninput = () => { st.model = mi.value.trim(); m.querySelector("[data-wgo]").disabled = !st.model; };
      const an = $("#wz-aname"); if (an) an.oninput = () => { st.aname = an.value; };
    };
    const save = async () => { // 存进供应商，返回账户 id
      if (st.fp) return (await api("/api/wallet/link", { fp: st.fp, base: st.test.base, models: st.test.models })) || {};
      return (await api("/api/wallet/add", { provider: st.provider, base: st.test.base, name: st.name, key: st.key, models: st.test.models })) || {};
    };
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal wz" id="wz-m"><div class="wz-h"><h2>${icon("plug")}接入 API</h2><button class="ib" data-wx>${icon("close")}</button></div><div class="wz-steps"></div><div class="wz-body"></div></div></div>`;
    $("#sheet-bg").onclick = e => { if (e.target.id === "sheet-bg") close(); };
    $("#wz-m").addEventListener("click", async e => {
      const g = sel => e.target.closest(sel);
      if (g("[data-wx]")) return close();
      if (g("[data-wt]")) { st.tab = g("[data-wt]").dataset.wt; return draw(); }
      if (g("[data-pv]")) { const k = g("[data-pv]").dataset.pv; Object.assign(st, { provider: k, base: w.presets[k].base, name: w.presets[k].name, fp: null, test: null, step: 2 }); return draw(); }
      if (g("[data-wrelay]")) {
        st.base = $("#wz-base").value.trim(); st.name = $("#wz-name").value.trim() || "中转";
        if (!/^https?:\/\//.test(st.base)) return toast("地址要以 https:// 开头", "close");
        Object.assign(st, { provider: "custom", fp: null, test: null, step: 2 }); return draw();
      }
      if (g("[data-wfp]")) {
        const f = found.find(x => x.fp === g("[data-wfp]").dataset.wfp);
        Object.assign(st, { provider: f.provider, base: f.base, name: f.name, fp: f.fp });
        g("[data-wfp]").querySelector("small").textContent = "测试连接中…";
        st.test = await api("/api/wallet/test", { fp: f.fp });
        if (st.test && st.test.ok) { st.step = 3; st.model = st.test.models.length === 1 ? st.test.models[0] : ""; } else { toast("这个 key 连不上：" + ((st.test || {}).error || ""), "close"); st.test = null; }
        return draw();
      }
      if (g("[data-wback]")) { st.step = 1; st.test = null; return draw(); }
      if (g("[data-wtest]")) {
        const b = g("[data-wtest]"); b.textContent = "测试中…"; b.disabled = true;
        st.test = await api("/api/wallet/test", { base: st.base, key: st.key }); return draw();
      }
      if (g("[data-wnext]")) { st.step = 3; st.model = st.test.models.length === 1 ? st.test.models[0] : ""; return draw(); }
      if (g("[data-wm]")) { st.model = g("[data-wm]").dataset.wm; return draw(); }
      if (g("[data-wsave]")) { const r = await save(); if (r.id) { close(); toast(`「${st.name}」存进供应商了`, "coin"); painted.wallet = null; ui.wallet = null; if (route.page === "settings") paintWallet(true); } return; }
      if (g("[data-wgo]")) {
        const r = await save(); if (!r.id) return;
        const q = await api("/api/api-agent/new", { account: r.id, model: st.model, name: st.aname.trim() });
        if (q && q.id) { close(); ui.wallet = null; toast("API 队员来休息室报到了", "star"); setTimeout(() => (location.hash = "#hero/" + encodeURIComponent(q.id)), 300); }
      }
    });
    draw();
  }
  document.addEventListener("click", e => { const b = e.target.closest("[data-apiwiz]"); if (!b) return; e.preventDefault(); e.stopPropagation(); apiWizard(); }, true);
  // 招募弹窗：上面是桌面版 / 命令行版两行（部署面板），点“一键安装 / 从桌面版接上”在下面展开命令和安装日志
  function recruit(id, cliNow) {
    const a = A(id);
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal"><div style="display:flex;gap:12px;align-items:center">${avatar(a, 56)}<div><h2>招募 ${esc(a.name)}</h2><p class="muted small" style="margin:2px 0 0">${esc(a.vendor || "")} · ${esc(a.desc || "")}</p></div></div>
      <div id="rc-dp">${deployPanel(a) || (a.get_url ? `<p><button class="btn primary" data-geturl="${esc(a.get_url)}">${icon("plus")}去官网下载</button></p>` : "")}</div>
      <div id="rc-cli" hidden></div>
      <div class="modal-act"><button class="btn ghost" id="rc-x">关闭</button></div></div></div>`;
    const close = () => { clearInterval(recruit.t); $("#layer").innerHTML = ""; };
    $("#rc-x").onclick = close;
    $("#sheet-bg").onclick = ev => { if (ev.target.id === "sheet-bg") close(); };
    if (cliNow || (!(a.deploy && a.deploy.cli) && a.install)) cliInstall(a);
  }
  function cliInstall(a) {
    const id = a.id, box = $("#rc-cli"); if (!box) return recruit(id, true);
    const link = a.deploy && a.deploy.cli && a.deploy.cli.how === "link", dir = a.deploy && a.deploy.cli && ["npm", "uv"].includes(a.deploy.cli.how);
    box.hidden = false;
    document.querySelectorAll("#rc-dp [data-dp-cli]").forEach(b => (b.hidden = true)); // 下面已经展开了，上面那颗按钮收起来
    box.innerHTML = `${dir ? `<label class="fld"><span>安装位置</span><input class="inp" id="rc-dir" placeholder="默认位置（不用改）" value="${esc((S.settings || {}).install_dir || "")}"></label>` : ""}
      <p class="small">${link ? "会做这件事（不联网、不改桌面版）：" : "会在这台电脑上执行下面这条命令（需要联网下载，通常一两分钟）："}</p><pre class="cmd" id="rc-cmd">${esc(a.install || "")}</pre>
      <p class="small warn" id="rc-need" hidden></p>
      <pre class="cmd log" id="rc-log" hidden></pre>
      <div class="modal-act"><button class="btn primary" id="rc-go">${icon("plus")}${link ? "接上命令行" : "一键安装"}</button></div>`;
    const dirv = () => ($("#rc-dir") ? $("#rc-dir").value.trim() : "");
    const preview = async () => {
      const r = await api(`/api/install/preview?agent=${encodeURIComponent(id)}&dir=${encodeURIComponent(dirv())}`); if (!r) return;
      $("#rc-cmd").textContent = r.cmd || "这台电脑上没有一键安装"; const n = $("#rc-need");
      n.hidden = !r.needs; if (r.needs) n.innerHTML = `要先装 ${esc(r.needs.name)}${r.needs.url ? `：<a class="lnk" href="${esc(r.needs.url)}" target="_blank">${esc(r.needs.url)}</a>` : ""}`;
      $("#rc-go").disabled = !r.cmd || !!r.needs;
    };
    if ($("#rc-dir")) $("#rc-dir").onchange = preview;
    preview();
    $("#rc-go").onclick = async () => {
      if (!(await api("/api/install", { agent: id, ...(dir ? { install_dir: dirv() } : {}) }))) return;
      const go = $("#rc-go"); go.disabled = true; go.textContent = link ? "接线中…" : "安装中…"; $("#rc-x").textContent = "后台继续，关闭";
      watchInstall(a, go, st => st.ok ? `${a.name} 来休息室报到了` : `${a.name} 没装上`);
    };
  }
  function watchInstall(a, go, msg) {
    const log = $("#rc-log"); log.hidden = false;
    clearInterval(recruit.t);
    recruit.t = setInterval(async () => {
      const st = await api("/api/install?agent=" + encodeURIComponent(a.id)); if (!st || !$("#rc-log")) return clearInterval(recruit.t);
      log.textContent = st.log || "开始…"; log.scrollTop = log.scrollHeight;
      if (st.done) { clearInterval(recruit.t); go.textContent = st.ok ? "好了！" : "没成功，看上面的日志"; toast(msg(st), st.ok ? "star" : "close"); }
    }, 1500);
  }
  document.addEventListener("click", e => {
    const c = e.target.closest("[data-dp-cli]"), rm = e.target.closest("[data-dp-rm]");
    if (!c && !rm) return;
    e.preventDefault(); e.stopPropagation();
    if (c) return $("#rc-cli") ? cliInstall(A(c.dataset.dpCli)) : recruit(c.dataset.dpCli, true);
    const a = A(rm.dataset.dpRm), part = rm.dataset.part, d = (a.deploy || {})[part] || {}, link = part === "cli" && d.how === "link";
    const what = part === "app" ? `${a.name} 桌面版（${esc(d.name || "")}）会移到废纸篓，可以从废纸篓放回来` : link ? `删掉接上的 ${esc(d.name || "")} 启动脚本，桌面版不动，以后可以再接上` : `卸载 ${a.name} 的命令行版（${esc(d.name || "")}）`;
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal"><h2>${part === "app" ? "卸载桌面版" : link ? "断开命令行" : "卸载命令行版"}？</h2><p>${what}。${part === "cli" ? "没了命令行就不能派活、进不了聊天室。" : ""}</p>
      <pre class="cmd log" id="rc-log" hidden></pre>
      <div class="modal-act"><button class="btn ghost" id="rc-x">取消</button><button class="btn primary" id="rc-go">确定</button></div></div></div>`;
    const close = () => { clearInterval(recruit.t); $("#layer").innerHTML = ""; };
    $("#rc-x").onclick = close;
    $("#sheet-bg").onclick = ev => { if (ev.target.id === "sheet-bg") close(); };
    $("#rc-go").onclick = async () => {
      const r = await api("/api/uninstall", { agent: a.id, part }); if (!r) return;
      if (r.manual) { close(); return toast("已打开系统的“应用”设置，在里面卸载", "open"); }
      const go = $("#rc-go"); go.disabled = true; go.textContent = "处理中…"; $("#rc-x").textContent = "关闭";
      watchInstall(a, go, st => st.ok ? `${a.name} 的${part === "app" ? "桌面版" : "命令行版"}${link ? "断开了" : "卸掉了"}` : "没成功");
    };
  }, true);

  // ---------- 战备（角色 → 职能 → 词条）----------
  // 账号登录（通用）：新手不用开终端。内置授权 / 后台跑它自带的登录命令 / 打开它的应用 / 兜底开终端
  function loginPanel(a) {
    const L = a.login;
    if (!L || a.sealed) return "";
    const st = L.logged_in === true ? `<span class="pill hp">✓ 已登录</span>` : L.logged_in === false ? `<span class="pill gold">还没登录</span>` : "";
    const btn = L.busy || ui.loginBusy === a.id ? `<button class="btn sm" disabled>登录中…</button>`
      : `<button class="btn sm ${L.logged_in === true ? "ghost" : "primary"}" data-login="${esc(a.id)}">${L.logged_in === true ? "重新登录" : esc(L.label)}</button>`;
    return `<div class="bal-box login-box"><div class="bal-top"><b>账号 ${st}</b>${btn}</div>${ui.loginNote && ui.loginNote.id === a.id ? `<p class="bal-desc">${esc(ui.loginNote.text)}</p>` : L.note && L.logged_in !== true ? `<p class="bal-desc">${esc(L.note)}</p>` : ""}</div>`;
  }
  document.addEventListener("click", async e => {
    const b = e.target.closest("[data-login]"); if (!b) return;
    e.preventDefault();
    const id = b.dataset.login;
    ui.loginBusy = id; painted.hero = null; if (route.page === "hero") pHero();
    const r = await api("/api/login", { agent: id });
    ui.loginBusy = null;
    if (r) ui.loginNote = { id, text: r.note || "" };
    painted.hero = null; if (route.page === "hero") pHero();
  });
  // 悬浮窗显示哪几条额度（通用：GPT 的 5 小时 / 每周、Antigravity 的各额度池…），勾哪条显示哪条，至少留一条
  function meterPickPanel(a) {
    const m = a.meter;
    if (!m || !m.all || m.all.length < 2) return "";
    const on = new Set((m.windows || []).map(w => w.id));
    return `<div class="bal-box pick-box"><div class="bal-top"><b>悬浮窗显示</b></div><p class="bal-desc">勾哪几条额度，悬浮窗里 ${esc(a.name)} 名下就显示哪几条（同一个额度池的模型已经合成一条）。</p>
      <div class="pick-list">${m.all.map(w => `<label title="${esc(w.full || w.label)}"><input type="checkbox" data-mpick="${esc(a.id)}" value="${esc(w.id)}" ${on.has(w.id) ? "checked" : ""}>
        <span>${esc(w.label)}</span><i><b style="width:${Math.round(w.remain * 100)}%"></b></i><em>${esc(w.text)}</em></label>`).join("")}</div></div>`;
  }
  document.addEventListener("change", async e => {
    const c = e.target.closest("[data-mpick]"); if (!c) return;
    const id = c.dataset.mpick, picked = [...document.querySelectorAll(`[data-mpick="${CSS.escape(id)}"]:checked`)].map(x => x.value);
    if (!picked.length) { c.checked = true; toast("至少留一条"); return; }
    const base = A(id).clone_of || id;
    if (await api("/api/settings", { meter_pick: { [base]: picked } })) toast("悬浮窗已更新");
  });
  // 接入余额：打开就用这位队员自己的登录凭证去它官方接口查剩余，链路每一步的结果都摆出来
  function balancePanel(a) {
    const b = a.balance;
    if (!b || !a.installed || a.sealed) return "";
    if (!b.supported) return `<div class="bal-box off"><b>接入余额</b><span>${esc(b.why || a.name + " 还没有查剩余额度的接口，名下显示的是本机记录的用量。")}</span></div>`;
    const r = b.result, busy = ui.balBusy === a.id;
    const steps = r && r.steps && r.steps.length ? `<ol class="bal-steps">${r.steps.map(x => `<li class="${x.ok ? "ok" : "bad"}"><b>${x.ok ? "✓" : "✗"} ${esc(x.name)}</b>${x.detail ? `<span>${esc(x.detail)}</span>` : ""}</li>`).join("")}</ol>` : "";
    const wins = r && r.ok ? `<div class="bal-wins">${((a.meter && a.meter.all) || r.windows.slice(0, 4)).map(w => `<span><i><b style="width:${Math.round(w.remain * 100)}%"></b></i>${esc(w.label)} 剩 ${Math.round(w.remain * 100)}%</span>`).join("")}</div>` : "";
    return `<div class="bal-box ${b.on ? "on" : ""}"><div class="bal-top"><b>接入余额</b>
      <button class="sw ${b.on ? "on" : ""}" data-balsw="${esc(a.id)}" role="switch" aria-checked="${b.on}" ${busy ? "disabled" : ""}></button></div>
      <p class="bal-desc">打开后用 ${esc(a.name)} 自己的登录凭证查剩余额度（凭证只在本机用，只发给它官方的接口）。</p>
      ${busy ? `<div class="small muted">正在跑链路…</div>` : b.on ? steps + wins + `<button class="btn sm ghost bal-re" data-balre="${esc(a.id)}">重新检查</button>` : ""}</div>`;
  }
  document.addEventListener("click", async e => {
    const sw = e.target.closest("[data-balsw],[data-balre]"); if (!sw) return;
    e.preventDefault();
    const a = A(sw.dataset.balsw || sw.dataset.balre), on = sw.dataset.balre ? true : !(a.balance && a.balance.on); // 重新检查 = 开着再跑一遍
    ui.balBusy = a.id; painted.hero = null; pHero && route.page === "hero" && pHero();
    const r = await api("/api/balance/link", { agent: a.id, on });
    ui.balBusy = null;
    if (r) { a.balance = { ...a.balance, on: r.on, result: r.result }; toast(!on ? "已关闭接入余额" : r.result && r.result.ok ? "余额接上了" : "链路没跑通，看看是哪一步"); }
    painted.hero = null; if (route.page === "hero") pHero();
  });
  function sealPanel() {
    return `<div class="seal-box"><b>${icon("lock")}已永久封印</b><span>AgentBus 已关闭 Claude 的桌面端、命令行、登录和派活入口。</span></div>`;
  }
  async function pHero() {
    const a = A(route.id);
    shell(`<a class="back" href="#base">${icon("chev", "flip")}基地</a><div class="hero" id="hero"></div>`);
    const list = (await quests()).filter(q => q.agent === a.id);
    const done = list.filter(q => q.done);
    const avg = done.length ? done.reduce((s, q) => s + (q.seconds || 0), 0) / done.length : null;
    const cny = done.reduce((s, q) => s + ((q.cost || {}).cny || 0), 0);
    const jobs = a.jobs || {};
    const cats = CAT ? CAT.categories : [];
    const shown = cats.filter(c => jobs["cat:" + c.id] || c.tags.some(t => jobs["tag:" + t]) || ui.openCat === c.id);
    const others = cats.filter(c => !shown.includes(c));
    const act = !a.installed ? (canRecruit(a) ? `<button class="btn primary" data-recruit="${esc(a.id)}">${icon("plus")}招募</button>` : `<span class="small muted">${esc(a.desc)}</span>`)
      : a.billing === "manual" && a.install ? `<button class="btn" data-recruit="${esc(a.id)}">${icon("plus")}装命令行版</button>${a.place === "office" ? "" : `<button class="btn primary" data-move="office" data-id="${esc(a.id)}">${icon("star")}上阵</button>`}` : a.place === "office"
      ? `<button class="btn" data-move="lounge" data-id="${esc(a.id)}">${icon("sofa")}去休息室</button>` : `<button class="btn primary" data-move="office" data-id="${esc(a.id)}">${icon("star")}上阵</button>`;
    part("hero", $("#hero"), `
      <div class="hero-art" style="--c:${esc(a.color)}"><div class="hero-fig ${a.lihui ? "with-lh" : ""}">${a.lihui ? lihui(a, true) : ""}${figureHTML({ ...a, state: a.state === "off" ? "break" : a.state }, "desk")}</div>
        <div class="hero-plate"><h1>${esc(a.name)}</h1><p>${esc(a.vendor || "")} · ${esc(a.desc || "")}</p>
          ${a.sealed ? sealPanel() : ""}${loginPanel(a)}${balancePanel(a)}${meterPickPanel(a)}
          <div class="row-pills">${statePill(a)}<span class="pill">${a.place === "office" ? "上阵中" : "休息室"}</span>${a.clone_of ? `<span class="pill accent">分身</span>` : ""}${quotaPill(a)}</div>
          <div class="hero-act">${act}${a.installed && !a.sealed ? (S.lead === a.id ? `<span class="pill accent">主位</span>` : `<button class="btn" data-lead="${esc(a.id)}">${icon("star")}设为主位</button>`) : ""}<a class="btn ghost" href="#quests" data-qa-go="${esc(a.id)}">${icon("quests")}任务记录</a></div>
          ${deployPanel(a) || (a.installed && (a.open.app || a.open.cli) ? `<div class="hero-act">${openBtns(a, "sm")}</div>` : "")}
          ${a.installed && a.billing !== "manual" ? `<div class="hero-act">${brainBtn(a)}${cloneBar(a)}${a.api ? `<button class="clone-chip x" data-api-x="${esc(a.id)}">解雇</button>` : ""}</div>` : ""}</div></div>
      <div class="hero-side">
        <div class="stats"><div class="stat"><div class="k">完成任务</div><div class="v">${done.length}</div></div>
          <div class="stat"><div class="k">平均用时</div><div class="v">${avg == null ? "—" : mins(avg)}</div></div>
          <div class="stat"><div class="k">${a.billing === "deepseek" ? "花掉金币" : "消耗方式"}</div><div class="v">${a.billing === "deepseek" ? money(cny) : BILLING[a.billing] || "—"}</div></div></div>
        <div class="slots-h"><h2>${icon("skills")}职能</h2><span>派活写职能名时，会按 主力 → 替补 自动挑人</span></div>
        <div class="slots">${shown.map(c => catCard(a, c, ui.openCat === c.id)).join("") || `<div class="slot-empty">还没装配职能，从下面选一个大类开始</div>`}</div>
        ${others.length ? `<div class="slots-h"><h2>${icon("plus")}装配新职能</h2><span>选一个大类，再点词条</span></div>
        <div class="cat-grid">${others.map(c => `<button class="cat-tile" data-cat="${esc(c.id)}"><span class="cat-ic">${CAT_IC[c.id] || "✨"}</span><b>${esc(c.name)}</b><small>${c.tags.length} 个词条</small></button>`).join("")}</div>` : ""}
        <div class="slots-h"><h2>${icon("clock")}最近在做</h2></div>
        <ul class="tl">${(a.acts || []).slice(0, 6).map(x => `<li><time>${esc((x.t || "").slice(0, 5))}</time><span>${esc(String(x.plain || "").replace(/\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/\*\*|`/g, ""))}</span></li>`).join("") || `<li><time></time><span class="muted">${a.billing === "manual" ? "网页版，看不到过程" : "暂时没有动态"}</span></li>`}</ul>
      </div>`);
  }
  // ---------- 大脑（模型 + 思考强度）和分身 ----------
  const short = m => String(m || "").split("/").pop().replace(/^deepseek-/, "").replace(/^claude-/, "");
  async function brainOf(id, fresh) {
    ui.brains = ui.brains || {};
    if (fresh || !ui.brains[id]) ui.brains[id] = await api("/api/brain?agent=" + encodeURIComponent(id)) || { models: [], current: {}, chosen: {} };
    return ui.brains[id];
  }
  function effOf(o) { // 当前模型、它的强度档位、现在落在哪一档
    const ch = o.chosen || {}, cur = o.current || {};
    const model = ch.model || cur.model;
    const m = (o.models || []).find(x => x.id === model);
    const effs = (m && m.efforts) || [];
    const eff = ch.effort || cur.effort || (m && m.default) || effs[Math.floor((effs.length - 1) / 2)];
    return { ch, cur, model, m, effs, eff };
  }
  // 角色卡上的大脑按钮：像 GPT 那样一颗小胶囊「GPT-6.1-Sol 中 ⌄」
  function brainBtn(a) {
    const b = a.brain; if (!b) return "";
    return `<button class="brain-btn ${b.set ? "set" : ""}" data-bmenu="${esc(a.id)}" ${b.switch ? "" : "disabled"}><b>${esc(b.name || "默认")}</b>${b.effort_name ? `<em>${esc(b.effort_name)}</em>` : ""}${b.switch ? icon("down") : ""}</button>`;
  }
  function cloneBar(a) {
    if (a.clone_of) return `<a class="clone-chip" href="#hero/${encodeURIComponent(a.clone_of)}" title="回到本体">${avatar(A(a.clone_of), 20)}本体</a><button class="clone-chip x" data-clone-x="${esc(a.id)}">解散</button>`;
    const kids = S.agents.filter(x => x.clone_of === a.id);
    return kids.map(k => `<a class="clone-chip" href="#hero/${encodeURIComponent(k.id)}" title="${esc(k.name)} · ${esc((k.brain && k.brain.label) || "")}">${avatar(k, 20)}${esc(k.abbr)}</a>`).join("")
      + `<button class="clone-chip cl-add" data-clone-new="${esc(a.id)}" title="开个分身：同一个外壳换个大脑，并行干活">${icon("plus")}分身</button>`;
  }
  // 弹层：上面是强度 + 模型（点开换模型），下面是胶囊拖动条
  async function brainMenu(anchor, a, view) {
    const under = anchor.closest("#pop");
    if (under && !under.classList.contains("bp")) { $("#pop-under") && $("#pop-under").remove(); under.id = "pop-under"; } // 人物小卡留着，模型选择叠在上面
    else closePop();
    const o = await brainOf(a.id, true);
    const pop = document.createElement("div"); pop.className = "pop bp"; pop.id = "pop"; pop.dataset.agent = "brain:" + a.id;
    document.body.appendChild(pop);
    const nm = e => (o.names || {})[e] || e || "";
    const brainPath = "/api/brain?agent=" + encodeURIComponent(a.id);
    let modelView = false;
    const draw = (v, q = "") => {
      modelView = v === "models";
      const { ch, cur, m, model, effs, eff } = effOf(o);
      if (v === "models") {
        const ms = (o.models || []).filter(x => !q || (x.id + " " + (x.name || "")).toLowerCase().includes(q));
        const groups = {}; ms.forEach(x => (groups[x.group || (x.id.includes("/") ? x.id.split("/")[0] : "")] ||= []).push(x));
        pop.innerHTML = `<div class="bp-nav">${view === "models" ? "" : `<button data-bpback>${icon("chev", "flip")}</button>`}<b>${view === "models" ? `${esc(a.name)} 的模型` : "模型"}</b><button data-bfresh title="重新识别本机模型" ${o.detecting ? "disabled" : ""}>${o.detecting ? "识别中…" : "刷新"}</button></div>
          ${(o.models || []).length > 8 ? `<label class="search bp-q">${icon("search")}<input placeholder="搜模型" value="${esc(q)}"></label>` : ""}
          <div class="dd-list">${q ? "" : `<button class="dd-it ${ch.model ? "" : "on"}" data-bm=""><b>默认</b><small>${esc(cur.model ? short(cur.model) : "跟随它自己")}</small></button>`}
          ${Object.entries(groups).map(([g, xs]) => (g ? `<div class="dd-g">${esc(g)}</div>` : "") + xs.map(x => `<button class="dd-it ${ch.model === x.id ? "on" : ""}" data-bm="${esc(x.id)}"><b>${esc(x.group ? x.name : g ? String(x.name || x.id).replace(g + "/", "") : x.name || x.id)}</b></button>`).join("")).join("") || (o.free ? "" : `<p class="small muted" style="padding:8px">没找到</p>`)}</div>
          ${o.free ? `<form class="bp-free" data-bpfree><input placeholder="输入模型 ID" value="${esc(ch.model || "")}"><button class="btn sm primary">用这个</button></form>` : ""}`;
        const inp = pop.querySelector(".bp-q input"); if (inp) { inp.oninput = () => { const v2 = inp.value; draw("models", v2.trim().toLowerCase()); const n = pop.querySelector(".bp-q input"); n.focus(); n.setSelectionRange(v2.length, v2.length); }; if (!q) inp.focus(); }
      } else {
        const i = Math.max(0, effs.indexOf(eff));
        pop.innerHTML = `<div class="bp-top"><span class="bp-ic">${icon("bolt")}</span><button class="bp-head" data-bpmodels><b>${esc(nm(eff) || "—")}</b><span>${esc((m && m.name) || short(model) || "默认")} ${icon("chev")}</span></button>
            ${ch.effort ? `<button class="bp-reset" data-be="">默认</button>` : ""}</div>
          ${effs.length > 1 ? `<div class="slide" data-cap="${esc(a.id)}" data-effs="${esc(effs.join(","))}" style="--n:${effs.length};--i:${i}"><div class="sl-fill"></div>${effs.map((e, k) => `<i style="--k:${k}"></i>`).join("")}<div class="sl-thumb"></div></div>` : `<p class="small muted bp-none">这个模型没有思考档位</p>`}`;
      }
      if (!anchor.isConnected) anchor = $$("[data-bmenu]").find(x => x.dataset.bmenu === a.id) || anchor; // 页面刚重画过，按钮换了一个
      const r = anchor.getBoundingClientRect();
      pop.style.left = Math.max(12, Math.min(r.left, innerWidth - pop.offsetWidth - 12)) + "px";
      pop.style.top = (r.bottom + 6 + pop.offsetHeight > innerHeight - 12 ? Math.max(12, r.top - 6 - pop.offsetHeight) : r.bottom + 6) + "px";
    };
    async function syncModels(result) {
      for (let i = 0; result && result.detecting && i < 18; i++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        if ($("#pop") !== pop) return;
        result = await api(brainPath);
      }
      if ($("#pop") !== pop) return;
      if (result) Object.assign(o, result, { chosen: o.chosen });
      o.detecting = false;
      if (modelView) {
        const input = pop.querySelector(".bp-free input");
        const draft = input?.value;
        const editing = input && document.activeElement === input;
        draw("models", (pop.querySelector(".bp-q input")?.value || "").trim().toLowerCase());
        const next = pop.querySelector(".bp-free input");
        if (next && draft !== undefined) {
          next.value = draft;
          if (editing) next.focus();
        }
      }
    }
    pop.redraw = draw;
    draw(view || "main");
    if (o.detecting) void syncModels(o);
    pop.addEventListener("submit", async e => { // 自己填模型名（命令行有 --model 但没列可选值的 agent）
      e.preventDefault(); const v = e.target.querySelector("input").value.trim();
      if (await setBrain(a, { model: v })) draw("main");
    });
    pop.addEventListener("click", async e => {
      if (e.target.closest("[data-bpmodels]")) return draw("models");
      if (e.target.closest("[data-bpback]")) return draw("main");
      const it = e.target.closest("[data-bm]"), be = e.target.closest("[data-be]"), fr = e.target.closest("[data-bfresh]");
      if (it && await setBrain(a, { model: it.dataset.bm })) view === "models" ? closePop() : draw("main");
      if (be && await setBrain(a, { effort: "" })) draw("main");
      if (fr) {
        o.detecting = fr.disabled = true;
        fr.textContent = "识别中…";
        await syncModels(await api(brainPath + "&fresh=1"));
      }
    });
  }
  async function setBrain(a, patch) {
    const o = await brainOf(a.id);
    const b = { ...(o.chosen || {}), ...patch };
    if (patch.model !== undefined) { // 换模型：新模型不支持原来的强度就去掉
      const m = (o.models || []).find(x => x.id === (b.model || (o.current || {}).model));
      if (b.effort && m && !m.efforts.includes(b.effort)) delete b.effort;
    }
    Object.keys(b).forEach(k => { if (!b[k]) delete b[k]; });
    const saved = await api("/api/brain", { agent: a.id, ...b });
    if (!saved) return false;
    o.chosen = b;
    const e = effOf(o);
    a.brain = { ...(a.brain || {}), set: !!(b.model || b.effort), name: (e.m && e.m.name) || short(e.model) || "默认", effort_name: (o.names || {})[e.eff] || e.eff || "" };
    a.brain.model = e.model; a.brain.effort = e.eff || null;
    painted.hero = null; if (route.page === "hero") pHero(); else if (route.page === "base") pTeam();
    return true;
  }
  // 拖动条：按住拖，松手吸附到最近一档
  let capDrag = null;
  const capIndex = (el, x) => { const r = el.getBoundingClientRect(), n = +getComputedStyle(el).getPropertyValue("--n"); return Math.max(0, Math.min(n - 1, Math.round((x - r.left - 17) / Math.max(1, r.width - 34) * (n - 1)))); };
  document.addEventListener("pointerdown", e => {
    const c = e.target.closest(".slide"); if (!c) return;
    e.preventDefault(); c.setPointerCapture(e.pointerId);
    capDrag = { el: c, i: capIndex(c, e.clientX) }; c.classList.add("drag"); capShow(c, capDrag.i);
  });
  document.addEventListener("pointermove", e => { if (!capDrag) return; const i = capIndex(capDrag.el, e.clientX); if (i !== capDrag.i) { capDrag.i = i; capShow(capDrag.el, i); } });
  document.addEventListener("pointerup", async () => {
    if (!capDrag) return;
    const { el, i } = capDrag; capDrag = null; el.classList.remove("drag");
    const a = A(el.dataset.cap), pop = $("#pop");
    await setBrain(a, { effort: el.dataset.effs.split(",")[i] });
    if (pop && pop.redraw) pop.redraw("main");
  });
  function capShow(el, i) { // 拖的时候顶上的字跟着变
    el.style.setProperty("--i", i);
    const e = el.dataset.effs.split(",")[i], o = (ui.brains || {})[el.dataset.cap] || {}, h = $("#pop .bp-head b");
    if (h) h.textContent = (o.names || {})[e] || e;
  }
  document.addEventListener("click", async e => {
    const bm = e.target.closest("[data-bmenu]"), cn = e.target.closest("[data-clone-new]"), cx = e.target.closest("[data-clone-x]"), ax = e.target.closest("[data-api-x]");
    if (!bm && !cn && !cx && !ax) return;
    if (ax) {
      e.preventDefault(); e.stopPropagation();
      const a = A(ax.dataset.apiX);
      if (await askBox(`解雇 ${a.name}？`, "它和它的分身会离开队伍；供应商账户不动", "解雇", true) && await api("/api/api-agent/remove", { agent: a.id })) { toast(`${a.name} 离开了`, "team"); location.hash = "#base"; }
      return;
    }
    e.preventDefault(); e.stopPropagation();
    if (bm) {
      const a = A(bm.dataset.bmenu), k = "brain:" + a.id;
      if (ui.qcClosed && ui.qcClosed.id === k && Date.now() - ui.qcClosed.t < 500) return (ui.qcClosed = null);
      return brainMenu(bm, a, bm.dataset.bview);
    }
    if (cn) {
      const a = A(cn.dataset.cloneNew), r = await api("/api/clone", { base: a.id });
      if (r && r.id) { toast(`${a.name} 分身成功！`, "star"); if (route.page === "hero") setTimeout(() => (location.hash = "#hero/" + encodeURIComponent(r.id)), 300); else if (route.page === "base") { ui.newClone = r.id; painted.team = null; pTeam(); } }
    } else if (cx) {
      const a = A(cx.dataset.cloneX);
      if (!(await askBox(`解散 ${a.name}？`, "它的工位、职能和大脑设置会一起清掉", "解散", true))) return;
      if (await api("/api/clone/remove", { agent: a.id })) { toast(`${a.name} 解散了`, "team"); if (route.page === "hero") location.hash = "#hero/" + encodeURIComponent(a.clone_of); }
    }
  }, true);

  // 改职能：本地立刻生效（不等服务器），后台再同步；同步期间服务推来的旧数据不覆盖
  function setJobs(a, changes) {
    for (const [k, v] of Object.entries(changes)) { if (v) a.jobs[k] = v; else delete a.jobs[k]; }
    ui.lock = { id: a.id, jobs: { ...a.jobs }, until: Date.now() + 2500 };
    painted.hero = null; pHero();
    Promise.all(Object.entries(changes).map(([key, level]) => api("/api/assign", { agent: a.id, key, level: level || "clear" })));
  }
  function catCard(a, c, open) {
    const jobs = a.jobs || {}, whole = jobs["cat:" + c.id];
    const tags = c.tags.map(t => {
      const own = jobs["tag:" + t], eff = own || whole;
      const st = own ? own : whole ? "inherit" : "none";
      if (!open && !own && !whole) return "";
      const holders = S.agents.filter(x => x.id !== a.id && (x.jobs["tag:" + t] === "prefer" || (!x.jobs["tag:" + t] && x.jobs["cat:" + c.id] === "prefer")));
      return `<button class="tchip ${st} ${eff || ""}" data-tag="${esc(t)}" data-cat="${esc(c.id)}" title="${holders.length ? "主力还有：" + esc(holders.map(h => h.name).join("、")) : ""}">
        ${eff === "prefer" ? icon("star") : eff === "ok" ? icon("sub") : eff === "avoid" ? icon("ban") : icon("plus")}${esc(t)}${st === "inherit" ? "<em>整类</em>" : ""}</button>`;
    }).join("");
    return `<div class="slot ${open ? "open" : ""}" data-cat="${esc(c.id)}"><div class="slot-h"><span class="cat-ic">${CAT_IC[c.id] || "✨"}</span><b>${esc(c.name)}</b>
      <div class="seg whole">${[["", "单选词条"], ["prefer", "整类装配"]].map(([v, t]) => `<button class="${(whole ? "prefer" : "") === v ? "on" : ""}" data-whole="${v}" data-cat="${esc(c.id)}">${t}</button>`).join("")}</div>
      <button class="btn sm ghost" data-clear="${esc(c.id)}" title="卸下这一类的所有词条">清空</button>
      <button class="ib" data-toggle="${esc(c.id)}" title="${open ? "收起" : "展开全部词条"}">${icon(open ? "collapse" : "down")}</button></div>
      <div class="tchips">${tags || `<span class="small muted">点右边 ▾ 展开，选具体词条</span>`}</div>
      ${open ? `<p class="small muted hint">点词条切换：未装备 → 主力 → 替补${whole ? " → 禁用（整类里排除这一项）" : ""} → 未装备</p>` : ""}</div>`;
  }
  document.addEventListener("click", async e => {
    if (route.page !== "hero") return;
    const a = A(route.id);
    const tile = e.target.closest(".cat-tile"), tg = e.target.closest("[data-toggle]"), wh = e.target.closest("[data-whole]"), tc = e.target.closest(".tchip"), qa = e.target.closest("[data-qa-go]");
    if (qa) { ui.qAgent = qa.dataset.qaGo; return; }
    if (tile) { ui.openCat = tile.dataset.cat; painted.hero = null; await pHero(); $(`.slot[data-cat="${CSS.escape(tile.dataset.cat)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" }); return; }
    if (tg) { ui.openCat = ui.openCat === tg.dataset.toggle ? null : tg.dataset.toggle; painted.hero = null; pHero(); return; }
    const cl = e.target.closest("[data-clear]");
    if (wh) { const v = wh.dataset.whole; ui.openCat = wh.dataset.cat; setJobs(a, { ["cat:" + wh.dataset.cat]: v || null }); return; }
    if (cl) {
      const c = CAT.categories.find(x => x.id === cl.dataset.clear);
      const ch = { ["cat:" + c.id]: null }; c.tags.forEach(t => { if (a.jobs["tag:" + t]) ch["tag:" + t] = null; });
      ui.openCat = c.id; setJobs(a, ch); toast(`已清空「${c.name}」`, "skills"); return;
    }
    if (tc) {
      const t = tc.dataset.tag, whole = a.jobs["cat:" + tc.dataset.cat], own = a.jobs["tag:" + t];
      const order = whole ? [undefined, "prefer", "ok", "avoid"] : [undefined, "prefer", "ok"];
      const next = order[(order.indexOf(own) + 1) % order.length];
      ui.openCat = tc.dataset.cat;
      setJobs(a, { ["tag:" + t]: next || null });
    }
  });

  // ---------- 任务 ----------
  // ---------- 办公室 ----------
  // 每个在用 agentbus 的 agent 一间办公室（Claude 办公室、GPT 办公室…）。里面一个对话窗口一组（组名 = 那个窗口的名字，带最后使用时间）；
  // 每间有自己的主题（全景背景 + 长条共用桌）和战备预设组（这位主位派活时从哪些队员里挑、各自主力干什么）。
  const themeOf = o => (S.art.themes || []).find(t => t.name === o.theme) || (S.art.themes || [])[0] || null;
  const ago = t => {
    if (!t) return "—";
    const m = Math.round((Date.now() / 1000 - t) / 60), d = new Date(t * 1000);
    return m < 1 ? "刚刚" : m < 60 ? `${m} 分钟前` : m < 720 ? `${Math.round(m / 60)} 小时前` : `${d.getMonth() + 1}-${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  };
  const groupName = g => g.direct ? "直接在用" : g.title;
  const groupIds = (o, g) => { const ids = g.active ? [...g.members] : [o.agent, ...g.workers]; return [...new Set(ids)].sort((x, y) => (x === o.agent ? -1 : y === o.agent ? 1 : 0)).slice(0, 6); };
  // 一组人坐在主题长桌后面：只露出人（立绘格 y 150～768），前面一张拉长的共用桌
  function deskRow(o, g, w) {
    const t = themeOf(o), ids = groupIds(o, g);
    const fig = id => {
      const a = A(id), st = g.active ? a.state : "off", cell = st === "working" || st === "queued" ? 0 : st === "off" ? 2 : 1;
      return a.char ? `<i class="dr-f ${g.active && st === "working" ? "w" : ""}" style="background-image:url(${esc(a.char)});background-position:${cell * 50}% 36.9%" title="${esc(a.name)} · ${esc((STATE[st] || {}).t || "")}"></i>`
        : `<span class="dr-a">${avatar(a, Math.round(w * .7))}</span>`;
    };
    const v = t && t.desk_view, dim = (t && t.desk_dim) || [1536, 1024];
    const desk = t && v ? `<div class="dr-desk" style="background-image:url(${esc(t.desk)});background-size:${dim[0] / v[2] * 100}% ${dim[1] / v[3] * 100}%;background-position:${v[0] / (dim[0] - v[2]) * 100}% ${v[1] / (dim[1] - v[3]) * 100}%"></div>` : "";
    return `<div class="drow" style="--w:${w}px">${ids.map(fig).join("")}${desk}</div>`;
  }
  const sceneBg = o => { const t = themeOf(o); return t ? `style="background-image:url(${esc(t.bg)})"` : ""; };
  function pOffice() {
    const list = S.offices || [];
    if (route.id) return pOfficeOne(list.find(o => o.id === route.id));
    shell(`<div class="head"><div><h1>基地</h1></div>${teamNav()}</div><p class="page-note">每个在用 agentbus 的 agent 一间办公室。同一个 agent 开了几个对话窗口，里面就分几组；每间有自己的战备预设组，点进去调。</p><div id="offs"></div>`);
    part("offs", $("#offs"), list.length ? `<div class="offgrid">${list.map(o => {
      const act = o.groups.filter(g => g.active), show = act[0] || o.groups[0];
      return `<a class="card offc ${o.active ? "on" : ""}" href="#office/${encodeURIComponent(o.id)}">
        <div class="off-scene" ${sceneBg(o)}>${show ? deskRow(o, show, 66) : ""}<span class="off-th">${esc(o.theme || "")}</span></div>
        <div class="offc-h">${avatar(A(o.agent), 36)}<div><b>${esc(o.name)}</b><span>${act.length ? `${act.length} 个窗口在干活` : "现在没人"} · 近 7 天 ${o.groups.length} 个窗口</span></div>${icon("chev")}</div>
        <div class="offc-f">今天派活 ${o.today} 单 · 战备 ${o.lineup.office.length} 人${o.lineup.custom ? "（已调整）" : ""}</div></a>`;
    }).join("")}</div>` : `<div class="card"><div class="empty"><div class="big">${icon("office")}</div>现在没有 agent 在用 agentbus<br><span class="small">在桌面端接入 agentbus，就能在这里查看各个工作窗口</span></div></div>`);
    // 新手入口：把 agentbus 接进各个 agent（注册 MCP），装一次，以后每个新对话都会在悬浮窗问要不要接入
    const can = S.agents.filter(a => a.installed && !a.sealed && !a.api && !a.clone_of && a.billing !== "manual" && ["codex", "opencode", "zcode", "gemini", "codebuddy", "qwen", "kimi", "cursor"].includes(a.id));
    const mode = (S.settings || {}).auto_join || "ask";
    if (!$("#join-card")) $("#offs").insertAdjacentHTML("afterend", `<div class="card" id="join-card" style="margin-top:16px"></div>`);
    part("joincard", $("#join-card"), `<div class="card-h"><h2>让 agent 接入 agentbus</h2></div><div class="card-b">
      <p class="small muted" style="margin:0 0 10px">每个 agent 点一次就行。接好以后，你在它里面开新对话，悬浮窗会问这个窗口要不要接入 bus，不用每次先说“接入 agentbus”。</p>
      <div class="jc-row">${can.map(a => `<button class="btn sm" data-join-agent="${esc(a.id)}">${avatar(a, 20)}接入 ${esc(a.name)}</button>`).join("")}</div>
      <label class="lu-sel" style="margin-top:12px">新对话<select data-autojoin>${[["ask", "每次问我"], ["always", "总是自动接入"], ["never", "从不（要用时自己说）"]].map(([k, t]) => `<option value="${k}" ${mode === k ? "selected" : ""}>${t}</option>`).join("")}</select></label></div>`);
  }
  function lineupHTML(o) {
    const L = o.lineup, cats = CAT ? CAT.categories : [];
    // 主力可以是大类（cat:视觉设计）也可以是具体岗位（tag:录屏）：具体岗位也列进下拉框
    const prefer = id => { const j = (L.jobs || {})[id] || {}; const k = Object.keys(j).find(x => j[x] === "prefer" && x.startsWith("cat:")) || Object.keys(j).find(x => j[x] === "prefer"); return k || ""; };
    const pool = S.agents.filter(a => a.installed && a.billing !== "manual" && a.id !== "claude" && a.clone_of !== "claude" && !L.office.includes(a.id));
    const rows = L.office.map(id => { const a = A(id); return `<div class="lu-r">${avatar(a, 34)}<div><b>${esc(a.name)}</b><span>${esc(a.vendor || "")}${a.brain && a.brain.label ? " · " + esc(a.brain.label) : ""}</span></div>
      <label class="lu-sel">主力<select data-lu-prefer="${esc(id)}"><option value="">—</option>${prefer(id).startsWith("tag:") ? `<option value="${esc(prefer(id))}" selected>${esc(prefer(id).slice(4))}</option>` : ""}${cats.map(c => `<option value="cat:${esc(c.id)}" ${prefer(id) === "cat:" + c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select></label>
      <button class="ib" data-lu-x="${esc(id)}" title="从这间办公室的战备里拿掉">${icon("close")}</button></div>`; }).join("");
    return `<div class="card-h"><h2>战备预设组</h2><span class="pill ${L.custom ? "accent" : ""}">${L.custom ? "已调整" : "跟项目阵容一样"}</span>
        ${L.custom ? `<button class="btn sm ghost" data-lu-reset style="margin-left:auto">恢复默认</button>` : ""}</div>
      <div class="card-b"><p class="small muted" style="margin:0 0 10px">${esc(A(o.agent).name)} 派活、按岗位自动挑人时只从这里挑。最多 6 位。</p>${rows || `<div class="empty">还没有队员</div>`}
        ${L.office.length < 6 && pool.length ? `<label class="lu-add">${icon("plus")}<select data-lu-add><option value="">添加队员…</option>${pool.map(a => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join("")}</select></label>` : ""}</div>`;
  }
  // 技能：装到这间办公室（这位主位派活都带上），或者装到某个窗口的项目文件夹（在那个文件夹里派活都带上）
  const packName = id => { const p = (S.packs || []).find(x => x.id === id); return p ? `${p.name}${p.version ? " v" + p.version : ""}` : id.split("/").pop(); };
  const mountsOf = q => (S.pack_mounts || []).filter(m => Object.entries(q).every(([k, v]) => m[k] === v)).map(m => m.pack);
  const packIcon = id => { const p = (S.packs || []).find(x => x.id === id); return p && p.kind === "skill" ? "🧩" : "📦"; };
  function packsHTML(o) {
    const on = mountsOf({ office: o.id }), dirs = [...new Set(o.groups.map(g => g.cwd).filter(Boolean))];
    const rows = on.map(id => `<div class="pk"><span>${packIcon(id)}</span><b>${esc(packName(id))}</b><em>整间办公室</em><button class="ib" data-pk-off="${esc(id)}" data-pk-office="${esc(o.id)}" title="卸下">${icon("close")}</button></div>`).join("")
      + dirs.map(d => mountsOf({ dir: d }).map(id => `<div class="pk"><span>${packIcon(id)}</span><b>${esc(packName(id))}</b><em title="${esc(d)}">${esc(d.split("/").pop())}</em><button class="ib" data-pk-off="${esc(id)}" data-pk-dir="${esc(d)}" title="卸下">${icon("close")}</button></div>`).join("")).join("");
    return `<div class="card-h"><h2>技能</h2></div><div class="card-b">
      <button class="btn primary pk-big" data-pk-open="${esc(o.id)}">${icon("plus")}装技能</button>
      <p class="small muted" style="margin:10px 0 4px">装到整间办公室：${esc(A(o.agent).name)} 派活都会带上；也可以只装到某个窗口的项目文件夹。</p>
      ${rows || `<div class="empty small">还没装</div>`}</div>`;
  }
  // 装技能 的弹窗：先选装到哪，再从经验库里挑（能搜）
  function packPicker(o) {
    const dirs = [...new Set(o.groups.map(g => g.cwd).filter(Boolean))];
    const st = { target: JSON.stringify({ office: o.id }), q: "" };
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal pkm"><div class="pkm-h"><h2>给 ${esc(o.name)} 装技能</h2><button class="ib" data-pkm-x>${icon("close")}</button></div>
      <div class="pkm-bar"><label class="lu-sel">装到<select data-pkm-target><option value='${esc(JSON.stringify({ office: o.id }))}'>整间办公室（${esc(A(o.agent).name)} 派活都带上）</option>
        ${dirs.map(d => `<option value='${esc(JSON.stringify({ dir: d }))}'>📁 ${esc(d.split("/").pop())}（只在这个文件夹里）</option>`).join("")}</select></label>
        <label class="search">${icon("search")}<input data-pkm-q placeholder="搜名字或说明"></label></div><div class="pkm-list"></div></div></div>`;
    const draw = () => {
      const t = JSON.parse(st.target), q = st.q.toLowerCase(), have = new Set(mountsOf(t));
      const items = (S.packs || []).filter(p => !q || (p.name + " " + (p.desc || "")).toLowerCase().includes(q));
      const groups = [...["GPT", "通用"].map(w => [`${w} 的 Skill`, items.filter(p => p.kind === "skill" && p.owner === w)])];
      $(".pkm-list").innerHTML = groups.filter(([, l]) => l.length).map(([h, l]) => `<div class="pkm-g">${esc(h)}<span>${l.length}</span></div>` + l.map(p => `<div class="pkm-r">
          <span class="pkm-i">${p.kind === "skill" ? "🧩" : "📦"}</span><div><b>${esc(p.name)}${p.version ? " v" + esc(p.version) : ""}</b><span>${esc(p.desc || "")}</span></div>
          ${have.has(p.id) ? `<button class="btn sm ghost" data-pkm-off="${esc(p.id)}">已装 · 卸下</button>` : `<button class="btn sm primary" data-pkm-on="${esc(p.id)}">装上</button>`}</div>`).join("")).join("")
        || `<div class="empty">没找到</div>`;
    };
    draw();
    const close = () => ($("#layer").innerHTML = "");
    $("#sheet-bg").onclick = async e => {
      if (e.target.id === "sheet-bg" || e.target.closest("[data-pkm-x]")) return close();
      const on = e.target.closest("[data-pkm-on]"), off = e.target.closest("[data-pkm-off]");
      if (on || off) {
        await api("/api/pack/mount", { ...JSON.parse(st.target), pack: (on || off).dataset[on ? "pkmOn" : "pkmOff"], on: !!on });
        if (on) toast("装好了，派活时会带上", "star");
        setTimeout(draw, 600);
      }
    };
    $("[data-pkm-target]").onchange = e => { st.target = e.target.value; draw(); };
    $("[data-pkm-q]").oninput = e => { st.q = e.target.value; draw(); };
  }
  function pOfficeOne(o) {
    ui.officeView ??= (() => { try { return localStorage.getItem("officeView") || "cards"; } catch { return "cards"; } })();
    shell(`<div class="head"><div><a class="back-lnk" href="#office">${icon("chev", "flip")}全部办公室</a><h1 id="of-t"></h1><p id="of-p"></p></div><div class="act" id="of-act"></div></div>
      <div class="of-grid"><div id="of-g"></div><div class="of-side"><div class="card" id="of-lu"></div><div class="card" id="of-pk"></div></div></div>`);
    if (!o) { part("of-t", $("#of-t"), "办公室"); part("of-g", $("#of-g"), `<div class="card"><div class="empty"><div class="big">${icon("office")}</div>这间办公室近 7 天没人用</div></div>`); return; }
    part("of-t", $("#of-t"), esc(o.name));
    part("of-p", $("#of-p"), `${o.groups.filter(g => g.active).length} 个窗口在干活 · 近 7 天 ${o.groups.length} 个窗口 · 今天派活 ${o.today} 单`);
    part("of-act", $("#of-act"), `<label class="lu-sel">主题<select data-theme-sel="${esc(o.id)}">${(S.art.themes || []).map(t => `<option ${t.name === o.theme ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select></label>
      <div class="seg">${[["cards", "卡片"], ["list", "列表"]].map(([k, t]) => `<button class="${ui.officeView === k ? "on" : ""}" data-oview="${k}">${t}</button>`).join("")}</div>`);
    part("of-lu", $("#of-lu"), lineupHTML(o));
    part("of-pk", $("#of-pk"), packsHTML(o));
    const status = g => g.active ? `<span class="pill hp">在干活</span>` : `<span class="pill">${ago(g.last)}</span>`;
    part("of-g", $("#of-g"), ui.officeView === "list"
      ? `<div class="card ogl"><div class="ogl-h"><span></span><span>窗口</span><span>最后使用</span><span>谁在里面</span><span>派活</span><span></span></div>${o.groups.map(g => `<div class="ogl-r ${g.active ? "on" : ""}">
          <i class="dot"></i><b title="${esc(groupName(g))}">${esc(groupName(g))}</b><span>${g.active ? "现在" : ago(g.last)}</span>
          <span class="avs">${groupIds(o, g).map(id => avatar(A(id), 22)).join("")}</span><span>${g.jobs} 单</span>${status(g)}</div>`).join("")}</div>`
      : `<div class="ogcards">${o.groups.map(g => {
          const rows = g.active ? groupIds(o, g).map(id => { const a = A(id), r = S.running.find(x => x.agent === id && x.room === g.id);
            const act = r ? (r.queued ? "排队：" + r.queued : r.task) : a.state === "working" ? ((a.acts[0] || {}).plain || "在干活") : id === o.agent && g.members.length > 1 ? "等队员交活" : (STATE[a.state] || {}).t;
            return `<div class="ogr">${avatar(a, 26)}<div><b>${esc(a.name)}</b><span>${esc(act || "")}</span></div>${r ? `<span class="pill hp"><span data-since="${r.start}"></span></span>` : ""}</div>`; }).join("") : "";
          return `<div class="card ogcard ${g.active ? "on" : ""}"><div class="og-scene" ${sceneBg(o)}>${deskRow(o, g, 70)}</div>
            <div class="card-h"><h2 title="${esc(groupName(g))}">${esc(groupName(g))}</h2>${status(g)}</div>
            <div class="card-b"><div class="small muted">最后使用 ${g.active ? "现在" : ago(g.last)} · 派活 ${g.jobs} 单${g.cwd ? ` · ${esc(g.cwd.split("/").pop())}${mountsOf({ dir: g.cwd }).length ? "（装了技能）" : ""}` : ""}</div>${rows}</div></div>`;
        }).join("")}</div>`);
  }
  document.addEventListener("click", async e => {
    if (route.page !== "office") return;
    const v = e.target.closest("[data-oview]");
    if (v) { ui.officeView = v.dataset.oview; try { localStorage.setItem("officeView", ui.officeView); } catch {} painted["of-act"] = painted["of-g"] = null; return pOffice(); }
    const po = e.target.closest("[data-pk-open]");
    if (po) return packPicker((S.offices || []).find(y => y.id === po.dataset.pkOpen));
    const x = e.target.closest("[data-lu-x]"), o = (S.offices || []).find(y => y.id === route.id);
    if (x && o) await api("/api/office/lineup", { office: o.id, members: o.lineup.office.filter(id => id !== x.dataset.luX) });
    if (e.target.closest("[data-lu-reset]") && o && await api("/api/office/lineup", { office: o.id, reset: true })) toast("恢复成默认阵容了", "team");
    const pk = e.target.closest("[data-pk-off]");
    if (pk && await api("/api/pack/mount", { pack: pk.dataset.pkOff, office: pk.dataset.pkOffice || undefined, dir: pk.dataset.pkDir || undefined, on: false })) toast("技能卸下了", "close");
  });
  document.addEventListener("click", async e => {
    const b = e.target.closest("[data-join-agent]"); if (!b) return;
    const r = await api("/api/connect-lead", { agent: b.dataset.joinAgent });
    if (!r) return;
    if (r.manual) {
      $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal"><h2>接入 ${esc(r.name)}</h2><p class="muted small">${esc(r.name)} 不支持一键接入。${esc(r.where)}：</p><pre class="cmd">${esc(r.snippet)}</pre><div style="text-align:right"><button class="btn primary" data-jc-x>好</button></div></div></div>`;
      $("#sheet-bg").onclick = ev => { if (ev.target.id === "sheet-bg" || ev.target.closest("[data-jc-x]")) $("#layer").innerHTML = ""; };
    } else toast(r.already ? `${r.name} 早就接好了` : `${r.name} 接好了，下次开新对话就会问你`, "check");
  });
  // Updates are run by the native main window. Polling also reconnects after closing and reopening it.
  const updText = (zh,en) => window.I18N?.lang === "en" ? en : zh;
  const nativeUpdates = () => !!(S?.settings?.in_app_update && window.__TAURI__?.core?.invoke);
  let upd = {phase:"idle"}, updTimer, updStarting = false;
  function updateActions(info) {
    const manual = '<button class="btn sm" data-updgo="'+esc(info.url || "")+'">'+updText("去下载","Download")+'</button>';
    if (!nativeUpdates()) return manual;
    return `<div class="row-end" data-upgrade="${esc(info.latest)}" data-notr>${updateControls(info.latest, manual)}</div>`;
  }
  function updateControls(version, manual) {
    const t=updText, mb=n=>(n/1048576).toFixed(1);
    const text = {
      checking:t("正在检查更新…","Checking for updates…"),
      downloading:t("正在下载","Downloading")+" "+mb(upd.bytes||0)+(upd.total?" / "+mb(upd.total):"")+" MB",
      verifying:t("正在验证签名…","Verifying signature…"),
      preparing:t("正在确认工单状态…","Checking jobs…"),
      waiting:t("工单结束后自动安装","Waiting for all jobs to finish"),
      installing:t("正在安装，完成后自动重启…","Installing and restarting…"),
      signature:t("签名校验未通过，已停止更新","Invalid signature. Update stopped."),
      service:t("未能确认服务状态，已停止更新","Could not confirm service status."),
      stale:t("版本已变化，请重新检查","Release changed. Check again."),
      manifest:t("未获取到更新清单","Update manifest unavailable."),
      network:t("下载失败，请检查网络","Download failed. Check your connection."),
      install:t("安装未完成，请检查权限或手动下载","Check permissions or download manually."),
      manual:t("当前安装方式需要手动更新","Manual update required.")
    }[upd.phase];
    const msg=text?`<span class="small muted" role="status">${esc(text)}</span>`:"";
    if (upd.busy || updStarting) return msg+(upd.phase==="waiting"?`<button class="btn sm" data-upgrade-cancel>${t("稍后再说","Later")}</button>`:"");
    const start=`<button class="btn sm primary" data-upgrade-start="${esc(version)}">${text?t("重试","Retry"):t("立即更新","Update now")}</button>`;
    return msg+(upd.phase==="manual"?"":start)+(text?manual:"");
  }
  function showUpgrade() {
    for (const box of $$("[data-upgrade]")) {
      const url="https://github.com/baitongren166-hub/agentbus/releases/tag/v"+encodeURIComponent(box.dataset.upgrade);
      const manual='<button class="btn sm" data-updgo="'+esc(url)+'">'+updText("去下载","Download")+'</button>';
      const next=updateControls(box.dataset.upgrade,manual);
      if (box.innerHTML!==next) box.innerHTML=next;
    }
  }
  async function pollUpgrade() {
    clearTimeout(updTimer);
    try { upd=await window.__TAURI__.core.invoke("upgrade_status"); }
    catch { upd={phase:"manual"}; }
    showUpgrade();
    if (upd.busy || updStarting) updTimer=setTimeout(pollUpgrade,500);
  }
  if (window.__TAURI__?.core?.invoke) pollUpgrade();
  document.addEventListener("click", async e => { // 更新
    const button=e.target.closest("[data-upgrade-start]");
    if (button && nativeUpdates()) {
      if (upd.busy || updStarting) return;
      updStarting=true; upd={phase:"checking",busy:true}; showUpgrade();
      updTimer=setTimeout(pollUpgrade,250);
      try { await window.__TAURI__.core.invoke("upgrade_start",{version:button.dataset.upgradeStart}); }
      catch { upd={phase:"manual"}; }
      finally { updStarting=false; await pollUpgrade(); }
      return;
    }
    if (e.target.closest("[data-upgrade-cancel]") && nativeUpdates()) {
      await window.__TAURI__.core.invoke("upgrade_cancel");
      return;
    }
    const go = e.target.closest("[data-updgo]"); if (go && go.dataset.updgo) return api("/api/open-url", { url: go.dataset.updgo });
    if (e.target.closest("[data-updhide]")) { ui.updHide = true; painted.updb = null; return paint(); }
    if (!e.target.closest("[data-updcheck]")) return;
    const r = await api("/api/update?fresh=1"), box = $("#upd-res"); if (!r || !box) return;
    box.hidden = false;
    box.innerHTML = r.error ? `<span class="small muted">${esc(r.error)}</span>` : r.available
      ? `<div class="lbl"><b>有新版本 ${esc(r.latest)}（现在 ${esc(r.current)}）</b><span style="white-space:pre-wrap">${esc(r.notes || "")}</span></div>
         <div class="row-end">${updateActions(r)}</div>`
      : `<span class="small muted">已经是最新版（${esc(r.current)}）</span>`;
  });
  document.addEventListener("change", async e => {
    if (e.target.matches("[data-updrepo]")) { if (await api("/api/settings", { update_repo: e.target.value })) toast("仓库记住了，点“现在检查”试试", "check"); return; }
    if (e.target.matches("[data-chatset]")) { const k = e.target.dataset.chatset, v = k === "duty" ? e.target.value : Number(e.target.value); if (await api("/api/settings", { chat: { [k]: v } })) toast("聊天室规则改好了", "check"); return; }
    if (e.target.matches("[data-autojoin]")) { await api("/api/settings", { auto_join: e.target.value }); toast("记住了", "check"); return; }
    if (route.page !== "office") return;
    const o = (S.offices || []).find(y => y.id === route.id); if (!o) return;
    const t = e.target;
    if (t.matches("[data-lu-add]") && t.value) { await api("/api/office/lineup", { office: o.id, members: [...o.lineup.office, t.value] }); toast(`${A(t.value).name} 进了 ${o.name} 的战备`, "star"); }
    if (t.matches("[data-lu-prefer]")) await api("/api/office/lineup", { office: o.id, prefer: { [t.dataset.luPrefer]: t.value } });
    if (t.matches("[data-theme-sel]")) await api("/api/office/theme", { office: o.id, theme: t.value });
    if (t.matches("[data-pk-add]") && t.value && await api("/api/pack/mount", { ...JSON.parse(t.value), on: true })) toast("技能装好了，派活时会带上", "star");
  });

  // ---------- 聊天室 ----------
  // 像工作群一样。派活模式：@ 谁谁干活，回复自动发回群里，回复里再 @ 别人就接力（最多 4 次）；没 @ 人就交给值班的。
  // 群聊模式（头脑风暴）：主人一句话，成员按顺序挨个读群里的内容接着聊，有轮数、条数、字数、重复、跳过的限制，随时能停。
  // 上下文 = 压缩要点 + 最近的消息（8000 字以内），太长了后台自动压缩。附件：选文件 / 粘贴图片 / 拖进来，给队员的是本地完整路径。
  // 设计借鉴 agentchattr（MIT）；叫醒 agent 走 agentbus 自己的派活，不需要主位。基地右侧的小聊天框用的是同一套。
  ui.chat = { channel: (() => { try { return localStorage.getItem("chatChannel") || "大厅"; } catch { return "大厅"; } })(), data: null, files: [] };
  const mentionable = () => S.agents.filter(a => a.installed && a.billing !== "manual" && !a.sealed); // 封印的 Claude 不进聊天室
  const chatMissing = () => S.agents.filter(a => !a.installed && !a.sealed && a.billing !== "manual" && canRecruit(a)); // 装了桌面版、没命令行的也在这里
  const chatName = id => id === "user" ? "我" : id === "agentbus" ? "agentbus" : A(id).name;
  const chatText = t => esc(t).replace(/@(所有人|[\w一-龥·.-]+)/g, '<b class="at">@$1</b>').replace(/\n/g, "<br>");
  const fileHTML = f => f.image && f.path.includes("/.agentbus/chat/files/")
    ? `<a class="cf img" href="/api/chat/file?p=${encodeURIComponent(f.path)}" target="_blank" title="${esc(f.path)}"><img src="/api/chat/file?p=${encodeURIComponent(f.path)}" alt=""></a>`
    : `<span class="cf" title="${esc(f.path)}">📎 ${esc(f.name || f.path.split("/").pop())}<em>${esc(f.path)}</em></span>`;
  const msgHTML = (m, mini) => m.system ? `<div class="cm sys">${chatText(m.text)} ${AB.issueAction(m.issue)}</div>`
    : `<div class="cm ${m.frm === "user" ? "me" : ""} ${m.talk ? "talk" : ""}">${m.frm === "user" ? "" : avatar(A(m.frm), mini ? 24 : 32)}<div class="cb"><div class="cn">${esc(chatName(m.frm))}${m.talk ? `<em>群聊</em>` : ""}<span>${new Date(m.t * 1000).toTimeString().slice(0, 5)}</span></div>
        <div class="ct" data-notr>${chatText(mini ? m.text.slice(0, 300) + (m.text.length > 300 ? "…" : "") : m.text)}${(m.files || []).length ? `<div class="cfs">${m.files.map(fileHTML).join("")}</div>` : ""}</div></div></div>`;
  async function loadChat() {
    const channel = ui.chat.channel;
    const r = await fetch(`/api/chat?channel=${encodeURIComponent(channel)}`).then(x => x.json()).catch(() => null);
    if (!r || r.error || ui.chat.channel !== channel) return;
    ui.chat.data = r;
    if (route.page === "chat") paintChat();
    if (route.page === "rota") paintMiniChat();
  }
  function paintChat() {
    const d = ui.chat.data; if (!d || !$("#ch-l")) return;
    part("chl", $("#ch-l"), `<div class="ch-lh">频道<button class="ib" data-ch-new title="新建频道">${icon("plus")}</button></div>` +
      d.channels.map(c => `<button class="ch-c ${c.name === ui.chat.channel ? "on" : ""}" data-ch="${esc(c.name)}"># ${esc(c.name)}</button>`).join(""));
    const mt = d.meta || {}, u = d.usage || {}, talk = mt.mode === "talk";
    const pct = Math.min(100, Math.round((u.chars || 0) / (u.compress_at || 16000) * 100));
    const dutyTxt = !d.duty_now ? "没人回（只记录）" : `${A(d.duty_now).name}${!mt.duty || mt.duty === "auto" ? "（自动）" : ""}`;
    const rule = talk ? `你说一句，${esc((d.talk_members || []).map(x => A(x).name).join("、") || "成员")} 按顺序轮流接着聊，最多 ${mt.rounds || 2} 轮；只聊不动手，要人干活就 @ 他`
      : `@ 谁谁干活，干完把结果发回群里；没 @ 人时交给 ${esc(dutyTxt)}`;
    part("chbar", $("#ch-bar"), `<div class="chb-top"><b># ${esc(d.channel)}</b>
        <button class="chb-mode ${talk ? "talk" : ""}" data-chset title="频道设置">${talk ? "💬 群聊" : "🛠 派活"}<span>切换 ${icon("down")}</span></button>
        <span class="ch-ctx" title="给队员的上下文：压缩要点 + 最近消息（${u.budget} 字以内）；没压缩的部分到 ${u.compress_at} 字会自动压缩">上下文<i><b style="width:${pct}%"></b></i>${Math.round((u.chars || 0) / 100) / 10}k${u.compressions ? ` · 压过 ${u.compressions} 次` : ""}</span>
        <button class="btn sm ghost" data-chcompress title="把旧消息压成要点">压缩</button>
        ${d.running || d.talking ? `<button class="btn sm danger" data-chstop>⏹ 停止</button>` : ""}
        <button class="ib" data-recruit-list title="添加队员（装命令行版 / 从桌面版接上）">${icon("plus")}</button><button class="ib" data-chset title="频道设置">${icon("settings")}</button></div>
      <div class="chb-rule">${rule}</div>`);
    const ta = $("#ch-text"); if (ta) ta.placeholder = talk ? "说一句话，大家轮流接着聊…（@ 某人 = 单独给他派活）" : "@ 队员派活，比如：@GPT 帮我找三张参考图…（不 @ 就交给值班的）";
    const box = $("#ch-msgs"), near = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    if (part("chm", box, d.messages.length ? d.messages.map(m => msgHTML(m)).join("")
      : `<div class="empty"><div class="big">💬</div>还没有消息<br><span class="small">试试：@GPT 帮我找三张参考图；或者切到“群聊”问一句大家怎么看</span></div>`) && near) box.scrollTop = 1e9;
    const run = S.running.filter(r => (r.conv || "").startsWith("chat-"));
    part("chr", $("#ch-run"), (d.talking ? `<span class="pill accent">💬 群聊进行中…</span>` : "") + run.map(r => `<span class="pill hp">${avatar(A(r.agent), 16)}${esc(A(r.agent).name)} 正在处理 <span data-since="${r.start}"></span></span>`).join(""));
    part("chq", $("#ch-quick"), mentionable().map(a => `<button class="chip" data-at="${esc(a.name)}">${avatar(a, 20)}@${esc(a.name)}</button>`).join("") + `<button class="chip" data-at="所有人">@所有人</button>`);
    paintAtt();
  }
  const paintAtt = () => { const el = $("#ch-att") || $("#mc-att"); if (el) el.innerHTML = ui.chat.files.map((f, i) => `<span class="cf">${f.image ? "🖼" : "📎"} ${esc(f.name)}<button data-attx="${i}">×</button></span>`).join(""); };
  async function upload(file) { // 浏览器里拿不到文件的本地路径：先存进附件目录，再把那里的完整路径发给队员
    const r = await fetch("/api/chat/upload", { method: "POST", headers: { "X-Name": encodeURIComponent(file.name || "粘贴的图片.png") }, body: file }).then(x => x.json()).catch(() => null);
    if (r && r.path) { ui.chat.files.push(r); paintAtt(); } else toast((r && r.error) || "附件没传上", "close");
  }
  async function sendChat(fromMini) {
    const ta = $(fromMini ? "#mc-text" : "#ch-text"), text = ta.value.trim(); if (!text && !ui.chat.files.length) return;
    if (ta.dataset.sending) return;
    ta.dataset.sending = "1";
    try {
      const pop = $("#ch-pop"); if (pop) pop.hidden = true;
      const files = [...ui.chat.files];
      const r = await api("/api/chat/send", { channel: ui.chat.channel, text: text || "（附件）", files });
      if (r && r.ok) {
        if (!(r.issues && r.issues.length && !(r.jobs && r.jobs.length))) {
          if (ta.value.trim() === text) ta.value = "";
          ui.chat.files = ui.chat.files.filter(f => !files.includes(f)); paintAtt();
        }
        loadChat();
      }
    } catch {
      toast("连不上聊天室。请先刷新消息，确认内容是否已发出。", "close");
    } finally {
      delete ta.dataset.sending;
    }
  }
  function insertAt(name, fromMini) {
    const ta = $(fromMini ? "#mc-text" : "#ch-text"), v = ta.value, i = ta.selectionStart, before = v.slice(0, i).replace(/@[^\s@]*$/, "");
    ta.value = before + "@" + name + " " + v.slice(i); ta.focus(); const pop = $("#ch-pop"); if (pop) pop.hidden = true;
  }
  const chatSet = async kw => { await api("/api/chat/settings", { channel: ui.chat.channel, ...kw }); painted.chbar = null; loadChat(); };
  // 频道设置：这个频道用来派活还是群聊；派活时没 @ 人谁来回；群聊时谁参加、聊几轮
  function chatSettings() {
    const d = ui.chat.data, mt = d.meta || {}, pool = mentionable().filter(a => a.id !== "claude");
    const st = { mode: mt.mode || "work", duty: mt.duty || "auto", members: [...(mt.members || [])], rounds: Number(mt.rounds || 2) };
    const draw = () => {
      $("#cs-body").innerHTML = `
        <div class="cs-modes">${[["work", "🛠 派活", "@ 队员就是给他派活：他去干，干完把结果发回群里；他回复里 @ 别人就接力。适合布置任务。"],
          ["talk", "💬 群聊（头脑风暴）", "你说一句，几位队员按顺序读前面的内容轮流发言：补充、反驳、提建议，只聊不动手。适合讨论方案、出点子。"]]
          .map(([k, t, dsc]) => `<button class="cs-mode ${st.mode === k ? "on" : ""}" data-csmode="${k}"><b>${t}</b><span>${dsc}</span></button>`).join("")}</div>
        ${st.mode === "work" ? `<div class="cs-row"><div><b>没 @ 人时谁来回</b><span>自动 = 优先用便宜的 API 队员，没有就用主位办公室战备里的第一位（换电脑也能用）</span></div>
            <select data-csduty><option value="auto" ${st.duty === "auto" ? "selected" : ""}>自动（推荐）</option>${pool.map(a => `<option value="${esc(a.id)}" ${st.duty === a.id ? "selected" : ""}>${esc(a.name)}${a.api ? "（API）" : ""}</option>`).join("")}<option value="none" ${st.duty === "none" ? "selected" : ""}>没人回（只记录）</option></select></div>`
        : `<div class="cs-row col"><div><b>谁参加</b><span>不选 = 自动用主位办公室战备里的前 4 位。人越多、轮数越多，花的额度越多</span></div>
            <div class="cs-mem">${pool.map(a => `<button class="chip ${st.members.includes(a.id) ? "on" : ""}" data-csmem="${esc(a.id)}">${avatar(a, 20)}${esc(a.name)}</button>`).join("")}</div></div>
          <div class="cs-row"><div><b>聊几轮</b><span>每轮每人最多说一次；没人有新东西说时会提前结束</span></div>
            <div class="seg sm">${[1, 2, 3].map(n => `<button class="${st.rounds === n ? "on" : ""}" data-csround="${n}">${n} 轮</button>`).join("")}</div></div>`}
        ${chatMissing().length ? `<div class="cs-row col"><div><b>添加队员</b><span>这些队员还没有可用的命令行版，进不了聊天室；装好或从桌面版接上就能 @ 他</span></div>
            <div class="cs-mem">${chatMissing().map(a => `<button class="chip" data-recruit="${esc(a.id)}">${avatar(a, 20)}${esc(a.name)}<small>${a.deploy && a.deploy.cli && a.deploy.cli.how === "link" ? "接上命令行" : a.deploy && a.deploy.app && a.deploy.app.have ? "装命令行版" : "招募"}</small></button>`).join("")}</div></div>` : ""}
        <p class="small muted">字数、上下文、并发这些上限在 设置 → 聊天室 里调。</p>`;
    };
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal csm"><h2>频道设置 · # ${esc(d.channel)}</h2><div id="cs-body"></div>
      <div class="cs-act"><button class="btn ghost" data-csx>取消</button><button class="btn primary" data-csok>保存</button></div></div></div>`;
    draw();
    $("#sheet-bg").onclick = async e => {
      const t = e.target;
      if (t.id === "sheet-bg" || t.closest("[data-csx]")) return ($("#layer").innerHTML = "");
      const m = t.closest("[data-csmode]"); if (m) { st.mode = m.dataset.csmode; return draw(); }
      const mm = t.closest("[data-csmem]"); if (mm) { const id = mm.dataset.csmem; st.members = st.members.includes(id) ? st.members.filter(x => x !== id) : [...st.members, id]; return draw(); }
      const r = t.closest("[data-csround]"); if (r) { st.rounds = Number(r.dataset.csround); return draw(); }
      if (t.closest("[data-csok]")) { $("#layer").innerHTML = ""; await chatSet(st); toast("频道设置保存了", "check"); }
    };
    $("#sheet-bg").onchange = e => { if (e.target.matches("[data-csduty]")) st.duty = e.target.value; };
  }
  document.addEventListener("click", async e => {
    if (route.page !== "chat" && route.page !== "rota") return;
    const ax = e.target.closest("[data-attx]"); if (ax) { ui.chat.files.splice(Number(ax.dataset.attx), 1); return paintAtt(); }
    if (e.target.closest("#mc-send")) return sendChat(true);
    const mat = e.target.closest("[data-mcat]"); if (mat) return insertAt(mat.dataset.mcat, true);
    if (route.page !== "chat") return;
    const c = e.target.closest("[data-ch]"); if (c) { ui.chat.channel = c.dataset.ch; try { localStorage.setItem("chatChannel", ui.chat.channel); } catch {} painted.chl = painted.chm = painted.chbar = null; return loadChat(); }
    if (e.target.closest("#ch-send")) return sendChat();
    const at = e.target.closest("[data-at]"); if (at) return insertAt(at.dataset.at);
    if (e.target.closest("[data-chset]")) return chatSettings();
    if (e.target.closest("[data-chstop]")) { await api("/api/chat/stop", { channel: ui.chat.channel }); toast("停了", "close"); return loadChat(); }
    if (e.target.closest("[data-chcompress]")) { await api("/api/chat/compress", { channel: ui.chat.channel }); toast("在压缩了，要一会儿", "check"); return; }
    if (e.target.closest("[data-ch-new]") && !$("#ch-newname")) { // 应用窗口里 prompt() 弹不出来：就地出一个输入框
      $("#ch-l").insertAdjacentHTML("beforeend", `<input class="ch-new" id="ch-newname" placeholder="新频道名，回车建好">`);
      $("#ch-newname").focus();
    }
  });
  document.addEventListener("change", e => {
    if (route.page !== "chat") return;
    const t = e.target;
    if (t.id === "ch-file") { [...t.files].forEach(upload); t.value = ""; }
  });
  document.addEventListener("keydown", async e => {
    if (route.page === "chat" && e.target.id === "ch-newname" && e.key === "Enter" && !e.isComposing) {
      const n = e.target.value.trim(); if (!n) return;
      if (await api("/api/chat/channel", { name: n })) { ui.chat.channel = n; painted.chl = painted.chm = painted.chbar = null; loadChat(); }
      return;
    }
    if (!["ch-text", "mc-text"].includes(e.target.id)) return;
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendChat(e.target.id === "mc-text"); }
    if (e.key === "Escape") { const pop = $("#ch-pop"); if (pop) pop.hidden = true; }
  });
  document.addEventListener("input", e => { // 打 @ 时弹出队员列表
    if (e.target.id !== "ch-text") return;
    const m = e.target.value.slice(0, e.target.selectionStart).match(/@([^\s@]*)$/), pop = $("#ch-pop");
    if (!m) { pop.hidden = true; return; }
    const q = m[1].toLowerCase(), list = mentionable().filter(a => !q || a.name.toLowerCase().includes(q) || a.id.includes(q)).slice(0, 8);
    pop.innerHTML = list.map(a => `<button data-at="${esc(a.name)}">${avatar(a, 22)}<b>${esc(a.name)}</b><span>${esc(a.vendor || "")}</span></button>`).join("") || `<span class="small muted">没有这个队员</span>`;
    pop.hidden = false;
  });
  document.addEventListener("paste", e => { // 粘贴图片 / 文件
    if (!["ch-text", "mc-text"].includes(e.target.id)) return;
    const fs = [...(e.clipboardData || {}).files || []];
    if (fs.length) { e.preventDefault(); fs.forEach(upload); }
  });
  document.addEventListener("dragover", e => { if (e.target.closest && e.target.closest("#ch-in, #mc")) e.preventDefault(); });
  document.addEventListener("drop", e => { // 浏览器里拖文件进来
    if (!e.target.closest || !e.target.closest("#ch-in, #mc")) return;
    e.preventDefault(); [...e.dataTransfer.files].forEach(upload);
  });
  // 应用窗口里从访达拖文件进来：外壳直接给本地路径，不用复制
  try {
    window.__TAURI__ && window.__TAURI__.event.listen("tauri://drag-drop", ev => {
      if (route.page !== "chat" && route.page !== "rota") return;
      for (const pth of (ev.payload || {}).paths || []) ui.chat.files.push({ path: pth, name: pth.split("/").pop(), image: /\.(png|jpe?g|gif|webp|heic)$/i.test(pth) });
      paintAtt();
    });
  } catch {}
  // 基地右侧的小聊天框：和聊天室同一套（当前频道最近几条 + 输入框）
  function paintMiniChat() {
    const el = $("#mc"); if (!el) return;
    const d = ui.chat.data;
    if (!d) { loadChat(); return; }
    const ats = mentionable().filter(a => a.place === "office" || a.api).slice(0, 8);
    part("mc", el, `<div class="card-h"><h2>${icon("chat")}聊天室 <span class="muted small"># ${esc(d.channel)}</span></h2><a class="more" href="#chat">完整 ${icon("chev")}</a></div>
      <div class="mc-list" id="mc-list">${d.messages.slice(-6).map(m => msgHTML(m, true)).join("") || `<div class="empty small">@ 队员就能派活</div>`}</div>
      <div class="mc-ats">${ats.map(a => `<button data-mcat="${esc(a.name)}" title="@${esc(a.name)}">${avatar(a, 22)}</button>`).join("")}</div>
      <div class="mc-in"><div class="ch-field"><div class="ch-att" id="mc-att"></div><textarea id="mc-text" rows="2" placeholder="@GPT 帮我…（Enter 发送，能拖文件进来）"></textarea></div><button class="btn primary sm" id="mc-send">${icon("chev")}</button></div>`);
    const l = $("#mc-list"); if (l) l.scrollTop = 1e9;
    paintAtt();
  }

  // ---------- 项目 ----------
  function openProjPop(anchor) {
    closePop();
    const pop = document.createElement("div"); pop.className = "pop proj-pop"; pop.id = "pop";
    const item = (key, name, sub) => `<button class="pa ${S.project_key === key ? "on" : ""}" data-use="${esc(key)}"><span class="pick">${S.project_key === key ? icon("check") : ""}</span><span class="nm">${esc(name)}${sub ? `<small>${esc(sub)}</small>` : ""}</span></button>`;
    pop.innerHTML = `<h4>切换项目</h4><p class="hint">每个项目有自己的阵容、职能和项目说明；悬浮窗和右侧浏览器一起切换</p>
      ${item("", "无项目", "通用阵容")}${S.projects.map(p => item(p, p, "")).join("")}
      <div class="pop-sep"></div><button class="pa" data-newproj><span class="pick">${icon("plus")}</span><span class="nm">新建项目</span></button>
      <a class="pa" href="#settings" data-close><span class="pick">${icon("settings")}</span><span class="nm">项目说明和文件夹</span></a>`;
    document.body.appendChild(pop);
    const r = anchor.getBoundingClientRect();
    const left = innerWidth < 760 ? 12 : Math.min(r.right + 10, innerWidth - 312);
    pop.style.left = (left + 300 > innerWidth ? Math.max(12, r.right - 300) : left) + "px";
    pop.style.top = Math.max(12, Math.min(r.top, innerHeight - pop.offsetHeight - 12)) + "px";
    pop.onclick = async e => {
      const u = e.target.closest("[data-use]");
      if (u) { closePop(); if (await api("/api/project/use", { name: u.dataset.use })) { toast(u.dataset.use ? `切到项目「${u.dataset.use}」` : "切到无项目", "folder"); } return; }
      if (e.target.closest("[data-newproj]")) { closePop(); newProject(); return; }
      if (e.target.closest("[data-close]")) closePop();
    };
  }
  function newProject() {
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><form class="modal" id="np" autocomplete="off"><h2>新建项目</h2>
      <p class="muted small">一个项目 = 一套阵容 + 职能配置 + 给所有 agent 看的项目说明。派活记账也按项目分开。</p>
      <label class="fld"><span>项目名</span><input name="name" required placeholder="比如 小红书运营" maxlength="40"></label>
      <label class="fld"><span>项目文件夹</span><input name="root" placeholder="~/Documents/小红书运营（agent 在这里干活；不填就是主目录）"></label>
      <label class="fld"><span>项目说明</span><textarea name="brief" rows="5" placeholder="目标、文件夹放什么、红线……所有 agent 接活时都会先读这一段"></textarea></label>
      <div class="fld"><span>阵容</span><div class="seg" id="np-copy"><button type="button" class="on" data-v="1">复制当前阵容</button><button type="button" data-v="0">从空开始</button></div></div>
      <div class="modal-act"><button type="button" class="btn ghost" id="np-x">取消</button><button class="btn primary">创建并切换</button></div></form></div>`;
    const f = $("#np"); let copy = true;
    $("#np-copy").onclick = e => { const b = e.target.closest("[data-v]"); if (!b) return; copy = b.dataset.v === "1"; $$("#np-copy button").forEach(x => x.classList.toggle("on", x === b)); };
    $("#np-x").onclick = () => ($("#layer").innerHTML = "");
    $("#sheet-bg").onclick = e => { if (e.target.id === "sheet-bg") $("#layer").innerHTML = ""; };
    f.onsubmit = async e => {
      e.preventDefault();
      const d = Object.fromEntries(new FormData(f));
      if (await api("/api/project/new", { ...d, copy })) { $("#layer").innerHTML = ""; toast(`项目「${d.name}」建好了`, "folder"); }
    };
    f.elements.name.focus();
  }
  // 弹层可以叠一层：从人物小卡里点开换模型时，小卡留在下面（id 改成 pop-under），关掉上面那层再回到小卡
  function closePop(all = true) { const p = $("#pop"); p && p.remove(); const u = $("#pop-under"); if (u) { if (all) u.remove(); else { u.id = "pop"; u.querySelectorAll("[data-bmenu]").forEach(x => { const ag = A(x.dataset.bmenu); if (ag) x.outerHTML = brainBtn(ag); }); } } }
  // 应用窗口里系统的 confirm() 弹不出来（直接当“取消”），用自己的确认框
  function askBox(title, sub, ok = "确定", danger = false) {
    return new Promise(res => {
      $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal ask"><h2>${esc(title)}</h2>${sub ? `<p class="muted small">${esc(sub)}</p>` : ""}
        <div class="modal-act"><button class="btn ghost" id="ak-x">取消</button><button class="btn ${danger ? "danger-fill" : "primary"}" id="ak-ok">${esc(ok)}</button></div></div></div>`;
      const done = v => { $("#layer").innerHTML = ""; res(v); };
      $("#ak-x").onclick = () => done(false); $("#ak-ok").onclick = () => done(true);
      $("#sheet-bg").onclick = e => { if (e.target.id === "sheet-bg") done(false); };
    });
  }

  document.addEventListener("mousedown", e => {
    const p = $("#pop"); if (!p || p.contains(e.target) || e.target.closest("#proj, #sw-proj")) return;
    if (p.dataset.agent) ui.qcClosed = { id: p.dataset.agent, t: Date.now() };
    const u = $("#pop-under");
    closePop(!(u && u.contains(e.target))); // 点在下面的小卡上：只收起模型选择，小卡还在
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape") { $("#layer").innerHTML = ""; closePop(); } });

  // ---------- 首次装配：识别本机 agent → 评估 → 一键装配 ----------
  async function setupWizard() {
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal setupw"><div class="sw-load"><div class="big">${icon("search")}</div><b>正在看这台电脑上装了哪些 agent…</b><span class="small muted">顺便看看它们能用哪些模型</span></div></div></div>`;
    const r = await api("/api/setup"); if (!r) { $("#layer").innerHTML = ""; return; }
    const st = { step: 1 };
    const office = r.agents.filter(a => a.office), rest = r.agents.filter(a => !a.office);
    const chips = xs => xs.map(x => `<span class="chip-s">${esc(x)}</span>`).join("");
    const card = a => `<div class="sw-a ${a.lead ? "lead" : ""}">${avatar(A(a.id), 40)}<div class="sw-m"><b>${esc(a.name)}${a.lead ? `<em>主位 · 负责统筹</em>` : ""}</b>
        <div class="sw-j">${a.main.length ? chips(a.main) : `<span class="small muted">${a.web ? "网页版，需要你传话" : "待命，需要时再派"}</span>`}</div>
        ${a.models.length ? `<div class="sw-md">${a.models.slice(0, 3).map(m => `<span>${esc(m.name)}${m.tags.length ? `<i>${esc(m.tags.join("·"))}</i>` : ""}</span>`).join("")}</div>` : ""}</div></div>`;
    const draw = () => {
      const m = $(".modal.setupw"); if (!m) return;
      if (st.step === 1) m.innerHTML = `<h2>找到了 ${r.found} 位 agent</h2><p class="muted small">这台电脑上已经装好、可以直接用的：</p>
        <div class="sw-found">${r.agents.map(a => `<div class="sw-f">${avatar(A(a.id), 44)}<b>${esc(a.name)}</b><span>${esc(a.caps.slice(0, 3).join(" · "))}</span></div>`).join("")}</div>
        ${r.missing.length ? `<p class="small muted">还能招募：${esc(r.missing.join("、"))}</p>` : ""}
        ${r.keys ? `<p class="small muted">另外发现 ${r.keys} 个 API key，之后可以在「供应商」里一键接入成 API 队员。</p>` : ""}
        <div class="modal-act"><button class="btn ghost" data-sw-skip>我自己来</button><button class="btn primary" data-sw-next>看看怎么安排 →</button></div>`;
      else m.innerHTML = `<h2>建议这样安排</h2><p class="muted small">按每位的能力和擅长分好了职能，主位负责统筹、把活分下去。以后随时能在「队员」里改。</p>
        <div class="sw-sec">上阵 · ${office.length} 个工位</div><div class="sw-list">${office.map(card).join("")}</div>
        ${rest.length ? `<div class="sw-sec">休息室待命</div><div class="sw-list two">${rest.map(card).join("")}</div>` : ""}
        <div class="modal-act"><button class="btn ghost" data-sw-back>← 上一步</button><button class="btn ghost" data-sw-skip>我自己来</button><button class="btn primary" data-sw-go>就这样，开始用</button></div>`;
    };
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal setupw"></div></div>`;
    draw();
    $(".modal.setupw").addEventListener("click", async e => {
      if (e.target.closest("[data-sw-next]")) { st.step = 2; return draw(); }
      if (e.target.closest("[data-sw-back]")) { st.step = 1; return draw(); }
      const go = e.target.closest("[data-sw-go]"), skip = e.target.closest("[data-sw-skip]");
      if (!go && !skip) return;
      if (go) { go.disabled = true; go.textContent = "装配中…"; }
      if (await api(go ? "/api/setup/apply" : "/api/setup/skip", go ? { lead: r.lead, office: r.office, jobs: r.jobs } : {})) {
        S.settings.setup_done = true; $("#layer").innerHTML = "";
        if (go) toast(`装配好了：${A(r.lead).name} 当主位，${office.length} 位上阵`, "star");
        if (!S.settings.tour_done) setTimeout(() => tourStart(), 600);
      }
    });
  }
  document.addEventListener("click", e => { if (e.target.closest("[data-setup]")) { e.preventDefault(); setupWizard(); } });

  // 接入主位：支持一键的直接接；不支持的弹出一段配置，主人复制过去
  async function connectLead(btn) {
    const lead = (A(S.lead) || {}).name || "主位";
    const t = btn.textContent; btn.disabled = true; btn.textContent = "接入中…";
    const r = await api("/api/connect-lead", {});
    btn.disabled = false; btn.textContent = t;
    if (!r) return;
    if (!r.manual) { btn.textContent = `已接入 ${r.name} ✓`; toast(r.already ? `${r.name} 之前就接好了` : `接好了，重开一下 ${r.name} 就能用`, "check"); return; }
    $("#tour") && ($("#tour").style.display = "none");
    $("#layer").innerHTML = `<div class="sheet-bg" id="sheet-bg"><div class="modal"><h2>把 agentbus 接进 ${esc(r.name)}</h2>
      <p class="muted small">${esc(r.name)} 不支持一键接入。${esc(r.where)}：</p><pre class="cmd" id="cl-snip">${esc(r.snippet)}</pre>
      <p class="muted small">它不支持 MCP 的话，也可以让它在终端里直接派活：<span class="code-inline">${esc(r.cli)}</span></p>
      <div class="modal-act"><button class="btn ghost" id="cl-x">关闭</button><button class="btn primary" id="cl-cp">复制配置</button></div></div></div>`;
    const close = () => { $("#layer").innerHTML = ""; $("#tour") && ($("#tour").style.display = ""); };
    $("#cl-x").onclick = close; $("#sheet-bg").onclick = e => { if (e.target.id === "sheet-bg") close(); };
    $("#cl-cp").onclick = () => navigator.clipboard && navigator.clipboard.writeText(r.snippet).then(() => toast("复制好了", "check"));
  }

  document.addEventListener("click", e => { const b = e.target.closest("[data-connect-lead]"); if (b && !e.target.closest("#tour")) { e.preventDefault(); connectLead(b); } });
  // ---------- 新手引导：聚光灯一步步讲 ----------
  // 9 步：先讲清楚是什么，再把主位接上、派出第一单（这一段也能从「怎么派活」单独打开），最后认识排班、账单和悬浮窗
  const TOUR = [
    { t: "欢迎来到 agentbus", d: "你电脑上的 AI 们（GPT、OpenCode、反重力等）在这里组成一个团队：你只跟一位「主位」说话，它把活分给其他队员同时去做，按进度汇报。每一单谁做的、花了多少额度和钱，都记得清清楚楚。" },
    { lead: true, t: "① 把 agentbus 接进主位", connect: true,
      d: () => `主位就是你平时聊天用的那个 agent（现在是 ${tl().lead}）。点下面的按钮接上，以后每开一个新对话，悬浮窗会问你这个窗口要不要接入。接上后先让它看一眼办公室：`,
      ex: () => ["看看 agentbus 办公室，现在谁在岗、额度还剩多少"] },
    { lead: true, t: "② 用平常的话派活", d: "点名派给某位队员，或者只说要干什么、让 agentbus 按职能挑人；一句话交代几件事，几位队员会同时开工。派出去之后主位不用干等，做完会被自动叫醒。",
      ex: () => [`让 ${tl().t[0]} 写一份产品介绍，存到项目文件夹`, `同时安排：${tl().t[0]} 写文案，${tl().t[1]} 做配图，${tl().t[2]} 整理资料，做完一起告诉我`],
      cmd: () => `agentbus ask ${tl().ids[0]} "写一份产品介绍" --tag 文案策划` },
    { lead: true, sel: '.nav[data-page="log"]', t: "③ 看进度和结果", d: "正在跑的看悬浮窗；每一单的来龙去脉都在「记录」里：谁在干、干了多久、花了多少。卡住太久的会被自动停掉重试；做完主位会告诉你结果和文件放在哪。",
      ex: () => ["刚才派的活做完了吗？", "这一批一共花了多少额度和钱？"] },
    { sel: "#scene", t: "排班", d: "每位主位有自己的一间办公室和一套上阵阵容。把休息室的队员拖上工位就是上阵；在「队员」页给他们装职能、选模型、开分身。" },
    { sel: "#lounge", t: "招募更多队员", d: "休息室最后的「招募」能一键安装新的命令行 agent，或者接入官方 / 中转的 API key，API 队员也能读写项目文件。" },
    { sel: '.nav[data-page="report"]', t: "消耗", d: "按时间、项目和批次算账：订阅额度（比如 GPT 的 5 小时 / 每周）用了多少、按量付费花了多少钱。额度用完会拦住，不会悄悄去扣付费 credits。" },
    { t: "悬浮窗", d: "屏幕边上的小胶囊就是悬浮窗：开工和做完时自己弹出来，点开看队员和进度。鼠标移上去，左边看注意力，右边开专注模式。好了，去主位那里派第一单吧！" },
  ];
  // 示例里用这台电脑上真实的阵容：主位 + 上阵的队员（没有就用“队员 A/B/C”）
  const tl = () => {
    const lead = (A(S.lead) || {}).name || "主位";
    const pool = S.agents.filter(a => a.installed && a.id !== S.lead && a.billing !== "manual").sort((x, y) => (!!x.clone_of - !!y.clone_of) || ((y.place === "office") - (x.place === "office"))); // 本体优先、上阵的优先
    const used = new Set();
    const pickBy = (cap, cat) => { // 按能力 / 职能挑：写文案找会中文写作的，配图找会生图的，整理资料找能读写文件的
      const a = pool.find(x => !used.has(x.id) && ((x.jobs || {})["cat:" + cat] === "prefer" || (x.caps || []).includes(cap))) || pool.find(x => !used.has(x.id));
      if (a) used.add(a.id); return a;
    };
    const pick = [pickBy("cn", "writing"), pickBy("image", "visual"), pickBy("files", "office")];
    const cl = pick.find(a => a && a.cloneable) || pool.find(a => a.cloneable);
    return { lead, t: [0, 1, 2].map(i => (pick[i] || {}).name || "队员 " + "ABC"[i]), ids: [0, 1, 2].map(i => (pick[i] || {}).id || "队员"), c: (cl || {}).name || "某位队员" };
  };
  const tv = v => typeof v === "function" ? v() : v;
  let tourI = -1, tourOnly = false;
  const tourFrom = TOUR.findIndex(x => x.lead), tourTo = TOUR.length - 1 - [...TOUR].reverse().findIndex(x => x.lead);
  function tourStart(only) { // only = "lead"：只看“在主位里怎么派活”这一章
    closePop(); $("#layer").innerHTML = "";
    if (route.page !== "rota") location.hash = "#rota";
    tourOnly = only === "lead"; tourI = tourOnly ? tourFrom : 0; setTimeout(tourDraw, route.page === "rota" ? 0 : 500);
  }
  function tourEnd() {
    const only = tourOnly; tourI = -1; tourOnly = false; $("#tour") && $("#tour").remove();
    if (!only && !S.settings.tour_done) { S.settings.tour_done = true; api("/api/settings", { tour_done: true }); }
  }
  function tourDraw() {
    if (tourI < 0) return;
    const st = TOUR[tourI], el = st.sel && $(st.sel);
    let box = $("#tour"); if (!box) { box = document.createElement("div"); box.id = "tour"; document.body.appendChild(box); }
    const fold = el && el.closest("details"); if (fold) fold.open = true; // 收起来的区块先展开，才圈得到
    if (el) el.scrollIntoView({ block: "nearest", behavior: "instant" });
    const r = el ? el.getBoundingClientRect() : null, pad = 6;
    const last = tourI === (tourOnly ? tourTo : TOUR.length - 1);
    box.innerHTML = `<div class="tour-hit"></div>${r ? `<div class="tour-spot" style="left:${r.left - pad}px;top:${r.top - pad}px;width:${r.width + pad * 2}px;height:${r.height + pad * 2}px"></div>`
      : `<div class="tour-spot none" style="left:calc(50% - 1px);top:calc(50% - 1px);width:2px;height:2px"></div>`}
      <div class="tour-card ${st.ex ? "wide" : ""}" role="dialog" aria-label="${esc(st.t)}"><span class="tour-n">${tourOnly ? `在主位里派活 · ${tourI - tourFrom + 1} / ${tourTo - tourFrom + 1}` : `${tourI + 1} / ${TOUR.length}`}</span><h3>${esc(st.t)}</h3><p>${esc(tv(st.d))}</p>
        ${st.connect ? `<div class="tour-connect"><button class="btn sm primary" data-connect-lead>把 agentbus 接进 ${esc(tl().lead)}</button><span id="tour-cl"></span></div>` : ""}
        ${st.ex ? `<div class="tour-ex">${tv(st.ex).map(x => `<button class="ex" data-copy="${esc(x)}" title="点一下复制"><span>你对主位说</span>${esc(x)}<em>复制</em></button>`).join("")}</div>` : ""}
        ${st.cmd ? `<p class="tour-cmd">在命令行里等于：<code>${esc(tv(st.cmd))}</code></p>` : ""}
        <div class="tour-act"><button class="lnk" data-tskip>${last ? "" : "跳过"}</button><span></span>${tourI > (tourOnly ? tourFrom : 0) ? `<button class="btn sm ghost" data-tprev>上一步</button>` : ""}<button class="btn sm primary" data-tnext>${last ? (tourOnly ? "知道了" : "开始用") : "下一步"}</button></div></div>`;
    const card = box.querySelector(".tour-card"), cw = card.offsetWidth, ch = card.offsetHeight;
    let x, y;
    if (!r) { x = (innerWidth - cw) / 2; y = (innerHeight - ch) / 2; }
    else if (r.right + 16 + cw < innerWidth) { x = r.right + 16; y = r.top; }          // 右边
    else if (r.bottom + 16 + ch < innerHeight) { x = r.left; y = r.bottom + 16; }      // 下面
    else if (r.top - 16 - ch > 0) { x = r.left; y = r.top - 16 - ch; }                 // 上面
    else { x = r.left - 16 - cw; y = r.top; }                                          // 左边
    card.style.left = Math.max(12, Math.min(x, innerWidth - cw - 12)) + "px";
    card.style.top = Math.max(12, Math.min(y, innerHeight - ch - 12)) + "px";
  }
  document.addEventListener("click", e => {
    const tb = e.target.closest("[data-tour]");
    if (tb) { e.preventDefault(); e.stopPropagation(); return tourStart(tb.dataset.tour); }
    if (tourI < 0 || !e.target.closest("#tour")) return;
    e.preventDefault(); e.stopPropagation();
    if (e.target.closest("[data-connect-lead]")) { connectLead(e.target.closest("[data-connect-lead]")); return; }
    const cp = e.target.closest("[data-copy]");
    if (cp) { navigator.clipboard && navigator.clipboard.writeText(cp.dataset.copy).then(() => { cp.classList.add("ok"); cp.querySelector("em").textContent = "已复制"; }).catch(() => {}); return; }
    const end = tourOnly ? tourTo : TOUR.length - 1, start = tourOnly ? tourFrom : 0;
    if (e.target.closest("[data-tnext]")) { if (tourI >= end) return tourEnd(); tourI++; tourDraw(); }
    else if (e.target.closest("[data-tprev]")) { tourI = Math.max(start, tourI - 1); tourDraw(); }
    else if (e.target.closest("[data-tskip]")) tourEnd();
  }, true);
  document.addEventListener("keydown", e => {
    if (tourI < 0) return;
    if (e.key === "Escape") tourEnd();
    else if (e.key === "ArrowRight" || e.key === "Enter") { if (tourI >= (tourOnly ? tourTo : TOUR.length - 1)) tourEnd(); else { tourI++; tourDraw(); } }
    else if (e.key === "ArrowLeft") { tourI = Math.max(tourOnly ? tourFrom : 0, tourI - 1); tourDraw(); }
  });
  addEventListener("resize", () => tourI >= 0 && tourDraw());

  // ---------- 设置 ----------
  // 外观：默认跟悬浮窗同一种材质；清透只给悬浮窗，满屏是字的窗口改用石墨。在设置里固定成浅色或深色就不跟
  let skin = "";
  async function applySkin(st) {
    const fixed = ["light", "dark"].includes(st.theme), kind = fixed ? "" : st.hud.material === "clear" ? "graphite" : st.hud.material || "graphite", key = fixed ? st.theme : kind;
    if (skin === key) return;
    skin = key;
    document.documentElement.dataset.theme = fixed ? st.theme : "dark";
    const T = window.__TAURI__, ok = T?.core ? await T.core.invoke("main_material", { kind: kind || st.theme }).catch(() => null) : null;
    if (skin !== key) return;
    document.body.classList.toggle("in-app", ok !== null && /Mac/.test(navigator.platform)); // 新版应用：没有标题栏，红绿灯浮在左栏上
    if (kind) document.body.dataset.material = kind; else delete document.body.dataset.material;
    document.body.dataset.native = !T ? "web" : ok ? "yes" : "no";
  }
  // 没有标题栏了：抓住顶上或左栏的空白处就能拖窗口，双击放大
  const grab = e => document.body.classList.contains("in-app") && (e.clientY < 56 || e.target.closest(".rail")) && !e.target.closest("button, a, input, select, textarea, label, [role=button], [data-drag], #tour, #layer") && window.__TAURI__.window?.getCurrentWindow();
  document.addEventListener("mousedown", e => { if (e.button === 0 && e.detail === 1) { const w = grab(e); if (w) w.startDragging().catch(() => {}); } });
  document.addEventListener("dblclick", e => { const w = grab(e); if (w) w.toggleMaximize().catch(() => {}); });
  let projInfo = null;
  // 接入：每家 agent 怎么让 agentbus 发现新对话、接入后怎么把握手送进那个窗口。三层：一键装钩子 → 手动配置 → 复制接入口令
  async function loadConnect() {
    const box = $("#connect-g .card"); if (!box) return;
    const list = await fetch("/api/connectors").then(r => r.json()).catch(() => null);
    if (!list) { box.innerHTML = `<div class="empty small">读不到</div>`; return; }
    const tag = c => !c.present ? `<span class="pill">没装</span>` : c.hooked ? `<span class="pill hp">✓ 钩子已装</span>` : c.can_hook ? `<span class="pill gold">可一键装</span>` : `<span class="pill">用接入口令</span>`;
    box.innerHTML = `<div class="row col"><div class="lbl"><span>新对话会被自动发现、在悬浮窗里问你要不要接入。装了钩子的，接入后在那个窗口发下一句话就会收到 agentbus 的规矩；没装的，可以手动配置，或者复制接入口令贴进那个对话框发送。改别家配置前都会先备份。</span></div></div>`
      + list.map(c => `<div class="row cn-row ${c.present ? "" : "dim"}" data-cn="${esc(c.id)}"><div class="lbl"><b>${esc(c.name)} ${tag(c)}</b>
          <span>${c.hooked ? "新对话自动报到，接入后下一句话收到握手" : c.can_hook ? `钩子写进 <span class="code-inline">${esc(c.manual.path)}</span>` : esc(c.why || "这家还没有可靠的钩子，用接入口令")}</span></div>
          <div class="cn-act">${c.can_hook ? (c.hooked ? `<button class="btn sm ghost" data-cn-remove>卸载钩子</button>` : `<button class="btn sm primary" data-cn-install ${c.present ? "" : "disabled"}>一键装</button>`) : ""}
          ${c.manual ? `<button class="btn sm ghost" data-cn-manual>手动配置</button>` : ""}<button class="btn sm ghost" data-cn-copy>复制接入口令</button></div>
          ${c.manual ? `<div class="cn-manual" hidden><p class="small">${esc(c.manual.how)}</p><pre data-notr>${esc(c.manual.snippet)}</pre><button class="btn sm" data-cn-copysnip>复制配置</button></div>` : ""}</div>`).join("");
    box._list = list;
  }
  // ---------- 飞书：出门用手机飞书指挥队员 ----------
  // 一键接入：把任务书交给你的主位（接入 bus 的那个对话窗口），它去开放平台建机器人；要你动手的地方它会在对话里一步步教你，这里不用填任何东西
  function pFeishu() {
    shell(`<div class="head"><div><h1>飞书</h1><p>出门时用手机飞书指挥电脑里的队员：私聊机器人选项目，进群新建话题，跟主位聊、让它在后台派活。</p></div></div>
      <div class="group" id="feishu-g"><div class="card"><div class="empty small">读取中…</div></div></div>`);
    loadFeishu();
  }
  async function loadFeishu() {
    const box = $("#feishu-g .card"); if (!box) return;
    clearTimeout(box._t);
    const request = box._request = (box._request || 0) + 1;
    const f = await fetch("/api/feishu").then(r => r.ok ? r.json() : null).catch(() => null);
    if (!box.isConnected || request !== box._request) return;
    box._t = setTimeout(() => { if (box.isConnected) loadFeishu(); }, 5000);
    if (!f) { box.innerHTML = `<div class="empty small">读不到</div>`; return; }
    const ok = (b, t) => `<span class="pill ${b ? "hp" : ""}">${b ? "✓ " : ""}${t}</span>`;
    const st = (n, b, title, desc) => `<div class="row fs-step ${b ? "ok" : ""}"><div class="lbl"><b>${n}. ${title}</b><span>${desc}</span></div>${ok(b, b ? "好了" : "等待中")}</div>`;
    const all = f.has_secret && f.connected && f.owner;
    const asked = f.job && f.job.via === "lead";
    box.innerHTML = `<div class="row"><div class="lbl"><b>${all ? "已接入" : "一键接入"}</b><span>${all
        ? `机器人「${esc(f.bot_name)}」在线，项目群 ${f.groups} 个`
        : asked ? `已交给主位 <b>${esc(f.job.agent ? A(f.job.agent).name : "接入的窗口")}</b>：去它的对话窗口说一句「接入飞书」，它会带你做完（建机器人、登录、粘贴密钥、配对，都在对话里教你）`
        : "交给你的主位（接入 bus 的那个对话窗口）去办：它去飞书开放平台建机器人，要你动手的地方它会在对话里一步步教你"}</span></div>
        <div class="fs-act"><button class="btn sm ${all ? "ghost" : "primary"}" data-fs="start">${all ? "重新接入" : asked ? "再交一次" : "一键接入"}</button>${asked && !all ? `<button class="btn sm ghost" data-fs="phrase">复制一句话</button>` : ""}</div></div>`
      + st(1, !!f.app_id, "建飞书机器人", `名字「${esc(f.bot_name)}」，agentbus 图标，权限开好`)
      + st(2, f.has_secret, "密钥存进本机", "App Secret 由你在系统弹窗里粘贴，存进钥匙串，主位看不到")
      + st(3, f.connected, "电脑连上飞书", f.connected ? "长连接已连上" : f.err ? esc(f.err) : "存好密钥后自动连")
      + st(4, f.owner, "在飞书里配对", f.owner ? "已绑定" : f.pair ? `飞书里搜机器人「${esc(f.bot_name)}」，私聊发配对码 <b class="code-inline">${esc(f.pair)}</b>` : "前面几步好了这里出配对码")
      + `<div class="row col"><div class="lbl"><b>群怎么起名</b><span>一个「项目 + 模式（+ 主位）」一个群：助理 · GPT · 📁 示例项目　/　派活 · 📁 示例项目　/　群聊 · 📁 示例项目</span></div></div>`
      + (f.app_id ? `<div class="row"><div class="lbl"><b>飞书接入</b><span>关掉后手机上就指挥不了了，配置都还在</span></div><button class="sw ${f.enabled ? "on" : ""}" data-fs="toggle" role="switch" aria-checked="${f.enabled}"></button></div>` : "");
    box._phrase = f.phrase;

  }
  document.addEventListener("click", async e => {
    const b = e.target.closest("[data-fs]"); if (!b) return;
    const k = b.dataset.fs;
    if (k === "start") { const r = await api("/api/feishu/start", {}); if (r) toast(`交给主位 ${r.name} 了：去它的窗口说一句「接入飞书」`); }
    if (k === "phrase") { try { await navigator.clipboard.writeText($("#feishu-g .card")._phrase || "接入飞书"); toast("复制好了，贴进主位的对话框发送"); } catch (err) { toast("复制失败"); } }
    if (k === "toggle") await api("/api/feishu/toggle", { on: !b.classList.contains("on") });
    loadFeishu();
  });
  document.addEventListener("click", async e => {
    const row = e.target.closest("[data-cn]"); if (!row) return;
    const c = ($("#connect-g .card")._list || []).find(x => x.id === row.dataset.cn); if (!c) return;
    const copy = async (t, btn, done) => { try { await navigator.clipboard.writeText(t); btn.textContent = done; } catch (err) { toast("复制失败，请手动选中复制"); } };
    if (e.target.closest("[data-cn-copy]")) return copy(c.phrase, e.target.closest("button"), "已复制，贴进对话框发送");
    if (e.target.closest("[data-cn-copysnip]")) return copy(c.manual.snippet, e.target.closest("button"), "已复制");
    if (e.target.closest("[data-cn-manual]")) { const m = row.querySelector(".cn-manual"); m.hidden = !m.hidden; return; }
    if (e.target.closest("[data-cn-install],[data-cn-remove]")) {
      const inst = !!e.target.closest("[data-cn-install]");
      const r = await api("/api/connectors/" + (inst ? "install" : "remove"), { id: c.id });
      if (r && !r.error) toast(inst ? (r.note || "装好了") : "已卸载（原配置有备份）");
      loadConnect();
    }
  });
  // ---------- 供应商（API 账户）----------
  async function walletData(fresh) { if (fresh || !ui.wallet) ui.wallet = await api("/api/wallet"); return ui.wallet || { accounts: [], found: [], presets: {} }; }
  function walletHTML(w) {
    const bal = ui.walletBal || {};
    const rows = w.accounts.map(a => `<div class="row wa"><i class="wa-dot" style="background:${esc(a.color)}"></i><div class="lbl"><b>${esc(a.name)}</b>
        <span>${esc(a.provider_name)} · ${a.from === ((S.platform || {}).keystore || "钥匙串") ? esc(a.from) : "关联 " + esc(a.from)} · ${a.models} 个模型${a.ok ? "" : " · <em class=warn>读不到 key</em>"}</span></div>
      ${a.can_balance ? `<span class="pill gold wa-bal">${bal[a.id] ? esc(bal[a.id]) : "…"}</span>` : ""}
      <div class="stepper" title="同时最多几个活用这个账户"><button data-wlim="${esc(a.id)}" data-d="-1">−</button><b>${a.limit}</b><button data-wlim="${esc(a.id)}" data-d="1">+</button></div>
      <button class="ib" data-wrm="${esc(a.id)}" title="移出供应商">${icon("close")}</button></div>`).join("");
    const found = w.found.filter(f => !f.added);
    return `<h2>供应商 <span class="small muted" style="font-weight:400">· 接入的 API 账户</span></h2><div class="card">
      ${rows || `<div class="row"><div class="lbl"><b>还没有账户</b><span>关联本机已有的 key，或者填一个新的，就能招募 API 队员</span></div></div>`}
      ${found.length ? `<div class="row col"><div class="lbl"><b>本机发现 ${found.length} 个 key</b><span>关联 = 用的时候去原处读，不复制、不显示</span></div>
        <div class="found">${found.map(f => `<button class="fk" data-wlink="${esc(f.fp)}"><b>${esc(f.name)}</b><span>${esc(f.from)}${f.also ? " · " + esc(f.also.join("、")) : ""}${f.models ? " · " + f.models + " 个模型" : ""}</span><em>${icon("plus")}关联</em></button>`).join("")}</div></div>` : ""}
      <div class="row-end"><button class="btn sm primary" data-apiwiz>${icon("plug")}接入 API</button></div></div>`;
  }
  async function paintWallet(fresh) {
    const g = $("#wallet-g"); if (!g) return;
    const w = await walletData(fresh);
    part("wallet", g, walletHTML(w));
    ui.walletBal ||= {};
    for (const a of w.accounts.filter(a => a.can_balance && !ui.walletBal[a.id])) {
      api("/api/wallet/balance?id=" + encodeURIComponent(a.id)).then(b => { if (b && b.ok) { ui.walletBal[a.id] = b.text; painted.wallet = null; paintWallet(); } });
    }
  }
  document.addEventListener("click", async e => {
    if (route.page !== "settings") return;
    const lk = e.target.closest("[data-wlink]"), rm = e.target.closest("[data-wrm]"), lim = e.target.closest("[data-wlim]");
    if (!lk && !rm && !lim) return;
    if (lk && await api("/api/wallet/link", { fp: lk.dataset.wlink })) toast("关联好了", "coin");
    if (rm) { const a = ui.wallet.accounts.find(x => x.id === rm.dataset.wrm); if (!(await askBox(`把「${a.name}」移出供应商？`, a.from === ((S.platform || {}).keystore || "钥匙串") ? "存在本机的 key 会一起删掉" : "只是取消关联，原来那里的 key 不动", "移出", true))) return; await api("/api/wallet/remove", { id: a.id }); }
    if (lim) { const a = ui.wallet.accounts.find(x => x.id === lim.dataset.wlim); await api("/api/wallet/update", { id: a.id, limit: Math.max(1, Math.min(20, a.limit + +lim.dataset.d)) }); }
    await walletData(true); painted.wallet = null; paintWallet();
  });

  async function pSettings() {
    shell(`<div class="head"><div><h1>设置</h1><p>改完立即生效，悬浮窗、应用窗口和右侧浏览器同步。</p></div></div><div class="set" id="set"></div>`);
    $("#set").dataset.tab = setTab();
    const st = S.settings, h = st.hud;
    const sw = (k, on) => `<button class="sw ${on ? "on" : ""}" data-sw="${k}" role="switch" aria-checked="${on}"></button>`;
    const segm = (k, val, opts) => `<div class="seg">${opts.map(([v, t]) => `<button class="${String(val) === String(v) ? "on" : ""}" data-seg="${k}" data-v="${v}">${t}</button>`).join("")}</div>`;
    if (S.project_key && (!projInfo || projInfo.name !== S.project_key)) projInfo = await api("/api/project?name=" + encodeURIComponent(S.project_key));
    const proj = S.project_key ? projInfo : null;
    const editing = document.activeElement && ["pj-root", "pj-brief"].includes(document.activeElement.id);
    if (editing) return; // 正在打字时不重画
    setTimeout(() => paintWallet(), 0);
    setTimeout(() => loadConnect(), 0);
    if (part("set", $("#set"), `
      <div class="group" data-g="proj"><h2>当前项目</h2><div class="card">
        <div class="row"><div class="lbl"><b>${esc(S.project_key ? S.project : "无项目")}</b><span>${S.project_key ? "这个项目有自己的阵容和职能配置" : "通用阵容；派活记在“通用”下"}</span></div><button class="btn sm" id="sw-proj">${icon("folder")}切换 / 新建</button></div>
        ${proj ? `<div class="row col"><div class="lbl"><b>项目文件夹</b><span>agent 在这里干活</span></div><input class="inp" id="pj-root" value="${esc(proj.root)}"></div>
        <div class="row col"><div class="lbl"><b>项目说明</b><span>所有 agent 接活时都会先读这一段</span></div><textarea class="inp" id="pj-brief" rows="8">${esc(proj.brief)}</textarea>
          <div class="row-end"><button class="btn ghost sm" id="pj-rm">移除这个项目</button><button class="btn primary sm" id="pj-save">保存</button></div></div>` : ""}
      </div></div>
      <div class="group" id="connect-g" data-g="connect"><h2>接入</h2><div class="card"><div class="empty small">读取中…</div></div></div>
      <div class="group" id="wallet-g" data-g="wallet"><h2>供应商</h2><div class="card"><div class="empty small">读取中…（第一次要扫一下本机的 key，稍等）</div></div></div>
      <div class="group" data-g="chat"><h2>聊天室 <span class="small muted" style="font-weight:400">· 每个频道的默认规则和上限</span></h2><div class="card">
        <div class="row"><div class="lbl"><b>没 @ 人时谁来回（默认）</b><span>自动 = 优先用便宜的 API 队员，没有就用主位办公室战备里的第一位。每个频道还能在频道设置里单独改</span></div>
          <select class="inp sm" data-chatset="duty"><option value="auto" ${st.chat.duty === "auto" ? "selected" : ""}>自动（推荐）</option><option value="none" ${st.chat.duty === "none" ? "selected" : ""}>没人回（只记录）</option></select></div>
        ${[["talk_rounds", "群聊默认几轮", "每轮每人最多说一次", 1, 3], ["talk_max", "一次群聊最多几条", "到了就收尾，防止聊个没完", 2, 30], ["talk_chars", "群聊每条最多几个字", "超出的截掉", 100, 3000],
           ["context", "给队员的上下文最多几个字", "压缩要点 + 最近的消息，放满为止", 2000, 40000], ["compress_at", "没压缩的部分到多少字自动压缩", "用 API 队员把旧消息压成要点；没有 API 队员就截断", 4000, 100000],
           ["max_running", "一个频道同时最多几单在跑", "多了的不派，提示等前面做完", 1, 10], ["hops", "队员之间互相 @ 最多接力几次", "防止两个队员互相踢皮球（主人 @ 的不算）", 1, 10],
           ["max_text", "一条消息最多几个字", "超出的截掉", 500, 50000]]
          .map(([k, t, d, lo, hi]) => `<div class="row"><div class="lbl"><b>${t}</b><span>${d}</span></div><input class="inp sm num" type="number" min="${lo}" max="${hi}" value="${esc(st.chat[k])}" data-chatset="${k}"></div>`).join("")}
      </div></div>
      <div class="group" data-g="sched"><h2>调度</h2><div class="card">
        <div class="row"><div class="lbl"><b>屏幕锁</b><span>录屏、操控电脑的活一次只放一个，其余排队${(S.scheduler || {}).screen && S.scheduler.screen.length ? " · 现在 " + esc(S.scheduler.screen.join("、")) + " 在用" : ""}</span></div>${sw("sched.screen_lock", (S.scheduler || {}).screen_lock !== false)}</div>
        ${[["codex", "GPT 额度"], ["deepseek", "DeepSeek 账户"], ["antigravity", "反重力额度"]].map(([b, t]) => { const sc = S.scheduler || { limits: {}, used: {} }; return `<div class="row"><div class="lbl"><b>${t}同时最多</b><span>超过就排队${sc.used && sc.used[b] ? ` · 现在 ${sc.used[b]} 个在跑` : ""}</span></div>
          <div class="stepper"><button data-slim="${b}" data-d="-1">−</button><b>${sc.limits?.[b] || "—"}</b><button data-slim="${b}" data-d="1">+</button></div></div>`; }).join("")}
        <div class="row"><div class="lbl"><b>API 账户</b><span>每个账户的上限在上面供应商里调</span></div></div>
      </div></div>
      <div class="group" data-g="hud"><h2>悬浮窗</h2><div class="card">
        <div class="row"><div class="lbl"><b>显示悬浮窗</b><span>挂在屏幕边上，随时看到谁在干活、额度还剩多少</span></div>${sw("hud.enabled", h.enabled)}</div>
        <div class="row"><div class="lbl"><b>位置</b><span>也可以直接拖着胶囊放到屏幕任意位置，靠近边缘会自动吸附</span></div>
          <div class="dock-pick">${[["top", "顶部"], ["bottom", "底部"], ["right", "右侧"], ["left", "左侧"], ["float", "悬浮"]].map(([v, t]) => `<button class="dock-opt ${h.dock === v ? "on" : ""}" data-seg="hud.dock" data-v="${v}"><span class="mini-screen"><i class="${v}"></i></span>${t}</button>`).join("")}</div></div>
        <div class="row"><div class="lbl"><b>显示方式</b><span>头像最省地方；只留小人是全身站在桌面上，没有条形</span></div>${segm("hud.view", h.view === "scene" ? "scene" : "avatar", [["avatar", "头像"], ["scene", "只留小人"]])}</div>
        <div class="row"><div class="lbl"><b>材质</b><span>液态玻璃、清透、磨砂会透出后面的桌面；石墨和纯黑不透，看字最清楚</span></div>${segm("hud.material", h.material || "graphite", [["glass", "液态玻璃"], ["clear", "清透"], ["frost", "磨砂"], ["graphite", "石墨"], ["ink", "纯黑"]])}</div>
        <div class="row"><div class="lbl"><b>专注模式</b><span>关闭普通进度弹窗。仍可手动打开工作台，连续请求错误会立即提醒</span></div>${sw("hud.focus", h.focus)}</div>
        <div class="row"><div class="lbl"><b>派活时自动弹出</b><span>有任务开始或完成时，悬浮窗自己展开到最上层（专注模式下不弹）</span></div>${sw("hud.autopop", h.autopop)}</div>
        <div class="row"><div class="lbl"><b>弹出停留</b><span>自动展开后多久收起</span></div>${segm("hud.stay", h.stay, [[4, "4 秒"], [6, "6 秒"], [10, "10 秒"], [0, "不收起"]])}</div>
        <div class="row"><div class="lbl"><b>空闲时缩成小球</b><span>没人干活多久后，只留一个小圆头像</span></div>${segm("hud.ball_min", h.ball_min ?? 3, [[3, "3 分钟"], [10, "10 分钟"], [0, "不缩"]])}</div>
        <div class="row"><div class="lbl"><b>空闲时自动隐藏</b><span>有活开工会自己出来；也可以从菜单栏图标里打开</span></div>${segm("hud.hide_min", h.hide_min ?? 20, [[20, "20 分钟"], [60, "1 小时"], [0, "不隐藏"]])}</div>
        <div class="row"><div class="lbl"><b>完成提醒</b><span>任务完成时弹出完成卡片</span></div>${sw("hud.notify_done", h.notify_done)}</div>
        <div class="row"><div class="lbl"><b>记忆提问</b><span>队员想让你记住一条时弹窗问你，15 秒不理会自己收起</span></div>${sw("hud.ask_pop", h.ask_pop !== false)}</div>
      </div></div>
      <div class="group" data-g="general"><h2>通用</h2><div class="card">
        <div class="row"><div class="lbl"><b>自动装配</b><span>重新看一遍这台电脑上的 agent，按能力分好职能、排好阵容</span></div><button class="btn sm" data-setup>重新评估</button></div>
        <div class="row"><div class="lbl"><b>开机自动打开</b><span>开机登录后自动启动 agentbus</span></div>${sw("login", st.login)}</div>
        <div class="row"><div class="lbl"><b>主窗口外观</b><span>跟随悬浮窗时用同一种材质；清透太透，字会看不清，这个窗口改用石墨</span></div>${segm("theme", ["light", "dark"].includes(st.theme) ? st.theme : "system", [["system", "跟随悬浮窗"], ["light", "浅色"], ["dark", "深色"]])}</div>
        <div class="row"><div class="lbl"><b>语言</b><span>默认跟随系统：中文系统显示中文，其他显示英文</span></div><div>${segm("lang", st.lang || "system", [["system", "跟随系统"], ["en", "English"], ["zh", "<span data-notr>中文</span>"]])}</div></div>
      </div></div>
      <div class="group" data-g="about"><h2>关于</h2><div class="card">
        ${S.update?.available ? `<div class="row"><div class="lbl"><b>有新版本 ${esc(S.update.latest)}</b><span>${esc(String(S.update.notes || S.update.name || "").split("\n").filter(Boolean)[0] || "")}</span></div>${updateActions(S.update)}</div>` : ""}
        <div class="row"><div class="lbl"><b>agentbus ${esc(st.version || "")}</b><span>本地服务 <span class="code-inline">http://127.0.0.1:8790</span> · 数据在 <span class="code-inline">~/.agentbus</span></span></div></div>
        <div class="row"><div class="lbl"><b>检查更新</b><span data-notr>${nativeUpdates()?updText("每 6 小时检查一次。点立即更新后，等工单结束再安装并重启。","Checks every 6 hours. Updates wait for jobs to finish, then install and restart."):updText("每 6 小时自动检查一次，有新版本时设置图标上会亮一个点。","Checks every 6 hours. A dot on Settings indicates an update.")}</span></div><button class="btn sm" data-updcheck>现在检查</button></div>
        <div class="row"><div class="lbl"><b>GitHub 仓库</b><span>owner/name，比如 someone/agentbus</span></div><input class="inp sm" style="width:220px" data-updrepo value="${esc(st.update_repo || "")}" placeholder="owner/name"></div>
        <div class="row col" id="upd-res" hidden></div>
        <div class="row"><div class="lbl"><b>新手引导</b><span>一步步看每个地方是干什么的</span></div><button class="btn sm" data-tour>重新看一遍</button></div>
        <div class="row"><div class="lbl"><b>在主位里怎么派活</b><span>单派一个、同时派几个、看结果，带示例说法</span></div><button class="btn sm" data-tour="lead">看看</button></div>
        <div class="row"><div class="lbl"><b>接入主位</b><span>把 agentbus 的工具（派活、看额度、握手）装进主位 ${esc((A(S.lead) || {}).name || "")}，装一次就行</span></div><button class="btn sm" data-connect-lead>接入</button></div>
        <div class="row"><div class="lbl"><b>在主位里用</b><span>派活 <span class="code-inline">agentbus ask &lt;队员或职能&gt; "任务" --tag 职能</span>；MCP 工具 <span class="code-inline">agentbus_*</span></span></div></div>
      </div></div>`)) {
      painted.wallet = null;
      const save = $("#pj-save");
      if (save) save.onclick = async () => { if (await api("/api/project/brief", { name: S.project_key, brief: $("#pj-brief").value, root: $("#pj-root").value.trim() })) { projInfo = null; toast("项目说明已保存", "folder"); } };
      $("#sw-proj").onclick = e => { e.stopPropagation(); openProjPop($("#sw-proj")); };

      const rm = $("#pj-rm");
      if (rm) rm.onclick = async () => {
        if (rm.dataset.sure !== "1") { rm.dataset.sure = "1"; rm.textContent = "再点一次确认移除（文件不会删）"; return; }
        const n = S.project_key;
        if (await api("/api/project/remove", { name: n })) { projInfo = null; toast(`已移除项目「${n}」，文件都还在`, "folder"); }
      };
    }
  }
  document.addEventListener("click", async e => {
    if (route.page !== "settings") return;
    const s = e.target.closest("[data-sw]"), g = e.target.closest("[data-seg]");
    const set = async (k, v) => {
      const body = k.startsWith("hud.") ? { hud: { [k.slice(4)]: v } } : { [k]: v };
      if (k.startsWith("hud.")) S.settings.hud[k.slice(4)] = v; else S.settings[k] = v;
      if (k === "theme" || k === "hud.material") applySkin(S.settings);
      painted.set = null; pSettings();
      if (await api("/api/settings", body)) { toast("已保存", "settings"); if (k === "lang") I18N.sync(v); }
    };
    const sl = e.target.closest("[data-slim]");
    if (sl) { const sc = S.scheduler; const n = Math.max(1, Math.min(20, (sc.limits[sl.dataset.slim] || 3) + +sl.dataset.d)); sc.limits[sl.dataset.slim] = n; painted.set = null; pSettings(); if (await api("/api/settings", { scheduler: { limits: { [sl.dataset.slim]: n } } })) toast("已保存", "settings"); return; }
    if (s && s.dataset.sw === "sched.screen_lock") { const v = !s.classList.contains("on"); S.scheduler.screen_lock = v; painted.set = null; pSettings(); if (await api("/api/settings", { scheduler: { screen_lock: v } })) toast(v ? "屏幕锁开了" : "屏幕锁关了", "settings"); return; }
    if (s) return set(s.dataset.sw, !s.classList.contains("on"));
    if (g) { const v = g.dataset.v; return set(g.dataset.seg, /^\d+$/.test(v) ? Number(v) : v); }
  });

  fetch("/api/catalog").then(r => r.json()).then(c => { if(!Array.isArray(c?.categories))return; CAT = c; c.categories.forEach(x => (catName[x.id] = x.name)); painted = { __shell: painted.__shell }; S && paint(); });
  connect();
})();
