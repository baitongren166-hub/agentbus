// 消耗：一单一行的账，按时间和项目 / 批次 / 队员 / 岗位随意切。全部在本地算，点哪都是立刻出。
(() => {
  "use strict";
  const { esc: e, paint, slide } = AB;
  const EN = AB.lang === "en", DAY = 86400;
  const RANGES = [["1", "今天"], ["7", "7 天"], ["30", "30 天"], ["0", "全部"]];
  const DIMS = [["p", "项目"], ["b", "批次"], ["a", "队员"], ["g", "岗位"], ["n", "明细"]];
  const EMPTY = { p: "无项目", b: "没分批次", a: "未知队员", g: "没写岗位" };
  const NEXT = { p: "b", b: "n", a: "p", g: "n" };
  const COLORS = ["#6ea8ff", "#f5a45d", "#5fd6a0", "#b99bfa", "#f28aa0", "#e7cf62"], REST = "#8d8c97";
  const short = n => n >= 100 ? String(Math.round(n)) : n >= 10 ? n.toFixed(1) : n.toFixed(2);
  const tok = n => EN ? (n >= 1e9 ? short(n / 1e9) + "B" : n >= 1e6 ? short(n / 1e6) + "M" : n >= 1e3 ? Math.round(n / 1e3) + "K" : String(n))
    : n >= 1e8 ? short(n / 1e8) + " 亿" : n >= 1e4 ? Math.round(n / 1e4) + " 万" : String(n);
  const hours = s => s >= 3600 ? (s / 3600).toFixed(s >= 36000 ? 0 : 1) + (EN ? " h" : " 小时") : s >= 60 ? Math.round(s / 60) + (EN ? " min" : " 分") : s + (EN ? " s" : " 秒");
  const MEASURES = {
    cny: { hue: "#f5a45d", name: "DeepSeek", tip: "账户余额实际少掉的钱", of: r => r.cny, show: n => "¥" + (n > 0 && n < .01 ? "<0.01" : n.toFixed(2)) },
    wk: { hue: "#6ea8ff", name: "GPT 周额度", tip: "占一周额度的百分比；超过 100% 表示跨了几周", of: r => r.wk, show: n => (n > 0 && n < .1 ? "<0.1" : n >= 100 ? Math.round(n) : +n.toFixed(1)) + "%" },
    tok: { hue: "#b99bfa", name: "Token", tip: "输入、缓存命中和输出加在一起", of: r => r.ti + r.tc + r.to, show: tok },
    s: { hue: "#5fd6a0", name: "干活时长", tip: "每一单的用时相加，几单同时跑会重复计", of: r => r.s, show: hours }
  };
  const two = n => String(n).padStart(2, "0");
  const midnight = t => { const d = new Date(t * 1000); return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() / 1000; };
  const shift = (t, days) => { const d = new Date(t * 1000); d.setDate(d.getDate() + days); return d.getTime() / 1000; };
  const md = t => { const d = new Date(t * 1000); return d.getMonth() + 1 + "/" + d.getDate(); };
  const hm = t => { const d = new Date(t * 1000); return two(d.getHours()) + ":" + two(d.getMinutes()); };
  const week = t => "周" + "日一二三四五六"[new Date(t * 1000).getDay()];
  const sum = (rows, f) => rows.reduce((n, r) => n + f(r), 0);
  const store = (k, v) => { try { if (v === undefined) return JSON.parse(localStorage.getItem(k)); localStorage.setItem(k, JSON.stringify(v)); } catch { return null; } };

  // 数字一位一格，换范围时只有变了的那几位滚过去：变大往上，变小往下
  const digits = t => { const [, n, u] = /^(\S+)(?: (.+))?$/.exec(t); return [...n].map(c => `<s>${e(c)}</s>`).join("") + (u ? `<em>${e(u)}</em>` : ""); };
  const cells = b => [...b.querySelectorAll("s")].map(x => x.textContent);
  function roll(box, was) {
    if (!was || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    box.querySelectorAll(".sp-nums button").forEach((b, i) => {
      const old = was[i], now = cells(b), a = parseFloat(old?.join("").replace(/[¥<]/g, "")) || 0, z = parseFloat(now.join("").replace(/[¥<]/g, "")) || 0;
      if (!old || a === z) return;
      const line = b.querySelector("b"), d = z > a ? 1 : -1, same = k => old.length === now.length && old[k] === now[k];
      line.querySelectorAll("[data-live]").forEach(n => n.remove());
      line.animate([{ clipPath: "inset(0 -8px)" }, { clipPath: "inset(0 -8px)" }], 480); // 只在自己这一行里滚，不蹭到标题
      const gone = document.createElement("i"); gone.dataset.live = ""; gone.append(...old.map((c, k) => { const n = document.createElement("u"); n.textContent = c; if (same(k)) n.style.visibility = "hidden"; return n; })); line.append(gone);
      gone.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: `translateY(${-d * 75}%)` }], { duration: 170, easing: "ease-in", fill: "forwards" }).onfinish = () => gone.remove();
      [...b.querySelectorAll("s")].forEach((x, k, l) => same(k) || x.animate([{ opacity: 0, transform: `translateY(${d * 85}%)` }, { opacity: 1, transform: "none" }], { duration: 320, delay: 50 + (l.length - 1 - k) * 20, easing: "cubic-bezier(.2,.8,.2,1)", fill: "backwards" }));
    });
  }

  let cache = null, cacheAt = 0, loading = null;
  async function fetchRows(api) {
    if (cache && Date.now() - cacheAt < 5000) return cache;
    loading ??= api("spend").then(d => { cache = d; cacheAt = Date.now(); return d; }).finally(() => { loading = null; });
    return loading;
  }

  class Panel {
    constructor(root, S, main, api) {
      Object.assign(this, { screen: "spend", root, S, main, api });
      const p = store("ab-spend-v1") || {};
      this.range = RANGES.some(x => x[0] === p.range) ? p.range : "7";
      this.by = MEASURES[p.by] ? p.by : "";
      this.dim = DIMS.some(x => x[0] === p.dim) ? p.dim : "p";
      this.filters = []; this.slot = null; this.sort = "new"; this.more = 60; this.openRow = "";
      root.classList.add("dk", "sp"); root.classList.toggle("dk-main", main);
      root.innerHTML = '<div class="sp-top"></div><div class="sp-left"></div><div class="sp-right"><div class="sp-dims"></div><div class="sp-list"></div></div>';
      [this.top, this.left, this.right] = root.children;
      [this.dims, this.list] = this.right.children;
      if (main) { this.table = document.createElement("div"); this.table.className = "sp-table"; root.append(this.table); }
      root.addEventListener("pointerdown", ev => { // 切换类按钮按下就生效
        const b = ev.button === 0 && ev.target.closest("[data-now]");
        this.downed = b || null;
        if (b) this.act(b);
      });
      root.addEventListener("click", ev => {
        const b = ev.target.closest("[data-sp]");
        if (b && b !== this.downed) this.act(b);
        this.downed = null;
      });
      const over = ev => {
        const bar = ev.target.closest?.("[data-slot]"), row = ev.target.closest?.("[data-key]");
        this.hover(bar ? +bar.dataset.slot : -1, row ? row.dataset.key : null);
      };
      root.addEventListener("pointerover", over); root.addEventListener("focusin", over);
      root.addEventListener("pointerleave", () => this.hover(-1, null));
      root.addEventListener("keydown", ev => {
        const b = ev.target.closest("[data-slot]"), d = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
        if (b && d) { ev.preventDefault(); this.left.querySelector(`[data-slot="${+b.dataset.slot + d}"]`)?.focus(); }
      });
      if (cache) this.take(cache);
      this.load();
    }
    visible() { return document.visibilityState !== "hidden" && !!this.root.getClientRects().length; }
    sync() { // 有单结束时账会变：跟着推送刷新，最多 15 秒一次
      const n = this.S.running?.length || 0;
      if (this.visible() && (n !== this.n || Date.now() - cacheAt > 15000)) { this.n = n; this.load(); }
    }
    wake() { this.load(); requestAnimationFrame(() => this.slides()); }
    back() {
      if (this.slot) { this.slot = null; this.draw(); return true; }
      if (this.filters.length) { this.dim = this.filters.pop().k; this.draw(); return true; }
      return false;
    }
    async load() {
      try { this.take(await fetchRows(this.api)); this.failed = ""; }
      catch (err) { this.failed = err.message; if (!this.d) this.draw(); }
    }
    take(d) {
      if (this.d === d) return;
      this.d = d;
      if (!this.by) { // 第一次打开：先看花了真钱的那一项
        const rows = d.rows.filter(r => r.t > d.now - 30 * DAY);
        this.by = sum(rows, r => r.cny) > 0 ? "cny" : sum(rows, r => r.wk) > 0 ? "wk" : "tok";
      }
      this.draw();
    }
    name(k, v) { return !v ? EMPTY[k] : k === "a" ? (this.S.agents?.find(a => a.id === v)?.name || v) : v; }
    act(b) {
      const v = b.dataset.v;
      ({
        range: () => { this.range = v; this.slot = null; this.more = 60; },
        by: () => { this.by = v; },
        dim: () => { this.dim = v; this.more = 60; this.list.scrollTop = 0; },
        slot: () => { const s = this.slots[+v]; this.slot = this.slot && this.slot.a === s.a ? null : s; this.more = 60; },
        into: () => { this.filters = this.filters.filter(f => f.k !== this.dim).concat({ k: this.dim, v }); this.dim = NEXT[this.dim]; if (this.filters.some(f => f.k === this.dim)) this.dim = "n"; this.more = 60; this.list.scrollTop = 0; },
        drop: () => { const f = this.filters.splice(+v, 1)[0]; this.dim = f.k; },
        unslot: () => { this.slot = null; },
        sort: () => { this.sort = this.sort === "new" ? "big" : "new"; this.list.scrollTop = 0; },
        more: () => { this.more += 120; },
        row: () => { this.openRow = this.openRow === v ? "" : v; },
        job: () => { document.dispatchEvent(new CustomEvent("desk-open", { detail: v })); if (this.main) location.hash = "#desk/" + encodeURIComponent(v); },
        retry: () => { this.failed = ""; this.load(); }
      })[b.dataset.sp]?.();
      store("ab-spend-v1", { range: this.range, by: this.by, dim: this.dim === "n" ? "p" : this.dim });
      this.draw();
    }
    // 时间格：今天按小时，7 / 30 天按天，全部按周
    split() {
      const now = Date.now() / 1000, today = midnight(now), n = +this.range, out = [];
      if (n === 1) for (let h = 0; h < 24; h++) out.push({ a: today + h * 3600, b: today + (h + 1) * 3600, name: two(h) + ":00 – " + two(h + 1) + ":00", tick: h % 6 ? "" : two(h) + ":00" });
      else if (n) for (let i = n - 1; i >= 0; i--) { const a = shift(today, -i); out.push({ a, b: shift(a, 1), name: md(a) + " " + (i ? week(a) : "今天"), tick: n === 7 ? (i ? week(a) : "今天") : i % 7 === 0 ? md(a) : "" }); }
      else {
        const first = this.d.rows[0]?.t || now, monday = t => shift(midnight(t), -((new Date(t * 1000).getDay() + 6) % 7));
        for (let a = monday(first); a <= now; a = shift(a, 7)) out.push({ a, b: shift(a, 7), name: md(a) + " – " + md(shift(a, 6)), tick: md(a) });
        const step = Math.ceil(out.length / 7); out.forEach((s, i) => { if ((out.length - 1 - i) % step) s.tick = ""; });
      }
      return out;
    }
    draw() {
      if (!this.d) { paint(this.left, this.failed ? `<div class="sp-none">${e(this.failed)}<button type="button" data-sp="retry">重试</button></div>` : '<div class="sp-none">正在读账本</div>'); return; }
      const M = MEASURES[this.by], slots = this.slots = this.split(), from = slots[0].a, to = slots[slots.length - 1].b;
      const match = r => this.filters.every(f => r[f.k] === f.v);
      const all = this.d.rows.filter(match), rows = all.filter(r => r.t >= from && r.t < to);
      const picked = this.slot ? rows.filter(r => r.t >= this.slot.a && r.t < this.slot.b) : rows;
      // 颜色跟着当前维度的排名走，图和列表用同一套
      const dim = this.dim === "n" ? "" : this.dim, groups = new Map();
      for (const r of rows) { const k = dim ? r[dim] : ""; groups.set(k, (groups.get(k) || 0) + M.of(r)); }
      const rank = [...groups].filter(x => x[1] > 0).sort((a, b) => b[1] - a[1]).map(x => x[0]);
      // 排第一的用这项指标自己的颜色，换指标时整页跟着换色
      const lead = COLORS.indexOf(M.hue), hues = [...COLORS.slice(lead), ...COLORS.slice(0, lead)];
      const color = this.color = k => dim ? hues[rank.indexOf(k)] || REST : M.hue;
      this.bars = slots.map(() => new Map());
      let at = 0;
      for (const r of rows) { while (r.t >= slots[at].b) at++; const k = dim ? r[dim] : "", m = this.bars[at]; m.set(k, (m.get(k) || 0) + M.of(r)); }
      const totals = this.totals = this.bars.map(m => [...m.values()].reduce((a, b) => a + b, 0)), peak = Math.max(...totals);
      this.counts = slots.map(s => rows.filter(r => r.t >= s.a && r.t < s.b).length);

      paint(this.top, `<div class="sp-seg" data-key="seg">${RANGES.map(([k, t]) => `<button type="button" data-now data-sp="range" data-v="${k}" class="${this.range === k ? "on" : ""}" aria-pressed="${this.range === k}">${t}</button>`).join("")}</div>
        <div class="sp-chips">${this.filters.map((f, i) => `<button type="button" data-sp="drop" data-v="${i}" title="去掉这个筛选"><span data-notr>${e(this.name(f.k, f.v))}</span><i>×</i></button>`).join("")}${this.slot ? `<button type="button" data-sp="unslot" title="去掉这个筛选"><span>${this.slot.name}</span><i>×</i></button>` : ""}</div>
        <span class="sp-cmp">${this.compare(all, rows, from, M)}</span>`);

      const blank = picked.filter(r => r.k === 0).length, shared = picked.filter(r => r.k === 2).length;
      const foot = this.by === "cny" || this.by === "wk" ? [this.by === "wk" && "100% 是一整周的额度", blank && `${blank} 单没记到花费，未计入`, shared && `${shared} 单同时跑过，按用量分摊`].filter(Boolean).join(" · ") : "";
      const was = this.left.querySelector(".sp-nums") && [...this.left.querySelectorAll(".sp-nums button")].map(cells);
      paint(this.left, `<div class="sp-nums">${Object.entries(MEASURES).map(([k, m]) => `<button type="button" data-now data-sp="by" data-v="${k}" class="${k === this.by ? "on" : ""}" aria-pressed="${k === this.by}" style="--hue:${m.hue}" title="${m.tip}"><small><i></i>${m.name}</small><b data-notr>${digits(sum(picked, m.of) ? m.show(sum(picked, m.of)) : "—")}</b></button>`).join("")}</div>
        <div class="sp-read"><span>${this.reading(-1)}</span></div>
        <div class="sp-chart n${slots.length}" role="group" aria-label="${M.name}按时间">${slots.map((s, i) => {
          const parts = [...this.bars[i]].filter(x => x[1] > 0).sort((a, b) => (rank.indexOf(a[0]) + 1 || 99) - (rank.indexOf(b[0]) + 1 || 99));
          return `<button type="button" data-slot="${i}" data-sp="slot" data-v="${i}" class="${this.slot?.a === s.a ? "on" : this.slot ? "off" : ""} ${s.a > Date.now() / 1000 ? "later" : ""}" aria-label="${e(s.name)} ${M.show(totals[i])}"><span style="height:${peak ? Math.max(totals[i] ? 1.5 : 0, totals[i] / peak * 100) : 0}%">${parts.map(([k, n]) => `<i data-part="${e(k)}" style="flex:${n / (totals[i] || 1)};background:${color(k)}"></i>`).join("")}</span></button>`;
        }).join("")}</div>
        <div class="sp-ticks" aria-hidden="true">${slots.map(s => `<span>${s.tick ? `<u>${s.tick}</u>` : ""}</span>`).join("")}</div>
        ${foot ? `<p class="sp-foot">${foot}</p>` : ""}`);

      roll(this.left, was);

      paint(this.dims, DIMS.map(([k, t]) => `<button type="button" data-now data-sp="dim" data-v="${k}" class="${this.dim === k ? "on" : ""}" aria-pressed="${this.dim === k}">${t}</button>`).join("") + (this.dim === "n" ? `<button type="button" class="sp-sort" data-sp="sort">${this.sort === "new" ? "最新在前" : "最贵在前"}</button>` : ""));
      paint(this.list, !picked.length ? `<div class="sp-none">${this.filters.length || this.slot ? "这个范围里没有派活" : "这段时间没有派活"}</div>` : dim ? this.groupList(picked, dim, M) : this.jobList(picked, M));
      this.slides();
      if (this.table) window.ABMain?.matrix(this, this.table, M, slots, rows);
    }
    slides() { slide(this.top.querySelector(".sp-seg")); slide(this.dims); }
    compare(all, rows, from, M) {
      const n = +this.range;
      if (!n || this.slot) return `${(this.slot ? rows.filter(r => r.t >= this.slot.a && r.t < this.slot.b) : rows).length} 单`;
      // 同样长、同样到这个钟点，才好比
      const a = shift(from, -n), b = a + (Date.now() / 1000 - from), was = sum(all.filter(r => r.t >= a && r.t < b), M.of), now = sum(rows, M.of);
      const than = n === 1 ? "昨天这时候" : `前 ${n} 天`;
      if (!was || !now) return `${rows.length} 单`;
      const p = Math.round((now / was - 1) * 100);
      return `${rows.length} 单 · ${Math.abs(p) < 3 ? `和${than}差不多` : `比${than}${p > 0 ? "多" : "少"} ${p > 300 ? (now / was).toFixed(1) + " 倍" : Math.abs(p) + "%"}`}`;
    }
    reading(i) {
      const M = MEASURES[this.by];
      if (i < 0) { // 没指着柱子时：给一句结论
        const top = this.totals.indexOf(Math.max(...this.totals));
        return this.totals[top] ? `最高在 ${this.slots[top].name}，${M.show(this.totals[top])}` : `这段时间没有${M.name}消耗`;
      }
      const parts = [...this.bars[i]].filter(x => x[1] > 0).sort((a, b) => b[1] - a[1]);
      return `<b>${this.slots[i].name}</b> ${this.totals[i] ? M.show(this.totals[i]) : "没有消耗"}${this.counts[i] ? ` · ${this.counts[i]} 单` : ""}${this.dim !== "n" && parts.length ? parts.slice(0, 3).map(([k, n]) => `<span class="sp-in"><i style="background:${this.color(k)}"></i><span data-notr>${e(this.name(this.dim, k))}</span> ${M.show(n)}</span>`).join("") : ""}`;
    }
    hover(i, key) {
      if (!this.d || (i === this.hi && key === this.hk)) return;
      this.hi = i; this.hk = key;
      paint(this.left.querySelector(".sp-read>span"), this.reading(i));
      const chart = this.left.querySelector(".sp-chart");
      if (!chart) return;
      const dimmed = key !== null && this.dim !== "n";
      chart.classList.toggle("dim", dimmed);
      for (const x of chart.querySelectorAll("[data-part]")) x.classList.toggle("lit", dimmed && x.dataset.part === key);
    }
    groupList(rows, dim, M) {
      const g = new Map();
      for (const r of rows) { const x = g.get(r[dim]) || { n: 0, v: 0, last: 0 }; x.n++; x.v += M.of(r); x.last = Math.max(x.last, r.t); g.set(r[dim], x); }
      const list = [...g].sort((a, b) => b[1].v - a[1].v || b[1].n - a[1].n), all = sum(list, x => x[1].v), top = list[0][1].v || 1;
      return list.map(([k, x]) => `<button type="button" class="sp-row ${x.v ? "" : "nil"}" data-key="${e(k)}" data-sp="into" data-v="${e(k)}">
        ${dim === "a" ? AB.avatar(this.S.agents?.find(a => a.id === k) || { id: k, name: k, color: "#928cba", state: "off" }, 22) : ""}
        <span class="sp-n"><b ${k ? "data-notr" : ""}>${e(this.name(dim, k))}</b><small>${x.n} 单</small></span>
        <span class="sp-v" data-notr>${x.v ? M.show(x.v) : "—"}</span><small class="sp-p">${x.v ? (x.v / all < .005 ? "<1" : Math.round(x.v / all * 100)) + "%" : ""}</small>
        <span class="sp-bar"><i style="width:${x.v / top * 100}%;background:${this.color(k)}"></i></span></button>`).join("");
    }
    jobList(rows, M) {
      const list = rows.slice().sort((a, b) => this.sort === "new" ? b.t - a.t : M.of(b) - M.of(a) || b.t - a.t);
      let day = "";
      return list.slice(0, this.more).map(r => {
        const head = this.sort === "new" && md(r.t) !== day ? `<h4 data-key="d${md(r.t)}">${midnight(r.t) === midnight(Date.now() / 1000) ? "今天" : md(r.t) + " " + week(r.t)}</h4>` : "";
        day = md(r.t);
        const v = M.of(r), on = this.openRow === r.id;
        const cost = r.k === 0 ? "没记到" : r.k === 3 ? "" : (r.cny ? "¥" + r.cny.toFixed(2) : r.wk || r.cr ? `周额度 ${r.wk}%${r.cr >= .01 ? ` · 付费 credits ${r.cr}` : ""}` : "几乎没花");
        return head + `<div class="sp-job ${on ? "open" : ""}" data-key="${e(r.id)}"><button type="button" data-sp="row" data-v="${e(r.id)}" aria-expanded="${on}">
          <span class="sp-n"><b data-notr>${e(r.n)}</b><small><span data-notr>${e(this.name("a", r.a))}</span> · ${this.sort === "new" ? "" : md(r.t) + " "}${hm(r.t)}${r.ok ? "" : ' · <em class="bad">没做成</em>'}</small></span><span class="sp-v" data-notr>${v ? M.show(v) : "—"}</span></button>
          ${on ? `<dl><dt>项目</dt><dd data-notr>${e(r.p)}${r.b ? " · " + e(r.b) : ""}</dd>${r.g ? `<dt>岗位</dt><dd data-notr>${e(r.g)}</dd>` : ""}${cost ? `<dt>花费</dt><dd>${cost}${r.k === 2 ? "（同时跑的单按用量分摊）" : ""}</dd>` : ""}
            <dt>Token</dt><dd>${r.ti + r.tc + r.to ? `新输入 ${tok(r.ti)} · 缓存 ${tok(r.tc)} · 输出 ${tok(r.to)}` : "没有记录"}</dd><dt>用时</dt><dd>${hours(r.s)}</dd>${r.m ? `<dt>模型</dt><dd data-notr>${e(r.m)}</dd>` : ""}
            ${r.d ? `<dt></dt><dd><button type="button" data-sp="job" data-v="${e(r.id)}">看这一单</button></dd>` : ""}</dl>` : ""}</div>`;
      }).join("") + (list.length > this.more ? `<button type="button" class="sp-more" data-sp="more">还有 ${list.length - this.more} 单</button>` : "");
    }
  }
  window.ABSpend = { Panel };
})();
