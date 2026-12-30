"""独立预览版使用一次性目录和本机模拟事件。没有任何模型、真实工单或桌面采样入口。"""
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import uuid


def seed():
    import attention,config,desk,streams,desk_api
    root=config.HOME/"样例"
    root.mkdir(exist_ok=True,parents=True)
    config.create_project("样例项目",str(root))
    config.set_current("样例项目")
    cfg=config.load_config()
    cfg.setdefault("settings",{}).update(setup_done=True,lang="zh",tour_done=True,hud=dict(view="avatar",dock="top",enabled=True,autopop=False))
    config.save_config(cfg)
    name,project,bus,batch=config.project()
    config.save_json(root/"项目.json",{"开工必读":["资料说明.md"],"当前批次":"第 03 批"})
    (root/"资料说明.md").write_text("插图风格应当保持统一。")
    time0=time.time()-420
    tasks=[("codex","核对插图与目录"),("opencode","检查脚本格式"),("zcode","整理素材清单")]
    for i,(a,t) in enumerate(tasks):
     key=f"样例项目/1228-04523{i}-b62a-{a}"
     r=dict(id=key,task=t,title=t,batch="第 03 批",project="样例项目",start=time0+i,agent=a,frm="codebuddy",conv="session-a",run=key.split("/")[-1],kind="codex",tag="视觉检查",billing="none")
     live=bus/"runs"/(r["run"]+".live")
     r["out"]=str(live)
     r["desk_group"]=desk.register(r,root,"检查资料目录，核对 20 张插图的尺寸、编号和文件格式。",units=20,now=r["start"])
     desk.setstate(key,"running")
     if i==0:
      ev=[dict(type="item.completed",item=dict(type="agent_message",text="我先对照插图清单检查文件。发现缺项时会保留原编号，方便你回头定位。")),
          dict(type="item.started",item=dict(type="command_execution",id="1",command="/bin/zsh -lc 'ls -lh 插图/'")),
          dict(type="item.completed",item=dict(type="command_execution",id="1",command="/bin/zsh -lc 'ls -lh 插图/'",aggregated_output="插图_01.png  1.2 MB\n插图_02.png  1.5 MB\n"+"".join("插图_%02d.png  1.7 MB\n"%x for x in range(3,21)),exit_code=0)),
          dict(type="item.completed",item=dict(type="command_execution",id="2",command="python3 工具/检查尺寸.py --dir 插图 --format png",aggregated_output="检查完成：8 张符合要求。",exit_code=0)),
          dict(type="item.completed",item=dict(type="agent_message",text="已完成 8/20。前 8 张的分辨率都是 **1920 × 1080**。正在核对下一组的编号。")),
          dict(type="item.started",item=dict(type="command_execution",id="3",command="python3 工具/核对编号.py --from 9 --to 20"))]
      data="\n".join(json.dumps(o,ensure_ascii=False) for o in ev)+"\n"
      live.write_text(data)
      desk.ingest(key,list(streams.Reader("codex").feed(data.encode())))
    
     else:
      desk.progress(key,20,20,"清单已核对",now=time0+i+181)
      desk.finish(key,"ok","已检查，请核对产物。",now=time0+i+187)
      desk_api.evidence(key,["资料说明.md"])
    import knowledge
    knowledge.propose(name,root,"封面按批次区分主色。")
    seed_attention()


