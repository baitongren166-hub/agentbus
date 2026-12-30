// 悬浮窗和主窗口共享一个工单视图；保留输入法、滚动锚点和已展开的命令。
(() => {
  "use strict";
  const {esc:e, avatar, icon}=AB;
  const pages=new WeakMap(), drafts=new Map();
  const labels={staged:"待启动",queued:"排队",running:"进行中",steering:"改向中",stopping:"正在停",replied:"待验收",stopped:"已停止",taken:"已接管",paused:"已暂停",transferred:"已转交",failed:"未完成"};
  const state=r=>r.review==="accepted"?"已验收":r.review==="changes"?"需修改":r.legacy?(r.state==="failed"?"未完成":"历史"):(labels[r.state]||r.state);
  const sec=t=>t>=3600?Math.floor(t/3600)+" 时 "+Math.floor(t/60%60)+" 分":t>=60?Math.floor(t/60)+" 分":Math.max(0,Math.floor(t))+" 秒";
  const when=t=>t?new Date(t*1000).toLocaleTimeString("zh-CN",{hour12:false,hour:"2-digit",minute:"2-digit"}):"";
  const day=t=>t?(new Date(t*1000).toDateString()===new Date().toDateString()?"":(new Date(t*1000).getMonth()+1)+"/"+new Date(t*1000).getDate()+" ")+when(t):"";
  const ago=t=>sec(Date.now()/1000-t);
  const btn=(a,label,v="",cls="",tip="")=>`<button type="button" class="${cls}" data-dk="${e(a)}" data-v="${e(v)}" title="${e(tip||label)}">${label}</button>`;
  const opts=(items,sel)=>items.map(([k,label])=>`<option value="${e(k)}" ${k===sel?"selected":""}>${e(label)}</option>`).join("");
  const avatarFor=(s,k,z)=>avatar(s.agents?.find(a=>a.id===k)||{id:k,name:k,color:"#928cba",state:"off"},z);
  const markup=t=>e(t).replace(/\*\*([^*]+)\*\*/g,"<strong>$1</strong>").replace(/`([^`\n]+)`/g,"<code>$1</code>");
  async function api(action,data={},method="GET") {
    const args=new URLSearchParams(Object.entries(data).filter(([,v])=>v!=null));
    const res=await fetch("/api/desk/"+action+(method==="GET"?"?"+args:""),method==="GET"?{cache:"no-store"}:{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    const d=await res.json();
    if (!res.ok||d.error) throw Error(d.error||"请求失败");
    return d;
  }
  const put=(a,d)=>api(a,d,"POST");
  // 任务交代和回复里常见的几种 Markdown：标题、列表、表格、代码块；链接只留文字
  const inline=t=>markup(t).replace(/\[([^\]\n]+)\]\([^)\n]*\)/g,"$1");
  const md=t=>String(t||"").split(/^```.*$/m).map((part,i)=>{
    if(i%2)return `<pre>${e(part.replace(/^\n|\n$/g,""))}</pre>`;
    let out="",list="",para=[],rows=[];
    const table=()=>{
      if(rows.length>1&&/^[\s|:-]+$/.test(rows[1])){
        const cells=r=>r.trim().replace(/^\||\|$/g,"").split("|").map(c=>inline(c.trim()));
        out+=`<div class="dk-table"><table><tr>${cells(rows[0]).map(c=>`<th>${c}</th>`).join("")}</tr>${rows.slice(2).map(r=>`<tr>${cells(r).map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")}</table></div>`;
      }else if(rows.length)out+=`<p>${rows.map(inline).join("\n")}</p>`;
      rows=[];
    };
    const flush=()=>{if(para.length)out+=`<p>${para.map(inline).join("\n")}</p>`;para=[];};
    const end=()=>{if(list)out+=`</${list}>`;list="";};
    for(const line of part.split("\n")){
      let m;
      if(/^\s*\|.*\|\s*$/.test(line)){flush();end();rows.push(line);continue;}
      table();
      if(!line.trim()){flush();continue;}
      if(m=line.match(/^#{1,6}\s+(.+)$/)){flush();end();out+=`<h5>${inline(m[1])}</h5>`;continue;}
      if(m=line.match(/^\s*(?:([-*•])|(\d+)[.)、])\s+(.+)$/)){
        flush();const kind=m[1]?"ul":"ol";
        if(list!==kind){end();out+=kind==="ol"&&m[2]!=="1"?`<ol start="${m[2]}">`:`<${kind}>`;list=kind;}
        out+=`<li>${inline(m[3])}</li>`;continue;
      }
      if(list&&/^\s{2,}\S/.test(line)){out=out.replace(/<\/li>$/,"\n"+inline(line.trim())+"</li>");continue;}
      end();para.push(line);
    }
    table();flush();end();return out;
  }).join("");
  // 命令只留真正要看的那段：去掉外层 shell、开头的变量赋值和切目录
  const command=t=>{
    let s=String(t||"").replace(/^(?:\/usr)?\/bin\/(?:ba|z)?sh -[a-z]+ /,"").trim();
    const q=s!==t&&/^['"]/.test(s)?s[0]:"";
    if(q){
      s=s.slice(1);if(s.endsWith(q)&&!s.endsWith("\\"+q))s=s.slice(0,-1);
      s=q==="'"?s.replace(/'"'"'|'\\''|'"'/g,"'"):s.replace(/\\(["$`\\])/g,"$1");
    }
    const short=s.replace(/^(?:\s*(?:export\s+)?[A-Za-z_]\w*=(?:"[^"]*"|'[^']*'|[^\s;&]*)\s*(?:;|&&|\n)\s*|\s*cd\s+[^;&\n]+(?:;|&&|\n)\s*)+/,"").trim();
    return short||s;
  };
  const view=(el,h)=>{if(el&&el._stamp!==h){el._stamp=h;el.innerHTML=h;}};
  const active=r=>!r.end&&!r.legacy;
  const kinds={command:"命令",tool:"工具",file:"文件",plan:"计划",user:"任务",control:"人工",stderr:"标准错误",progress:"进度",system:"系统",error:"失败",stdout:"输出"};
  const fold=x=>["command","tool","file","plan","stdout"].includes(x.kind);
  function row(x,mode){
    const type=x.kind, failed=x.code>0||["error","failed","cancelled"].includes(x.status);
    const status=x.code!=null?(x.code?"失败 "+x.code:"✓"):({running:"执行中",in_progress:"执行中",inProgress:"执行中",ACTIVE:"执行中",completed:"✓",DONE:"✓",failed:"失败"})[x.status]||x.status;
    const h=e(x.text||"");
    const more=x.n>[...x.text].length||x.more;
    // 任务交代和长回复：先露开头，点开看全文
    if(type==="user"||((type==="say"||type==="reply")&&more)){
      const long=more||x.text.length>220||x.text.split("\n").length>5;
      const name=type==="user"?"任务交代":"回复";
      if(!long)return `<div class="dk-brief"><small>${name}</small><div class="dk-md">${md(x.text)}</div></div>`;
      const lead=x.text.replace(/[#*`>]+/g,"").replace(/\s+/g," ").trim().slice(0,180);
      return `<details class="dk-brief" data-seq="${x.seq}"><summary><small>${name}</small><span>${e(lead)}</span></summary><div class="dk-detail dk-md">${more?"":md(x.text)}</div></details>`;
    }
    if (fold(x)||more) {
      const title=type==="command"?e(command(x.text)):h;
      const prefix=type==="command"?"":type==="stdout"?"":(kinds[type]||"消息")+"  ";
      return `<details class="dk-block ${failed?"dk-bad":""}" data-seq="${x.seq}" ${mode===1?"open":""}><summary><span class="dk-cmd">${prefix}${title.replace(/\s+/g," ")}</span><span class="${x.code===0||status==="✓"?"dk-ok":""}">${e(status)}</span></summary><div class="dk-detail">${more?"":`<pre>${h}</pre>`}</div></details>`;
    }
    if (type==="say"||type==="reply") return `<div class="dk-say"><div class="dk-md">${md(x.text)}</div></div>`;
    return `<div class="dk-event dk-${e(type)}"><small>${e(kinds[type]||"")}</small><p>${h}</p></div>`;
  }

  // 连着的工具步骤合成一行，只说干了什么；点开看每一步
  const LOOK=/^(?:ls|cat|head|tail|rg|grep|egrep|find|wc|stat|file|tree|pwd|which|du|sed -n|git (?:status|log|diff|show))\b/;
  const base=t=>String(t).split(/[\\/]/).pop();
  const failed=x=>x.code>0||["error","failed"].includes(x.status);
  function stepOf(x){
    if(x.kind==="file")return "edit";
    if(x.kind==="plan"||x.kind==="stdout")return x.kind;
    if(x.kind==="command")return LOOK.test(command(x.text))?"look":"run";
    const name=(x.text||"").trim().split(/[\s:：(]/)[0];
    return /^(?:Read|Grep|Glob|LS|NotebookRead|view)$/i.test(name)?"look":/^(?:Edit|Write|MultiEdit|NotebookEdit|apply_patch)$/i.test(name)?"edit":/^(?:TodoWrite|update_plan)$/i.test(name)?"plan":/^(?:WebSearch|WebFetch|web_search)$/i.test(name)?"web":"tool";
  }
  const running=x=>["running","in_progress","inProgress","ACTIVE"].includes(x.status)&&x.code==null;
  function runLine(list,live){
    const n={},files=new Set();
    for(const x of list){const k=stepOf(x);n[k]=(n[k]||0)+1;if(x.kind==="file")String(x.text||"").split("、").filter(f=>/\.\w+$/.test(f.trim())).forEach(f=>files.add(base(f.trim())));}
    const bad=list.filter(failed).length,last=list[list.length-1],spent=last.ts-list[0].ts;
    const given=list.map(x=>x.kind==="file"&&/^交付.*文件/.exec(x.text)?.[0]).filter(Boolean).pop(),names=[...files],edit=names.length?"改了 "+names.slice(0,2).join("、")+(names.length>2?` 等 ${names.length} 个文件`:""):n.edit?`改了 ${n.edit} 处`:"";
    const parts=[given||edit,given&&names.length&&edit,n.run&&`跑了 ${n.run} 条命令`,n.look&&`查看 ${n.look} 次`,n.web&&`上网查 ${n.web} 次`,n.tool&&`用工具 ${n.tool} 次`,n.plan&&"更新计划"].filter(Boolean);
    const now=live&&running(last)&&stepOf(last)!=="stdout"?(last.kind==="command"?command(last.text):last.text).replace(/\s+/g," ").slice(0,140):"";
    return `<span class="dk-run-t">${now?`<i></i>正在 <code>${e(now)}</code>`:parts.length?parts.map(t=>`<span>${e(t)}</span>`).join(""):`<span>${list.length} 段输出</span>`}</span>${bad?`<span class="dk-run-bad">${bad} 步没成功</span>`:""}<small>${now?`第 ${list.length} 步`:spent>=5?sec(spent):""}</small>`;
  }

  class Workspace {
    constructor(root,S,screen,id,main) {
      this.root=root; this.S=S; this.screen=screen; this.main=main; this.selected=id||""; this.mode=0; this.items=[]; this.query="";
      this.$=s=>root.querySelector(s);
      this.area=S.project_key||S.project||"通用";
      this.scope=""; this.current=null; this.feed=[]; this.busy=false;
      this.controller=new AbortController();
      root.addEventListener("click",ev=>{
        const b=ev.target.closest("[data-dk]");
        if(!b)return;
        ev.preventDefault();ev.stopPropagation();
        this.action(b.dataset.dk,b.dataset.v,b).catch(err=>this.notify(err.message,true));
      });
      root.addEventListener("input",ev=>{
        if(ev.target.matches(".dk-input")){drafts.set(this.selected,ev.target.value);this.compose(true);}
        if(ev.target.matches(".dk-q")){
          clearTimeout(this.filterT);
          this.filterT=setTimeout(()=>{this.query=ev.target.value.trim();this.reset();this.read(true);},260);
        }
      });
      root.addEventListener("keydown",ev=>{ // 回车发送，Shift+回车换行；输入法选字时的回车不算
        if(!ev.target.matches(".dk-input")||ev.key!=="Enter"||ev.shiftKey||ev.isComposing||ev.keyCode===229)return;
        ev.preventDefault();
        if(ev.target.value.trim())this.$(".dk-send:not(:disabled)")?.click();
      });
      for(const t of ["focusin","focusout"])root.addEventListener(t,ev=>{if(ev.target.matches(".dk-input"))this.compose();});
      root.addEventListener("change",ev=>{
        const el=ev.target;
        if(el.matches(".dk-choice"))this.pick(el.value);
        if(el.matches(".dk-project")){this.scope=el.value;this.selected="";this.reset();this.update(true);}
        if(el.matches(".dk-area")){this.area=el.value;this.knowledge();}

      });
      root.addEventListener("toggle",ev=>{
        const el=ev.target;
        if(el.matches("details[data-seq]")&&el.open&&el.isConnected)this.full(el).catch(err=>this.notify(err.message,true));
      },true);
      root.classList.add("dk");
      root.classList.toggle("dk-main",main);
      root.innerHTML=`<div class="dk-msg" role="status" hidden></div><div class="dk-canvas"></div>`;
      this.box=this.$(".dk-canvas");
      if(screen==="memory")this.knowledge();
      else this.shell();
      this.timer=setInterval(()=>{
        if(!root.isConnected){clearInterval(this.timer);this.controller.abort();return;}
        if(root.getClientRects().length&&document.visibilityState!=="hidden"&&!this.locked){
          if(screen==="desk")this.update();

        }
      },main?2400:1800);
    }
    wake(){
      if(this.screen==="desk")this.update();
      else if(this.screen==="memory"&&Date.now()-(this.readAt||0)>30000&&!this.root.querySelector(".dk-find")?.value&&!this.locked)this.knowledge();
    }
    back(){
      const sheet=this.$(".dk-sheet");
      if(sheet&&!sheet.hidden){this.close();return true;}
      return false;
    }
    notify(msg,bad=false){
      const el=this.$(".dk-msg");
      if(!el)return;
      el.textContent=msg;el.hidden=false;el.classList.toggle("dk-bad",bad);
      clearTimeout(this.noteT);this.noteT=setTimeout(()=>el.hidden=true,bad?6800:3200);
    }
    shell(){
      this.box.innerHTML=`<div class="dk-alerts"></div><div class="dk-grid"><aside class="dk-list"></aside><section class="dk-view">
        <div class="dk-head"></div>
        <div class="dk-tools"></div>
        <div class="dk-log" role="log" aria-label="CLI 公开工作记录" aria-live="off"></div>
        ${this.main?"":`<button class="dk-latest" data-dk="jump" hidden>回到最新 ↓</button>`}
        <div class="dk-bottom"></div></section></div><div class="dk-sheet" hidden></div>`;
      this.log=this.$(".dk-log");
      const latest=this.$(".dk-latest");
      if(latest)this.log.addEventListener("scroll",()=>{latest.hidden=this.log.scrollHeight-this.log.scrollTop-this.log.clientHeight<120;},{passive:true});
      this.update(true);
    }
    reset(){
      this.feed=[];this.opened=null;this.older=false;this.rawExpanded=false;this.rawBefore=null;this.seq=(this.seq||0)+1;this.edited="";this.rawText="";
      if(this.log) this.log.innerHTML="";
    }
    member(k){return this.S.agents.find(a=>a.id===k)?.name||k;}
    projectPairs(){
      const raw=this.S.projects||[];
      const list=(Array.isArray(raw)?raw:Object.keys(raw)).map(k=>typeof k==="string"?k:k.name).filter(Boolean);
      return [...new Set([this.area,...list,...this.items.map(r=>r.project),"通用"])].filter(x=>x&&!x.startsWith("_")).map(k=>[k,k]);
    }
    async update(force=false){
      if(this.busy&&!force)return;
      const token=this.fetchToken=(this.fetchToken||0)+1;
      this.busy=true;
      try{
        const d=await api("overview",{project:this.scope});
        if(token!==this.fetchToken)return;
        this.data=d;
        if (this.legacy&&(!this.history||force))this.history=(await api("history",{project:this.scope,limit:150})).jobs;
        this.items=[...d.jobs,...(this.legacy?this.history||[]:[])];
        if(this.awaitChild){
          const child=this.items.find(r=>r.job===this.awaitChild);
          if(child){this.selected=child.id;this.awaitChild="";this.reset();}
          else if(Date.now()-this.startWait>15000){
            this.notify("未收到执行器确认，请查看工单 "+this.awaitChild,true);this.awaitChild="";
          }
        }
        const id=this.selected;
        this.current=this.items.find(r=>r.id===this.selected)||(!this.main&&this.items.find(active))||this.items[0];
        this.selected=this.current?.id||"";
        if(id!==this.selected){this.query="";this.reset();}
        const j=this.current, agent=j&&this.member(j.agent), all=this.items, narrow=this.root.clientWidth<=610;
        const mode=d.mode==="focus";
        const alert=d.alerts.find(n=>n.type==="health" && Date.now()-n.t*1000<6000)
          || d.alerts.find(n=>n.type!=="health");
        view(this.$(".dk-alerts"),alert?`<div class="dk-banner ${alert.type==="health"?"dk-bad":""}"><button class="dk-expand-alert" data-dk="open-alert" data-v="${alert.seq}" title="展开完整提醒">${e(alert.short||alert.text.split("\n")[0])}</button>${btn("dismiss","×",alert.seq,"","收起提醒")}</div>`:"");
        const filter=`<select class="dk-project" aria-label="筛选项目">${opts([["","全部项目"],...this.projectPairs()],this.scope)}</select>`;
        if(this.main||!narrow){
          const top=this.$(".dk-joblist")?.scrollTop||0,box=this.$(".dk-list"),was=box._stamp;
          view(box,this.main?`<div class="dk-lhead"><a class="dk-back" href="#log">${icon("chev")}记录</a>${btn("history","历史","",this.legacy?"on":"",this.legacy?"收起历史":"看以前的工单")}${btn("new","＋ 派活","","dk-primary")}</div>${filter}<div class="dk-joblist">${this.groups(all)}</div>`:`<div class="dk-lhead">${filter}${btn("history","历史","",this.legacy?"on":"",this.legacy?"收起历史":"看以前的工单")}${btn("new","派活","","dk-primary")}</div><div class="dk-joblist">${this.groups(all)}</div>`);
          if(was!==box._stamp)this.$(".dk-joblist").scrollTop=top;
        }
        let h="";
        if(j){
          const desc=`${agent} · ${state(j)}${j.total?" · 本单 "+j.done+"/"+j.total+j.unit:""} · ${j.project}${j.batch?" / "+j.batch:""}${j.owner?" · "+this.member(j.owner)+" 派发":""}`;
          const pick=all.length>1&&narrow?`<select class="dk-choice" aria-label="切换工单">${this.main?opts(all.map(r=>[r.id,(r===j?"":this.member(r.agent)+" · ")+(r.task||r.id)]),j.id):this.sorted(all).map(([t,l])=>`<optgroup label="${t}（${l.length}）">${opts(l.map(r=>[r.id,(r.task||r.id)+(r===j?"":" · "+this.member(r.agent))]),j.id)}</optgroup>`).join("")}</select>`:`<b title="${e(j.task)}">${e(j.task||agent)}</b>`;
          const picture=avatarFor(this.S,j.agent,34);
          h=this.main?`<div class="dk-person">${picture}<div>${pick}<small title="${e(desc)}">${e(desc)}</small></div></div>`
            :`<div class="dk-person"><span class="client-face">${picture}</span><div>${pick}<small title="${e(desc)}">${e(agent)} · <i class="dk-${e(j.state)}">${e(state(j))}</i>${j.total?` · ${j.done}/${j.total} ${e(j.unit)}`:""} · <span class="dk-stat"></span></small></div></div>`;
        }
        const head=this.$(".dk-head"), before=head._stamp;
        const modes=j?`<div class="dk-modes">${["对话","终端文本","JSONL"].map((v,i)=>btn("mode",v,i,i===this.mode?"on":"")).join("")}</div>`:"";
        view(head,h+(this.main?this.controls(j)+modes:j?this.controls(j)+btn("tools",icon("search"),"",this.more?"on":"","搜索、切换记录格式"):"")+(narrow?btn("new","＋","","dk-add","派活"):""));
        if(!this.main)this.$(".dk-view").style.setProperty("--done",j?.total&&active(j)?Math.min(100,j.done/j.total*100)+"%":"0%");
        if(!this.main && (before!==head._stamp || this.root.dataset.job!==(j?.id||"") || this.root.dataset.agent!==(j?.agent||"") || this.root.dataset.model!==(j?.model||""))){
          this.root.dataset.job=j?.id||"";
          this.root.dataset.agent=j?.agent||"";
          this.root.dataset.model=j?.model||"";
          this.root.dispatchEvent(new CustomEvent("desk-selection",{bubbles:true}));
        }
        if(!j){
          this.log.innerHTML=`<div class="dk-empty">${icon("quests")}<b>当前没有工单</b><p>派活后，在这里查看队员的 CLI 记录。</p><div class="dk-line">${btn("history",this.legacy?"返回":"历史工单")}${btn("new","派活","","dk-primary")}</div></div>`;
          this.$(".dk-tools").innerHTML="";this.$(".dk-bottom").innerHTML="";
          if(!this.main)this.$(".dk-tools").hidden=true;
          return;
        }
        const group=d.groups.find(g=>g.g===j.g);
        const stamp=`${j.id}|${this.mode}|${j.freeze}|${this.legacy}|${j.state}|${narrow}`;
        if(!this.main)this.$(".dk-tools").hidden=!this.more&&!narrow;
        if(this.toolbar!==stamp||!this.$(".dk-tools").childElementCount){
          this.toolbar=stamp;
          this.$(".dk-tools").innerHTML=`${narrow?filter+btn("history","历史","",this.legacy?"on":""):""}${this.main||!narrow||this.more?`${this.main?"":modes}${this.mode!==2?`<input class="dk-q" type="search" placeholder="搜索记录" aria-label="搜索记录" value="${e(this.query)}">`:""}`:""}${this.main?`<span class="dk-stat"></span>`:`<span class="dk-gap"></span>`}${j.g?btn("group","本组"):""}${this.main?btn("jump","末尾 ↓"):""}${btn("copy","复制") }`;
        }
        const stat=this.$(".dk-stat");
        if(stat){
          const silence=j.touched&&!j.end&&Date.now()/1000-j.touched>90;
          stat.textContent=when(j.start)+" · "+(j.end?sec(j.end-j.start):"运行 "+ago(j.start))+(silence?" · "+ago(j.touched)+"无输出":"");
          stat.title=group?.summary||stat.textContent;
        }
        this.actions(j);
        const revision=[j.id,j.state,j.touched,j.end,this.mode,this.query].join("/");
        if(force||this.edited!==revision||(!j.end&&this.mode===2)){
          await this.read(force);
          this.edited=revision;
        }
      }catch(err){this.notify(err.message,true);}
      finally{if(token===this.fetchToken)this.busy=false;}
    }
    // 工单列表按「现在要不要管」分组，组内顺序不变
    sorted(all){
      const kind=r=>r.legacy?4:r.child?3:["failed","paused"].includes(r.state)||r.review==="changes"?2:!r.end?0:r.state==="replied"&&!r.review?1:3;
      return ["进行中","待验收","需要处理","已完成","历史"].map((t,i)=>[t,all.filter(r=>kind(r)===i)]).filter(([,l])=>l.length);
    }
    groups(all){
      return this.sorted(all).map(([t,l])=>`<h4>${t}<span>${l.length}</span></h4>`+l.map(r=>`<button data-dk="select" data-v="${e(r.id)}" class="dk-job ${this.selected===r.id?"on":""} ${!this.main&&r.end>ABDesk.newSince?"dk-new":""}" ${this.selected===r.id?'aria-current="true"':""}>${avatarFor(this.S,r.agent,26)}<span><em data-notr title="${e(r.task||r.id)}">${e(r.task||r.id)}</em><small>${e(this.member(r.agent))} · ${!this.main&&!r.end&&r.total?`${r.done}/${r.total} ${e(r.unit)}`:day(r.start)}${["待验收","进行中"].includes(state(r))||r.legacy?"":` · <i class="dk-${e(r.state)}">${e(state(r))}</i>`}</small></span></button>`).join("")).join("")||`<p class="dk-hint">没有工单</p>`;
    }
    // 管这一单本身的开关，跟下面说话的地方分开
    controls(j){
      if(!j||j.child||j.legacy)return "";
      const on=active(j)&&j.state!=="staged";
      if(!on&&j.state!=="paused")return "";
      return `<div class="dk-ctl">${on?btn("pause",icon("pause"),"","","暂停：之后可以接着跑"):""}${btn("stop",icon("halt"),"","","停止这一单")}${on?btn("take",icon("term"),"","","接管：在终端里自己来"):""}</div>`;
    }
    actions(j){
      const name=this.member(j.agent),S=this.S,who=S.agents.find(a=>a.id===j.agent);
      const send=(a,tip)=>btn(a,icon("send"),"","dk-send",tip);
      let mood="idle",hint="",place="",right="",plain="";
      if(j.legacy)plain="<small>以前的工单，只能看</small>";
      else if(j.child)plain=`<small>后面接着派了一单</small>${btn("child","查看后续工单",j.child,"dk-primary")}`;
      else if(j.state==="staged")plain=`<small>还在排队，没开始</small>${btn("pause","先不跑")}${btn("stop","取消排队","","dk-bad")}`;
      else if(j.state==="taken")plain=`<small>已交给终端</small>${btn("accept","验收","","dk-primary")}`;
      else if(active(j)){
        mood="work";place=`告诉 ${name} 接下来怎么改…`;
        hint=j.kind==="codex"?"插话，不打断手上的活":"会打断当前这一步，按新要求接着做";right=send("steer","发送");
      }else if(j.state==="replied"&&j.review!=="accepted"){
        mood="done";place=`哪里要改，直接跟 ${name} 说；没问题就验收`;hint="带着意见继续做";
        right=btn("changes","只记意见","","dk-typed","记下意见，先不让他改")+btn("redo","退回重做","","dk-send dk-label dk-typed")+btn("accept",icon("check")+"验收","","dk-primary dk-blank");
      }else if(j.state==="paused"){
        mood="queue";place=`有新要求就写在这里，没有就直接继续`;hint="带着这句话继续";
        right=btn("continue","继续","","dk-send dk-label");
      }else{
        const done=j.review==="accepted";
        mood=done?"idle":"wait";place=done?`还想让 ${name} 接着做什么…`:`告诉 ${name} 怎么接着做…`;hint="接着这一单续跑";
        right=btn("continue","续跑","","dk-send dk-label"+(done?" dk-need":""));
      }
      const sig=[j.id,mood,place,hint,right,plain].join("|"),box=this.$(".dk-bottom");
      if(this.footer===sig&&box.childElementCount)return;
      const was=document.activeElement===this.$(".dk-input")&&box.dataset.for===j.id?[this.$(".dk-input").selectionStart,this.$(".dk-input").selectionEnd]:null;
      this.footer=sig;this.mood=mood;
      box.dataset.for=j.id;box.classList.toggle("dk-plain",!!plain);
      const more=j.legacy?"":btn("files",icon("folder")+"产物")+btn("remember",icon("star")+"记一条");
      box.innerHTML=plain?`<div class="dk-bar">${plain}<span class="dk-gap"></span>${more}</div>`
        :`<div class="dk-card"><span class="dk-who">${who?ABFig.html(who,mood):""}</span><textarea class="dk-input" rows="1" placeholder="${e(place)}" aria-label="给 ${e(name)} 的话">${e(drafts.get(j.id)||"")}</textarea>
          <div class="dk-bar">${more}${active(j)?"":btn("transfer",icon("swap")+"转交","","","换个人接着做")}<span class="dk-hint2">${e(hint)}</span>${right}</div></div>`;
      const t=this.$(".dk-input");
      if(was&&t){t.focus({preventScroll:true});t.setSelectionRange(...was);}
      this.compose();
    }
    // 输入框跟着字数长高；打字时小人抬头听
    compose(typing){
      const t=this.$(".dk-input"),card=this.$(".dk-card");
      if(!t)return;
      const log=this.log,end=log.scrollHeight-log.scrollTop-log.clientHeight<34,has=!!t.value.trim();
      t.style.height="0";t.style.height=Math.min(t.scrollHeight,118)+"px";t.style.overflowY=t.scrollHeight>118?"auto":"hidden";
      if(end)log.scrollTop=log.scrollHeight;
      card.classList.toggle("has",has);
      for(const b of card.querySelectorAll('.dk-send[data-dk="steer"],.dk-need'))b.disabled=!has;
      const fig=card.querySelector("ab-fig"),set=m=>fig&&fig.getAttribute("mood")!==m&&fig.setAttribute("mood",m);
      clearTimeout(this.listenT);
      if(document.activeElement!==t)set(this.mood);
      else if(typing){set("think");this.listenT=setTimeout(()=>set("listen"),1600);}
      else set("listen");
    }
    async pick(id){
      if(id===this.selected){this.close();return;}
      this.selected=id;this.query="";this.reset();this.close();
      this.current=this.items.find(row=>row.id===id);
      this.$(".dk-bottom").innerHTML="";
      this.$(".dk-tools").innerHTML="";
      this.footer="";this.toolbar="";
      await this.update(true);
    }
    async read(force=false,prepend=false){
      if(!this.current)return;
      const j=this.current,el=this.log,gen=this.seq,mode=this.mode;
      const older=prepend?(mode===2?this.rawBefore:this.feed[0]?.seq):null;
      const doc=await api(mode===2?"raw":"timeline",{id:j.id,legacy:j.legacy?1:0,q:this.query,before:older});
      if(this.selected!==j.id||gen!==this.seq||mode!==this.mode)return;
      const follow=el.scrollHeight-el.scrollTop-el.clientHeight<34&&!el.querySelector("details[open]")&&!prepend;
      const prev=el.scrollHeight,top=el.scrollTop;
      if(mode===2){
        if(!prepend&&this.rawBefore!==null&&this.rawExpanded&&!force)return;
        this.rawBefore=doc.before;this.rawExpanded=prepend;this.rawText=prepend?doc.text+"\n"+this.rawText:doc.text;
        el.innerHTML=(doc.before?btn("more","加载更早记录"):"")+`<pre class="dk-raw">${e(this.rawText||"尚无公开事件")}</pre>`;
      }else{
        const previous=this.feed;
        const bySeq=new Map(previous.map(r=>[r.seq,r]));
        for(const x of doc.items)bySeq.set(x.seq,x);
        this.feed=Array.from(bySeq.values()).sort((a,b)=>a.seq-b.seq);
        if(!previous.length||prepend)this.older=doc.older;
        el.querySelector(".dk-hint")?.remove();
        if(!this.feed.length)el.innerHTML=`<p class="dk-hint">${this.query?"没有匹配的记录":"等待执行器写出公开记录…"}</p>`;
        if(this.older&&!el.querySelector('[data-dk="more"]'))el.insertAdjacentHTML("afterbegin",btn("more","加载更早记录"));
        let next=null;
        for(let i=this.feed.length-1;i>=0;--i){
          const x=this.feed[i],key=JSON.stringify(x);
          let node=el.querySelector('[data-event="'+x.seq+'"]');
          if(!node||node._record!==key){
            const open=node?.querySelector("details")?.open;
            if(!node){
              node=document.createElement("div");node.dataset.event=x.seq;
              el.insertBefore(node,next);
            }
            node._record=key;node.innerHTML=row(x,mode);
            const details=node.querySelector("details");
            if(details&&(open||mode===1)) {details.open=true;this.full(details).catch(err=>this.notify(err.message,true));}
          }
          next=node;
        }
        if(!this.older)el.querySelector('[data-dk="more"]')?.remove();
        this.foldRuns(el,mode,j);
      }
      if(prepend)el.scrollTop=el.scrollHeight-prev+top;
      else if(follow||(!prev&&!this.query))el.scrollTop=el.scrollHeight;
      else el.scrollTop=top;
    }
    foldRuns(el,mode,j){
      const old=new Map([...el.querySelectorAll(":scope>.dk-run")].map(x=>[x.dataset.run,x])),opened=this.opened||(this.opened=new Set());
      let list=[];
      const node=x=>el.querySelector('[data-event="'+x.seq+'"]');
      const end=last=>{
        const run=list;list=[];
        const group=run.length>1&&mode===0&&!this.query,open=group&&run.some(x=>opened.has(x.seq));
        for(const x of run){const n=node(x);if(n){n.hidden=group&&!open;n.classList.toggle("dk-in",group);}if(open)opened.add(x.seq);}
        if(!group)return;
        const key=String(run[0].seq);
        let head=old.get(key);old.delete(key);
        if(!head){head=document.createElement("button");head.type="button";head.className="dk-run";head.dataset.dk="run";head.dataset.run=key;}
        head._run=run;head.setAttribute("aria-expanded",open);
        view(head,runLine(run,last&&active(j)));
        const first=node(run[0]);
        if(first&&first.previousElementSibling!==head)first.before(head);
      };
      for(const x of this.feed){if(fold(x))list.push(x);else end(false);}
      end(true);
      for(const x of old.values())x.remove();
    }
    fullText(box,text){
      const rich=box.classList.contains("dk-md"),el=document.createElement(rich?"div":"pre");
      if(rich)el.innerHTML=md(text);else el.textContent=text;
      return el;
    }
    async full(el){
      const box=el.querySelector(".dk-detail");
      if(box.childElementCount||box._loading)return;
      box._loading=true;
      try{
        const d=await api("timeline",{id:this.selected,seq:el.dataset.seq,legacy:this.current.legacy?1:0,offset:box._offset||0});
        if(!el.isConnected)return;
        box.append(this.fullText(box,d.content));
        const n=d.offset+[...d.content].length;
        if(n<d.total)box.insertAdjacentHTML("beforeend",btn("expand","继续展开 · 剩余 "+(d.total-n)+" 字",n));
      }finally{box._loading=false;}
    }
    sheet(html){
      const box=this.$(".dk-sheet");
      box.hidden=false;box.innerHTML=`<div class="dk-sheet-head">${btn("back","‹ 返回")}<span></span>${btn("back","×","","","关闭")}</div><div class="dk-inside">${html}</div>`;
      this.locked=true;
    }
    close(){const el=this.$(".dk-sheet");if(el){el.hidden=true;el.innerHTML="";}this.locked=false;}


    agents(omit=""){return (this.S.agents||[]).filter(a=>a.id!==omit&&!a.sealed&&a.id!=="claude"&&a.state!=="absent"&&a.billing!=="manual").map(a=>[a.id,a.name]);}
    async action(a,v,b){
      if(b.closest(".dk-bottom") && b.closest(".dk-bottom").dataset.for!==this.selected)return;
      const j=this.current,t=this.$(".dk-input")?.value.trim()||"",id=j?.id;
      if(a==="select")return this.pick(v);
      if(a==="mode"){this.mode=Number(v);this.reset();this.toolbar="";return this.update(true);}
      if(a==="more")return this.read(false,true);
      if(a==="tools"){
        this.more=!this.more;this.toolbar="";
        if(!this.more&&(this.query||this.mode)){this.query="";this.mode=0;this.reset();}
        await this.update(true);if(this.more)this.$(".dk-q")?.focus();return;
      }
      if(a==="run"){
        const seen=this.opened,open=b._run.some(x=>seen.has(x.seq));
        for(const x of b._run)open?seen.delete(x.seq):seen.add(x.seq);
        this.foldRuns(this.log,this.mode,j);return;
      }
      if(a==="jump"){this.log.scrollTop=this.log.scrollHeight;return;}
      if(a==="copy"){
        const chosen=window.getSelection().toString();
        const text=chosen||this.log.innerText;
        if(!text)return;
        try{await navigator.clipboard.writeText(text);}
        catch{const field=document.createElement("textarea");field.value=text;this.root.append(field);field.select();const ok=document.execCommand("copy");field.remove();if(!ok)throw Error("复制失败，请选择文字复制");}
        this.notify(chosen?"已复制选中文字":"已复制当前可见记录");return;
      }
      if(a==="child")return this.pick(v);
      if(a==="expand"){
        const box=b.parentElement;
        const d=await api("timeline",{id,legacy:j.legacy?1:0,seq:b.closest("details").dataset.seq,offset:v});
        b.before(this.fullText(box,d.content));const n=d.offset+[...d.content].length;
        if(n===d.total)b.remove();else{b.dataset.v=n;b.textContent="继续展开 · 剩余 "+(d.total-n)+" 字";}
        return;
      }
      if(a==="history"){this.legacy=!this.legacy;this.scope=this.$(".dk-project")?.value||"";this.history=null;
        if(this.legacy){this.history=(await api("history",{project:this.scope})).jobs;this.selected=this.history[0]?.id||"";if(!this.selected)this.notify("暂无历史记录");}
        else this.selected="";
        this.query="";this.reset();this.toolbar="";return this.update(true);}
      if(a==="back"){this.close();return this.update(true);}
      if(a==="open-alert"){
        const note=this.data.alerts.find(n=>String(n.seq)===v);
        if(note)this.sheet(`<h3>${note.type==="health"?"请求异常":"工单进度"}</h3><p class="dk-alert-text">${e(note.text)}</p>${btn("back","返回工单") }`);
        return;
      }
      if(a==="dismiss"){await put("dismiss",{seq:v});return this.update(true);}
      if(a==="group"){
        const g=this.data.groups.find(g=>g.g===j.g);
        this.sheet(`<h3>${e(j.label||j.project)}</h3><p>${e(g.summary)}</p><div class="dk-line">${btn("gate",j.freeze?"恢复接单":"暂停接单",j.freeze?"unfreeze":"freeze")}${g.missing?btn("gate","本组已派齐","seal"):""}</div>${this.items.filter(r=>r.g===j.g).map(r=>`<button class="dk-selectrow" data-dk="select" data-v="${e(r.id)}">${avatarFor(this.S,r.agent,26)}<span>${e(r.task)}</span><small>${e(state(r))}</small></button>`).join("")}`);return;
      }
      if(a==="gate"){await put("group",{group:j.g,action:v});this.close();return this.update(true);}
      if(a==="new"||a==="transfer"){
        const transfer=a==="transfer",agents=this.agents(transfer?j.agent:"");
        this.sheet(`<h3>${transfer?"转交剩余工作":"派一单"}</h3><div class="dk-line">${!transfer?`<select class="dk-target-project" aria-label="项目">${opts(this.projectPairs(),this.scope||this.area)}</select>`:""}<select class="dk-worker" aria-label="队员">${opts(agents,"")}</select></div>
          <textarea class="dk-task" placeholder="${transfer?"说明接手要求…":"交代要做的事和验收标准…"}">${transfer?e(t):""}</textarea>
          ${!transfer?`<div class="dk-fields"><input class="dk-tag" placeholder="岗位（可选）"><input class="dk-units" type="number" min="1" max="100000" placeholder="数量（自动判断）"><input class="dk-device" placeholder="独占设备（可选）"></div>`:""}
          <div class="dk-line">${btn("submit",transfer?"确认转交":"派出",a,"dk-primary")}</div>`);return;
      }
      if(a==="submit"){
        const task=this.$(".dk-task").value.trim(),agent=this.$(".dk-worker").value;
        if(!task||!agent)throw Error("请填写任务并选择队员");
        const target=this.$(".dk-target-project")?.value;
        b.disabled=true;
        try{
          const res=v==="transfer"?await put("control",{action:"transfer",id,agent,text:task}):
          await put("dispatch",{agent,task,project:target,tag:this.$(".dk-tag").value.trim(),units:+this.$(".dk-units").value,device:this.$(".dk-device").value.trim()});
          this.close();this.scope=target||this.scope;
          this.notify("已提交 "+res.id+"，等待接单");
          this.awaitChild=res.id;this.startWait=Date.now();
          return this.update(true);
        }finally{b.disabled=false;}
      }
      if(a==="files"){
        const files=(await api("files",{id})).files;
        if(id!==this.selected)return;
        this.sheet(`<h3>交付文件 · ${files.length}</h3>${files.length?files.map((f,i)=>`<div class="dk-rule"><b>${e(f.path)}</b><small>${e(f.state)} · ${Math.ceil(f.size/1024)} KB</small><div class="dk-line">${btn("preview","预览",i)}${btn("reveal","在访达中显示",i)}</div></div>`).join(""):"<p>还没有登记文件，可以在对话中核对队员回复。</p>"}`);return;
      }
      if(a==="preview"){
        const p=await api("preview",{id,i:v});
        if(id!==this.selected)return;
        this.sheet((p.image?`<img alt="文件预览" src="${e(p.image)}">`:`<pre>${e(p.text)}</pre>`)+btn("files","所有产物"));return;
      }
      if(a==="reveal"){await put("show",{id,i:v});return;}
      if(a==="remember"||a==="remember-new"){
        const project=a==="remember"?j.project:this.area;
        if(a==="remember-new")this.memoryForm=true;
        const form=`<h3>写下可复用的做法</h3><p>${e(project)} · 确认后才会用于派活</p>
          <textarea class="dk-note" maxlength="1200" placeholder="一个明确、可复用的做法">${a==="remember"?e(t||j.reason||""):""}</textarea>
          <div class="dk-line"><select class="dk-range" aria-label="范围">${opts([["project","本项目"],["batch","本批"],...(j?[["agent","本项目该队员"]]:[]),["global","跨项目"]],"project")}</select>${btn("save-note","提交候选",project,"dk-primary")}</div>`;
        if(a==="remember-new"){this.box.innerHTML=form+btn("cancel-memory","返回");}else this.sheet(form);
        return;
      }
      if(a==="save-note"){
        await put("remember",{project:v,text:this.$(".dk-note").value.trim(),scope:this.$(".dk-range").value,agent:j?.agent,batch:j?.batch});
        this.notify("已加入记忆候选");
        if(this.screen==="memory")return this.knowledge();this.close();return;
      }
      if(a==="cancel-memory")return this.knowledge();
      if(a==="approve"||a==="archive"){await put("remember",{id:v,approve:a==="approve",project:this.area});return this.knowledge();}
      if(a==="search"){
        const text=this.$(".dk-find").value.trim();
        const results=(await api("search",{text,project:this.area})).results;
        this.$(".dk-results").innerHTML=results.map(r=>`<div class="dk-rule"><small>${e(r.source)}</small><p>${e(r.text)}</p></div>`).join("")||"暂无匹配内容";return;
      }
      if(a==="role-save"){
        const role=this.$(".dk-role").value.trim(),owner=this.$(".dk-owner").value,agent=this.$(".dk-assignee").value;
        if(!role||!owner||!agent)throw Error("请明确主位、岗位和接手队员");
        await put("role",{owner,agent,role,project:this.area});return this.knowledge();
      }
      if(a==="role-off"){
        await put("role",{...this.rules[Number(v)],agent:""});return this.knowledge();
      }
      if(a==="steer"&&!t)throw Error("先输入要调整的方向");
      if(a==="changes"&&!t)throw Error("写明需要修改的地方");
      if(a==="redo"&&!t)throw Error("写明需要修改的地方");
      const prompts={stop:"确认停止？",take:"去终端接管？",accept:"确认验收？",...(t?{}:{continue:"确认续跑？"})};
      if(prompts[a]&&!this.confirm(b,prompts[a]))return;
      b.disabled=true;
      try{
        let res;
        if(a==="take"){
          const r=await fetch("/api/job/takeover",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({id})});
          res=await r.json();if(!r.ok||res.error)throw Error(res.error||"接管失败");
        }else if(a==="redo"){ // 先把意见记在这一单上，再带着意见续跑
          await put("control",{action:"changes",id,text:t});
          try{res=await put("control",{action:"continue",id,text:t});}
          catch(err){throw Error("意见记下了，但没能让他接着做："+err.message);}
        }else res=await put("control",{action:a,id,text:t});
        drafts.delete(id);if(this.$(".dk-input"))this.$(".dk-input").value="";this.compose();
        this.notify(res.message||"已接管");
        if(res.id){this.awaitChild=res.id;this.startWait=Date.now();}
        this.footer="";await this.update(true);
      }finally{b.disabled=false;}
    }
    confirm(button,text){
      if(button._confirm)return true;
      const old=button.innerHTML;button.textContent=text;button._confirm=true;button.classList.add("dk-sure");
      setTimeout(()=>{button.innerHTML=old;button._confirm=false;button.classList.remove("dk-sure");},3800);return false;
    }
    async knowledge(){
      this.readAt=Date.now();
      try {
        const doc=await api("knowledge",{project:this.area});
        this.rules=(await api("overview",{project:this.area})).overrides.filter(o=>o.project===this.area);
        const list=(items)=>items.map(r=>`<div class="dk-rule dk-note-row"><div><p data-notr>${e(r.text)}</p><small>${e(({project:"本项目",agent:this.member(r.agent),batch:r.batch,global:"跨项目"})[r.scope])} · ${e(r.source)}</small></div><div>${r.state==="pending"?btn("approve","确认采用",r.id,"dk-primary"):""}${btn("archive",r.state==="pending"?"忽略":"归档",r.id)}</div></div>`).join("");
        const pending=doc.items.filter(r=>r.state==="pending");
        const top=this.$(".dk-scroll")?.scrollTop||0;
        this.box.innerHTML=`<div class="dk-scroll dk-memory"><div class="dk-line dk-mhead"><h3>项目记忆</h3>
          <select class="dk-area" aria-label="查看项目">${opts(this.projectPairs(),this.area)}</select>
          ${btn("remember-new","＋ 记一条","","dk-primary")}</div>
          <div class="dk-line dk-search"><input class="dk-find" type="search" placeholder="查台账、项目文档与共享记忆">${btn("search","搜索")}</div>
          <div class="dk-results"></div>
          <div class="dk-cols"><div>
          ${pending.length?`<section class="dk-pending"><h4>待确认 · ${pending.length}</h4>${list(pending)}</section>`:""}
          <details open><summary>有效台账 · ${doc.ledger.length} 条${doc.pending?" · 待处理 "+doc.pending:""}</summary>${doc.ledger.map(r=>`<div class="dk-rule"><small>${e(r.id)}</small> <span data-notr>${e(r.内容)}</span></div>`).join("")||"<p>本批暂无生效条目。</p>"}</details>
          <details open><summary>共享记忆</summary>${list(doc.items.filter(r=>r.state==="approved"))||"<p>暂时没有确认过的条目。</p>"}</details>
          </div><div>
          <details ${this.main?"open":""}><summary>开工文档与技能</summary>${doc.docs.map(r=>`<div class="dk-rule"><small>${e(r.kind)}</small> ${e(r.path)}</div>`).join("")||"<p>尚未登记项目文档。</p>"}${doc.skills.map(r=>`<div class="dk-rule"><b>${e(r.name)}</b><p class="dk-clamp" title="${e(r.description)}">${e(r.description)}</p></div>`).join("")}</details>
          <details ${this.main?"open":""}><summary>临时调岗 · 12 小时</summary>${this.rules.map((r,i)=>`<div class="dk-line">${e(this.member(r.owner)+" · "+r.role+" → "+this.member(r.agent))} ${btn("role-off","撤销",i)}</div>`).join("")}
          <div class="dk-line dk-roleform"><select class="dk-owner" aria-label="主位">${opts(this.agents(),this.S.lead)}</select><input placeholder="岗位" class="dk-role"><select class="dk-assignee" aria-label="接手队员">${opts(this.agents(),"")}</select>${btn("role-save","临时指定")}</div></details></div></div></div>`;
        this.$(".dk-scroll").scrollTop=top;
      }catch(err){this.notify(err.message,true);}
    }
  }
  window.ABDesk={mount(root,s,screen="desk",id="",main=false){
    if(!root)return;
    const old=pages.get(root);
    if(old&&old.screen===screen){old.S=s;old.sync?.();if(id&&id!==old.selected)old.pick?.(id);return;}
    pages.set(root,screen==="focus"?new ABCapsule.Panel(root,s,main,api):screen==="spend"?new ABSpend.Panel(root,s,main,api):screen==="ask"?new ABAsk.Panel(root,s,main,api):new Workspace(root,s,screen,id,main));
  },
  // 切回来马上补一次最新数据；back：有打开的弹层就先关它，返回 true 表示这一下已经用掉了
  wake(root){pages.get(root)?.wake?.();},
  back(root){return !!pages.get(root)?.back?.();}};
})();
