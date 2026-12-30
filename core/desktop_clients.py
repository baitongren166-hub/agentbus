"""登记助手身份与使用信号。只有确认接入或真实派活才能成为当次统筹，登记本身不授予接单能力。"""
import hashlib
import os
import plistlib
import re
import threading
import time
from functools import lru_cache
from pathlib import Path

# 外部桌面端没有执行器。与内置队员同名时以原有配置为准。
_BUNDLES = {
    "ai.perplexity.macv3": ("perplexity", "Perplexity"),
    "ai.perplexity.mac": ("perplexity", "Perplexity"),
    "com.openai.chat": ("chatgpt-classic", "ChatGPT Classic"),
}
_NAMES = {
    "perplexity": "perplexity", "perplexity desktop": "perplexity",
    "chatgpt classic": "chatgpt-classic", "chatbox": "chatbox", "cherry studio": "cherry-studio",
    "lm studio": "lm-studio", "ollama": "ollama", "copilot": "copilot",
    "microsoft copilot": "copilot", "grok": "grok", "devin": "devin", "manus": "manus",
    "windsurf": "windsurf", "trae": "trae", "trae cn": "trae-cn", "kiro": "kiro",
    "deepseek": "deepseek-desktop", "poe": "poe", "jan": "jan-desktop",
    "元宝": "yuanbao", "腾讯元宝": "yuanbao", "千问": "tongyi", "智谱清言": "chatglm",
}
_CUE = re.compile(r"(?:^|[\s._-])(?:ai|copilot|chatbot|aichat|llm|agents?)(?:$|[\s._-])|智能助手|智能体|AI助手|AI对话", re.I)
_IGNORE = re.compile(r"claude|anthropic|agentbus|(?:^|[\s._-])(?:helper|service|updater|launcher|renderer)(?:$|[\s._-])",re.I)
_seen = {}
_live_icons=set()
_lock = threading.RLock()
_MAX_ICON = 12 * 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"


_ALIAS = re.compile(r"(?:[\w .+()\u00b7-]{1,80}|@[\w.-]{1,35}/[\w.-]{1,40})")
_NON_CLIENTS = {"user","none","unknown","terminal","iterm2","alacritty","python","python3","node",
                "npx","electron","mcp","client","mcp-client","agent","agentbus","mcp-inspector",
                "mcp client","desktop","mcp-server","ssh agent","mail agent","desktop agent","system agent","ssh-agent","gpg-agent","login","macos","shell"}
_BUILTINS={"codex","gemini","opencode","zcode","dsh","qwen","doubao","kimi","cursor","codebuddy"}
_SIGNAL = re.compile(r"\bmcp\b|model context protocol|\bllm\b|\bai (?:assistant|agent|chat|companion)\b|"
                     r"智能助手|智能体|大语言模型|ai 助手|大模型对话|AI对话",re.I)


def registry_path():
    import config
    return config.HOME / "desktop-clients.json"


@lru_cache(maxsize=4)
def _load(path,version):
    import json
    with path.open("rb") as src:
        saved=json.load(src)
    if not isinstance(saved,dict):
        raise ValueError("bad client registry")
    result={}
    for k,v in saved.items():
        if not (re.fullmatch(r"[a-z0-9-]{1,68}",k) and k not in _BUILTINS and isinstance(v,dict) and _valid(v.get("name"))):
            continue
        for field in ("links","aliases"):
            if field in v and not isinstance(v[field],list):
                v.pop(field)
        if "links" in v:
            v["links"]=[pair for pair in v["links"] if isinstance(pair,list) and len(pair) in (2,4)
                        and all(type(x) is int for x in pair[:2]) and 1<pair[0]<2**31
                        and (len(pair)==2 or (isinstance(pair[2],str) and type(pair[3]) is int))][-32:]
        result[k]=v
    return result


def _read():
    f=registry_path()
    try:
        st=f.stat()
        return _load(f,(st.st_ino,st.st_size,st.st_mtime_ns))
    except FileNotFoundError:
        return {}


def registry():
    try:
        return _read()
    except (ValueError,OSError,TypeError):
        return {}


