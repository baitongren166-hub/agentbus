"""工单、真实输出与分组回音。仅本机存取，不轮询模型。"""
import contextlib
import json
import os
import re
import sqlite3
import time
import threading
import uuid
from pathlib import Path

import config
import streams

SCHEMA = """
CREATE TABLE IF NOT EXISTS groups(
 g TEXT PRIMARY KEY, project TEXT, batch TEXT, owner TEXT, conv TEXT, label TEXT,
 started REAL, last REAL, half INTEGER DEFAULT 0, state TEXT DEFAULT 'active', expected INTEGER DEFAULT 0,
 pace INTEGER DEFAULT 900, freeze INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS grp_open ON groups(state,owner,conv,project,batch,label);
CREATE TABLE IF NOT EXISTS work(
 id TEXT PRIMARY KEY, g TEXT NOT NULL, job TEXT, agent TEXT, kind TEXT, task TEXT, start REAL, touched REAL,
 end REAL, state TEXT, done INTEGER, total INTEGER, unit TEXT, report TEXT, outcome TEXT, reply TEXT,
 session TEXT, root TEXT, run TEXT, tag TEXT, device TEXT, review TEXT, manual TEXT, reason TEXT, stopat REAL,
 evidence TEXT, model TEXT, blocked INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS at_group ON work(g);
CREATE INDEX IF NOT EXISTS job_id ON work(job);
CREATE TABLE IF NOT EXISTS lines(seq INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT, ts REAL, kind TEXT, text TEXT,
 detail TEXT, op TEXT, status TEXT, code INTEGER);
CREATE INDEX IF NOT EXISTS by_item ON lines(id,op);
CREATE INDEX IF NOT EXISTS by_seq ON lines(id,seq);
CREATE TABLE IF NOT EXISTS notes(seq INTEGER PRIMARY KEY AUTOINCREMENT, g TEXT, id TEXT,
 t REAL, type TEXT, text TEXT, taken INTEGER DEFAULT 0, seen INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS waiting ON notes(g,taken,seen);
CREATE TABLE IF NOT EXISTS request_streaks(k TEXT PRIMARY KEY, recent TEXT NOT NULL, notified REAL);
-- 保留旧表给已打开的客户端读取，新请求不再写入它。
CREATE TABLE IF NOT EXISTS limits(k TEXT PRIMARY KEY, count INTEGER, last REAL, codes TEXT, hold INTEGER DEFAULT 0, msg TEXT);
CREATE TABLE IF NOT EXISTS queue(id TEXT PRIMARY KEY, token TEXT, t REAL);
CREATE TABLE IF NOT EXISTS listeners(g TEXT PRIMARY KEY, token TEXT, expires REAL);
CREATE TABLE IF NOT EXISTS follows(parent TEXT PRIMARY KEY, child TEXT UNIQUE, asked REAL, act TEXT, reason TEXT);
CREATE INDEX IF NOT EXISTS latest_jobs ON work(start DESC);
CREATE INDEX IF NOT EXISTS alerts ON notes(seen,seq DESC);
CREATE TABLE IF NOT EXISTS overrides(project TEXT,batch TEXT,owner TEXT,role TEXT,agent TEXT,expires REAL,
 PRIMARY KEY(project,batch,owner,role));
"""
_OPEN=set()
_INIT=threading.RLock()
ACTIVE=("running","queued","paused","steering","stopping")
LARGE=8
GRACE=30
LIMIT=60000
CLUMP=8


def file():
    return config.HOME / "desk.sqlite3"


@contextlib.contextmanager
def db(write=False):
    f=file()
    f.parent.mkdir(exist_ok=True,parents=True)
    new = not f.exists() or str(f) not in _OPEN
    if new:
        # WAL 初次切换需要排他锁，sqlite 的 busy_timeout 在两个并发初始化进程中未必生效。
        with _INIT, config.locked("desk-schema"):
            if not f.exists():
                f.touch(mode=0o600)
            init=sqlite3.connect(str(f),timeout=12)
            try:
                version=init.execute("PRAGMA user_version").fetchone()[0]
                if version < 6:
                    if version < 5:
                        init.execute("PRAGMA journal_mode=WAL")
                    init.executescript(SCHEMA)
                    if "short" not in [r[1] for r in init.execute("PRAGMA table_info(notes)")]:
                        init.execute("ALTER TABLE notes ADD COLUMN short TEXT")
                    # 升级时只解除旧版的请求锁，保留历史工单和用户手动暂停的组。
                    init.execute("UPDATE limits SET hold=0 WHERE hold=1")
                    init.execute("PRAGMA user_version=6")
                    init.commit()
                _OPEN.add(str(f))
            finally:
                init.close()
    c=sqlite3.connect(str(f),timeout=12)
    try:
        c.row_factory=sqlite3.Row
        if write:
            c.execute("BEGIN IMMEDIATE")
        yield c
        c.commit()
    finally:
        c.close()


