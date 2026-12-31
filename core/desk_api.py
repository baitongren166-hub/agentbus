"""工作台接口。公共工单数据与本机注意力、人工验收操作分开。"""
import hashlib
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

import attention
import config
import desk
import jobs
import knowledge
import ocx_status
import routing
import streams

SAFE_MEDIA={".png",".jpg",".jpeg",".webp",".mp4",".mov",".m4a",".mp3",".wav",".gif",".pdf",".srt",".md",".txt",".docx",".xlsx",".pptx",".zip",".mkv",".webm",".aac",".csv",".flac",".psd",".blend",".json",".html"}
BLOCKED={"config.json","projects.json","manifest.json","tokens.json","credentials.json","auth.json","secrets.json"}


def details(key):
    with desk.db() as c:
        w=desk.get(c,key)
        g=desk.one(c,"SELECT * FROM groups WHERE g=?",w["g"])
        task=desk.one(c,"SELECT text FROM lines WHERE id=? AND kind='user' ORDER BY seq LIMIT 1",w["id"]).get("text","")
    return w,g,task


def _path(work,path):
    root=Path(work["root"]).resolve()
    p=root / str(path)
    try:
        rel=p.relative_to(root)
        if any(f.startswith(".") or f in ("..","node_modules","Library","vendor") for f in rel.parts):
            raise ValueError()
        if p.resolve()!=p or not p.is_file() or p.suffix.lower() not in SAFE_MEDIA or p.name.casefold() in BLOCKED:
            raise ValueError()
    except (ValueError,RuntimeError,OSError):
        raise ValueError("仅支持项目内已有的常规交付文件。不接受隐藏路径、配置文件或链接。")
    return p


def describe(w,path):
    p=_path(w,path)
    st=p.stat()
    if not st.st_size:
        raise ValueError(p.name+" 是空文件")
    return dict(path=str(p.relative_to(Path(w["root"]).resolve())),size=st.st_size,mtime=st.st_mtime_ns,
                ext=p.suffix.lower(),fresh=st.st_mtime>=w["start"]-1)


def evidence(key,files):
    if not isinstance(files,list) or not files or len(files)>500:
        raise ValueError("请提交 1 至 500 个产物路径")
    with desk.db(True) as c:
        w=desk.get(c,key)
        items={e["path"]:e for e in json.loads(w["evidence"] or "[]")}
        for f in files:
            e=describe(w,f)
            items[e["path"]]=e
        if len(items)>500:
            raise ValueError("请拆分交付批次")
        c.execute("UPDATE work SET evidence=?,review=NULL WHERE id=?",(json.dumps(list(items.values()),ensure_ascii=False),w["id"]))
        desk._line(c,w["id"],streams.event("file",f"交付 {len(items)} 个文件",list(items)),time.time())
    return list(items.values())


def inspect_files(w):
    files=[]
    for e in json.loads(w["evidence"] or "[]"):
        try:
            latest=describe(w,e["path"])
            state="改变" if latest["mtime"]!=e["mtime"] or latest["size"]!=e["size"] else ("存在" if latest["fresh"] else "早于本单")
        except (OSError,ValueError):
            state="缺失"
        files.append(dict(e,state=state))
    return files


def review(key,accept,note):
    with desk.db(True) as c:
        w=desk.get(c,key)
        if w["state"] not in ("replied","taken"):
            raise ValueError("工单尚未交付，不能验收")
        files=inspect_files(w)
        if accept and any(f["state"] in ("缺失","改变") for f in files):
            raise ValueError("文件已变更或缺失，请先重新登记产物")
        if accept and w["total"]>w["done"] and not str(note or "").strip():
            raise ValueError("数量未报齐，请写明人工核对结果")
        c.execute("UPDATE work SET review=? WHERE id=?",("accepted" if accept else "changes",w["id"]))
        desk._line(c,w["id"],streams.event("control",("人工验收通过" if accept else "人工退回修改")+" "+str(note or "")[:800]),time.time())


