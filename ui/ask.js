// 问一下：打字时立刻翻出原文，回车交给内置助手回答；要记住的事也在这里点一下就记。
(() => {
  "use strict";
  const { esc: e, paint } = AB;
  const KEY = "ab-ask-v1", panels = new Set();
  const IC = {
    go: '<path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/>', stop: '<rect x="7" y="7" width="10" height="10" rx="2.5" fill="currentColor" stroke="none"/>',
    ask: '<path d="M20 11.5a7.5 7.5 0 0 1-11 6.6L4.5 19.5l1.3-4.2A7.5 7.5 0 1 1 20 11.5z"/>', pin: '<path d="M12 4v10M8 10l4 4 4-4M5 19h14"/>',
    doc: '<path d="M7 3.5h7l4 4v13H7zM13.5 3.5V8H18M10 12.5h5M10 16h5"/>', back: '<path d="M4 9h10a5 5 0 0 1 0 10H9M4 9l4-4M4 9l4 4"/>'
  };
  const ic = k => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IC[k]}</svg>`;
  const IDEAS = ["现在都在忙什么，有没有卡住的？", "今天交了哪些，还有什么没收尾？", "这个项目现在有哪些硬性要求？", "这周钱和额度主要花在哪？"];
  const DIRECT = /^\s*(?:记住|记一下|记一条|记下|remember)\s*[:：,，\s]\s*(\S[\s\S]*)$/i;
  // 问答放在窗口级别：收起再打开，没答完的还在继续
  const M = { turns: [], pending: [], area: "" };
  try { M.turns = (JSON.parse(localStorage.getItem(KEY)) || []).slice(0, 20); } catch {}
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(M.turns.filter(t => t.state !== "run").slice(0, 20))); } catch {} };
  const tell = () => { for (const p of panels) if (p.root.isConnected) p.draw(); else panels.delete(p); };
  const post = (api, a, d) => api(a, d, "POST");

  async function ask(api, q, project) {
    const last = M.turns.filter(t => t.live && t.state === "done" && t.text).slice(0, 3).reverse().map(t => ({ q: t.q, a: t.text }));
    const t = { q, project, state: "run", step: "正在翻资料", text: "", sources: [], propose: [], at: Date.now(), live: true };
    M.turns.unshift(t); M.turns.length = Math.min(M.turns.length, 20); tell();
    try {
      t.id = (await post(api, "ask", { q, project, history: last })).id;
      let miss = 0;
      while (t.state === "run") {
        await new Promise(r => setTimeout(r, 240));
        let d;
        try { d = await api("ask", { id: t.id }); miss = 0; } catch (err) { if (++miss > 8) throw err; continue; }
        if (t.state !== "run") break; // 期间用户点了停止
        Object.assign(t, { state: d.state, step: d.step, text: d.text, sources: d.sources || [], error: d.error, model: d.model, tokens: d.tokens });
        (d.propose || []).forEach((x, i) => { t.propose[i] = { ...x, ...t.propose[i] }; });
        tell();
      }
    } catch (err) { t.state = "error"; t.error = err.message; }
    if (t.state === "error") try { t.found = await api("search", { query: q, project }).then(d => d.results.slice(0, 5)); } catch {}
    save(); tell();
  }

  class Panel {
    constructor(root, S, main, api) {
      Object.assign(this, { screen: "ask", root, S, main, api, results: [], pick: -1, openSrc: "", text: "" });
      this.area = S.project_key || S.project || "";
      root.classList.add("dk", "aq"); root.classList.toggle("dk-main", main);
      root.innerHTML = `<form class="aq-bar">${ic("ask")}<textarea rows="1" maxlength="2000" enterkeyhint="send" placeholder="问项目里的任何事，或写“记住：…”" aria-label="问一下"></textarea><button type="submit" class="aq-go" title="问助手（回车）" aria-label="问助手">${ic("go")}</button></form><div class="aq-body"></div>`;
      [this.bar, this.body] = root.children;
      this.input = this.bar.querySelector("textarea"); this.go = this.bar.querySelector(".aq-go");
      this.input.addEventListener("input", () => this.typed());
      this.input.addEventListener("keydown", ev => this.key(ev));
      this.bar.addEventListener("submit", ev => { ev.preventDefault(); this.busy() ? this.stop() : this.send(); });
      root.addEventListener("click", ev => {
        const b = ev.target.closest("[data-aq]");
        if (b) { this.act(b.dataset.aq, b.dataset.v, b); }
      });
      panels.add(this);
      this.draw(); this.pull(); this.focus();
    }
    focus() { requestAnimationFrame(() => { if (!this.main) this.input.focus({ preventScroll: true }); }); }
    wake() { this.pull(); this.focus(); }
    sync() { const a = this.S.project_key || this.S.project || ""; if (a !== this.area) { this.area = a; this.pull(); } }
    back() {
      if (this.openSrc) { this.openSrc = ""; this.draw(); return true; }
      if (this.input.value) { this.clear(); return true; }
      if (this.current()) { this.fresh(); return true; }
      return false;
    }
    busy() { return M.turns[0]?.state === "run"; }
    current() { return M.turns.some(t => t.live); }
    fresh() { M.turns.forEach(t => { if (t.state !== "run") t.live = false; }); tell(); }
    clear() { this.input.value = ""; this.typed(); }
    async pull() { try { const d = await this.api("knowledge", { project: this.area }); M.pending = d.items.filter(r => r.state === "pending"); this.draw(); } catch {} }
    typed() {
      const q = this.text = this.input.value.trim();
      this.input.style.height = "auto"; this.input.style.height = Math.min(this.input.scrollHeight, 92) + "px";
      clearTimeout(this.t); this.pick = -1; this.openSrc = "";
      if (!q || DIRECT.test(q)) { this.results = []; this.draw(); return; }
      this.t = setTimeout(async () => {
        const n = this.seq = (this.seq || 0) + 1;
        try { const d = await this.api("search", { query: q, project: this.area }); if (n === this.seq && this.text === q) { this.results = d.results.slice(0, 8); this.draw(); } } catch {}
      }, 140);
      this.draw();
    }
    key(ev) {
      if (ev.isComposing || ev.keyCode === 229) return; // 输入法还在选字，回车不能当发送
      if (ev.key === "Enter" && !ev.shiftKey) {
        ev.preventDefault();
        if (this.pick >= 0) { const v = "r" + this.pick; this.openSrc = this.openSrc === v ? "" : v; this.draw(); } else this.send();
      } else if ((ev.key === "ArrowDown" || ev.key === "ArrowUp") && this.text && !this.input.value.includes("\n")) {
        ev.preventDefault();
        this.pick = Math.max(-1, Math.min(this.results.length - 1, this.pick + (ev.key === "ArrowDown" ? 1 : -1)));
        this.draw(); this.body.querySelector(".pick")?.scrollIntoView({ block: "nearest" });
      } else if (ev.key === "Escape" && this.back()) { ev.preventDefault(); ev.stopPropagation(); }
    }
    send(q = this.input.value.trim()) {
      if (!q || this.busy()) return;
      const m = q.match(DIRECT);
      this.clear(); this.body.scrollTop = 0;
      if (m) return this.note(m[1].trim());
      ask(this.api, q, this.area);
    }
    // 自己写的“记住：…”直接生效，不经过模型
    async note(text) {
      const t = { q: "记住", state: "done", text: "", sources: [], propose: [{ op: "add", text, scope: "project" }], at: Date.now(), live: true, own: true, project: this.area };
      M.turns.unshift(t); tell();
      await this.settle(t, 0, true);
    }
    async settle(t, i, yes) {
      const p = t.propose[i], was = p.done;
      if (p.wait) return;
      p.error = ""; p.wait = true;
      if (!yes && !was) { p.wait = false; p.done = "no"; save(); return tell(); }
      p.done = yes ? "yes" : ""; tell(); // 先给结果，失败再退回来
      try {
        if (p.op === "add") { if (yes) p.id = (await post(this.api, "remember", { project: t.project, text: p.text, scope: p.scope, now: true })).id; else await post(this.api, "remember", { project: t.project, id: p.id, approve: false }); }
        else await post(this.api, "remember", { project: t.project, id: p.id, approve: !yes });
      } catch (err) { p.done = was; p.error = err.message; }
      p.wait = false; save(); tell();
    }
    async stop() { const t = M.turns[0]; t.state = "done"; t.stopped = true; t.step = ""; tell(); save(); if (t.id) post(this.api, "ask", { id: t.id, stop: true }).catch(() => {}); this.input.focus(); }
    act(a, v, b) {
      const [i, j] = (v || "").split(".").map(Number);
      ({
        idea: () => { this.send(v); this.input.focus(); },
        ask: () => this.send(),
        src: () => { this.openSrc = this.openSrc === v ? "" : v; this.draw(); requestAnimationFrame(() => this.body.querySelector(".aq-full")?.scrollIntoView({ block: "nearest", behavior: "smooth" })); },
        yes: () => this.settle(M.turns[i], j, true), no: () => this.settle(M.turns[i], j, false),
        undo: () => { const p = M.turns[i].propose[j]; if (p.done === "no") { p.done = ""; tell(); } else this.settle(M.turns[i], j, false); },
        keep: () => this.judge(v, true), drop: () => this.judge(v, false),
        again: () => { const t = M.turns[i]; M.turns.splice(i, 1); this.send(t.q); },
        see: () => { M.turns.forEach((t, k) => { t.live = t.live || k === i; }); const t = M.turns.splice(i, 1)[0]; M.turns.unshift(t); this.body.scrollTop = 0; tell(); },
        fresh: () => { this.fresh(); this.input.focus(); },
        copy: () => { const t = M.turns[i]; navigator.clipboard?.writeText(t.text.replace(/\s*\[\d+\]/g, "")).then(() => { b.textContent = "已复制"; setTimeout(() => { b.textContent = "复制"; }, 1500); }).catch(() => {}); }
      })[a]?.();
    }
    async judge(id, yes) {
      const row = M.pending.find(r => r.id === id); if (!row) return;
      M.pending = M.pending.filter(r => r !== row); tell();
      try { await post(this.api, "remember", { id, approve: yes, project: this.area }); }
      catch (err) { M.pending.unshift(row); this.warn = err.message; tell(); }
    }
    full(key, rows) { const r = rows[Number(key)]; return r ? `<div class="aq-full"><small>${e(r.source)}</small><p data-notr>${e(r.text)}</p></div>` : ""; }
    hits(rows, prefix) {
      return rows.map((r, i) => `<button type="button" class="aq-hit ${prefix === "r" && this.pick === i ? "pick" : ""} ${this.openSrc === prefix + i ? "open" : ""}" data-aq="src" data-v="${prefix}${i}"><small data-notr>${e((r.source || "共享记忆").replace(/^.* · .*\/(?=[^/]+$)/, ""))}</small><span data-notr>${e(this.openSrc === prefix + i ? r.text : r.text.replace(/[#*`|>-]+/g, " ").replace(/\s+/g, " ").trim())}</span></button>`).join("");
    }
    answer(t, i) {
      // [2] 变成能点开的编号；粗体、代码和列表之外不做排版
      const line = s => e(s).replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\[(\d{1,2})\]/g, (all, n) => t.sources.some(x => x.n === +n) ? `<button type="button" class="aq-n ${this.openSrc === i + "." + n ? "on" : ""}" data-aq="src" data-v="${i}.${n}" title="看原文">${n}</button>` : "");
      const lines = t.text.split("\n"), out = [];
      for (const s of lines) { const m = s.match(/^\s*(?:[-•*]|\d+[.、)])\s+(.*)$/); if (m) out.push(`<li>${line(m[1])}</li>`); else if (s.trim()) out.push(`<p>${line(s.replace(/^#+\s*/, ""))}</p>`); }
      return out.join("").replace(/(<li>.*?<\/li>)+/g, x => `<ul>${x}</ul>`);
    }
    turn(t, i) {
      const cited = [...new Set([...t.text.matchAll(/\[(\d{1,2})\]/g)].map(m => +m[1]))].map(n => t.sources.find(s => s.n === n)).filter(Boolean);
      const src = this.openSrc.startsWith(i + ".") && t.sources.find(s => s.n === +this.openSrc.split(".")[1]);
      const cards = t.propose.map((p, j) => `<div class="aq-card ${p.done || ""}" data-key="p${i}.${j}"><small>${p.op === "drop" ? (p.done === "yes" ? "已忘掉" : p.done === "no" ? "没有动它" : "要忘掉这条吗") : p.done === "yes" ? "记下了，下次派活会带上" : p.done === "no" ? "没记" : "要记下来吗"}</small><p data-notr>${e(p.text)}</p>
        ${p.error ? `<em>${e(p.error)}</em>` : ""}<span>${p.done ? `<button type="button" data-aq="undo" data-v="${i}.${j}">撤销</button>` : `<button type="button" class="pri" data-aq="yes" data-v="${i}.${j}">${p.op === "drop" ? "忘掉" : "记下来"}</button><button type="button" data-aq="no" data-v="${i}.${j}">不用</button>`}</span></div>`).join("");
      return `<article data-key="t${t.at}" class="aq-turn ${t.state}">${t.own ? "" : `<h4 data-notr>${e(t.q)}</h4>`}
        ${t.text ? `<div class="aq-a" data-notr>${this.answer(t, i)}</div>` : ""}
        ${t.state === "run" ? `<div class="aq-step"><i></i>${e(t.step || "正在写")}</div>` : ""}
        ${src ? `<div class="aq-full"><small data-notr>${src.n} · ${e(src.source)}</small><p data-notr>${e(src.text)}</p></div>` : ""}
        ${cards}
        ${t.state === "error" ? `<div class="aq-err">${e(t.error)}<button type="button" data-aq="again" data-v="${i}">再问一次</button></div>${t.found?.length ? this.hits(t.found, "f" + i + "-") : ""}` : ""}
        ${t.state === "done" && t.text ? `<footer>${cited.length ? `<span>根据 ${cited.length} 处原文</span>` : ""}<button type="button" data-aq="copy" data-v="${i}">复制</button></footer>` : t.stopped && !t.text ? '<footer><span>已停下</span></footer>' : ""}</article>`;
    }
    draw() {
      const busy = this.busy(), q = this.text, note = DIRECT.test(q);
      this.go.classList.toggle("stop", busy); this.go.disabled = !busy && !q;
      const icon = busy ? "stop" : note ? "pin" : "go";
      if (this.go.dataset.i !== icon) { this.go.dataset.i = icon; this.go.innerHTML = ic(icon); this.go.title = busy ? "停下" : note ? "记下来（回车）" : "问助手（回车）"; this.go.setAttribute("aria-label", this.go.title); }
      let html = "";
      if (q) {
        html = note ? `<button type="button" class="aq-do" data-aq="ask">${ic("pin")}<span>记下来，以后派活都带上</span><kbd>回车</kbd></button>`
          : `<button type="button" class="aq-do ${this.pick < 0 ? "pick" : ""}" data-aq="ask">${ic("ask")}<span>问助手</span><b data-notr>${e(q)}</b><kbd>回车</kbd></button>${this.results.length ? `<h5>原文里有</h5>${this.hits(this.results, "r")}` : ""}`;
      } else if (this.current()) {
        const live = M.turns.map((t, i) => [t, i]).filter(x => x[0].live);
        html = `<div class="aq-turns">${live.map(([t, i]) => this.turn(t, i)).join("")}</div>${busy ? "" : '<button type="button" class="aq-new" data-aq="fresh">换个话题</button>'}`;
      } else {
        const p = this.main ? null : M.pending[0], old = M.turns.map((t, i) => [t, i]).filter(x => !x[0].own).slice(0, 4);
        html = `${p ? `<div class="aq-card" data-key="k${e(p.id)}"><small>队员想让你记住这条${M.pending.length > 1 ? ` · 还有 ${M.pending.length - 1} 条` : ""}</small><p data-notr>${e(p.text)}</p>${this.warn ? `<em>${e(this.warn)}</em>` : ""}<span><button type="button" class="pri" data-aq="keep" data-v="${e(p.id)}">留下</button><button type="button" data-aq="drop" data-v="${e(p.id)}">不要</button></span></div>` : ""}
          <div class="aq-cols"><div><h5>可以这样问</h5>${IDEAS.map(x => `<button type="button" class="aq-idea" data-aq="idea" data-v="${e(AB.tr ? AB.tr(x) : x)}">${x}</button>`).join("")}</div>
          ${old.length ? `<div><h5>最近问过</h5>${old.map(([t, i]) => `<button type="button" class="aq-idea" data-aq="see" data-v="${i}" data-notr>${e(t.q)}</button>`).join("")}</div>` : ""}</div>`;
      }
      paint(this.body, html);
    }
  }
  window.ABAsk = { Panel, icon: ic("ask") };
})();
