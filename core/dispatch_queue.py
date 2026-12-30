"""批量预登记，只为本次派活创建一个生产者；不常驻，不重派，不调用模型。"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import config
import desk
import pf
import streams

CAP=6


def job_id(used=()):
    for _ in range(200):
        key=time.strftime("%m%d-%H%M%S-")+uuid.uuid4().hex[:4]
        if key not in used and not (config.HOME/"jobs"/(key+".json")).exists() and not (config.HOME/"jobs"/(key+".log")).exists():
            return key
    raise ValueError("无法分配唯一工单号")


def stage(specs,owner,conv,root,label,members):
    import brains
    plan=[]
    ids=set()
    token=uuid.uuid4().hex
    for spec in specs:
        job=job_id(ids)
        ids.add(job)
        aid=spec["agent"]
        if not re.fullmatch(r"[\w-]+",aid):
            raise ValueError("不支持这个队员标识")
        plan.append({"job":job,"run":job+"-"+aid,"args":spec})
    env=dict(os.environ,AGENTBUS_CONV=conv or "",AGENTBUS_SELF=owner,
             AGENTBUS_DISPATCHER=token,PYTHONIOENCODING="utf-8")
    cfg=config.load_config(specs[0]["project"])
    # 子进程只能在事务提交后读到队列。所有提示通过匿名文件传递。
    with tempfile.TemporaryFile() as tmp:
        tmp.write(json.dumps(plan,ensure_ascii=False).encode())
        tmp.seek(0)
        with desk.db(True) as c:
            for item in plan:
                spec=item["args"]
                aid=spec["agent"]
                key=spec["project"]+"/"+item["run"]
                rec=dict(id=key,agent=aid,job=item["job"],run=item["run"],project=spec["project"],task=spec["task"],
                         kind=members[aid].get("run"),batch=spec["batch"],tag=spec.get("tag"),title=spec.get("title"),
                         frm=owner,conv=(conv or "")[:12])
                g=desk.register(rec,root,spec["task"],group=label,expected=len(specs),units=spec.get("units",0),
                                device=spec.get("device",""),model=brains.chosen(cfg,aid).get("model") or "",connection=c)
                c.execute("UPDATE work SET state='staged' WHERE id=?",(key,))
                c.execute("INSERT INTO queue(id,token,t) VALUES(?,?,?)",(key,token,time.time()))
            proc=subprocess.Popen([*pf.cli_cmd(),"--drain-desk"],stdin=tmp,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  cwd=str(root),env=env,**pf.group_kwargs())
    threading.Thread(target=proc.wait,daemon=True).start()
    return dict(group=label,ids=[it["job"] for it in plan],wait=desk.wait_command([g],(conv or "")[:12]))


def claim(c,key,rec,selector):
    token=os.getenv("AGENTBUS_QUEUE_TOKEN")
    if not token:
        return ""
    r=desk.one(c,"""SELECT w.g,w.job,w.state,w.agent,h.owner,h.conv,h.batch,h.label,h.project
             FROM work w JOIN groups h ON h.g=w.g JOIN queue q ON w.id=q.id WHERE w.id=? AND q.token=?""",key,token)
    if (not r or r["job"]!=rec.get("job") or r["state"]!="staged" or r["agent"]!=rec["agent"]
        or tuple(r[k] for k in ("project","batch","owner","conv","label"))!=selector):
        raise ValueError("工单已撤回或归属变化")
    c.execute("UPDATE work SET state='queued',session=?,touched=? WHERE id=?",(rec.get("session"),time.time(),key))
    c.execute("DELETE FROM queue WHERE id=?",(key,))
    return r["g"]


def abandon(key,note):
    with desk.db(True) as c:
        row=desk.one(c,"SELECT * FROM work WHERE id=? AND state='staged' AND end IS NULL",key)
        if row:
            t=time.time()
            text=streams.clean(note)[:400]
            c.execute("UPDATE work SET state='failed',touched=?,end=?,reply=?,outcome='not_started' WHERE id=?",(t,t,text,key))
            desk._line(c,key,streams.event("error",text),t)
        c.execute("DELETE FROM queue WHERE id=?",(key,))


def sweep(now):
    with desk.db() as c:
        expired=desk.rows(c,"SELECT id FROM queue WHERE t<?",now-120)
    for row in expired:
        abandon(row["id"],"排队进程已停止，未自动重派。请检查后决定是否继续。")


def drain():
    from mcp_server import start_job
    token=os.environ.pop("AGENTBUS_DISPATCHER","")
    if not re.fullmatch("[a-f0-9]{32}",token):
        raise ValueError("缺少派活凭据")
    plan=json.load(sys.stdin)
    active={}
    last=0
    while plan or active:
        if not desk.file().exists():
            return
        if time.time()-last>8:
            last=time.time()
            with desk.db(True) as c:
                c.execute("UPDATE queue SET t=? WHERE token=?",(last,token))
        for proc,(device,key) in list(active.items()):
            if proc.poll() is not None:
                del active[proc]
                abandon(key,"派活进程在接单前退出，请检查配置和派活日志。")
        if not plan or len(active)>=CAP:
            time.sleep(.25)
            continue
        with desk.db() as c:
            pending={r["job"]:r for r in desk.rows(c,"""SELECT w.id,w.job,w.agent,w.g,g.freeze FROM queue q
                 JOIN work w ON w.id=q.id JOIN groups g ON w.g=g.g
                 WHERE q.token=? AND w.end IS NULL AND w.state='staged'""",token)}
        plan=[it for it in plan if it["job"] in pending]
        if not plan:
            continue
        if next(iter(pending.values()))["freeze"]:
            time.sleep(1)
            continue
        # 不让一排占同一个设备的工作挡住另一台设备。
        busy_devices={d for d,_ in active.values() if d}
        idx=next((i for i,x in enumerate(plan) if x["args"].get("device") not in busy_devices),None)
        if idx is None:
            time.sleep(.3)
            continue
        item=plan.pop(idx)
        spec=item["args"]
        key=pending[item["job"]]["id"]
        try:
            if spec["agent"]!=pending[item["job"]]["agent"] or key!=spec["project"]+"/"+item["run"]:
                raise ValueError("队列与项目不符")
            def launched(proc):
                active[proc]=(spec.get("device"),key)
            start_job(spec,env_extra={"AGENTBUS_QUEUE_TOKEN":token},cwd=Path.cwd(),ticket=item["job"],launched=launched)
        except (ValueError,KeyError,OSError,TypeError,SystemExit) as e:
            abandon(key,"未开工。"+str(e))
