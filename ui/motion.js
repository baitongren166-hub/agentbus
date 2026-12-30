// 主窗口的动效：只在点了、指着、换页的那一下动，动完就没，平时不占用。
// 时长：按下和悬停 120ms，菜单 200ms，选中块 300ms；进场用 OUT，退场更快。
(() => {
  "use strict";
  const OUT = "cubic-bezier(.2,.8,.2,1)", still = matchMedia("(prefers-reduced-motion: reduce)");
  const all = (s, r = document) => [...r.querySelectorAll(s)];

  // ---------- 选中块：从旧的滑到新的，路上拉长一点再收回来 ----------
  const BOX = ".seg, .rail, .sidenav";
  const nameOf = b => b.classList.contains("rail") ? "rail" : b.classList.contains("sidenav") ? "side" : b.closest("[data-fa]")?.dataset.fa || b.querySelector("[data-seg]")?.dataset.seg || b.getAttribute("aria-label") || b.textContent;
  const spot = (box, el) => { const a = box.getBoundingClientRect(), b = el.getBoundingClientRect(); return { x: b.left - a.left - box.clientLeft + box.scrollLeft, y: b.top - a.top - box.clientTop + box.scrollTop, w: b.width, h: b.height }; };
  const skin = el => { const c = getComputedStyle(el); return { el, bg: c.backgroundColor, shadow: c.boxShadow, round: c.borderRadius }; };
  function run(box, from, on, look) {
    const to = spot(box, on);
    if (!to.w || (from.x === to.x && from.y === to.y) || look.bg === "rgba(0, 0, 0, 0)") return;
    box.querySelector(":scope > .glide")?.remove();
    const i = document.createElement("i"); i.className = "glide"; i.dataset.live = "";
    i.style.cssText = `background:${look.bg};box-shadow:${look.shadow};border-radius:${look.round}`;
    const at = p => ({ transform: `translate(${p.x}px,${p.y}px)`, width: p.w + "px", height: p.h + "px" });
    const x = Math.min(from.x, to.x), y = Math.min(from.y, to.y), far = from.x !== to.x;
    // 中途：前沿先到，后沿还在路上
    const mid = far ? { x: to.x > from.x ? from.x + (to.x - from.x) * .55 : x, y: to.y, w: Math.abs(to.x - from.x) * .45 + to.w, h: to.h }
      : { x: to.x, y: to.y > from.y ? from.y + (to.y - from.y) * .55 : y, w: to.w, h: Math.abs(to.y - from.y) * .45 + to.h };
    if (getComputedStyle(box).position === "static") box.style.position = "relative";
    box.prepend(i);
    i.animate([{ ...at(from), easing: "ease-out" }, { ...at(mid), offset: .34, easing: OUT }, at(to)], { duration: 300 }).onfinish = () => i.remove();
    const bare = { backgroundColor: "transparent", boxShadow: "none" };
    for (const x of [on, look.el]) if (x.isConnected) x.animate([bare, bare], 300); // 底色只留滑动的这一块
  }
  document.addEventListener("click", e => {
    const box = e.target.closest(BOX), hit = e.target.closest("button, a");
    if (!box || !hit || !box.contains(hit) || still.matches) return;
    const old = box.querySelector(":scope > .on, :scope > .nav.on"); if (!old || old === hit) return;
    const from = spot(box, old), name = nameOf(box), was = old.textContent, worn = skin(old); // 样子要趁换之前记下：换的瞬间颜色还在过渡
    let n = 0;
    const look = () => { // 点完页面可能整块重画，找到同一组里新的选中项再动
      const b = box.isConnected ? box : all(BOX).find(x => nameOf(x) === name), on = b?.querySelector(":scope > .on");
      if (on && on.textContent !== was) return run(b, from, on, worn);
      if (n++ < 40) requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  }, true);

  // ---------- 侧栏图标：选中时各自演一下 ----------
  const ICON = {
    log: [{ rotate: "0deg" }, { rotate: "-28deg", offset: .3 }, { rotate: "14deg", offset: .65 }, { rotate: "0deg" }],
    base: [{ translate: "0 0" }, { translate: "0 -4px", scale: "1.04 1.06", offset: .35 }, { translate: "0 0", scale: "1.1 .9", offset: .65 }, { translate: "0 0", scale: "1 1" }],
    report: [{ scale: "1 .35" }, { scale: "1 1.16", offset: .55 }, { scale: "1 1" }],
    focus: [{ scale: "1 .5" }, { scale: "1 1.22", offset: .35 }, { scale: "1 .84", offset: .65 }, { scale: "1 1" }],
    batch: [{ transform: "skewX(0)" }, { transform: "skewX(-11deg) scaleY(.94)", offset: .4 }, { transform: "skewX(0)" }],
    memory: [{ rotate: "0deg", scale: "1" }, { rotate: "50deg", scale: "1.2", offset: .5 }, { rotate: "72deg", scale: "1" }],
    settings: [{ rotate: "0deg" }, { rotate: "60deg" }]
  };
  document.addEventListener("click", e => {
    const nav = e.target.closest(".rail .nav"), svg = nav?.querySelector("svg"), act = ICON[nav?.dataset.page];
    if (!svg || !act || still.matches || nav.classList.contains("on")) return;
    svg.style.transformOrigin = /report|batch/.test(nav.dataset.page) ? "50% 85%" : "50% 50%";
    svg.animate(act, { duration: 460, easing: OUT });
  });

  // ---------- 弹层：从点的那个按钮长出来，里面的项依次到位；收起更快 ----------
  let tap = { x: innerWidth / 2, y: innerHeight / 2 };
  document.addEventListener("pointerdown", e => {
    const r = e.target.closest?.("button, a, [data-bmenu], .mate")?.getBoundingClientRect();
    tap = r && r.width < 400 ? { x: r.left + Math.min(r.width / 2, 40), y: r.top + r.height / 2 } : { x: e.clientX, y: e.clientY };
  }, true);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const ghosts = new WeakSet();
  function grow(p) {
    const r = p.getBoundingClientRect(); if (!r.width) return;
    p.style.transformOrigin = `${clamp(tap.x - r.left, 0, r.width)}px ${tap.y < r.top + r.height / 2 ? 0 : r.height}px`;
    p.animate([{ opacity: 0, transform: `translateY(${tap.y < r.top + r.height / 2 ? -5 : 5}px) scale(.94)` }, { opacity: 1, offset: .5 }, { opacity: 1, transform: "none" }], { duration: 210, easing: OUT });
    all(".dd-it, .dd-g, .qc-act > *", p).slice(0, 12).forEach((x, i) => x.animate([{ opacity: 0, transform: "translateY(-6px)" }, { opacity: 1, transform: "none" }], { duration: 190, delay: 20 + Math.min(i * 16, 110), easing: OUT, fill: "backwards" }));
  }
  function fade(node) { // 已经被移走的弹层：留个影子淡出去，不占位置也点不到
    ghosts.add(node); node.removeAttribute("id"); for (const x of all("[id]", node)) x.removeAttribute("id");
    node.inert = true; node.style.pointerEvents = "none";
    for (const x of [node, ...node.children]) x.style.animation = "none"; // 别把进场再演一遍
    document.body.append(node);
    for (const x of all("*", node)) if (x._top) x.scrollTop = x._top;
    const go = node.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: node.matches(".pop") ? "scale(.97)" : "none" }], { duration: 120, easing: "ease-in", fill: "forwards" });
    go.onfinish = go.oncancel = () => node.remove();
  }
  document.addEventListener("scroll", e => { if (e.target.closest?.(".pop, .sheet-bg")) e.target._top = e.target.scrollTop; }, { capture: true, passive: true });
  const isPop = n => n.nodeType === 1 && n.matches(".pop, .sheet-bg");
  const watch = new MutationObserver(list => {
    if (still.matches) return;
    const added = list.flatMap(m => [...m.addedNodes]).filter(n => isPop(n) && !ghosts.has(n) && n.isConnected), gone = list.flatMap(m => [...m.removedNodes]).filter(n => isPop(n) && !ghosts.has(n) && !n.isConnected);
    for (const n of added) if (n.matches(".pop")) grow(n);
    if (!added.length) for (const n of gone.slice(-1)) fade(n); // 换成另一个弹层时不留影子
  });
  watch.observe(document.body, { childList: true });
  watch.observe(document.getElementById("layer"), { childList: true });

  // ---------- 基地卡片：光跟着鼠标走，立绘和小人错开一点，有前后层次 ----------
  let card = null, frame = 0, at = null;
  const leave = () => { if (!card) return; card.classList.remove("near"); for (const k of ["--px", "--py"]) card.style.removeProperty(k); const f = card.querySelector("ab-fig"); f?.act?.("", 0); card = null; };
  document.addEventListener("pointermove", e => {
    if (e.pointerType === "touch") return;
    const c = e.target.closest?.(".fa");
    if (c !== card) {
      leave(); card = c;
      const f = c?.querySelector("ab-fig"); if (f && /^(off|idle)$/.test(f.getAttribute("mood"))) f.act("hello", 1e9); // 歇着的人抬头看你一眼
    }
    if (!card || still.matches) return;
    at = e;
    frame ||= requestAnimationFrame(() => {
      frame = 0; if (!card) return;
      const r = card.getBoundingClientRect(), x = at.clientX - r.left, y = at.clientY - r.top, s = card.style;
      s.setProperty("--mx", x.toFixed(0) + "px"); s.setProperty("--my", y.toFixed(0) + "px");
      s.setProperty("--px", (x / r.width - .5).toFixed(3)); s.setProperty("--py", (y / r.height - .5).toFixed(3));
      card.classList.add("near");
    });
  }, { passive: true });
  document.documentElement.addEventListener("pointerleave", leave);

  // 换强度：小人蹦一下；调到最高档，卡片上扫过一道光
  document.addEventListener("click", e => {
    const b = e.target.closest(".fa [data-eff]"); if (!b || b.classList.contains("on")) return;
    const c = b.closest(".fa"), f = c.querySelector("ab-fig"), top = !b.nextElementSibling;
    f?.act?.("done", 2600);
    if (still.matches) return;
    f?.animate([{ transform: "none" }, { transform: "translateY(3px) scale(1.03,.96)", offset: .16 }, { transform: `translateY(${top ? -12 : -7}px) scale(.98,1.03)`, offset: .45 }, { transform: "translateY(0) scale(1.02,.98)", offset: .75 }, { transform: "none" }], { duration: top ? 560 : 440, easing: "ease-out" });
    if (!top) return;
    c.querySelector(":scope > .sweep")?.remove();
    const i = document.createElement("i"); i.className = "sweep"; i.dataset.live = ""; c.append(i);
    i.animate([{ transform: "translateX(-60%)", opacity: 0 }, { opacity: 1, offset: .25 }, { opacity: 1, offset: .7 }, { transform: "translateX(60%)", opacity: 0 }], { duration: 760, easing: "cubic-bezier(.4,0,.2,1)" }).onfinish = () => i.remove();
  }, true);

  // ---------- 进场：换页时内容依次落位 ----------
  function enter(list, step = 26) {
    if (still.matches || document.hidden) return;
    list.slice(0, 12).forEach((x, i) => x.animate([{ opacity: 0, transform: "translateY(10px)" }, { opacity: 1, transform: "none" }], { duration: 280, delay: i * step, easing: OUT, fill: "backwards" }));
  }
  window.ABMotion = { enter };
})();
