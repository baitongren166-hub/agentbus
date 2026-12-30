// 半身小人：<ab-fig who="zcode" mood="work" style="--w:32px">。坐在玻璃底边上，自己按状态换动作。
// 加 full：基地卡片里的大图，用原图和整张桌子，动作更多，睡着会冒 z。
// 画面放在影子节点里：外面的界面怎么重画都不打断动作。图用 v2/sm/ 的小图，换图前先解好码，不闪空。
(() => {
  "use strict";
  const { robot, esc } = AB;
  // 一格立绘 512×1024，只露出 y 150–768（到桌面线为止）
  const ACT = { social: 0, ready: 1, report: 2, rest: 3, focus: 4, think: 5 }, CHAR = { type: 0, coffee: 1, sleep: 2 };
  // 每种状态下的动作顺序；一格 6 秒，每个人错开
  const PLAY = {
    work: ["type", "type", "focus", "type", "think", "type"],
    queue: ["rest", "social"], wait: ["rest", "rest", "social"],
    idle: ["rest"], off: ["sleep"], done: ["report"], listen: ["ready"], think: ["think"]
  };
  const BIG = { ...PLAY, idle: ["coffee", "rest", "social", "coffee", "ready", "think"], hello: ["social"] };
  const sm = u => u ? String(u).replace("/art/v2/", "/art/v2/sm/") : "";
  const ready = new Map(); // 图片地址 → true（解好了）/ Promise
  const live = new Set();
  const seen = new IntersectionObserver(es => { for (const e of es) { e.target.away = !e.isIntersecting; e.target.tick(); } });
  let agents = new Map(), art = {};
  const load = u => {
    if (!u || ready.get(u) === true) return true;
    if (!ready.has(u)) {
      const img = new Image(); img.src = u;
      ready.set(u, img.decode().then(() => { ready.set(u, true); for (const f of live) f.beat(); }, () => { setTimeout(() => ready.delete(u), 8000); }));
    }
    return false;
  };
  const seed = k => [...k].reduce((n, c) => n + c.charCodeAt(0), 0);
  const CSS = `:host{display:inline-block;position:relative;flex:none;width:var(--w,32px);height:calc(var(--w,32px)*1.207);overflow:hidden;vertical-align:bottom;pointer-events:none}
    div,i,img{position:absolute;left:0;bottom:calc(var(--w,32px)*-.5);width:var(--w,32px);height:calc(var(--w,32px)*2)}
    i,img{bottom:0}
    div{transform-origin:50% 75%;animation:b 4.2s steps(4) infinite;animation-delay:var(--d,0s);animation-play-state:var(--play,running)}
    div.type{animation:t .62s steps(3) infinite;animation-play-state:var(--play,running)}
    i{background-repeat:no-repeat;transform-origin:50% 80%}
    img[hidden]{display:none}
    b{position:absolute;left:14%;top:14%;width:72%;aspect-ratio:1;border-radius:24%;overflow:hidden}
    b img,b svg{position:static;width:100%;height:100%;display:block}
    @keyframes b{50%{transform:scaleY(1.014)}} @keyframes t{50%{transform:translateY(calc(var(--w,32px)*.022))}}
    :host([full]){height:calc(var(--w,32px)*1.36)} :host([full]) div{bottom:calc(var(--w,32px)*-.34)}
    :host([full]) div{animation:none} :host([full]) :is(i,b){animation:b2 4s steps(8) infinite;animation-delay:var(--d2,0s)} :host([full]) .type :is(i,b){animation:t2 .5s steps(2) infinite}
    @keyframes b2{50%{transform:scale(1.004,1.018)}} @keyframes t2{50%{transform:translateY(calc(var(--w,32px)*.014))}}
    s{position:absolute;right:12%;top:36%;color:#fff;font:700 calc(var(--w,32px)*.1)/1 ui-rounded,system-ui;text-decoration:none;opacity:0;animation:z 4s steps(4) infinite} s+s{animation-delay:-2s;font-size:calc(var(--w,32px)*.075)}
    @keyframes z{0%{opacity:0;transform:translate(-40%,60%)}25%{opacity:.75;transform:translate(-15%,8%);animation-timing-function:steps(12)}100%{opacity:0;transform:translate(60%,-150%)}}
    @media (prefers-reduced-motion:reduce){div,i,b,s{animation:none!important}}`;

  class Fig extends HTMLElement {
    static get observedAttributes() { return ["who", "mood"]; }
    connectedCallback() {
      if (!this.shadowRoot) {
        this.attachShadow({ mode: "open" }).innerHTML = `<style>:host{--d:${-(seed(this.getAttribute("who") || "") % 40) / 10}s;--d2:${-(seed(this.getAttribute("who") || "") % 16) / 4}s}${CSS}</style>`;
      }
      live.add(this); this.beat();
      if (this.hasAttribute("full")) seen.observe(this);
    }
    disconnectedCallback() { live.delete(this); seen.unobserve(this); }
    // 大图：大家踩同一个拍子（每秒 4 下，打字 8 下），一次刷新全画完；滚出画面的先停着
    tick() { for (const x of this.shadowRoot.getAnimations()) if (x.animationName) { if (this.away) x.pause(); else { x.play(); x.startTime = 0; } } }
    attributeChangedCallback(name, was, now) {
      if (!this.shadowRoot) return;
      if (name === "mood" && was === "work" && now !== "work" && this.hasAttribute("full")) return this.act("done", 5000); // 刚干完：先高兴一下再歇
      this.beat();
    }
    // 临时换个动作，到点自己回去
    act(mood, ms) { this.once = mood; this.until = Date.now() + ms; if (this.shadowRoot) this.beat(); }
    beat() {
      const a = agents.get(this.getAttribute("who"));
      if (!a) return;
      const full = this.hasAttribute("full"), pic = full ? u => u || "" : sm;
      const mood = (this.until > Date.now() ? this.once : this.getAttribute("mood")) || "idle", list = (full ? BIG : PLAY)[mood] || PLAY.idle;
      let pose = list[Math.floor((Date.now() + seed(a.id) * 997) / 6000) % list.length];
      const fr = a.frames || {}, acts = fr.acts;
      if (!acts && !(pose in CHAR)) pose = mood === "work" ? "type" : "coffee";
      const act = pose in ACT, url = pic(act ? acts : a.char);
      const mid = pose === "type" || !a.char, pc = mid ? art.desk_work || art.desk : full && pose === "sleep" ? art.desk_sleep || art.desk : full && pose !== "coffee" ? art.desk : art.desk_nomug || art.desk;
      const sig = pose + url + pc + (a.avatar || "");
      if (sig === this.sig) return;
      if (![load(url), load(pic(pc))].every(Boolean) && this.sig) return; // 图没到：先保持原来的姿势
      this.sig = sig;
      const el = document.createElement("div");
      if (pose === "type") el.className = "type";
      if (!a.char) el.style.marginBottom = "calc(var(--w,32px)*.11)"; // 图标加电脑整体抬一点，给边上的点留位置
      if (!a.char) el.innerHTML = `<b style="top:31.5%;left:19%;width:62%;bottom:auto">${a.avatar ? `<img src="${esc(a.avatar)}" alt="">` : robot(a.color)}</b>`;
      else {
        const i = document.createElement("i"), n = act ? 6 : 3, k = act ? ACT[pose] : CHAR[pose], fit = act && fr.acts_fit || {};
        i.style.cssText = `background-image:url("${url}");background-size:${n * 100}% 100%;background-position:${k / (n - 1) * 100}% 0`;
        if (fit.scale) i.style.scale = fit.scale;
        if (fit.dx) i.style.translate = `calc(var(--w,32px)*${fit.dx / 512}) 0`;
        el.append(i);
      }
      if (pc) { // 小电脑一直在；桌上的杯子缩小后像一只手，裁掉
        const m = new Image(); m.alt = ""; m.src = pic(pc); if (!full) m.style.clipPath = `inset(0 0 0 ${mid ? 23.4 : 45}%)`; el.append(m);
      }
      if (full && pose === "sleep" && a.char) el.insertAdjacentHTML("beforeend", "<s>z</s><s>z</s>");
      const old = this.shadowRoot.querySelector("div:not(.bye)");
      this.shadowRoot.append(el);
      if (full) this.tick();
      if (!old) return;
      if (matchMedia("(prefers-reduced-motion: reduce)").matches || !this.getClientRects().length) { old.remove(); return; }
      old.classList.add("bye");
      el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, easing: "ease-out" });
      old.animate([{ opacity: 1 }, { opacity: 1, offset: .5 }, { opacity: 0 }], { duration: 240 }).onfinish = () => old.remove();
    }
  }
  customElements.define("ab-fig", Fig);
  setInterval(() => { if (document.visibilityState !== "hidden") for (const f of live) f.beat(); }, 1000);

  const moodOf = (a, extra) => extra || (a.state === "working" ? "work" : a.state === "queued" ? "queue" : a.state === "off" ? "off" : "idle");
  window.ABFig = {
    feed(S) { agents = new Map(S.agents.map(a => [a.id, a])); art = S.art || {}; for (const f of live) f.beat(); },
    html: (a, mood = "", w = "") => `<ab-fig who="${esc(a.id)}" mood="${moodOf(a, mood)}"${w ? ` style="--w:${w}px"` : ""} aria-hidden="true"></ab-fig>`,
    big: (a, mood = "") => `<ab-fig full who="${esc(a.id)}" mood="${mood || (a.state === "off" && a.open_via?.length ? "idle" : moodOf(a))}" aria-hidden="true"></ab-fig>`
  };
})();
