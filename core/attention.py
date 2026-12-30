"""本地可选的前台时间分配。只在明确开启后采样，无云端、无模型接口。"""
import ctypes
import datetime as dt
import functools
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

import config
import desktop_clients
import focus_context

FOCUS_SECONDS=180
SAMPLE_SECONDS=1
FLUSH_SECONDS=10
MAX_GAP=12
STALE_SECONDS=15
CATEGORIES=("创作","AI","会议","沟通","视频娱乐","浏览","其他","离开")
DEFAULTS=dict(enabled=False,paused=False,domains=False,mode="free",retention=14,idle=180,exclude=[],custom={},backlog=0)
BROWSERS={"com.google.Chrome":"Google Chrome","com.apple.Safari":"Safari","com.microsoft.edgemac":"Microsoft Edge","com.brave.Browser":"Brave Browser"}
LOCK=threading.RLock()
PROBE_STATUS=""
DOMAIN_STATUS=""
_SKIP=set()
_keys=focus_context.NONE
_entered=None
_last=None            # Start and metadata of the open interval, protected by LOCK.
_seen_at=None         # Last confirmed observation. Never extrapolate past this time.
_started=time.monotonic()
_heartbeat=None       # Includes ignored apps, so an intentional gap is not a failed probe.
_SELF_APPS={"agentbus","agentbus.app","app.agentbus.desktop"}
_MEETINGS={"腾讯会议","tencentmeeting","tencent meeting","voov meeting","voovmeeting","zoom.us","zoom workplace","webex","com.tencent.meeting"}
_IDS={"com.tencent.meeting":"腾讯会议","com.tencent.xinwechat":"微信","com.openai.codex":"Codex",
      "com.microsoft.edgemac":"Microsoft Edge","com.google.chrome":"Google Chrome",
      "com.apple.safari":"Safari","org.mozilla.firefox":"Firefox"}


def prefs():
    p=dict(DEFAULTS,**config.load_json(config.HOME/"focus-settings.json",{}))
    hud=(config.load_json(config.CONFIG,{}).get("settings") or {}).get("hud") or {}
    if "focus" in hud:
        p["mode"]="focus" if hud["focus"] else "free"
    return p


def configure(data):
    with LOCK:
        p=prefs()
        before=p.copy()
        for k in ("enabled","paused","domains"):
            if k in data:
                p[k]=data[k] is True
        for k,lo,hi in (("idle",60,1800),("retention",1,90),("backlog",0,100)):
            if k in data:
                p[k]=max(lo,min(hi,int(data[k])))
        if "mode" in data:
            p["mode"]="focus" if data["mode"]=="focus" else "free"
            def sync(cfg):
                cfg.setdefault("settings",{}).setdefault("hud",{})["focus"]=p["mode"]=="focus"
            config.update_json(config.CONFIG,sync,config.DEFAULT_CONFIG)
        if isinstance(data.get("exclude"),list):
            p["exclude"]=[a.strip()[:120].casefold() for a in data["exclude"] if isinstance(a,str) and a.strip()][:120]
        if isinstance(data.get("custom"),dict):
            p["custom"]={str(k).strip().casefold()[:120]:v for k,v in data["custom"].items() if v in CATEGORIES[:-1]}
        if not p["domains"]:
            _SKIP.clear()
        if any(before[k]!=p[k] for k in ("enabled","paused","domains","exclude","idle")):
            _flush()
            _reset()
        config.save_json(config.HOME/"focus-settings.json",p)
        if location().exists():
            with closing(connect()) as c:
                _expire(c,time.time()-p["retention"]*86400)
                c.commit()
        return p


def location():
    return config.HOME/"focus.sqlite3"


def connect():
    file=location()
    file.parent.mkdir(exist_ok=True,parents=True)
    c=sqlite3.connect(str(file),timeout=4)
    file.chmod(0o600)
    c.execute("PRAGMA secure_delete=ON")
    c.execute("CREATE TABLE IF NOT EXISTS samples(t INTEGER PRIMARY KEY,secs INTEGER,app TEXT,category TEXT,parallel INTEGER,waiting INTEGER)")
    c.execute("CREATE TABLE IF NOT EXISTS contexts(t INTEGER PRIMARY KEY,project TEXT,sid TEXT)")
    return c


