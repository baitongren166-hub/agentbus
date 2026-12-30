// 同一个色标和时间口径用于悬停胶囊、悬浮窗和基地。
(() => {
  "use strict";
  const {esc:e}=AB;
  const palette={"专注":"#61dda1","创作":"#3fb6c9","AI":"#65dca4","会议":"#db9de8","沟通":"#f4b56f","视频娱乐":"#f18499","浏览":"#80acf9","其他":"#a9a9b8","离开":"#757580"};
  const nameFor=k=>k;
  const worked=d=>d.effective?.seconds??d.work??((d.by?.["AI"]||0)+(d.by?.["创作"]||0));
  // 近一小时按整 60 分钟算，离开也在里面；其他时段还没过完或含睡觉，只跟在电脑前的时间比
  const base=d=>d.effective?.span||d.span||d.total;
  const gone=d=>d.effective?.away??d.away??d.by?.["离开"]??0;
  const tint=k=>palette[k]||palette["其他"];
  const clock=t=>new Date(t*1000).toLocaleTimeString("zh-CN",{hourCycle:"h23",hour:"2-digit",minute:"2-digit"});
  const date=t=>{const d=new Date(t*1000);return (d.getMonth()+1)+"/"+d.getDate();};
  const sum=arr=>arr.reduce((n,x)=>n+x,0);
  const percent=(n,all)=>n>0&&n*200<all?"<1":n<all?Math.min(99,Math.round(100*n/all)):100;
  const pct=(n,all)=>all?percent(n,all)+"%":"—";
  function time(n,html=false){
    const part=(x,u)=>html?`<b>${x}</b><span>${u}</span>`:x+u;
    if(n>=3600)return part(Math.floor(n/3600),"时")+(Math.floor(n/60)%60?part(Math.floor(n/60)%60,"分"):"");
    if(n>=60)return part(Math.floor(n/60),"分")+(n%60?part(n%60,"秒"):"");
    return part(n,"秒");
  }
  const brief=n=>time(n<60?Math.round(n):Math.floor(n/60)*60);
  const large=n=>brief(n).replace(/[^\d]+/g,"<em>$&</em>");
  const svg={
    wave:'<path d="M3 10v4M7.5 6v12M12 3v18M16.5 8v8M21 10v4" stroke-width="2.7"/>',
    stop:'<path d="M8.5 6v12M15.5 6v12" stroke-width="3"/>',
    go:'<path d="M7 4.8v14.4L19 12z" fill="currentColor"/>',
    info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.5v.2" stroke-width="2.2"/>',
    tune:'<path d="M3 7h4m5 0h9m-18 10h9m5 0h4"/><circle cx="9.5" cy="7" r="2.5"/><circle cx="14.5" cy="17" r="2.5"/>',
    moon:'<path d="M21 14A9 9 0 1 1 10 3a8 8 0 0 0 11 11z"/>',
    right:'<path d="m9 5 7 7-7 7"/>', back:'<path d="m15 5-7 7 7 7"/>',
    apps:'<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    lock:'<rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/>',
    repeat:'<path d="M4 8h16l-4-4m4 12H4l4 4"/>',
    brief:'<rect x="4" y="4" width="16" height="16" rx="4"/><path d="M8 10h8m-8 4h5"/>',
    layers:'<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
    tick:'<path d="m4 12 5 5L20 6"/>'
  };
  const icon=k=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${svg[k]||""}</svg>`;
  const btn=(a,label,tip,cls="",v="",extra="")=>`<button type="button" data-dk="${a}" data-v="${e(v)}" title="${e(tip)}" aria-label="${e(tip)}" class="${cls}" ${extra}>${label}</button>`;
  const tab=(a,key,title,selected)=>btn(a,title,title,selected===key?"on":"",key,`aria-pressed="${selected===key}"`);
  const dot=k=>`<i class="ac-dot" style="--color:${tint(k)}"></i>`;
  const sorted=obj=>Object.entries(obj).filter(([,n])=>n>0).sort((a,b)=>b[1]-a[1]);
  function signal(mix,length){
    const parts=sorted(mix);
    if(!parts.length)return '<i class="ac-silent"></i>';
    const recorded=sum(parts.map(([,n])=>n)),awake=recorded-(mix["离开"]||0);
    // 柱高是相对状态，色段在柱内按真实秒数分配。未采样只画一个暗点。
    const level=Math.min(1,(.16*recorded+.37*awake+.47*((mix["AI"]||0)+(mix["创作"]||0)+(mix["专注"]||0)))/length);
    const cells=parts.map(([k,n])=>`<i style="flex:${n};background:${tint(k)}"></i>`).join("");
    return `<span class="ac-signal" style="height:${level*100}%">${cells}</span>`;
  }
  function mini(d,preview){
    const state=d?.unavailable?"中断":!d?"注意力":!d.enabled?"未开启":!d.total&&!d.away?(d.paused?"已暂停":"等待中"):"";
    const title="注意力胶囊 · "+(preview?"示例 · ":d?.paused?"已暂停 · ":"")+(state||"近 1 小时有效工作 "+pct(worked(d),base(d))+(d.breaks!=null?" · 中断与换项目 "+d.breaks+" 次":"")+(d.waiting!=null?" · 待验收 "+d.waiting+" 单":""))+" · 查看详情";
    const glyph=!preview&&d?.paused?"stop":"wave";
    let graph="";
    const bins=d?.work_bins||d?.bins;
    if(bins){
      for(let i=0;i<bins.length;i+=2){
        const data={...bins[i]};
        for(const [k,n] of Object.entries(bins[i+1]||{}))data[k]=(data[k]||0)+n;
        graph+=signal(data,120);
      }
    }
    return `<button type="button" class="fz ac-mini ${state?"quiet":""}" data-capsule aria-controls="focus-dropdown" aria-expanded="false" aria-haspopup="dialog" aria-label="${e(title)}" title="${e(title)}">
      <span class="fz-ic">${icon(glyph)}</span>${state?'<span class="fz-t">'+(state==="注意力"?"注意力":"注意力 · "+state)+'</span>':
      `<span class="ac-mini-track" aria-hidden="true">${graph}</span><b>${pct(worked(d),base(d))}</b>`}</button>`;
  }
  // 仅在鼠标悬停期间读取过去一小时的匿名分类。不会唤醒主位，也不启动采样。
  let session=null,cache=null,cacheTime=0;
  function hide(){
    if(session){clearTimeout(session.timer);session.abort.abort();session=null;}
  }
  function show(el,preview){
    hide();
    const current=session={abort:new AbortController()};
    const paint=d=>{
      const html=mini(d,preview);
      if(el._mini!==html){
        // 保留按钮本身，避免刷新数字时打断已经按下但还没松开的鼠标。
        const tpl=document.createElement("template");
        tpl.innerHTML=html;
        const next=tpl.content.firstElementChild,prev=el.querySelector("[data-capsule]");
        el._mini=html;
        if(prev){
          for(const name of ["class","aria-label","title"])prev.setAttribute(name,next.getAttribute(name));
          prev.replaceChildren(...next.childNodes);
        }else el.replaceChildren(next);
        (prev||next).setAttribute("aria-expanded",String(el.classList.contains("expanded")));
      }
    };
    current.paint=paint;
    const refresh=async()=>{
      if(session!==current)return;
      try{
        if(!cache||Date.now()-cacheTime>=3000){
          const snapshot=cacheTime;
          const r=await fetch("/api/desk/capsule",{cache:"no-store",signal:current.abort.signal});
          if(!r.ok)throw Error();
          const d=await r.json();
          if(session!==current)return;
          if(snapshot===cacheTime){cache=d;cacheTime=Date.now();}
        }
        if(cache)paint(cache);
      }catch(err){
        if(session!==current)return;
        cache=null;cacheTime=0;paint({unavailable:true});
      }
      current.timer=setTimeout(refresh,cacheTime?Math.max(1000,3040-(Date.now()-cacheTime)):3000);
    };
    paint(Date.now()-cacheTime<3000?cache:null);
    refresh();
  }
  const periods=[["hour","近 1 小时"],["am","上午"],["pm","下午"],["day","今日"],["week","7 天"]];
  const label=period=>periods.find(([key])=>period===key)[1];
  const ORDER=["AI","创作","专注","会议","沟通","浏览","视频娱乐","其他"];
  const awake=by=>ORDER.filter(k=>by[k]>0).map(k=>[k,by[k]]);
  const live=d=>!d.unavailable&&!!(d.total||d.period==="hour"&&gone(d));
  const APPS={UserNotificationCenter:"通知中心"};
  const appName=n=>APPS[n]||n;
  // 每个时段都对应一种真实表盘：近一小时是分针盘，上午下午是 12 小时盘，今日和 7 天是 24 小时盘
  const FACE={hour:[3600,["00","15","30","45"]],am:[43200,["12","3","6","9"]],pm:[43200,["12","3","6","9"]],day:[86400,["0","6","12","18"]],week:[86400,["0","6","12","18"]]};
  const local=t=>{const x=new Date(t*1000);return x.getHours()*3600+x.getMinutes()*60+x.getSeconds();};
  const angle=(t,period)=>{const turn=FACE[period][0];return local(t)%turn/turn*360;};
  const working=by=>(by["AI"]||0)+(by["创作"]||0);
  const total=by=>sum(awake(by).map(x=>x[1]));
  // 圈外的亮线：连着几格都在干活、中间没被打断
  function streaks(d){
    const out=[];let from=-1;
    d.bars.forEach((b,i)=>{
      const good=!b.breaks&&working(b.by)>total(b.by)*.5&&total(b.by)>(b.end-b.t)*.5;
      if(good&&from<0)from=i;
      if(from>=0&&(!good||i===d.bars.length-1)){const to=good?i:i-1;if(to>from)out.push([from,to]);from=-1;}
    });
    return out;
  }
  const arc=(r,a,b)=>{ // 角度从 12 点顺时针
    const at=x=>{const q=(x-90)*Math.PI/180;return (100+r*Math.cos(q)).toFixed(2)+" "+(100+r*Math.sin(q)).toFixed(2);};
    return `M${at(a)}A${r} ${r} 0 ${b-a>180?1:0} 1 ${at(b)}`;
  };
  const RING=i=>51+i*5.3;
  const cell=(b,mode,cat,peak)=>{ // 7 天里的一格：颜色是主要类别，深浅是占了多少
    const all=total(b.by),share=mode==="mix"?(cat?(b.by[cat]||0):all)/(b.end-b.t):(b[mode]||0)/peak;
    const color=mode==="breaks"?"#ff9d6c":mode==="peak"?"#78a9f1":tint(cat||awake(b.by).sort((x,y)=>y[1]-x[1])[0]?.[0]);
    return `stroke:${share?color:"currentColor"};opacity:${share?(.3+.7*Math.min(1,share)).toFixed(2):.1}`;
  };
  function face(d,mode,cat){
    const bins=d.bars,week=d.period==="week",n=bins.length,turn=FACE[d.period][0],span=(bins[0].end-bins[0].t)/turn*360;
    const peak=Math.max(1,...bins.map(b=>b[mode]||0)),now=Date.now()/1000,here=now>=bins[0].t&&now<bins[n-1].end+90;
    const marks=FACE[d.period][1].map((t,i)=>`<span class="ac-mark m${i}">${t}</span>`).join("");
    let rays="",lines="";
    if(week)bins.forEach((b,i)=>{ // 七圈，从里到外一天一圈
      const a=angle(b.t+1,"week"),day=Math.floor(i/12);
      lines+=`<path class="ac-cell" data-i="${i}" d="${arc(RING(day),a+1.4,a+span-1.4)}" style="${cell(b,mode,cat,peak)}"/>`;
    });
    else {
      rays=bins.map((b,i)=>{
        const parts=awake(b.by),all=sum(parts.map(x=>x[1])),share=mode==="mix"?all/(b.end-b.t):(b[mode]||0)/peak;
        const old=d.period==="hour"&&i<3?[.3,.55,.8][i]:1;
        const body=mode==="mix"?parts.map(([k,t])=>`<i data-key="${k}" class="${cat&&cat!==k?"dim":""}" style="flex:${t};background:${tint(k)}"></i>`).join(""):`<i data-key="m" class="ac-${mode}"></i>`;
        return `<span class="ac-ray ${share?"":"none"}" data-i="${i}" style="--a:${(angle(b.t+1,d.period)+span/2).toFixed(2)}deg;--h:${share?Math.max(.1,Math.min(1,share)).toFixed(3):0};--n:${i};--o:${old}"><u>${share?body:""}</u></span>`;
      }).join("");
      if(mode==="mix"&&!cat)lines=streaks(d).map(([a,b])=>{const s=angle(bins[a].t+1,d.period)+.8;return `<path class="ac-streak" d="${arc(86.5,s,s+(b-a+1)*span-1.6)}"/>`;}).join("");
    }
    return `<div class="ac-face ${week?"week":""} n${n}" data-key="${d.period}" tabindex="0" role="group" aria-label="${label(d.period)}，左右方向键逐格查看">
      <svg viewBox="0 0 200 200" aria-hidden="true">${lines}</svg><div class="ac-rays" aria-hidden="true">${rays}</div>
      ${here&&!week?`<span class="ac-hand" style="--a:${angle(now,d.period).toFixed(1)}deg" aria-hidden="true"></span>`:""}<div aria-hidden="true">${marks}</div>
      <div class="ac-dial">${core(d,mode,cat,-1)}</div></div>`;
  }
  // 表盘中心：平时是有效工作，指到哪一格就换成那一格
  function core(d,mode,cat,i){
    const out=(top,big,low,color)=>`<small>${top}</small><strong ${color?`style="color:${color}"`:""}>${big}</strong><span class="ac-clock">${low}</span>`;
    if(i>=0){
      const b=d.bars[i],parts=awake(b.by).sort((x,y)=>y[1]-x[1]),when=(d.period==="week"?date(b.t)+" ":"")+clock(b.t);
      if(mode==="breaks")return out(when,`${b.breaks||0}<em>次</em>`,`切应用 ${b.switches} 次`);
      if(mode==="peak")return out(when,`${b.peak||0}<em>单</em>`,"同时在跑");
      if(!parts.length)return out(when,"—",b.by["离开"]?"离开了":"没有记录");
      const k=cat&&b.by[cat]?cat:parts[0][0];
      return out(when,`<em class="word">${nameFor(k)}</em>`,`${time(b.by[k])}，占 ${percent(b.by[k],total(b.by))}%`,`color-mix(in srgb,${tint(k)} 82%,var(--ink))`);
    }
    if(!live(d))return out("有效工作","—","—");
    const n=cat?d.by[cat]||0:worked(d),name=cat?nameFor(cat):"有效工作",color=cat&&`color-mix(in srgb,${tint(cat)} 82%,var(--ink))`;
    return d.period==="hour"?out(name,percent(n,base(d))+"<em>%</em>",time(n),color):out(name,large(n),`电脑前的 ${percent(n,base(d))}%`,color);
  }
  function summary(d,mode,b){ // 给了 b 就说那一格，不给就说整段
    const f=b?{total:b.breaks||0}:d.fragmentation||{},c=b?{available:true,waiting:b.waiting||0}:d.control||{},on=!!b||live(d),most=b?b.peak||0:d.peak;
    const tile=(a,v,cls,name,value,extra,tip)=>btn(a,`<strong>${value}</strong><small>${name}${extra||""}</small>`,tip,`ac-tile ${cls} ${a==="chart"&&mode===v?"on":""}`,v,a==="chart"?`aria-pressed="${mode===v}"`:"");
    return `<div class="ac-summary">
      ${tile("chart","breaks","ac-flow","打断",on&&f.total!=null?f.total:"—","","离开工作应用或换项目的次数，点一下看都在什么时候")}
      ${tile("chart","peak","ac-peaks",b?"同时在跑":"最多同跑",on?most:"—","","同一时刻在跑的工单数，点一下看都在什么时候")}
      ${tile("review","","ac-control",b?"现在待验收":"待验收",c.available?c.waiting:"—",!b&&c.available&&c.waiting?icon("right"):"","去看等验收的单子")}
    </div>`;
  }
  function verdict(d,mode){
    if(!live(d))return d.unavailable?"采样中断了，恢复后接着记":"这个时段还没有记录";
    const f=d.fragmentation||{};
    if(mode==="breaks")return `离开工作应用 ${f.interruptions??0} 次，换项目 ${f.project_changes??0} 次，切应用 ${d.switches} 次`;
    if(mode==="peak")return d.overlap?`有活在跑的时候，沟通和娱乐用了 ${time(d.overlap)}`:"有活在跑的时候没有分心";
    const best=d.effective?.longest||0;
    if(!d.total)return "这段时间没在电脑前";
    if(!worked(d))return "这段时间主要在"+(awake(d.by).sort((a,b)=>b[1]-a[1])[0]?.[0]||"别处");
    return f.interruptions?`平均 ${time(Math.max(1,Math.round(worked(d)/f.interruptions)))}就被打断一次，最长连续 ${time(best)}`:`没有被打断，最长连续 ${time(best)}`;
  }
  // 近一小时的 60 分钟都去哪了：在、不在、没记到，各说各的；打断几次上面已经写了，这里只留最长连续
  function presence(d,mode){
    if(d.period!=="hour"||mode!=="mix"||!live(d)||!d.total)return "";
    const lost=base(d)-d.total-gone(d);
    return [[`在电脑前 ${brief(d.total)}`,gone(d)>=60?`离开 ${brief(gone(d))}`:"",lost>=60?`没有记录 ${brief(lost)}`:""].filter(Boolean).join("，"),
      worked(d)&&d.fragmentation?.interruptions?`最长连续 ${time(d.effective?.longest||0)}`:verdict(d,mode)];
  }
  // 时间给了谁：一类一行，带上占得最多的应用；指着看，点住固定
  function shares(d,cat,count){
    return `<div class="ac-shares">${awake(d.by).sort((a,b)=>b[1]-a[1]).slice(0,count).map(([k,t])=>{
      const apps=d.apps.filter(([a])=>a!=="离开"&&d.usage[a]?.category===k).map(([a])=>appName(a));
      return btn("cat",`${dot(k)}<b>${nameFor(k)}</b><span data-notr>${e(apps.slice(0,2).join("、"))}</span><em>${time(t)}</em><strong data-notr>${percent(t,base(d))}%</strong><u><i style="width:${(t/base(d)*100).toFixed(1)}%;background:${tint(k)}"></i></u>`,`只看${k}`,cat===k?"on":cat?"off":"",k,`data-key="${k}" aria-pressed="${cat===k}"`);
    }).join("")}</div>`;
  }
  // 指到的那一格：几点到几点、人在不在、换了几次，下面列当时用的应用
  function moment(d,b){
    const all=total(b.by),off=b.by["离开"]||0,span=(d.period==="week"?date(b.t)+" ":"")+clock(b.t)+"–"+clock(b.end);
    if(!all)return [span,off?`离开了 ${time(off)}`:b.t>Date.now()/1000?"还没到":"没有记录"];
    return [span,`在电脑前 ${time(all)}，${off>all?`离开 ${time(off)}`:b.switches?`切了 ${b.switches} 次应用`:"没切应用"}`];
  }
  function used(d,b,cat,count){
    const all=total(b.by)||1,rows=b.apps?b.apps.map(([a,t])=>[a,t,d.usage[a]?.category||"其他"]):awake(b.by).sort((x,y)=>y[1]-x[1]).map(([k,t])=>["",t,k]);
    return `<div class="ac-shares">${rows.slice(0,count).map(([a,t,k])=>`<div class="ac-row1 ${cat&&cat!==k?"off":""}" data-key="${e(a||k)}">${dot(k)}<b data-notr>${e(a?appName(a):k)}</b><span>${a?nameFor(k):""}</span><em>${time(t)}</em><strong data-notr>${percent(t,all)}%</strong><u><i style="width:${(t/all*100).toFixed(1)}%;background:${tint(k)}"></i></u></div>`).join("")}</div>`;
  }
  const lines=parts=>`<p class="ac-read">${parts.map(x=>x==="<br>"?x:`<span>${x}</span>`).join("")}</p>`;
  function detail(d,mode,cat,i,main){
    const b=i>=0&&d.bars[i];
    if(b){const [when,said]=moment(d,b);return summary(d,mode,b)+lines([`<b data-notr>${e(when)}</b>`,e(said)])+used(d,b,cat,4);}
    const said=text=>text.split("，").map(e).map((x,n,a)=>x+(n<a.length-1?"，":"")),here=presence(d,mode);
    return summary(d,mode)+lines(here.length?[...said(here[0]),"<br>",...said(here[1])]:said(verdict(d,mode)))+shares(d,cat,main?8:4);
  }

  function applications(d,inline){
    const apps=d.apps.filter(([a])=>a!=="离开");
    const list=apps.map(([name,n])=>{
      const key=name.toLowerCase(),value=d.prefs.custom[key]||"";
      const usage=d.usage[name];
      const bar=tint(usage.category);
      const opts=["","创作","AI","会议","沟通","视频娱乐","浏览","其他"].map(k=>`<option value="${k}" ${k===value?"selected":""}>${k||"自动 · "+usage.category}</option>`).join("");
      return `<div class="ac-program"><b title="${e(name)}">${e(appName(name))}</b>
        <div class="ac-meter" title="${e(usage.category)} · ${time(n)}"><i style="width:${n/d.total*100}%;background:${bar}"></i></div><span>${time(n)}</span><select class="dk-app-set" data-app="${e(key)}" aria-label="${e(name)} 分类">${opts}</select></div>`;
    }).join("");
    return `<section class="ac-apps">${inline?'<h3>应用排行</h3>':""}
      ${list||'<p class="ac-note">这个时段还没有应用记录。</p>'}</section>`;
  }
  function settings(d,preview){
    const p=d.prefs;
    const field=(name,label,min,max,key)=>`<label>${label}<input class="dk-${name}" type="number" required min="${min}" max="${max}" value="${p[key]}"></label>`;
    const toggle=(key,text)=>`<label><input type="checkbox" name="${key}" ${p[key]?"checked":""} ${preview&&key!=="mode"?"disabled":""}><i></i>${text}</label>`;
    return `<form class="ac-prefs">
      <div class="ac-toggles">${toggle("enabled","本机统计")}${toggle("domains","浏览器域名")}
        <label><input type="checkbox" name="mode" ${p.mode==="focus"?"checked":""}><i></i>专注模式</label>
      </div>
      <p class="ac-note">${preview?"离线演示只使用样例，不读取本机活动。":"每秒记录前台分类、空闲和工单数。项目与会话仅保存本机代号，不保存标题、屏幕、输入或完整网址。域名需单独开启。"}专注模式仅保留重要提醒。</p>
      <div class="dk-fields">${field("idle","离开阈值（秒）",60,1800,"idle")}${field("days","保留天数",1,90,"retention")}${field("gate","待验收上限（0 不限）",0,100,"backlog")}</div>
      <label>忽略应用和域名<input class="dk-ignore" placeholder="用逗号分隔" value="${e(p.exclude.join(", "))}"></label>
      <div class="ac-row">${btn("configure","保存设置","保存设置","ac-action")}
        ${preview?"":btn("erase","清除本机统计","清除记录、关闭采样并重置应用分类","dk-bad")}</div>
      <div class="ac-erase" hidden>清除全部时段记录、分类和忽略名单，并关闭采样。此操作无法撤销。
        ${btn("cancel","取消","取消")}${btn("confirm","确认清除","确认清除","dk-bad")}</div>
    </form>`;
  }
  function focusNote(d){
    if(d.unavailable)return "当前采样中断";
    if(d.total&&!worked(d))return "这段时间没有创作或 AI 应用在前台";
    if(d.total&&d.control?.available&&d.control.changes)return "有 "+d.control.changes+" 单需要修改";
    return "怎么算的";
  }
  function guide(d){
    const f=d.fragmentation||{},c=d.control||{};
    return `<section class="ac-guide"><h3>表盘怎么看</h3>
      <p>每一根线是一小段时间，画在它真实的钟点上：线越长，人在电脑前的时间越多；颜色是时间给了谁。圈外的亮线表示连着几格都在干活、没被打断。白色指针是现在。7 天是七圈，最外面一圈是今天。</p>
      <h3>有效工作</h3>
      <p>${label(d.period)}在电脑前 ${time(d.total)}，其中创作和 AI 在前台 ${time(worked(d))}。每段都计时。近 1 小时的百分比按整 60 分钟算，离开的时间也在里面；其他时段先看时长，百分比是占在电脑前的多少。最长连续工作 ${time(d.effective?.longest||0)}。</p>
      <p>只计算当前前台的应用。会议单列，听会时也计时。连续 ${time(d.prefs?.idle||180)}没碰键盘和鼠标算离开，这段没操作的时间也一起算进离开，所以看视频、看长文不动手也会算离开。这个时段离开 ${time(gone(d))}。在应用排行里可以调整分类。</p>
      <h3>打断</h3>
      <p>${f.total!=null?`离开工作应用 ${f.interruptions} 次，确认换项目 ${f.project_changes} 次。`:""}连续在多个非工作应用间切换只记一次中断。离开电脑或记录中断后另起一段。</p>
      <p>切换应用 ${d.switches} 次，同一应用内换会话 ${f.session_changes??0} 次。同一项目跨工具 ${f.handoffs??0} 次，继续计时。项目信息来自最近交互和对应的工单或已登记目录。未归属 ${time(c.unassigned||0)}，照常计入工作，不据此判断换项目。</p>
      <h3>工单和验收</h3>
      <p>${c.observed_projects?`前台工作涉及 ${c.observed_projects} 个已识别项目。`:"这段前台记录没有确定的项目归属。"}
      ${c.available?`本期派活 ${c.dispatched} 单，交付中 ${c.waiting} 单待验收，${c.changes} 单退回，${c.failed} 单失败。已续跑的旧单不重复催验。当前 ${c.running} 单运行中，涉及 ${c.parallel_projects} 个已知项目，${c.queued} 单排队。`:"暂时没有可用的工单统计。"}</p>
      <p>工单运行期间，前台沟通和视频娱乐共 ${time(d.overlap)}。应用时间只能估计工作分配，无法判断工作质量。</p>
      ${d.hints.map(s=>`<p>${e(s)}</p>`).join("")}</section>`;
  }
  function empty(preview){
    return `<section class="ac-empty">
      <div class="ac-mark-img"><img src="assets/app-icon.png?v=cats1" alt=""></div>
      <h3>注意力花在哪儿了？</h3>
      <p>${preview?"此处只显示离线样例。":"开启后，每秒在本机检查前台应用、空闲状态和工单数。<br>仅保留项目、会话的本机代号，不截屏，不记录输入。"}</p>
      ${preview?"":btn("start","开启本机统计","开启本机统计","ac-action")}
    </section>`;
  }
  function waiting(d){
    const paused=d.prefs.paused;
    const head=paused?"这个时段没有记录":"等待第一段活动";
    const note=paused?"统计已暂停。":d.ignored?"已排除旧版误记的时间，切到其他应用后开始记录。":"切换到其他应用，几秒后就能看到记录。";
    return `<section class="ac-empty ac-wait">
      <div class="ac-empty-mark" aria-hidden="true">${icon("wave")}</div>
      <h3>${head}</h3><p>${note}</p>
      ${paused?btn("pause","继续统计","继续统计","ac-action"):""}
    </section>`;
  }
  class Panel {
    constructor(root,S,main,api){
      this.screen="focus";this.root=root;this.S=S;this.main=main;this.api=api;this.period="hour";this.mode="mix";this.cat="";this.data={};this.at=-1;this.peek="";
      this.page="summary";this.rev=0;this.refreshed=0;this.preview=!!S.settings.preview;
      this.$=s=>root.querySelector(s);
      root.classList.add("dk","ac");
      root.classList.toggle("dk-main",main);
      root.innerHTML='<div class="dk-msg" role="status" hidden></div><div class="ac-view"></div>';
      this.box=this.$(".ac-view");
      root.addEventListener("pointerdown",ev=>{ // 时段和指标按下就切，不等松手
        const b=ev.button===0&&ev.target.closest('[data-dk="period"],[data-dk="chart"]');
        this.downed=b||null;
        if(b)this.action(b.dataset.dk,b.dataset.v);
      });
      root.addEventListener("click",ev=>{
        const b=ev.target.closest("[data-dk]"),done=b&&b===this.downed;
        this.downed=null;
        if(!b||done)return;
        ev.preventDefault();ev.stopPropagation();
        this.action(b.dataset.dk,b.dataset.v);
      });
      root.addEventListener("change",ev=>{
        const select=ev.target;
        if(select.matches(".dk-app-set")){
          const custom={...this.d.prefs.custom};
          if(select.value)custom[select.dataset.app]=select.value;else delete custom[select.dataset.app];
          this.load({custom});
        }
      });
      root.addEventListener("submit",ev=>{ev.preventDefault();this.action("configure");});
      root.addEventListener("pointermove",ev=>{
        const dial=ev.target.closest?.(".ac-face"),row=ev.target.closest?.(".ac-shares [data-v]");
        this.inspect(dial?this.locate(dial,ev):-1,row?row.dataset.v:"");
      });
      root.addEventListener("pointerleave",()=>this.inspect(-1,""));
      root.addEventListener("focusout",ev=>{if(ev.target.matches(".ac-face"))this.inspect(-1,"");});
      root.addEventListener("keydown",ev=>{
        if(ev.key==="Escape"&&this.back()){ev.stopPropagation();ev.preventDefault();return;}
        if(!ev.target.matches(".ac-face"))return;
        const last=this.d.bars.length-1,n=this.at<0?last+1:this.at;
        const dir={ArrowLeft:n-1,ArrowRight:n+1,Home:0,End:last}[ev.key];
        if(dir!=null){ev.preventDefault();this.inspect(Math.max(0,Math.min(last,dir)),"");}
      });
      this.timer=setInterval(()=>{
        if(!root.isConnected){clearInterval(this.timer);this.rev++;return;}
        if(this.visible()&&this.page==="summary"&&Date.now()-this.refreshed>(this.period==="hour"&&this.d?.prefs.enabled&&!this.d?.prefs.paused?2500:15000)&&!root.querySelector("select:focus"))this.load();
      },3000);
      this.load();
    }
    visible(){return document.visibilityState!=="hidden"&&this.root.getClientRects().length&&(this.main||this.root.closest(".island.open,#focus-dropdown.shown"));}
    sync(){
      if(this.visible()&&this.page==="summary"&&this.d&&this.oldFocus!==this.S.settings.hud?.focus){
        this.oldFocus=this.S.settings.hud?.focus;this.load();
      }
    }
    wake(){this.load();requestAnimationFrame(()=>AB.slide(this.$(".ac-period")));}
    back(){
      if(this.page!=="summary"){this.action("back");return true;}
      if(this.cat||this.mode!=="mix"){this.cat="";this.mode="mix";this.peek="";this.draw();return true;}
      return false;
    }
    note(message){
      const el=this.$(".dk-msg");
      el.textContent=message;el.hidden=false;clearTimeout(this.nt);
      this.nt=setTimeout(()=>el.hidden=true,3700);
    }
    async load(values,erase=false){
      if(this.busy)return;
      const rev=++this.rev;
      const refreshOnly=!values&&!erase&&this.d&&this.period===this.d.period,period=this.period;
      try{
        if(values||erase){
          this.busy=true;cache=null;
          await this.api(erase?"erase":"focus",erase?{confirm:true}:values,"POST");
          if(this.page==="prefs"||erase)this.page="summary";
          this.data={};if(erase){this.d=null;AB.paint(this.box,"");}
        }
        const d=await this.api("activity",{days:this.period==="week"?7:1,period:this.period});
        if(!this.root.isConnected||rev!==this.rev)return;
        if(refreshOnly&&this.page!=="summary")return;
        if(refreshOnly&&!d.prefs.enabled&&!this.d.prefs.enabled&&d.prefs.mode===this.d.prefs.mode){this.refreshed=Date.now();return;}
        this.d=this.data[period]=d;
        if(this.root.classList.contains("ac-dropdown")&&this.period==="hour"){
          cache={enabled:d.prefs.enabled,paused:d.prefs.paused,unavailable:d.unavailable,total:d.total,span:base(d),away:gone(d),work:worked(d),work_bins:d.bars.map(b=>b.by),breaks:d.fragmentation?.total,waiting:d.control?.available?d.control.waiting:null};
          cacheTime=Date.now();
          const wing=document.querySelector("#focus-peek.expanded");
          if(wing&&session)session.paint(cache);
        }
        this.refreshed=Date.now();this.oldFocus=this.S.settings.hud?.focus;
        this.draw();
      }catch(err){
        if(rev!==this.rev)return;
        if(!this.d)AB.paint(this.box,btn("retry","重新加载","重新加载"));
        else {this.period=this.d.period;this.draw();}
        this.note(err.message);
      }finally{if(rev===this.rev)this.busy=false;}
    }
    action(a,v){
      if(this.busy)return;
      const d=this.d;
      if(a==="retry")return this.load();
      if(!d)return;
      switch(a){
        case "period":
          if(v===this.period)return;
          this.period=v;this.at=-1;this.d=this.data[v]||d;this.draw();return this.load(); // 滑块先走，读过的时段先给旧数
        case "cat":this.cat=this.cat===v?"":v;this.mode="mix";break;
        case "review":
          if(this.main)location.hash="#desk";else document.dispatchEvent(new CustomEvent("desk-open"));
          return;
        case "chart":this.mode=this.mode===v?"mix":v;this.cat="";break;
        case "back":this.page="summary";break;
        case "apps":case "prefs":case "how":this.page=a;break;
        case "start":return this.load({enabled:true,paused:false});
        case "pause":return this.load({paused:!d.prefs.paused});
        case "focus":return this.load({mode:d.prefs.mode==="focus"?"free":"focus"});
        case "erase":case "cancel":{
          const field=this.$(".ac-erase");field.hidden=a==="cancel";
          if(!field.hidden){field.scrollIntoView({block:"nearest"});field.querySelector("button").focus();}
          return;
        }
        case "confirm":return this.load(null,true);
        case "configure":{
          const form=this.$(".ac-prefs");
          if(!form.reportValidity())return;
          const values={idle:+this.$(".dk-idle").value,retention:+this.$(".dk-days").value,backlog:+this.$(".dk-gate").value,
            exclude:this.$(".dk-ignore").value.split(/[,，\n]/),mode:form.elements.mode.checked?"focus":"free"};
          if(!this.preview)Object.assign(values,{enabled:form.elements.enabled.checked,domains:form.elements.domains.checked,
            paused:d.prefs.enabled&&form.elements.enabled.checked&&d.prefs.paused});
          return this.load(values);
        }
        default:return;
      }
      if(a!=="chart"&&a!=="cat")this.box.scrollTop=0;
      this.draw();
    }
    locate(dial,ev){
      const box=dial.getBoundingClientRect(),x=ev.clientX-box.left-box.width/2,y=ev.clientY-box.top-box.height/2;
      const far=Math.hypot(x,y)/box.width*200,deg=(Math.atan2(x,-y)*180/Math.PI+360)%360,d=this.d,bins=d.bars;
      if(far<44||far>98)return -1;
      const each=(bins[0].end-bins[0].t)/FACE[d.period][0]*360;
      if(d.period==="week")return Math.max(0,Math.min(6,Math.round((far-51)/5.3)))*12+Math.floor(deg/each)%12;
      return bins.findIndex(b=>(deg-angle(b.t+1,d.period)+360)%360<each);
    }
    inspect(i,peek){
      if(i===this.at&&peek===this.peek)return;
      const dial=this.$(".ac-face");
      if(!dial)return;
      this.at=i;this.peek=peek;
      const cat=peek||this.cat;
      dial.classList.toggle("scrub",i>=0);
      dial.querySelector(".at")?.classList.remove("at");
      if(i>=0)dial.querySelector('[data-i="'+i+'"]')?.classList.add("at");
      for(const x of dial.querySelectorAll(".ac-ray i[data-key]"))x.classList.toggle("dim",!!cat&&this.mode==="mix"&&x.dataset.key!==cat);
      dial.classList.toggle("only",!!cat);
      const peak=Math.max(1,...this.d.bars.map(b=>b[this.mode]||0));
      for(const x of dial.querySelectorAll(".ac-cell"))x.style.cssText=cell(this.d.bars[x.dataset.i],this.mode,cat,peak);
      const mid=dial.querySelector(".ac-dial");
      mid._html=null; // 整页重画会把中心写回默认，不能用上次的内容判断要不要更新
      AB.paint(mid,core(this.d,this.mode,cat,i));
      const now=this.$(".ac-now");
      if(now&&(i>=0||this.told>=0)){ // 右边跟着换成那一格；高度先定住，来回指不跳
        if(i>=0&&!(this.told>=0))now.style.minHeight=now.offsetHeight+"px";
        else if(i<0)now.style.minHeight="";
        now.classList.toggle("scrub",i>=0);
        now._html=null;AB.paint(now,detail(this.d,this.mode,this.cat,i,this.main));
      }
      this.told=i;
    }
    draw(){
      const d=this.d,p=d.prefs,summaryPage=this.page==="summary";
      const state=this.preview?"示例":!p.enabled?"未开启":p.paused?"已暂停":d.unavailable?"中断":d.status?"需检查":"";
      const title={summary:"注意力",apps:"应用和分类",prefs:"统计设置",how:"这些数怎么算的"}[this.page];
      const tune=btn("prefs",icon("tune"),"统计设置","ac-tool");
      const header=`<div class="ac-top">${summaryPage&&p.enabled?`<div class="ac-period" data-key="period">${periods.map(([k,t])=>tab("period",k,t,this.period)).join("")}</div>${state?`<span class="ac-state">${state}</span>`:""}`:
          `<div class="ac-title">${summaryPage?icon("wave"):btn("back",icon("back"),"返回","ac-tool")}<h2>${title}</h2></div>`}
        ${summaryPage?`<div class="ac-actions">
          ${p.enabled&&!this.preview?btn("pause",icon(p.paused?"go":"stop"),p.paused?"继续统计":"暂停统计","ac-tool"):""}
          ${this.main?btn("focus",icon("moon"),p.mode==="focus"?"退出专注模式":"开启专注模式","ac-tool "+(p.mode==="focus"?"on":""),"",`aria-pressed="${p.mode==="focus"}"`):""}
          ${tune}</div>`:this.page==="prefs"?"":`<span class="ac-meta">${label(d.period)}</span>`}
      </div>`;
      const content=this.page==="apps"?applications(d,false):this.page==="prefs"?settings(d,this.preview):this.page==="how"?guide(d):
        !p.enabled?empty(this.preview):!this.preview&&d.period==="hour"&&!d.total&&!d.by["离开"]&&!d.status?waiting(d):
        `<div class="ac-main">${face(d,this.mode,this.cat)}<div class="ac-side"><div class="ac-now">${detail(d,this.mode,this.cat,-1,this.main)}</div>
          <div class="ac-bottom">${btn("apps","应用和分类"+icon("right"),"应用排行与分类","ac-app-link")}${btn("how",icon("info")+`<span>${e(focusNote(d))}</span>`,"查看统计口径","ac-tip")}</div></div></div>`;
      const pos=this.box.scrollTop;
      this.box.classList.toggle("stale",this.period!==d.period);
      this.box.dataset.page=this.page;
      AB.paint(this.box,header+(p.enabled&&d.status?`<p class="dk-bad ac-status">${e(d.status)}</p>`:"")+content);
      this.box.scrollTop=pos;
      AB.slide(this.$(".ac-period"));
      const at=this.at,peek=this.peek;this.at=-2;this.told=-1;this.inspect(summaryPage&&this.box.matches(":hover, :focus-within")&&at<d.bars.length?at:-1,summaryPage&&peek||"");
    }
  }
  window.ABCapsule={Panel,show,hide};
})();