def preview(key,i):
    w,_,_=details(key)
    files=json.loads(w["evidence"] or "[]")
    if not 0<=i<len(files):
        raise ValueError("未登记产物")
    p=_path(w,files[i]["path"])
    if p.suffix.lower() in (".md",".txt",".srt",".csv"):
        with p.open("rb") as f:
            return dict(text=streams.clean(f.read(32768).decode("utf-8","replace")))
    if p.suffix.lower() in (".jpg",".jpeg",".png",".webp",".gif") and p.stat().st_size<40000000:
        import base64
        from PIL import Image,ImageOps
        from io import BytesIO
        with Image.open(p) as im:
            if im.width*im.height>36000000:
                raise ValueError("图像过大，请在访达查看")
            im.thumbnail((800,640))
            buf=BytesIO()
            ImageOps.exif_transpose(im).convert("RGB").save(buf,"JPEG",quality=86)
            return dict(image="data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode())
    raise ValueError("该格式请在访达中预览")


def add_group(data):
    import mcp_server
    name,root,_,batch=config.project(data.get("project"))
    owner=routing.actor()
    batch=data.get("batch") or batch
    attention.review_guard(name,batch)
    cfg=desk.temporary(routing.office(config.load_config(name),owner),name,batch,owner)
    tasks=data.get("tasks") or []
    if not isinstance(tasks,list) or not 1<=len(tasks)<=100:
        raise ValueError("每次支持 1 至 100 张工单")
    label=data.get("group") or "批量-"+uuid.uuid4().hex[:8]
    specs=[]
    seen=set()
    for item in tasks:
        if not isinstance(item,dict) or not isinstance(item.get("task"),str) or not item["task"].strip():
            raise ValueError("请写明每项工作")
        spec={k:v for k,v in item.items() if k in ("task","agent","tag","title","units","device","screen","new")}
        if not all(isinstance(spec.get(k) or "",str) for k in ("agent","tag","title","device")):
            raise ValueError("队员、岗位、标题和设备名需要用文字填写")
        target,role=routing.resolve(cfg,spec.get("agent") or spec.get("tag") or "",owner)
        desk.unit_hint(spec["task"],spec.get("units"))
        pair=(target,spec["task"].strip(),spec.get("device"))
        if pair in seen:
            raise ValueError("组内有重复工单，未提交")
        seen.add(pair)
        spec.update(project=name,batch=batch,agent=target,tag=spec.get("tag") or role,group=label,expected=len(tasks))
        if len(tasks)>1:
            spec.setdefault("new",True)
        specs.append(spec)
    import dispatch_queue
    if len(specs)>dispatch_queue.CAP:
        return dispatch_queue.stage(specs,owner,mcp_server._conv_full(),root,label,config.agents_dict(cfg))
    ids=[]
    for item in specs:
        try:
            ids.append(mcp_server.start_job(item))
        except (ValueError, OSError, SystemExit) as exc:
            return dict(ids=ids,error=str(exc),remaining=len(specs)-len(ids),group=label)
    return dict(group=label,ids=ids,wait=desk.wait_command(ids,mcp_server._conv_full()[:12]))


def history(name="",limit=35):
    """只索引旧账本，不迁移原文件。"""
    kinds=config.agents_dict()
    result=[]
    for r in reversed(config.ledger_read()):
        if r.get("type") or not r.get("id") or r.get("desk_group") or (name and r.get("project")!=name):
            continue
        a=kinds.get(r.get("agent"))
        if not a or config.sealed(a):
            continue
        result.append(dict(id=r["id"],agent=r["agent"],task=streams.clean(r.get("task",""))[:120],project=r.get("project"),
            start=r.get("start"),end=r.get("end"),batch=r.get("batch"),state="replied" if r.get("ok") else "failed",legacy=True))
        if len(result)>=limit:
            break
    return result


def old_process(key):
    r=next((r for r in reversed(config.ledger_read()) if r.get("id")==key and not r.get("desk_group")),None)
    if not r or not r.get("project"):
        raise ValueError("找不到历史工单")
    name,_,bus,_=config.project(r["project"])
    agent=config.agents_dict().get(r.get("agent"))
    if not agent or config.sealed(agent):
        raise ValueError("此执行器不可用")
    tail=key.removeprefix(name+"/")
    if "/" in tail or not re.fullmatch(r"\d{4}-\d{6}-(?:[\da-f]{4}-)?[\w-]+",tail):
        raise ValueError("单号格式无效")
    f=bus/"runs"/(tail+".jsonl")
    result=[streams.event("user",r.get("task") or "历史工单")]
    if f.is_file() and not f.is_symlink() and f.resolve().parent==(bus.resolve()/"runs"):
        with f.open("rb") as inp:
            if f.stat().st_size>4*1024*1024:
                inp.seek(-4*1024*1024,2)
                inp.readline()
                result.append(streams.event("system","历史日志只载入最近 4 MB"))
            result.extend(streams.Reader(agent.get("run")).feed(inp.read(),end=True))
    if len(result)<2:
        result.append(streams.event("system","未找到公开过程记录，仅展示账本回执"))
    if r.get("reply"):
        result.append(streams.event("reply",r["reply"]))
    return result


def old_timeline(key,data):
    events=old_process(key)
    seq=int(data.get("seq") or 0)
    if seq and 0<seq<=len(events):
        e=events[seq-1]
        off=max(0,int(data.get("offset",0)))
        body=e["text"]+"\n\n"+e["detail"]
        return dict(content=body[off:off+desk.LIMIT],total=len(body),offset=off)
    before=int(data.get("before") or len(events)+1)
    query=str(data.get("q") or "").casefold()
    ls=[dict(seq=i,text=e["text"][:250],kind=e["kind"],status=e["status"],n=len(e["text"]),more=len(e["detail"]),code=e.get("code"))
        for i,e in enumerate(events,1) if i<before and query in (e["text"]+e["detail"]).casefold()]
    return dict(items=ls[-65:],older=len(ls)>65,legacy=True)


def state(project="",batch=""):
    desk.tick()
    rs=desk.jobs(project,batch=batch)
    groups=[]
    if rs:
        with desk.db() as c:
            for g in dict.fromkeys(r["g"] for r in rs):
                take=desk.snapshot(c,g,time.time())
                groups.append({k:v for k,v in take.items() if k not in ("group","stopped","history")})
    return dict(jobs=rs,groups=groups,alerts=desk.notifications(),holds=desk.holds(),
        overrides=desk.control_rows() if desk.file().exists() else [],mode=attention.prefs()["mode"])


def related(key,action,data):
    rec,g,task=details(key)
    import mcp_server
    if rec["end"] is None:
        raise ValueError("请先暂停或停止当前执行器，确认退出后再继续")
    target=data.get("agent") or rec["agent"]
    note=data.get("text","").strip()
    transfer=target!=rec["agent"]
    if transfer and not note:
        raise ValueError("请写明转交方向")
    if rec["kind"]=="zcode" and not transfer:
        # 旧工单改向时可能开了多个会话，最后一个会话只收到了最后一条调整。
        # 只在用户明确从这单续跑时补齐，不把旧指示带入新的派活。
        with desk.db() as c:
            controls=desk.rows(c,"SELECT text FROM lines WHERE id=? AND kind='control' ORDER BY seq",rec["id"])
        if any("未获" in item["text"] and "会话号" in item["text"] and
               item["text"].startswith("正在按新要求续跑") for item in controls):
            changes=[item["text"].removeprefix("人工改向 · ") for item in controls
                     if item["text"].startswith("人工改向 · ")]
            if changes:
                task+="\n\n本单此前的人工调整，按时间排列，有冲突时以最新要求为准。\n"+"\n".join(changes)
    if "已隐藏" in task or "二进制已省略" in task:
        raise ValueError("原任务含已隐藏字段，请从主位核对后重新派活")
    current_root=config.project(g["project"])[1]
    if g["project"]!=config.GENERAL and current_root.resolve()!=Path(rec["root"]).resolve():
        raise ValueError("项目目录已变，请重新核对")
    if rec["state"]=="taken":
        raise ValueError("此单由终端接管，请先结束接管")
    if action=="retry" and rec["state"] not in ("failed","stopped"):
        raise ValueError("只有失败或停止的单可以重试")
    if not note and rec.get("review")=="accepted":
        raise ValueError("这单已验收。需要继续时请说明新要求")
    prompt=task+"\n\n人工调整。先核对已有文件，只完成剩余工作。\n"+note
    if rec["done"]:
        prompt+=f"\n上次已报 {rec['done']}/{rec['total']}{rec['unit']}，请先核实，继续时按累计完成数回报。"
    cmd=dict(agent=target,task=prompt,project=g["project"],batch=g["batch"],group=g["label"],
             units=rec["total"],tag=rec["tag"],device=rec["device"],session=rec["session"] if not transfer else None,
             new=bool(transfer or not rec["session"]))
    desk.reserve_follow(rec["id"],"transfer" if transfer else "continue",note or "继续剩余工作")
    try:
        jid=mcp_server.start_job(cmd,env_extra={"AGENTBUS_SELF":g["owner"],"AGENTBUS_CONV":g["conv"],"AGENTBUS_PARENT_JOB":rec["id"]},cwd=rec["root"])
    except BaseException:
        desk.undo_follow(rec["id"])
        raise
    return dict(id=jid,message="已提交 "+jid+"，等待执行器接单")


def control(data):
    key=data["id"]
    act=data["action"]
    text=str(data.get("text") or "").strip()
    with config.locked("control-"+hashlib.sha256(key.encode()).hexdigest()[:20]):
        if act in ("continue","retry","transfer"):
            return related(key,act,data)
        if act in ("accept","changes"):
            review(key,act=="accept",text)
            return {"message":"已记录验收意见"}
        w,_,_=details(key)
        if act in ("pause","stop") and w["state"]=="staged":
            with desk.db(True) as c:
                if desk.get(c,w["id"])["state"]!="staged":
                    raise ValueError("工单已开始，请刷新后重试")
                t=time.time()
                c.execute("DELETE FROM queue WHERE id=?",(w["id"],))
                c.execute("UPDATE work SET state=?,manual=?,reason=?,stopat=?,touched=?,end=? WHERE id=?",
                           ("paused" if act=="pause" else "stopped",act,streams.clean(text)[:1200],t if act=="stop" else None,t,t,w["id"]))
                desk._line(c,w["id"],streams.event("control",("人工暂停" if act=="pause" else "人工停止")+" · "+text),t)
            return {"message":"已从队列撤下"}
        if act=="stop" and w["state"]=="paused":
            with desk.db(True) as c:
                if desk.one(c,"SELECT 1 FROM follows WHERE parent=?",w["id"]):
                    raise ValueError("该工单已经续跑")
                c.execute("UPDATE work SET state='stopped' WHERE id=?",(w["id"],))
            desk.intervene(w["id"],"stop",text)
            return {"message":"已结束暂停的工作"}
        rec=jobs.find(w["id"])
        if not rec or not rec.get("desk_group") or rec.get("id")!=w["id"]:
            raise ValueError("工单已结束或不属于当前工作台")
        if act=="steer":
            return {"message":jobs.direction(rec,text)}
        if act in ("stop","pause"):
            report={}
            if not jobs.stop(rec,report=report,action=act,reason=text):
                raise ValueError(report.get("note") or "无法确认是否已停止，请查看实时记录")
            return {"message":"已停止当前执行器" if act=="stop" else "已暂停，续跑时先检查已有产物"}
        raise ValueError("不支持这项操作")


def user_areas(data):
    name,root,bus,batch=config.project(data.get("project"))
    import reqs
    batch=data.get("batch") or batch
    return dict(project=name,batch=batch,docs=[dict(kind=k,path=str(p.relative_to(Path(root).resolve()))) for k,p in knowledge.documents(root,batch,data.get("agent") or "")],
            items=knowledge.entries(name,root,batch,review=True),skills=[dict(name=n,description=d) for n,d,_ in config.mounted_skills(config.load_config(name),data.get("agent"),root)],
            ledger=reqs.effective(batch,name)[-25:],pending=sum(map(len,reqs.pending(name))))


def request(method,action,data):
    key=data.get("id")
    if method=="GET":
        if action=="overview":
            if data.get("hud")=="1":
                # 工作台仍用完整快照。悬浮条轮询不展开每组历史，有变化才传回摘要。
                rs=desk.jobs(data.get("project",""),batch=data.get("batch",""),hud=True)
                rev=hashlib.blake2s(json.dumps(rs,ensure_ascii=False).encode(),digest_size=16).hexdigest()
                return dict(rev=rev) if rev==data.get("rev") else dict(rev=rev,jobs=rs)
            return state(data.get("project",""),data.get("batch",""))
        if action=="capsule":
            return attention.metrics(period="hour",compact=True)
        if action=="activity":
            return attention.metrics(data.get("days",1),period=data.get("period") or "day")
        if action=="focus-history":
            return attention.history(data.get("days",14))
        if action=="record":
            import spend
            return spend.detail(key)
        if action=="knowledge":
            if data.get("hud")=="1":
                name,root,_,batch=config.project(data.get("project"))
                items=knowledge.entries(name,root,data.get("batch") or batch,review=True)
                return dict(items=[dict(id=r["id"],text=r["text"],state="pending")
                                   for r in items if r.get("state")=="pending"])
            return user_areas(data)
        if action=="search":
            return dict(results=operate(dict(data,action="search")))
        if action=="spend":
            import spend
            return spend.report(data.get("days",0))
        if action=="ask":
            import ask
            return ask.look(data.get("id",""))
        if action=="history":
            return dict(jobs=history(data.get("project",""),min(200,max(1,int(data.get("limit",60))))))
        if action=="raw":
            return raw_records(key,data.get("before"))
        if action=="timeline":
            if str(data.get("legacy",""))=="1":
                return old_timeline(key,data)
            return desk.timeline(key,data.get("before"),data.get("q",""),data.get("limit",65),data.get("seq"),data.get("offset",0))
        if action=="files":
            w,_,_=details(key)
            return dict(files=inspect_files(w))
        if action=="preview":
            return preview(key,int(data.get("i",0)))
    else:
        if action=="control":
            return control(data)
        if action=="dispatch":
            import mcp_server
            # 人工派活与主位自动派活分开归属。
            name,root,_,batch=config.project(data.get("project"))
            cmd={k:v for k,v in data.items() if k in ("agent","task","tag","group","device","title","units","new","screen","batch")}
            if not cmd.get("agent") or not str(cmd.get("task","")).strip():
                raise ValueError("请选择队员并填写任务")
            cmd["project"]=name
            cmd["batch"]=cmd.get("batch") or batch
            return dict(id=mcp_server.start_job(cmd,env_extra={"AGENTBUS_SELF":"user","AGENTBUS_CONV":"hud-user"},cwd=root))
        if action=="focus":
            return dict(prefs=attention.configure(data))
        if action=="erase":
            if data.get("confirm") is not True:
                raise ValueError("需要确认清除")
            attention.erase()
            return {"ok":True}
        if action=="dismiss":
            desk.dismiss(data["seq"])
            return {"ok":True}
        if action=="group":
            desk.group_action(data["group"],data["action"])
            return {"ok":True}
        if action=="ask":
            import ask
            return ask.stop(key) if data.get("stop") else ask.start(data)
        if action=="remember":
            name,root,_,batch=config.project(data.get("project"))
            if data.get("id"):
                return knowledge.review(name,root,data["id"],bool(data.get("approve")))
            row=knowledge.propose(name,root,data["text"],scope=data.get("scope","project"),batch=data.get("batch") or batch,agent=data.get("agent",""))
            # 用户自己写下或刚点过确认的，不用再批一次
            return knowledge.review(name,root,row["id"],True) if data.get("now") is True and row.get("state")=="pending" else row
        if action=="show":
            import pf
            w,_,_=details(key)
            paths=json.loads(w["evidence"] or "[]")
            i=int(data.get("i",0))
            if not 0<=i<len(paths):
                raise ValueError("未登记产物")
            pf.reveal(str(_path(w,paths[i]["path"])))
            return {"ok":True}
        if action=="role":
            name,_,_,batch=config.project(data.get("project"))
            desk.change_role(name,data.get("batch") or batch,data["owner"],data["role"],data.get("agent"),data.get("hours",12))
            return {"ok":True}
    raise ValueError("未知的工作台接口")


def operate(args):
    action=args.get("action","status")
    if action=="batch":
        return add_group(args)
    key=args.get("id") or os.getenv("AGENTBUS_DESK_ID")
    if action in ("progress","artifacts"):
        if os.getenv("AGENTBUS_DESK_ID") and key!=os.getenv("AGENTBUS_DESK_ID"):
            raise ValueError("只能回报自己正在做的工单")
        if not key:
            raise ValueError("请写工单号，或在被派活的进程中回报")
        if action=="progress":
            return {"group":desk.progress(key,args["done"],args.get("total"),args.get("text",""))}
        return evidence(key,args["files"])
    if action=="audit":
        w,_,_=details(key)
        return dict(job=desk.public(w),files=inspect_files(w),reply=w["reply"])
    if action=="status" and key:
        w,g,_=details(key)
        return dict(job=desk.public(w),reply=w["reply"],recent=desk.timeline(w["id"],limit=8)["items"])
    project=args.get("project")
    if action in ("search","propose"):
        project=config.context_project(project)
    name,root,bus,batch=config.project(project)
    batch=args.get("batch") or batch
    owner=routing.actor()
    if action=="role":
        if os.getenv("AGENTBUS_DESK_ID") and not os.getenv("AGENTBUS_HEADLESS"):
            raise ValueError("临时调岗由主位负责")
        desk.change_role(name,batch,owner,args["role"],args.get("agent"),args.get("hours",12))
        return dict(project=name,batch=batch,owner=owner,role=args["role"],agent=args.get("agent"))
    if action=="search":
        return knowledge.search(name,root,args.get("text",""),owner,batch)
    if action=="propose":
        return knowledge.propose(name,root,args["text"],scope=args.get("scope","project"),agent=owner,batch=batch,source=owner)
    if action=="status":
        rs=desk.jobs(name,batch=batch,limit=120)
        return [dict(id=r["id"],group=r["g"],agent=r["agent"],state=r["state"],title=r["task"],done=r["done"],total=r["total"],
                manual=r["manual"],review=r["review"]) for r in rs if not args.get("group") or args["group"] in (r["g"],r["label"])]
    raise ValueError("未知操作")


def tool(args):
    try:
        return json.dumps(operate(args),ensure_ascii=False,indent=1)
    except (SystemExit,OSError,ValueError,TypeError,KeyError) as e:
        return "没有执行："+str(e)


def run_cli(ns):
    args=vars(ns).copy()
    if args["action"]=="batch":
        args["tasks"]=json.loads(sys.stdin.read() if args["file"]=="-" else Path(args["file"]).read_text("utf-8"))
    try:
        print(json.dumps(operate(args),ensure_ascii=False,indent=1))
    except (ValueError,TypeError,OSError,KeyError) as e:
        sys.exit(str(e))


def cli(sub):
    def cmd(name,act):
        s=sub.add_parser(name)
        s.set_defaults(f=run_cli,action=act)
        return s
    s=cmd("progress","progress")
    s.add_argument("done",type=int)
    s.add_argument("total",type=int,nargs="?")
    s.add_argument("--id")
    s.add_argument("--text",default="")
    s=cmd("submit","artifacts")
    s.add_argument("files",nargs="+")
    s.add_argument("--id")
    s=cmd("dispatch","batch")
    s.add_argument("file",help="JSON 任务数组，- 从标准输入读")
    s.add_argument("--group")
    s.add_argument("--batch")
    s=cmd("desk","status")
    s.add_argument("--id")
    s.add_argument("--group")
    s.add_argument("--batch")
    s=cmd("role","role")
    s.add_argument("role")
    s.add_argument("agent",nargs="?")
    s.add_argument("--hours",type=float,default=12)
    s.add_argument("--batch")
    s=cmd("memory","search")
    s.add_argument("action",choices=("search","propose"))
    s.add_argument("text")
    s.add_argument("--scope",choices=("global","project","batch","agent"),default="project")
    s.add_argument("--batch")


def daemon():
    """低频本机计时，不开启客户端、访问模型或运行外部任务。"""
    next_sweep=0
    while True:
        t=time.time()
        if desk.file().exists():
            try:
                desk.tick(t)
            except Exception as e:
                print("[工作台] "+type(e).__name__,file=sys.stderr)
            if t>=next_sweep:
                next_sweep=t+10
                try:
                    import dispatch_queue
                    dispatch_queue.sweep(t)
                except Exception as e:
                    print("[派活队列] "+type(e).__name__,file=sys.stderr)
        time.sleep(2 if desk.file().exists() else 10)


def pulse(*,sessions=(),running=()):
    alerts=desk.notifications(3)
    request,signals=ocx_status.status(sessions,running)
    return dict(mode=attention.prefs()["mode"],ocx=request,ocxSessions=signals,holds=desk.holds(),
                alerts=[dict(n,text=n.get("short") or n["text"].split("\n")[0][:180]) for n in alerts])


def raw_records(key,before=None):
    """按字节从源 .live/.jsonl 倒读，返回原事件的公开字段，不依赖概括。"""
    try:
        w,g,_=details(key)
    except ValueError:
        row=next((r for r in reversed(config.ledger_read()) if r.get("id")==key),None)
        if not row or not row.get("project") or config.sealed(row.get("agent","")):
            raise ValueError("没有可读记录")
        g={"project":row["project"]}
        w={"run":key.split("/")[-1]}
    if not w["run"] or not re.fullmatch(r"[\w-]+",w["run"]):
        raise ValueError("找不到原始工单")
    _,_,bus,_=config.project(g["project"])
    folder=bus.resolve()/"runs"
    f=folder/(w["run"]+".live")
    if not f.exists():
        f=f.with_suffix(".jsonl")
    if not f.is_file() or f.is_symlink() or f.resolve().parent!=folder:
        return dict(text="执行器尚未写出原始记录",before=0)
    end=min(f.stat().st_size,int(before or 2**62))
    if end<0:
        raise ValueError("页码不正确")
    with f.open("rb") as h:
        start=max(0,end-98304)
        h.seek(start)
        block=h.read(end-start)
        if start:
            at=block.find(b"\n")
            while at<0 and start>max(0,end-streams.MAX_LINE):
                pos=max(0,start-98304)
                h.seek(pos)
                block=h.read(start-pos)+block
                start=pos
                at=block.find(b"\n")
            if start and at>=0 and at<len(block)-1:
                block=block[at+1:]
                start+=at+1
            elif start:
                return dict(text="该段超长原始事件已跳过，请切换至对话逐条查看。",before=start)
    public=[]
    plain=streams.Reader("generic")
    for line in block.decode("utf-8","replace").splitlines():
        if line.lstrip().startswith(("{","[",'"')):
            if msg:=streams.public_json(line):
                # 分片不单独披露，避免切开的凭证和多行文本在原始页漏出。
                if '"type": "bus.stream"' not in msg:
                    public.append(msg)
            continue
        if re.search(r"thinking|reasoning|analysis",line,re.I) and "<" not in line:
            continue
        for e in plain.feed((line+"\n").encode()):
            if e["kind"]=="stdout":
                public.append(json.dumps(dict(type="stdout",text=e["text"]),ensure_ascii=False))
    return dict(text="\n".join(public),before=start)