def _valid(text):
    return bool(isinstance(text,str) and _ALIAS.fullmatch(text) and text.strip().casefold() not in _NON_CLIENTS
                and text.strip() and not _IGNORE.search(text) and ".." not in text)


def _slug(name):
    return re.sub(r"[-_. ]+","",re.sub(r"[-_. ](?:cli|desktop|app)$","",name.casefold()))


def registered_id(name,bundle=""):
    found=[]
    for key,rec in registry().items():
        if bundle and rec.get("bundle"):
            if rec["bundle"]==bundle:
                return key
            continue
        if any(_slug(name)==_slug(s) for s in (rec["name"],*rec.get("aliases",[])) if isinstance(s,str)):
            found.append(key)
    return found[0] if len(found)==1 else None


def _identity(seed):
    return "desktop-"+hashlib.blake2s(seed.casefold().encode(),digest_size=8).hexdigest()


def _register(identity,name,bundle="",*,client="",link=False):
    """只存应用身份和已知别名。前台变化不写时间线，不写项目阵容或启动命令。"""
    import config
    import jobguard
    if not identity or identity in _BUILTINS or not _valid(name):
        return None
    bind=jobguard.birth(os.getpid()) if link else None
    def edit(old):
        item=dict(old,name=name)
        if bundle:
            item["bundle"]=bundle
        aliases=[s for s in old.get("aliases",[]) if _valid(s)]
        for alias in (old.get("name"),client):
            if alias and _valid(alias) and alias not in aliases and alias!=name:
                aliases.append(alias)
        if aliases:
            item["aliases"]=aliases[-6:]
        if bind:
            item["used"]=int(time.time())
            pairs=[pair for pair in old.get("links",[]) if pair[0]!=os.getpid()
                   and pair[1] and jobguard.birth(pair[0])==pair[1]]
            window=os.environ.get("AGENTBUS_CONV","")[:12]
            item["links"]=pairs[-31:]+[[os.getpid(),bind,_window(window),item["used"]]]
        return item
    try:
        old=_read().get(identity,{})
        if edit(old)==old:
            return identity
        with config.locked("desktop-clients"):
            data=dict(_read())
            item=edit(data.get(identity,{}))
            if item!=data.get(identity):
                data[identity]=item
                file=registry_path()
                config.save_json(file,data)
                file.chmod(0o600)
    except (OSError,ValueError,TypeError,RuntimeError,TimeoutError):
        # 用户文件受限时仍可只读展示。本地登记损坏时不覆盖。
        pass
    return identity


def connected():
    """只承认仍然存活的同一条 MCP 连接，拒绝 PID 复用。"""
    import jobguard
    out={}
    for key,item in registry().items():
        for pair in item.get("links",[]):
            if isinstance(pair,list) and len(pair)>=2:
                pid,stamp=pair[:2]
                if type(pid) is int and 1<pid<2**31 and stamp and jobguard.birth(pid)==stamp:
                    out[key]=True
                    break
    return out


def _window(conv):
    return hashlib.blake2s(conv.encode(),digest_size=12).hexdigest() if conv else ""


def joined_windows(identities,now=None):
    """只匹配同一存活连接、最近调用的窗口及用户同意过的接入记录。"""
    import config,jobguard
    entries=registry()
    keys=set(identities)&entries.keys()
    if not keys:
        return
    now=time.time() if now is None else now
    accepted=config.load_json(config.HOME/"joined.json",{})
    if not isinstance(accepted,dict):
        return
    windows={_window(k):(k,r) for k,r in accepted.items() if isinstance(r,dict)
             and not r.get("declined") and isinstance(r.get("agent"),str) and r["agent"] in keys}
    seen=set()
    for key in keys:
        for pair in entries[key].get("links",[]):
            if len(pair)!=4:
                continue
            pid,birth,mark,t=pair
            if mark not in windows or mark in seen or not 0<=now-t<30 or jobguard.birth(pid)!=birth:
                continue
            conv,r=windows[mark]
            if key==r["agent"]:
                seen.add(mark)
                yield dict(agent=key,conv=conv,cwd=r.get("cwd") or "",t=t,title=None)