_held={}


def hold():
    """服务常驻时留一个只读连接：不然每次用完都是最后一个连接，数据库会反复收尾、重建日志文件。"""
    f=str(file())
    if f in _held:return
    with db():pass
    c=sqlite3.connect(file().as_uri()+"?mode=ro",uri=True,timeout=1,check_same_thread=False)
    c.execute("SELECT 1 FROM work LIMIT 1").fetchall()
    _held[f]=c


def one(c,query,*args):
    return dict(c.execute(query,args).fetchone() or {})


def rows(c,query,*args):
    return [dict(r) for r in c.execute(query,args)]


def get(c,key):
    row=one(c,"SELECT * FROM work WHERE id=? OR job=? ORDER BY start DESC LIMIT 1",key,key)
    if not row:
        raise ValueError("没有找到这张工单")
    return row


def unit_hint(task,units=None):
    m=re.search(r"(?:生成|制作|处理|绘制|导出|检查|合成|批量|共计?|核对|重写|整理|交付|渲染|打磨|做|写|出图)\s*(?:第?一批|全部|这|约|完)?\s*(\d{1,5})\s*(张|幅|份|个|条|段|集|篇|页|批|组|项|首|次|支)",task or "")
    n=int(units or (m.group(1) if m else 0))
    if n<0 or n>100000:
        raise ValueError("总量需在 0 至 100000 之间")
    return n,m.group(2) if m and int(m.group(1))==n else "项"


def _line(c,key,e,t,prefix=""):
    op=prefix+e["op"] if e.get("op") else ""
    old=one(c,"SELECT * FROM lines WHERE id=? AND op=? ORDER BY seq DESC LIMIT 1",key,op) if op else {}
    if old:
        text=old["text"]+e["text"] if e.get("append") else e["text"] or old["text"]
        if old["kind"]=="command" and e["kind"]=="tool":
            text=old["text"]
        detail=old["detail"]+e["detail"] if e.get("append_output") else e["detail"] or old["detail"]
        if e["kind"]=="tool" and old["detail"] and e["detail"] and old["detail"] not in e["detail"]:
            detail=old["detail"]+"\n\n"+e["detail"]
        c.execute("UPDATE lines SET text=?,detail=?,status=?,code=? WHERE seq=?",
                  (streams.clean(text),streams.clean(detail),e["status"],e["code"],old["seq"]))
    elif e["text"] or e["detail"]:
        c.execute("INSERT INTO lines(id,ts,kind,text,detail,op,status,code) VALUES(?,?,?,?,?,?,?,?)",
                  (key,t,e["kind"],streams.clean(e["text"]),streams.clean(e["detail"]),op,e["status"],e["code"]))


def _notice(c,g,key,kind,text,t,short=""):
    c.execute("INSERT INTO notes(g,id,t,type,text,short) VALUES(?,?,?,?,?,?)",
              (g,key,t,kind,streams.clean(text)[:2400],streams.clean(short)[:180]))


def reserve_follow(key,act,note):
    """同一工单只允许有一个后继。原工单保持完整，直到新执行器登记成功。"""
    with db(True) as c:
        r=get(c,key)
        if not r["end"] or r["state"]=="taken":
            raise ValueError("请先结束当前执行器")
        c.execute("DELETE FROM follows WHERE parent=? AND child IS NULL AND asked<?",(key,time.time()-120))
        if one(c,"SELECT 1 FROM follows WHERE parent=?",key):
            raise ValueError("这单已经续跑或正在转交，请打开最新工单")
        c.execute("INSERT INTO follows VALUES(?,NULL,?,?,?)",(key,time.time(),act,streams.clean(note)[:4000]))


def undo_follow(key):
    with db(True) as c:
        c.execute("DELETE FROM follows WHERE parent=? AND child IS NULL",(key,))


def reserve_upgrade():
    """Check and fence dispatch inside the same write transaction as register()."""
    import pf
    with db(True) as c:
        if c.execute("SELECT 1 FROM work WHERE end IS NULL LIMIT 1").fetchone():
            return False
        if c.execute("SELECT 1 FROM queue LIMIT 1").fetchone():
            return False
        for path in (config.HOME/"running").glob("*.json"):
            rec = config.load_json(path, {})
            if not rec.get("pid") or pf.pid_alive(rec["pid"]):
                return False
        # Other CLI processes can outlive this service. Expire even if the installer crashes.
        config.save_json(config.HOME/"upgrade-lock.json", {"until":time.time()+300})
        return True