def seed_attention():
    """演示用的 58 分 20 秒样本。一次性写入临时数据库，不运行设备探针。"""
    from contextlib import closing
    import attention
    timeline=[("剪映专业版",610),("微信",70),("Safari",100),("Pages",360),("Codex",90),("Pages",60),
              ("Keynote",300),("哔哩哔哩",120),("微信",130),("Codex",350),("微信",70),("备忘录",40),
              ("剪映专业版",680),("Safari",130),("Terminal",80),("Pages",310)]
    t0=int(time.time())-sum(n for _,n in timeline)
    rows=[]
    for name,n in timeline:
        for _ in range(n//10):
            i=len(rows)
            parallel=0 if i<34 or 114<=i<153 else 3 if 65<=i<102 else 2 if 154<=i<217 else 1
            rows.append((t0+10*i,10,name,attention.classify(name,{}),parallel,int(100<i<235)))
    attention.configure(dict(enabled=True,paused=True))
    with closing(attention.connect()) as c:
        c.executemany("INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?)",rows)
        c.commit()


def state(_project=None):
    import service,desk,config
    scene=json.loads(Path(__file__).with_name("desk-scene.json").read_text())
    cfg=config.load_config()
    active=[r for r in desk.jobs() if not r["end"]]
    running={r["id"]:dict(id=r["id"],agent=r["agent"],title=r["task"],task=r["task"],start=r["start"],desk_group=r["g"],
               conv="session-a",batch=r["batch"],project=r["project"],frm=r["owner"],room="session-a",
               kind=r["kind"],run=r["id"].split("/")[-1],billing="none",brief=r["report"] or "核对编号",headline=r["task"]) for r in active}
    by={r["agent"]:r for r in running.values()}
    for a in scene["agents"]:
        aid=a["id"]
        art=service.CHAR_FILE.get(aid,aid)
        job=by.get(aid) or {}
        a.update(state="working" if job else "off",since=job.get("start"),task=job.get("task"),acts=[],
                 avatar=f"assets/avatars/v2-{art}.png",frames=service.anim_info(art),lihui=service.lihui_of(art),
                 desk=service.desk_art(config.agents_dict(cfg)[aid]),brain={},cloneable=False,installed=True)
    rooms=service.build_rooms(running,[],scene["agents"],cfg)
    scene.update(rooms=rooms,offices=service.build_offices(rooms,scene["agents"],cfg),running=list(running.values()),
                 settings=service.settings(cfg),quota={"codex":{},"deepseek":{}},art=service.art_info(),
                 names={a["id"]:a["name"] for a in scene["agents"]},lead="codebuddy")
    scene["settings"]["preview"]=True
    return scene


def submit(data,parent=""):
    import config,desk,desk_api,streams
    name,root,bus,_=config.project()
    agent=data.get("agent") or "codex"
    task=str(data.get("task") or "")[:1400]
    jid=uuid.uuid4().hex[:14]
    if parent:
        old,g,task=desk_api.details(parent)
        agent=data.get("agent") or old["agent"]
    if agent not in ("codex","zcode","opencode","codebuddy") or not task.strip():
        raise ValueError("请选择示例队员并填写演示任务")
    rec=dict(id=name+"/"+jid,job=jid,project=name,batch="第 03 批",conv="session-a",task=task,agent=agent,frm="codebuddy",kind="codex",run=jid)
    if parent:
        desk.reserve_follow(parent,"transfer" if old["agent"]!=agent else "continue",data.get("text",""))
    try:
        desk.register(rec,root,task,parent=parent,units=0 if parent else int(data.get("units") or 0))
    except Exception:
        if parent:
            desk.undo_follow(parent)
        raise
    desk.setstate(rec["id"],"running")
    demo_log(rec["id"],"演示工单已接收。可以插话、暂停或点「推进示例」检查效果。")
    return dict(id=jid,message="已创建模拟工单")


def demo_log(key,msg):
    import streams,config,desk,desk_api
    w,_,_=desk_api.details(key)
    path=config.project()[2]/"runs"/(w["run"]+".live")
    raw=json.dumps({"type":"item.completed","item":{"type":"agent_message","text":msg}},ensure_ascii=False)+"\n"
    with path.open("a",encoding="utf-8") as f:
        f.write(raw)
    desk.ingest(w["id"],list(streams.Reader("codex").feed(raw.encode("utf-8"))))


def operate(data):
    import desk,desk_api
    key=data["id"]
    act=data["action"]
    note=str(data.get("text",""))[:500]
    w,g,_=desk_api.details(key)
    if act in ("accept","changes"):
        return desk_api.control(data)
    if act in ("continue","transfer"):
        return submit(data,key)
    if w["end"]:
        raise ValueError("请切换至运行中的示例")
    if act in ("stop","pause"):
        desk.intervene(key,act,note)
        desk.finish(key,"stopped","模拟执行器已退出")
    elif act=="steer":
        desk.intervene(key,"steer",note)
        demo_log(key,"收到调整。后续会先按这条要求核对。")
    elif act=="step":
        n=min(w["total"],w["done"]+max(1,w["total"]//5))
        if w["total"]:
            desk.progress(key,n,w["total"],"模拟进度")
        if n==w["total"]:
            desk_api.evidence(key,["资料说明.md"])
            desk.finish(key,"ok","样例已完成，可以核对资料说明。")
        else:
            demo_log(key,f"刚核对到第 {n} 项。")
        desk.tick()
    elif act=="network":
        for code in ("429","502","503"):
            desk.failure(key,code)
        desk.finish(key,"error","已停止模拟重试。")
    else:
        raise ValueError("该功能仅在日常版开放")
    return dict(message="已更新示例")


def serve(port):
    # 在加载业务模块之前就隔离所有路径。独立版只允许下列本地请求。
    with tempfile.TemporaryDirectory(prefix="agentbus-desk-preview-") as home:
        os.environ.update(HOME=home,AGENTBUS_HOME=str(Path(home)/"demo"),AGENTBUS_STANDALONE="1",
                          AGENTBUS_PORT=str(port),AGENTBUS_SELF="user")
        import service,desk_api,config,attention
        from urllib.parse import urlparse
        seed()
        service.state=state
        desk_api.daemon=lambda:None
        def quit_with_window():
            while os.getppid()==parent:
                time.sleep(1)
            if service._server:
                service._server.shutdown()
        parent=os.getppid()
        threading.Thread(target=quit_with_window,daemon=True).start()
        class Demo(service.Handler):
            def _do_get(self):
                path=urlparse(self.path).path
                if path.startswith(("/api/","/oauth","/.well-known")) and not (
                    path in ("/api/catalog","/api/health","/api/state","/api/events","/api/settings","/api/shutdown","/api/bill")
                    or path.startswith("/api/desk/")):
                    return self._json({})
                return super()._do_get()

            def _do_post(self):
                path=urlparse(self.path).path
                try:
                    data=json.loads(self._body or b"{}")
                    if not isinstance(data,dict):
                        raise ValueError("无效的演示参数")
                    if path=="/api/desk/dispatch":
                        return self._json(submit(data))
                    if path=="/api/desk/control":
                        return self._json(operate(data))
                    if path=="/api/settings":
                        def change(cfg):
                            hud=cfg.setdefault("settings",{}).setdefault("hud",{})
                            hud.update({k:v for k,v in (data.get("hud") or {}).items() if k in hud or k in ("focus","offset","pop_direct","dock","view")})
                        config.update_json(config.CONFIG,change)
                        return self._json({"ok":True})
                    if path=="/api/desk/focus" and any(k in data for k in ("enabled","paused","domains")):
                        raise ValueError("预览版只显示示例统计，不采集真实桌面活动")
                    if path in ("/api/desk/focus","/api/desk/erase","/api/desk/dismiss","/api/desk/release",
                                "/api/desk/group","/api/desk/remember","/api/desk/role"):
                        return super()._do_post()
                    raise ValueError("演示环境不会启动外部工具或修改日常设置")
                except (ValueError,TypeError,KeyError,AttributeError) as exc:
                    return self._json({"error":str(exc)},400)
        service.Handler=Demo
        service.serve(port)

