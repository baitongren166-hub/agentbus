"""AgentBus local activity sensors. An open client alone never implies a running task."""
import ctypes
import glob
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import desktop_clients

AGENTS = ("codex","opencode","zcode","gemini","dsh","codebuddy","doubao","qwen","kimi","cursor")
APPS = {"codex":"codex","chatgpt":"codex","opencode":"opencode","zcode":"zcode",
        "antigravity":"gemini","deepseek harness":"dsh","workbuddy":"codebuddy",
        "codebuddy cn":"codebuddy","doubao":"doubao","doubao 2":"doubao","doubaowork":"doubao",
        "kimi":"kimi","cursor":"cursor","qwen":"qwen","qwen code":"qwen"}
BUNDLES = {"com.openai.codex":"codex","dev.zcode.app":"zcode","ai.opencode.desktop":"opencode",
           "com.google.antigravity":"gemini","com.tencent.workbuddy.mac":"codebuddy",
           "com.tencent.codebuddycn":"codebuddy","com.bot.pc.doubao":"doubao","com.work.pc.doubao":"doubao",
           "com.moonshot.kimichat":"kimi","com.todesktop.230313mzl4w4u92":"cursor","com.deepseek.dsh":"dsh"}
CLI = {**{k:k for k in AGENTS if k!="cursor"},"agy":"gemini","zcode-cli":"zcode",
       "opencode-cli":"opencode","cursor-agent":"cursor","doubao-cli":"doubao"}
OC = ".local/share/opencode/opencode.db"
ZC = ".zcode/cli/db/db.sqlite"
DESKTOP = "desktop"
TERMINAL = "cli"
UNKNOWN = "unknown"
LABEL = {DESKTOP:"桌面端", TERMINAL:"CLI", UNKNOWN:"来源未确认", "api":"API", "bus":"派活"}
_lock = threading.RLock()
_front = (-10,None)
_proc = (-10,[])
_last = {}
_gates = {}


@lru_cache(maxsize=1)
def native():
    if sys.platform != "darwin":
        return None
    try:
        fun = ctypes.CDLL(str(Path(__file__).with_name("libabprobe.dylib"))).ab_processes
        fun.argtypes = (ctypes.c_void_p, ctypes.c_size_t)
        fun.restype = ctypes.c_int
        return fun
    except (AttributeError, OSError):
        return None


def process_rows():
    global _proc
    now = time.monotonic()
    if now - _proc[0] < .4:
        return _proc[1]
    rows = []
    if sys.platform == "darwin":
        fn = native()
        if fn:
            buf = ctypes.create_string_buffer(1 << 20)
            n = fn(buf,len(buf))
            if n > 0:
                rows = json.loads(buf.raw[:n])
        if not rows and now - _proc[0] > 1:
            raw = subprocess.check_output(["/bin/ps","-U",str(os.getuid()),"-o",
                "pid=,ppid=,pgid=,tpgid=,tty=,comm="],stderr=subprocess.DEVNULL,timeout=.35)
            for row in raw.decode("utf8","replace").splitlines():
                fields = row.split(None,5)
                if len(fields)==6:
                    pid,ppid,pgid,fg,tty,path=fields
                    rows.append((int(pid),int(ppid),tty not in ("??","?") and pgid==fg,
                                 os.path.basename(path).lower(),path))
        elif not rows:
            return _proc[1]
    _proc = now,rows
    return rows


def _app_fields(fields):
    attrs = {}
    for line in fields.splitlines():
        key,sep,value = line.partition("=")
        if sep:
            attrs[key.strip().strip('"')] = value.strip().strip('"')
    return attrs


def identify_front(fields):
    attrs=_app_fields(fields)
    bundle=attrs.get("CFBundleIdentifier","")
    if bundle in BUNDLES:
        return BUNDLES[bundle]
    name=attrs.get("LSDisplayName","")
    pid=attrs.get("pid","")
    if not pid.isdigit() or not bundle or bundle.startswith("com.apple."):
        return None
    import config
    prefs=config.load_json(config.HOME/"focus-settings.json",{})
    custom=prefs.get("custom",{}) if isinstance(prefs,dict) else {}
    tagged=isinstance(custom,dict) and custom.get(name.casefold())=="AI"
    return desktop_clients.observe(name,bundle,attrs.get("LSBundlePath",""),int(pid),tagged=tagged)