def ping(key):
    """MCP 客户端的工具调用只刷新一个时间，不记请求参数或调用历史。"""
    if not key or key in _BUILTINS:
        return
    entry=registry().get(key)
    if entry and not any(len(p)==4 and p[0]==os.getpid() and 0<=time.time()-p[3]<8 for p in entry.get("links",[])):
        _register(key,entry["name"],link=True)


def _recent(entry,seconds=30):
    ts=entry.get("used")
    return type(ts) in (float,int) and 0<=time.time()-ts<seconds


def _process_app(pid):
    """用实际可执行文件找外层应用。独立的 .app 帮手可能由 launchd 直接拉起。"""
    exe=_executable(pid)
    hit=re.match(r"^(/.*?\.app)/Contents/(?:MacOS/[^/]+|(?:Library/LaunchAgents|Frameworks|Helpers|Library/LoginItems|Resources)/.+)$",exe)
    if not hit or re.search(r"claude|anthropic",exe,re.I):
        return None
    folder=Path(hit[1])
    if (_IGNORE.search(folder.name) or folder.stem.casefold() in _NON_CLIENTS or
            folder.name in {"Warp.app","Ghostty.app","iTerm.app","WezTerm.app"}):
        return None
    info=_manifest(folder)
    bid=info.get("CFBundleIdentifier","")
    title=info.get("CFBundleDisplayName") or info.get("CFBundleName") or folder.stem
    if not _valid(title) or not isinstance(bid,str) or not bid or bid.startswith("com.apple.") or _IGNORE.search(bid):
        return None
    return title,bid,str(folder),pid


def registered_host(pid):
    """CLI 只接受已登记的应用标识；不能单凭 helper 的进程名推定是谁。"""
    app=_process_app(pid)
    if app:
        key=registered_id(app[0],app[1])
        if key and registry().get(key,{}).get("bundle")==app[1]:
            return key
    return None



def parent_app():
    """MCP 的同用户父进程中第一个实际桌面应用。绝不借用别的前台窗口。"""
    import jobguard
    if not jobguard.MAC:
        return None
    pid=os.getppid()
    for _ in range(12):
        info=jobguard._info(pid)
        if not info:
            return None
        name=(info.name or info.comm).decode("utf8","ignore").casefold()
        if name in ("terminal","iterm2","agentbus","agentbus-core","login","wezterm","warp","ghostty") or "claude" in name or "anthropic" in name:
            return None
        app=_process_app(pid)
        if app:
            return app
        pid=info.ppid
    return None


def register_mcp(client,app=None):
    if not _valid(client):
        if not app or not _valid(app[0]):
            return None
        client=app[0]
    name=client.strip()
    key=client_id(name)
    bundle=""
    if app:
        title,bid,path,pid=app
        if not _valid(title) or _IGNORE.search(bid):
            return None
        key=observe(title,bid,path,pid,tagged=True)
        name,bundle=title,bid
    elif key:
        name=registry().get(key,{}).get("name") or name
    return _register(key or _identity(_slug(name)),name,bundle,client=client,link=True)


def _executable(pid):
    import jobguard
    if not jobguard.MAC:
        return ""
    buf=jobguard.C.create_string_buffer(4096)
    if jobguard._proc.proc_pidpath(pid,buf,len(buf))<=0:
        return ""
    return os.fsdecode(buf.value)


def _cli_manifest(command,executable):
    # 只读已在前台运行的本地命令自己的安装清单，必须有同名 bin 绑定。
    import json
    try:
        path=Path(executable)
        if _IGNORE.search(executable) or not path.is_absolute() or not path.is_file():
            return False
        path=path.resolve()
        if _IGNORE.search(str(path)):
            return False
        for directory in [path.parent,path.parent.parent]:
            file=directory/"package.json"
            if not file.is_file() or file.is_symlink() or file.stat().st_size>256*1024:
                continue
            with file.open("rb") as src:
                package=json.load(src)
            if not isinstance(package,dict):
                continue
            entry=package.get("bin")
            if isinstance(entry,dict):
                entry=entry.get(command)
            elif str(package.get("name","")).split("/")[-1]!=command:
                continue
            if not isinstance(entry,str) or (directory/entry).resolve()!=path:
                continue
            words=package.get("keywords")
            claims=[package.get("description")]+(words if isinstance(words,list) else [])
            return any(isinstance(x,str) and _SIGNAL.search(x[:800]) for x in claims)
    except (OSError,RuntimeError,ValueError,TypeError):
        pass
    return False