def _expire(c,cutoff):
    c.execute("DELETE FROM samples WHERE t<?",(cutoff,))
    c.execute("DELETE FROM contexts WHERE t<?",(cutoff,))


def erase():
    with LOCK:
        _reset()
        if location().exists():
            with closing(connect()) as c:
                c.execute("DELETE FROM contexts")
                c.execute("DELETE FROM samples")
                c.commit()
                c.execute("VACUUM")
        p=prefs()
        p.update(custom={},enabled=False,paused=False,domains=False,exclude=[])
        config.save_json(config.HOME/"focus-settings.json",p)


@functools.lru_cache(maxsize=1)
def _probe():
    lib=ctypes.CDLL(str(Path(__file__).with_name("libabprobe.dylib")))
    f=lib.ab_foreground_v2
    f.argtypes=[ctypes.c_void_p,ctypes.c_size_t]
    f.restype=ctypes.c_int
    return f


def front():
    if sys.platform!="darwin":
        raise OSError("当前仅支持 macOS")
    buf=ctypes.create_string_buffer(4096)
    n=_probe()(buf,len(buf))
    if n<=0:
        raise OSError("无法读取前台应用")
    app,bundle,idle=json.loads(buf.raw[:n])
    if not (app or bundle):
        raise OSError("前台应用身份缺失")
    return app or bundle,bundle,idle


def domain(bundle):
    """可选自动化授权。脚本仅返回域名，不取页面内容或标题，浏览器已退出则跳过。"""
    global DOMAIN_STATUS
    if bundle not in BROWSERS or bundle in _SKIP:
        return ""
    browser=BROWSERS[bundle]
    tab="currentTab" if bundle=="com.apple.Safari" else "activeTab"
    src=('function run(){const app=Application('+json.dumps(browser)+');if(!app.running()||!app.frontmost())return "";'
         'const u=app.windows[0].'+tab+'.url();const m=/^https?:\\/\\/(?:[^@\\/]+@)?([a-zA-Z0-9.-]+)/i.exec(u);return m?m[1]:"";}')
    try:
        p=subprocess.run(["/usr/bin/osascript","-l","JavaScript","-e",src],capture_output=True,text=True,timeout=3)
        if p.returncode:
            if "-1743" in p.stderr or "not authorized" in p.stderr.lower():
                _SKIP.add(bundle)
                DOMAIN_STATUS=browser+" 未获自动化授权，只记录浏览器名"
            return ""
        host=p.stdout.strip().lower().removeprefix("www.")
        if re.fullmatch(r"[a-z0-9.-]{1,120}",host):
            DOMAIN_STATUS=""
            return host
    except (subprocess.SubprocessError,OSError):
        DOMAIN_STATUS="未获得域名，只记录应用时间"
    return ""


def classify(app,custom):
    s=app.casefold()
    if s in _SELF_APPS:
        return "其他"
    if s in custom:
        return custom[s]
    if desktop_clients.identify(app) or s in {"perplexity.ai","www.perplexity.ai"}:
        return "AI"
    if s in _MEETINGS:
        return "会议"
    for kind,words in (("AI",("codex","chatgpt","opencode","antigravity","gemini","豆包","qwen","deepseek","chat.openai","poe.com","workbuddy","cursor","kimi","zcode")),
                       ("视频娱乐",("抖音","小红书","douyin","youtube","bilibili","哔哩","tiktok","netflix","视频号","爱奇艺","xiaohongshu","快手")),
                       ("沟通",("wechat","微信","qq","slack","钉钉","飞书","feishu","lark","mail","discord","telegram","messages","信息","whatsapp")),
                       ("创作",("剪映","premiere","capcut","pages","word","photoshop","illustrator","blender","after effects","final cut","xcode","code","terminal","iterm","numbers","excel","keynote","notion","obsidian","wps","备忘录","figma")),
                       ("浏览",("browser","chrome","safari","edge","firefox","arc","浏览器","."))):
        if any(w in s for w in words):
            return kind
    return "其他"