_front_info=(-10,"","")


def front():
    global _front,_front_info
    if sys.platform != "darwin":
        return None
    now = time.monotonic()
    if now - _front[0] < .6:
        return _front[1]
    value = None
    try:
        def ls(*args):
            return subprocess.check_output(["/usr/bin/lsappinfo",*args],timeout=.15,
                                           stderr=subprocess.DEVNULL,text=True).strip()
        # 每次都起两个子进程太费：先在进程里问一句前台是谁，还是同一个应用就沿用刚才的详情（最多 10 秒）
        try:
            import attention
            bundle=attention.front()[1]
        except (OSError,AttributeError,ValueError,TypeError):
            bundle=""
        if bundle in BUNDLES:
            value=BUNDLES[bundle]
        elif bundle.startswith("com.apple."):
            value=None
        elif bundle and bundle==_front_info[1] and now-_front_info[0]<10:
            value=identify_front(_front_info[2])
        else:
            app = ls("front")
            if app.startswith("ASN:"):
                fields=ls("info","-only","bundleid","-only","name","-only","bundlepath","-only","pid",app)
                value=identify_front(fields)
                if _app_fields(fields).get("CFBundleIdentifier")==bundle:_front_info=now,bundle,fields
    except (OSError,subprocess.SubprocessError):
        pass
    _front=now,value
    return value


@lru_cache(maxsize=64)
def _node_title(pid, tick):
    # Node can change the displayed process name after exec. Query only
    # the executable name of an existing owner from session_runtime_presence.
    try:
        name = subprocess.check_output(["/bin/ps", "-p", str(pid), "-o", "comm="],
                       stderr=subprocess.DEVNULL, timeout=.15, text=True).strip()
        return os.path.basename(name).lower() in ("zcode-cli", "zcode")
    except (OSError, subprocess.SubprocessError):
        return False