def terminals(rows,workers):
    """只看前台 TTY 可执行文件名，跳过后台工单、系统命令和解释器参数。"""
    found=set()
    parents={pid:parent for pid,parent,*_ in rows}
    for pid,_,tty,name,path,*_ in rows:
        if not tty:
            continue
        cur=pid
        for _ in range(12):
            if cur in workers or not cur:
                break
            cur=parents.get(cur)
        if cur in workers:
            continue
        if not name:
            path=_executable(pid)
            name=Path(path).name
        if (not path or path.startswith(("/bin/","/usr/bin/","/usr/sbin/","/System/"))
                or not _valid(name) or name.casefold() in _BUILTINS):
            continue
        key=client_id(name)
        raw=re.sub(r"[-_. ]cli$","",name,flags=re.I)
        if not key and _valid(raw) and (raw.casefold() in _NAMES or re.search(r"[-_](?:ai|copilot|chatbot|llm)$",raw,re.I)
                                     or _cli_manifest(name,path)):
            key=client_id(raw) or _identity(_slug(raw))
        if not key or key in _BUILTINS:
            continue
        title=registry().get(key,{}).get("name") or raw
        if _register(key,title):
            found.add(key)
    return found


def _manifest(app):
    try:
        return _parse(app,app.stat().st_mtime_ns)
    except (OSError,ValueError,TypeError,RuntimeError,OverflowError,plistlib.InvalidFileException):
        return {}


@lru_cache(maxsize=36)
def _parse(app,stamp):
    info=app/"Contents"/"Info.plist"
    if info.is_symlink() or not info.is_file() or info.stat().st_size>2**20 or info.resolve().parent.parent!=app.resolve():
        return {}
    with info.open("rb") as f:
        record=plistlib.load(f)
    return record if isinstance(record,dict) else {}


def _assistant_metadata(app,bundle):
    record=_manifest(app)
    if record.get("CFBundleIdentifier")!=bundle or record.get("LSBackgroundOnly"):
        return False
    # 通讯、会议等常在权限说明里提到附加的 AI 功能，不能因此改变应用身份。
    if str(record.get("LSApplicationCategoryType","")).casefold().endswith(
            (".social-networking",".entertainment",".games",".music",".video",".photography")):
        return False
    if bundle.casefold() in {"com.tencent.xinwechat","com.tencent.meeting","ru.keepcoder.telegram",
                             "com.tencent.qq","us.zoom.xos","com.tinyspeck.slackmacgap","com.google.chrome",
                             "com.microsoft.edgemac","com.hnc.discord","org.mozilla.firefox","com.electron.lark"}:
        return False
    values=[v for k,v in record.items() if k in {"CFBundleGetInfoString","NSHumanReadableCopyright",
            "CFBundleExecutable","CFBundleName","CFBundleDisplayName"} or k.endswith("UsageDescription")]
    schemes=record.get("CFBundleURLTypes")
    for group in schemes if isinstance(schemes,list) else ():
        if isinstance(group,dict) and isinstance(group.get("CFBundleURLSchemes"),list):
            values.extend(group["CFBundleURLSchemes"])
    return any(_SIGNAL.search(value[:1024]) for value in values if isinstance(value,str))



def identify(name, bundle="", *, tagged=False):
    name = name.strip()
    bid = bundle.strip().casefold()
    if not _valid(name) or _IGNORE.search(bid) or bid.startswith("com.apple."):
        return None
    if bid in _BUNDLES:
        return _BUNDLES[bid][0]
    if (known:=registered_id(name,bid)):
        return known
    if not bundle and "." in name and " " not in name:
        return None
    if name.casefold() in _NAMES:
        return _NAMES[name.casefold()]
    # 只看应用身份，避免把带 chat 的聊天软件、普通 .ai 域名或系统进程认成助手。
    if not (tagged or _CUE.search(name) or re.search(r"[a-z0-9]AI$",name)
            or re.search(r"\.(?:aichat|chatbot|aiassistant|copilot)(?:\.|$)",bid)):
        return None
    return _identity(bid or _slug(name))