def _reset():
    global _last,_seen_at,_heartbeat,_started,PROBE_STATUS,DOMAIN_STATUS,_keys,_entered
    _keys=focus_context.NONE
    _entered=None
    _last=_seen_at=_heartbeat=None
    _started=time.monotonic()
    PROBE_STATUS=DOMAIN_STATUS=""


def _flush(end=None):
    """Commit only observed time; do not charge a sleep, pause or broken probe to the last app."""
    global _last
    if not _last:
        return
    start,*fields=_last
    end=_seen_at if end is None else end
    if end is not None and end>start:
        with closing(connect()) as c:
            c.execute("INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?)",(start,end-start,*fields))
            if any(_keys):
                c.execute("INSERT OR REPLACE INTO contexts VALUES(?,?,?)",(start,*_keys))
            else:
                c.execute("DELETE FROM contexts WHERE t=?",(start,))
            if start//3600!=end//3600:
                _expire(c,end-prefs()["retention"]*86400)
            c.commit()
    _last=None


def _workload(t):
    """Optional enrichment. A busy, missing or incompatible work DB must not stop capture."""
    import desk
    try:
        if desk.file().exists():
            with closing(sqlite3.connect(desk.file().as_uri()+"?mode=ro",uri=True,timeout=.08)) as c:
                row=c.execute("""SELECT
                    (SELECT count(*) FROM work WHERE end IS NULL AND state IN ('running','steering')),
                    (SELECT count(*) FROM work WHERE state='replied' AND review IS NULL AND end>?
                     AND NOT EXISTS(SELECT 1 FROM follows WHERE parent=work.id AND child IS NOT NULL))""",(t-86400,)).fetchone()
                return row
    except (OSError,sqlite3.Error):
        pass
    return 0,0


def _failure():
    global _last,PROBE_STATUS
    with LOCK:
        _last=None
        PROBE_STATUS="前台采样中断，正在重试。中断期间不计时。"


def sample(now=None,probe=None):
    global _last,_seen_at,_heartbeat,PROBE_STATUS,_keys,_entered
    with LOCK:
        p=prefs()
        if not p["enabled"] or p["paused"]:
            _reset()
            return
    try:
        app,bundle,idle=(probe or front)()
        if not (app or bundle):
            raise ValueError("missing foreground identity")
    except (AttributeError,TypeError,ValueError,OSError):
        with LOCK:
            _flush()
            _failure()
        return
    t=int(time.time() if now is None else now)
    identity=bundle.casefold()
    name=_IDS.get(identity,app or bundle)
    keys={app.casefold(),identity,name.casefold()}
    own=not keys.isdisjoint(_SELF_APPS)
    ignore=own or not keys.isdisjoint(p["exclude"]) or bool(keys & {"loginwindow","com.apple.loginwindow"})
    if not ignore:
        if p["domains"] and idle<p["idle"]:
            host=domain(bundle)
            if host:
                name=host
                ignore=any(host==h or host.endswith("."+h) for h in p["exclude"])
        # Meeting windows remain identifiable while listening without touching the keyboard.
        # Never infer a call from an app running in the background.
        if idle>=p["idle"] and classify(name,{})!="会议":
            name="离开"
        kind="离开" if name=="离开" else classify(name,p["custom"])
        parallel,waiting=_workload(t)
        same=(_last and _last[1]==name and _seen_at is not None and 0<=t-_seen_at<=MAX_GAP)
        entered=_entered if same and _entered is not None else t
        keys=focus_context.resolve(identity,t,entered) if kind=="AI" else focus_context.NONE
    with LOCK:
        if p!=prefs():
            return
        PROBE_STATUS=""
        _heartbeat=t
        if ignore:
            _flush(t if own and _last and 0<=t-_seen_at<=MAX_GAP else None)
            return
        fields=(name[:120],kind,parallel,waiting)
        if _last:
            if t<_seen_at or t-_seen_at>MAX_GAP:
                _flush()
            elif _last[1:]!=fields or _keys!=keys or t-_last[0]>=FLUSH_SECONDS:
                _flush(t)
        if not _last:
            _last=(t,*fields)
            _keys=keys
            _entered=entered
        _seen_at=t