def register(rec,root,task,*,connection=None,parent="",units=0,group="",expected=0,pace=900,device="",model="",now=None):
    t=now or time.time()
    n,unit=unit_hint(task,units)
    label=str(group or "")[:120]
    expected=int(expected or 0)
    if expected<0 or expected>10000 or len(device or "")>90:
        raise ValueError("任务组或设备参数不正确")
    selector=(rec["project"],rec.get("batch") or "",rec["frm"],rec.get("conv") or "",label)
    key=rec["id"]
    with (db(True) if connection is None else contextlib.nullcontext(connection)) as c:
        if config.load_json(config.HOME/"upgrade-lock.json", {}).get("until",0) > time.time():
            raise ValueError("正在安装更新，请在应用重启后重新派活")
        if connection is None and os.getenv("AGENTBUS_QUEUE_TOKEN"):
            from dispatch_queue import claim
            return claim(c,key,rec,selector)
        q=one(c,"SELECT * FROM groups WHERE project=? AND batch=? AND owner=? AND conv=? AND label=? AND state='active' ORDER BY started DESC LIMIT 1",*selector)
        prev=None
        if parent:
            prev=get(c,parent)
            link=one(c,"SELECT * FROM follows WHERE parent=? AND child IS NULL",parent)
            original=one(c,"SELECT * FROM groups WHERE g=?",prev["g"])
            if not link or not prev["end"] or tuple(original[k] for k in ("project","batch","owner","conv","label"))!=selector:
                raise ValueError("续跑来源已变化，请检查原工单")
            if original["state"]=="active":
                q=original
            if prev["total"]:
                n,unit=prev["total"],prev["unit"]
        if not q:
            g=uuid.uuid4().hex[:16]
            c.execute("INSERT INTO groups(g,project,batch,owner,conv,label,started,last,expected,pace) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (g,*selector,t,t,expected,max(60,min(3600,int(pace or 900)))))
        else:
            g=q["g"]
            if q["freeze"]:
                raise ValueError("该组已暂停接单，请先在悬浮窗恢复")
            if expected>q["expected"]:
                c.execute("UPDATE groups SET expected=? WHERE g=?",(expected,g))
        c.execute("""INSERT INTO work(id,g,job,agent,kind,task,start,touched,state,done,total,unit,session,root,run,tag,device,model)
                     VALUES(?,?,?,?,?,?,?,?,'queued',0,?,?,?,?,?,?,?,?)""",
                  (key,g,rec.get("job"),rec["agent"],rec.get("kind"),streams.clean(rec.get("title") or rec.get("task"))[:160],
                   t,t,n,unit,rec.get("session"),str(root),rec.get("run"),rec.get("tag") or "",device or "",model or ""))
        _line(c,key,streams.event("user",task),t)
        if prev:
            label="人工转交" if link["act"]=="transfer" else "人工续跑"
            info=label+" · "+link["reason"]
            c.execute("UPDATE follows SET child=? WHERE parent=?",(key,parent))
            c.execute("UPDATE work SET manual=?,reason=?,stopat=NULL WHERE id=?",(link["act"],link["reason"],parent))
            c.execute("UPDATE work SET done=?,evidence=?,manual=?,reason=? WHERE id=?",
                      (prev["done"],prev["evidence"],"resume",link["reason"],key))
            _line(c,parent,streams.event("control",info+" · "+key),t)
            _line(c,key,streams.event("control",info+" · 沿用上次已报 "+str(prev["done"])),t)
            c.execute("UPDATE notes SET taken=1,seen=1 WHERE id=? AND type='ask'",(parent,))
        return g


def setstate(key,state,session=None):
    with db(True) as c:
        c.execute("UPDATE work SET state=?,session=coalesce(?,session),touched=? WHERE id=? AND end IS NULL",(state,session,time.time(),key))


def _progress(c,r,n,total,msg,t):
    n,total=int(n),int(total or r["total"])
    if n<r["done"] or not 0<=n<=total<=100000 or not total:
        raise ValueError("已完成数不能倒退或超过总数")
    if r["end"]:
        raise ValueError("工单已结束")
    msg=streams.clean(msg or "")[:400]
    if n==r["done"] and total==r["total"] and msg==(r["report"] or ""):
        return
    c.execute("UPDATE work SET touched=?,done=?,total=?,report=? WHERE id=?",(t,n,total,msg,r["id"]))
    _line(c,r["id"],streams.event("progress",f"完成 {n}/{total}{r['unit']} "+msg),t)


def progress(key,n,total=None,msg="",now=None):
    with db(True) as c:
        rec=get(c,key)
        _progress(c,rec,n,total,msg,now or time.time())
        return get(c,key)["g"]


def ingest(key,events,prefix="",now=None):
    if not key or not events:
        return
    t=now or time.time()
    with db(True) as c:
        r=get(c,key)
        if r.get("end"):
            return
        # 同一轮连续分片合并一次写入，避免大型命令输出把磁盘和 UI 拖慢。
        packed=[]
        for e in events:
            if (packed and e.get("op") and e.get("op")==packed[-1].get("op")
                and packed[-1]["kind"]==e["kind"] and (e.get("append") or e.get("append_output"))):
                k="detail" if e.get("append_output") else "text"
                packed[-1][k]+=e[k]
            else:
                packed.append(dict(e))
        for e in packed:
            _line(c,key,e,t,prefix)
            if e["kind"]=="say" or (r["kind"]=="generic" and e["kind"]=="stdout" and re.match(r"^\s*(?:已完成|完成了?|已生成|已产出|进度)",e["text"])):
                m=re.search(r"(?:已完成|完成了?|已生成|已产出|进度)\s*[：:]?\s*(\d+)\s*/\s*(\d+)(?!\d)",e["text"])
                if m and int(m[2])==r["total"] and r["done"]<int(m[1])<=r["total"]:
                    _progress(c,r,int(m[1]),r["total"],"队员回报",t)
                    r["done"]=int(m[1])
        c.execute("UPDATE work SET touched=? WHERE id=?",(t,key))


def finish(key,status,reply="",session=None,now=None):
    t=now or time.time()
    with db(True) as c:
        r=get(c,key)
        if r["end"]:
            return
        state="replied" if status=="ok" else ("stopped" if status=="stopped" else "failed")
        if r["manual"] in ("takeover","stop","transfer","pause"):
            state={"takeover":"taken","stop":"stopped","transfer":"transferred","pause":"paused"}[r["manual"]]
        body=streams.clean(reply)
        prev=one(c,"SELECT kind,text FROM lines WHERE id=? ORDER BY seq DESC LIMIT 1",key)
        if body and body.strip() != (prev.get("text") or "").strip():
            _line(c,key,streams.event("reply" if state=="replied" else "system",body),t)
        c.execute("UPDATE work SET touched=?,end=?,state=?,outcome=?,reply=?,session=coalesce(?,session) WHERE id=?",
                  (t,t,state,status,body[:6000],session,key))


def intervene(key,act,note="",now=None):
    t=now or time.time()
    text=streams.clean(note).strip()[:4000]
    labels={"steer":"人工改向","takeover":"人工接管","stop":"人工停止","pause":"人工暂停",
            "continue":"人工续跑","transfer":"人工转交","resume":"恢复","retry":"人工重试"}
    if act not in labels:
        raise ValueError("未知操作")
    with db(True) as c:
        r=get(c,key)
        _line(c,r["id"],streams.event("control",labels[act]+(" · "+text if text else "")),t)
        state="stopping" if act in ("stop","takeover","transfer","pause") else r["state"]
        if r["end"]:
            state=r["state"]
        c.execute("UPDATE work SET manual=?,reason=?,stopat=?,state=?,touched=? WHERE id=?",
                  (act,text,t if act=="stop" else None,state,t,r["id"]))
        if act!="stop":
            c.execute("UPDATE notes SET taken=1,seen=1 WHERE id=? AND type='ask'",(r["id"],))
        return r


def timeline(key,before=0,query="",limit=65,seq=0,offset=0):
    with db() as c:
        r=get(c,key)
        if seq:
            item=one(c,"SELECT * FROM lines WHERE id=? AND seq=?",r["id"],int(seq))
            if not item:
                raise ValueError("未找到这条记录")
            body=item["text"]+("\n\n"+item["detail"] if item["detail"] else "")
            offset=max(0,int(offset))
            return dict(content=body[offset:offset+LIMIT],offset=offset,total=len(body))
        limit=min(150,max(1,int(limit)))
        filters="AND (instr(lower(text),lower(?)) OR instr(lower(detail),lower(?)))" if query else ""
        if r["kind"]=="zcode":
            # 旧版将维护提示和人工中断存成错误。只在展示时过滤，不重写历史。
            c.create_function("z_notice",1,streams.zcode_notice)
            c.create_function("z_cancel",1,streams.zcode_cancel)
            filters+=""" AND NOT (kind='stderr' AND (z_notice(text) OR
              (z_cancel(text) AND EXISTS (SELECT 1 FROM lines ctrl WHERE ctrl.id=lines.id
              AND ctrl.kind='control' AND ctrl.seq<lines.seq AND ctrl.ts BETWEEN lines.ts-10 AND lines.ts
              AND (ctrl.text LIKE '人工改向%' OR ctrl.text LIKE '人工停止%' OR ctrl.text LIKE '人工暂停%')))))"""
        args=[r["id"],int(before or 2**61)]+([query[:140],query[:140]] if query else [])+[limit+1]
        ls=rows(c,"""SELECT seq,ts,kind,substr(text,1,CASE WHEN kind IN ('command','tool','file','plan') THEN 180 ELSE 4600 END) text,
              length(text) n,length(detail) more,status,code FROM lines WHERE id=? AND seq<? """+filters+" ORDER BY seq DESC LIMIT ?",*args)
        return dict(items=ls[:limit][::-1],older=len(ls)>limit,job=public(r))


def public(r):
    return {k:v for k,v in r.items() if k not in ("root","reply","session","run","conv","evidence","blocked")}


def jobs(project="",limit=90,batch="",*,hud=False):
    if not file().exists():
        return []
    # 折叠条只用标题、进度、交付和归属。不要先读出每单的长回复、交付文件和会话再丢弃。
    fields=("w.id,w.agent,w.state,w.start,w.end,w.done,w.total,w.unit,w.task,g.project,f.child,w.review"
            if hud else "w.*,g.owner,g.project,g.batch,g.label,g.freeze,f.child")
    with db() as c:
        result=rows(c,f"""SELECT {fields} FROM work w JOIN groups g ON w.g=g.g LEFT JOIN follows f ON f.parent=w.id
                WHERE (?='' OR g.project=?) AND (?='' OR g.batch=?) ORDER BY w.end IS NULL DESC,w.start DESC LIMIT ?""",
                project,project,batch,batch,min(300,max(1,int(limit))))
        return result if hud else [public(r) for r in result]


def annotate(key,kind,text):
    ingest(key,[streams.event(kind,text)])


def snapshot(c,g,t):
    q=one(c,"SELECT * FROM groups WHERE g=?",g)
    if not q:
        raise ValueError("找不到任务组")
    rs=rows(c,"""SELECT w.*, f.child,f.asked FROM work w LEFT JOIN follows f ON f.parent=w.id
                    WHERE w.g=? ORDER BY w.start""",g)
    linking=any(r["asked"] and not r["child"] and t-r["asked"]<120 for r in rs)
    visible=[r for r in rs if not r["child"] and (r["manual"] not in ("continue","transfer","retry") or not r["end"] or r["state"]=="replied")]
    if not visible:
        visible=rs
    working=[r for r in visible if not r["end"]]
    paused=[r for r in visible if r["state"]=="paused"]
    stopped=[r for r in visible if r["manual"]=="stop" and not r.get("reason") and r.get("stopat")]
    failed=[r for r in visible if r["state"]=="failed"]
    replied=[r for r in visible if r["state"]=="replied"]
    passed=sum(1 for r in visible if r["review"]=="accepted")
    missing=max(0,q["expected"]-len(visible))
    counted=bool(visible) and not missing and all(r["total"] for r in visible) and len({r["unit"] for r in visible})==1
    unit=visible[0]["unit"] if counted else "单"
    total=sum(r["total"] for r in visible) if counted else len(visible)+missing
    done=sum(r["done"] for r in visible) if counted else len(replied)
    elapsed=max(0,(t if q["state"]=="active" else max((r["end"] or t for r in rs),default=t))-q["started"])
    desc=[q["project"]+((" · "+q["batch"]) if q["batch"] else "")+((" · "+q["label"]) if q["label"] else "")]
    brief=[(q["label"] or q["project"])[:18]]
    if counted:
        brief.append(f"已报 {done}/{total} {unit}")
        desc.append(f"已报 {done}/{total}{unit}")
    else:
        brief.append(f"已回 {len(replied)}/{len(visible)+missing} 单")
    if len(visible)+missing>1:
        desc.append(f"已回 {len(replied)}/{len(visible)+missing} 单")
    desc.append(f"已用 {round(elapsed/60,1)} 分钟")
    if working:
        queued=sum(r["state"] in ("staged","queued") for r in working)
        desc.append(f"仍有 {len(working)} 单未结束"+(f"，{queued} 单排队" if queued else ""))
        if len(visible)>1 and counted:
            brief.append(f"剩 {len(working)} 单")
        quiet=max(0,t-max(r["touched"] for r in working))
        if quiet>=120:
            desc.append(f"{int(quiet//60)} 分钟无新输出")
            brief.append(desc[-1])
        last=max(working,key=lambda r:r["touched"])
        if last["report"]:
            desc.append(last["report"][:96])
        elif last["task"]:
            desc.append(last["agent"]+" · "+last["task"][:52])
        if done>=3 and total>done and elapsed>=60 and not missing and quiet<120 and not paused:
            eta=max(1,round((total-done)*elapsed/done/60))
            desc.append(f"按当前速度估算剩余约 {eta} 分钟")
            brief.append(f"预计还需 {eta} 分钟")
    if paused:
        desc.append(f"人工暂停 {len(paused)} 单")
    if missing:
        desc.append(f"尚有 {missing} 单未登记")
    if failed:
        desc.append(f"{len(failed)} 单失败")
        brief.append(desc[-1])
    if replied:
        desc.append(f"已验收 {passed}/{len(replied)} 单")
    manual=[r for r in rs if r["manual"] and r["manual"]!="resume"]
    if manual:
        desc.append("人工干预 "+str(len(manual))+" 单，"+("先询问停止原因" if stopped else "按最新方向验收，勿自动重派"))
        reasons=[r for r in manual if r["reason"]]
        if reasons:
            change=max(reasons,key=lambda r:r["touched"])
            desc.append("人工说明 "+change["reason"][:96])
    finished=not working and not missing and not paused and not linking
    return dict(g=g,elapsed=elapsed,active=len(working),paused=len(paused),linking=linking,total=total,done=done,unit=unit,summary=" · ".join(desc),short=" · ".join(brief),
                failed=len(failed),complete=finished,expected=q["expected"],review=passed,stopped=stopped,
                recent=max((r["end"] or 0 for r in rs),default=0),history=rs,group=q,missing=missing)


def tick(now=None,group=None):
    """只把到期的回音记到本地。任何客户端都不能借此启动模型。"""
    if not file().exists():
        return []
    t=now or time.time()
    out=[]
    with db() as read:
        if not read.execute("SELECT 1 FROM groups WHERE state='active' LIMIT 1").fetchone():
            return []
    with db(True) as c:
        query="SELECT * FROM groups WHERE state='active'"+(" AND g=?" if group else "")
        for q in rows(c,query,*([group] if group else [])):
            g=q["g"]
            snap=snapshot(c,g,t)
            if not snap["history"] or snap["linking"] or (not snap["active"] and snap["paused"] and not snap["stopped"]):
                continue
            unasked=[r for r in snap["stopped"] if not one(c,"SELECT 1 FROM notes WHERE id=? AND type='ask'",r["id"])]
            asking=[r for r in unasked if t-r["stopat"]>=GRACE]
            if asking:
                for r in asking:
                    _notice(c,g,r["id"],"ask","人工停止且没有后续操作 · 请问用户是取消、调整方向还是换人。"+r["task"][:90],t)
                c.execute("UPDATE groups SET last=? WHERE g=?",(t,g))
                out.append("ask")
            if unasked and len(asking)!=len(unasked):
                continue
            elapsed=snap["elapsed"]
            half=snap["total"]>=LARGE and 2*snap["done"]>=snap["total"] and not q["half"]
            due=t-q["last"] >= q["pace"]*(1 if q["last"]==q["started"] else 2)
            if snap["complete"]:
                if t-snap["recent"]<CLUMP:
                    continue
                c.execute("UPDATE groups SET state='closed' WHERE g=?",(g,))
                if all(r["manual"] in ("stop","takeover","transfer","continue","pause","retry") and r["state"]!="replied" for r in snap["history"]):
                    continue
                if all(r["manual"] and r["state"] in ("taken","stopped") for r in snap["history"] if not r["child"]):
                    continue
                typ="final"
            elif q["freeze"] and not any(r["state"]=="running" for r in snap["history"] if not r["end"]):
                continue
            elif snap["missing"] and not snap["active"] and t-max(q["started"],snap["recent"])>q["pace"] and due:
                typ="incomplete"
            elif asking or not snap["active"] or all(r["state"]=="paused" or r["manual"]=="pause" for r in snap["history"] if not r["end"]):
                continue
            elif half and elapsed>=30 and t-q["last"]>=min(60,q["pace"]) and snap["done"]<snap["total"]:
                typ="half"
            elif due:
                typ="timer"
            else:
                continue
            if typ=="final":
                c.execute("UPDATE notes SET taken=1,seen=1 WHERE g=? AND type IN ('timer','half','incomplete') AND taken=0",(g,))
            else:
                c.execute("UPDATE notes SET taken=1,seen=1 WHERE g=? AND type IN ('timer','incomplete') AND taken=0",(g,))
            label={"half":"已过半","final":"本组已结束，检查产物","timer":"长任务进度","incomplete":"分组尚未派齐"}[typ]
            text=label+" · "+snap["summary"]
            if typ=="final":
                tail=[r["agent"]+" "+(r["job"] or r["id"])+" "+(r["reply"] or r["state"])[:180] for r in snap["history"] if not r["child"] and r["state"] in ("replied","failed")]
                text+="\n"+"\n".join(tail[:5])[:1150]
                if len(tail)>5:
                    text+=f"\n其余 {len(tail)-5} 单请按组查询。"
            c.execute("UPDATE groups SET last=?,half=? WHERE g=?",(t,int(q["half"] or half),g))
            chip={"half":"本组过半","final":"本组已结束","timer":"本组进度","incomplete":"待补派"}[typ]
            _notice(c,g,"",typ,text,t,chip+" · "+snap["short"])
            out.append(typ)
    return out


def notifications(limit=15,now=None):
    if not file().exists():
        return []
    t=time.time() if now is None else now
    with db() as c:
        # 工单里保留完整记录。过期的请求提醒不再挤掉进度和完成通知。
        return rows(c,"""SELECT * FROM notes WHERE seen=0 AND (type!='health' OR t>=?)
            ORDER BY type='health' DESC,seq DESC LIMIT ?""",t-30,limit)


def dismiss(seq):
    with db(True) as c:
        c.execute("UPDATE notes SET seen=1 WHERE seq=?",(int(seq),))


def query_groups(owner,conv="",ids=(),project=""):
    if not file().exists():
        return []
    with db() as c:
        if ids:
            groups=set()
            for i in ids:
                q=one(c,"SELECT g,owner,conv FROM groups WHERE g=?",i)
                if not q:
                    q=one(c,"SELECT t.g,t.owner,t.conv FROM work w JOIN groups t ON w.g=t.g WHERE w.job=? OR w.id=?",i,i)
                if not q or q["owner"]!=owner or q["conv"]!=(conv or ""):
                    continue
                groups.add(q["g"])
            return sorted(groups)
        return [x["g"] for x in rows(c,"""SELECT g FROM groups WHERE owner=? AND conv=? AND (?='' OR project=?)
            AND (state='active' OR EXISTS(SELECT 1 FROM notes n WHERE n.g=groups.g AND taken=0))""",owner,conv,project,project)]


def collect(groups,mark=True,now=None,listener=""):
    """单次原子领取，同组内的提醒合成一次。用户看过 HUD 不会吞掉主位回音。"""
    if not groups or not file().exists():
        return [],[]
    tick(now)
    with db(mark) as c:
        target="("+",".join("?" for _ in groups)+")"
        clause=" AND NOT EXISTS (SELECT 1 FROM listeners l WHERE l.g=notes.g AND l.token!=? AND l.expires>?)" if mark else ""
        args=[*groups,listener,now or time.time()] if mark else groups
        ns=rows(c,"SELECT * FROM notes WHERE taken=0 AND g IN "+target+clause+" ORDER BY seq",*args)
        active=[x["g"] for x in rows(c,"SELECT g FROM groups WHERE state='active' AND g IN "+target,*groups)]
        if mark and ns:
            c.executemany("UPDATE notes SET taken=1 WHERE seq=?",[(n["seq"],) for n in ns])
        return ns,active


def wait_command(ids,conv=""):
    # 部分桌面客户端不传窗口号给后台 shell。只把 Bus 自己的短窗口标识带回去。
    cmd="agentbus wait --smart "
    if re.fullmatch(r"mcp-[a-f0-9]{8}",conv):
        cmd+="--window "+conv+" "
    return cmd+" ".join(ids)


def summary(groups,mark=True,now=None,listener="",conv="",automatic=False):
    ns,active=collect(groups,mark,now,listener)
    if automatic and any(n["type"]=="final" for n in ns):
        # 同步 ask 已在原工具回执里交付，HUD 仍保留提醒。显式等待和后台工单不受影响。
        with db() as c:
            ns=[n for n in ns if n["type"]!="final" or one(c,
                "SELECT 1 FROM work WHERE g=? AND (coalesce(job,'')!='' OR outcome='lost') LIMIT 1",n["g"])]
    if not ns:
        return "",active
    text="\n".join(dict.fromkeys(n["text"] for n in ns))[:3600]
    if active:
        text+="\n核对上述实际进展后，向用户简报一次。若当前客户端支持后台等待，继续后台执行 "+wait_command(active,conv)
    return text,active


def receive(me,mark=True):
    if not file().exists():
        return ""
    import routing
    conv=me[5:] if me.startswith("conv:") else ""
    owner=me[4:] if me.startswith("who:") else routing.actor()
    if owner in ("user","unknown") and not conv:
        return ""
    return summary(query_groups(owner,conv),mark,conv=conv,automatic=True)[0]


def listen(groups,token,now):
    """每组只挂一个后台等待者。进程消失后，普通工具回音最长 30 秒即可接手。"""
    with db(True) as c:
        c.execute("DELETE FROM listeners WHERE expires<=?",(now,))
        for g in groups:
            c.execute("INSERT OR IGNORE INTO listeners VALUES(?,?,?)",(g,token,now+30))
        c.execute("UPDATE listeners SET expires=? WHERE token=?",(now+30,token))
        return [g for g in groups if one(c,"SELECT g FROM listeners WHERE g=? AND token=?",g,token)]


def wait(ids,me,minutes=240):
    import routing
    conv=me[5:] if me.startswith("conv:") else ""
    owner=me[4:] if me.startswith("who:") else routing.actor()
    start=time.time()
    deadline=start+max(1,minutes*60)
    token=uuid.uuid4().hex
    held=[]
    last=0
    try:
        while time.time()<deadline:
            groups=query_groups(owner,conv,ids)
            if groups and (groups!=held or time.time()-last>=12):
                last=time.time()
                held=listen(groups,token,last)
                if not held:
                    return "本组已有后台等待，无需重复挂起。"
            text,active=summary(held,listener=token,conv=conv)
            if text:
                return text
            if ids and not groups and time.time()-start>10:
                return "该窗口未找到登记工单，请检查派活回执。"
            if groups and not active:
                return "本组已结束，回音已交付或无需主动询问。"
            if not ids and not groups and time.time()-start>5:
                return "当前窗口没有未结束的任务组。"
            time.sleep(min(2,max(0,deadline-time.time())))
        return "等待到期，工作仍在后台继续。"
    finally:
        if held and file().exists():
            with db(True) as c:
                c.execute("DELETE FROM listeners WHERE token=?",(token,))


def scope(agent,model):
    return str(agent)+"|"+str(model or "")


# 已开的旧 MCP 进程可能在首次派活时才导入 desk。兼容其查询，旧请求错误永不拒单。
def preflight(agent,model):
    return None


def circuit(agent,model):
    return {}


def holds():
    return []


def _health_note(c,w,msg,t):
    # 直接提醒使用者，避免每次网络波动都唤醒主位。工单的最终回报照常交付。
    c.execute("INSERT INTO notes(g,id,t,type,text,taken) VALUES(?,?,?,'health',?,1)",
              (w["g"],w["id"],t,streams.clean(msg)[:600]))
    _line(c,w["id"],streams.event("error",msg),t)


def warn(key,message,t):
    with db(True) as c:
        w=get(c,key)
        _health_note(c,w,w["agent"]+" · "+message,t)


def failure(key,code,exhausted=False,now=None):
    """只合并同队员、同模型的短时间错误。计数不能改变工单或派活状态。"""
    import health
    t=time.time() if now is None else now
    with db(True) as c:
        w=get(c,key)
        k=scope(w["agent"],w["model"])
        old=one(c,"SELECT recent,notified FROM request_streaks WHERE k=?",k)
        recent=[(at,v) for at,v in json.loads(old["recent"]) if 0<=t-at<=health.WINDOW] if old else []
        recent=(recent+[(t,str(code))])[-3:]
        notified=old.get("notified")
        msg=None
        if (exhausted or len(recent)>=3) and (notified is None or t<notified or t-notified>=health.WINDOW):
            codes=[v for _,v in recent]
            label="执行器重试已用尽" if exhausted else "连续 3 次请求失败"
            detail=" / ".join(dict.fromkeys(codes))
            advice="请检查账号额度或请求频率" if set(codes)=={"429"} else "请检查网络、服务或账号"
            msg=f"{w['agent']} · {label}（{detail}），{advice}。"
            _health_note(c,w,msg,t)
            notified=t
        c.execute("INSERT OR REPLACE INTO request_streaks(k,recent,notified) VALUES (?,?,?)",
                  (k,json.dumps(recent),notified))
        return msg


def success(key):
    with db(True) as c:
        w=get(c,key)
        c.execute("DELETE FROM request_streaks WHERE k=?",(scope(w["agent"],w["model"]),))


def change_role(project,batch,owner,role,agent,hours=12):
    from config import agents_dict,load_config
    import routing
    members=agents_dict(load_config(project))
    kind,label=config.resolve_tag(role)
    if not label or len(label)>120 or owner not in members or config.sealed(members[owner]):
        raise ValueError("需要明确主位和岗位")
    if agent and (agent not in members or routing.reason(agent,owner,members)):
        raise ValueError("不能临时分配给这个执行器")
    with db(True) as c:
        if agent:
            c.execute("INSERT OR REPLACE INTO overrides VALUES(?,?,?,?,?,?)",
                      (project,batch or "",owner,label,agent,time.time()+3600*max(.1,min(168,float(hours)))))
        else:
            c.execute("DELETE FROM overrides WHERE project=? AND batch=? AND owner=? AND role=?",(project,batch or "",owner,label))


def temporary(cfg,project,batch,owner):
    if not file().exists():
        return cfg
    with db() as c:
        rules=rows(c,"SELECT * FROM overrides WHERE project=? AND batch IN ('',?) AND owner=? AND expires>? ORDER BY batch",
                   project,batch,owner,time.time())
    return dict(cfg,_temporary={r["role"]:r["agent"] for r in rules})


def control_rows():
    with db() as c:
        return rows(c,"SELECT * FROM overrides WHERE expires>?",time.time())


def gate(g):
    if not g or not file().exists():
        return ""
    with db() as c:
        obj=one(c,"SELECT * FROM groups WHERE g=?",g)
        if obj.get("freeze"):
            return "这组已暂停接单"
        if obj and obj.get("state")!="active":
            return "任务组已结束"
        return ""


def group_action(g,act):
    with db(True) as c:
        q=one(c,"SELECT * FROM groups WHERE g=? AND state='active'",g)
        if not q:
            raise ValueError("任务组不存在或已结束")
        if act=="seal":
            c.execute("UPDATE groups SET expected=0 WHERE g=?",(g,))
        elif act in ("freeze","unfreeze"):
            c.execute("UPDATE groups SET freeze=? WHERE g=?",(int(act=="freeze"),g))
        else:
            raise ValueError("无法识别操作")