def client_id(name):
    """MCP 主动自报的身份。只有明确匹配的名字才能复用，不能根据前台猜发件人。"""
    value = " ".join(name.casefold().split())
    return _NAMES.get(value) or (_BUNDLES.get(value) or (None,))[0] or (registered_id(name) if _valid(name) else None)


def observe(name, bundle, path, pid, *, tagged=False):
    # LSBundlePath 是系统给出的 .app 路径。绝不执行应用中的程序。
    if not (pid > 0 and re.fullmatch(r"[a-zA-Z0-9_.-]{2,190}",bundle)):
        return None
    app = Path(path)
    name = " ".join((name or app.stem).split())[:64]
    if (not _valid(name) or bundle.casefold().startswith(("com.apple.","com.anthropic."))
            or _IGNORE.search(bundle) or _IGNORE.search(app.name)):
        return None
    identity = identify(name,bundle,tagged=tagged)
    if not identity and app.is_absolute() and app.suffix.casefold()==".app" and _assistant_metadata(app,bundle):
        identity = _identity(bundle)
    if not identity:
        return None
    if bundle.casefold() in _BUNDLES:
        name = _BUNDLES[bundle.casefold()][1]
    if not app.is_absolute() or app.suffix.casefold()!=".app" or _IGNORE.search(app.name):
        app = None
    _register(identity,name,bundle)
    if app:
        import config
        try:
            _remember_icon(config.HOME,identity,app,bundle,app.stat().st_mtime_ns)
        except OSError:
            pass
    with _lock:
        _seen[identity] = (pid,name,bundle,app)
    return identity


def live(pids, foreground):
    with _lock:
        for key,(pid,*_) in list(_seen.items()):
            if key!=foreground and pid not in pids:
                del _seen[key]
        return set(_seen)


def _png_from_icns(raw):
    # 读取 ICNS 中已有的小尺寸 PNG，避免在状态循环中启动转换程序。
    if raw[:4]!=b"icns" or int.from_bytes(raw[4:8],"big")!=len(raw):
        return None
    i, best, score = 8, None, float("inf")
    while i+8<=len(raw):
        size=int.from_bytes(raw[i+4:i+8],"big")
        if size<8 or i+size>len(raw):
            break
        start=i+8
        if 32<=size<=524288 and raw[start:start+8]==_PNG and raw[start+12:start+16]==b"IHDR":
            w,h=(int.from_bytes(raw[start+j:start+j+4],"big") for j in (16,20))
            if 16<=w==h<=512 and abs(w-128)<score:
                best,score=raw[start:i+size],abs(w-128)
                if not score:
                    return best
        i+=size
    return best


_MAC_ICON = r"""ObjC.import("AppKit");
function run(args) {
  const source = $.NSWorkspace.sharedWorkspace.iconForFile($(args[0]));
  const ret = $.NSImage.alloc.initWithSize($.NSMakeSize(64,64));
  ret.lockFocus;
  source.drawInRectFromRectOperationFraction($.NSMakeRect(0,0,64,64),$.NSZeroRect,2,1);
  ret.unlockFocus;
  const rep=$.NSBitmapImageRep.imageRepWithData(ret.TIFFRepresentation);
  const png=rep.representationUsingTypeProperties(4,$.NSDictionary.dictionary);
  return ObjC.unwrap(png.base64EncodedStringWithOptions(0));
}"""


def _system_icon(app):
    """图标只在 Assets.car 时从系统读取一次，应用路径作为数据传入，不执行目标应用。"""
    import base64
    import subprocess
    import sys
    if sys.platform!="darwin" or _IGNORE.search(str(app)):
        return None
    try:
        result=subprocess.run(["/usr/bin/osascript","-l","JavaScript","-e",_MAC_ICON,str(app)],
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=1.0)
        if not result.returncode and 0<len(result.stdout)<700000:
            data=base64.b64decode(result.stdout.strip(),validate=True)
            if data.startswith(_PNG):
                return data
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return None