def classify(rows, workers=(), runtime_pids=()):
    parents={pid:ppid for pid,ppid,*_ in rows}
    desktop,cli,owners,commands=set(),set(),{},set()
    def ancestors(pid):
        for _ in range(12):
            if not pid or pid==1: break
            yield pid
            pid=parents.get(pid)
    for pid,ppid,tty,name,path,*mode in rows:
        if not name: continue
        app=re.search(r"/([^/]+)\.app/Contents/MacOS/[^/]+$",path,re.I)
        if app and app[1].lower() in APPS and not tty:
            k=APPS[app[1].lower()]
            desktop.add(k)
            owners[pid]=(k,DESKTOP)
    for pid,ppid,tty,name,path,*mode in rows:
        if pid in owners: continue
        if pid in runtime_pids and not tty and any(owners.get(i) == ("zcode", DESKTOP) for i in ancestors(pid)):
            owners[pid] = ("zcode", DESKTOP)
            continue
        if not name: continue
        if name == "node" and pid in runtime_pids and _node_title(pid, int(time.monotonic() // 15)):
            name = "zcode-cli"
        k=CLI.get(name.lower())
        if not k and name=="agent" and "/cursor" in path.lower(): k="cursor"
        if not k: continue
        chain=list(ancestors(pid))
        if any(parent in workers for parent in chain): continue
        if not tty and any(owners.get(parent) == (k, DESKTOP) for parent in chain):
            owners[pid] = (k, DESKTOP)
        elif tty:
            cli.add(k)
            if mode and mode[0]: commands.add(k)
            owners[pid]=(k,TERMINAL)
        elif name=="zcode-cli":
            owners[pid]=(k,TERMINAL)
    return desktop,cli,owners,commands


def file_key(f):
    try:
        s=f.stat()
        return (s.st_ino,s.st_size,s.st_mtime_ns)
    except OSError:
        return (0,0,0)


def connect(f,shm=""):
    # A live WAL must never be ignored. No changes to journal mode or app databases.
    try:
        c=sqlite3.connect(f.as_uri()+"?mode=ro"+shm,uri=True,timeout=.035)
        c.execute("pragma query_only=1")
        return c
    except sqlite3.OperationalError:
        if Path(str(f)+"-wal").exists(): raise
        return sqlite3.connect(f.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=.035)


def fresh(t,seconds):
    return isinstance(t,(int,float)) and -3 <= time.time()-t/1000 < seconds


def oc_turns(db,owners):
    # OpenCode v2 keeps the live flag separately from the incremental parts.
    cols={x[1] for x in db.execute("pragma table_info(session_v2)")}
    if not {"time_busy","time_idle"}.issubset(cols):
        return None
    filters="".join(" AND "+c+" IS NULL" for c in ("time_archived","time_suspended") if c in cols)
    rows=db.execute("""select time_busy,time_updated from session_v2
        where time_busy is not null and time_busy>coalesce(time_idle,0)"""+filters)
    return {UNKNOWN} if any(fresh(max(busy,updated or 0),6*3600) for busy,updated in rows) else set()


def zc_turns(db,owners):
    # The owner row alone survives some exits. Check the PID and last assistant message.
    cols={r[1] for r in db.execute("pragma table_info(session)")}
    if "last_outcome" not in cols: return None
    has_pid=db.execute("select 1 from sqlite_master where type='table' and name='session_runtime_presence'").fetchone()
    join="left join session_runtime_presence r on r.session_id=s.id" if has_pid else ""
    pid="r.process_id" if has_pid else "null"
    filters="".join(" AND s."+c+" IS NULL" for c in ("time_archived","time_deleted","parent_id") if c in cols)
    sql=f"""select {pid},s.time_updated,m.time_updated,json_extract(m.data,'$.role'),
        json_extract(m.data,'$.time.completed'),json_extract(m.data,'$.finish'),json_type(m.data,'$.error')
        from session s {join} join message m on m.rowid=(
            select rowid from message where session_id=s.id order by sequence desc,time_created desc,id desc limit 1)
        where s.last_outcome is null and s.time_updated>? and json_valid(m.data) {filters}"""
    active=set()
    for pid,ts,mt,role,done,finish,err in db.execute(sql,((time.time()-21600)*1000,)):
        if err not in (None,"null") or (finish and finish not in ("tool-calls","tool_calls")):continue
        if role not in ("user","assistant") or (done and not finish):continue
        if pid:
            try:
                pid = int(pid)
                if pid <= 0:continue
                os.kill(int(pid),0)
            except (ProcessLookupError,ValueError,OverflowError):continue
            except PermissionError:
                if pid not in owners and not fresh(mt,120):continue
        if not fresh(mt,21600 if pid else (120 if role=="user" else 600)):continue
        source=owners.get(pid)
        active.add(source[1] if source and source[0]=="zcode" else UNKNOWN)
    return active


def cursor_turns(db,owners):
    rows=db.execute("""select json_extract(value,'$.status'),json_array_length(value,'$.generatingBubbleIds'),
        coalesce(json_extract(value,'$.lastUpdatedAt'),json_extract(value,'$.createdAt'))
        from cursorDiskKV where key >= 'composerData:' and key < 'composerData;' and json_valid(value)""")
    return {DESKTOP for status,n,t in rows if fresh(t,3600) and (status in ('generating','running','streaming') or
            (n and status not in ('completed','aborted','cancelled','error')))}


LIST_EVERY=3   # 整棵目录最多隔这么久重扫一遍
LIST_HOT=7200  # 这么久内写过的文件每次都看最新时间
_lists={}


def _stamp(path):
    try:return os.stat(path).st_mtime_ns
    except OSError:return 0


def listed(pattern):
    """符合通配的文件，[(修改时间,路径)]，新的在前。会话记录有几百份，会动的只有最近几份：
    平时只看最近写过的，目录里多了文件或满 3 秒才整棵重扫（冷了的旧对话重新开口，最迟 3 秒看到）。"""
    now=time.monotonic()
    old=_lists.get(pattern)
    if old and now-old[0]<LIST_EVERY and all(_stamp(d)==t for d,t in old[1]):
        rows=[]
        for t,f in old[2]:
            try:rows.append((os.stat(f).st_mtime,f))
            except OSError:pass
        rest=old[3]
    else:
        base=os.path.dirname(re.split(r"[*?\[]",pattern,1)[0]+"x")
        marks={base:_stamp(base)}
        rows=[]
        for f in glob.iglob(pattern):
            try:rows.append((os.stat(f).st_mtime,f))
            except OSError:pass
        rows.sort(reverse=True)
        for _,f in rows[:3]:  # 新文件、新的一天都会改动这几层目录
            d=os.path.dirname(f)
            while len(d)>len(base) and d not in marks:
                marks[d]=_stamp(d)
                d=os.path.dirname(d)
        edge=time.time()-LIST_HOT
        n=max(6,sum(t>=edge for t,_ in rows))
        rows,rest=rows[:n],rows[n:]
        _lists[pattern]=(now,tuple(marks.items()),rows,rest)
    return sorted(rows,reverse=True)+rest


def pulse():
    """最近写过的会话文件和它们目录的版本：有人开口、出现新对话，这里就会变。"""
    out=[]
    for pattern,(_,marks,rows,_rest) in list(_lists.items()):
        out.extend(_stamp(d) for d,_ in marks)
        out.extend(_stamp(f) for _,f in rows[:6])
    return tuple(out)


def recent_paths(root,pattern,age=3600,limit=16):
    cutoff=time.time()-age
    out=[]
    for t,f in listed(os.path.join(glob.escape(str(root)),pattern)):
        if t<cutoff or len(out)>=limit:break
        out.append(Path(f))
    return out


def tail(f,n=131072):
    with f.open("rb") as src:
        if os.fstat(src.fileno()).st_size > n:
            src.seek(-n,2)
            src.readline(n)
        return src.read(n)


@lru_cache(maxsize=96)
def event_state(kind,f,key):
    if kind=="dsh":
        from zstandard import backend_c as zstandard
        # Scan incrementally, retaining only the most recent turn markers.
        active=None
        with f.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw,read_across_frames=True) as stream:
            rest=b""
            for _ in range(512):
                chunk=stream.read(131072)
                if not chunk:break
                body,_,rest=(rest+chunk).rpartition(b"\n")
                rest=rest[-131072:]
                if re.search(rb'"delegationDepth"\s*:\s*[1-9]',body[:512]):return None
                for m in re.finditer(rb'(?m)^\s*\{\s*"type"\s*:\s*"(turn/start|turn/end|turn/abort|session/end)"',body):
                    active=m[1]==b"turn/start"
            else:return None
            if rest:
                try:
                    kind=json.loads(rest).get("type")
                    if kind in ("turn/start","turn/end","turn/abort","session/end"):
                        active=kind=="turn/start"
                except (ValueError,AttributeError):pass
        return active
    if kind=="kimi":
        if key[1]>8*1024*1024:return None
        obj=json.loads(f.read_bytes())
        return any((s.get("status") if isinstance(s,dict) else s) in ("running","generating","processing","streaming","busy")
                   for s in obj.values())
    if kind=="qwen":
        if key[1]>8*1024*1024:return None
        messages=json.loads(f.read_bytes()).get("messages",[])
        if not messages:return None
        last=messages[-1]
        return last.get("type")=="user" or any(t.get('status') in ('executing','scheduled') for t in last.get("toolCalls",[]))
    for line in reversed(tail(f,320000).splitlines()):
        try:d=json.loads(line)
        except (ValueError,UnicodeError):continue
        if not isinstance(d,dict):continue
        k=d.get("type")
        if kind=="codebuddy":
            if k=="message" and d.get("role")=="assistant":return d.get("status") in ("running","streaming","pending")
            if k=="message" and d.get("role")=="user":return True
            if k in ("reasoning","function_call","function_call_result"):return d.get("status") not in ("incomplete","cancelled","error")
        elif kind=="kimi-cli":
            if k in ("TurnBegin","TurnStart","StepBegin","ToolCall"):return True
            if k in ("TurnEnd","TurnInterrupted","TurnCancelled","TurnError"):return False
    return None


AG_TASK=re.compile(r"background task with task id: ([^\s\"]+)")
AG_SUB=re.compile(r'(?:"conversationId"\s*:|Message sent to)\s*"([0-9a-f-]{36})"')
AG_BACK=re.compile(r"(?:sender|subagent)=([^\s\]]+)")
AG_WAIT=1800  # 等后台任务或子助手：反重力自己等满 30 分钟也会来催一次
AG_RETRY=330  # 报错后会自动重试，历史记录里最久隔 310 秒
AG_STEP=600   # 一步工具或一次思考


@lru_cache(maxsize=96)
def gemini_until(f,key):
    """反重力的一个对话按现有记录算“在跑”到什么时候（时间戳）。0 是停了，None 是子对话或认不出。
    它把命令放到后台后会先回一句话，等结果回来再接着干：最后一步是回复不等于停了，还要看有没有没回来的任务。"""
    with f.open("rb") as raw:
        first=json.loads(raw.readline(512000))
    if first.get("type")!="USER_INPUT" or first.get("source")!="USER_EXPLICIT":return None
    waiting,last={},None
    for line in tail(f,1500000).splitlines():
        try:d=json.loads(line)
        except (ValueError,UnicodeError):continue
        if not isinstance(d,dict):continue
        k,text=d.get("type"),d.get("content")
        text=text if isinstance(text,str) else ""
        if k=="USER_INPUT":waiting={t:(at,False) for t,(at,_) in waiting.items()}
        elif k=="GENERIC":
            m=AG_TASK.search(text) or ("ubagent" in text or "Message sent to" in text) and AG_SUB.search(text)
            if m:waiting[m[1]]=(_iso(d.get("created_at")),True)
        elif k=="SYSTEM_MESSAGE":
            if "still running after" not in text:
                for m in AG_BACK.finditer(text[:2000]):waiting.pop(m[1],None)
            if "sender=system" in text and "PRIORITY_LOW" in text:continue  # 只是附注，不会把它叫醒
        elif k not in ("PLANNER_RESPONSE","ERROR_MESSAGE") and d.get("status")!="RUNNING":continue
        last=d
    if last is None:return None
    k,status,at=last.get("type"),last.get("status"),key[2]/1e9
    if status in ("CANCELED","CANCELLED"):return 0
    # 这一轮放出去的任务一直等；更早那几轮留下的可能是常驻服务，或者应用重开后早没了，只认半小时内的
    ends=[at+AG_WAIT if mine else began+AG_WAIT for began,mine in waiting.values()]
    if k=="ERROR_MESSAGE" or k=="PLANNER_RESPONSE" and status=="ERROR":ends.append(at+AG_RETRY)
    elif k!="PLANNER_RESPONSE" or last.get("tool_calls") or status=="RUNNING":ends.append(at+AG_STEP)
    return max(ends,default=0)


def _iso(text):
    try:return datetime.fromisoformat(text.replace("Z","+00:00")).timestamp()
    except (AttributeError,ValueError):return 0


def files_active(home,kind,pattern,age=900):
    seen=False
    for f in recent_paths(home,pattern,age):
        try:
            if kind=="gemini":
                until=gemini_until(f,file_key(f))
                result=None if until is None else until>time.time()
            else:result=event_state(kind,f,file_key(f))
        except (OSError,ValueError,TypeError,ImportError,AttributeError):continue
        if result:return True
        seen |= result is False
    return False if seen else None


_same={}


def unchanged(key,version,read,keep=2):
    """来源没变过就用上次读的结果；最多用 keep 秒，进程退出、超时这类跟文件无关的变化照样看得到。"""
    old=_same.get(key)
    now=time.monotonic()
    if old and old[1]==version and now-old[0]<keep:return old[2]
    value=read()
    _same[key]=(now,version,value)
    return value


def _read_turns(f,reader,owners):
    with closing(connect(f)) as c:return reader(c,owners)


def detect(home,desktop,cli,owners):
    active={}
    for aid,path,reader in (("opencode",OC,oc_turns),("zcode",ZC,zc_turns),
        ("cursor","Library/Application Support/Cursor/User/globalStorage/state.vscdb",cursor_turns)):
        f=home/path
        if not f.is_file():continue
        key=(str(f),aid)
        version=(file_key(f),file_key(Path(str(f)+"-wal")),tuple(sorted(owners.items())))
        try:
            sources=unchanged(key,version,lambda:_read_turns(f,reader,owners))
            if sources is None:continue
            _last[key]=(time.monotonic(),sources)
        except (OSError,sqlite3.Error,ValueError,TypeError):
            if key not in _last:continue
            when,sources=_last[key]
            if time.monotonic()-when>2:continue
        active[aid]=set(sources)
    for aid,kind,source,pattern,age in (
        ("gemini","gemini",DESKTOP,".gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl",AG_WAIT),
        ("gemini","gemini",TERMINAL,".gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl",AG_WAIT),
        ("codebuddy","codebuddy",DESKTOP,".workbuddy/projects/*/*.jsonl",1800),
        ("codebuddy","codebuddy",TERMINAL,".codebuddy/projects/*/*.jsonl",1800),
        ("dsh","dsh",UNKNOWN,".dsh/sessions/*/*/session.v4.jsonl.zstd",1800),
        ("kimi","kimi",DESKTOP,"Library/Application Support/kimi-desktop/kimi-agent/conversation-statuses.json",1800),
        ("kimi","kimi-cli",TERMINAL,".kimi/sessions/*/*/wire.jsonl",1800),
        ("qwen","qwen",TERMINAL,".qwen/tmp/*/chats/session-*.json",900)):
        # 应用或命令行已经退了，就不会再有任务回来叫醒它
        if kind=="gemini" and aid not in (desktop if source==DESKTOP else cli):age=AG_STEP
        try:
            value=files_active(home,kind,pattern,age)
            if value is not None:
                found=active.setdefault(aid,set())
                if value:found.add(source)
        except Exception:continue  # an unsupported or truncated client file cannot stall the other clients
    return active


def zcode_pids(home):
    path = home / ZC
    if not path.is_file():
        return set()
    try:
        with closing(connect(path)) as db:
            return {int(row[0]) for row in db.execute("""
                SELECT DISTINCT r.process_id FROM session_runtime_presence r
                JOIN session s ON s.id=r.session_id
                WHERE r.process_id>0 AND s.last_outcome IS NULL AND s.time_updated>?
                ORDER BY s.time_updated DESC LIMIT 16""", ((time.time()-21600)*1000,))}
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return set()


def _running_bundle(bundle):
    """只查 Launch Services 里已运行的登记应用。查询不会启动应用。"""
    try:
        return subprocess.check_output(["/usr/bin/lsappinfo","info","-only","bundleid","-only","name",
                                       "-only","bundlepath","-only","pid",bundle],
                                      stderr=subprocess.DEVNULL,text=True,timeout=.12)
    except (OSError,subprocess.SubprocessError,UnicodeError):
        return ""


_restored=set()


def _restore_client(pids,live):
    # 服务重载时，macOS 前台回调不会重放此前打开的应用。每次快照最多补查一个。
    if sys.platform!="darwin" or not pids:
        return
    for key,item in desktop_clients.registry().items():
        bid=item.get("bundle")
        if not isinstance(bid,str) or key in live or (key,bid) in _restored:
            continue
        if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,189}",bid)
                or bid.startswith("com.apple.") or desktop_clients._IGNORE.search(bid)):
            continue
        _restored.add((key,bid))
        fields=_running_bundle(bid)
        attrs=_app_fields(fields)
        if attrs.get("CFBundleIdentifier")==bid and attrs.get("pid","").isdigit() and int(attrs["pid"]) in pids:
            if identify_front(fields)==key:
                live.add(key)
        break


