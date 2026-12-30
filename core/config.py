"""~/.agentbus 下的用户配置：项目登记、办公室/休息室名单、岗位和偏好、账单。CLI、本地服务、MCP 共用这一份。"""
import copy
from contextlib import contextmanager
import datetime as dt
import json
import os
import shutil
import sys
import time
from pathlib import Path

from catalog import CATEGORIES, DEFAULT_CONFIG, KNOWN_AGENTS, category_of

HOME = Path(os.environ.get("AGENTBUS_HOME", Path.home() / ".agentbus"))  # agentbus 自己的数据只认这一处（各模块都从这里取）
PORT = int(os.environ.get("AGENTBUS_PORT") or 8790)
URL = f"http://127.0.0.1:{PORT}"
CONFIG = HOME / "config.json"
PROJECTS = HOME / "projects.json"
LEDGER = HOME / "ledger.jsonl"

# 从应用或 launchd 启动时 PATH 很短（/usr/bin:/bin…），各家命令行装在用户自己的目录里就找不到（显示“未招募”）。
# 通用办法：PATH 里没有用户目录时，读一次主人登录 shell 的 PATH（缓存一天，钩子这类频繁调用不会每次都起 shell）；
# 再补上常见的安装位置（官方安装脚本的默认目录）。
def _login_path():
    import subprocess
    cache = HOME / "shell_path.txt"
    try:
        if time.time() - cache.stat().st_mtime < 86400:
            return cache.read_text("utf-8").strip()
    except OSError:
        pass
    sh = os.environ.get("SHELL") or "/bin/zsh"
    try:
        out = subprocess.run([sh, "-ilc", "printf '__P__%s' \"$PATH\""], capture_output=True, text=True, timeout=4, stdin=subprocess.DEVNULL).stdout
        p = out.rsplit("__P__", 1)[1].strip() if "__P__" in out else ""
    except Exception:
        p = ""
    if p:
        try:
            HOME.mkdir(parents=True, exist_ok=True)
            cache.write_text(p, "utf-8")
        except OSError:
            pass
    return p