@lru_cache(maxsize=24)
def _icon(app, bundle, stamp):
    try:
        root=(app/"Contents").resolve(strict=True)
        info=root/"Info.plist"
        if root.parent!=app.resolve() or info.is_symlink() or not info.is_file() or info.stat().st_size>2**20:
            return None
        with info.open("rb") as f:
            manifest=plistlib.load(f)
        if not isinstance(manifest,dict) or manifest.get("CFBundleIdentifier")!=bundle:
            return None
        for key in ("CFBundleIconFile","CFBundleIconName",None):
            token=manifest.get(key) if key else "AppIcon"
            if not isinstance(token,str) or not token or Path(token).name!=token:
                continue
            icon=root/"Resources"/(token if token.lower().endswith(".icns") else token+".icns")
            if not icon.is_file() or icon.resolve().parent!=root/"Resources" or icon.stat().st_size>_MAX_ICON:
                continue
            with icon.open("rb") as f:
                png=_png_from_icns(f.read(_MAX_ICON))
            if png:
                return png
        exe=manifest.get("CFBundleExecutable","")
        if isinstance(exe,str) and exe and Path(exe).name==exe and (root/"MacOS"/exe).is_file():
            return _system_icon(app)
    except (OSError,ValueError,TypeError,OverflowError,RuntimeError,plistlib.InvalidFileException):
        return None


def _cached_icon(identity):
    import config
    # 路由只接受已经建档、正在使用的标识。客户端不能指定文件路径。
    if not re.fullmatch(r"[a-z0-9-]{1,68}",identity):
        return None
    f=config.HOME/"desktop-icons"/(identity+".png")
    try:
        if f.parent.is_symlink() or f.is_symlink() or not f.is_file() or f.stat().st_size>524288:
            return None
        data=f.read_bytes()
        if data.startswith(_PNG):
            return data
    except OSError:
        return None


@lru_cache(maxsize=32)
def _remember_icon(home,identity,app,bundle,stamp):
    import tempfile
    data=_icon(app,bundle,stamp)
    if not data or data==_cached_icon(identity):
        return
    folder=home/"desktop-icons"
    try:
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        if folder.is_symlink():
            return
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
            tmp.write(data)
        os.replace(tmp.name,folder/(identity+".png"))
    except OSError:
        pass


def icon(identity):
    with _lock:
        meta=_seen.get(identity)
    if meta and meta[3]:
        try:
            data=_icon(meta[3],meta[2],meta[3].stat().st_mtime_ns)
            if data:
                return data
        except OSError:
            pass
    if meta or identity in _live_icons or identity in connected():
        return _cached_icon(identity)
    return None



def members(desktop,foreground,reserved,cli=(),owners=(),*,signals=None):
    connected_ids=connected()
    active=set(desktop)|set(cli)|set(owners)|set(connected_ids)
    entries=registry()
    with _lock:
        seen=dict(_seen)
        _live_icons.clear()
        _live_icons.update((set(cli)|set(owners)) & entries.keys() - set(reserved))
    for key in sorted(active & (set(entries)|set(seen))):
        if key in reserved:
            continue
        name=seen[key][1] if key in seen else entries[key]["name"]
        sources=sorted((signals or {}).get(key,()))
        working=bool(sources)
        using=working or key==foreground or key in cli or key in owners or (key in connected_ids and _recent(entries.get(key,{})))
        data=icon(key) or _cached_icon(key)
        avatar=("api/client-icon/"+key+".png?v="+hashlib.blake2s(data,digest_size=6).hexdigest()) if data else None
        front=key==foreground
        via=[route for route,pool in (("desktop",desktop),("cli",cli),("mcp",connected_ids)) if key in pool]
        label=" + ".join({"desktop":"桌面端","cli":"CLI","mcp":"MCP"}[route] for route in via)
        hint="统筹中" if key in owners else "处理中" if working else "前台" if front else "已连接" if key in connected_ids else "已打开"
        label=(label+" · " if label else "")+hint
        yield dict(id=key,name=name,abbr=name[:1],observed_only=True,installed=True,connected=key in connected_ids,
                   in_use=using,coordinating=key in owners,
                   state="working" if working else "off",direct=working,foreground=front,billing="manual",can_dispatch=False,
                   active_via=sources,open_via=via,client_label=label,
                   place="desktop",acts=[{"plain":"任务处理中"}] if working else [],jobs={},caps=[],api=False,open={},sealed=False,
                   color="#62c9be",avatar=avatar,cloneable=False)

