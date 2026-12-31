// 不连接真实工单。迅速切换任务长度，在前一段伸缩动画结束前继续推状态。
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");
const ui = path.resolve(__dirname, "../ui");

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
  try {
    const p = await browser.newPage({ viewport: { width: 1160, height: 660 }, locale: "zh-CN" });
    const errors = [], requests = [];
    let completed = false;
    p.on("pageerror", e => errors.push(e.message));
    await p.route("**/*", route => {
      const u = new URL(route.request().url()), file = u.pathname.slice(1);
      if (u.origin !== "http://hud.test" || file.includes("..")) return route.abort();
      if (file === "api/desk/overview") {
        requests.push([u.searchParams.get("hud"),u.searchParams.get("rev")]);
        if (completed) return route.fulfill({ json:{rev:"2",jobs:[{id:"test",end:Date.now()/1000+5,state:"replied",agent:"codex",task:"交付"}]} });
        return route.fulfill({ json: u.searchParams.get("rev") === "1" ? { rev: "1" } : { rev: "1", jobs: [] } });
      }
      if (file === "api/hudlog") errors.push(u.search);
      return file.startsWith("api/") ? route.fulfill({ json: { jobs: [], categories: [] } })
        : route.fulfill({ path: path.join(ui, file) });
    });
    await p.addInitScript(() => {
      window.counts = { bytes: 0, cancels: 0, retained: 0, styles: 0, glass: 0 };
      const html = Object.getOwnPropertyDescriptor(Element.prototype, "outerHTML");
      Object.defineProperty(Element.prototype, "outerHTML", { ...html, get() {
        const result = html.get.call(this);
        if (this.matches(".strip,.team")) counts.bytes += result.length;
        return result;
      }});
      const cancel = Animation.prototype.cancel;
      Animation.prototype.cancel = function () {
        if (this.effect?.target?.matches(".strip,.team")) {
          counts.cancels++;
          if (this.onfinish) counts.retained++;
        }
        return cancel.call(this);
      };
      const style = window.getComputedStyle;
      window.getComputedStyle = (...args) => { counts.styles++; return style(...args); };
      window.__TAURI__ = { core: { invoke: async cmd => {
        if (cmd === "hud_glass") counts.glass++;
        if (cmd === "hud_material") return true;
      }}};
      window.EventSource = class {
        constructor() {
          window.feed = (text, team = false, running = [], dock = "top") => this.onmessage({data: JSON.stringify({
            lead: "codex", settings: { lang: "zh", hud: { enabled: true, dock, view: "avatar", material: "glass" }},
            agents: [{id: "codex", name: "GPT", foreground: true, state: "working", acts: [{plain: text}],
              avatar: "assets/avatars/v2-gpt.png", place: "office", color: "#ac8"}],
            offices: team ? [{id:"demo",agent:"codex",name:"测试组",groups:[{id:"g",active:true,dispatched:true,members:["codex"]}]}] : [],
            rooms: [], running, recent: [], art: {}, desk: {alerts: [], mode: "free"}, join_ask: []
          })});
        }
      };
    });
    await p.goto("http://hud.test/hud.html");
    await p.evaluate(() => feed("开始"));
    await p.waitForSelector(".strip > .hum");
    await p.waitForTimeout(800);
    const data = await p.evaluate(async () => {
      const next = () => new Promise(resolve => requestAnimationFrame(resolve));
      const orb = document.querySelector(".sess.live .orb");
      const begin = orb.getAnimations()[0].currentTime;
      for (let i=0; i<100; i++) {
        feed(i % 2 ? "查看" : "正在查看第十七组工单的进度和交付信息");
        if (i % 5 === 0) await next();
      }
      const progressed = orb === document.querySelector(".sess.live .orb") && orb.getAnimations()[0].currentTime > begin;
      const worker = document.querySelector(".strip > .hum");
      feed("转交", true);
      await new Promise(resolve => setTimeout(resolve, 450));
      feed("查看");
      const leaving = !!document.querySelector(".team[data-live]");
      if (document.querySelectorAll(".strip > .hum").length !== 1 ||
          worker !== document.querySelector(".strip > .hum")) throw Error("重复创建微光层");
      await new Promise(resolve => setTimeout(resolve, 800));
      const before = counts.styles;
      for (let i=0; i<20; i++) {feed("查看"); await next();}
      return {...counts, stableReads: counts.styles-before, progressed, leaving,
        leftovers: document.querySelectorAll(".gliding,.team[data-live]").length};
    });
    console.log(data);
    assert.deepEqual(errors, []);
    assert(data.glass > 0 && data.cancels > 0 && data.progressed && data.leaving);
    assert.equal(data.leftovers, 0);
    assert.equal(data.bytes, 0, "伸缩时不应序列化整条玻璃和内嵌微光图");
    assert.equal(data.retained, 0, "取消动画之前必须解除上一帧回调");
    assert(data.stableReads < 20, "稳定状态不应连续逐帧重查样式");
    // 只变更模拟时钟，不等待一小时。每个切换点检查可见秒位、文本和光波取样。
    const clocks = await p.evaluate(() => {
      const now = Date.now;
      try {
        const start = now() / 1000;
        const result = [];
        for (const [sec, dock] of [[8,"top"],[59,"top"],[60,"top"],[3599,"top"],[3627,"top"],[325,"left"],[3601,"left"]]) {
          Date.now = () => (start + sec + 0.1) * 1000;
          feed("进度", false, [{id:"test",agent:"codex",subject:"进度",start}], dock);
          const e = document.querySelector("#pill .clock");
          const column = e.querySelector(".clock-strip");
          if (column) {
            const y = new DOMMatrix(getComputedStyle(column).transform).m42;
            const value = column.dataset.rows.split("\n")[Math.round(-y * 60 / column.offsetHeight)];
            if (Math.abs(column.offsetHeight/60 - column.parentElement.getBoundingClientRect().height) > 1 || value !== e.textContent.slice(-2) ||
                e.getAttribute("aria-label") !== e.textContent) throw Error("秒数与计时不符");
          }
          const host = document.querySelector(".said");
          const pic = ABWave.take(host.closest(".strip"), host);
          if (!pic?.canvas.width || host.classList.contains("capturing")) throw Error("光波快照未收尾");
          result.push(e.textContent);
        }
        return result;
      } finally { Date.now = now; }
    });
    assert.deepEqual(clocks, ["0:08","0:59","1:00","59:59","1:00:27","5:25","60分"]);
    await p.waitForTimeout(250);
    assert.deepEqual(requests[0], ["1",""]);
    assert.deepEqual(requests.at(-1), ["1","1"]);
    completed = true;
    await p.evaluate(() => feed("完成"));
    await p.waitForSelector("#pill .news .ok");
    assert.deepEqual(errors, []);
    console.log("PASS 计时进位、侧边布局、光波快照、增量轮询和交付提醒");
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