def _read_shared(f,reader,now):
    # readonly_shm：默认会以可写方式打开共享内存文件，系统会当成要改别人的数据，弹框来问
    with closing(connect(f,"&readonly_shm=1")) as c:return reader(c,now)


def _perplexity_work(db,now):
    # 只取状态和时间。列表刷新、历史任务和其他成员的更新都不能点亮头像。
    rows=db.execute("""
        SELECT CASE WHEN json_valid(payload) THEN json_extract(payload,'$.status') END,
               CASE WHEN json_valid(payload) THEN json_extract(payload,'$.liveUpdatedAt') END,
               CAST(strftime('%s',updatedAt) AS INTEGER)
        FROM entity_thread WHERE isOwnedByViewer=1 AND isArchived=0
        ORDER BY lastQueryDatetime DESC LIMIT 64""")
    for status,live,updated in rows:
        stamp=live if live is not None else updated
        if status in ("PENDING","RUNNING","STREAMING","IN_PROGRESS") and type(stamp) in (float,int) and -5<=now-stamp<300:
            return True
    return False


def _allowed(base):
    """macOS 可能弹框问能不能看这个应用的数据，用户点之前，打开文件会一直卡住；卡在 sqlite 里面会拖住所有数据库。
    所以先在旁边的线程里只读地打开一次，成了才往下走；没点或点了不允许，就当没看到。"""
    gate=_gates.get(str(base))
    if gate is None:
        gate=_gates[str(base)]=threading.Event()
        def probe():
            try:
                for f in base.glob("identity-*/db.sqlite*"):
                    try:
                        os.close(os.open(f,os.O_RDONLY))
                    except FileNotFoundError:
                        pass
                gate.set()
            except OSError:
                pass
        threading.Thread(target=probe,daemon=True).start()
        gate.wait(.2)
    return gate.is_set()


