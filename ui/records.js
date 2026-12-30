// 主窗口专用：记录（全部历史的时间线、明细、单条底细）、消耗的明细矩阵、专注的多天历史。悬浮窗不加载这个文件。
(() => {
  "use strict";
  const { esc: e, paint, icon, avatar } = AB, EN = AB.lang === "en";
  const HUES = ["#6ea8ff", "#f5a45d", "#5fd6a0", "#b99bfa", "#f28aa0", "#e7cf62", "#63cfdc"], REST = "#8d8c97";
  const two = n => String(n).padStart(2, "0");
  const midnight = t => { const d = new Date(t * 1000); return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() / 1000; };
  const shift = (t, n) => { const d = new Date(t * 1000); d.setDate(d.getDate() + n); return d.getTime() / 1000; };
  const md = t => { const d = new Date(t * 1000); return d.getMonth() + 1 + "/" + d.getDate(); };
  const hm = t => { const d = new Date(t * 1000); return two(d.getHours()) + ":" + two(d.getMinutes()); };
  const week = t => "周" + "日一二三四五六"[new Date(t * 1000).getDay()];
  const now = () => Date.now() / 1000;
  const sum = (l, f) => l.reduce((n, r) => n + (f(r) || 0), 0);
  const tok = n => EN ? (n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? Math.round(n / 1e3) + "K" : String(n)) : n >= 1e8 ? (n / 1e8).toFixed(2) + " 亿" : n >= 1e4 ? Math.round(n / 1e4) + " 万" : String(n);
  const span = s => { const m = Math.round(s / 60), h = Math.floor(m / 60); if (EN) return h ? `${h} h${m % 60 ? ` ${m % 60} min` : ""}` : s >= 60 ? m + " min" : Math.round(s) + " s"; return h ? `${h} 小时${m % 60 ? ` ${m % 60} 分` : ""}` : s >= 60 ? m + " 分" : Math.round(s) + " 秒"; };
  const store = (k, v) => { try { if (v === undefined) return JSON.parse(localStorage.getItem(k)); localStorage.setItem(k, JSON.stringify(v)); } catch { return null; } };
  const get = async path => { const r = await fetch("/api/desk/" + path), j = await r.json().catch(() => ({})); if (!r.ok) throw Error(j.error || "没读到"); return j; };
  // 回复里的 Markdown 只认最常见的几种，其余照原文
  const rich = t => e(t).split("\n").map(l => {
    l = l.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/\[([^\]]+)\]\((?:&lt;)?([^)]*?)(?:&gt;)?\)/g, '<span class="lg-ref" title="$2">$1</span>');
    const h = /^#{1,4}\s+(.*)/.exec(l), li = /^\s*[-*]\s+(.*)/.exec(l);
    return h ? `<h5>${h[1]}</h5>` : li ? `<p class="li">${li[1]}</p>` : l.trim() ? `<p>${l}</p>` : "";
  }).join("");
  const STATE = {
    run: ["在跑", "run"], queue: ["排队", "wait"], pause: ["已暂停", "wait"], fail: ["没做成", "bad"], fix: ["需修改", "bad"],
    review: ["待验收", "todo"], pass: ["已验收", "ok"], done: ["完成", ""]
  };
  const stateOf = r => {
    const j = r.j;
    if (j && !j.end) return ["queued", "staged"].includes(j.state) ? "queue" : j.state === "paused" ? "pause" : "run";
    if (j?.review === "accepted") return "pass";
    if (j?.review === "changes") return "fix";
    if (!r.ok) return "fail";
    return j?.state === "replied" && !j.review && !j.child ? "review" : "done";
  };
  const cost = r => r.cny ? "¥" + (r.cny < .01 ? "<0.01" : r.cny.toFixed(2)) : r.wk ? (EN ? r.wk + "% wk" : "周 " + r.wk + "%") : "";
  const RANGES = [["1", "天"], ["7", "7 天"], ["30", "30 天"], ["0", "全部"]];
  const COLS = [["t", "时间"], ["n", "任务"], ["a", "队员"], ["g", "岗位"], ["b", "批次"], ["s", "用时"], ["c", "花费"], ["k", "Token"], ["st", "结果"]];
  const VAL = { t: r => r.t, n: r => r.n, a: r => r.a, g: r => r.g, b: r => r.b || r.p, s: r => r.s, c: r => r.cny * 1000 + r.wk, k: r => r.ti + r.tc + r.to, st: r => Object.keys(STATE).indexOf(r.st) };
  const FILT = [["p", "项目"], ["b", "批次"], ["a", "队员"], ["g", "岗位"], ["st", "结果"]];

  class Log {
    constructor(root, S, id) {
      Object.assign(this, { root, S, id: id || "", more: 100, q: "", sort: "t", dir: -1, at: midnight(now()) });
      const p = store("ab-log-v1") || {};
      this.range = RANGES.some(x => x[0] === p.range) ? p.range : "1";
      this.f = {};
      root.className = "lg";
      root.innerHTML = `<div class="lg-main"><div class="lg-top"></div><div class="lg-sum"></div><div class="lg-time card"></div>
        <div class="lg-bar"><label class="lg-q">${icon("search")}<input type="search" placeholder="搜任务、批次、模型" aria-label="搜索记录"></label><div class="lg-f"></div><button type="button" class="btn sm ghost" data-lg="copy" title="复制成表格，可以直接粘进 Excel 或飞书">${icon("copy")}复制表格</button></div>
        <div class="lg-table card" role="table"></div></div><aside class="lg-side" hidden></aside>`;
      [this.top, this.sums, this.time, this.bar, this.table] = root.firstElementChild.children;
      this.side = root.lastElementChild;
      root.addEventListener("click", ev => { const b = ev.target.closest("[data-lg]"); if (b) { ev.preventDefault(); this.act(b.dataset.lg, b.dataset.v, b); } });
      root.addEventListener("change", ev => { const s = ev.target.closest("[data-f]"); if (s) { this.set(s.dataset.f, s.value); } });
      root.addEventListener("input", ev => { if (ev.target.type === "search") { clearTimeout(this.qt); this.qt = setTimeout(() => { this.q = ev.target.value.trim().toLowerCase(); this.more = 100; this.draw(); }, 160); } });
      this.time.addEventListener("pointerover", ev => this.hover(ev.target.closest("[data-tip]")));
      this.time.addEventListener("pointerleave", () => this.hover(null));
      root.addEventListener("keydown", ev => {
        if (ev.key === "Escape" && this.id) { ev.preventDefault(); this.open(""); }
        const step = { ArrowDown: 1, ArrowUp: -1 }[ev.key], row = ev.target.closest(".lg-row");
        if (step && row) { ev.preventDefault(); const l = [...this.table.querySelectorAll(".lg-row")], n = l[l.indexOf(row) + step]; if (n) { n.focus(); if (this.id) this.open(n.dataset.v); } }
      });
      new ResizeObserver(() => root.classList.toggle("tight", root.clientWidth < 980)).observe(root);
      this.timer = setInterval(() => { if (!root.isConnected) return clearInterval(this.timer); if (root.getClientRects().length && document.visibilityState !== "hidden") this.load(); }, 5000);
      this.load(true);
    }
    sync(S) { this.S = S; const n = S.running?.length || 0; if (n !== this.n) { this.n = n; this.load(); } }
    async load(first) {
      if (this.busy) return;
      this.busy = true;
      try {
        // 在跑和验收状态每 5 秒看一次；账本大，只在有单开始、结束或满一分钟时重读
        const ov = await get("overview"), sig = ov.jobs.map(j => j.id + (j.end ? 1 : 0)).join();
        if (!this.book || sig !== this.sig || now() - this.bookAt > 60) { this.book = (await get("spend")).rows; this.bookAt = now(); this.sig = sig; }
        const by = new Map(ov.jobs.map(j => [j.id, j])), seen = new Set();
        const rows = this.book.map(r => { const j = by.get(r.id); seen.add(r.id); return { ...r, n: j?.task || r.n, j, m: r.m || j?.model || "" }; });
        for (const j of ov.jobs) if (!seen.has(j.id) && (!j.end || j.state === "failed")) rows.push({ id: j.id, t: j.start || j.touched, s: Math.max(0, Math.round((j.end || now()) - (j.start || j.touched))), p: j.project || "无项目", b: j.batch || "", a: j.agent, g: j.tag || "", n: j.task || "未写任务", m: j.model || "", cny: 0, wk: 0, cr: 0, ti: 0, tc: 0, to: 0, k: 0, ok: j.state !== "failed", d: true, j });
        for (const r of rows) r.st = stateOf(r);
        rows.sort((a, b) => a.t - b.t);
        this.rows = rows; this.err = "";
        if (first && this.id) { const r = rows.find(x => x.id === this.id); if (r) this.at = midnight(r.t); }
        else if (first && this.range === "1" && !rows.some(r => r.t + r.s >= this.at) && rows.length) this.at = midnight(rows[rows.length - 1].t); // 今天还没派活：先看最近有活的那天
      } catch (x) { this.err = x.message; }
      this.busy = false;
      this.draw();
      if (first && this.id) this.detail();
    }
    name(k, v) { return !v ? { p: "无项目", b: "没分批次", a: "未知队员", g: "没写岗位" }[k] : k === "a" ? this.S.agents.find(a => a.id === v)?.name || v : k === "st" ? STATE[v][0] : v; }
    person(id) { return this.S.agents.find(a => a.id === id) || { id, name: id, color: "#928cba", state: "off" }; }
    bounds() {
      const n = +this.range, today = midnight(now());
      if (n === 1) return [this.at, shift(this.at, 1)];
      if (n) return [shift(today, 1 - n), shift(today, 1)];
      return [midnight(this.rows[0]?.t || now()), shift(today, 1)];
    }
    set(k, v) { if (v) this.f[k] = v; else delete this.f[k]; if (k === "p") delete this.f.b; this.more = 100; this.draw(); }
    act(a, v, b) {
      if (a === "range") { this.range = v; this.more = 100; store("ab-log-v1", { range: v }); if (v === "1") this.at = Math.min(this.at, midnight(now())); this.draw(); }
      if (a === "day") { this.range = "1"; this.at = +v; if (b.dataset.a) this.f.a = b.dataset.a; this.draw(); }
      if (a === "step") { this.at = shift(this.at, +v); this.draw(); }
      if (a === "today") { this.at = midnight(now()); this.draw(); }
      if (a === "sort") { if (this.sort === v) this.dir = -this.dir; else { this.sort = v; this.dir = ["n", "a", "g", "b", "st"].includes(v) ? 1 : -1; } this.draw(); }
      if (a === "open") this.open(this.id === v && !b.closest(".lg-side") ? "" : v);
      if (a === "close") this.open("");
      if (a === "f") this.set(b.dataset.k, this.f[b.dataset.k] === v ? "" : v);
      if (a === "clear") { this.f = {}; this.q = ""; this.bar.querySelector("input").value = ""; this.draw(); }
      if (a === "more") { this.more += 200; this.draw(); }
      if (a === "copy") this.copy(b);
    }
    async copy(b) {
      const head = ["开始", "任务", "队员", "岗位", "项目", "批次", "用时（秒）", "DeepSeek（元）", "GPT 周额度（%）", "新输入", "缓存", "输出", "模型", "结果"];
      const lines = this.shown.map(r => [`${new Date(r.t * 1000).getFullYear()}/${md(r.t)} ${hm(r.t)}`, r.n, this.name("a", r.a), r.g, r.p, r.b, r.s, r.cny || "", r.wk || "", r.ti, r.tc, r.to, r.m, STATE[r.st][0]].map(x => String(x).replace(/[\t\n]/g, " ")).join("\t"));
      try { await navigator.clipboard.writeText([head.join("\t"), ...lines].join("\n")); b.lastChild.textContent = `已复制 ${lines.length} 行`; } catch { b.lastChild.textContent = "没复制成"; }
      setTimeout(() => { if (b.isConnected) b.lastChild.textContent = "复制表格"; }, 1800);
    }
    open(id) {
      this.id = id;
      history.replaceState(null, "", id ? "#log/" + encodeURIComponent(id) : "#log");
      this.mark(); this.detail();
    }
    mark() { for (const x of this.root.querySelectorAll(".lg-row,.lg-seg")) x.classList.toggle("on", x.dataset.v === this.id); }
    draw() {
      if (!this.rows) { paint(this.table, `<div class="empty">${this.err ? e(this.err) : "正在读账本"}</div>`); return; }
      const [from, to] = this.bounds(), one = this.range === "1", today = midnight(now());
      const inside = this.rows.filter(r => r.t < to && r.t + r.s >= from && (one || r.t >= from));
      const fit = (r, skip) => FILT.every(([k]) => k === skip || !this.f[k] || r[k] === this.f[k]);
      const words = this.q.split(/\s+/).filter(Boolean), hit = r => words.every(w => `${r.n} ${r.p} ${r.b} ${r.g} ${r.m} ${this.name("a", r.a)}`.toLowerCase().includes(w));
      const list = inside.filter(r => fit(r) && hit(r));
      const roles = new Map(); for (const r of inside) roles.set(r.g, (roles.get(r.g) || 0) + 1);
      const rank = [...roles].sort((a, b) => b[1] - a[1]).map(x => x[0]).filter(Boolean);
      if (this.ranked !== this.rows) { // 一个岗位在哪段时间里都是同一个颜色：按全部账本排座次，撞色才顺延
        this.ranked = this.rows; const all = new Map(); for (const r of this.rows) all.set(r.g, (all.get(r.g) || 0) + 1);
        this.order = [...all].sort((x, y) => y[1] - x[1]).map(x => x[0]).filter(Boolean);
      }
      const dye = new Map(), used = new Set();
      for (const g of this.order.filter(g => rank.slice(0, HUES.length).includes(g))) {
        let i = this.order.indexOf(g) % HUES.length; while (used.has(i)) i = (i + 1) % HUES.length;
        used.add(i); dye.set(g, HUES[i]);
      }
      const hue = g => dye.get(g) || REST;

      paint(this.top, `<h1>记录</h1><div class="seg">${RANGES.map(([k, t]) => `<button type="button" data-lg="range" data-v="${k}" class="${k === this.range ? "on" : ""}" aria-pressed="${k === this.range}">${t}</button>`).join("")}</div>
        ${one ? `<div class="lg-day"><button type="button" class="ib" data-lg="step" data-v="-1" aria-label="前一天">${icon("chev")}</button><b>${this.at === today ? "今天" : md(this.at)} <small>${week(this.at)}</small></b><button type="button" class="ib" data-lg="step" data-v="1" aria-label="后一天" ${this.at >= today ? "disabled" : ""}>${icon("chev")}</button>${this.at < today ? '<button type="button" class="btn sm ghost" data-lg="today">回到今天</button>' : ""}</div>` : ""}
        <a class="btn primary sm" href="#desk/new">${icon("plus")}派活</a>`);

      const ev = list.flatMap(r => [[Math.max(r.t, from), 1], [Math.min(r.t + r.s, to), -1]]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
      let c = 0, peak = 0; for (const [, d] of ev) { c += d; peak = Math.max(peak, c); }
      const cny = sum(list, r => r.cny), wk = sum(list, r => r.wk), bad = list.filter(r => ["fail", "fix"].includes(r.st)).length, todo = list.filter(r => r.st === "review").length, run = list.filter(r => r.st === "run").length;
      const cell = (v, t, act = "") => `<${act ? `button type="button" data-lg="f" data-k="st" data-v="${act}" class="${this.f.st === act ? "on" : ""}"` : "div"}><b data-notr>${v}</b><small>${t}</small></${act ? "button" : "div"}>`;
      paint(this.sums, cell(list.length, "单") + (run ? cell(run, "在跑", "run") : "") + cell(todo, "待验收", "review") + cell(bad, "没做成或需修改", "fail") + cell(span(sum(list, r => r.s)), "用时相加") + cell(peak, "最多同时跑") + cell(cny ? "¥" + cny.toFixed(2) : "—", "DeepSeek") + cell(wk ? (wk >= 100 ? Math.round(wk) : +wk.toFixed(1)) + "%" : "—", "GPT 周额度"));

      paint(this.time, one ? this.dayline(list, from, to, hue, rank) : this.grid(list, from, to));
      paint(this.bar.querySelector(".lg-f"), FILT.map(([k, t]) => {
        const n = new Map(); for (const r of inside) if (fit(r, k) && hit(r) && (r[k] || k !== "g")) n.set(r[k], (n.get(r[k]) || 0) + 1);
        if (this.f[k] && !n.has(this.f[k])) n.set(this.f[k], 0);
        return `<select data-f="${k}" aria-label="${t}" class="${this.f[k] ? "on" : ""}"><option value="">${t}</option>${[...n].sort((a, b) => b[1] - a[1]).map(([v, x]) => `<option value="${e(v)}" ${this.f[k] === v ? "selected" : ""}>${e(this.name(k, v))}（${x}）</option>`).join("")}</select>`;
      }).join("") + (Object.keys(this.f).length || this.q ? '<button type="button" class="btn sm ghost" data-lg="clear">清掉筛选</button>' : ""));

      const f = VAL[this.sort], rows = this.shown = list.slice().sort((a, b) => { const x = f(a), y = f(b); return (typeof x === "string" ? x.localeCompare(y, "zh") : x - y) * this.dir || b.t - a.t; });
      let day = "";
      paint(this.table, `<div class="lg-h" role="row">${COLS.map(([k, t]) => `<button type="button" data-lg="sort" data-v="${k}" class="c-${k} ${this.sort === k ? "on" : ""}" aria-sort="${this.sort === k ? this.dir > 0 ? "ascending" : "descending" : "none"}">${t}${this.sort === k ? `<i>${this.dir > 0 ? "↑" : "↓"}</i>` : ""}</button>`).join("")}</div>
        ${rows.slice(0, this.more).map(r => {
          const h = !one && this.sort === "t" && md(r.t) !== day ? `<div class="lg-d">${midnight(r.t) === today ? "今天" : md(r.t)} ${week(r.t)}</div>` : ""; day = md(r.t);
          const [t, k] = STATE[r.st], who = this.person(r.a);
          return h + `<button type="button" class="lg-row ${r.id === this.id ? "on" : ""}" role="row" data-lg="open" data-v="${e(r.id)}" data-key="${e(r.id)}">
            <span class="c-t" data-notr>${!one && this.sort !== "t" ? md(r.t) + " " : ""}${hm(r.t)}</span><span class="c-n" data-notr>${e(r.n)}</span><span class="c-a">${avatar(who, 20)}<u data-notr>${e(who.name)}</u></span>
            <span class="c-g">${r.g ? `<i style="background:${hue(r.g)}"></i><u data-notr>${e(r.g)}</u>` : ""}</span><span class="c-b" data-notr title="${e(r.p + (r.b ? " · " + r.b : ""))}">${e(r.b || r.p)}</span>
            <span class="c-s">${span(r.s)}</span><span class="c-c" data-notr>${cost(r) || "—"}</span><span class="c-k">${VAL.k(r) ? tok(VAL.k(r)) : "—"}</span><span class="c-st ${k}">${t}</span></button>`;
        }).join("") || `<div class="empty">${inside.length ? "没有符合筛选的单" : "这段时间没有派活"}</div>`}
        ${rows.length > this.more ? `<button type="button" class="lg-more" data-lg="more">还有 ${rows.length - this.more} 单</button>` : ""}`);
      this.mark();
    }
    // 一天：一人一行，并行的单往下叠
    dayline(list, from, to, hue, rank) {
      if (!list.length) return `<div class="empty">${this.f.a || this.q ? "没有符合筛选的单" : "这一天没有派活"}</div>`;
      const live = from === midnight(now()), end0 = Math.max(...list.map(r => Math.min(to, r.t + r.s)));
      let a = from + Math.floor((Math.max(from, Math.min(...list.map(r => r.t))) - from) / 3600) * 3600, b = Math.min(to, from + Math.ceil(((live ? now() : end0) - from) / 3600) * 3600);
      if (b - a < 6 * 3600) { b = Math.min(to, a + 6 * 3600); a = Math.max(from, b - 6 * 3600); }
      const W = b - a, x = t => (Math.max(a, Math.min(b, t)) - a) / W * 100, hours = Math.round(W / 3600), step = hours > 16 ? 3 : hours > 9 ? 2 : 1;
      const ticks = []; for (let t = a; t <= b; t += step * 3600) ticks.push(t);
      const who = new Map(); for (const r of list) (who.get(r.a) || who.set(r.a, []).get(r.a)).push(r);
      const rows = [...who].sort((p, q) => q[1].length - p[1].length);
      const used = rank.filter(g => list.some(r => r.g === g)).slice(0, 7);
      return `<div class="lg-axis"><span></span><div>${ticks.map((t, i) => `<i style="left:${x(t)}%" class="${i ? t >= b ? "end" : "" : "start"}">${two(Math.round((t - from) / 3600) % 24)}:00</i>`).join("")}</div></div>
        <div class="lg-lanes">${rows.map(([id, l]) => {
          const lanes = [], p = this.person(id);
          const bars = l.sort((m, n) => m.t - n.t).map(r => {
            let k = lanes.findIndex(t => t <= r.t); if (k < 0) k = lanes.push(0) - 1; lanes[k] = Math.max(r.t + r.s, r.t + W * .004);
            return { r, k };
          });
          return `<div class="lg-line" data-key="${e(id)}"><button type="button" class="lg-who ${this.f.a === id ? "on" : ""}" data-lg="f" data-k="a" data-v="${e(id)}" title="只看 ${e(p.name)}">${avatar(p, 22)}<b data-notr>${e(p.name)}</b><small>${l.length}</small></button>
            <div class="lg-track" style="--k:${lanes.length};--g:${step * 3600 / W * 100}%">${bars.map(({ r, k }) => `<button type="button" tabindex="-1" class="lg-seg ${["fail", "fix"].includes(r.st) ? "bad" : r.st === "run" ? "run" : ""} ${r.id === this.id ? "on" : ""}" data-key="${e(r.id)}" data-lg="open" data-v="${e(r.id)}" data-tip="${e(`${hm(r.t)}–${r.st === "run" ? "现在" : hm(r.t + r.s)} · ${p.name} · ${r.n} · ${span(r.s)}${cost(r) ? " · " + cost(r) : ""} · ${STATE[r.st][0]}`)}" style="left:${x(r.t).toFixed(3)}%;width:${Math.max(.3, x(r.t + r.s) - x(r.t)).toFixed(3)}%;--i:${k};--c:${hue(r.g)}"></button>`).join("")}${live ? `<u class="lg-now" style="left:${x(now())}%"></u>` : ""}</div></div>`;
        }).join("")}</div>
        <div class="lg-foot"><span class="lg-tip"></span><span class="lg-key">${used.map(g => `<button type="button" data-lg="f" data-k="g" data-v="${e(g)}" class="${this.f.g === g ? "on" : ""}"><i style="background:${hue(g)}"></i><span data-notr>${e(g)}</span></button>`).join("")}</span></div>`;
    }
    // 多天：一人一行、一天一格，深浅是干活时长
    grid(list, from, to) {
      if (!list.length) return `<div class="empty">这段时间没有派活</div>`;
      const days = []; for (let t = from; t < to; t = shift(t, 1)) days.push(t);
      const at = t => Math.round((midnight(t) - from) / 86400), who = new Map();
      for (const r of list) { const l = who.get(r.a) || who.set(r.a, days.map(() => [0, 0, 0])).get(r.a), c = l[at(r.t)]; if (c) { c[0]++; c[1] += r.s; if (["fail", "fix"].includes(r.st)) c[2]++; } }
      const top = Math.max(...[...who.values()].flat().map(c => c[1])) || 1, every = Math.ceil(days.length / 15);
      return `<div class="lg-axis days"><span></span><div style="--n:${days.length}">${days.map((t, i) => `<i>${(days.length - 1 - i) % every ? "" : days.length <= 7 ? `${md(t)} ${week(t)}` : md(t)}</i>`).join("")}</div></div>
        <div class="lg-lanes">${[...who].sort((p, q) => sum(q[1], c => c[1]) - sum(p[1], c => c[1])).map(([id, l]) => { const p = this.person(id);
          return `<div class="lg-line" data-key="${e(id)}"><button type="button" class="lg-who ${this.f.a === id ? "on" : ""}" data-lg="f" data-k="a" data-v="${e(id)}">${avatar(p, 22)}<b data-notr>${e(p.name)}</b><small>${sum(l, c => c[0])}</small></button>
            <div class="lg-cells ${days.length > 45 ? "thin" : ""}" style="--n:${days.length}">${l.map((c, i) => c[0] ? `<button type="button" data-lg="day" data-v="${days[i]}" data-a="${e(id)}" style="--v:${(.16 + .84 * Math.sqrt(c[1] / top)).toFixed(2)}" data-tip="${e(`${md(days[i])} ${week(days[i])} · ${p.name} · ${c[0]} 单 · ${span(c[1])}${c[2] ? ` · ${c[2]} 单没做成` : ""}`)}">${days.length <= 7 ? c[0] : ""}</button>` : "<span></span>").join("")}</div></div>`; }).join("")}</div>
        <div class="lg-foot"><span class="lg-tip">越亮干得越久，点一格看那天</span></div>`;
    }
    hover(b) { const t = this.time.querySelector(".lg-tip"); if (!t) return; t._d ??= t.textContent; t.textContent = b ? b.dataset.tip : t._d; }

    async detail() {
      const side = this.side, r = this.rows?.find(x => x.id === this.id), id = this.id;
      this.root.classList.toggle("split", !!r); side.hidden = !r;
      if (!r) return;
      this.full ??= new Map();
      const show = d => {
        const p = this.person(r.a), all = r.ti + r.tc + r.to, [t, k] = STATE[r.st], who = d && (this.S.agents.find(a => a.id === d.frm)?.name || (this.S.names || {})[d.frm] || d.frm);
        const line = (a, b, raw) => b ? `<dt>${a}</dt><dd ${raw ? "" : "data-notr"}>${b}</dd>` : "";
        const jump = x => { const o = this.rows.find(y => y.id === x); return o ? `<button type="button" data-lg="open" data-v="${e(x)}" class="${x === id ? "on" : ""}" title="${e(o.n)}"><small>${md(o.t)} ${hm(o.t)}</small><span data-notr>${e(o.n)}</span></button>` : ""; };
        paint(side, `<header><div>${avatar(p, 34)}<div><h2 data-notr>${e(r.n)}</h2><p><span data-notr>${e(p.name)}</span> · <em class="${k}">${t}</em></p></div></div><button type="button" class="ib" data-lg="close" aria-label="关闭">${icon("close")}</button></header>
          <div class="lg-body">${r.d ? `<a class="btn sm" href="#desk/${encodeURIComponent(id)}">${icon("quests")}${r.j && !r.j.end ? "看现场、说话" : "看完整过程、验收"}</a>` : ""}
          <dl>${line("时间", `${md(r.t)} ${week(r.t)} ${hm(r.t)}–${r.st === "run" ? "现在" : hm(r.t + r.s)}，${span(r.s)}`, 1)}${line("项目", e(r.p + (r.b ? " · " + r.b : "")))}${line("岗位", e(r.g))}${line("模型", e(r.m))}${line("谁派的", who && e(who))}
            ${line("花费", r.st === "run" ? "" : r.k === 0 ? "没记到" : r.k === 3 ? "" : (cost(r) || "几乎没花") + (r.cr >= .01 ? ` · 付费 credits ${r.cr}` : "") + (r.k === 2 ? "，几单同时跑，按用量分摊" : ""), 1)}</dl>
          ${all ? `<section><h4>Token <span>${tok(all)}</span></h4><div class="lg-tk">${[[r.ti, "#f5a45d"], [r.tc, "#6ea8ff"], [r.to, "#5fd6a0"]].map(([n, c]) => `<i style="flex:${n / all};background:${c}"></i>`).join("")}</div><p class="lg-tl"><span><i style="background:#f5a45d"></i>新输入 ${tok(r.ti)}</span><span><i style="background:#6ea8ff"></i>缓存 ${tok(r.tc)}</span><span><i style="background:#5fd6a0"></i>输出 ${tok(r.to)}</span></p></section>` : ""}
          ${!d ? '<div class="empty small">正在读底细</div>' : d.error ? "" : `
          ${d.task ? `<section><h4>交代</h4><div class="lg-text" data-notr>${rich(d.task)}</div></section>` : ""}
          ${d.reply ? `<section><h4>最后回复</h4><div class="lg-text" data-notr>${rich(d.reply)}</div></section>` : ""}
          ${d.turns > 1 ? `<section><h4>同一会话 <span>第 ${d.turn} 单，共 ${d.turns} 单</span></h4>${d.why ? `<p class="lg-why">${e(d.why)}</p>` : ""}<div class="lg-chain">${d.chain.map(jump).join("")}</div></section>` : ""}
          ${d.overlap.length ? `<section><h4>同时在跑</h4><div class="lg-chain">${d.overlap.slice(0, 8).map(jump).join("")}</div></section>` : ""}`}</div>`);
      };
      const key = id + r.st;
      show(this.full.get(key));
      if (this.full.has(key) || !this.book.some(x => x.id === id)) return this.full.has(key) || show({ error: 1 });
      try { this.full.set(key, await get("record?id=" + encodeURIComponent(id))); } catch { this.full.set(key, { error: 1 }); }
      if (this.id === id) show(this.full.get(key));
    }
  }

  // 消耗页下半部：当前维度 × 时间格 的明细矩阵，跟着上面的指标、筛选走
  function matrix(panel, box, M, slots, rows) {
    const dim = panel.dim === "n" ? "p" : panel.dim, by = new Map();
    let at = 0;
    for (const r of rows) { while (r.t >= slots[at].b) at++; const l = by.get(r[dim]) || by.set(r[dim], slots.map(() => 0)).get(r[dim]); l[at] += M.of(r); }
    const list = [...by].map(([k, l]) => [k, l, sum(l, x => x)]).filter(x => x[2] > 0).sort((a, b) => b[2] - a[2]);
    if (!list.length) return paint(box, "");
    const top = Math.max(...list.flatMap(x => x[1])), foot = slots.map((_, i) => sum(list, x => x[1][i])), keep = slots.map((_, i) => slots.length < 9 || foot[i] > 0).map((k, i) => k ? i : -1).filter(i => i >= 0);
    const cols = keep.length > 14 ? keep.slice(-14) : keep, cut = keep.length - cols.length;
    paint(box, `<h3>${{ p: "项目", b: "批次", a: "队员", g: "岗位" }[dim]} × ${panel.range === "1" ? "小时" : panel.range === "0" ? "周" : "天"}<small>${M.name}${cut ? `，只列最近有消耗的 ${cols.length} ${panel.range === "0" ? "周" : "格"}` : ""}</small></h3>
      <div class="mx-w"><table><thead><tr><th></th>${cols.map(i => `<th>${e(slots[i].name.replace(/ – .*/, " 起"))}</th>`).join("")}<th>合计</th></tr></thead>
      <tbody>${list.slice(0, 30).map(([k, l, n]) => `<tr><th ${k ? "data-notr" : ""} title="${e(panel.name(dim, k))}">${e(panel.name(dim, k))}</th>${cols.map(i => `<td style="--v:${l[i] ? (.08 + .5 * l[i] / top).toFixed(2) : 0}">${l[i] ? M.show(l[i]) : ""}</td>`).join("")}<td class="t">${M.show(n)}</td></tr>`).join("")}</tbody>
      <tfoot><tr><th>合计</th>${cols.map(i => `<td>${foot[i] ? M.show(foot[i]) : ""}</td>`).join("")}<td class="t">${M.show(sum(list, x => x[2]))}</td></tr></tfoot></table></div>`);
    box.style.setProperty("--hue", M.hue);
  }

  // 专注页下半部：每天每小时时间给了谁，加整段时间的应用排行
  const KIND = { 创作: "#3fb6c9", AI: "#65dca4", 会议: "#db9de8", 沟通: "#f4b56f", 视频娱乐: "#f18499", 浏览: "#80acf9", 其他: "#a9a9b8" }; // 和表盘同色
  class Focus {
    constructor(root) {
      Object.assign(this, { root, days: 14, at: -1 }); root.className = "fh";
      root.addEventListener("click", ev => { const b = ev.target.closest("[data-fh]"); if (!b) return; if (b.dataset.fh === "days") { this.days = +b.dataset.v; this.load(); } else { this.at = this.at === +b.dataset.v ? -1 : +b.dataset.v; this.draw(); } });
      root.addEventListener("pointerover", ev => { const c = ev.target.closest("[data-tip]"), t = root.querySelector(".fh-tip"); if (t) t.textContent = c ? c.dataset.tip : t.dataset.d; });
      this.load();
      this.timer = setInterval(() => { if (!root.isConnected) return clearInterval(this.timer); if (root.getClientRects().length && document.visibilityState !== "hidden") this.load(); }, 60000);
    }
    async load() { try { this.d = await get("focus-history?days=" + this.days); } catch { this.d = null; } this.draw(); }
    draw() {
      const d = this.d; if (!d?.enabled || !d.days.length) return paint(this.root, "");
      const list = d.days.slice().reverse(), pick = list[this.at] || null, use = new Map();
      for (const x of pick ? [pick] : list) for (const [a, n, k] of x.apps) { const o = use.get(a) || [0, k]; o[0] += n; use.set(a, o); }
      const apps = [...use].sort((a, b) => b[1][0] - a[1][0]).slice(0, 12), top = apps[0]?.[1][0] || 1, all = sum(pick ? [pick] : list, x => sum(Object.entries(x.by), ([k, n]) => k === "离开" ? 0 : n));
      const kinds = by => Object.entries(by).filter(([k, n]) => k !== "离开" && n > 0).sort((a, b) => b[1] - a[1]);
      const tip = `只存 ${d.retention} 天，在上面的设置里改`;
      paint(this.root, `<div class="fh-l"><header><h3>每天每小时</h3><div class="seg">${[7, 14, 30].map(n => `<button type="button" data-fh="days" data-v="${n}" class="${n === this.days ? "on" : ""}">${n} 天</button>`).join("")}</div></header>
        <div class="fh-ax"><span></span><div>${[0, 6, 12, 18].map(h => `<i>${two(h)}:00</i>`).join("")}</div><span></span></div>
        ${list.map((x, i) => `<button type="button" class="fh-d ${i === this.at ? "on" : ""}" data-fh="day" data-v="${i}" aria-pressed="${i === this.at}"><span>${midnight(x.t) === midnight(now()) ? "今天" : md(x.t)} <small>${week(x.t)}</small></span>
          <span class="fh-h">${x.hours.map((h, j) => { const l = kinds(h), n = sum(l, y => y[1]); return `<i ${n ? `data-tip="${two(j)}:00–${two(j + 1)}:00 · ${l.map(([k, s]) => `${k} ${span(s)}`).join("，")}"` : ""}>${n ? `<u style="height:${Math.max(12, Math.min(100, n / 36))}%">${l.map(([k, s]) => `<s style="flex:${s};background:${KIND[k] || KIND.其他}"></s>`).join("")}</u>` : ""}</i>`; }).join("")}</span>
          <b>${span(sum(kinds(x.by), y => y[1]))}</b></button>`).join("")}
        <footer><span class="fh-tip" data-d="${tip}">${tip}</span><span class="lg-key">${Object.entries(KIND).filter(([k]) => list.some(x => x.by[k] > 0)).map(([k, c]) => `<span><i style="background:${c}"></i>${k}</span>`).join("")}</span></footer></div>
        <div class="fh-r"><header><h3>${pick ? `${md(pick.t)} 用了什么` : "这段时间用了什么"}</h3><small>共 ${span(all)}</small></header>
        ${apps.map(([a, [n, k]]) => `<div class="fh-a"><b data-notr>${e(a)}</b><small>${k}</small><span>${span(n)}</span><em>${Math.round(n / all * 100)}%</em><i><u style="width:${n / top * 100}%;background:${KIND[k] || KIND.其他}"></u></i></div>`).join("")}</div>`);
    }
  }
  window.ABMain = { Log, Focus, matrix };
})();
