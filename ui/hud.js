// agentbus 悬浮窗：收起是一颗胶囊，点开是面板；有任务开始/完成时自己弹出来，过几秒收回去。
// 顶部停靠是又宽又矮的长条，侧边停靠是窄长条；两种都能切“头像 / 场景”视图，额度显示在各自队员名下。
(() => {
  const { U, icon, robot, esc, avatar, brandMark, STATE, clock, costText } = AB;
  const $ = s => document.querySelector(s);
  const T = window.__TAURI__;
  const report = msg => fetch("/api/hudlog?m=" + encodeURIComponent(msg)).catch(() => {});
  const invoke = (cmd, args) => (T && T.core ? T.core.invoke(cmd, args).catch(e => report(cmd + " 失败：" + e)) : Promise.resolve());
  const PAD = 14;
  // 鼠标穿透：收起时透明留白处让点击落到下面的窗口（由 __hudHover 按光标落点开关）
  let through = false;
  const setThrough = v => { if (v !== through) { through = v; invoke("hud_through", { on: v }); } };
  const island = $("#island"), pill = $("#pill"), panel = $("#panel"), row = $("#row"), troupeEl = $("#troupe"), askEl = $("#ask");
  // 「小人」样式（view=scene）：收起时只有一颗 logo 球 + 在干活的小人，全透明；点球展开面板，展开后一直开着，再点才收
  let rotation = 0, changeAt = 0;
  const directSince = new Map();
  const troupe = () => view === "scene";
  // 每位主位一间办公室。单纯打开应用、聊天、等待接入、历史记录都不能触发办公室。
  const offices = () => ((S && S.offices) || []).flatMap(o => {
    const agent = S.agents.find(a => a.id === o.agent);
    if (!agent || agent.sealed || o.agent === "claude") return [];
    const groups = o.groups.filter(g => g.active && !g.direct && (g.dispatched || (g.joined && g.live)));
    return groups.length ? [{ ...o, groups, groupId: groups.length === 1 ? groups[0].id : "" }] : [];
  });
  const soloAgents = active => {
    const grouped = new Set(active.flatMap(o => [o.agent, ...o.groups.flatMap(g => g.members)]));
    return activeFaces().filter(a => !a.sealed && !grouped.has(a.id) && (a.state === "working" || a.state === "queued" || (a.observed_only && (a.in_use || a.foreground))));
  };
  const officeCaption = active => active.length === 1 ? active[0].name : active.length ? active.length+" 间办公室" : "";
  const officeTeam = o => [...new Set(o.groups.flatMap(g => g.members))].filter(id => id !== o.agent && !["off", "absent"].includes(A(id).state));
  const officeBusy = o => [o.agent, ...officeTeam(o)].filter(id => A(id).state === "working").length;
  const officeOf = r => r && (offices().find(o => r.room && o.groups.some(g => g.id === r.room)) || offices().find(o => o.agent === r.agent || o.groups.some(g => g.members.includes(r.agent))));
  let aimed = ""; // 鼠标指着哪一间：条形那行字换成这一间的情况
  let joinNote = null; // 点了「接入」之后的反馈卡：这个窗口怎么拿到握手（装了钩子 / 兜底选项）
  let memo = null; // 队员想让他记住的一条
  const asking = () => !!(joinNote || memo || (S && (S.join_ask || []).length));
  // 专注模式：只保持折叠；鼠标移上去（或点一下）右边弹出一张进度小卡片
  const focus = () => !!(S && S.settings.hud.focus);
  // 鼠标移到收起的悬浮窗上：旁边弹出一颗专注圆按钮，移开就收。
  // 窗口两边一直留着放按钮的透明空间（顶部 / 底部 / 悬浮时两边各留，胶囊保持居中），这块空间点得穿
  const PEEK = 176; // 左边注意力，右边专注和出门合成的一颗
  let peekOn = false, peekT = null;
  const focusPeek=$("#focus-peek");
  const peekEl = $("#peek"); // 有新对话在问接不接入：收起时也用透明横排，卡片和胶囊并排
  let officeSel = null; // 在面板里看哪一间办公室
  const LOGO = `<span class="logo"><img src="assets/app-icon-128.png?v=cats1" alt=""></span>`;

  let openMsg = null;
  let S = null, open = false, pinned = false, closeTimer = null, doneCard = null, known = null, dock = "top", edge = "top", view = "avatar";
  // 空闲：没人干活 3 分钟缩成小球，20 分钟自己藏起来；有活开工或从菜单栏叫出来就醒
  let lastBusy = Date.now(), ball = false, idleHidden = false;
  // edge = 贴在屏幕哪条边（top / bottom / left / right）；dock = 排版用：底部和顶部一样是宽条
  const A = id => (S.agents.find(a => a.id === id) || { id, name: (S.names || {})[id] || id, color: "#888", acts: [], state: "off" });
  const {externalStatus} = AB;
  const clientHint = a => a.observed_only ? [a.name,a.client_label].join(" · ") : [a.name, a.client_label, a.state === "working" ? "在干活" : a.open_via?.length ? "待命" : (STATE[a.state] || STATE.off).t].filter(Boolean).join(" · ");
  function ring(a, size) {
    const working = a.state === "working";
    const using = a.observed_only && (a.foreground || a.in_use); // 外部软件只知道正开着用
    const dots = orbit(working ? sessionsOf(a) : [{ key: "-", via: !using ? "idle" : !a.foreground && a.open_via?.includes("cli") ? "cli" : "desktop", tint: using ? "" : ["manual", "queued"].includes(a.state) ? STATE[a.state].c : "" }], size, working);
    return `<span class="client-face" data-client="${esc(a.id)}" title="${esc(clientHint(a))}"><span class="ring ${working ? "working" : ""}">${avatar(a, size)}</span>${dots}</span>`;
  }
  const qcls = a => a.billing === "deepseek" ? "gold" : a.billing === "codex" ? "hp" : "";
  const crew = () => S.agents.filter(a => a.place === "office" || a.direct || a.foreground || a.in_use || a.open_via?.length);
  const activeFaces = () => S.agents.filter(a => a.state === "working" || a.state === "queued" || a.foreground || a.in_use || a.open_via?.includes("cli"))
    .sort((a,b) => Number(b.foreground)-Number(a.foreground) || Number(b.state==="working")-Number(a.state==="working"));
  let selectedJob = null;
  const runOf = id => (id === role && selectedJob && S.running.find(r => r.id === selectedJob && r.agent === id)) || S.running.find(r => r.agent === id && !r.queued) || S.running.find(r => r.agent === id);
  const subject = r => r.subject || r.headline || "处理任务";
  const action = r => r.brief && r.brief !== "执行工具操作" ? r.brief : r.headline || subject(r);
  const directClock = a => directSince.has(a.id) ? `<span class="clock" title="从检测到工作开始计时" data-since="${directSince.get(a.id)}"></span>` : "";
  const shortQ = t => String(t || "").replace("体力 ", "⚡").replace(" · 周 ", " 周");

  // ---------- 材质 ----------
  // 玻璃和磨砂要透出桌面，只有应用外壳办得到：网页把每块玻璃的位置、圆角报过去，系统在网页下面画，动画期间逐帧跟着走
  const MATERIALS = [["glass", "液态玻璃"], ["clear", "清透"], ["frost", "磨砂"], ["graphite", "石墨"], ["ink", "纯黑"]];
  let material = "", materialAt = 0, native = false, lensT = 0, lensRaf = 0, lensSig = "", lensBusy = false;
  async function applyMaterial(m) {
    if (!MATERIALS.some(([k]) => k === m)) m = "graphite";
    if (m === material) return;
    material = m;
    const ok = T && T.core ? await T.core.invoke("hud_material", { kind: m }).catch(() => null) : null;
    if (material !== m) return;
    native = !!ok; lensSig = "";
    document.body.dataset.material = m;
    document.body.dataset.native = !T ? "web" : ok ? "yes" : "no";
    lens(400);
  }
  // getComputedStyle 返回实时样式。同一块玻璃逐帧复用，元素移除后可以一起回收。
  const lensStyles = new WeakMap();
  function lensStyle(el) {
    let cs = lensStyles.get(el);
    if (!cs) lensStyles.set(el, cs = getComputedStyle(el));
    return cs;
  }
  function lensShapes() {
    const out = [];
    for (const el of document.querySelectorAll("#island, #pill, #pill .team, #pill .strip, #ask .ask, #dk-toast, #focus-dropdown, .peek-wing .fz")) {
      const cs = lensStyle(el);
      if (cs.getPropertyValue("--lens").trim() !== "1" || cs.visibility === "hidden") continue;
      const r = el.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) continue;
      let a = 1; // 玻璃比网页内容早一帧到：淡入淡出时压低一点，不会先冒出一块空玻璃
      for (let n = el; n && n !== document.body; n = n.parentElement) a *= Number(lensStyle(n).opacity);
      if (a < .02) continue;
      const n = v => Math.round(v * 100) / 100;
      out.push([n(r.left), n(r.top), n(r.width), n(r.height), n(Math.min(parseFloat(cs.borderTopLeftRadius) || 0, r.height / 2, r.width / 2)), n(a * a), n(parseFloat(cs.getPropertyValue("--tint")) || 0)]);
    }
    return out;
  }
  function lens(ms = 0) {
    if (!native) return;
    lensT = Math.max(lensT, performance.now() + ms);
    if (!lensRaf) lensRaf = requestAnimationFrame(lensTick);
  }
  function lensTick() {
    lensRaf = 0;
    if (!native) return;
    if (!lensBusy) {
      const shapes = lensShapes(), sig = JSON.stringify([shapes, innerWidth, innerHeight, dock]);
      if (sig !== lensSig) {
        lensSig = sig; lensBusy = true;
        T.core.invoke("hud_glass", { shapes, width: innerWidth, height: innerHeight, dock }).catch(() => {}).then(() => { lensBusy = false; });
      }
    }
    if (lensBusy || performance.now() < lensT) lensRaf = requestAnimationFrame(lensTick);
  }
  for (const ev of ["transitionrun", "animationstart"]) document.addEventListener(ev, e => {
    if (e.target.matches?.(".island, .team, .strip, .fz, .fz *, .peek-wing, #focus-dropdown, .ask, .dk-toast")) lens(600);
  });
  window.addEventListener("resize", () => lens(80));

  // ---------- 外观 ----------
  function look(on) {
    const old = panel.querySelector(".look:not(.bye)");
    if (on === undefined) on = !old;
    if (old && !on) { old.classList.add("bye"); setTimeout(() => { old.remove(); layout(); }, 130); return true; }
    if (!on || old) return false;
    const el = document.createElement("div");
    el.className = "look"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "外观");
    el.innerHTML = lookHTML(); panel.append(el);
    AB.slide(el.querySelector(".look-seg"));
    layout();
    return true;
  }
  const VIEWS = [["avatar", "头像"], ["scene", "只留小人"]];
  const lookHTML = () => `<div class="look-m" role="group" aria-label="材质">${MATERIALS.map(([k, t]) => `<button data-material="${k}" class="${material === k ? "on" : ""}" aria-pressed="${material === k}"><span class="sw ${k}"><i></i></span>${t}</button>`).join("")}</div>
    <div class="look-r"><span>收起时显示</span><div class="look-seg">${VIEWS.map(([k, t]) => `<button class="${view === k ? "on" : ""}" data-view="${k}">${t}</button>`).join("")}</div></div>
    <button class="look-r look-t" role="switch" data-askset aria-checked="${S.settings.hud.ask_pop !== false}"><span>队员想记东西时弹窗问我</span><i class="tg"></i></button>
    ${T && document.body.dataset.native === "no" ? `<p class="look-n">玻璃和磨砂要等 agentbus 应用更新后才能透出桌面。</p>` : ""}`;
  panel.addEventListener("click", e => {
    if (e.target.closest("[data-look]")) { look(); pinned = true; clearTimeout(closeTimer); return; }
    const t = e.target.closest(".look [data-askset]");
    if (t) {
      const on = t.getAttribute("aria-checked") !== "true";
      t.setAttribute("aria-checked", on); S.settings.hud.ask_pop = on;
      fetch("/api/settings", { method: "POST", body: JSON.stringify({ hud: { ask_pop: on } }) });
      return;
    }
    const m = e.target.closest(".look [data-material]"), v = e.target.closest(".look [data-view]");
    if (m) {
      materialAt = Date.now(); S.settings.hud.material = m.dataset.material; applyMaterial(m.dataset.material);
      for (const b of panel.querySelectorAll(".look [data-material]")) { b.classList.toggle("on", b === m); b.setAttribute("aria-pressed", b === m); }
      fetch("/api/settings", { method: "POST", body: JSON.stringify({ hud: { material: m.dataset.material } }) });
    }
    if (v) { for (const b of panel.querySelectorAll(".look [data-view]")) b.classList.toggle("on", b === v); AB.slide(v.parentElement); }
  });
  panel.addEventListener("pointerdown", e => { if (!e.target.closest(".look, [data-look]")) look(false); });

  // ---------- 窗口尺寸 ----------
  let lastWin = null;
  const offset = () => (S ? Number(S.settings.hud[dock === "top" ? "offset_top" : "offset_side"] || 0) : 0);
  const fpos = () => S ? { cx: Number(S.settings.hud.float_x) || null, cy: Number(S.settings.hud.float_y) || null } : {};
  const anchorSize = () => dock === "top" ? 0 : (pill.offsetHeight || 120) + PAD * 2; // 侧边：以收起时的胶囊中心为准
  // 收起时窗口一直留着放专注按钮的透明空间：鼠标移上去只让按钮淡入，窗口不变大小——
  // 悬停时再改窗口大小会触发移出 / 移入，来回抽搐、要悬停好几次才出来
  const PILL = 460, ROOMS = 560; // 胶囊最长：再长就先收消耗，再截标题
  const panelWidth = () => Math.min(dock === "top" ? Math.max(880, crew().length * 96 + 262) : 422, (screen.availWidth || 1024) - 34);
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(Math.max(lo, hi), v));
  const area = () => ({ x: screen.availLeft || 0, y: screen.availTop || 0, w: screen.availWidth, h: screen.availHeight });
  // 窗口两边是透明的，整个窗口不出屏幕；胶囊在窗口里再往边上挪，能一直贴到离屏幕边 8 像素
  const EDGE = 8;
  const midX = () => { const a = area(); return dragging ? drag.cx : edge === "float" ? Number(S.settings.hud.float_x) || a.x + a.w / 2 : a.x + a.w / 2 + offset(); };
  const holdX = (cx, core) => { const a = area(); return clamp(cx, a.x + EDGE + core / 2, a.x + a.w - EDGE - core / 2); };
  function shift(core, h) {
    let x = 0;
    if (T && S && dock === "top") {
      const a = area(), w = Math.ceil(winSize(core, h).w), cx = midX();
      x = Math.round(holdX(cx, core) - clamp(cx, a.x + 4 + w / 2, a.x + a.w - 4 - w / 2));
    }
    island.style.setProperty("--sx", x + "px");
  }
  function winSize(w, h, core = w) {
    const ex = !open ? (dock === "top" || edge === "float" ? PEEK * 2 : PEEK) : 0;
    // 顶部：开着、收着、胶囊文字变长变短，窗口都一样宽。宽度一变内容就要横跳一帧；多出来的透明处点击会穿过去
    // core 是动画结束后内容的宽度，按钮的位置只按它留，不按动画途中的宽度留
    if (dock === "top") w = Math.max(w, core + ex, S ? panelWidth() : 0, Math.min(ROOMS + PEEK * 2, (screen.availWidth || 1024) - 34));
    return dock === "top" ? { w: w + PAD * 2, h: Math.max(h + PAD + 4, !open ? 44 : 0) } : { w: w + PAD + 6 + ex, h: Math.max(h + PAD * 2, !open ? 48 : 0) };
  }
  function setWindow(w, h, core) {
    const s = winSize(w, h, core);
    const f = fpos();
    const key = `${edge}:${Math.ceil(s.w)}x${Math.ceil(s.h)}:${offset()}:${f.cx},${f.cy}`;
    if (key === lastWin || dragging) return;
    lastWin = key;
    invoke("hud_resize", { w: Math.ceil(s.w), h: Math.ceil(s.h), dock: edge, offset: offset(), anchor: edge === "float" ? 40 : anchorSize(), cx: f.cx, cy: f.cy });
  }
  function measure() {
    if (!open && (troupe() || asking() || !deskToast.hidden)) return { w: Math.max(38, row.scrollWidth), h: Math.max(38, row.scrollHeight) };
    if (!open && ball) return { w: 34, h: 34 };
    if (!open && dock === "top") { // 太长时先收起消耗，再截工单标题；末尾的“新交付”始终看得全
      const max = document.body.classList.contains("in-rooms") ? ROOMS : PILL;
      const strip = pill.querySelector(":scope > .strip"), first = blocks()[0]; // 描边的光晕伸在条外面，不能算进宽度
      const wide = () => max === ROOMS ? strip.offsetLeft + strip.offsetWidth - first.offsetLeft : pill.scrollWidth;
      pill.style.removeProperty("--tx");
      const cost = pill.querySelector(".cost");
      if (cost) { cost.hidden = false; if (wide() > max) cost.hidden = true; }
      const over = wide() - max, txt = pill.querySelector(".txt");
      if (over > 0 && txt) pill.style.setProperty("--tx", Math.max(110, txt.offsetWidth - over) + "px");
      return { w: Math.min(max, wide()), h: 34 };
    }
    if (!open) return { w: 34, h: pill.offsetHeight }; // 窗体贴合胶囊：多出来的深色底会被专注按钮压住
    const pop = panel.querySelector(".look:not(.bye)"); // 外观面板比队员页高时，把面板撑到放得下
    panel.style.minHeight = pop ? pop.offsetTop + pop.offsetHeight + 8 + "px" : "";
    return { w: panel.offsetWidth, h: panel.offsetHeight };
  }
  let shrinkT = null, winBox = { w: 0, h: 0 };
  function layout() {
    if(dropdown&&!open)return;
    const t = measure();
    const cur = island.getBoundingClientRect();
    shift(t.w, t.h);
    // 收起状态（小人 / 办公室图标）：变大马上变，变小等内容稳定 1.5 秒再缩，免得小人退场时窗口一抽一抽
    if (!open && (troupe() || asking())) {
      island.style.width = t.w + "px";
      island.style.height = t.h + "px";
      clearTimeout(layout.t);
      if (t.w >= winBox.w && t.h >= winBox.h) { clearTimeout(shrinkT); shrinkT = null; winBox = t; setWindow(t.w, t.h); }
      else if (!shrinkT) shrinkT = setTimeout(() => { shrinkT = null; const n = measure(); winBox = n; setWindow(n.w, n.h); }, 1500);
      return;
    }
    clearTimeout(shrinkT); shrinkT = null;
    winBox = t;
    const resized = island.style.width !== t.w + "px" || island.style.height !== t.h + "px";
    // 先按新旧两个尺寸里大的撑开窗口，动画放完再收到新尺寸
    setWindow(Math.max(t.w, cur.width), Math.max(t.h, cur.height), t.w);
    clearTimeout(layout.t);
    layout.t = setTimeout(() => setWindow(t.w, t.h), 400);
    island.style.width = t.w + "px";
    island.style.height = t.h + "px";
    lens(resized ? 480 : 0);
  }
  // 开合时新旧内容交叠淡入淡出：胶囊化开成面板，面板收回成胶囊，中间不闪空
  let easeT = null, ghost = null;
  function ease(v) {
    clearTimeout(easeT); ghost?.remove(); ghost = null;
    island.classList.remove("closing");
    if (v) {
      if (pill.offsetWidth) {
        ghost = pill.cloneNode(true);
        ghost.removeAttribute("id"); ghost.className = "pill ghost"; ghost.setAttribute("aria-hidden", "true"); ghost.inert = true;
        island.append(ghost);
      }
    } else island.classList.add("closing");
    easeT = setTimeout(() => { ghost?.remove(); ghost = null; island.classList.remove("closing"); }, 320);
  }
  function setOpen(v, opts = {}) {
    if (!v) panel.querySelector(".look")?.remove();
    if(dropdown&&opts.auto)return;
    if(dropdown)closeDrop(true);
    clearTimeout(closeTimer);
    if (v !== open) hideToast();
    if (v) { hidePeek(true); setThrough(false); }
    if (opts.pin !== undefined) pinned = opts.pin;
    if (v !== open) {
      ease(v);
      open = v;
      island.classList.toggle("open", v);
      pill.setAttribute("aria-expanded", v);
      if (v) { openedAt = Date.now(); invoke("hud_front"); ABDesk.newSince = seen; loadJobs(); }
    }
    render();
    if (v && opts.auto && !pinned) { const stay = S.settings.hud.stay; if (stay > 0) closeTimer = setTimeout(() => { doneCard = null; setOpen(false); }, stay * 1000); }
  }

  // ---------- 工单摘要：胶囊写清在干哪一单、有几单新结果 ----------
  const SEEN_KEY = "ab-hud-seen-v1";
  let jobs = [], jobsRev = "", jobsBusy = false, shownRun = "", seen = Date.now() / 1000;
  try { seen = Number(localStorage.getItem(SEEN_KEY)) || seen; localStorage.setItem(SEEN_KEY, seen); } catch {}
  async function loadJobs() {
    if (jobsBusy || !S || idleHidden || S.settings.hud.enabled === false) return;
    jobsBusy = true;
    const d = await fetch("/api/desk/overview?hud=1&rev=" + encodeURIComponent(jobsRev)).then(r => r.json()).catch(() => null);
    jobsBusy = false;
    if (!d || !Array.isArray(d.jobs)) return;
    jobs = d.jobs;
    jobsRev = d.rev || ""; // 兼容尚未重启的旧服务
    if (open && !role && !officeSel && (tab === "desk" || tab === "crew")) markSeen();
    render();
  }
  function markSeen() { seen = Date.now() / 1000; try { localStorage.setItem(SEEN_KEY, seen); } catch {} }
  // 有活在跑、面板开着：5 秒看一次；平时 20 秒（开工收工、展开面板时会马上看）
  let jobsAt = 0, ranAt = 0;
  setInterval(() => {
    if (open || (S && S.running.length)) ranAt = Date.now();
    if (Date.now() - ranAt > 60000 && Date.now() - jobsAt < 19000) return; // 收工后再勤看一分钟，等验收结果
    jobsAt = Date.now(); loadJobs();
  }, 5000);
  const jobOf = r => r && jobs.find(j => j.id === r.id);
  const jobTitle = r => jobOf(r)?.task || subject(r);
  const news = () => jobs.filter(j => j.end > seen && !j.child && !j.review && ["replied", "failed"].includes(j.state)).sort((a, b) => b.end - a.end);
  const newsHTML = () => {
    const l = news(), bad = l.filter(j => j.state === "failed").length, ok = l.length - bad;
    return l.length ? `<span class="news">${ok ? `<em class="ok" title="${ok} 单新交付"><b>${ok}</b><i> 单新交付</i></em>` : ""}${bad ? `<em class="bad" title="${bad} 单失败"><b>${bad}</b><i> 单失败</i></em>` : ""}</span>` : "";
  };
  const progHTML = j => j && j.total ? `<span class="prog"><u><i style="width:${Math.min(100, Math.round(j.done / j.total * 100))}%"></i></u>${j.done}/${j.total} ${esc(j.unit || "")}</span>` : "";

  // ---------- 内容 ----------
  const hasCost = r => !!(r && r.live && typeof r.live === "object" && r.live.text); // 这一轮的消耗（对象）；别的字段名撞上也不至于整个面板白屏
  const liveText = r => hasCost(r) ? r.live.text + (r.live.rate ? ` · ${r.live.rate}` : "") : "";
  // 胶囊里只放一句短话：长路径只留文件名，按显示宽度截（中文算 2），不让原文把悬浮窗撑长
  function clip(t, max = 26) {
    t = String(t || "").replace(/\s+/g, " ").replace(/(?:\/[^\s/]+)+\/([^\s/]+)/g, "$1").trim();
    let w = 0, out = "";
    for (const c of t) { w += c.charCodeAt(0) > 0x2e80 ? 2 : 1; if (w > max) return out.replace(/[，,、 ]+$/, "") + "…"; out += c; }
    return out;
  }
  // 只展示真实的 GPT 请求异常。数字短弹，状态点保留到恢复或过期。
  const OCX_KEY = "ab-hud-gpt-fault-v1", OCX_MS = 4000;
  const ocxPopup = document.createElement("span");
  ocxPopup.className = "ocx-popup";
  ocxPopup.setAttribute("role","status");
  ocxPopup.hidden = true;
  document.body.append(ocxPopup);
  const ocxOrbit = document.createElement("span");
  ocxOrbit.className = "dot-orbit ocx-orbit";
  ocxOrbit.innerHTML = '<i class="sd" aria-hidden="true"></i>';
  let ocxHost = null, ocxTimer, ocxExpiry, ocxUntil = 0, ocxSeen = null;
  try { ocxSeen = JSON.parse(localStorage.getItem(OCX_KEY)); } catch {}
  let shownAgent = "", shownModel = "";
  function gptClient(id, model) {
    const a = S.agents.find(x => x.id === id);
    if (!a || a.sealed || !(id === "codex" || a.clone_of === "codex" || /^codex-\d+$/.test(id))) return false;
    const name = String(model || a.brain?.model || "").trim().split(/[/:]/).pop();
    return !name || /^gpt(?:-|$)/i.test(name);
  }
  panel.addEventListener("desk-selection",syncOcx);
  function statusAnchor() {
    if (open) {
      if (role) return gptClient(role) && panel.querySelector(".rh .client-face");
      if (officeSel) return gptClient(officeSel) && panel.querySelector(".of-card.on .of-h .client-face");
      const selected = panel.querySelector('#desk-root[data-screen="desk"]');
      return tab === "desk" && selected && gptClient(selected.dataset.agent,selected.dataset.model)
        && selected.querySelector(".dk-person .client-face");
    }
    if (troupe()) {
      const active = (S.rooms || []).flatMap(room => room.members);
      return [...troupeEl.querySelectorAll(".fg:not(.gone):not(.leave)")].find(el =>
        gptClient(el.dataset.role) && (active.length ? active.includes(el.dataset.role) : el.dataset.role === S.lead));
    }
    return !ball && gptClient(shownAgent,shownModel) &&
      [...pill.querySelectorAll(".client-face")].find(el => el.dataset.client === shownAgent);
  }
  function detachSignal() {
    if (ocxHost) {
      delete ocxHost.dataset.ocx;
      delete ocxHost.dataset.faultCode;
      ocxOrbit.remove();
      ocxHost = null;
    }
  }
  // 数字从悬浮窗侧边滑出来，和出错的人对齐，4 秒后收回去；对应的点留着颜色直到恢复
  let ocxBye = 0;
  function hideOcx() {
    if (ocxPopup.hidden || ocxBye) return;
    ocxPopup.classList.add("bye");
    ocxBye = setTimeout(() => { ocxBye = 0; ocxPopup.hidden = true; ocxPopup.classList.remove("bye"); }, 190);
  }
  function placeOcx() {
    if (ocxPopup.hidden || ocxBye || open || !ocxHost) return;
    const b = island.getBoundingClientRect(), a = ocxHost.getBoundingClientRect(), w = ocxPopup.offsetWidth, h = ocxPopup.offsetHeight;
    const side = edge === "left" || edge === "right";
    let x = edge === "left" ? b.right + 6 : b.left - w - 6, y = a.top + Math.min(a.height / 2, side ? 25 : 17) - h / 2;
    if (peekOn) { // 专注小卡也在这一侧：让到它外面
      if (side) y = focusPeek.offsetTop + focusPeek.offsetHeight + 5;
      else x = Math.min(b.left - focusPeek.offsetWidth - 8, focusPeek.offsetLeft) - w - 2;
    }
    ocxPopup.style.setProperty("--from", edge === "left" ? "-9px" : "9px");
    ocxPopup.style.left = Math.round(Math.max(1, Math.min(x, innerWidth - w - 1))) + "px";
    ocxPopup.style.top = Math.round(Math.max(1, Math.min(y, innerHeight - h - 1))) + "px";
  }
  // 数字收回去以后，指着那个人再弹一次
  function peekFault() {
    const bead = !open && aimed && pill.querySelector(aimed[0] === "@" ? `.solo [data-client="${CSS.escape(aimed.slice(1))}"] [data-fault-code]` : `.team[data-office="${CSS.escape(aimed)}"] [data-fault-code]`);
    if (!bead || !Array.isArray(S.desk?.ocxSessions?.lanes)) return;
    popping = bead.dataset.slot; clearTimeout(ocxTimer); ocxUntil = Date.now() + OCX_MS; ocxTimer = setTimeout(hideOcx, OCX_MS); syncOcx();
  }
  // 共享头像的会话各自占一个圆点。错误只染对应的点，CLI 保持空心。
  const sessionKey = "ab-hud-gpt-incidents-v2";
  const mapped = new Map();
  let incidents = {}, popping = "", sessionExpiry, sessionDeadline = 0;
  try { incidents = JSON.parse(localStorage.getItem(sessionKey)) || {}; } catch {}
  function unmap(host) {
    const item=mapped.get(host);
    if (!item) return;
    item.track.remove();
    host.classList.remove("ocx-mapped");
    if (item.title == null) host.removeAttribute("title"); else host.title=item.title;
    mapped.delete(host);
  }
  function sessionFaces() {
    const faces=[];
    function add(el,id,job="",model="") {
      if (el && gptClient(id,model)) faces.push({el,id,job});
    }
    if (open) {
      const root=panel.querySelector('#desk-root[data-screen="desk"]');
      if (role) add(panel.querySelector(".rh .client-face"),role,selectedJob);
      else if (officeSel) {
        add(panel.querySelector(".of-card.on .of-h .client-face"),officeSel);
        panel.querySelectorAll(".om-r").forEach(el=>add(el.querySelector(".om-av"),el.dataset.role,el.dataset.run));
      } else if (tab==="desk" && root) {
        add(root.querySelector(".dk-person .client-face"),root.dataset.agent,root.dataset.job,root.dataset.model);
      } else {
        panel.querySelectorAll(".crew .client-face").forEach(el=>add(el,el.dataset.client));
      }
    } else if (troupe()) {
      troupeEl.querySelectorAll(".fg:not(.gone):not(.leave)").forEach(el=>add(el,el.dataset.role));
    } else if (!ball) {
      pill.querySelectorAll(".client-face").forEach(el=>add(el,el.dataset.client));
    }
    return faces;
  }
  // 收起时的头像自带会话点，不再转圈：哪个会话报错就染哪一颗
  const FAULT = { 429: "请求太多被限流", 500: "对方服务出错", 502: "网关出错", 503: "服务暂时不可用", 504: "网关超时" };
  function markFace(el, slots) {
    const bad = slots.filter(s => s.fault), tone = s => s && (s.fault >= 500 ? "error" : "warn");
    const paint = (node, s) => { if (s) { node.dataset.ocx = tone(s); node.dataset.faultCode = s.fault; } else { delete node.dataset.ocx; delete node.dataset.faultCode; } };
    const own = el.querySelector(":scope > .sess");
    own?.querySelectorAll("[data-slot]").forEach(node => paint(node, bad.find(s => s.key === node.dataset.slot)));
    const base = el.title.split("\n异常 ")[0];
    el.title = base + (bad.length ? "\n异常 " + [...new Set(bad.map(s => s.fault))].map(c => c + (FAULT[c] ? " " + FAULT[c] : "")).join("、") : "");
  }
  function mapFace(el, slots) {
    if (el.closest(".rooms, .solo")) return markFace(el, slots);
    const faults = slots.filter(x=>x.fault).length;
    if (!faults && slots.length<2) { unmap(el); return; }
    // 桌面实心在前，CLI 空心紧随。刷新和错误码变化只换颜色，不交换会话的位置。
    slots = slots.slice().sort((a,b)=>Number(a.via==="cli")-Number(b.via==="cli"));
    const signature = slots.map(s=>[s.key,s.via,s.fault||0,s.code!=null].join("/")).join(",");
    let item=mapped.get(el);
    if (item?.signature===signature && item.track.isConnected) return;
    if (!item || item.track.parentElement!==el) {
      unmap(el);
      const track=document.createElement("span");
      track.className="ocx-track";
      track.setAttribute("aria-hidden","true");
      item={track,title:el.getAttribute("title")};
      mapped.set(el,item);
      el.classList.add("ocx-mapped");
      el.append(track);
    }
    const {track,title}=item;
    item.signature=signature;
    el.title=[title,"GPT · "+slots.length+" 个会话"+(faults?" · "+faults+" 个异常":""),
      ...slots.map((s,i)=>(s.via==="cli"?"CLI":s.via==="desktop"?"桌面端":"会话")+" "+(i+1)+" · "+(s.fault||(!s.code?"暂无请求结果":"正常")))
    ].filter(Boolean).join("\n");
    // 和收起时同一套点：绕着头像停住，不转
    track.innerHTML=orbit(slots.map(s=>({key:s.key,via:s.via==="cli"?"cli":"desktop"})),el.offsetWidth||32,true);
    [...track.querySelectorAll("[data-slot]")].forEach((node,i)=>{
      const s=slots[i];
      if (s.fault) { node.dataset.ocx=s.fault>=500?"error":"warn"; node.dataset.faultCode=s.fault; }
    });
  }
  function syncSessions(data) {
    const now=Date.now();
    let deadline=Infinity;
    function read(r) {
      const valid=Number.isInteger(r.code)&&r.code>=100&&r.code<=599&&Number.isFinite(r.at)&&r.at>now-120000&&r.at<=now+5000;
      if (valid) deadline=Math.min(deadline,r.at+120000);
      return {...r,code:valid?r.code:null,fault:valid&&r.code>=400?r.code:0};
    }
    const slots=data.lanes.map(read);
    const faults=[...slots,...(data.unmatched||[]).map(read)].filter(s=>s.fault);
    for (const r of data.flashes||[]) {
      if (!r || now-r.at<0 || now-r.at>=OCX_MS || faults.some(s=>s.key===r.key)) continue;
      const flash=read(r);
      if (!flash.fault) continue;
      faults.push({...flash,recovered:true});
      deadline=Math.min(deadline,r.at+OCX_MS);
    }
    const faces=sessionFaces();
    for(const el of mapped.keys()) if(!faces.some(f=>f.el===el)) unmap(el);
    for(const {el,id,job} of faces) mapFace(el,slots.filter(s=>s.agent===id && (!job||s.job===job)));
    if (deadline!==sessionDeadline) {
      sessionDeadline=deadline;
      clearTimeout(sessionExpiry);
      if (Number.isFinite(deadline)) sessionExpiry=setTimeout(syncOcx,deadline-now+1);
    }
    // 一个新故障只弹一次。多个同时发生时优先 5xx，头像仍分别显示每个会话。
    const fresh=faults.filter(s=>{
      const seen=incidents[s.key];
      return !seen || seen.code!==s.code || (seen.recovered && s.at>seen.at) || s.at-seen.at>=120000;
    }).sort((a,b)=>Math.floor(b.code/100)-Math.floor(a.code/100)||b.at-a.at);
    const next=Object.fromEntries(faults.map(s=>[s.key,{at:s.at,code:s.code,recovered:!!s.recovered}]));
    const serialized=JSON.stringify(next);
    if (JSON.stringify(incidents)!==serialized) {
      incidents=next;
      try { localStorage.setItem(sessionKey,serialized); } catch {}
    }
    if (fresh.length) {
      popping=fresh[0].key;
      clearTimeout(ocxTimer);
      ocxUntil=now+OCX_MS;
      ocxTimer=setTimeout(hideOcx,OCX_MS);
    }
    const current=faults.find(s=>s.key===popping);
    if (!current || now>=ocxUntil) {
      hideOcx();ocxHost=null;
      if(!current)popping="";
      return;
    }
    // 无匹配时数字仍可提醒；只放在悬浮窗边上，不给其他头像上色。
    ocxHost=faces.find(f=>f.id===current.agent&&(!f.job||f.job===current.job))?.el || island;
    showOcx(current.code,current.code>=500?"error":"warn");
  }
  function plainFace(el) {
    if (!el?.querySelector(".ocx-track") && !mapped.has(el)) return el;
    const node=el.cloneNode(true);
    const originals=[el,...el.querySelectorAll(".ocx-mapped")].filter(x=>mapped.has(x));
    const copies=[node,...node.querySelectorAll(".ocx-mapped")].filter(x=>x.classList.contains("ocx-mapped"));
    copies.forEach((copy,i)=>{
      const orig=mapped.get(originals[i]);
      copy.classList.remove("ocx-mapped");
      if (orig?.title==null) copy.removeAttribute("title"); else copy.title=orig.title;
      copy.querySelector(":scope > .ocx-track")?.remove();
    });
    return node;
  }

  function syncOcx() {
    if (!S || document.body.classList.contains("hud-hidden")) return;
    const data=S.desk?.ocxSessions;
    if (Array.isArray(data?.lanes)) {
      if (ocxHost?.dataset.ocx) detachSignal();
      return syncSessions(data);
    }
    for (const el of mapped.keys()) unmap(el);
    clearTimeout(sessionExpiry);
    sessionDeadline=0;
    const r = S.desk?.ocx, code = r?.code;
    const remaining = (r?.at || 0) + 120000 - Date.now();
    const fault = Number.isInteger(code) && code>=400 && code<=599 && Number.isFinite(r.at)
      && !r.stale && remaining>0 && remaining<=125000;
    const target = fault && statusAnchor();
    if (!target || target !== ocxHost) detachSignal();
    if (!fault) {
      if (ocxSeen) {
        try { localStorage.removeItem(OCX_KEY); } catch {}
        ocxSeen = null;
      }
      ocxUntil = 0;
      clearTimeout(ocxTimer);
      clearTimeout(ocxExpiry);
      ocxExpiry = null;
    }
    if (!target) { hideOcx(); return; }
    ocxHost = target;
    const tone = code>=500 ? "error" : "warn";
    if (target.dataset.ocx !== tone) target.dataset.ocx = tone;
    if (target.dataset.faultCode !== String(code)) target.dataset.faultCode = String(code);
    // 办公室屋顶、场景和工作台里没有原生环绕点，只有异常时才补一颗。
    if (!target.querySelector(".sd")) target.append(ocxOrbit);
    if (!ocxSeen || code !== ocxSeen.code || r.at - ocxSeen.at > 120000) {
      clearTimeout(ocxTimer);
      ocxUntil = Date.now()+OCX_MS;
      ocxTimer = setTimeout(hideOcx,OCX_MS);
    }
    // 服务断开时也让旧信号过期。轮询和界面重画不能延长同一次失败的展示。
    if (!ocxExpiry || r.at!==ocxSeen?.at) {
      clearTimeout(ocxExpiry);
      ocxExpiry = setTimeout(syncOcx, remaining + 1);
    }
    if (code!==ocxSeen?.code || r.at!==ocxSeen?.at) {
      ocxSeen = {code,at:r.at};
      try { localStorage.setItem(OCX_KEY,JSON.stringify(ocxSeen)); } catch {}
    }
    if (Date.now() >= ocxUntil) { hideOcx(); return; }
    showOcx(code,tone);
  }
  function showOcx(code,tone) {
    const header = open && panel.querySelector(".ph");
    if (header) {
      if (ocxPopup.parentNode !== header) header.querySelector(".tt").after(ocxPopup);
    } else if (ocxPopup.parentNode !== document.body) document.body.append(ocxPopup);
    if (ocxPopup.textContent !== String(code)) {
      ocxPopup.textContent = String(code);
      ocxPopup.dataset.tone = tone;
      ocxPopup.setAttribute("aria-label","GPT 请求异常 "+code);
    }
    if (ocxBye) { clearTimeout(ocxBye); ocxBye = 0; ocxPopup.classList.remove("bye"); }
    ocxPopup.hidden = false;
    placeOcx();
  }
  // 每间办公室是一块独立的玻璃，和条形并排：主位大一号打头，队员全部露脸，歇着的旁边是灰点。
  // 正在说的那一单属于哪间，哪间就从说话的人那里漾开一道光波
  const nowJob = () => {
    const live = S.agents.filter(a => directSince.has(a.id)), total = S.running.length + (offices().length || !S.running.length ? live.length : 0);
    const k = rotation % Math.max(total, 1);
    return S.running[k] || (live[k - S.running.length] && { agent: live[k - S.running.length].id });
  };
  // 不在办公室里的人各干各的：一样大，挨个排开，不分主次；先来的坐前面，之后位置不变
  // 没人干活时留最近交活的那位歇着
  function soloFaces() {
    const inRoom = roomIds(), on = activeFaces().filter(a => !inRoom.has(a.id));
    const turn = a => { const i = S.running.findIndex(r => r.agent === a.id); return i < 0 ? 999 : i; }; // 和条形轮换同一个顺序，轮到下一位时只换一格
    const busy = on.filter(a => a.state === "working" || a.state === "queued").sort((x, y) => turn(x) - turn(y));
    if (busy.length || offices().length) return busy;
    const last = lastDone(), a = on[0] || (last && S.agents.find(x => x.id === last.agent)) || S.agents.find(x => x.id === S.lead) || crew()[0];
    return a ? [a] : [];
  }
  // 一个人此刻开着几个会话、各在哪：GPT 每个会话都认得出；其他人按在跑的单子数，桌面端算一个
  function sessionsOf(a) {
    const lanes = gptClient(a.id) && S.desk?.ocxSessions?.lanes?.filter(l => l.agent === a.id) || [];
    const jobs = S.running.filter(r => r.agent === a.id && !r.queued && !lanes.some(l => l.job === r.id)).map(r => ({ key: r.id, via: r.backend === "api" ? "api" : "cli" }));
    const all = [...lanes, ...jobs], via = a.active_via || [];
    if (a.state === "working" && !all.some(x => x.via === "desktop") && (via.includes("desktop") || !all.length)) all.push({ key: "@", via: !via.length || via.includes("desktop") ? "desktop" : via[0] });
    return all.sort((x, y) => Number(x.via !== "desktop") - Number(y.via !== "desktop"));
  }
  const VIA = { desktop: "桌面端", cli: "CLI", api: "API" };
  const sessionText = a => { const all = sessionsOf(a); return Object.keys(VIA).map(k => [k, all.filter(x => x.via === k).length]).filter(x => x[1]).map(([k, n]) => VIA[k] + " " + n).join(" · "); };
  // 实心点是桌面端，空心圈是命令行，一个会话一颗，隔开排；再多就缩小，不写数字
  const beads = (list, d, at, cls = "") => list.length ? `<span class="sess ${cls}" style="--d:${d.toFixed(2)}px"><span class="orb">${list.map((x, i) => {
    const [px, py] = at(i - (list.length - 1) / 2);
    return `<span data-slot="${esc(x.key)}" style="transform:translate(${px.toFixed(2)}px,${py.toFixed(2)}px)"><i class="sd ${x.via === "desktop" ? "" : x.via === "idle" ? "calm" : "hollow"}"${x.tint ? ` style="--signal:${x.tint}"` : ""}></i></span>`;
  }).join("")}</span></span>` : "";
  // 头像视图：绕着头像外沿往两边排，最多排满一圈。横条从右下角起；停在侧边时朝屏幕里：停左边排右侧，停右边排左侧
  // 在干活的点绕着头像转；没活的留一颗灰点停在原位，头像不变灰
  function sessionDots(a, size) {
    const all = sessionsOf(a), on = all.length > 0;
    return orbit(on ? all : [{ key: "-", via: "idle", tint: a.state === "queued" ? STATE.queued.c : "" }], size, on);
  }
  function orbit(all, size, live = false) {
    const R = size / 2 + (size > 28 ? 2.2 : size > 22 ? 1.8 : 1.4), gap = size > 28 ? 2.4 : 2;
    const base = size > 28 ? 6 : size > 22 ? 5 : 4.4, turn = Math.min(2 * Math.asin((base + gap) / 2 / R), Math.PI * 2 / Math.max(1, all.length)), d = Math.max(2.6, Math.min(base, 2 * R * Math.sin(turn / 2) * .72));
    if (live) { const n = all.length; return beads(all, d, i => { const t = -turn * (i + (n - 1) / 2); return [R * Math.cos(t), R * Math.sin(t)]; }, "live"); } // 领头的点在 0°，其余依次跟在后面
    const side = !open && dock !== "top", mid = side ? 0 : Math.PI / 4, k = side && edge === "right" ? -1 : 1;
    return beads(all, d, i => { const t = mid - turn * i; return [k * R * Math.cos(t), R * Math.sin(t)]; });
  }
  const tip = a => [clientHint(a), sessionText(a)].filter(Boolean).join("\n");
  // 总长有上限：人越多，每间露出来的脸越少，其余写成“+N”；指着哪间，哪间把人放全
  const faceCap = (sizes, alone, top) => { let cap = 5; while (cap > 1 && sizes.reduce((sum, n) => sum + 50 + Math.min(n, cap) * 20, 0) + (alone && 11 + Math.min(alone, cap) * 29) > (top ? 340 : 480)) cap--; return cap; };
  let seats = [], front = "", spread = false, lit = { key: "", t: 0 };
  const lastDone = () => jobs.filter(j => j.end).sort((x, y) => y.end - x.end)[0];
  function roomsHTML() {
    if (!S || troupe()) return ["", ""];
    const all = offices(), solos = ball ? [] : soloFaces(), job = nowJob(), now = officeOf(job), top = dock === "top";
    const mate = (a, i, more = "") => `<span class="mate ${a.state === "working" || a.state === "queued" ? "" : "rest"} ${more && aimed === "@" + a.id ? "at" : ""} ${job?.agent === a.id ? "talk" : ""}" data-key="${esc(a.id)}" style="--i:${i}"${more}><span class="client-face" data-client="${esc(a.id)}" title="${esc(tip(a))}">${avatar(a, 24)}${sessionDots(a, 24)}</span></span>`;
    const row = (people, cap, more = () => "") => {
      if (!people.length) return "";
      const shown = people.length > cap ? people.slice(0, cap - 1) : people, rest = people.slice(shown.length);
      return `<span class="crewmates">${shown.map((a, i) => mate(a, i + 1, more(a))).join("")}${rest.length ? `<span class="mate more" data-key="+" style="--i:${shown.length + 1}"${more() } title="${esc(rest.map(a => a.name).join("、"))}"><b>+${rest.length}</b></span>` : ""}</span>`;
    };
    const teams = all.map(o => officeTeam(o).map(A).sort((x, y) => Number(y.state === "working") - Number(x.state === "working")));
    const cap = faceCap(teams.map(t => t.length), solos.length, top);
    let solo = "";
    const teamsHTML = all.map((o, i) => {
      const on = aimed ? aimed === o.id : now ? now.id === o.id : all.length < 2 && !solos.length;
      return `<span class="team ${on ? "on" : ""}" data-key="${esc(o.id)}" data-aim="${esc(o.id)}" data-office="${esc(o.id)}" data-group="${esc(o.groupId)}" aria-label="${esc(o.name)}：${esc([A(o.agent), ...teams[i]].map(a => a.name).join("、"))}">${mate(A(o.agent), 0)}${row(teams[i], aimed === o.id ? 99 : cap)}</span>`;
    }).join("");
    if (solos.length) {
      const has = id => solos.find(a => a.id === id), hover = aimed[0] === "@" && has(aimed.slice(1));
      if (!hover) front = !now && job && has(job.agent) ? job.agent : has(front) ? front : solos[0].id;
      else if (!has(front)) front = solos[0].id;
      seats = [...seats.filter(has), ...solos.map(x => x.id).filter(id => !seats.includes(id))];
      const a = has(front), line = seats.map(has), max = spread ? 99 : cap;
      if (line.length > max && line.indexOf(a) >= max - 1) line.splice(Math.max(0, max - 2), 0, ...line.splice(line.indexOf(a), 1)); // 正在说的那位不藏进“+N”
      solo = `<span class="solo" data-key="@" data-aim="@${esc(a.id)}" aria-label="${esc(line.map(x => x.name).join("、"))}">${row(line, max, x => ` data-aim="@${x ? esc(x.id) : "+"}"`)}</span>`;
    }
    return [teamsHTML, solo];
  }
  const roomIds = () => new Set(offices().flatMap(o => [o.agent, ...o.groups.flatMap(g => g.members)]));
  function pillHTML() {
    const run = S.running, cr = crew(), visible = activeFaces();
    const live = S.agents.filter(a => directSince.has(a.id));
    const total = run.length + (offices().length || !run.length ? live.length : 0);
    const index = rotation % Math.max(total, 1);
    if (troupe()) return ""; // 小人样式：没有球，点小人展开
    const shownJob = run[index];
    shownRun = shownJob?.id || "";
    shownAgent = shownJob?.agent || live[index-run.length]?.id || visible[0]?.id || "";
    shownModel = shownJob?.model || "";
    if (ball && !run.length && !visible.some(a => a.state === "working")) { // 小球：只留主位的头像和状态点
      const a = A(S.lead) || cr[0] || {};
      return `<span class="faces ball-face">${ring(a, 26)}</span>`;
    }
    const ready=cr.filter(a=>!a.observed_only);
    // 收起时只回答三件事：谁在干哪一单、干到哪了、有几单新结果
    const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "刚刚" : m < 60 ? m + " 分钟前" : m < 720 ? Math.round(m / 60) + " 小时前" : ""; };
    const fresh = newsHTML();
    const who = aimed[0] === "@" && S.agents.find(a => "@" + a.id === aimed), look = aimed && offices().find(o => o.id === aimed);
    if (who) { const r = runOf(who.id), many = sessionsOf(who).length > 1; return `<span class="txt">${many ? "" : AB.clientIcon(who)}<span class="who">${esc(who.name)}</span> <span class="job">${esc(clip(r ? jobTitle(r) : who.acts?.[0]?.plain || "在干活", 32))}</span></span>${many ? `<span class="meta">${esc(sessionText(who))}</span>` : ""}${r ? `<span class="clock" data-since="${r.start}"></span>` : directClock(who)}`; }
    if (look) return `<span class="txt"><span class="who">${esc(A(look.agent).name)}</span> <span class="job">${esc(look.groups.length > 1 ? look.groups.length + " 个协作窗口" : look.groups[0].title || "当前任务")}</span></span><span class="meta">${officeBusy(look)} 人在干</span>`;
    const turn = total > 1 ? `<em class="rot">${index + 1}/${total}</em>` : "";
    const line = (a, icons, text, tip) => `<span class="txt" title="${esc(tip || text)}">${icons}<span class="who">${esc(a.name)}</span>${turn} <span class="job">${esc(text)}</span></span>`;
    if (index < run.length) { // 每次简报只显示一单
      const r = run[index], a = A(r.agent), j = jobOf(r), cost = liveText(r); // 有新结果时先让位给新结果，消耗点开看
      return line(a, AB.clientIcon(AB.taskClient(a, r)), clip(jobTitle(r), 32), r.queued ? "" : action(r)) +
        (r.queued ? `<span class="meta">排队：${esc(clip(r.queued, 20))}</span>` : progHTML(j)) +
        `<span class="clock" data-since="${r.start}"></span><span class="vnum">${run.length}</span>${cost && !fresh ? `<span class="meta cost">${esc(cost)}</span>` : ""}${fresh}`;
    }
    if (live.length) {
      const a = live[index - run.length];
      return line(a, AB.clientIcon(a), clip((a.acts && a.acts[0] && a.acts[0].plain) || "在干活")) + directClock(a) + fresh;
    }
    if (visible.length) return line(visible[0], AB.clientIcon(visible[0]), visible[0].observed_only ? externalStatus(visible[0]) : visible[0].foreground ? "前台" : "待命") + fresh;
    const last = lastDone(), when = last && ago(last.end);
    if (last && (fresh || when)) return line(A(last.agent), "", clip(last.task || "", 32)) + (when ? `<span class="meta">${when}${({ replied: "交付", failed: "失败", stopped: "停止" })[last.state] || ""}</span>` : "") + fresh;
    return `<span class="txt">${ready.length} 位待命</span>`;
  }
  // 还剩多少：订阅额度画一条剩余百分比的进度条；余额只写金额；看不到的只写一句
  function meterHTML(a) {
    const m = a.meter;
    if (!m) return "";
    if (m.kind === "none") return `<span class="mt none">${esc(m.main)}</span>`;
    if (m.kind === "money") return `<span class="mt money" title="${esc(m.sub || "")}"><em>${esc(m.main)}</em></span>`; // 余额只写金额，不画条
    if (m.kind === "usage") return `<span class="mt usage" title="${esc(m.sub || "")}"><em>${esc(m.main)}</em></span>`; // 只读得到用量（剩余读不到）：写用了多少
    const bar = (w, label) => { const pct = Math.max(0, Math.min(100, Math.round((w.remain || 0) * 100)));
      return `<span class="mt pct ${w.tone || ""}">${label ? `<u>${esc(label)}</u>` : ""}<i><b style="width:${pct}%"></b></i><em>${pct}%</em></span>`; };
    const ws = m.windows || [{ remain: m.remain, tone: m.tone }];
    const short = { "5 小时": "5h", "每周": "周" }; // 卡片窄：用服务端给的短名（最多 6 个字符），完整说法在鼠标提示里
    for (const w of ws) if (w.label) short[w.label] = w.short || short[w.label] || String(w.label).split("/")[0].slice(0, 6);
    return `<span class="mts" title="${esc(m.sub || "")}${m.stale ? "（读数是缓存）" : ""}">${ws.map(w => bar(w, ws.length > 1 || w.label ? short[w.label] || w.label : "")).join("")}</span>`;
  }
  function memHTML(a) {
    const r = S.running.find(x => x.agent === a.id && !x.queued) || (a.direct ? null : runOf(a.id)), task = r ? jobTitle(r) : a.acts?.[0]?.plain;
    return `<div class="mem ${a.state}" title="${esc(clientHint(a))}" data-role="${esc(a.id)}">${ring(a, dock === "top" ? 40 : 34)}
      <div class="tx"><div class="l1"><div class="member-name ${a.name.length > 7 ? "long" : ""}">${AB.clientIcon(a)}<b>${esc(a.name)}</b></div><span class="st">${r ? `<span class="clock" data-since="${r.start}"></span>` : a.observed_only ? externalStatus(a) : a.state === "off" && a.open_via?.length ? "待命" : STATE[a.state].t}</span></div>
        ${hasCost(r) ? `<span class="qt live ${qcls(a)}" title="这一轮到现在的消耗，每 1–2 分钟更新">${esc(r.live.text.replace(/（.*$/, ""))}${r.live.rate ? " · " + esc(r.live.rate) : ""}</span>` : ""}
        ${meterHTML(a)}
        ${dock !== "top" && a.state === "working" && task ? `<span class="task">${U(task)}</span>` : ""}</div></div>`;
  }
  function actorHTML(a) {
    const p = { working: 0, manual: 0, break: 1 }[a.state] ?? 2;
    const fig = a.char && S.art.desk
      ? `<div class="lay v2"><div class="ch p${p}" style="background-image:url(${esc(a.char)})">${a.api && a.generic ? brandMark(a, "bd-ch") : ""}</div><img class="fr" src="${esc(p === 1 ? S.art.desk_nomug || S.art.desk : p === 2 ? S.art.desk_sleep || S.art.desk : S.art.desk_work || S.art.desk)}" alt="">${a.api && p === 0 ? brandMark(a, "bd-lid") : ""}</div>`
      : a.desk ? `<div class="lay"><div class="ch p${p}" style="background-image:url(${esc(a.desk)})"></div></div>`
      : `<div class="lay bare">${a.avatar ? `<img src="${esc(a.avatar)}" alt="">` : robot(a.color)}</div>`;
    return `<div class="actor ${a.state}" data-role="${esc(a.id)}">${fig}<span class="nm"><b><i style="background:${STATE[a.state].c}"></i>${esc(a.name)}</b>${a.quota_text ? `<small>${esc(shortQ(a.quota_text))}</small>` : ""}</span></div>`;
  }
  function sideHTML() {
    const done = doneCard ? [doneCard] : [];
    const recent = S.recent.filter(r => !doneCard || r.t !== doneCard.t || r.agent !== doneCard.agent).slice(0, 8);
    const q = (key, a, r1, r2, cls = "", tail = "", j = null) => `<div class="q ${cls} ${openMsg === key ? "open" : ""} ${j && j.end > ABDesk.newSince ? "new" : ""}" data-msg="${esc(key)}" ${j ? `data-job="${esc(j.id)}" title="${esc(j.task || "")}&#10;点开看这一单"` : ""}>${avatar(a, 22)}<div class="m"><div class="r1"><b>${key.startsWith("r") ? AB.clientIcon(a) : ""}${esc(a.name)}</b>${r1}</div><div class="r2">${esc(r2)}</div></div>${tail}</div>`;
    const cost = r => costText(r.cost) ? `<span class="cost ${r.cost.cny != null ? "gold" : ""}">${costText(r.cost)}</span>` : "";
    const of = r => jobs.find(j => r.run && (j.id === r.run || j.id.endsWith("/" + r.run)));
    const told = r => of(r)?.task || String(r.brief || "").replace(/[*`#]+/g, ""); // 先写是哪一单，点开看回复
    const rows = done.map(r => q("d" + r.t, A(r.agent), cost(r), openMsg === "d"+r.t ? r.text : told(r), "done", `<span class="check">${icon("check")}</span>`, of(r)))
      .concat(dock === "top" ? S.running.map(r => q("r" + r.id, AB.taskClient(A(r.agent), r), `<span class="clock" data-since="${r.start}"></span>`, (r.queued ? "⏳ " : "") + (r.retry ? `[重试 ${r.retry}] ` : "") + jobTitle(r), "", "", jobOf(r))) : [])
      .concat(recent.map(r => q("c" + r.t + r.agent, A(r.agent), cost(r), openMsg === "c"+r.t+r.agent ? r.text : told(r), "", "", of(r))));
    return rows.length ? rows.join("") : `<div class="idle">派活后会自动弹出来</div>`;
  }
  // ---------- 标签页：队员 / 任务 / 战报；点角色 → 快查卡 ----------
  let deskJob = "", tab = "crew", backTo = "", role = null, quests = null, bill = null, fetchedAt = 0;
  const catName = {};
  fetch("/api/catalog").then(r => r.json()).then(c => c.categories.forEach(x => (catName[x.id] = x.name))).catch(() => {});
  async function refreshData(force) {
    if (!force && Date.now() - fetchedAt < 12000) return;
    fetchedAt = Date.now();
    const [q, b] = await Promise.all([fetch("/api/quests").then(r => r.json()).catch(() => []),
      fetch("/api/bill?batch=" + encodeURIComponent(S.batch || "")).then(r => r.json()).catch(() => null)]);
    quests = q; bill = b; if (open) render();
  }
  const today = () => new Date().toISOString().slice(0, 10);
  const mins = s => s == null ? "—" : s < 60 ? Math.round(s) + " 秒" : s < 3600 ? Math.round(s / 60) + " 分" : (s / 3600).toFixed(1) + " 时";
  const money = v => "¥" + Number(v || 0).toFixed(2);
  function crewTab() {
    return `<div class="crew">${crew().map(memHTML).join("")}</div>
      <div class="side"><div class="side-h"><span class="sec">${S.running.length && dock === "top" ? "进行中 / 刚完成" : "刚完成"}</span></div>
        <div class="side-l">${sideHTML()}</div></div>`;
  }
  function questsTab() {
    const list = (quests || []).slice(0, 30);
    const row = (key, a, r1, r2, extra = "") => `<div class="q ${openMsg === key ? "open" : ""}" data-msg="${esc(key)}">${avatar(a, 22)}<div class="m"><div class="r1"><b>${key.startsWith("r") ? AB.clientIcon(a) : ""}${esc(a.name)}</b>${r1}</div><div class="r2">${esc(r2)}</div>${extra}</div></div>`;
    const run = S.running.map(r => { const a = A(r.agent); return row("r" + r.id, AB.taskClient(a, r), `<span class="clock" data-since="${r.start}"></span>${hasCost(r) ? `<span class="cost ${r.live.cny != null ? "gold" : ""}">${esc(liveText(r))}</span>` : ""}`, (r.queued ? "⏳ " : "") + (r.retry ? `[重试 ${r.retry}] ` : "") + subject(r),
      r.brief ? `<div class="r3">${esc(r.brief)}</div>` : ""); }).join("");
    const done = list.filter(q => q.done).map(q => row("q" + q.run, A(q.agent), `<span class="cost ${q.cost && q.cost.cny != null ? "gold" : ""}">${esc(costText(q.cost) || mins(q.seconds))}</span>`,
      (q.task || "").split("\n")[0], openMsg === "q" + q.run && q.reply ? `<div class="r3">${U(q.reply)}</div>` : "")).join("");
    return `<div class="list">${run ? `<div class="sec">进行中</div>${run}` : ""}${done ? `<div class="sec">已完成</div>${done}` : quests ? "" : `<div class="idle">读取中…</div>`}${!run && !done && quests ? `<div class="idle">这个项目还没有任务</div>` : ""}</div>`;
  }
  function roleTab(a) {
    if (a.observed_only) return `<div class="role"><button class="back" data-back title="返回">${icon("chev")}</button>
      <div class="rh">${ring(a,44)}<div><b>${esc(a.name)}</b><span>${esc(a.client_label)}</span></div></div>
      <div class="now idle-now">${directClock(a)}<b>${externalStatus(a)}</b><span>${a.coordinating?"当前窗口正在统筹，工单进展可在工作台查看。":a.state==="working"?"桌面端有任务尚未结束。":a.connected?"已连接 Bus，等待工具调用。":"已识别应用，暂无执行中的任务信号。"}</span></div></div>`;
    const r = runOf(a.id), mine = (quests || []).filter(q => q.agent === a.id);
    const todayDone = mine.filter(q => q.done && (q.done || "").slice(0, 10) === today());
    const b = ((bill && bill.per_agent) || []).find(x => x.agent === a.id) || {}; // 合并计算过的账单，不会重复算
    const skills = Object.entries(a.jobs || {}).filter(([, v]) => v !== "avoid").slice(0, 3).map(([k]) => `<span class="chip">${esc(k.startsWith("cat:") ? (catName[k.slice(4)] || k.slice(4)) + "·整类" : k.slice(4))}</span>`).join("");
    const now = r ? `<div class="now"><span class="clock" data-since="${r.start}"></span><b title="${esc(subject(r))}">${U(subject(r))}</b>${r.brief && r.brief !== subject(r) ? `<span>${esc(r.brief)}</span>` : ""}</div>`
      : `<div class="now idle-now">${directClock(a)}<b>${STATE[a.state].t}</b>${a.acts && a.acts[0] ? `<span>上一步：${esc(a.acts[0].plain)}</span>` : ""}</div>`;
    const acts = [a.open && a.open.app ? `<button class="fb primary" data-openrole="app">${icon("open")}桌面端</button>` : "",
      a.open && a.open.cli && !r ? `<button class="fb" data-openrole="cli">${icon("quests")}CLI</button>` : "",
      a.installed ? `<button class="fb" data-moverole="${a.place === "office" ? "lounge" : "office"}">${a.place === "office" ? "去休息" : "上阵"}</button>` : "",
      `<button class="fb" data-go="hero/${encodeURIComponent(a.id)}">战备 ${icon("chev")}</button>`].join("");
    return `<div class="role"><button class="back" data-back title="返回">${icon("chev")}</button>
      <div class="rh">${ring(a, dock === "top" ? 46 : 40)}<div><b>${AB.clientIcon(a)}${a.id === S.lead ? "👑 " : ""}${esc(a.name)}</b><span>${esc(a.vendor || "")}${a.place === "office" ? " · 上阵中" : " · 休息室"}</span>
        ${a.quota_text ? `<span class="qt ${qcls(a)}">${esc(shortQ(a.quota_text))}</span>` : ""}</div></div>
      ${now}
      <div class="today"><div><span>今天</span><b>${todayDone.length} 个</b></div><div><span>用时</span><b>${mins(todayDone.reduce((s, q) => s + (q.seconds || 0), 0))}</b></div><div><span>${S.batch ? "本批消耗" : "项目消耗"}</span><b>${a.billing === "deepseek" ? money(b.cny) : a.billing === "codex" ? (b.weekly ? "-" + b.weekly.toFixed(0) + "%" : b.runs ? "<1%" : "—") : "—"}</b></div></div>
      ${r ? jobHTML(a, r) : lastHTML(a)}${skills ? `<div class="skills">${skills}</div>` : ""}<div class="ra">${acts}</div></div>`;
  }
  // 这单的工作过程：从它自己的实时输出里读（所有队员通用），可以补充、停下改、停止、接管（在终端里接着这个会话聊）
  let jobView = null, jobLast = null, jobLastFor = null, jobLastT = 0, jobDraft = "";
  const JK = { 想: "think", 做: "do", 说: "say", 结果: "ok", 错: "err", 补充: "me" };
  let showSource = false;
  const stepKinds = { 做: "操作", 说: "回复", 想: "思路", 错: "出错", 结果: "完成", 补充: "补充" };
  const modeButton = () => `<div class="jv-b"><button data-log-mode aria-pressed="${showSource}">${showSource ? "看简明过程" : "看原始记录"}</button></div>`;
  function latestReply(text) {
    if (showSource || !text) return "";
    return `<div class="jv-latest"><b>最新回复</b><p tabindex="0" data-notr>${esc(text)}</p></div>`;
  }
  function evRows(log) {
    const rows = (showSource ? log.events : log.summary || []).slice(-30).reverse();
    if (!showSource && log.latest_reply) {
      const i = rows.findIndex(e => e.k === "说" && e.text === log.latest_reply);
      if (i >= 0) rows.splice(i, 1);
    }
    if (!rows.length && log.latest_reply) return "";
    return rows.map(e => `<div class="jv-e ${JK[e.k] || ""} ${e.t ? "dated" : ""} ${showSource ? "raw" : ""}">
      ${e.t ? `<span>${esc(e.t)}</span>` : ""}<i>${esc(stepKinds[e.k] || e.k)}</i>
      <p data-notr>${esc(e.text)}${e.count > 1 ? `<small>× ${e.count}</small>` : ""}
      ${!showSource && e.outcome ? `<strong>${esc(e.outcome)}</strong>` : ""}
      ${showSource && e.detail ? `<code>${esc(e.detail)}</code>` : ""}</p></div>`).join("") || '<div class="jv-empty">等待下一条进展</div>';
  }
  // 有工单时直接调整方向，空闲时直接派活。
  function composer(a, r) {
    const can = a.installed && a.billing !== "manual" && !a.sealed;
    if (!can) return `<div class="jv-note">${a.sealed ? `${esc(a.name)} 封印中，不接活` : `${esc(a.name)} 不能在这里派活`}</div>${noteHTML2()}`;
    return `<div class="jv-in"><input id="job-text" ${stopping.has(a.id) ? "disabled" : ""} placeholder="${r ? `对 ${esc(a.name)} 补充…（回车发送，立即调整）` : `给 ${esc(a.name)} 派个活…（回车发送）`}" value="${esc(jobDraft)}">
        <button class="send" data-jsend ${stopping.has(a.id) ? "disabled" : ""}>发送</button>${r ? `<button class="stop" data-jstop ${stopping.has(role) ? "disabled" : ""} title="停止整单并检查后台进程">${stopping.has(role) ? "停止中…" : sure("stop") ? "再点确认" : "停止"}</button>` : ""}</div>${noteHTML2()}
      ${r ? `<div class="jv-opt">${(jobView && jobView.id === r.id && jobView.can_takeover) ? `<button data-jtake title="停掉后台这单，在终端里接着它的会话亲自聊">${sure("take") ? "再点确认" : "在终端接管"}</button>` : ""}</div>` : ""}`;
  }
  function jobHTML(a, r) {
    const options = S.running.filter(item => item.agent === a.id);
    const selector = options.length < 2 ? "" : `<select data-job-pick aria-label="当前任务" ${stopping.has(a.id) ? "disabled" : ""}>
      ${options.map((item,i) => `<option value="${esc(item.id)}" ${item.id === r.id ? "selected" : ""}>${i+1} · ${esc(clip(subject(item), 28))}</option>`).join("")}</select>`;
    const j = jobView && jobView.id === r.id ? jobView : null;
    const evs = j ? j.events : null;
    const list = !evs ? `<div class="jv-empty">读取中…</div>` : evs.length ? evRows(j)
      : `<div class="jv-empty">${j && !j.streams ? `${esc(a.name)} 跑完才出结果，过程看不到；可以照常补充或停止` : "还没有动静"}</div>`;
    const retry = j && j.retry && j.stalled ? `<div class="jv-note"><b>看门狗第 ${j.retry} 次重试</b> <span data-notr>${esc(j.stalled)}</span></div>` : "";
    return `<div class="jv"><div class="jv-h"><b>工作过程</b>${selector}${j && j.brain ? `<em>${esc(j.brain)}</em>` : ""}${j && j.round > 1 ? `<em>第 ${j.round} 轮</em>` : ""}${evs?.length ? modeButton() : ""}</div>
      ${composer(a, r)}${retry}${latestReply(j?.latest_reply)}${list ? `<div class="jv-l">${list}</div>` : ""}</div>`;
  }
  // 没在干活：给看它上一单的过程（只读），输入框直接派新活
  function lastHTML(a) {
    const l = jobLast && jobLast.agent === a.id ? jobLast : null;
    if (a.state === "working" && a.direct && a.acts?.length) {
      const rows = a.acts.map(e => ({ ...e, text: e.plain })).reverse();
      const latest = a.acts.find(e => e.k === "说")?.plain;
      return `<div class="jv"><div class="jv-h"><b>最近动态</b><em>直接使用</em></div>${composer(a, null)}
        ${latestReply(latest)}<div class="jv-l">${evRows({ summary: rows, events: rows, latest_reply: latest })}</div>
        ${l ? `<details class="jv-reply"><summary>上一单的过程</summary><div class="jv-l">${evRows(l)}</div></details>` : ""}</div>`;
    }
    const head = l ? `<b>上一单的过程</b><em>${new Date(l.end * 1000).toLocaleTimeString().slice(0, 5)} 结束</em>` : `<b>工作过程</b>`;
    const body = !l ? `<div class="jv-empty">${jobLast === false ? "还没派过活" : "读取中…"}</div>`
      : (l.events || []).length ? evRows(l) : `<div class="jv-empty">这一单没有留下过程记录</div>`;
    const reply = l && l.reply ? `<details class="jv-reply"><summary>查看本单回复</summary><p data-notr>${esc(l.reply)}</p></details>` : "";
    return `<div class="jv ${l ? "done" : ""}"><div class="jv-h">${head}${l?.events?.length ? modeButton() : ""}</div>${composer(a, null)}${reply}<div class="jv-l">${body}</div></div>`;
  }
  async function loadJob() {
    if (role && A(role).observed_only) return;
    const r = open && role ? runOf(role) : null;
    if (!r) {
      if (!(open && role) || (jobLast !== null && jobLastFor === role && Date.now() - jobLastT < 15000)) return;
      const selected = role;
      const d = await fetch("/api/job?agent=" + encodeURIComponent(selected)).then(x => x.json()).catch(() => null);
      if (!d || !open || role !== selected || runOf(role)) return;
      const same = JSON.stringify(d.last || false) === JSON.stringify(jobLast) && jobLastFor === role;
      jobLast = d.last || false; jobLastFor = role; jobLastT = Date.now();
      if (same) return;
      const had = document.activeElement && document.activeElement.id === "job-text", pos = had ? document.activeElement.selectionStart : 0;
      panel.dataset.html = ""; render();
      const i = document.getElementById("job-text"); if (had && i) { i.focus(); i.setSelectionRange(pos, pos); }
      return;
    }
    const d = await fetch("/api/job?id=" + encodeURIComponent(r.id)).then(x => x.json()).catch(() => null);
    if (!d || !open || runOf(role)?.id !== r.id) return;
    const before = JSON.stringify(jobView);
    jobView = d.job;
    if (JSON.stringify(jobView) === before || !(open && role)) return;
    const had = document.activeElement && document.activeElement.id === "job-text", pos = had ? document.activeElement.selectionStart : 0;
    const l0 = panel.querySelector(".jv-l"), keep = l0 ? l0.scrollTop : 0; // 最新在上：用户往下翻旧记录时别把他拽回顶部
    panel.dataset.html = ""; render();
    const l = panel.querySelector(".jv-l"); if (l) l.scrollTop = keep;
    const i = document.getElementById("job-text"); if (had && i) { i.focus(); i.setSelectionRange(pos, pos); }
  }
  setInterval(loadJob, 2000);
  panel.addEventListener("toggle", e => { if (open && e.target.matches(".jv-reply")) layout(); }, true);
  // 提示和“再点确认”都存在变量里、跟着重画：面板每 2 秒刷新也不会把它们冲掉
  let jobNote = null, jobSure = null;
  const stopping = new Map();
  function jobMsg(t, issue = null) {
    const duration = issue || /未退出|无法|未确认|请在|中断/.test(t) ? 20000 : 5000;
    jobNote = { t, issue, until: Date.now() + duration };
    panel.dataset.html = ""; render();
    setTimeout(() => { if (jobNote && Date.now() >= jobNote.until) { jobNote = null; panel.dataset.html = ""; render(); } }, duration + 100);
  }
  const noteHTML2 = () => stopping.has(role) ? '<div class="jv-msg" role="status">正在停止，检查后台进程…</div>' : jobNote && Date.now() < jobNote.until ? `<div class="jv-msg" role="status">${esc(jobNote.t)} ${AB.issueAction(jobNote.issue, true)}</div>` : "";
  const sure = k => jobSure && jobSure.id === runOf(role)?.id && jobSure.k === k && Date.now() - jobSure.t < 3000;
  async function jobAct(path, body, done) {
    const r = runOf(role); if (!r) return;
    const res = await fetch(path, { method: "POST", body: JSON.stringify({ id: r.id, ...body }) }).then(x => x.json()).catch(() => ({ error: "连不上本地服务" }));
    if (res.error) { jobMsg(res.error); return; }
    if (done) done(res);
    loadJob();
  }
  // 消息：和主界面「消息」页同一个接口——@ 队员就是派活，回复自动发回群里
  let chatData = null, chatRev = null, chatDraft = "";
  const loadChat = () => fetch("/api/chat?channel=" + encodeURIComponent(chatData ? chatData.channel : "大厅") + "&n=8").then(r => r.json()).then(d => {
    chatData = d;
    if (!(open && tab === "chat")) return;
    const had = document.activeElement && document.activeElement.id === "hc-text";
    if (had) document.activeElement.blur();
    panel.dataset.html = ""; render();
    const i = document.getElementById("hc-text");
    if (had && i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
    const l = panel.querySelector(".hc-list"); if (l) l.scrollTop = 1e9;
  }).catch(() => {});
  function chatTab() {
    if (!chatData) { loadChat(); return `<div class="list"><div class="idle">读取中…</div></div>`; }
    const nm = id => id === "user" ? "我" : A(id).name;
    const rows = chatData.messages.slice(-6).map(m => m.system ? `<div class="cmsg sys">${esc(m.text)} ${AB.issueAction(m.issue, true)}</div>`
      : `<div class="cmsg ${m.frm === "user" ? "me" : ""}">${m.frm === "user" ? "" : avatar(A(m.frm), 20)}<div><b>${esc(nm(m.frm))}</b><span data-notr>${esc(m.text)}</span></div></div>`).join("");
    const ats = S.agents.filter(a => a.place === "office" && a.installed && a.billing !== "manual" && !a.sealed).map(a => `<button data-hat="${esc(a.name)}">${avatar(a, 18)}</button>`).join("");
    return `<div class="hchat"><div class="hc-h"># ${esc(chatData.channel)}<button class="ib" data-go="chat" title="打开消息页">${icon("open")}</button></div>
      <div class="hc-list">${rows || `<div class="idle">还没有消息，@ 队员就能派活</div>`}</div>
      <div class="hc-ats">${ats}</div>
      <div class="hc-in"><input id="hc-text" placeholder="@GPT 帮我…（回车发送）" value="${esc(chatDraft)}"><button data-hsend>${icon("chev")}</button></div>${noteHTML2()}</div>`;
  }
  async function hudSend() {
    const inp = document.getElementById("hc-text"); const text = (inp && inp.value || "").trim(); if (!text) return;
    const res = await fetch("/api/chat/send", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ channel: chatData ? chatData.channel : "大厅", text }) }).then(x => x.json()).catch(() => null);
    if (!res || !res.ok) return jobMsg(res && res.error || "连不上聊天室。请先确认消息是否已发出。");
    if (!(res.issues && res.issues.length && !(res.jobs && res.jobs.length)) && chatDraft.trim() === text) {
      chatDraft = "";
      inp.value = "";
    }
    loadChat();
  }
  panel.addEventListener("click", e => {
    const action = e.target.closest("[data-dispatch-action]");
    if (action) {
      const agent = action.dataset.dispatchAgent;
      const desktop = action.dataset.dispatchAction === "desktop";
      if (desktop && !window.confirm(`要改用 ${A(agent).name} 桌面端吗？打开后请在桌面端继续交代任务。`)) return;
      fetch(desktop ? "/api/open" : "/api/login", { method: "POST", body: JSON.stringify({ agent, how: "app" }) })
        .then(r => r.json()).then(r => jobMsg(r.error || r.note || (desktop ? "已打开桌面端" : "已打开命令行登录")))
        .catch(() => jobMsg("暂时无法打开，请在队员页重试。"));
      return;
    }
    const at = e.target.closest("[data-hat]");
    if (at) { const inp = document.getElementById("hc-text"); inp.value = (inp.value ? inp.value.replace(/\s*$/, " ") : "") + "@" + at.dataset.hat + " "; chatDraft = inp.value; inp.focus(); }
    if (e.target.closest("[data-hsend]")) hudSend();
  });
  panel.addEventListener("input", e => { if (e.target.id === "hc-text") chatDraft = e.target.value; if (e.target.id === "job-text") jobDraft = e.target.value; });
  panel.addEventListener("keydown", e => {
    if (e.target.id === "hc-text" && e.key === "Enter" && !e.isComposing) { e.preventDefault(); hudSend(); }
    if (e.target.id === "job-text" && e.key === "Enter" && !e.isComposing) { e.preventDefault(); jobSend(); }
  });
  async function jobSend() {
    const t = jobDraft.trim(); if (!t || jobSubmitting) return;
    const a = A(role), r = runOf(role);
    if (r) return jobAct("/api/job/note",{text:t},res=>{jobDraft="";jobMsg(res.message||"正在发送");});
    jobSubmitting=true;
    const res=await fetch("/api/desk/dispatch",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({agent:a.id,task:t,project:S.project})}).then(x=>x.json()).catch(()=>({error:"未收到派活回执，请先核对记录"}));
    jobSubmitting=false;
    if(role!==a.id)return;
    if(res.error)return jobMsg(res.error);
    jobDraft="";
    jobMsg("已提交 "+res.id+"，等待执行器接单");
  }
  let jobSubmitting = false;
  panel.addEventListener("change", e => {
    if (e.target.matches("[data-job-pick]") && !stopping.has(role)) {
      selectedJob = e.target.value;
      jobView = jobSure = jobNote = null;
      showSource = false;
      jobDraft = "";
      render(); loadJob();
    }
  });
  panel.addEventListener("click", e => {
    if (e.target.closest("[data-log-mode]")) { showSource = !showSource; render(); const list = panel.querySelector(".jv-l"); if (list) list.scrollTop = 0; return; }
    if (e.target.closest("[data-jsend]")) return jobSend();
    const st = e.target.closest("[data-jstop], [data-jtake]");
    if (st) { // 点两下才生效，免得误触
      const k = st.matches("[data-jstop]") ? "stop" : "take";
      const id = runOf(role)?.id;
      if (!id || stopping.has(role)) return;
      if (!sure(k)) { jobSure = { k, id, t: Date.now() }; panel.dataset.html = ""; render(); setTimeout(() => { if (jobSure && Date.now() - jobSure.t >= 3000) { jobSure = null; panel.dataset.html = ""; render(); } }, 3100); return; }
      jobSure = null;
      if (k === "stop") {
        const agent = role;
        stopping.set(agent, id);
        render();
        fetch("/api/job/stop", { method: "POST", body: JSON.stringify({ id }) })
          .then(x => x.json()).catch(() => ({ error: "连接中断，无法确认是否已停，请检查后台任务" }))
          .then(res => {
            stopping.delete(agent);
            if (role === agent) jobMsg((runOf(agent) && runOf(agent).id !== id ? "上一单 · " : "") + (res.error || res.note || "已提交停止请求"));
            loadJob();
          });
      } else jobAct("/api/job/takeover", {}, () => jobMsg("终端打开了，后台这单已停"));
      return;
    }
  });
  // 办公室页：一间一块，里面的人一排站开，和队员页同一种看法
  function officeTab(picked) {
    const all = offices(), many = all.length > 1;
    const person = (o, g, id) => {
      const a = A(id), r = S.running.find(x => x.agent === id && x.room === g.id) || S.running.find(x => x.agent === id && !x.room);
      const act = r ? action(r) : a.state === "working" ? ((a.acts && a.acts[0] && a.acts[0].plain) || "在干活") : id === o.agent ? "等队员交活" : STATE[a.state].t;
      return `<div class="om-r ${a.state}" data-role="${esc(id)}" data-run="${esc(r?.id || "")}" title="${esc(a.name)} · ${esc(act)}"><span class="om-av">${ABFig.html(a, a.state === "working" || a.state === "queued" ? "" : id === o.agent ? "wait" : a.state === "off" ? "off" : "idle")}</span><b>${esc(a.name)}</b>${r ? `<span class="clock" data-since="${r.start}"></span>` : `<span>${a.state === "working" ? "在干活" : id === o.agent ? "等交活" : STATE[a.state].t}</span>`}</div>`;
    };
    return `<div class="office ${many ? "many" : ""}"><button class="back" data-back title="返回队员页">${icon("chev")}</button><div class="of-cards">${all.map(o => {
      const on = o.id === picked.id, wide = Math.max(...o.groups.map(g => new Set([o.agent, ...g.members]).size));
      return `<section class="of-card ${on ? "on" : ""}" style="--n:${wide}"><div class="of-h"><span class="client-face" data-client="${esc(o.agent)}"></span><b>${esc(o.name)}</b><span>今日 ${o.today} 单</span><button data-go="office/${encodeURIComponent(o.id)}" title="在主界面看这间">${icon("chev")}</button></div>
        <div class="of-groups">${o.groups.map(g => `<div class="og-c"><div class="og-h" title="${esc(g.title)}">${esc(g.title)}</div><div class="og-p">${[...new Set([o.agent, ...g.members])].map(id => person(o, g, id)).join("")}</div></div>`).join("")}</div></section>`;
    }).join("")}</div></div>`;
  }
  const isWorkbench = () => !role && !officeSel && ["desk","spend","ask"].includes(tab);
  // 同一条请求提醒只弹一次。工单记录保留，不改变执行或派活状态。
  const deskToast = $("#dk-toast"), toastText = $(".dk-toast-text"), toastClose = $(".dk-toast-close");
  const HEALTH_MS = 6000, HEALTH_KEY = "ab-hud-health-v1";
  let noticeSeq = 0, noticeT, lastHealth = {};
  try { lastHealth = JSON.parse(localStorage.getItem(HEALTH_KEY)) || {}; } catch {}
  function freshHealth(alerts) {
    const n = alerts?.find(a => a.type === "health");
    if (!n || (n.seq <= lastHealth.seq && !(n.t > lastHealth.t))) return;
    // 重连时服务会返回仍未读的旧告警，避免把历史记录当成新故障。
    if (Date.now() - n.t * 1000 > 30000) return;
    return n;
  }
  function hideToast() {
    clearTimeout(noticeT);
    deskToast.hidden = true;
    if (deskToast.parentNode !== row) row.insertBefore(deskToast, pill);
  }
  toastClose.onclick = () => { hideToast(); render(); };
  toastText.onclick = () => {
    tab = "desk"; deskJob = deskToast.dataset.target || ""; role = officeSel = null; backTo = "crew";
    hideToast();
    setOpen(true, { pin: true });
  };
  function reportDesk(s, health) {
    const alerts = s.desk?.alerts || [];
    const atDesk = open && isWorkbench() && tab === "desk";
    if (!deskToast.hidden && deskToast.classList.contains("dk-bad")) {
      if (atDesk || !alerts.some(a => a.type === "health" && String(a.seq) === deskToast.dataset.seq)) hideToast();
      else if (!health) return; // 状态推送和界面重绘都不能续期
    }
    const n = health || (!open && alerts.find(a => a.type !== "health" && a.seq > noticeSeq));
    if (!n) return;
    noticeSeq = Math.max(noticeSeq, n.seq);
    if (health) {
      lastHealth = { seq:n.seq, t:n.t };
      try { localStorage.setItem(HEALTH_KEY, JSON.stringify(lastHealth)); } catch {}
      if (atDesk) return;
    } else if (s.desk.mode === "focus" || s.settings.hud.focus || !s.settings.hud.notify_done) return;
    clearTimeout(noticeT);
    if (open) document.body.appendChild(deskToast);
    deskToast.classList.toggle("dk-urgent", open);
    deskToast.classList.toggle("dk-bad", !!health);
    toastText.textContent = toastText.title = n.text;
    toastClose.hidden = !health;
    deskToast.dataset.seq = String(n.seq);
    deskToast.dataset.target = n.id || "";
    deskToast.hidden = false;
    noticeT = setTimeout(() => { hideToast(); render(); }, health ? HEALTH_MS : 10500);
    window.__hudWake();
  }
  function panelHTML() {
    const ra = role && S.agents.find(a => a.id === role);
    const active = offices();
    const of = !ra && officeSel && active.find(o => o.id === officeSel);
    const body = isWorkbench() ? '<div id="desk-root" data-screen="'+tab+'"></div>' : ra ? roleTab(ra) : of ? officeTab(of) : tab === "chat" ? chatTab() : tab === "quests" ? questsTab() : crewTab();
    const tabs = [["crew","队员","team"],["desk","工作台","quests"],["spend","消耗","spend"]]
      .map(([k, t, ic]) => `<button class="${(ra || of ? "crew" : tab) === k ? "on" : ""}" data-tab="${k}">${icon(ic)}<span>${t}</span></button>`).join("");
    return `<div class="ph">${LOGO}<div class="tt">agentbus${of || !active.length ? "<span></span>" : `<button class="to-office" data-office-tab="${esc(active[0].id)}">${esc(officeCaption(active))}</button>`}</div>
        ${dock === "top" ? `<div class="tabs">${tabs}</div>` : ""}
        ${S.lead && !A(S.lead).sealed ? `<button class="ib lead-btn" data-openlead title="打开主位 ${esc(A(S.lead).name)}">${avatar(A(S.lead), 20)}</button>` : ""}
        <button class="ib ask-i ${tab === "ask" && !ra && !of ? "on" : ""}" data-ask title="问一下（⌘K）" aria-pressed="${tab === "ask"}">${ABAsk.icon}</button>
        <button class="ib" data-look title="外观" aria-haspopup="true">${icon("look")}</button>
        <button class="ib" data-go="base" title="打开基地：全部队员、模型和分身">${icon("base")}</button><button class="ib" data-close title="收起">${icon("collapse")}</button></div>
      <div class="body tab-${ra ? "role" : of ? "office" : tab} ${view === "scene" ? "v-scene" : ""}" ${isWorkbench() ? `data-keep="${tab}"` : ""}>${body}</div>
      ${dock !== "top" ? `<div class="foot tabs">${tabs}</div>` : ""}`;
  }
  // 新开的对话窗口：问主人要不要接入 bus（钩子报上来的，见 agentbus hook session）
  function noteHTML() {
    const n = joinNote, d = n.delivery || {}, nm = esc(n.name || d.name || "这个窗口");
    const x = `<button class="x" data-jn-close title="关掉">✕</button>`;
    if (d.via === "hook") return `<div class="ask note ok"><span class="t"><b>✅ ${nm} 已接入</b><i>在那个窗口发下一句话，它就会收到 agentbus 的规矩</i></span>${x}</div>`;
    if (n.installed) return `<div class="ask note ok"><span class="t"><b>✅ 钩子装好了</b><i>${esc(n.installed)}</i></span>${x}</div>`;
    return `<div class="ask note"><span class="t"><b>已记下：${nm} 接入</b><i>${n.err ? esc(n.err) : "它还收不到握手，选一个办法 ↓"}</i></span>
      <span class="ask-b">${d.can_hook ? `<button class="y" data-jn-install>装钩子</button>` : ""}<button class="n" data-jn-manual>手动配置</button>
      <button class="n" data-jn-copy title="复制后粘贴到那个对话框发送">复制口令</button></span>${x}</div>`;
  }
  function askHTML() {
    if (joinNote && !open) return noteHTML();
    const q = (S.join_ask || [])[0];
    if (!q && memo && !open) return `<div class="ask memo" role="dialog" aria-label="要记住这条吗"><button class="t" data-memo-open title="点开看全部"><b>要记住这条吗</b><i data-notr>${esc(memo.text)}</i></button>
      <span class="ask-b"><button class="n" data-memo-do="0">不要</button><button class="y" data-memo-do="1">留下</button></span></div>`;
    if (!q || open) return "";
    if (!q.agent || q.agent==="claude") return "";
    const a0 = A(q.agent), a = q.name && a0.name === a0.id ? { ...a0, name: q.name } : a0; // 名册里没有的（比如反重力）用检测时带来的名字
    const dir = String(q.cwd || "").split("/").filter(Boolean).pop() || "", sub = q.first ? clip(q.first, 22) : dir; // 先给第一句，认得出是哪个窗口
    // 短：头像、谁、第一句的前几个字、接入 / 不了（“以后都自动接入”在设置里）；侧边停靠时竖着排
    return `<div class="ask" data-conv="${esc(q.conv)}">${avatar(a, 22)}<span class="t"><b>${esc(a.name)} 新对话</b>${sub ? `<i data-notr>${esc(clip(sub, 16))}</i>` : ""}</span>
      <span class="ask-b"><button class="y" data-join="1">接入</button><button class="n" data-join="0">不了</button></span></div>`;
  }
  const MEMO = "ab-memo-seen-v1";
  function dropMemo() { if (!memo) return; clearTimeout(memo.timer); memo = null; render(); }
  function holdMemo() { if (memo) { clearTimeout(memo.timer); memo.timer = setTimeout(dropMemo, 15000); } }
  async function seekMemo() {
    if (!S || open || memo || asking() || focus() || dragging || dropdown || idleHidden || S.settings.hud.ask_pop === false || !deskToast.hidden) return;
    if (Date.now() - (Number(localStorage.getItem(MEMO + "-at")) || 0) < 30 * 60000) return; // 半小时最多问一次
    const project = S.project_key || S.project || "";
    const d = await fetch("/api/desk/knowledge?hud=1&project=" + encodeURIComponent(project)).then(r => r.ok ? r.json() : null).catch(() => null);
    let seen = []; try { seen = JSON.parse(localStorage.getItem(MEMO)) || []; } catch {}
    const row = (d?.items || []).find(x => x.state === "pending" && !seen.includes(x.id));
    if (!row || open || asking()) return;
    try { localStorage.setItem(MEMO, JSON.stringify([row.id, ...seen].slice(0, 200))); localStorage.setItem(MEMO + "-at", Date.now()); } catch {}
    memo = { id: row.id, text: row.text || "", project }; holdMemo();
    invoke("hud_front"); render();
  }
  setInterval(seekMemo, 60000); setTimeout(seekMemo, 8000);
  askEl.addEventListener("pointerenter", () => { if (memo) clearTimeout(memo.timer); });
  askEl.addEventListener("pointerleave", holdMemo);
  askEl.addEventListener("click", e => {
    if (!memo) return;
    if (e.target.closest("[data-memo-open]")) { memo = null; tab = "ask"; backTo = "crew"; role = officeSel = null; setOpen(true, { pin: true }); return; }
    const b = e.target.closest("[data-memo-do]"); if (!b) return;
    const m = memo; clearTimeout(m.timer);
    askEl.querySelector(".ask").classList.add("bye");
    fetch("/api/desk/remember", { method: "POST", body: JSON.stringify({ id: m.id, approve: b.dataset.memoDo === "1", project: m.project }) })
      .then(r => { if (!r.ok) throw 0; }).catch(() => { try { localStorage.setItem(MEMO, JSON.stringify((JSON.parse(localStorage.getItem(MEMO)) || []).filter(x => x !== m.id))); } catch {} }); // 没存上：下次再问
    setTimeout(() => { if (memo === m) dropMemo(); }, 200);
  });
  function setNote(n) { // 换卡 / 关卡都走这里：先清掉旧卡的定时器，旧定时器不会关掉新卡
    if (joinNote) clearTimeout(joinNote.timer);
    joinNote = n; render();
  }
  async function copyText(t) { // Tauri 的网页里剪贴板接口偶尔不给用：退回老办法
    try { await navigator.clipboard.writeText(t); return true; } catch (e) {
      const ta = document.createElement("textarea"); ta.value = t; ta.style.position = "fixed"; ta.style.opacity = "0"; document.body.appendChild(ta); ta.select();
      const ok = document.execCommand("copy"); ta.remove(); return ok; }
  }
  askEl.addEventListener("click", async e => {
    if (!joinNote) return;
    const d = joinNote.delivery || {};
    if (e.target.closest("[data-jn-close]")) { setNote(null); return; }
    if (e.target.closest("[data-jn-copy]")) {
      const btn = e.target.closest("[data-jn-copy]");
      if (await copyText(d.phrase || "")) { btn.textContent = "已复制，去对话框粘贴发送"; btn.classList.add("done"); }
      return;
    }
    if (e.target.closest("[data-jn-manual]")) { invoke("open_main", { page: "settings/connect" }); return; }
    if (e.target.closest("[data-jn-install]")) {
      const me = joinNote; // 装钩子要一会儿：回来时卡片已经关了 / 换成别的窗口的，就不动它
      const r = await fetch("/api/connectors/install", { method: "POST", body: JSON.stringify({ id: d.connector }) }).then(x => x.json()).catch(() => ({ error: "装失败了" }));
      if (joinNote !== me) return;
      if (r.error) { me.delivery = { ...d, can_hook: false }; me.err = r.error; }
      else me.installed = r.note || "装好了";
      render();
    }
  });
  askEl.addEventListener("click", e => {
    const b = e.target.closest("[data-join]"); if (!b) return;
    const box = askEl.querySelector(".ask"), always = null; // 「以后都自动接入」挪到设置里了
    const accept = b.dataset.join === "1";
    fetch("/api/join", { method: "POST", body: JSON.stringify({ conv: box.dataset.conv, accept, always: always && always.checked ? true : undefined }) })
      .then(r => r.json()).then(r => { // 接入后一定给反馈：装了钩子说清楚什么时候生效；没装给兜底选项
        if (!accept || !r.delivery) return;
        setNote({ delivery: r.delivery, name: r.name || A(r.delivery.connector).name, t: Date.now() });
        if (r.delivery.via === "hook") { const me = joinNote; me.timer = setTimeout(() => { if (joinNote === me) setNote(null); }, 8000); }
      }).catch(() => {});
    box.classList.add("bye");
  });
  const MOON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.2 14.6A8.2 8.2 0 0 1 9.4 3.8a8.6 8.6 0 1 0 10.8 10.8z" fill="currentColor"/></svg>`;
  // 苹果控制中心那种：月亮圆标，开着时圆标是靛蓝底；比胶囊矮一点，中线对齐
  const focusBtn = () => `<button class="md ${focus() ? "on" : ""}" data-focus aria-label="专注模式" title="${focus() ? "专注模式已开：只保持收起，不自动弹出（点一下关）" : "专注模式：只保持收起，不自动弹出"}" aria-pressed="${focus()}"><span class="fz-ic">${MOON}</span></button>`;
  // 出门模式：电脑不睡、硬盘不停转，笔记本合盖也不睡，好在手机上继续指挥；开着时圆标是橙色，有哪项不在线就加个红点
  const BAG = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4h6a2 2 0 0 1 2 2v1h2.5A1.5 1.5 0 0 1 21 8.5v9A1.5 1.5 0 0 1 19.5 19h-15A1.5 1.5 0 0 1 3 17.5v-9A1.5 1.5 0 0 1 4.5 7H7V6a2 2 0 0 1 2-2zm0 2v1h6V6H9z" fill="currentColor"/></svg>`;
  const away = () => (S && S.away) || {};
  const awayTip = () => {
    const a = away(), bad = (a.bad || []).map(c => `${c.name}：${c.detail}`).join("；");
    if (a.on) return `出门模式已开：电脑不睡${a.lid ? "、合盖也不睡" : ""}（点一下关）${bad ? "。注意 → " + bad : ""}`;
    return `出门模式：电脑不睡、硬盘不停转${a.laptop ? "，笔记本合盖也不睡" + (a.authorized ? "" : "（第一次会让你输一次开机密码授权）") : ""}`;
  };
  const awayBtn = () => `<button class="md aw ${away().on ? "on" : ""}" data-away aria-label="出门模式" title="${esc(awayTip())}" aria-pressed="${!!away().on}"><span class="fz-ic">${BAG}${(away().bad || []).length ? '<i class="aw-dot"></i>' : ""}</span></button>`;
  const wings=[focusPeek,peekEl];
  // 专注和出门平时很少开关：合成一颗小胶囊，两个图标，开着的亮；说明在悬停提示里，位置不动就不会点错
  const peekHTML = () => `<div class="fz modes">${focusBtn()}${awayBtn()}</div>`;
  // 贴着胶囊（或小人、接入卡片）实际露出来的那一截放，竖直方向和胶囊中线对齐；
  // 用 offset 尺寸，不受弹出动画的缩放影响
  let peekWidth=0, peekHeight=0;
  function placePeek() {
    if(!peekOn)return;
    peekWidth=innerWidth;peekHeight=innerHeight;
    const rs = [...row.children, island].map(e => e.getBoundingClientRect()).filter(b => b.width && b.height); // 胶囊和窗体取最外边，按钮不会压到任何一个
    const r = rs.length ? rs.reduce((a, b) => ({ left: Math.min(a.left, b.left), right: Math.max(a.right, b.right), top: Math.min(a.top, b.top), bottom: Math.max(a.bottom, b.bottom) }))
      : island.getBoundingClientRect();
    const h=r.bottom-r.top;
    const cy=h<=64?(r.top+r.bottom)/2:r.top+24;
    // 顶部和底部沿用原有两侧留白。贴屏幕侧边时只占靠内的一侧，两个模式按钮收成图标。
    const side=edge==="right"||edge==="left";
    const wide=focusPeek.offsetWidth+16,wide2=peekEl.offsetWidth+16;
    const only=side?(edge==="right"?"l":"r"):r.left<wide?"r":innerWidth-r.right<wide2?"l":"";
    for(const el of wings) {
      const atLeft=only?only==="l":el===focusPeek;
      el.classList.toggle("tight",side);
      const gap=8+(only&&el===peekEl?focusPeek.offsetWidth+6:0);
      el.dataset.side=atLeft?"l":"r";
      el.style.left=Math.round(atLeft?r.left-el.offsetWidth-gap:r.right+gap)+"px";
      el.style.top=Math.round(Math.max(0,cy-el.offsetHeight/2))+"px";
    }
    placeOcx();
    lens(480);
  }
  function showPeek() {
    if (memo) return; // 正在问他一件事：两侧按钮先不出来
    clearTimeout(peekT);peekT=null;
    if (open || dragging || !S || idleHidden || S.settings.hud.enabled===false) return;
    if (peekOn) {
      // 原生窗口刚收窄时，鼠标事件可能早于 resize 到达。
      if (peekWidth!==innerWidth || peekHeight!==innerHeight) placePeek();
      return;
    }
    peekOn = true;
    set(peekEl, peekHTML());
    ABCapsule.show(focusPeek,!!S.settings.preview);
    for(const el of wings){el.hidden=false;el.inert=false;}
    placePeek();
    requestAnimationFrame(() => {
      if (peekOn && !open && !dragging) for(const el of wings)el.classList.add("in");
    });
  }
  function hidePeek(now=false) {
    if(!now&&(!peekOn||peekT||dropdown))return;
    clearTimeout(peekT);
    const go = () => {
      peekT=null;peekOn=false;placeOcx();
      ABCapsule.hide(focusPeek);
      for(const el of wings){el.classList.remove("in");el.inert=true;if(now)el.hidden=true;}
    };
    if (now) go(); else peekT = setTimeout(go,200);
  }
  for(const el of [island,...wings]) {
    el.addEventListener("mouseenter", () => {if(!open&&(el===island||peekOn))showPeek();});
    el.addEventListener("mouseleave", () => hidePeek());
  }
  // 下拉面板与工作台各自持有视图。展开时把原生窗口的透明边扩到刚好容纳二者。
  // 用收起时的屏幕坐标定位，不切换 tab，不让鼠标下的胶囊跳走。
  const pop=$("#focus-dropdown");
  let dropdown=null;
  function positionDrop(win){
    // 读取布局盒，快速点击时淡入缩放还没有结束。
    const rect=el=>({left:el.offsetLeft,top:el.offsetTop,width:el.offsetWidth,right:el.offsetLeft+el.offsetWidth,bottom:el.offsetTop+el.offsetHeight});
    const r=island.getBoundingClientRect(),a=rect(focusPeek),b=rect(peekEl);
    const native=Array.isArray(win)&&win.length===4&&win.every(Number.isFinite);
    const [x,y,w,h]=native?win:[0,0,innerWidth,innerHeight];
    const ax=native?(screen.availLeft||0):0,ay=native?(screen.availTop||0):0;
    const aw=native?screen.availWidth:innerWidth,ah=native?screen.availHeight:innerHeight;
    const side=dock!=="top",anchor=x+a.left+a.width/2;
    const leftBound=ax+14,rightBound=ax+aw-14,topBound=ay+13,bottomBound=ay+ah-13;
    const width=Math.min(aw-28,476);
    const mid=(Math.min(a.left,b.left,r.left)+Math.max(a.right,b.right,r.right))/2;
    const startX=side?(edge==="right"?x+a.right-width:x+a.left):x+mid-width/2;
    const px=clamp(startX,leftBound,rightBound-width);
    // 高竖条停靠时，面板从内侧的迷你胶囊下沿展开，不盖住队员头像。
    const downY=y+Math.ceil(side?a.bottom:Math.max(a.bottom,b.bottom,r.bottom))+10;
    const upY=y+Math.floor(side?a.top:Math.min(a.top,b.top,r.top))-10;
    const below=bottomBound-downY,above=upY-topBound;
    const up=edge==="bottom"||(below<316&&above>below);
    const height=Math.min(316,Math.floor(up?above:below));
    const py=up?upY-height:downY;
    const l=native?Math.max(ax+4,Math.floor(Math.min(x,px-12))):0;
    const t=native?Math.floor(Math.min(y,py-12)):0;
    const right=native?Math.min(ax+aw-4,Math.ceil(Math.max(x+w,px+width+12))):w;
    const bottom=native?Math.ceil(Math.max(y+h,py+height+12)):h;
    if(native){
      const dw=right-l,dh=bottom-t;
      const target=edge==="top"||edge==="bottom"?edge:"float";
      // hud_resize 对自由悬浮的窗口按 anchor 保持中心。侧停靠时也可用它固定绝对位置。
      const top=target==="float"?clamp(t,ay+4,ay+ah-dh-4):t;
      island.style.setProperty("--ac-left",x+r.left-l+"px");
      island.style.setProperty("--ac-top",y+r.top-top+"px");
      island.classList.add("ac-anchored");
      lastWin=null;
      invoke("hud_resize",{w:dw,h:dh,dock:target,offset:l+dw/2-(ax+aw/2),anchor:dh,cx:l+dw/2,cy:top+dh/2});
      pop.style.top=py-top+"px";
    }else pop.style.top=py+"px";
    pop.style.left=px-l+"px";
    pop.style.width=width+"px";
    pop.style.height=Math.max(110,height)+"px";
    pop.style.setProperty("--ac-anchor",clamp(anchor-px,22,width-22)+"px");
    pop.dataset.dir=up?"up":"down";
    placePeek();
  }
  function finishDrop(d){
    if(!d||d!==dropdown)return;
    clearTimeout(d.end);
    dropdown=null;
    pop.classList.remove("shown");
    pop.hidden=true;pop.replaceChildren();
    island.style.transition="none"; // 放回原位时不滑一下
    island.classList.remove("ac-anchored");
    island.style.removeProperty("--ac-top");island.style.removeProperty("--ac-left");
    void island.offsetWidth;island.style.transition="";
    focusPeek.classList.remove("expanded");
    focusPeek.querySelector("button")?.setAttribute("aria-expanded","false");
    if(!awayBusy)set(peekEl,peekHTML());
    if(!open&&!dragging){
      render();
      if(peekOn)placePeek();
      if(d.keyboard)focusPeek.querySelector("button")?.focus({preventScroll:true});
      else if(!wings.some(el=>el.matches(":hover"))&&!island.matches(":hover"))hidePeek();
    }
  }
  function closeDrop(immediate=false,keyboard=false){
    const d=dropdown;
    if(!d)return;
    if(immediate){finishDrop(d);return;}
    if(d.end)return;
    d.keyboard=keyboard;
    pop.classList.remove("shown");
    pop.inert=true;
    if(matchMedia("(prefers-reduced-motion: reduce)").matches)finishDrop(d);
    else d.end=setTimeout(()=>finishDrop(d),130);
  }
  async function showDrop(keyboard){
    clearTimeout(peekT);peekT=null;
    clearTimeout(layout.t);clearTimeout(shrinkT);shrinkT=null;
    const d=dropdown={opened:performance.now()};
    setThrough(false);
    const win=await invoke("hud_pos");
    if(dropdown!==d||d.end||open||dragging)return;
    positionDrop(win);
    pop.hidden=false;pop.inert=false;
    const host=document.createElement("div");
    host.className="ac-dropdown";
    pop.replaceChildren(host);
    ABDesk.mount(host,S,"focus");
    focusPeek.classList.add("expanded");
    focusPeek.querySelector("button")?.setAttribute("aria-expanded","true");
    requestAnimationFrame(()=>{
      if(dropdown!==d||d.end)return;
      pop.classList.add("shown");
      if(keyboard)pop.focus({preventScroll:true});
    });
  }
  focusPeek.addEventListener("click",ev=>{
    if(!ev.target.closest("[data-capsule]")||!S||dragging||open)return;
    if(dropdown)closeDrop(false,ev.detail===0);else showDrop(ev.detail===0);
  });
  document.addEventListener("keydown",ev=>{
    if(ev.key==="Escape"&&dropdown&&!ev.defaultPrevented){
      ev.preventDefault();closeDrop(false,true);}
  });
  // 网页能收到的点击先按真实目标处理。原生应用在后台时由 __hudPress 补上。
  document.addEventListener("pointerdown",ev=>{
    if(!dropdown||pop.contains(ev.target)||focusPeek.contains(ev.target))return;
    closeDrop(!!ev.target.closest(".island,.peek-wing"));
  },true);

  // 应用本体每 60 毫秒报一次光标（窗口不是当前窗口时网页自己收不到鼠标移入）：
  // 落在胶囊上就弹按钮；按钮和胶囊之间的缝也算在内，免得移过去时按钮先收了
  const within = (r, x, y, m = 0) => r.width && x >= r.left - m && x <= r.right + m && y >= r.top - m && y <= r.bottom + m;
  let hoverSeen = false;
  window.__hudHover = (x, y) => {
    if (!hoverSeen && x != null) { hoverSeen = true; report("hover 通道正常"); }
    if (x == null) { if (!open) hidePeek(); setThrough(false); return; }
    const onIsland = within(island.getBoundingClientRect(), x, y, 2);
    const onDrop=dropdown&&!pop.hidden&&within(pop.getBoundingClientRect(),x,y,2);
    const onPeek = peekOn && wings.some(el=>within(el.getBoundingClientRect(), x, y, 10));
    if (!open && !dragging) { if (onIsland || onPeek) showPeek(); else if (peekOn) hidePeek(); }
    // 透明留白处让点击穿过去；拖动时整个窗口都接鼠标
    setThrough(!dragging && !onIsland && !onPeek && !onDrop);
  };
  window.addEventListener("resize", () => peekOn ? placePeek() : placeOcx());
  // 胶囊文字一变（轮播谁在干什么）宽度就变：按钮跟着挪，永远贴在胶囊外侧，不会压上去
  if (window.ResizeObserver) { const ro = new ResizeObserver(() => { if (peekOn) placePeek(); else placeOcx(); }); ro.observe(row); ro.observe(pill); ro.observe(island); }
  let awayBusy = false;
  peekEl.addEventListener("click", async e => {
    if (e.target.closest("[data-away]")) {
      if (awayBusy) return;
      awayBusy = true;
      try {
        const on = !away().on;
        const post = body => fetch("/api/away", { method: "POST", body: JSON.stringify(body) }).then(r => r.ok ? r.json() : null).catch(() => null);
        if (on && away().laptop && !away().authorized) await post({ authorize: true });
        const r = await post({ on });
        if (r && S) S.away = { ...r, bad: (r.checks || []).filter(c => !c.ok) };
        set(peekEl, peekHTML());
      } finally {
        awayBusy = false;
      }
      return;
    }
    if (!e.target.closest("[data-focus]")) return;
    const on = !focus();
    S.settings.hud.focus = on;
    fetch("/api/settings", { method: "POST", body: JSON.stringify({ hud: { focus: on } }) });
    set(peekEl, peekHTML());
    document.body.classList.toggle("focus", on);
  });
  function badge() {
    const b = pill.querySelector(".badge");
    if (!b) return;
    const n = new Set([...S.running.map(r => r.agent), ...S.agents.filter(a => a.state === "working").map(a => a.id)]).size;
    const v = n ? String(n) : "";
    if (b.textContent !== v) b.textContent = v;
  }
  function set(el, html) { if (el.dataset.html !== html) { el.dataset.html = html; el.innerHTML = html; return true; } return false; }
  // ---------- 面板内容：外框和标签一直在，只换正文；工作台、消耗、问一下切走后留着，回来时滚动位置和没写完的字都在 ----------
  const ORDER = ["crew", "sub", "desk", "spend", "ask"];
  let shownKey = "", shownAt = "";
  const pageKey = () => role ? "sub:" + role : officeSel ? "sub:" + officeSel : tab;
  const bodyOf = k => [...panel.children].find(el => el.dataset.keep === k);
  const sameFace = (a, b) => a.classList.contains("client-face") && a.dataset.client === b.dataset?.client && plainFace(a).isEqualNode(b);
  function paintPanel() {
    const tpl = document.createElement("template"), html = panelHTML();
    if (panel.dataset.html === html && panel.dataset.edge === dock) return;
    panel.dataset.html = html;
    tpl.innerHTML = html;
    const [ph, body, foot] = ["ph", "body", "foot"].map(c => [...tpl.content.children].find(el => el.classList.contains(c)));
    const key = pageKey();
    if (panel.dataset.edge !== dock || !panel.firstElementChild) {
      panel.replaceChildren(ph, body, ...(foot ? [foot] : []));
      panel.dataset.edge = dock; shownKey = key; shownAt = tab;
    } else {
      const at = c => [...panel.children].find(el => el.classList.contains(c) && !el.hidden);
      AB.morph(at("ph"), ph, sameFace);
      if (foot) AB.morph(at("foot"), foot);
      const cur = at("body");
      if (key === shownKey) { if (!cur.dataset.keep) AB.morph(cur, body, sameFace); }
      else {
        const kept = body.dataset.keep && bodyOf(body.dataset.keep), next = kept || body;
        if (cur.dataset.keep) { cur.hidden = true; cur.firstElementChild.removeAttribute("id"); } else cur.remove();
        if (!kept) panel.insertBefore(body, foot ? at("foot") : null);
        next.hidden = false;
        if (kept) next.firstElementChild.id = "desk-root";
        next.classList.remove("from-l", "from-r");
        if (open && Date.now() - openedAt > 60) {
          const i = k => ORDER.indexOf(k.startsWith("sub:") ? "sub" : k);
          void next.offsetWidth;
          next.classList.add(i(key) < i(shownKey) ? "from-l" : "from-r");
        }
        shownKey = key;
        if (kept) ABDesk.wake(next.firstElementChild);
      }
    }
    panel.querySelectorAll(".tabs").forEach(AB.slide);
  }
  // 鼠标移到标签上就先把内容读好，点下去不用等
  function warm(k) {
    if (!["desk", "spend"].includes(k) || bodyOf(k) || !S) return;
    const el = document.createElement("div");
    el.className = "body tab-" + k; el.dataset.keep = k; el.hidden = true;
    el.innerHTML = `<div data-screen="${k}"></div>`;
    panel.insertBefore(el, [...panel.children].find(x => x.classList.contains("foot")) || null);
    ABDesk.mount(el.firstElementChild, S, k, "", false);
  }
  // 某一页画到一半出错时也要排好版、给条退路，不能只剩一块空玻璃
  function render() {
    try { draw(); }
    catch (err) {
      console.error(err); report("界面出错：" + (err && err.stack || err));
      if (!S || dropdown) return;
      if (open) {
        panel.dataset.html = "";
        panel.innerHTML = `<div class="oops"><b>这一页没画出来</b><span>${esc(err && err.message || "")}</span><div><button class="fb" data-tab="crew">回队员页</button><button class="fb" data-close>收起</button></div></div>`;
      }
      layout();
    }
  }
  function draw() {
    if (dropdown && open) finishDrop(dropdown);
    if (peekOn) requestAnimationFrame(placePeek); // 内容重画完再贴一次位置
    if (!S) return;
    const health = freshHealth(S.desk?.alerts);
    if (idleHidden && S.settings.hud.enabled !== false && health) {
      idleHidden = false;
      invoke("hud_visible", { on:true });
    }
    const hidden = idleHidden || S.settings.hud.enabled === false;
    document.body.classList.toggle("hud-hidden", hidden);
    if (hidden) {for(const el of mapped.keys())unmap(el);ocxPopup.hidden=true;detachSignal();hideToast();if(dropdown)closeDrop(true);if(peekOn)hidePeek(true);return;}
    if(dropdown){
      if(health || (asking() && !document.body.classList.contains("asking"))){
        closeDrop(true);return;
      }
      document.body.classList.toggle("focus",focus());
      if(!awayBusy)set(peekEl,peekHTML());
      syncOcx();
      const host=pop.querySelector(".ac-dropdown");
      if(host)ABDesk.mount(host,S,"focus");
      tick();return;
    }
    if(peekOn&&!awayBusy)set(peekEl,peekHTML());
    // 办公室每间单独一块；各干各的人直接坐在右边的条里，后面跟着正在说的那句话
    if (!pill.querySelector(":scope > .strip")) pill.innerHTML = `<span class="rooms"></span><span class="strip"><span class="solos"></span><span class="said"></span></span>`;
    const [rooms, strip] = pill.children, [solos, said] = [".solos", ".said"].map(c => strip.querySelector(":scope > " + c)); // 条里还垫着一层微光，不能按次序取
    ABFig.feed(S);
    const was = grab(), told = shownRun + shownAgent + aimed;
    const [teamsHTML, soloHTML] = roomsHTML();
    const nextPill = pillHTML(), stir = stirred(), old = stir && canWave() ? ABWave.take(strip, said) : null;
    AB.paint(rooms, teamsHTML); AB.paint(solos, soloHTML);
    strip.classList.toggle("on", S.running.length > 0 || S.agents.some(a => a.state === "working"));
    spinOrbs();
    // 简报轮换和动作文本更新不重建同一排头像，绿点连续旋转。
    if (said.dataset.html !== nextPill) {
      const old = said.querySelector(".faces");
      const template = document.createElement("template");
      template.innerHTML = nextPill;
      const fresh = template.content.querySelector(".faces");
      // 状态点颜色不属于头像内容。简报更新时保持已有轨道及波纹的动画进度。
      if (old && fresh && ocxHost?.dataset.ocx && old.contains(ocxHost)) {
        const match = [...fresh.querySelectorAll(".client-face")].find(el => el.dataset.client === ocxHost.dataset.client);
        if (match) {
          match.dataset.ocx = ocxHost.dataset.ocx;
          match.dataset.faultCode = ocxHost.dataset.faultCode;
        }
      }
      if (old && fresh && plainFace(old).isEqualNode(fresh) && said.firstElementChild === old &&
          template.content.firstElementChild === fresh) {
        while (old.nextSibling) old.nextSibling.remove();
        fresh.remove();
        said.append(template.content);
      } else said.replaceChildren(template.content);
      said.dataset.html = nextPill;
    }
    strip.classList.toggle("apart", !!soloHTML && (aimed ? aimed[0] !== "@" : !!shownAgent && !seats.includes(shownAgent)));
    set(askEl, askHTML());
    badge();
    reportDesk(S, health);
    document.body.classList.toggle("dk-notify", !open && !deskToast.hidden);
    document.body.classList.toggle("asking", !open && asking());
    document.body.classList.toggle("in-rooms", !open && !!pill.querySelector(".team, .solo") && !asking() && !ball);
    document.body.classList.toggle("memo", !open && !!memo && !joinNote && !(S.join_ask || []).length);
    if (memo && !open && peekOn) hidePeek(true);
    document.body.classList.toggle("focus", focus());
    if (open) {
      const desk=isWorkbench();
      panel.classList.toggle("dk-panel",desk);
      // 五个标签同宽，切换时标签按钮不动；高度跟着内容走
      const height = (screen.availHeight || 800) - 130;
      panel.style.setProperty("--pw", panelWidth() + "px");
      if (T) island.style.setProperty("--room", (screen.availHeight || 800) - 16 + "px");
      panel.style.setProperty("--ph", Math.max(290, Math.min(dock === "top" ? 460 : 558, height)) + "px");
      if (!role && !officeSel && (tab === "desk" || tab === "crew") && news().length) markSeen();
      // 侧边场景：竖着最多放 6 位，每位的高度按屏幕高度算，保证 6 位一屏放得下；超过 6 位才滑动
      if (dock !== "top") panel.style.setProperty("--ah", Math.max(70, Math.min(104, Math.floor(((screen.availHeight || 860) - 300) / 6))) + "px");
      const typing = document.activeElement && ["hc-text"].includes(document.activeElement.id); // 工作过程的输入框由 loadJob 自己恢复焦点
      if (!typing || desk) {
        const scroll = panel.querySelector(".jv-l")?.scrollTop;
        const officeScroll = panel.querySelector(".tab-office")?.scrollTop;
        const prevRole = panel.querySelector(".role");
        const roleScroll = prevRole?.scrollTop;
        const prevFace = prevRole?.querySelector(".rh .client-face");
        if (prevFace && prevFace === ocxHost) detachSignal();
        const phase = prevFace?.querySelector(".dot-orbit")?.getAnimations()[0]?.currentTime;
        const prevReply = panel.querySelector(".jv-latest p");
        const replyScroll = prevReply?.scrollTop;
        paintPanel();
        if(desk) {
          ABDesk.mount(panel.querySelector("#desk-root"),S,tab,deskJob,false);
          deskJob="";
        }
        const current = panel.querySelector(".role");
        const face = current?.querySelector(".rh .client-face");
        if (current && prevRole && face && prevFace && !prevFace.isConnected && plainFace(prevFace).isEqualNode(face)) {
          current.scrollTop = roleScroll;
          // 工单刷新时让头像、外环和双圆沿用同一进度。
          if (phase != null) {
            for (const anim of face.getAnimations({subtree:true})) {
              if (anim.animationName === "spin") anim.currentTime = phase;
            }
          }
        }
        const reply = panel.querySelector(".jv-latest p");
        if (replyScroll && reply?.textContent === prevReply.textContent) reply.scrollTop = replyScroll;
        const list = panel.querySelector(".jv-l");
        if (scroll && list) list.scrollTop = scroll;
        const officeBody = panel.querySelector(".tab-office");
        if (officeScroll && officeBody) officeBody.scrollTop = officeScroll;
      }
    }
    document.body.classList.toggle("troupe", troupe());
    if (troupe()) {
      if (!ABStage.el.isConnected) troupeEl.appendChild(ABStage.el);
      if (!open) ABStage.sync(S, { dock, edge: document.body.dataset.edge, idleLead: S.lead });
    } else if (ABStage.el.isConnected) ABStage.el.remove();
    syncOcx();
    tick();
    if (AB.lang === "en") I18N.walk(pill); // 先译再量，宽度才对
    layout();
    const wave = old && canWave() && { host: said, before: old, after: ABWave.take(strip, said), palette: stir.hue, who: stir.who };
    glide(was, !wave && told !== shownRun + shownAgent + aimed);
    if (wave) ripple(strip, wave);
    hum();
    placeOcx();
  }
  // 状态真变了才起一整道光波：开工、交付、失败、暂停或停下，从那个人那里漾开。换人说话只换字
  const canWave = () => !open && !ball && dragless() && document.body.classList.contains("in-rooms");
  const dragless = () => !drag && !dragging;
  let told0 = null, stirAt = 0;
  const HALT = ["paused", "stopped", "taken", "transferred"], workedAt = new Map();
  function stirred() {
    const l = news(), now = Date.now(), was = told0, known = jobs.length || was;
    const run = new Set(S.running.filter(r => !r.queued).map(r => r.id)), state = new Map(jobs.map(j => [j.id, j.state]));
    for (const [id, at] of workedAt) if (now - at >= 120000) workedAt.delete(id);
    const busy = S.agents.filter(a => a.state === "working"), woke = busy.find(a => !(now - workedAt.get(a.id) < 120000)); // 思考间隙里会短暂显示成没在干活，两分钟内回来不算重新开工
    for (const a of busy) workedAt.set(a.id, now);
    told0 = { news: known ? new Set(l.map(j => j.id)) : null, run, state };
    if (!was) return null;
    const done = was.news && l.find(j => !was.news.has(j.id));
    if (done) { stirAt = now; return { hue: done.state === "failed" ? "red" : "green", who: done.agent }; }
    const began = S.running.find(r => run.has(r.id) && !was.run.has(r.id)), halted = jobs.find(j => HALT.includes(j.state) && was.state.has(j.id) && !HALT.includes(was.state.get(j.id)));
    const who = (began || halted)?.agent || woke?.id;
    if (!who || now - stirAt < 5000) return null; // 一口气派出好几单，只起一道
    stirAt = now; return { hue: "", who };
  }
  function ripple(strip, wave) {
    const face = wave.who && pill.querySelector(`:scope > :not([data-live]) .mate[data-key="${CSS.escape(wave.who)}"]`);
    const team = face ? face.closest(".team:not([data-live])") : pill.querySelector(":scope > .rooms > .team.on:not([data-live])");
    if (team) ABWave.play(team, { from: face || team.querySelector(".mate"), palette: wave.palette });
    ABWave.play(strip, { ...wave, from: team ? null : face, delay: team ? .16 : 0 });
  }
  // 有人在干活的那几块：玻璃里有一层很淡的光慢慢流动。图只算一次，移动交给系统合成
  function hum() {
    if (document.body.classList.contains("in-rooms")) for (const el of blocks()) {
      const on = (el.classList.contains("strip") && S.running.length) || el.querySelector(".mate:not(.rest)");
      const side = dock !== "top";
      let glow = el.querySelector(":scope > .hum");
      if (glow && glow.side !== side) {
        clearTimeout(glow.exitTimer);
        glow.remove();
        glow = null;
      }
      if (on && !glow) el.prepend(ABWave.hum(side));
      else if (on && glow?.exitTimer) {
        // 淡出期间再次开工：从当前亮度接续，不叠加多层微光。
        clearTimeout(glow.exitTimer);
        glow.exitTimer = 0;
        glow.classList.remove("bye");
      } else if (!on && glow && !glow.exitTimer) {
        glow.classList.add("bye");
        glow.exitTimer = setTimeout(() => glow.remove(), 900);
      }
    }
  }
  // 条形和每块玻璃变长变短、有人来有人走：从原来的样子滑到新样子。先记下此刻多宽，排好版再从那里走过去，
  // 中途又变了就接着当前位置走
  const gliding = new Map();
  const GLIDE = { duration: 340, easing: "cubic-bezier(.32,.72,0,1)" };
  const blocks = () => [...pill.querySelectorAll(":scope > .rooms > .team:not([data-live]), :scope > .strip")];
  function grab() {
    pill.querySelectorAll("[data-live]:not(.wave, .hum)").forEach(x => x.remove());
    pill.classList.remove("gliding");
    const was = open || !document.body.classList.contains("in-rooms") || island.classList.contains("closing") ? null : new Map();
    if (was) {
      was.dock = dock;
      let prev = null;
      for (const el of blocks()) {
        const r = el.getBoundingClientRect();
        was.set(el, { size: dock === "top" ? r.width : r.height, prev });
        prev = el;
      }
    }
    for (const [el, { anim, from, to }] of gliding) {
      // 只传递进度和关键帧，不把上轮的 Animation、回调或 DOM 快照传给下一轮。
      const w = was?.get(el);
      if (w) w.motion = { from, to, at: anim.currentTime };
      anim.onfinish = null;
      anim.cancel();
      anim.effect = null;
    }
    gliding.clear();
    return was;
  }
  // 回调独立于 glide 的临时布局表，连续打断时也不会串起历次布局。
  function startGlide(el, from, to, side, at) {
    const anim = el.animate([from, to], GLIDE);
    if (at != null) anim.currentTime = at;
    gliding.set(el, { anim, to: to[side], from });
    pill.classList.add("gliding");
    anim.onfinish = () => {
      anim.onfinish = null;
      if (gliding.get(el)?.anim !== anim) return;
      gliding.delete(el);
      if (el.hasAttribute("data-live")) el.remove();
      if (!gliding.size) pill.classList.remove("gliding");
    };
  }
  function glide(was, talk) {
    if (!was || was.dock !== dock || open || !document.body.classList.contains("in-rooms") || still.matches) return;
    const side = dock === "top" ? "width" : "height", pads = dock === "top" ? ["paddingLeft", "paddingRight", "marginRight"] : ["paddingTop", "paddingBottom", "marginBottom"];
    const gone = { [side]: "0px", [pads[0]]: "0px", [pads[1]]: "0px", [pads[2]]: "-6px", opacity: 0, overflow: "hidden" };
    const now = blocks(), sizes = now.map(el => { const r = el.getBoundingClientRect(); return dock === "top" ? r.width : r.height; });
    now.forEach((el, i) => {
      const w = was.get(el), to = sizes[i] + "px", g = w?.motion;
      if (!w) startGlide(el, gone, { [side]: to, overflow: "hidden" }, side);
      else if (g && g.to === to) startGlide(el, g.from, { [side]: to }, side, g.at);
      else if (Math.abs(w.size - sizes[i]) > .5) startGlide(el, { [side]: w.size + "px" }, { [side]: to }, side);
    });
    for (const [el, w] of was) { // 只在确实退场时复制节点，平时不序列化整条玻璃和微光图片。
      if (el.isConnected || !(w.size > 1)) continue;
      const ghost = el.cloneNode(true); ghost.dataset.live = ""; ghost.inert = true;
      const rooms = pill.querySelector(":scope > .rooms");
      if (w.prev?.isConnected && w.prev.parentNode === rooms) w.prev.after(ghost); else rooms.prepend(ghost);
      startGlide(ghost, { [side]: w.size + "px", opacity: 1, overflow: "hidden" }, gone, side);
    }
    if (talk) for (const x of pill.querySelectorAll(":scope > .strip > .said > *")) x.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 260, easing: "ease-out" });
    if (gliding.size) lens(480);
  }

  // ---------- 交互 ----------
  // 按下时记住点的是谁：拖动用了指针捕获，松手后的 click 目标会变成整排容器，不能再看 e.target
  // 指着哪一间办公室、哪一个人，条形上的字就说谁；宽度先定住，字换了条形也不伸缩
  let leaving = 0;
  const aim = (id, now) => {
    clearTimeout(leaving);
    if (!id && aimed && !now) { leaving = setTimeout(() => aim("", true), 120); return; } // 跨过两块之间的缝不算离开
    const all = id[0] === "@" && (id === "@+" || spread); // 指到“+N”就把人放全，离开这一排再收
    if (id === "@+") id = aimed[0] === "@" ? aimed : "@" + front;
    if (id === aimed && all === spread) return;
    spread = all;
    const strip = pill.querySelector(":scope > .strip");
    if (id && !aimed) pill.style.setProperty("--sw", gliding.get(strip)?.to || strip.offsetWidth + "px"); // 正在伸缩就取终点的宽度
    pill.classList.toggle("aimed", !!id);
    aimed = id;
    render();
    peekFault();
  };
  pill.addEventListener("pointerover", e => { if (!open && dock === "top" && !drag && document.body.classList.contains("in-rooms")) aim(e.target.closest("[data-aim]:not(.rest)")?.dataset.aim || ""); });
  pill.addEventListener("pointerleave", () => aim(""));
  let downOn = null;
  row.addEventListener("pointerdown", e => { downOn = e.target; }, true);
  row.addEventListener("click", e => {
    if (row.dataset.justDragged) return;
    const t = (downOn && row.contains(downOn) ? downOn : e.target);
    downOn = null;
    if (!t.closest || !t.closest(".pill, .fg")) return;
    const o = t.closest("[data-office]");
    officeSel = o?.dataset.office || null; role = null;
    const groupSel = o?.dataset.group;
    backTo = "";
    if (!o) {
      const fresh = t.closest(".news") && news()[0]; // 点橙色「新交付」直达那一单，点别处都是队员页
      tab = fresh ? "desk" : "crew";
      if (fresh) { deskJob = fresh.id; backTo = "crew"; }
    }
    const officeJob=officeSel&&groupSel&&offices().length===1&&S.running?.find(r=>r.room===groupSel&&r.desk_group);
    if(officeJob){tab="desk";deskJob=officeJob.id;officeSel=null;}
    setOpen(true, { pin: true });
  });
  function goTab(k) {
    const same = tab === k && !role && !officeSel;
    tab = k; officeSel = null; role = null; openMsg = null; backTo = "";
    pinned = true; clearTimeout(closeTimer);
    if (same) return;
    render();
  }
  function openAsk() { // 再点一次回到原来那页
    if (tab === "ask" && !role && !officeSel) { goTab(backTo || "crew"); return; }
    const from = tab; goTab("ask"); backTo = from === "ask" ? "crew" : from;
  }
  document.addEventListener("keydown", e => { if (open && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openAsk(); } });
  function openJob(id) { // 从别的页点进某一单：Esc 回到来的地方
    backTo = tab === "desk" ? backTo : tab;
    tab = "desk"; role = officeSel = null; deskJob = id;
    pinned = true; clearTimeout(closeTimer);
    render();
  }
  // 标签按下就切，不等松手
  let tabAt = "";
  panel.addEventListener("pointerdown", e => {
    const b = e.button === 0 && e.target.closest("[data-tab]");
    tabAt = "";
    if (b) { goTab(b.dataset.tab); tabAt = b.dataset.tab; }
  });
  panel.addEventListener("pointerover", e => { const b = e.target.closest("[data-tab]"); if (b) warm(b.dataset.tab); });
  // 专注页「待验收」：直接到工作台里等验收的那一单
  document.addEventListener("desk-open", ev => {
    if (ev.detail) { if (open) { openJob(ev.detail); return; } }
    const j = jobs.find(x => x.state === "replied" && !x.review && !x.child);
    const from = open ? tab : "";
    tab = "desk"; role = officeSel = null; deskJob = j ? j.id : ""; backTo = from;
    if (open) render(); else setOpen(true, { pin: true });
  });
  panel.addEventListener("click", e => {
    if (e.target.closest("[data-openlead]")) { const a = A(S.lead); if (!a.sealed) fetch("/api/open", { method: "POST", body: JSON.stringify({ agent: a.id, how: a.open && a.open.app ? "app" : "cli" }) }); return; }
    const go = e.target.closest("[data-go]");
    if (go) { invoke("open_main", { page: go.dataset.go }); if (!T) { if (top === window) location.href = "/#" + go.dataset.go; else window.open("/#" + go.dataset.go, "_blank"); } return; }
    if (e.target.closest("[data-close]") || (e.target.closest(".ph") && !e.target.closest("button"))) { doneCard = null; role = null; officeSel = null; setOpen(false, { pin: false }); return; }
    if (e.target.closest("[data-ask]")) { openAsk(); return; }
    const tb = e.target.closest("[data-tab]");
    if (tb) { if (tabAt !== tb.dataset.tab) goTab(tb.dataset.tab); tabAt = ""; return; }
    const jb = e.target.closest("[data-job]");
    if (jb) { openJob(jb.dataset.job); return; }
    const rl = e.target.closest("[data-role]");
    const openRun=rl&&S.running.find(r=>r.agent===rl.dataset.role&&(!rl.dataset.run||r.id===rl.dataset.run)&&r.desk_group);
    if(openRun){openJob(openRun.id);return;}
    if (rl) { role = rl.dataset.role; selectedJob = rl.dataset.run || null; showSource = false; jobNote = jobSure = null;  jobView = null; jobLast = null; jobDraft = ""; refreshData(); render(); loadJob(); pinned = true; clearTimeout(closeTimer); return; }
    const room = e.target.closest("[data-office-tab]");
    if (room) { officeSel = room.dataset.officeTab; role = null; render(); return; }
    if (e.target.closest("[data-back]")) { role = null; officeSel = null; render(); return; }
    const or = e.target.closest("[data-openrole]");
    if (or) { fetch("/api/open", { method: "POST", body: JSON.stringify({ agent: role, how: or.dataset.openrole }) }); return; }
    const mr = e.target.closest("[data-moverole]");
    if (mr) { fetch("/api/move", { method: "POST", body: JSON.stringify({ agent: role, place: mr.dataset.moverole }) }); return; }
    const m = e.target.closest("[data-msg]");
    if (m) { openMsg = openMsg === m.dataset.msg ? null : m.dataset.msg; render(); }
    const v = e.target.closest("[data-view]");
    if (v) { view = v.dataset.view; S.settings.hud.view = view; render(); fetch("/api/settings", { method: "POST", body: JSON.stringify({ hud: { view } }) }); }
    pinned = true; clearTimeout(closeTimer); // 用户在看，就不自动收起
  });
  // Esc 一次退一层：先放下输入框，再关弹层，再回上一页，最后才收起
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || !open || e.defaultPrevented) return;
    const el = document.activeElement;
    if (el && panel.contains(el) && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) { el.blur(); return; }
    if (look(false)) return;
    if (isWorkbench() && ABDesk.back(panel.querySelector("#desk-root"))) return;
    if (role || officeSel) { role = officeSel = null; render(); return; }
    if (backTo) { const k = backTo; goTab(k); return; }
    setOpen(false, { pin: false });
  });
  // 只有用户点开（窗口真的拿到过焦点）以后再点别处，才收起；刚展开那一下的焦点抖动不算
  let openedAt = 0, hadFocus = false;
  window.addEventListener("focus", () => { hadFocus = true; });
  window.__hudBlur = () => {
    if(dropdown){closeDrop();return;}
    if (!open || !hadFocus || Date.now() - openedAt < 600) return;
    hadFocus = false; doneCard = null; openMsg = null; role = null; setOpen(false, { pin: false });
  };
  window.addEventListener("blur", () => window.__hudBlur());
  // 悬浮窗窗口比看得见的面板大一圈（透明边）：点在透明处也算“点了别的地方”，收起来（侧边时尤其明显）
  document.addEventListener("pointerdown", e => {
    if (open && !e.target.closest(".island, .dk-urgent") && Date.now() - openedAt > 300) { doneCard = null; openMsg = null; role = null; setOpen(false, { pin: false }); }
  });

  // 展开时点了别的应用 / 桌面：悬浮窗不是当前窗口，网页收不到这次点击，由应用壳按系统鼠标计数报过来（x、y 是窗口里的位置，窗口外是 null）
  window.__hudPress = (x, y) => {
    if(dropdown){
      if(x!=null&&(within(focusPeek.getBoundingClientRect(),x,y,1)||within(pop.getBoundingClientRect(),x,y,1)))return;
      // 同一次按下可能在窗口重排后从系统又到达一次。
      if(performance.now()-dropdown.opened>95)closeDrop();
      return;
    }
    if (!open || Date.now() - openedAt <= 300) return;
    if (x != null) { const el = document.elementFromPoint(x, y); if (el && el.closest(".island, .peek-wing, #ask, .dk-urgent")) return; } // 点在面板上：交给网页自己处理
    doneCard = null; openMsg = null; role = null; setOpen(false, { pin: false });
  };
  // 拖动胶囊：抓着哪里就跟着哪里走，能一直推到屏幕边。
  // 横着的胶囊顶到左右边还继续推，才变成竖条；上下边是胶囊自己快碰到了才贴上。贴上以后往回拉一小段就放开
  let drag = null, dragging = false, moved = { t: 0 };
  const PUSH = 28, SIDE = k => k === "left" || k === "right";
  row.addEventListener("pointerdown", e => {
    if (open || !T || !e.target.closest(".pill, .fg, [data-office]")) return;
    const r = island.getBoundingClientRect();
    drag = { x: e.screenX, y: e.screenY, px: e.screenX, py: e.screenY, gx: r.left + r.width / 2 - e.clientX, gy: r.top + r.height / 2 - e.clientY, w: r.width, shape: edge, lock: edge === "float" ? null : { edge, near: 1e9 } };
    row.setPointerCapture(e.pointerId);
  });
  function snapTo() {
    const a = area(), d = { left: drag.px - a.x, right: a.x + a.w - drag.px, top: drag.py - a.y, bottom: a.y + a.h - drag.py };
    const slack = { left: 0, right: 0, top: 40, bottom: Math.max(0, screen.height - a.h) }; // 指针滑进菜单栏、程序坞还算在这块屏幕
    const away = Object.keys(d).find(k => d[k] < -slack[k]); // 往另一块屏幕拖：先悬浮跟过去
    const cy = drag.py + drag.gy, cx = drag.px + drag.gx, high = cy - 17 < a.y + 10, low = cy + 17 > a.y + a.h - 10;
    const lock = drag.lock;
    if (lock) {
      const k = lock.edge;
      lock.near = Math.min(lock.near, d[k]);
      if (away) { drag.lock = null; drag.hold = SIDE(k) ? (k === "left" ? -1 : 1) : 0; }
      else if (SIDE(k) ? d[k] > lock.near + 48 : d[k] > lock.near + 26 && !(k === "top" ? high : low)) { drag.lock = null; drag.hold = SIDE(k) ? (k === "left" ? 1 : -1) : 0; }
      return;
    }
    if (away) return;
    const k = high ? "top" : low ? "bottom" : cx - drag.w / 2 < a.x - PUSH ? "left" : cx + drag.w / 2 > a.x + a.w + PUSH ? "right" : "";
    if (!k) return;
    drag.lock = { edge: k, near: d[k] };
    if (SIDE(k)) drag.gx = drag.gy = 0;
  }
  function dragStep() {
    snapTo();
    const key = drag.lock?.edge || "float", at = () => { drag.cx = drag.px + drag.gx; drag.cy = drag.py + drag.gy; };
    at();
    if (drag.shape !== key) {
      drag.shape = key;
      applyDock({ ...S.settings.hud, dock: key, float_y: drag.cy });
      document.body.classList.add("morph"); clearTimeout(drag.mt); drag.mt = setTimeout(() => document.body.classList.remove("morph"), 260);
      render();
    }
    const t = measure();
    if (dock === "top") drag.w = t.w;
    if (drag.hold) { drag.gx = drag.hold * (t.w / 2 - 30); drag.gy = 0; drag.hold = 0; at(); } // 从侧边拉出来：手还捏着靠边的那一头
    if (key === "float") document.body.dataset.edge = upward(drag.cy) ? "bottom" : "top";
    shift(t.w, t.h);
    const sz = winSize(t.w, t.h), a = area(), w = Math.ceil(sz.w), h = Math.ceil(sz.h);
    drag.off = Math.round(SIDE(key) ? drag.cy - (a.y + a.h / 2) : drag.cx - (a.x + a.w / 2));
    if (key === "float") invoke("hud_resize", { w, h, dock: "float", offset: 0, anchor: 40, cx: drag.cx, cy: drag.cy });
    else invoke("hud_resize", { w, h, dock: key, offset: drag.off, anchor: SIDE(key) ? sz.h : 0 });
    lens(120);
  }
  row.addEventListener("pointermove", e => {
    if (!drag) return;
    if (!drag.moved && Math.hypot(e.screenX - drag.x, e.screenY - drag.y) < 5) return;
    if (!drag.moved) { hidePeek(true); setThrough(false); } // 一开始拖就把专注按钮收起来，不然它跟着窗口变形压到胶囊上
    drag.px = e.screenX; drag.py = e.screenY; drag.cx = drag.px + drag.gx; drag.cy = drag.py + drag.gy;
    drag.moved = true; dragging = true; document.body.classList.add("dragging");
    if (!drag.raf) drag.raf = requestAnimationFrame(() => { if (drag) { drag.raf = 0; dragStep(); } });
  });
  function drop() {
    if (!drag) return;
    const d = drag;
    if (d.moved) dragStep();
    drag = null; dragging = false; cancelAnimationFrame(d.raf);
    document.body.classList.remove("dragging");
    if (!d.moved) return;
    row.dataset.justDragged = "1"; setTimeout(() => delete row.dataset.justDragged, 50);
    const key = d.shape, a = area(), x = dock === "top" ? holdX(d.cx, d.w) : d.cx;
    const patch = key === "float" ? { dock: key, float_x: Math.round(x), float_y: Math.round(d.cy) }
      : SIDE(key) ? { dock: key, offset_side: d.off } : { dock: key, offset_top: Math.round(x - (a.x + a.w / 2)) };
    moved = { t: Date.now(), patch };
    Object.assign(S.settings.hud, patch); lastBusy = Date.now();
    applyDock(S.settings.hud); lastWin = null; render();
    fetch("/api/settings", { method: "POST", body: JSON.stringify({ hud: patch }) });
  }
  row.addEventListener("pointerup", drop);
  row.addEventListener("pointercancel", drop);
  const upward = y => { const a = area(); return y >= a.y + a.h / 2; }; // 在屏幕下半边：往上展开
  function applyDock(h) {
    if(dropdown)closeDrop(true);
    // float 用宽条排版；在屏幕下半边时往上展开（像贴底部那样）
    const up = h.dock === "float" && upward(Number(h.float_y));
    edge = h.dock; dock = edge === "left" || edge === "right" ? edge : "top";
    document.body.dataset.dock = dock; document.body.dataset.edge = edge === "float" ? (up ? "bottom" : "top") : edge;
    panel.dataset.html = ""; pill.querySelector(".said")?.removeAttribute("data-html"); for (const x of pill.querySelectorAll(".rooms, .solos")) x._html = null;
    applyMaterial(h.material);
  }

  // 空闲计时：没人干活、也没人碰它。「干活」包括派出去的活，也包括你直接在用的 agent（从它的日志看出来在动）
  const busy = () => S && (S.running.length || S.agents.some(a => a.state === "working" || (a.observed_only && (a.in_use || a.foreground))) || ABStage.busy());
  window.__hudWake = force => { lastBusy = Date.now(); if (force) { lastWin = null; winBox = { w: 0, h: 0 }; layout(); } if (ball || idleHidden) { ball = false; idleHidden = false; document.body.classList.remove("ball"); lastWin = null; render(); } };
  island.addEventListener("pointerdown", () => window.__hudWake());
  setInterval(() => {
    if (!S) return;
    const h = S.settings.hud, idle = (Date.now() - lastBusy) / 60000;
    if (busy() || open || asking() || peekOn) { lastBusy = Date.now(); return; }
    const hideMin = Number(h.hide_min ?? 20), ballMin = Number(h.ball_min ?? 3);
    if (hideMin > 0 && idle >= hideMin && !idleHidden) { idleHidden = true; render(); invoke("hud_visible", { on: false }); }
    else if (!troupe() && !news().length && !idleHidden && ballMin > 0 && idle >= ballMin && !ball) { ball = true; document.body.classList.add("ball"); lastWin = null; render(); }
  }, 15000);
  // 报平安：应用 45 秒收不到就重新加载悬浮窗（第一次加载时服务没起来、网页进程崩了都会变成一块看不见的透明窗）
  // 老版本应用没有这条命令，失败不上报
  const beat = () => { if (S && T && T.core) T.core.invoke("hud_beat").catch(() => {}); };
  setInterval(beat, 10000);
  // 每次简报结束才换下一单，避免两单并行时永远只显示其中一单。
  setInterval(() => {
    if (!S || idleHidden || S.settings.hud.enabled === false) return;
    if (open || drag || dragging || peekOn || asking()) { changeAt = performance.now() + 8000; return; }
    if (performance.now() < changeAt) return;
    changeAt = performance.now() + 8000;
    if (S.running.length < 2 && S.agents.filter(a => a.state === "working").length < 2) return;
    rotation++;
    render();
  }, 250);

  const QUIET = 5 * 60 * 1000;
  const lastWork = {};
  let helloSeen = 0;
  // 有 agent 接入：它要是还没在哪个单间里，就临时请上台打个招呼
  let hello = null;
  function greet(agent) {
    hello = { agent, until: Date.now() + 9000 };
    S = withHello(S);
    const r = ((S.rooms || []).find(x => x.members.includes(agent)) || {}).id || "hello:" + agent;
    if (troupe()) ABStage.effect("hello", { room: r, id: agent });
  }
  function withHello(s) {
    if (!hello || !s.agents.some(a=>a.id===hello.agent) || hello.until < Date.now() || (s.rooms || []).some(r => r.members.includes(hello.agent))) return s;
    const name = ((s.agents.find(a => a.id === hello.agent)) || {}).name || hello.agent;
    return { ...s, rooms: [...(s.rooms || []), { id: "hello:" + hello.agent, lead: hello.agent, members: [hello.agent], jobs: [], label: name + " · 刚接入" }] };
  }
  function onState(s) {
    if (s && s.settings) I18N.sync(s.settings.lang);
    for (const a of s.agents) if (!STATE[a.state]) a.state = "off"; // 不认识的状态按没开处理，别让整页画不出来
    s = withHello(s);
    const prev = S;
    const oldJob = role && prev && runOf(role)?.id;
    S = s;
    if (oldJob && oldJob !== runOf(role)?.id) {
      jobView = jobSure = null;
      showSource = false;
      jobDraft = "";
    }
    const activeOffices = offices();
    if (officeSel && !activeOffices.some(o => o.id === officeSel)) officeSel = null;
    if (role && prev?.agents.find(a=>a.id===role)?.observed_only && !s.agents.some(a=>a.id===role)) role=null;
    const live = new Set(s.agents.filter(a => a.state === "working" && !runOf(a.id)).map(a => a.id));
    for (const id of directSince.keys()) if (!live.has(id)) directSince.delete(id);
    for (const id of live) if (!directSince.has(id)) directSince.set(id, Date.now() / 1000);
    if (!prev) beat();
    if (s.chat_rev !== chatRev) { chatRev = s.chat_rev; if (open && tab === "chat") loadChat(); }
    const h = s.settings.hud;
    if (Date.now() - moved.t < 3000) Object.assign(h, moved.patch); // 刚放下，等服务存好再听它的
    if (dragging) { /* 正拖着：形状和位置由手说了算 */ }
    else if (!prev || h.dock !== edge || (edge === "float" && (h.float_x !== (prev && prev.settings.hud.float_x) || h.float_y !== (prev && prev.settings.hud.float_y)))) { applyDock(h); lastWin = null; }
    view = h.view === "scene" ? "scene" : "avatar";
    if (Date.now() - materialAt > 4000) applyMaterial(h.material); // 刚在外观面板里选的，等服务存好再跟
    const arrived = s.agents.some(a => {
      const old = prev?.agents.find(x => x.id === a.id);
      return (a.in_use && !old?.in_use) || (a.foreground && !old?.foreground) || a.open_via?.some(k => !old?.open_via?.includes(k));
    });
    if (arrived) lastBusy = Date.now();
    if ((arrived || busy() || (s.rooms || []).some(r => r.live) || (s.join_ask || []).length) && (ball || idleHidden)) window.__hudWake(); // 有人干活 / 有新对话要问：小球和藏起来的都醒过来
    if ((s.join_ask || []).length > ((prev && prev.join_ask) || []).length) invoke("hud_front");
    invoke("hud_visible", { on: h.enabled !== false && !idleHidden });
    const ids = new Set(s.running.map(r => r.id));
    if (!known || known.size !== ids.size || [...ids].some(id => !known.has(id))) loadJobs();
    const fx = (t, d) => { if (troupe() && d.room) ABStage.effect(t, d); };
    const roomWith = id => ((s.rooms || []).find(r => r.lead === id && r.live) || (s.rooms || []).find(r => r.members.includes(id)) || {}).id;
    // 直接在用的 agent（不是派活）：安静了 5 分钟以上又开始干活，就弹出来
    const directNew = s.agents.filter(a => a.state === "working" && !s.running.some(r => r.agent === a.id) && Date.now() - (lastWork[a.id] || 0) > QUIET);
    s.agents.forEach(a => { if (a.state === "working") lastWork[a.id] = Date.now(); });
    // 有 agent 刚接入 agentbus（MCP 握手）
    const hi = s.hello && s.agents.some(a=>a.id===s.hello.agent&&!a.observed_only) && s.hello.t && s.hello.t > helloSeen && Date.now() / 1000 - s.hello.t < 30 ? s.hello : null;
    if (s.hello && s.hello.t) helloSeen = Math.max(helloSeen, s.hello.t);
    if (known) {
      const started = s.running.filter(r => !known.has(r.id));
      const finished = [...known].filter(id => !ids.has(id));
      started.forEach(r => fx("dispatch", { room: r.room, from: r.frm || s.lead, to: r.agent, text: r.task }));
      // 按这一单（run）找它自己的回复：同一位队员同时做好几单时不会拿别单的结果充数；回复还没到就先不出完成卡
      const replyOf = r => !r ? null : r.run ? s.recent.find(x => x.run === r.run) : s.recent.find(x => x.agent === r.agent); // 老记录没有 run：按队员
      finished.forEach(id => {
        const r = prev.running.find(x => x.id === id) || {}, rep = replyOf(r) || {};
        if (r.agent) fx("done", { room: r.room, from: r.agent, to: r.frm || s.lead, ok: rep.ok !== false });
      });
      const legacyFinished=finished.filter(id=>!prev.running.find(r=>r.id===id)?.desk_group);
      if (legacyFinished.length && h.notify_done) {
        doneCard = legacyFinished.map(id => replyOf(prev.running.find(r => r.id === id))).find(Boolean) || null;
      }
      directNew.forEach(a => fx("start", { room: roomWith(a.id), id: a.id }));
      if (hi && hi.agent) greet(hi.agent);
      known = ids;
      const pop = !open && s.desk?.mode!=="focus" && (started.some(r=>!r.desk_group) || (legacyFinished.length && h.notify_done) || (directNew.length && h.pop_direct !== false) || hi);
      if (pop && view === "scene") window.__hudWake(); // 小人样式不弹面板：小人自己上场就是提醒
      else if (pop && h.autopop && !h.focus) { tab = "crew"; backTo = ""; setOpen(true, { auto: true, pin: false }); return; } // 专注模式：有活也不自动展开
    } else if (hi) { known = ids; greet(hi.agent); if (view === "scene") window.__hudWake(); else if (h.autopop && !h.focus && s.desk?.mode!=="focus") { setOpen(true, { auto: true, pin: false }); return; } }
    known = ids;
    render();
  }

  function connect() {
    const es = new EventSource("/api/events?hud=1");
    es.onmessage = e => onState(JSON.parse(e.data));
    es.onerror = () => { if (!S) { pill.innerHTML = `<span class="txt">agentbus <span>正在连接本地服务…</span></span>`; layout(); } };
  }
  // WebKit 每秒重绘文字会一直保留图形工作区。秒数预排成一列，换秒只移动合成层。
  // 分钟、小时和实际经过时间仍用同一份时钟，睡眠唤醒和轮换任务后无需补帧。
  const secondsList = Array.from({ length: 60 }, (_, i) => String(i).padStart(2, "0")).join("\n");
  function pillClock(el, text) {
    const prefix = text.slice(0, -2), seconds = text.slice(-2);
    if (!el.lastElementChild) {
      el.innerHTML = '<span></span><span class="clock-seconds"><span hidden></span><span class="clock-strip" aria-hidden="true"></span></span>';
      el.lastElementChild.lastElementChild.dataset.rows = secondsList;
      el.setAttribute("role", "timer");
    }
    if (el.firstElementChild.textContent !== prefix) el.firstElementChild.textContent = prefix;
    const slot = el.lastElementChild;
    slot.firstElementChild.textContent = seconds;
    slot.lastElementChild.style.transform = "translate3d(0," + (-Number(seconds) * 100 / 60) + "%,0)";
    el.setAttribute("aria-label", text);
  }
  function tick() {
    const now = Date.now() / 1000;
    for (const e of (open ? panel : pill).querySelectorAll("[data-since]")) {
      const s = now - Number(e.dataset.since);
      const small = !open && dock !== "top" && s >= 3600;
      const text = small ? s < 60000 ? Math.floor(s / 60) + "分" : Math.floor(s / 3600) + "时" : clock(s);
      if (e.textContent === text) continue;
      if (!open && !small && /:\d\d$/.test(text)) pillClock(e, text);
      else {
        e.removeAttribute("role"); e.removeAttribute("aria-label");
        e.textContent = text;
      }
    }
  }
  window.__stageTick = () => { if (troupe() && !open) layout(); }; // 小人上场 / 退场后窗口跟着变大变小
  setInterval(() => { if (S && !idleHidden && (open || S.running.length || directSince.size)) tick(); }, 1000);
  // 环绕的点：4.2 秒一圈，同时轻轻亮暗。交给系统逐帧转（60 帧），网页这边不用一格一格推，实测几乎不加占用。
  // 起点都对齐到同一时刻：所有人的点始终在同一个角度，界面重画后也从原来的位置接着转。
  const ORB_MS = 4200;
  const still = matchMedia("(prefers-reduced-motion: reduce)"), orbs = new WeakMap();
  const TURN = [{ transform: "rotate(0deg)" }, { transform: "rotate(360deg)" }], GLOW = [{ opacity: 1 }, { opacity: .62 }, { opacity: 1 }];
  const loop = (x, keys, duration, easing = "linear") => x.animate(keys, { duration, easing, iterations: Infinity });
  // 点一旦被藏起来（展开面板时胶囊整个收走）或搬了位置（头像重新排队），系统会丢掉它的逐帧转动，却仍当作在转，
  // 之后只剩每秒 8 格。所以藏起、搬动时当场撤掉，重新露面再交给系统；角度按统一时刻算，接着原来的位置走
  function dropOrb(x) {
    const m = orbs.get(x);
    if (!m) return;
    m.turn.cancel(); m.glow.cancel();
    m.turn.effect = m.glow.effect = null;
    orbs.delete(x);
  }
  const orbSeen = new ResizeObserver(list => { for (const e of list) if (!e.contentRect.width) dropOrb(e.target); spinOrbs(); });
  function spinOrbs() {
    // 歇下来的人：界面沿用同一个点，只是变灰，得把转动停掉，顺势滑回原位停住
    for (const x of document.querySelectorAll(".sess:not(.live) > .orb")) {
      const m = orbs.get(x);
      orbSeen.unobserve(x);
      if (!m) continue;
      const at = (m.turn.currentTime || 0) % ORB_MS / ORB_MS;
      dropOrb(x);
      if (!still.matches) x.animate([{ transform: `rotate(${at * 360}deg)` }, { transform: "rotate(360deg)" }], { duration: 300 + 700 * (1 - at), easing: "cubic-bezier(.2,.6,.3,1)" });
    }
    for (const x of document.querySelectorAll(".sess.live > .orb")) {
      let m = orbs.get(x);
      if (!m) orbSeen.observe(x);
      if (!m && !x.getClientRects().length) continue; // 还藏着，等露面再转
      if (!m) { orbs.set(x, m = { turn: loop(x, TURN, ORB_MS), glow: loop(x, GLOW, 2400, "ease-in-out") }); m.turn.startTime = m.glow.startTime = 0; }
      const calm = still.matches, steady = calm || !!x.querySelector("[data-ocx]"); // 系统开了“减少动态效果”就停在右下角；有报错时不变暗
      if (m.calm !== calm) { m.calm = calm; if (calm) { m.turn.pause(); m.turn.currentTime = ORB_MS / 8; } else { m.turn.play(); m.turn.startTime = 0; } }
      if (m.steady !== steady) { m.steady = steady; if (steady) { m.glow.pause(); m.glow.currentTime = 0; } else { m.glow.play(); m.glow.startTime = 0; } }
    }
  }
  still.addEventListener("change", spinOrbs);
  setTimeout(() => ABWave.warm(), 4000);
  new MutationObserver(list => {
    let changed = false;
    for (const r of list) {
      if (r.type === "attributes") changed = true;
      for (const n of r.removedNodes) if (n.nodeType === 1) {
        for (const x of n.matches(".orb") ? [n] : n.querySelectorAll(".orb")) {
          orbSeen.unobserve(x);
          dropOrb(x);
          changed = true;
        }
      }
      for (const n of r.addedNodes) if (n.nodeType === 1) changed = true;
    }
    if (changed) spinOrbs();
  }).observe(island, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-ocx"] }); // 刚画出来的当场摆到位，不从起点闪一下
  connect();
})();