def _perplexity_active(home):
    base=home/"Library/Group Containers/group.ai.perplexity.app/Database/Identities"
    try:
        if not _allowed(base):
            return False
        for file in base.glob("identity-*/db.sqlite"):
            if file.is_symlink() or file.parent.is_symlink() or not file.is_file():
                continue
            try:
                version=(file_key(file),file_key(Path(str(file)+"-wal")))
                if unchanged(str(file),version,lambda:_read_shared(file,_perplexity_work,time.time())):
                    return True
            except (OSError,sqlite3.Error,ValueError):
                continue
    except OSError:
        pass
    return False



def snapshot(workers=()):
    with _lock:
        rows=[]
        try:
            rows=process_rows()
            desktop,cli,owners,commands=classify(rows,workers,zcode_pids(Path.home()))
        except (OSError,subprocess.SubprocessError,ValueError):
            desktop,cli,owners,commands=set(),set(),{},set()
        foreground=front()
        pids={row[0] for row in rows}
        desktop.update(desktop_clients.live(pids,foreground))
        _restore_client(pids,desktop)
        cli.update(desktop_clients.terminals(rows,set(workers)))
        if foreground:desktop.add(foreground)
        active=detect(Path.home(),desktop,cli,owners)
        if ("perplexity" in desktop
                and desktop_clients.registry().get("perplexity",{}).get("bundle") in ("ai.perplexity.mac","ai.perplexity.macv3")
                and _perplexity_active(Path.home())):
            active["perplexity"]={DESKTOP}
        for aid in commands:
            active.setdefault(aid,set()).add(TERMINAL)
        return active,desktop,cli,foreground


def describe(aid, data, job, direct_sources=()):
    active,desktop,cli,frontmost=data
    sources=set(direct_sources)
    if job:
        sources.add("api" if job.get("backend")=="api" else "cli" if job.get("backend")=="cli" else "bus")
    opened=({DESKTOP} if aid in desktop else set()) | ({TERMINAL} if aid in cli else set())
    source=" + ".join(LABEL[x] for x in sorted(sources))
    if sources == {UNKNOWN} and opened:
        # A shared database says who is working, not which window started it.
        if len(opened)==1:
            source=LABEL[next(iter(opened))]+("在前台" if aid==frontmost else "已开")+" · 来源未确认"
        else:
            source="双端已开 · 来源未确认"
    if job and "bus" not in sources:source="派活 · "+source
    if sources and opened - sources and sources != {UNKNOWN}:
        source += " · " + " + ".join(LABEL[x] for x in sorted(opened - sources)) + "已开"
    opened_label=" + ".join(LABEL[x] for x in sorted(opened))
    label=source or (opened_label+(" · 前台" if aid==frontmost else " · 已打开") if opened else "")
    return {"active_via":sorted(sources),"open_via":sorted(opened),"foreground":aid==frontmost,"client_label":label}
