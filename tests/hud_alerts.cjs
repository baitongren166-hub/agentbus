// Unit of observation: actual HUD receiving the same state repeatedly over /api/events.
// NODE_PATH=<.../node_modules> CHROME_PATH=<...> node tests/hud_alerts.cjs
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const ui = path.resolve(__dirname, "../ui");
const url = "http://hud.test/hud.html";
(async () => {
  const browser = await chromium.launch({
    headless:true, executablePath:process.env.CHROME_PATH || undefined,
    args:["--disable-background-networking","--disable-component-update","--disable-sync"]
  });
  try {
    const p = await browser.newPage({viewport:{width:1210,height:800},locale:"zh-CN",reducedMotion:"reduce"});
    p.setDefaultTimeout(3000);
    let alerts=[];
    const focusStats={
      period:"hour",prefs:{enabled:true,paused:false,mode:"free",custom:{},exclude:[],idle:180,retention:14,backlog:0},total:2748,focused:0,
      work:679,longest_single:131,longest:133,rechecks:3,overlap:800,threshold:180,
      by:{"沟通":1704,"AI":679,"浏览":294,"其他":71},mix:{"沟通":1704,"AI":679,"浏览":294,"其他":71},
      effective:{seconds:679,total:2748,span:3600,away:852,longest:133},
      fragmentation:{interruptions:12,project_changes:2,app_changes:158,session_changes:4,handoffs:9,total:14},
      control:{observed_projects:2,unassigned:85,available:true,dispatched:6,waiting:2,running:1,failed:0,changes:0,parallel_projects:1,queued:0},
      switches:158,peak:1,hints:[],apps:[],usage:{},
      bars:Array.from({length:60},(_,i)=>({t:1800000000+i*60,end:1800000060+i*60,by:{},
        mix:i<14?{}:i%4===1?{"AI":50,"沟通":10}:i%6===3?{"浏览":35,"沟通":25}:{"沟通":60},
        peak:1,switches:1,waiting:0,working:0,review:0}))
    };
    for(const b of focusStats.bars){b.by=b.mix;b.breaks=b.t%120===0?1:0;}
    const writes=[],errors=[];
    p.on("pageerror", e=>errors.push(e.stack));
    await p.route("**/*", r=>{
      const u=new URL(r.request().url()), file=u.pathname.slice(1);
      if (u.origin!==new URL(url).origin || file.includes("..")) return r.abort();
      if (r.request().method()!=="GET") { writes.push(file); return r.abort(); }
      if (file==="api/client-icon/perplexity.png") return r.fulfill({path:process.env.CLIENT_ICON||path.join(ui,"assets/app-icon-128.png")});
      if (file.startsWith("api/")) {
        if (file==="api/desk/capsule") return r.fulfill({json:{enabled:true,paused:false,total:focusStats.total,span:3600,away:852,work:focusStats.work,
          breaks:focusStats.fragmentation.total,waiting:focusStats.control.waiting,work_bins:focusStats.bars.map(b=>b.by)}});
        if (file==="api/desk/activity") return r.fulfill({json:focusStats});
        if (file==="api/desk/overview") return r.fulfill({json:{
          jobs:[{id:"demo-29",task:"测试工单",agent:"codex",state:"running",project:"演练",start:Date.now()/1000},
                {id:"demo-other",task:"另一张测试工单",agent:"zcode",state:"running",project:"演练",start:Date.now()/1000}],
          groups:[],alerts,holds:[{k:"legacy",msg:"旧版状态"}],mode:"free"
        }});
        return r.fulfill({json:{enabled:false,items:[]}});
      }
      return r.fulfill({path:path.join(ui,file)}).catch(()=>r.abort());
    });
    await p.addInitScript(()=>{
      window.EventSource=class { constructor(){ window.feed=s=>this.onmessage({data:JSON.stringify(s)}); } };
    });
    await p.clock.install({time:new Date("2026-12-29T08:26:00Z")});
    await p.goto(url);
    await p.clock.pauseAt(new Date("2026-12-29T08:26:05Z"));
    const state={
      lead:"codex", settings:{lang:"zh",hud:{enabled:true,focus:false,notify_done:true,dock:"top",view:"avatar"}},
      agents:[{id:"codex",name:"GPT",state:"off",foreground:true,avatar:"assets/avatars/v2-gpt.png",color:"#ac8",place:"office",acts:[]}],
      art:{},offices:[],rooms:[],running:[],recent:[],join_ask:[{agent:"codex",conv:"demo",cwd:"/tmp/codex"}],
      desk:{alerts:[],holds:[],mode:"free"}
    };
    const feed=async (...notes)=>{
      state.desk.alerts=alerts=notes;
      await p.evaluate(s=>window.feed(s),state);
      assert.deepEqual(errors,[]);
    };
    const now=()=>p.evaluate(()=>Date.now()/1000);
    const alert=async (seq,code=429)=>({seq,id:"demo-"+seq,t:await now(),type:"health",text:"codex-2 · 连续 3 次请求失败（"+code+"），请检查网络、服务或账号。"});
    const toast=p.locator(".dk-toast.dk-bad:visible");
    const visible=async (expected,desc)=>assert.equal(await toast.count(),expected?1:0,desc);
    await feed();
    const popup=p.locator(".ocx-popup:visible");
    const signal=p.locator("[data-ocx]:visible, .sess [data-ocx] .sd:visible");
    const size=async ()=>p.locator("#island").evaluate(el=>[el.offsetWidth,el.offsetHeight]);
    const updateCode=async(code,stale=false)=>{
      state.desk.ocx=code==null?null:{code,at:await now()*1000,stale};
      await feed();await p.clock.runFor(550);
    };
    const quiet=async label=>{
      assert.equal(await popup.count(),0,label);
      assert.equal(await signal.count(),0,label);
      assert.equal(await p.locator(".ocx-code").count(),0,"no numbers over the avatar");
    };
    // 先等弹出动画走完再量位置：假时钟管不到 CSS 动画
    const clearOfControls=async()=>assert(await popup.evaluate(async el=>{
      await Promise.all([el,...document.querySelectorAll(".peek-wing")].flatMap(x=>x.getAnimations()).map(a=>a.finished.catch(()=>{})));
      const b=el.getBoundingClientRect();
      const apart=other=>{
        const r=other.getBoundingClientRect();
        return !r.width||!r.height||b.left>=r.right-1||b.top>=r.bottom-1||b.right<=r.left+1||b.bottom<=r.top+1;
      };
      return b.left>=0&&b.right<=innerWidth&&b.top>=0&&b.bottom<=innerHeight&&el.scrollWidth<=el.clientWidth+1&&
        [...document.querySelectorAll("#island,.peek-wing.in")].every(apart);
    }),"popup clear of the HUD and hover controls");
    const status=async(code,stale=false)=>{
      await updateCode(code,stale);
      if(!code||code<400||stale){await quiet("success, absent or old result");return;}
      assert.equal(await signal.count(),1,"one GPT error signal");
      assert.equal(await signal.getAttribute("data-ocx"),code>=500?"error":"warn");
      assert.equal(await popup.count(),1,"one short error popup");
      assert.equal(await popup.textContent(),String(code));
      assert.equal(await popup.getAttribute("data-tone"),code>=500?"error":"warn");
      assert.equal(await p.locator(".dk-toast:visible").count(),0,"not a three-failure alert");
      await clearOfControls();
    };
    await quiet("missing status");
    await p.clock.runFor(550);
    const before=await size();
    for(const code of [200,429,502,503,200,204,302,null]){
      await status(code);assert.deepEqual(await size(),before);
    }
    await status(503,true);
    await status(429);
    for(let i=0;i<4;i++){await p.clock.runFor(1000);await feed();}
    assert.equal(await popup.count(),0,"auto-hide after four seconds");
    assert.equal(await signal.count(),1,"fault remains on dot");
    await updateCode(429);
    assert.equal(await popup.count(),0,"no repeated error spam");
    await p.reload();await feed();
    assert.equal(await popup.count(),0,"no replay after reloading");
    assert.equal(await signal.count(),1);
    await status(503);await status(200);
    console.log("PASS hidden success, timed incident, changes and recovery without resizes or duplicate notifications");
    state.desk.ocx={code:429,at:await now()*1000-119000,stale:false};
    await feed();await p.clock.runFor(1400);
    await quiet("offline stale result clears without an SSE event");
    await status(200);
    const n=await alert(23);
    await feed(n);
    await visible(true,"fresh error");
    assert.match(await toast.innerText(),/429/);
    for(let i=0;i<5;i++){ await p.clock.runFor(1000); await feed(n); }
    await visible(true,"remains readable for five seconds");
    await p.clock.runFor(1100);
    await visible(false,"must hide after 6s even with no new events");
    await feed(n);
    await visible(false,"repeated SSE should not replay");
    assert.equal(await p.locator("#ask [data-join]").count(),2);
    assert.equal(await p.locator("body.dk-notify").count(),0);
    console.log("PASS timed auto-hide, state replay, join prompt remains");
    const hit=async selector=>{
      const el=p.locator(selector).first();
      const [x,y]=await el.evaluate(e=>{
        const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
        if(!r.width||!r.height||!e.contains(document.elementFromPoint(x,y))) throw Error("not clickable: "+e.className);
        return [x,y];
      });
      await p.mouse.click(x,y);
      assert.deepEqual(errors,[]);
    };
    const show=async (n,...rest)=>{ await feed(n,...rest);await p.clock.runFor(550);await visible(true,"fresh event "+n.seq); };
    const b=await alert(24,502);
    await show(b,n);
    await hit(".dk-toast-close");
    await visible(false,"close immediately");
    assert.equal(await p.locator("#island.open").count(),0);
    await feed(b,n);await feed(n);
    await visible(false,"neither dismissed nor older alert reappears");
    await p.reload();
    await feed(b,n);
    await visible(false,"reload does not replay dismissed alerts");
    await feed({...b,seq:25,t:await now()-600});
    await visible(false,"old alerts on reconnect");
    console.log("PASS manual dismiss, two pending alerts, reload, stale state");
    state.settings.hud.focus=true;state.settings.hud.notify_done=false;
    const c=await alert(26,503);
    await show(c,n);
    await p.clock.runFor(4500);
    const d=await alert(27,429);
    await show(d,c,n);
    await p.clock.runFor(1050);
    assert.match(await toast.innerText(),/429/);
    await feed(c,n);
    await visible(false,"early resolution cancels toast");
    await feed({type:"final",seq:28,t:await now(),text:"已完成"});
    assert.equal(await p.locator(".dk-toast:visible").count(),0);
    console.log("PASS focus mode, new incident gets its own 6s, cleared incident");
    state.settings.hud.focus=false;state.settings.hud.notify_done=true;
    const e=await alert(29);
    await show(e);
    await hit(".dk-toast-text");
    await p.clock.runFor(600);
    assert.equal(await p.locator("#island.open #desk-root[data-screen=desk]").count(),1);
    await visible(false,"workbench does not overlay alert");
    await p.locator(".dk-banner.dk-bad").waitFor();
    await quiet("normal workbench");
    state.desk.ocx={code:429,at:await now()*1000,stale:false};
    await feed(e);
    assert.equal(await p.locator(".dk-person [data-ocx]").count(),1);
    for(const [job,agent,n] of [["demo-other","zcode",0],["demo-29","codex",1]]) {
      await p.locator(`.dk-job[data-v="${job}"]`).click();
      await p.locator("#desk-root[data-agent="+agent+"]").waitFor();
      assert.equal(await signal.count(),n,"status only on selected GPT job, even without a new event");
    }
    console.log("PASS expanded workbench status follows selected job and live snapshots");
    // Feed status to the actual workbench with the same worker on multiple jobs.
    await p.locator("#desk-root[data-job=demo-29]").waitFor();
    state.desk.ocxSessions={lanes:[
      {agent:"codex",via:"desktop",key:"desktop",code:429,at:await now()*1000},
      {agent:"codex",via:"cli",job:"demo-29",key:"job29",code:200,at:await now()*1000},
      {agent:"codex",via:"cli",job:"another-job",key:"other",code:503,at:await now()*1000}
    ],unmatched:[]};
    await feed(e);await p.clock.runFor(280);
    assert.equal(await p.locator(".dk-person [data-ocx]").count(),0,"workbench does not borrow another job or desktop fault");
    state.desk.ocxSessions.lanes[1].code=502;
    await feed(e);await p.clock.runFor(260);
    assert.equal(await p.locator(".dk-person [data-fault-code='502']").count(),1);
    await p.locator('.dk-job[data-v="demo-other"]').click();
    await p.locator("#desk-root[data-agent=zcode]").waitFor();
    assert.equal(await p.locator(".dk-person [data-ocx]").count(),0);
    await p.locator('.dk-job[data-v="demo-29"]').click();
    await p.locator("#desk-root[data-job=demo-29]").waitFor();
    assert.equal(await p.locator(".dk-person [data-fault-code='502']").count(),1);
    delete state.desk.ocxSessions;
    await feed(e);
    console.log("PASS workbench follows exact job identity even with other GPT faults on the same agent");

    assert.match(await p.locator(".dk-banner.dk-bad").innerText(),/429/);
    assert.equal(await p.locator("[data-dk=holds],[data-dk=release]").count(),0);
    await p.clock.runFor(8200);
    await p.locator(".dk-banner.dk-bad").waitFor({state:"hidden"});
    console.log("PASS advisory banner expires; no lock or release controls");
    await feed(await alert(30));
    await hit("[data-close]");
    await visible(false,"no repeat after leaving workbench");
    await p.clock.runFor(600);
    await hit("#pill");await p.clock.runFor(600);
    await hit("[data-tab=crew]");await p.clock.runFor(600);
    await quiet("overview");
    assert(!await p.locator(".ph .tt").textContent().then(t=>t.includes("办公室")),"configured lead alone is not an office");
    const openFocus=async()=>{
      await p.locator("#pill").hover();await p.clock.runFor(700);
      await hit("[data-capsule]");await p.clock.runFor(400);
    };
    await hit("[data-close]");await p.clock.runFor(500);
    await openFocus();
    const tip=p.locator(".ac-tip span:visible");
    await tip.waitFor();
    assert.equal(await p.locator(".ac-dial strong").innerText(),"19%");
    assert.match(await p.locator(".ac-clock").innerText(),/11分19秒/);
    assert.match(await p.locator(".ac-flow").innerText(),/14/);
    assert.match(await p.locator(".ac-control").innerText(),/2/);
    assert.match(await p.locator(".ac-dial").innerText(),/有效工作/);
    assert.doesNotMatch(await p.locator(".ac-view").innerText(),/3 分钟|短时 AI|专注占比/);
    await hit(".ac-flow");
    assert(await p.locator(".ac-ray .ac-breaks").count()>0,"breaks drawn on the dial");
    await hit(".ac-tip");
    const how=await p.locator(".ac-guide").innerText();
    for(const s of ["11分19秒","45分48秒","158 次","同一项目","2 单","未归属"]) assert(how.includes(s),s+" in guide");
    await p.keyboard.press("Escape");await p.clock.runFor(300);
    focusStats.unavailable=true;focusStats.status="前台采样已中断";
    await openFocus();
    await p.locator(".ac-clock").waitFor();
    assert.equal(await p.locator(".ac-clock").innerText(),"—");
    assert.equal(await p.locator(".ac-dial strong").innerText(),"—");
    await p.keyboard.press("Escape");await p.clock.runFor(300);
    focusStats.unavailable=false;focusStats.status="";focusStats.longest_single=0;focusStats.work=0;focusStats.effective.seconds=0;
    await openFocus();
    await tip.waitFor();assert.match(await tip.innerText(),/没有创作或 AI 应用/);
    await p.keyboard.press("Escape");await p.clock.runFor(300);
    focusStats.work=focusStats.effective.seconds=679;
    console.log("PASS active time, project-aware breaks, review control, no threshold and no misleading zero");
    const f=await alert(31,502);
    await show(f);
    assert.equal(await p.locator(".dk-urgent:visible").count(),1);
    await hit(".dk-toast-close");
    await visible(false,"close urgent in expanded panel");
    assert.equal(await p.locator("#island.open [data-tab=crew].on").count(),1);
    const g=await alert(32,503);
    await show(g);
    await p.clock.runFor(5600);
    await visible(false,"expanded auto-hide");
    await feed(g,f);await hit("[data-close]");await feed(g,f);
    await visible(false,"collapse is not a new incident");
    console.log("PASS jumps to desk, no repeat when closing desk, expanded timeout and close");
    state.join_ask=[];
    for (const [i,dock] of ["left","right","bottom","top"].entries()) {
      state.settings.hud.dock=dock;
      await status([502,200,503,429][i]);
      const fresh=await alert(33+i);
      await show(fresh);
      await hit(".dk-toast-close");
      await visible(false,"dismiss while docked "+dock);
    }
    const ok={type:"final",seq:37,id:"normal",text:"四张图已完成",t:await now()};
    await feed(ok,n);
    await p.clock.runFor(6500);
    assert.equal(await p.locator(".dk-toast:visible").count(),1);
    await visible(false,"normal notice style");
    await p.clock.runFor(4100);
    assert.equal(await p.locator(".dk-toast:visible").count(),0);
    console.log("PASS all dock positions, 10.5s regular notice, zero API writes");
    state.settings.hud.dock="top"; state.settings.hud.focus=true;
    state.running=[{id:"demo",agent:"codex",start:await now(),task:"检查",brief:"检查交付文件",live:{text:"2.4k"}}];
    await status(null);
    state.agents[0].state="working";state.agents[0].active_via=["desktop"];
    await status(200);
    const normalSize=await size();
    for(const code of [200,429,502,503]){
      await status(code);
      assert.deepEqual(await size(),normalSize,"normal pill dimensions must remain identical");
    }
    console.log("PASS unchanged pill size with or without request failures",normalSize.join("x"));
    await status(200);
    const orbit=p.locator("#pill .client-face[data-client=codex] .dot-orbit");
    const dot=orbit.locator(".sd").first();
    const color=()=>dot.evaluate(el=>getComputedStyle(el).backgroundColor);
    assert.equal(await color(),"rgb(61, 220, 132)");
    const nativeHover=async enter=>p.evaluate(on=>{
      const r=document.querySelector("#island").getBoundingClientRect();
      window.__hudHover(on?r.x+r.width/2:-10,on?r.y+r.height/2:-10);
    },enter);
    for(const [i,edge] of ["top","left","right","bottom","float"].entries()){
      state.settings.hud.dock=edge;await status(i%2?429:502);
      const dims=await size(),side=edge==="left"||edge==="right";
      await p.setViewportSize({width:dims[0]+(side?206:400),height:dims[1]+(side?28:18)});
      await nativeHover(true);await p.clock.runFor(650);
      await p.locator("#focus-peek.in").waitFor();
      assert(await p.locator("#focus-peek").evaluate(w=>{
        const r=w.getBoundingClientRect(),i=document.querySelector("#island").getBoundingClientRect();
        return r.left>=0&&r.right<=innerWidth&&(r.right<=i.left||r.left>=i.right);
      }),"hover capsule clear of "+edge+" HUD");
      await clearOfControls();
      await nativeHover(false);await p.clock.runFor(550);
      await clearOfControls();
      await p.setViewportSize({width:1210,height:800});
    }
    state.settings.hud.dock="top";await status(200);
    console.log("PASS hover wings, floating window and four native dock sizes");
    // Three live conversations sharing a face. Success never swallows a different incident.
    const lanes = [{agent:"codex",via:"desktop",key:"a"},{agent:"codex",via:"desktop",key:"b"},
                   {agent:"codex",via:"cli",key:"c",job:"demo"}];
    const sessions=async(codes,extra=[])=>{
      const at=await now()*1000;
      state.desk.ocxSessions={lanes:codes.map((code,i)=>({...lanes[i],at,code})),unmatched:extra};
      state.desk.ocx={code:200,at,stale:false}; // intentionally inconsistent legacy fallback
      await feed(); await p.clock.runFor(260);
      assert.deepEqual(errors,[]);
    };
    const track=p.locator('#pill [data-client="codex"] > .sess');
    const colors=()=>track.locator(".sd").evaluateAll(dots=>dots.map(x=>[x.classList.contains("hollow")?"cli":"desktop",x.closest("[data-ocx]")?.dataset.ocx||"ok"]));
    const green="ok", red="error", yellow="warn";
    // 一个会话一颗，挨着排开、不叠、不转，桌面端在前
    const checkCluster = async channels=>{
      await p.waitForTimeout(400);
      const result=await track.evaluate(el=>{
        const dots=[...el.querySelectorAll(".sd")],box=dots.map(x=>x.getBoundingClientRect());
        const gaps=box.slice(1).map((r,i)=>Math.hypot(r.x-box[i].x,r.y-box[i].y)/r.width);
        return {gaps,spins:el.getAnimations({subtree:true}).filter(a=>a.animationName==="spin").length,channels:dots.map(d=>d.classList.contains("hollow")?"cli":"desktop")};
      });
      assert.deepEqual(result.channels,channels);
      assert.equal(result.spins,0);
      assert(result.gaps.every(g=>g>.8),"beads do not pile up "+JSON.stringify(result));
    };
    await p.emulateMedia({reducedMotion:"no-preference"});
    await sessions([200,200]);
    await checkCluster(["desktop","desktop"]);
    const healthySlots=async routes=>{
      const at=await now()*1000;
      state.desk.ocxSessions.lanes=routes.map((via,i)=>({via,key:"order"+i,agent:"codex",at,code:200}));
      await feed();await p.clock.runFor(260);
    };
    await healthySlots(["cli","desktop"]);
    await checkCluster(["desktop","cli"]);
    await healthySlots(["cli","cli"]);
    await checkCluster(["cli","cli"]);
    await healthySlots(["desktop","cli","desktop","cli","desktop","cli"]);
    await checkCluster(["desktop","desktop","desktop","cli","cli","cli"]);
    await sessions([200,200,200]);
    await checkCluster(["desktop","desktop","cli"]);
    await p.emulateMedia({reducedMotion:"reduce"});
    console.log("PASS adjacent session dots, desktop first, no pile-up, no spinning");

    await sessions([429,200,200]);
    assert.equal(await popup.count(),1,"a single fault under concurrent success still pops up");
    assert.equal(await popup.textContent(),"429");
    assert.deepEqual(await colors(),[["desktop",yellow],["desktop",green],["cli",green]]);
    assert.deepEqual(await size(),normalSize);
    await p.clock.runFor(4100);
    await sessions([429,200,200]);
    assert.equal(await popup.count(),0,"retries do not extend popup");
    await sessions([429,200,502]);
    assert.equal(await popup.textContent(),"502");
    assert.deepEqual(await colors(),[["desktop",yellow],["desktop",green],["cli",red]]);
    await sessions([429,200,200]);
    assert.equal(await signal.count(),1);
    await sessions([429,429,200]);
    assert.equal(await popup.textContent(),"429","a second lane generates its own fault");
    await p.emulateMedia({reducedMotion:"no-preference"});
    await sessions([429,429,503]);
    assert.equal(await signal.count(),3);
    await checkCluster(["desktop","desktop","cli"]);
    assert.deepEqual(await colors(),[["desktop",yellow],["desktop",yellow],["cli",red]]);
    const movement=await track.evaluate(el=>{
      const waves=el.getAnimations({subtree:true}).filter(a=>a.animationName==="ocx-ripple");
      return waves.map(a=>a.effect.getComputedTiming().iterations);
    });
    assert.deepEqual(movement,[3,3,3],"each faulty bead ripples three times, then rests");
    await p.emulateMedia({reducedMotion:"reduce"});
    await p.reload();await feed();await p.clock.runFor(600);
    assert.equal(await signal.count(),3);
    assert.equal(await popup.count(),0,"page reload does not replay incidents");
    await sessions([200,200,200]);
    await quiet("all recovered");
    await sessions([200,200,200],[{key:"unknown",code:503,at:await now()*1000}]);
    assert.equal(await popup.textContent(),"503");
    assert.equal(await signal.count(),0,"no guess for an unbound conversation");
    await sessions([200,200,200]);
    await quiet("unknown recovered");
    await sessions([502,200,200]);
    state.desk.ocxSessions.lanes[0].at=await now()*1000-119700;
    await feed();await p.clock.runFor(800);
    await quiet("independent expiry while disconnected");
    await sessions([200,200,200]);
    state.desk.ocxSessions.flashes=[{key:"a",at:await now()*1000-300,code:429}];
    await feed();await p.clock.runFor(300);
    assert.equal(await popup.textContent(),"429","fast recovery between SSE frames still pops");
    assert.equal(await signal.count(),0,"already recovered, no stale color");
    await p.clock.runFor(3800);
    await quiet("transient flash clears independently while offline");
    delete state.desk.ocxSessions;
    await status(200);
    console.log("PASS GPT session colours, unknowns, retries, reload and per-session expiry");
    await p.emulateMedia({reducedMotion:"no-preference"});
    await status(429);
    assert.equal(await color(),"rgb(255, 218, 55)");
    const motion=await dot.evaluate(el=>{
      const anim=el.getAnimations({subtree:true}).find(f=>f.animationName==="ocx-ripple");
      const spin=el.parentElement.getAnimations().find(f=>f.animationName==="spin");
      if(!anim||!spin)throw Error(JSON.stringify([getComputedStyle(el,"::before").animationName,getComputedStyle(el.parentElement).animationName,document.getAnimations().map(f=>f.animationName)]));
      return [0,230,520,875].map(t=>{
        anim.pause();spin.pause();anim.currentTime=spin.currentTime=t;
        const fx=getComputedStyle(el,"::before"), rect=el.getBoundingClientRect();
        return [new DOMMatrix(fx.transform).a,Number(fx.opacity),rect.x,rect.y];
      });
    });
    assert.equal(motion.length,4,"both orbit and ripple must play");
    assert(motion[0][0]<motion[1][0]&&motion[1][0]<motion[2][0]&&motion[2][0]<motion[3][0]);
    assert(motion[0][1]>motion[3][1]&&Math.hypot(motion[0][2]-motion[3][2],motion[0][3]-motion[3][3])>7);
    await status(502);
    assert.equal(await color(),"rgb(255, 85, 94)");
    await status(503);
    assert.equal(await color(),"rgb(255, 85, 94)");
    await status(200);
    assert.equal(await color(),"rgb(61, 220, 132)");
    assert.equal(await dot.evaluate(el=>getComputedStyle(el,"::before").animationName),"none");
    await p.emulateMedia({reducedMotion:"reduce"});
    state.agents[0].active_via=["cli"];
    await status(429);
    assert.equal(await dot.evaluate(el=>getComputedStyle(el,"::after").borderTopColor),"rgb(255, 218, 55)");
    assert.equal(await dot.evaluate(el=>getComputedStyle(el,"::before").animationName),"none");
    state.agents[0].active_via=["desktop","cli"];
    await status(503);
    assert.equal(await orbit.locator(".sd").count(),2);
    assert.equal(await color(),"rgb(255, 85, 94)");
    assert.equal(await orbit.locator(".hollow").evaluate(el=>getComputedStyle(el,"::after").borderTopColor),"rgb(255, 85, 94)");
    await status(200);
    state.agents[0].active_via=["desktop"];
    console.log("PASS orbit movement, expanding ripple, red and yellow desktop/CLI/dual signals, reduced motion and recovery");
    state.running=[];state.agents[0].state="off";
    const gpt=state.agents[0];
    const other={id:"gemini",name:"反重力",color:"#78f",avatar:"assets/avatars/v2-gemini.png",state:"working",direct:true,acts:[]};
    const worker={id:"zcode",name:"ZCode",color:"#78f",avatar:"assets/avatars/v2-zcode.png",state:"off",acts:[]};
    state.agents.push(other,worker);
    const hidden=async label=>{
      state.desk.ocx={code:429,at:await now()*1000,stale:false};
      await feed();await p.clock.runFor(400);
      await quiet(label);
    };
    await hidden("direct non-GPT working is independent of configured lead");
    other.state="off";other.direct=false;
    gpt.brain={model:"deepseek-v3"};
    await hidden("non-GPT model even on Codex");
    gpt.brain={model:"gpt-6.3-astra"};
    state.running=[{id:"job-alias",agent:"zcode",start:await now(),brief:"检查交付文件"}];
    await hidden("running non-GPT even with a foreground GPT");
    state.running[0].agent="codex";state.running[0].model="gemini-3";
    await hidden("job model overrides GPT defaults");
    state.agents.push({...gpt,id:"codex-2",clone_of:"codex",foreground:false});
    state.agents.at(-1).state="working";state.running[0].agent="codex-2";state.running[0].model="gpt-image-2";
    await status(502);
    assert.equal(await p.locator('[data-client="codex-2"][data-ocx]').count(),1);
    state.agents.at(-1).state="off";
    state.running=[];
    console.log("PASS model, active client, aliases, worker model and no leakage to other apps");
    gpt.state="working";gpt.direct=true;
    other.state="working";other.direct=true;
    const office=a=>({id:a.id,name:a.name+" 办公室",agent:a.id,today:0,groups:[{id:a.id+"1",title:"协作一",active:true,live:true,members:[a.id]}]});
    const gOffice=office(gpt);
    gOffice.groups.push({...gOffice.groups[0],id:"another",title:"协作二",members:[gpt.id]});
    state.offices=[office(other)];
    state.offices[0].groups[0].joined=true;
    await status(429);
    assert.equal(await p.locator(".solo .client-face[data-ocx]").count(),1,"independent GPT has the code");
    assert.equal(await p.locator(".team .client-face[data-client=gemini][data-ocx]").count(),0);
    assert.equal(await p.locator(".crewmates:visible").count(),0,"joined but no assignees");
    state.offices=[gOffice,office(other)];
    state.offices[1].groups[0].direct=true;
    await feed();await p.clock.runFor(400);
    assert.equal(await p.locator(".team:visible").count(),0,"two unconnected chats and an independent app never create offices");
    assert.equal(await p.locator("#pill [data-client=codex]").count(),1,"one ordinary GPT avatar");
    for(const group of gOffice.groups)group.joined=true;
    gOffice.groups[0].members.push("zcode");gOffice.groups[0].dispatched=true;
    worker.state="working";
    const align=async axis=>{
      const centers=await p.locator(".team>.mate .client-face .av,.solo .client-face .av").evaluateAll((els,a)=>
        els.map(el=>{const r=el.getBoundingClientRect();return a==="x"?r.x+r.width/2:r.y+r.height/2;}),axis);
      assert.equal(centers.length,2,"one office and one independent app");
      assert(Math.max(...centers)-Math.min(...centers)<=1,"centers differ "+axis+" "+centers);
      assert.equal(await p.locator(".crewmates .client-face").count(),1,"lead is not presented twice");
      assert.equal(await p.locator(".team .client-face[data-client=codex][data-ocx]").count(),1,"status belongs to GPT");
    };
    for(const dock of ["top","left","right","bottom"]){
      state.settings.hud.dock=dock;await status(dock==="left"||dock==="bottom"?429:503);
      await align(["left","right"].includes(dock)?"x":"y");
    }
    state.settings.hud.dock="top";await status(502);
    assert.equal(await p.locator(".team:visible").count(),1);
    await hit(".team");await p.clock.runFor(600);
    assert.equal(await p.locator(".office .og-c:visible").count(),2,"one roof opens both confirmed conversations");
    const allInView=async()=>{
      assert(await p.locator(".tab-office").evaluate(b=>b.scrollHeight<=b.clientHeight+1 && b.scrollWidth<=b.clientWidth+1),"both active groups fit the office");
      assert.equal(await p.locator(".ph .vt:visible").count(),0);
    };
    await allInView();
    assert.equal(await p.locator(".of-h .client-face[data-ocx]").count(),1);
    await hit("[data-close]");await p.clock.runFor(400);
    state.settings.hud.dock="left";await feed();await p.clock.runFor(500);
    await hit(".team");await p.clock.runFor(500);
    await allInView();
    await hit("[data-close]");await p.clock.runFor(400);
    state.settings.hud.dock="top";await feed();await p.clock.runFor(500);
    console.log("PASS office, independent avatar and GPT code aligned on every edge; groups open separately");
    state.offices=[gOffice,office(other)];
    state.offices[1].groups[0].joined=true;
    await status(503);
    assert.equal(await p.locator(".team:visible").count(),2);
    assert.equal(await p.locator(".solo .client-face:visible").count(),0);
    assert.equal(await p.locator(".team .client-face[data-client=codex][data-ocx]").count(),1);
    state.settings.hud.dock="left";await status(429);
    state.settings.hud.dock="right";await status(502);
    state.offices=[office(other),office(worker)];
    for(const o of state.offices)o.groups[0].dispatched=true;
    gpt.state="off";gpt.foreground=false;gpt.direct=false;
    await hidden("only non-GPT offices");
    other.state="off";other.direct=false;worker.state="off";gpt.foreground=true;
    state.offices=[];state.settings.hud.dock="top";state.settings.hud.view="scene";
    await status(200);
    state.settings.hud.dock="left";await status(503);
    state.settings.hud.dock="right";await status(429);
    state.rooms=[{id:"direct:gemini",lead:"gemini",members:["gemini"],jobs:[],live:false}];
    await hidden("non-GPT scene while GPT configured as default");
    assert.equal(await p.locator(".ocx-code").count(),0);
    console.log("PASS focus, running, multi-office and scene status");
    state.settings.hud.view="avatar";state.settings.hud.dock="top";state.settings.hud.focus=false;
    const helper={id:"perplexity",name:"Perplexity",foreground:true,observed_only:true,open_via:["desktop"],active_via:[],
      client_label:"桌面端 · 前台",state:"off",direct:false,billing:"manual",place:"desktop",color:"#62c9be",acts:[],jobs:{},avatar:"api/client-icon/perplexity.png"};
    gpt.foreground=false;state.rooms=[];state.running=[];state.offices=[];state.agents=[gpt,helper];
    state.desk.ocxSessions={lanes:[],unmatched:[]};state.desk.ocx=null;
    await p.reload();await feed();await p.clock.runFor(750);
    const loc=p.locator('#pill .client-face[data-client="perplexity"]');
    assert.equal(await loc.count(),1);
    assert.equal(await loc.locator("img").getAttribute("src"),helper.avatar);
    assert.equal(await p.locator(".team:visible,.client-face .working:visible").count(),0);
    assert.match(await p.locator("#pill").innerText(),/Perplexity.*前台/);
    assert.equal(await loc.locator(".sd").evaluate(el=>getComputedStyle(el).backgroundColor),green,"foreground assistant shouldn't be grey");
    const pendingHelper={...helper,foreground:false,in_use:true,state:"working",active_via:["desktop"],direct:true,
       client_label:"桌面端 · 处理中",acts:[{plain:"任务处理中"}]};
    state.agents=[gpt,pendingHelper];gpt.foreground=true;
    await feed();await p.clock.runFor(510);
    assert.equal(await loc.locator(".ring.working").count(),1);
    assert.equal(await loc.locator(".dot-orbit .sd").count(),1);
    assert.equal(await p.locator("#pill .team").count(),0);
    assert.match(await p.locator("#pill").innerText(),/Perplexity.*处理/);
    await hit("#pill");await p.clock.runFor(510);await hit("[data-tab=crew]");await p.clock.runFor(500);
    assert.match(await p.locator(".mem[data-role=perplexity] .st").innerText(),/处理中/);
    await hit("[data-role=perplexity]");await p.clock.runFor(430);
    assert.match(await p.locator(".role .now").innerText(),/处理中/);
    await hit("[data-close]");await p.clock.runFor(490);
    state.settings.hud.view="scene";await feed();await p.clock.runFor(550);
    const hero=p.locator('#troupe .fg[data-role="perplexity"]:not(.gone)');
    assert.equal(await hero.count(),1);
    assert(await hero.evaluate(x=>x.classList.contains("working")&&!x.classList.contains("sleeping")));
    state.agents=[gpt];await feed();await p.clock.runFor(650);
    assert.equal(await hero.count(),0,"no lingering icon after app exit");
    state.settings.hud.view="avatar";gpt.foreground=false;state.agents=[gpt,helper];
    await feed();await p.clock.runFor(450);
    assert.equal(await loc.locator(".dot-orbit").count(),0);
    console.log("PASS Perplexity background work, correct status in roster and scene, no ghost on exit");
    await hoverNew();
    async function hoverNew(){
      await nativeHover(true);await p.clock.runFor(620);
      await p.locator("#focus-peek .ac-mini-track").waitFor();
      assert.match(await p.locator("#focus-peek .ac-mini").innerText(),/19%/);
      await hit("#focus-peek .ac-mini");await p.clock.runFor(600);
      const panel=p.locator("#focus-dropdown.shown");
      await panel.locator(".ac-clock").waitFor();
      assert.equal(await panel.locator(".ac-dial strong").innerText(),"19%");
      assert(await panel.locator(".ac-view").evaluate(x=>x.scrollWidth<=x.clientWidth&&x.scrollHeight<=x.clientHeight+1));
      await p.mouse.click(25,700);await p.clock.runFor(380);
      assert.equal(await panel.count(),0);
      await nativeHover(false);await p.clock.runFor(500);
    }
    console.log("PASS hover mini, same effective share, dropdown with three indicators and click-outside dismissal");
    state.settings.hud.view="scene";await feed();await p.clock.runFor(700);
    assert.equal(await p.locator('#troupe .fg[data-role="perplexity"] img[src*="perplexity"]:visible').count(),1);
    state.settings.hud.view="avatar";await feed();await p.clock.runFor(650);
    await hit("#pill");await p.clock.runFor(520);
    await hit("[data-tab=crew]");await p.clock.runFor(510);
    await hit('[data-role=perplexity]');await p.clock.runFor(580);
    assert.match(await p.locator(".role").innerText(),/Perplexity/);
    assert.equal(await p.locator(".role [data-moverole],.role [data-openrole],.role [data-go]").count(),0);
    await hit("[data-close]");await p.clock.runFor(480);
    state.agents=[gpt];await feed();await p.clock.runFor(550);
    assert.equal(await loc.count(),0,"no ghost upon quitting");
    console.log("PASS automatic desktop assistant appears with its icon, no false office, no dispatch controls and no ghost");
    const unnamed={...helper,id:"desktop-8cc2479ce31bd010",name:"星桥",foreground:false,in_use:true,connected:true,
                   avatar:null,client_label:"MCP · 已连接",open_via:["mcp"]};
    state.agents.push(unnamed);
    await feed();await p.clock.runFor(430);
    assert.equal(await p.locator('#pill [data-client^="desktop-"] .av.letter').innerText(),"星");
    assert.match(await p.locator("#pill").innerText(),/星桥.*已连接/);
    assert.equal(await p.locator("#pill .team").count(),0);
    unnamed.in_use=false;gpt.foreground=true;
    await feed();await p.clock.runFor(430);
    assert.equal(await p.locator('#pill [data-client^="desktop-"]').count(),0,"idle MCP connection is not a job");
    unnamed.in_use=true;unnamed.open_via=["cli"];unnamed.connected=false;gpt.foreground=false;
    await feed();await p.clock.runFor(430);
    assert.match(await p.locator("#pill").innerText(),/星桥.*CLI 已开/);
    console.log("PASS unlisted MCP and CLI identity, letter fallback, background connection stays off the active pill");
    helper.foreground=true;helper.in_use=true;
    state.agents=[gpt,helper,unnamed];
    state.settings.setup_done=true;state.settings.tour_done=true;state.settings.theme="dark";
    state.quota={};state.projects=[];state.project="演示";state.platform={os:"mac"};
    Object.assign(gpt,{state:"off",direct:false,foreground:false,open_via:[],jobs:{},acts:[],installed:true});
    await p.goto(new URL("/index.html#rota",url).href);
    await p.waitForFunction(()=>!!window.feed);
    await feed();await p.clock.runFor(660);
    assert.deepEqual(errors,[]);
    assert.equal(await p.locator("h1").innerText(),"基地");
    const list=p.locator("#base-desktop");
    assert.match(await list.innerText(),/Perplexity/);
    assert.match(await list.innerText(),/星桥/);
    assert.equal(await list.locator("img").getAttribute("src"),helper.avatar);
    await list.locator("img").evaluate(img=>img.decode());
    assert.equal(await list.locator("[data-drag],[data-agent],a,button").count(),0);
    assert.equal(await p.locator("#scene [data-agent=perplexity],#lounge [data-agent=perplexity]").count(),0);
    assert.equal(await p.locator("#offpick [data-bo=perplexity]").count(),0);
    state.agents=[gpt,pendingHelper,unnamed];
    await feed();await p.clock.runFor(450);
    assert.match(await list.innerText(),/处理中/);
    state.agents=[gpt,{...pendingHelper,coordinating:true,client_label:"桌面端 · 统筹中"},unnamed];
    state.offices=[{id:"perplexity",agent:"perplexity",name:"Perplexity 办公室",active:true,
      lineup:{office:[],jobs:{}},groups:[{id:"s1",members:["perplexity","codex"],active:true,dispatched:true}]}];
    state.lead="perplexity";
    await feed();await p.clock.runFor(550);
    assert.match(await p.locator("#lead").innerText(),/Perplexity/);
    assert.match(await p.locator("#lead").innerText(),/统筹中/);
    assert.equal(await p.locator("#scene [data-agent=perplexity] .zzz").count(),0);
    assert.equal(await p.locator("#scene [data-agent=perplexity][data-drag]").count(),0);
    state.lead="codex";state.offices=[];
    state.agents=[gpt];await feed();await p.clock.runFor(420);
    assert.equal(await list.locator(".desktop-row").count(),0);
    console.log("PASS home shows the same app icon and identity, no seat or drag controls and no stale identity");
    assert.deepEqual(writes,[]);
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});