def flush():
    """Save the last confirmed seconds on an orderly service stop."""
    with LOCK:
        _flush()


def capture_loop():
    """Run only in the owning local service. Do not tie this clock to desk maintenance."""
    previous=None
    while True:
        started=time.monotonic()
        try:
            if previous is not None and started-previous>3*SAMPLE_SECONDS:
                flush()
            previous=started
            sample()
        except Exception as exc:
            _failure()
            print("[前台采样] "+type(exc).__name__,file=sys.stderr)
        time.sleep(max(.1,SAMPLE_SECONDS-(time.monotonic()-started)))



def interval(period,days,now):
    date=dt.date.fromtimestamp(now)
    midnight=lambda delta: int(dt.datetime.combine(date+dt.timedelta(days=delta),dt.time()).timestamp())
    noon=int(dt.datetime.combine(date,dt.time(12)).timestamp())
    begin,end=midnight(0),midnight(1)
    if period=="hour":
        return int(now)-3600,int(now),60
    if period=="am":
        return begin,noon,72
    if period=="pm":
        return noon,end,72
    if days>1:
        return midnight(1-days),end,84
    return begin,end,96


def _settle(rows,idle):
    """空闲满 idle 秒才判离开，所以离开前的那 idle 秒里其实也没有键鼠操作：读的时候一并算成离开。
    只在统计时换算，不改原始记录；会议听讲时本来就可以不碰键鼠，不动。"""
    out=[]
    cut=None # 从后往前走：下一段离开往前盖到哪一刻
    for t,secs,app,kind,jobs,waiting in reversed(rows):
        end=t+secs
        if kind=="离开":
            cut=t-idle
        elif cut is not None and end>cut and classify(app,{})!="会议":
            at=max(t,cut)
            out.append((at,end-at,"离开","离开",jobs,waiting))
            if at>t:
                out.append((t,at-t,app,kind,jobs,waiting))
            continue
        out.append((t,secs,app,kind,jobs,waiting))
    out.reverse()
    return out


def _stretches(samples,custom):
    """把同一应用的连续区间标出来。每个边界的前后文只用于判断，不重复计时。"""
    run=[]
    duration=0
    labels={}
    for t,secs,app,kind,jobs,waiting in samples:
        if kind!="离开":
            if app not in labels:
                labels[app]=classify(app,custom)
            kind=labels[app]
        if run and (run[-1][2]!=app or run[-1][3]!=kind or t!=run[-1][0]+run[-1][1]):
            focused=duration>=FOCUS_SECONDS and run[-1][3] in ("创作","AI")
            for item in run:
                yield (*item,focused)
            duration=0
            run=[]
        duration+=secs
        run.append((t,secs,app,kind,jobs,waiting))
    if run:
        focused=duration>=FOCUS_SECONDS and run[-1][3] in ("创作","AI")
        for item in run:
            yield (*item,focused)


def history(days=14,now=None):
    """每天每小时时间给了谁。只在主窗口打开专注页时算。"""
    p=prefs()
    now=now or time.time()
    days=min(90,max(1,int(days)))
    since,until,_=interval("day",max(2,days),now)
    out={}
    if p["enabled"] and location().exists():
        with LOCK,closing(connect()) as c:
            rows=_settle(c.execute("SELECT * FROM samples WHERE t>=? AND t<? ORDER BY t",(since,until)).fetchall(),p["idle"])
        for t,secs,app,kind,jobs,waiting in rows:
            if app.casefold() in _SELF_APPS:
                continue
            kind=classify(app,p["custom"]) if kind!="离开" else kind
            end=min(t+secs,int(now))
            while t<end: # 跨过整点的拆开记
                at=time.localtime(t)
                stop=min(end,t+3600-at.tm_min*60-at.tm_sec)
                key=time.strftime("%Y-%m-%d",at)
                day=out.setdefault(key,dict(day=key,t=int(time.mktime(at[:3]+(0,0,0,0,0,-1))),hours=[Counter() for _ in range(24)],apps=Counter(),by=Counter(),peak=0))
                day["hours"][at.tm_hour][kind]+=stop-t
                day["by"][kind]+=stop-t
                day["peak"]=max(day["peak"],jobs)
                if kind!="离开":
                    day["apps"][app]+=stop-t
                t=stop
    for day in out.values():
        day["apps"]=[(a,n,classify(a,p["custom"])) for a,n in day["apps"].most_common(12)]
    return dict(days=sorted(out.values(),key=lambda x:x["day"]),retention=p["retention"],enabled=p["enabled"])