if os.name != "nt":
    _cur = os.environ.get("PATH", "").split(":")
    if not any(x.startswith(os.path.expanduser("~")) for x in _cur):
        for x in _login_path().split(":"):
            if x and x not in _cur:
                _cur.append(x)
    for p in ("~/.local/bin", "~/.opencode/bin", "~/.bun/bin", "~/.npm-global/bin", "~/.volta/bin", "~/.deno/bin", "~/.hermes/node/bin", "~/.cargo/bin",
              "/opt/homebrew/bin", "/usr/local/bin"):
        p = os.path.expanduser(p)
        if p not in _cur:
            _cur.append(p)
    os.environ["PATH"] = ":".join(x for x in _cur if x)


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_json(p, default):
    try:
        return json.loads(Path(p).read_text("utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return copy.deepcopy(default)


def save_json(p, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    import threading
    tmp = p.with_suffix(f"{p.suffix}.{os.getpid()}.{threading.get_ident()}.tmp")  # 几个进程 / 线程同时写同一个文件不会互相踩
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, p)


_held = {}  # 本线程已经拿着的锁（同一线程里嵌套用不会自己卡死自己）


@contextmanager
def locked(name):
    """跨进程锁住一份数据（~/.agentbus/locks/<name>.lock）。读→改→写整段放在锁里，几个窗口 / 进程同时改不会互相覆盖。"""
    import threading
    key = (threading.get_ident(), name)
    if _held.get(key):
        _held[key] += 1
        try:
            yield
        finally:
            _held[key] -= 1
        return
    import pf
    f = HOME / "locks" / f"{name}.lock"
    f.parent.mkdir(parents=True, exist_ok=True)
    fh = open(f, "a+")
    try:
        pf.lock(fh, wait=20)
        _held[key] = 1
        try:
            yield
        finally:
            _held.pop(key, None)
            pf.unlock(fh)
    finally:
        fh.close()


def update_json(p, fn, default=None):
    """在锁里重新读一遍、交给 fn 改（原地改或返回新值）、再写回。返回写进去的数据。"""
    with locked(Path(p).stem):
        d = load_json(p, {} if default is None else default)
        r = fn(d)
        d = d if r is None else r
        save_json(p, d)
        return d


def load_config(project_name=None):
    """读配置。cfg["roster"] / cfg["jobs"] 是**当前项目**的阵容和职能：项目有自己的就用自己的，没有（或项目为“无”）就用通用的。"""
    cfg = load_json(CONFIG, DEFAULT_CONFIG)
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, copy.deepcopy(v))
    name = current_project() if project_name is None else project_name
    own = (cfg.get("lineups") or {}).get(name)
    cfg["_lineup_of"] = name if own else ""
    if own:
        cfg["_global"] = {"roster": cfg["roster"], "jobs": cfg["jobs"]}
        cfg["roster"], cfg["jobs"] = own["roster"], own["jobs"]
    # 新加进目录的 agent 默认进休息室
    placed = set(cfg["roster"]["office"]) | set(cfg["roster"]["lounge"])
    for aid in agents_dict(cfg):
        if aid not in placed:
            cfg["roster"]["lounge"].append(aid)
    return cfg


def save_config(cfg):
    cfg = dict(cfg)
    name = cfg.pop("_lineup_of", "")
    g = cfg.pop("_global", None)
    if name and g:
        # 只更新阵容和职能，保留项目其他设置
        lu = dict((cfg.get("lineups") or {}).get(name) or {})
        lu.update(roster=cfg["roster"], jobs=cfg["jobs"])
        cfg.setdefault("lineups", {})[name] = lu
        cfg["roster"], cfg["jobs"] = g["roster"], g["jobs"]
    with locked("config"):
        save_json(CONFIG, cfg)


def agents_dict(cfg=None):
    cfg = cfg if cfg is not None else load_json(CONFIG, DEFAULT_CONFIG)
    out = {k: dict(v, id=k) for k, v in KNOWN_AGENTS.items()}
    for a in out.values():  # 网页版 + 命令行二合一（Gemini）：装了 CLI 就按命令行算
        if a.get("web_fallback") and cli_ready(a):
            a.update(billing="none", desc=a["name"] + " CLI")
    for k, v in (cfg.get("custom_agents") or {}).items():
        out[k] = dict({"run": "generic", "acts": None, "billing": "none", "sprite": None, "color": "#888888"}, **v, id=k)
    # API 队员：钱包里的账户 + 一个模型，用 agentbus 内置的轻量 agent 干活（不用装命令行）
    for k, v in (cfg.get("api_agents") or {}).items():
        out[k] = {"id": k, "name": v.get("name") or k, "run": "api", "account": v["account"], "model": v["model"], "abbr": (v.get("name") or "A")[:1],
                  "vendor": v.get("vendor") or "API 队员", "desc": f"API 队员 · {v['model']}", "caps": ["files", "cn", "long", "cheap"],
                  "billing": "deepseek" if "deepseek.com" in (v.get("base") or "") else "api", "sprite": None, "acts": None,
                  "color": v.get("color") or "#7a8da8", "api": True}
    # 分身：同一个外壳，换个大脑，单独占工位、单独配职能、单独记战绩
    for cid, c in (cfg.get("clones") or {}).items():
        base = out.get(c.get("base"))
        if base:
            out[cid] = dict(base, id=cid, name=c.get("name") or base["name"] + "·分身", clone_of=c["base"], acts=None, hidden=False,
                            desc=f"{base['name']} 的分身", abbr=(base.get("abbr") or base["name"])[:1] + cid.rsplit("-", 1)[-1])
    # 计费跟着大脑走：换成别家模型后不再按原来的额度记账
    for aid, a in out.items():
        m = ((cfg.get("brains") or {}).get(aid) or {}).get("model") or ""
        if a.get("billing") == "codex" and "/" in m:
            a["billing"] = "none"
        if a.get("run") == "opencode" and m and not m.startswith("deepseek"):
            a["billing"] = "none"
    return out


def cli_ready(agent):
    import pf
    command = agent.get("cmd") if agent.get("run") == "generic" else None
    executable = command[0] if command else agent.get("bin")
    return bool(executable and pf.which(executable))


def installed(agent):
    if sealed(agent):
        return False
    if agent.get("run") == "api":
        import wallet
        return agent.get("account") in wallet.accounts()
    if agent["run"] == "doubao":
        return bool(doubao_cli_cmd())
    if agent.get("billing") == "manual" or agent.get("web_fallback"):
        return True
    return cli_ready(agent)


def dispatch_backend(agent):
    if not agent.get("run") or agent.get("billing") == "manual" or not installed(agent):
        return None
    return "api" if agent["run"] == "api" else "cli"


DISPATCH_RULE = ("禁止把工作再派给自己、同执行器分身或上游。按岗位自动跳过，点名自派会被拦下。"
                 "默认通过 AgentBus 的 CLI 派活，已配置的 API 队员按原路派活。CLI 未登录时，把 AgentBus 的 CLI 登录选项交给用户。"
                 "只有确认 CLI 无法使用时才询问是否改用桌面端，等用户明确同意后再打开桌面端或发送任务。"
                 "同一项目里给同一个队员派活默认接着它上次的会话（改稿、补一条都不用重新交代）；换了批次、换了完全不同的活、"
                 "或 agentbus 提示会话已经很长时，自己判断加 --new 开新会话。")


def doubao_cli_cmd():
    """找到已安装的 CLI，并显式选择无头后端。"""
    import pf
    configured = load_json(CONFIG, {}).get("doubao_cli")
    executable = pf.which(os.path.expanduser(configured) if configured else "doubao")
    if executable and not executable.endswith(".mjs"):
        return [executable, "headless"]
    local_entry = Path.home() / ".local/share/doubao-recording/node_modules/doubao-cli/bin/doubao.mjs"
    entry = Path(executable or configured or local_entry).expanduser()
    node = pf.which("node")
    return [node, str(entry), "headless"] if node and entry.is_file() and entry.suffix == ".mjs" else []


# ---------- 项目 ----------

def projects():
    return load_json(PROJECTS, {})


MANIFEST = "项目.json"   # 项目根目录里的项目清单：台账、交接记录、进度脚本都写在这里，agentbus 只读（见 manifest）


def manifest(name=None, root=None):
    """项目自己的清单（<项目目录>/项目.json）。项目的东西归项目：换哪个 agent、接不接 agentbus 都从这里找。没有就是 {}。
    常用键：当前批次、台账（json 路径）、台账生成（命令）、交接记录、进度（命令，{批次}）、需求变更（命令，{批次} {原因}）、可用脚本。"""
    if root is None:
        p = projects().get(name if name is not None else current_project())
        root = p.get("root") if isinstance(p, dict) else None
    if not root:
        return {}
    manifest_path=Path(root)/MANIFEST
    if manifest_path.is_symlink():
        return {}
    d = load_json(manifest_path, {})
    return d if isinstance(d, dict) else {}


def last_handoff(root, n=2, limit=1500, *, batch=None):
    """交接记录（项目清单的「交接记录」，markdown，一条一个 ## 标题）最后 n 条。"""
    m = manifest(root=str(root))
    try:
        if not isinstance(m.get("交接记录"),str):
            return ""
        base=Path(root).resolve()
        p=base / m["交接记录"]
        if p.resolve()!=p or any(x.startswith(".") for x in p.relative_to(base).parts) or p.suffix.casefold() not in (".md",".txt",".markdown"):
            return ""
        import streams
        with p.open("rb") as f:
            f.seek(max(0,p.stat().st_size-160000))
            text=streams.clean(f.read().decode("utf-8","ignore"))
    except (OSError,ValueError,RuntimeError):
        return ""
    parts = ("\n"+text).split("\n## ")[1:]
    batch=m.get("当前批次","") if batch is None else batch
    if batch:
        # 标准交接标题是“时间 · 作者 · 批次”。不将其他批次的最近进度送入本单。
        def applies(part):
            title=part.partition("\n")[0].split(" · ",2)
            return len(title)<3 or title[2].strip() in ("",batch,"整个项目")
        parts=[part for part in parts if applies(part)]
    return ("\n\n".join("## " + p.strip() for p in parts[-n:]))[-limit:]


def project_brief(root, *, agent="", batch=None):
    """派活、握手时告诉 agent 项目自己的东西在哪（来自项目清单）。没有清单返回空字符串。"""
    m = manifest(root=str(root))
    if not m:
        return ""
    import knowledge
    batch=m.get("当前批次","") if batch is None else batch
    lines = [f"## 项目清单（{Path(root) / MANIFEST}）"]
    if m.get("开工必读"):
        docs=m["开工必读"]
        required=docs if isinstance(docs,list) else [docs]
        # 若有单独的批次文件，只提示对应批次，避免把全项目的往期要求带进本单。
        scoped=knowledge.batch_document(Path(root).resolve(),m,batch)
        if scoped:
            full=str(Path(m["台账"]).with_suffix(".md"))
            required=[x for x in required if x!=full]
        if required:
            lines.append("开工必读：" + "、".join(map(str,required)))
    base=Path(root).resolve()
    paths=list(dict.fromkeys(str(p.relative_to(base)) for key,p in knowledge.guides(base,m,batch,agent)
                              if key in ("本批台账","复盘经验","项目经验","SOP") or p.name in ("GEMINI.md","AGENTS.md")))
    if paths:
        lines.append("本次先读对应手册和本批要求，再按索引选任务章节。"+"、".join(paths[:6]))
    if m.get("台账"):
        lines.append(f"需求台账：{m['台账']}" + (f"，用 {m['台账工具']}" if m.get("台账工具") else "")
                     + "。客户和用户对本批的有效要求进台账。可复用做法优先引用项目文档，需要跨窗口复用再提议参考记忆。")
    if m.get("交接记录"):
        lines.append(f"交接记录：{m['交接记录']}。收工前写一条：干到哪、下一步、定了什么；换别的 agent 接手就靠它。")
        h = last_handoff(root,batch=batch)
        if h:
            lines.append("最近的交接：\n" + h)
    return "\n".join(lines)


def run_project_cmd(root, args, timeout=120, **subs):
    """跑项目清单里登记的命令（第一个参数是相对项目目录的路径，.py 用当前 Python 跑）；{键} 换成 subs 里的值。返回 CompletedProcess。"""
    import subprocess
    args = [str(a).format_map(type("D", (dict,), {"__missing__": lambda s, k: "{" + k + "}"})(subs)) for a in args]
    return subprocess.run([sys.executable if args[0].endswith(".py") else "sh", str(Path(root) / args[0]), *args[1:]],
                          cwd=root, capture_output=True, text=True, timeout=timeout)


GENERAL = "通用"   # 项目选“无”时用的通用工作区


def current_project():
    """当前项目（悬浮窗、主界面、命令行共用）。空字符串 = 无。"""
    return os.environ.get("AGENTBUS_PROJECT") or projects().get("_default") or ""


def project_of_dir(d=None, *, registered_only=False):
    """派活时在哪个目录：落在哪个已登记项目的目录里就算哪个项目（取最深的那个）；
    不在任何项目里、又不是家目录 → 通用（以免把别的事记进当前项目的账）；家目录或根目录 → None（用当前默认项目）。"""
    try:
        d = Path(d or os.getcwd()).resolve()
    except OSError:
        return None
    best, depth = None, -1
    for name, p in projects().items():
        if name.startswith("_") or not isinstance(p, dict) or not p.get("root"):
            continue
        r = Path(p["root"]).resolve()
        if r != Path.home() and (d == r or r in d.parents) and len(r.parts) > depth:
            best, depth = name, len(r.parts)
    if best or registered_only:
        return best
    if d in (Path.home(), Path("/")) or HOME in (d, *d.parents) or d.parent in (Path("/"), Path("/Volumes")):
        return None
    # 没登记过的文件夹：自动当成一个项目（名字用文件夹名），不用在 agentbus 里手动建
    name, ps = d.name, projects()
    while name in ps and Path(ps[name].get("root", "")).resolve() != d:
        name += "·"
    if name not in ps:
        try:
            create_project(name, str(d), copy_lineup=False)
        except (ValueError, OSError):
            return GENERAL
    return name


def context_project(name=None):
    """握手和检索跟随调用窗口。只匹配已登记项目，不因一次查询创建项目。"""
    return name or os.environ.get("AGENTBUS_PROJECT") or project_of_dir(
        os.environ.get("AGENTBUS_CWD") or os.getcwd(),registered_only=True)


def project(name=None):
    """返回 (项目名, 项目目录, 总线目录, 当前批次)。项目为“无”时用通用工作区，目录是当前目录。"""
    ps = projects()
    name = name if name is not None else current_project()
    if not name or name == GENERAL:
        bus = HOME / "general"
        (bus / "runs").mkdir(parents=True, exist_ok=True)
        return GENERAL, Path.cwd(), bus, (ps.get("_general") or {}).get("batch") or ""
    if name not in ps or name.startswith("_"):
        raise SystemExit(f"没有这个项目：{name}。已登记：{[k for k in ps if not k.startswith('_')]}")
    p = ps[name]
    bus = Path(p["bus"])
    (bus / "runs").mkdir(parents=True, exist_ok=True)
    m = manifest(root=p["root"])
    return name, Path(p["root"]), bus, (m.get("当前批次") if "当前批次" in m else p.get("batch")) or ""


def create_project(name, root=None, brief="", copy_lineup=True):
    """新建项目：总线目录放在 ~/.agentbus/projects/<名字>/，可以带一份项目说明；阵容默认复制当前的。"""
    name = name.strip()
    ps = projects()
    if not name or name.startswith("_") or name == GENERAL or "/" in name:
        raise ValueError("项目名不能为空，也不能叫“通用”或带斜杠")
    if name in ps:
        raise ValueError(f"已经有项目「{name}」了")
    bus = HOME / "projects" / name
    (bus / "runs").mkdir(parents=True, exist_ok=True)
    (bus / "roles").mkdir(exist_ok=True)
    (bus / "brief.md").write_text(brief.strip() + "\n" if brief.strip() else f"## 项目说明：{name}\n\n（写给所有 agent 看的共同规矩：目标、文件夹、红线。）\n", "utf-8")
    ps[name] = {"root": str(Path(os.path.expanduser(root or "~")).resolve()), "bus": str(bus)}
    update_json(PROJECTS, lambda d: d.__setitem__(name, ps[name]))
    base = load_config()  # 当前项目的阵容
    lu = {"roster": copy.deepcopy(base["roster"]), "jobs": copy.deepcopy(base["jobs"])} if copy_lineup else \
        {"roster": {"office": [], "lounge": list(agents_dict())}, "jobs": {}}
    update_json(CONFIG, lambda c: c.setdefault("lineups", {}).__setitem__(name, lu), DEFAULT_CONFIG)
    return ps[name]


def remove_project(name):
    """从列表里移除项目（不删任何文件，总线目录和记录都留着；以后同名新建不会覆盖）。"""
    ps = projects()
    if name not in ps or name.startswith("_"):
        raise ValueError(f"没有这个项目：{name}")
    ps.pop(name)
    if ps.get("_default") == name:
        ps["_default"] = ""
    save_json(PROJECTS, ps)
    cfg = load_json(CONFIG, DEFAULT_CONFIG)
    (cfg.get("lineups") or {}).pop(name, None)
    save_json(CONFIG, cfg)


def set_current(name):
    ps = projects()
    if name and name not in ps:
        raise ValueError(f"没有这个项目：{name}")
    ps["_default"] = name or ""
    save_json(PROJECTS, ps)


def set_batch(name, batch):
    ps = projects()
    key = "_general" if not name or name == GENERAL else name
    root = (ps.get(key) or {}).get("root")
    if root and (Path(root) / MANIFEST).exists():  # 有项目清单：当前批次是项目的事，写回清单（不接 agentbus 的 agent 也看得到）
        update_json(Path(root) / MANIFEST, lambda d: d.__setitem__("当前批次", batch))
        return
    ps.setdefault(key, {})["batch"] = batch
    save_json(PROJECTS, ps)


# ---------- 岗位 ----------

def level_for(cfg, agent_id, tag):
    """某 agent 对某词条的偏好：单独配的词条优先，其次是大类。"""
    jobs = cfg["jobs"].get(agent_id) or {}
    if "tag:" + tag in jobs:
        return jobs["tag:" + tag], "词条"
    cid = category_of(tag)
    if cid and "cat:" + cid in jobs:
        return jobs["cat:" + cid], "大类"
    return None, None


def who(cfg, tag):
    """谁能干这个词条的活：先看办公室战备（里面再按首选 / 可以排），办公室没人能干才轮到休息室；标了“不用”的去掉。"""
    rank = {"prefer": 0, "ok": 1}
    office = cfg["roster"]["office"]
    out = []
    for aid, a in agents_dict(cfg).items():
        lv, via = level_for(cfg, aid, tag)
        if lv in rank:
            out.append({"id": aid, "name": a["name"], "level": lv, "via": via, "in_office": aid in office})
    out.sort(key=lambda r: (not r["in_office"], rank[r["level"]]))
    return out


def resolve_tag(text):
    """“封面”“视觉设计”“cat:visual” 都认。返回 (key, 显示名)。"""
    text = text.strip()
    if text.startswith(("tag:", "cat:")):
        return text, text[4:]
    for cid, cname, tags in CATEGORIES:
        if text in (cid, cname):
            return "cat:" + cid, cname
        if text in tags:
            return "tag:" + text, text
    return "tag:" + text, text


# ---------- 账单 ----------

def ledger_add(rec):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


from functools import lru_cache


def ledger_read():
    try:
        st=LEDGER.stat()
    except FileNotFoundError:
        return []
    # _settled 会对单条记录做结算和校正，返回独立的顶层副本。
    return [r.copy() for r in _ledger_rows(LEDGER,st.st_ino,st.st_size,st.st_mtime_ns)]


@lru_cache(maxsize=1)
def _ledger_rows(path,inode,size,mtime):
    out = []
    for l in path.read_text("utf-8").splitlines():
        try:
            out.append(json.loads(l))
        except json.JSONDecodeError:
            pass
    return out


def _settled():
    """派活记录 + 之后补查的余额（type=settle）合在一起。"""
    recs, settles, fixes = [], {}, {}
    for r in ledger_read():
        if r.get("type") == "settle":
            settles[r["id"]] = r
        elif r.get("type") == "fix":  # 事后更正（记错项目、算错钱）：账本只追加，不改旧行
            fixes.setdefault(r["id"], {}).update(r.get("set") or {})
        else:
            recs.append(r)
    for r in recs:
        s = settles.get(r["id"])
        if s:
            r["after"], r["cost"], r["settled"] = s["after"], s["cost"], True
        r.update(fixes.get(r["id"], {}))
    return recs


def _merge_overlaps(recs):
    """同一种额度上时间重叠的几次派活，余额差会互相混进去：合成一组，组的总消耗 = 第一单开始前 − 最后一单结束后，
    再按 token 比例分给组里每一单。组里有一单缺 token 数时 token 比例算不准（缺的那单会被算成 0、全部消耗落到别人头上），
    改按时长分摊，并在这单的 cost 里标 split="time"（估算）。"""
    # (额度字段, 账单字段, 是否“已用百分比”：百分比越用越大，余额越用越小)
    for billing, fields in (("deepseek", (("total", "cny", False),)),
                            ("codex", (("five_hour", "five_hour", True), ("weekly", "weekly", True), ("credits", "credits", False)))):
        rs = sorted([r for r in recs if r.get("billing") == billing and (r.get("before") or {}).get("ok")
                     and (r.get("after") or {}).get("ok")], key=lambda r: r["start"])
        groups, cur, cur_end = [], [], 0
        for r in rs:
            if cur and r["start"] < cur_end:
                cur.append(r)
            else:
                cur and groups.append(cur)
                cur = [r]
            cur_end = max(cur_end, r["end"]) if len(cur) > 1 else r["end"]
        cur and groups.append(cur)
        for g in groups:
            if len(g) < 2:
                continue
            last = max(g, key=lambda r: r["end"])
            weights = [((r.get("tokens") or {}).get("total") or 0) for r in g]
            split = "tokens"
            if not all(weights):
                weights, split = [max(0.0, (r.get("end") or 0) - (r.get("start") or 0)) for r in g], "time"
            if not sum(weights):
                weights = [1] * len(g)
            for r, w in zip(g, weights):
                c = dict(r.get("cost") or {}, ok=True, merged=len(g), split=split)
                if split == "time":
                    c["note"] = "同组有一单缺 token 数，按时长估算分摊"
                for qf, cf, used in fields:
                    try:
                        diff = float(g[0]["before"][qf]) - float(last["after"][qf])
                        diff = -diff if used else diff
                        c[cf] = round(diff * w / sum(weights), 4)
                    except (KeyError, TypeError, ValueError):
                        pass
                r["cost"] = c
    return recs


def bill(project_name=None, batch=None):
    """按 agent 汇总真实消耗。"""
    recs = _merge_overlaps(_settled())
    recs = [r for r in recs if (not project_name or r.get("project") == project_name)
            and (batch is None or r.get("batch") == batch)]
    per = {}
    for r in recs:
        a = per.setdefault(r["agent"], {"agent": r["agent"], "runs": 0, "seconds": 0, "cny": 0.0,
                                        "five_hour": 0.0, "weekly": 0.0, "credits": 0.0, "tokens": 0, "unknown": 0, "estimated": 0})
        a["runs"] += 1
        a["seconds"] += r.get("seconds") or 0
        a["tokens"] += (r.get("tokens") or {}).get("total") or 0
        d = r.get("cost") or {}
        if not d.get("ok"):
            a["unknown"] += 1
        elif d.get("split") == "time":
            a["estimated"] += 1
        for k in ("cny", "five_hour", "weekly", "credits"):
            if isinstance(d.get(k), (int, float)):
                v = max(0, d[k]) if k in ("five_hour", "weekly") else d[k]  # 期间额度重置过，差值是负的，不能抵掉别的单
                a[k] = round(a[k] + v, 4)
    return {"records": recs[-200:], "per_agent": list(per.values()),
            "total_cny": round(sum(a["cny"] for a in per.values()), 4)}


# ---------- 主位自适应：谁在用 agentbus 派活 / 接入，谁就是主位，不用先去界面里切 ----------
LEAD_FILE = HOME / "lead.json"
ROOMS_FILE = HOME / "rooms.json"  # 单间：一个主位窗口（协同会话）一间
LEAD_FRESH = 12 * 3600  # 这么久没动静的“自动主位”就不算了，退回阵容里指定的

# MCP 握手时客户端报的名字 → agentbus 里的 agent id
CLIENTS = {"antigravity": "gemini", "反重力": "gemini", "claude": "claude", "codex": "codex", "opencode": "opencode", "zcode": "zcode", "gemini": "gemini",
           "codebuddy": "codebuddy", "workbuddy": "codebuddy", "qwen": "qwen", "kimi": "kimi", "cursor": "cursor", "dsh": "dsh"}


def agent_of_client(name):
    n = (name or "").lower()
    import desktop_clients
    return desktop_clients.client_id(n) or next((aid for key, aid in CLIENTS.items() if key in n), None)


def sender_id(value=None):
    """Map sender aliases only. Unattributed work must never inherit the last office."""
    value = (value or "").strip()
    name = value.casefold()
    if name in ("antigravity", "agy", "反重力", "gemini", "antigravity.app"):
        return "gemini"
    return value if value and name != "claude" else "unknown"


def whoami():
    """优先明确的派活身份，其次匹配已核实的桌面宿主、环境标记和进程来历。"""
    env = os.environ
    if env.get("AGENTBUS_SELF") and sender_id(env["AGENTBUS_SELF"])!="unknown":
        return sender_id(env["AGENTBUS_SELF"])
    if env.get("CLAUDECODE") or env.get("CLAUDE_CODE_SESSION_ID") or env.get("CLAUDE_CODE_ENTRYPOINT"):
        return "unknown"
    owner=None
    if sys.platform=="darwin" and not worker_context() and not env.get("AGENTBUS_FEISHU"):
        import jobguard, desktop_clients
        owner=jobguard.desktop_owner(os.getppid())
        # 真实宿主比子命令继承的通用标记可靠。明确派活身份仍在最上面优先。
        if owner and owner in desktop_clients.registry():
            return owner
    if any(k.startswith(("ANTIGRAVITY_", "AGY_", "GEMINI_CLI")) for k in env) or "antigravity" in env.get("TERM_PROGRAM", "").lower():
        return "gemini"
    if any(k.startswith("CODEX_") for k in env):
        return "codex"
    if env.get("OPENCODE") or any(k.startswith("OPENCODE_") for k in env):
        return "opencode"
    if any(k.startswith("ZCODE") for k in env):
        return "zcode"
    if any(k.startswith("CODEBUDDY") for k in env):
        return "codebuddy"
    return owner


CLAUDE_SEALED = "Claude 已永久封印，AgentBus 不会启动它。"


def sealed(agent, cfg=None):
    """Claude 及其分身固定封印，旧配置无法解除。"""
    if isinstance(agent, str):
        if agent.casefold() == "claude":
            return True
        agent = agents_dict(cfg).get(agent) or {}
    cmd = agent.get("cmd")
    exe = cmd[0] if isinstance(cmd, list) and cmd else agent.get("bin")
    executable = str(exe or "").replace("\\", "/").rsplit("/", 1)[-1].casefold()
    if agent.get("run")=="api" and "claude" in str(agent.get("model") or "").casefold():
        return True
    return executable in {"claude", "claude.exe", "claude.cmd", "claude.bat", "claude.app"} or any(
        str(agent.get(key) or "").casefold() == "claude" for key in ("id", "run", "clone_of")
    )


def is_working_as_member(agent):
    """这位现在手上有派来的活（它是被派活的队员）：它干活时连上 agentbus 不算“它来统筹了”。"""
    for f in (HOME / "running").glob("*.json"):
        if load_json(f, {}).get("agent") == agent:
            return True
    return False


def worker_context(transcript=None):
    """按当前执行器的来历判断，不能因为另一个 Codex 在接活就挡掉本人的桌面窗口。"""
    e = os.environ
    if e.get("AGENTBUS_CODEX_WORKER") or e.get("AGENTBUS_DEPTH","0").strip() not in ("","0"):
        return True
    if e.get("AGENTBUS_DESK_ID") and not e.get("AGENTBUS_HEADLESS"):
        return True
    for p in (e.get("CODEX_HOME"),transcript):
        if p and isinstance(p,str) and "codex-workers" in p:
            try:
                if (HOME.resolve()/"codex-workers") in Path(p).resolve().parents:
                    return True
            except (OSError,ValueError,RuntimeError):
                pass
    return False


def touch_lead(agent, via="", conv=""):
    """有 agent 在用 agentbus 统筹（MCP 接入、握手、派活）：记成当前主位。队员（派活层数 ≥ 1）不算。"""
    agent = sender_id(agent)
    if agent == "unknown" or os.environ.get("AGENTBUS_FEISHU") or os.environ.get("AGENTBUS_CHAT") or worker_context():
        return
    known=agents_dict()
    external=agent not in known
    if external:
        import desktop_clients
        if via not in ("ask","mcp") or agent not in desktop_clients.registry():
            return
        if via=="mcp":
            joined=load_json(HOME/"joined.json",{})
            rec=joined.get(conv[:12]) if isinstance(joined,dict) else None
            if not conv or not isinstance(rec,dict) or rec.get("declined") or rec.get("agent")!=agent:
                return
    elif sealed(known[agent]):
        return
    if conv:  # 单间登记：哪个窗口、谁在统筹、在哪个文件夹（悬浮窗给单间起名用）
        r = load_json(ROOMS_FILE, {}).get(conv[:12]) or {}
        if r.get("lead") != agent or time.time() - r.get("t", 0) > 60:
            def put(rooms):
                rooms[conv[:12]] = {"lead": agent, "via": via, "cwd": os.getcwd(), "t": time.time()}
                cutoff = time.time() - 7 * 86400
                return {k: v for k, v in rooms.items() if v.get("t", 0) > cutoff}
            update_json(ROOMS_FILE, put)
    if external:
        # 临时统筹的有效期跟随真实协作窗口或工单，不覆盖可接单的默认主位。
        return
    cur = load_json(LEAD_FILE, {})
    if cur.get("agent") == agent and time.time() - cur.get("t", 0) < 60:
        return  # 一分钟内重复的不写
    save_json(LEAD_FILE, {"agent": agent, "via": via, "conv": conv[:12], "t": time.time()})


def active_lead(cfg=None, *, coordinating=()):
    """现在的主位：开着“自动主位”（默认开）时，取最近在用 agentbus 统筹的那位；否则 / 没有就用阵容里指定的。"""
    cfg = cfg or load_config()
    auto = (cfg.get("settings") or {}).get("lead_auto", True)
    cur = load_json(LEAD_FILE, {})
    known = agents_dict(cfg)
    auto_id = cur.get("agent") if auto and time.time() - cur.get("t", 0) < LEAD_FRESH else None
    if auto and coordinating and auto_id not in coordinating:
        import desktop_clients
        external=desktop_clients.registry()
        for key in coordinating:
            if key not in known and key in external:
                return key
    for value in (auto_id, cfg["roster"].get("lead")):
        key = sender_id(value)
        if key in known and not sealed(known[key], cfg):
            return key
    return None


SKILL_DIRS = [("GPT", Path.home() / ".codex" / "skills"), ("通用", Path.home() / ".agents" / "skills")]


def _skill_meta(f):
    """SKILL.md 开头的 name / description。"""
    meta = {}
    try:
        text = f.read_text("utf-8", "ignore")
    except OSError:
        return meta
    if text.startswith("---"):
        for l in text.split("---", 2)[1].splitlines():
            if ":" in l:
                k, v = l.split(":", 1)
                meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta


def skill_library():
    """本机技能可按办公室或文件夹挂载。"""
    out = []
    for owner, d in SKILL_DIRS:
        for f in sorted(d.glob("*/SKILL.md")) if d.exists() else []:
            m = _skill_meta(f)
            out.append({"id": str(f.parent), "kind": "skill", "owner": owner, "name": m.get("name") or f.parent.name, "desc": (m.get("description") or "")[:240]})
    return out


def pack_mounts(cfg=None):
    return [m for m in ((cfg or load_config()).get("pack_mounts") or [])
            if isinstance(m, dict) and m.get("pack") and allowed_skill(m["pack"])]


def allowed_skill(folder):
    path = Path(folder).resolve()
    return any(d.resolve() == path.parent for _, d in SKILL_DIRS) and (path / "SKILL.md").is_file() and not (path / "SKILL.md").is_symlink()



def mounted_skills(cfg, office=None, folder=None):
    """装在这位主位办公室 / 这个文件夹上的 skill：[(名字, 说明, 目录)]。"""
    out, seen = [], set()
    f = Path(folder).resolve() if folder else None
    for m in pack_mounts(cfg):
        p = m.get("pack") or ""
        hit = (office and m.get("office") == office) or (f and m.get("dir") and (f == Path(m["dir"]) or Path(m["dir"]) in f.parents))
        if hit and p not in seen and (Path(p) / "SKILL.md").exists():
            seen.add(p)
            meta = _skill_meta(Path(p) / "SKILL.md")
            out.append((meta.get("name") or Path(p).name, meta.get("description") or "", p))
    return out