def metrics(days=1,now=None,period="day",compact=False):
    p=prefs()
    if compact and not p["enabled"]:
        return dict(enabled=False)
    days=min(90,max(1,int(days)))
    now=now or time.time()
    since,until,count=interval(period,days,now)
    width=(until-since)/count
    bars=[dict(t=round(since+width*i),end=round(since+width*(i+1)),by=Counter(),mix=Counter(),apps=Counter(),peak=0,waiting=0,switches=0,working=0,review=0,breaks=0) for i in range(count)]
    total=Counter()
    mix=Counter()
    programs=Counter()
    app_focus=Counter()
    hours=[Counter() for _ in range(24)]
    switches,peak,rechecks,away,good,longest=0,0,0,0,0,0
    segments=[]
    contexts={}
    flow=focus_context.Flow()
    last=None
    active=single=longest_single=0
    with LOCK:
        heartbeat=_heartbeat
        error=PROBE_STATUS
        if location().exists():
            with closing(connect()) as c:
                segments=c.execute("SELECT * FROM samples WHERE t>=? AND t<? ORDER BY t",
                                   (since-FOCUS_SECONDS-25,min(now,until+max(FOCUS_SECONDS,p["idle"])))).fetchall()
                if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='contexts'").fetchone():
                    contexts={t:(project,sid) for t,project,sid in c.execute(
                        "SELECT t,project,sid FROM contexts WHERE t>=? AND t<?",(since-FOCUS_SECONDS-25,min(now,until)))}
        if _last and _seen_at is not None and _last[0]<_seen_at and _last[0]<min(now,until+FOCUS_SECONDS) and _seen_at>since-FOCUS_SECONDS:
            segments.append((_last[0],_seen_at-_last[0],*_last[1:]))
            contexts[_last[0]]=_keys
    segments=_settle(segments,p["idle"])
    # Older probes sometimes returned the HUD itself for the entire session.
    # Keep those rows on disk under the user's retention policy, out of all statistics.
    observed=[]
    ignored=0
    latest=None
    for t,duration,app,kind,jobs,waiting in segments:
        if t>=int(now):
            continue
        seconds=min(duration,int(now)-t)
        if app.casefold() in _SELF_APPS:
            ignored+=max(0,min(t+seconds,until)-max(t,since))
            continue
        if t<until and t+seconds>since:
            latest=dict(app=app,t=min(t+seconds,until))
        observed.append((t,seconds,app,kind,jobs,waiting))
    live=p["enabled"] and not p["paused"]
    stale=live and ((time.monotonic()-_started if heartbeat is None else now-heartbeat)>STALE_SECONDS)
    status=error if live else ""
    if not status and stale:
        status="前台采样已中断，当前占比不可用"
    unavailable=bool(status) and since<=now<until+1
    for t,secs,app,kind,jobs,waiting,focused in _stretches(observed,p["custom"]):
        keys=contexts.get(t,focus_context.NONE)
        end=min(t+secs,int(now),until)
        t=max(t,since)
        secs=end-t
        if secs<=0:
            continue
        color="专注" if focused else kind
        mix[color]+=secs
        total[kind]+=secs
        programs[app]+=secs
        if focused:
            app_focus[app]+=secs
        hours[time.localtime(t).tm_hour][kind]+=secs
        peak=max(peak,jobs)
        index=min(count-1,int((t-since)/width))
        for bar in bars[index:index+2]:
            n=min(end,bar["end"])-max(t,bar["t"])
            if n>0:
                bar["by"][kind]+=n
                bar["mix"][color]+=n
                if kind!="离开":
                    bar["apps"][app]+=n
                bar["peak"]=max(jobs,bar["peak"])
                bar["waiting"]=max(waiting,bar["waiting"])
        linked=last and t<=last[0]+1 and last[2]!="离开" and kind!="离开"
        flow.push(app,kind,secs,linked,keys,bars[index])
        if linked and app!=last[1]:
            switches+=1
            bars[index]["switches"]+=1
            if kind=="AI" and (jobs or waiting):
                rechecks+=1
                bars[index]["working" if jobs else "review"]+=1
        if jobs and kind in ("视频娱乐","沟通"):
            away+=secs
        if kind in ("创作","AI"):
            active=active+secs if linked else secs
            # 和绿色时段使用同一边界。跨应用最长工作时长另算，不能拿来解释专注门槛。
            single=single+secs if linked and t==last[0] and app==last[1] and kind==last[2] else secs
            longest_single=max(longest_single,single)
            good+=secs
            longest=max(longest,active)
        else:
            active=single=0
        last=end,app,kind
    secs=sum(total.values())-total["离开"]
    # 近一小时按整段算：离开、锁屏和没记录的时间都在分母里。其他时段含睡觉或还没过完，占比只跟在电脑前的时间比
    span=until-since if period=="hour" else secs
    gone=total["离开"]
    control=focus_context.control(since,min(now,until)) if p["enabled"] else {"available":False}
    control.update(observed_projects=len(flow.projects),unassigned=flow.unknown)
    fragmentation=flow.summary(switches)
    if compact:
        # 只在悬停时请求。不在状态推送中暴露应用、域名或设置。
        return dict(enabled=True,paused=p["paused"],total=secs,span=span,away=gone,focused=mix["专注"],
                    bins=[b["mix"] for b in bars],threshold=FOCUS_SECONDS,unavailable=unavailable,
                    work=good,work_bins=[b["by"] for b in bars],breaks=fragmentation["total"],
                    waiting=control.get("waiting") if control["available"] else None)
    hints=[]
    if ignored:
        hints.append("已跳过此前误记为 Bus 的时间")
    if away>180:
        hints.append(f"工单运行时，沟通和娱乐共 {round(away/60)} 分钟。")
    if control["available"] and control["waiting"]>=3:
        hints.append(f'本期有 {control["waiting"]} 单待验收，先看一组结果。')
    if flow.changes>=3:
        hints.append(f'已经换了 {flow.changes} 次项目，先交付其中一项。')
    if secs>600 and flow.interruptions*3600/secs>12:
        hints.append("工作被多次打断，可以集中处理消息。")
    ranked=programs.most_common(30)
    for bar in bars: # 指到表盘哪一格，就列那一格里占得最多的应用
        bar["apps"]=bar["apps"].most_common(4)
    named={name for name,_ in ranked}|{name for bar in bars for name,_ in bar["apps"]}
    usage={name:dict(category=classify(name,p["custom"]),focused=app_focus[name]) for name in named if name!="离开"}
    return dict(prefs=p,days=days,bars=bars,period=period,total=secs,by=total,mix=mix,focused=mix["专注"],threshold=FOCUS_SECONDS,apps=ranked,usage=usage,hours=hours,
        effective=dict(seconds=good,total=secs,span=span,away=gone,longest=flow.longest),fragmentation=fragmentation,control=control,
        switches=switches,peak=peak,rechecks=rechecks,overlap=away,work=good,longest=longest,longest_single=longest_single,
        hints=hints,latest=latest,ignored=ignored,unavailable=unavailable,
        status=status or (DOMAIN_STATUS if p["domains"] else ""))


def review_guard(project,batch):
    """只在手动设置了验收上限后限制新工作。人工纠偏、续跑不计为新任务。"""
    import desk
    limit=prefs()["backlog"]
    if not limit or not desk.file().exists():
        return
    with desk.db() as c:
        n=c.execute("""SELECT count(*) FROM work w JOIN groups g ON w.g=g.g WHERE g.project=? AND g.batch=?
                       AND w.state='replied' AND w.review IS NULL AND NOT EXISTS(SELECT 1 FROM follows WHERE parent=w.id AND child IS NOT NULL)""",(project,batch or "")).fetchone()[0]
        if n>=limit:
            raise ValueError(f"本批已有 {n} 单待验收。请先验收，或在专注设置调整上限。")
