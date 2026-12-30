"""从各 agent 自己的日志里读它最近在干什么（只读，不影响它干活）。规则翻成大白话，不调用 AI。
"""
import glob, json, os, re, sqlite3, time
from contextlib import closing
from functools import lru_cache
from pathlib import Path
import presence

H = os.path.expanduser


def short(s, n=400):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n] + "…"


def action_brief(k, x):
    """UI summary only; original x and source/state logic remain intact."""
    if k == "想":
        return "在想下一步"
    if k == "说":
        return "写好回复了"
    raw = str(x or "")
    m = re.match(r"\[([^]]+)\]", raw)
    tool = m.group(1).lower() if m else ""
    body = raw[m.end():] if m else raw
    # Orchestration calls may wrap the actual tool in a short JavaScript snippet.
    probe = (tool + " " + body[:180]).lower()
    if any(v in probe for v in ("imagegen", "image_gen", "image_generate")):
        label = "在画角色"
    elif any(v in probe for v in ("screenshot", "snapshot", "view_image", "emitimage")):
        label = "在看截图"
    elif any(v in probe for v in ("apply_patch", "write_file", "edit_file", "multiedit")) or tool in ("edit", "write"):
        label = "在改文件"
    elif any(v in probe for v in ("search", "web__", "web.run", "browse")):
        label = "在查资料"
    elif any(v in probe for v in ("read_file", "readfile")) or tool == "read":
        label = "在读文件"
    elif any(v in probe for v in ("wait", "sleep", "poll")):
        label = "在等结果"
    elif any(v in probe for v in ("exec", "bash", "shell", "terminal", "command")):
        label = "在跑命令"
    elif any(v in probe for v in ("cua", "click", "browser", "playwright")):
        label = "在操作页面"
    else:
        label = "在处理任务"
    if label in ("在改文件", "在读文件"):
        filenames = re.findall(r"[A-Za-z0-9_-]+\.(?:html|css|js|py|md|json|tsx|ts)\b", body)
        if filenames:
            prefix = "在改" if label == "在改文件" else "在读"
            candidate = prefix + filenames[0]
            if len(candidate) <= 12:
                label = candidate
    return label[:12]


DOUBAO_CMD = {"点": "在豆包里点「{a}」", "输入": "往豆包输入框里填内容", "发送": "把内容发给豆包", "滚": "滚动豆包页面",
              "等完": "等豆包回答完", "读": "看豆包回了什么", "状态": "看豆包是不是还在生成", "截图": "截一张豆包画面", "全文": "保存豆包对话全文"}


def plain(k, x):
    import worktext
    raw = worktext.redact(x)
    if k == "做" and worktext.is_code(raw):
        label = worktext.describe(raw, k)
        if label and label != "执行工具操作":
            return label
    return worktext.describe(_plain(k, raw), k)


def _plain(k, x):
    """把一步动作翻成大白话（只按规则翻，不调用 AI，不耗额度）。"""
    raw = str(x or "")
    zh = lambda s: len(re.findall(r"[\u4e00-\u9fff]", s)) >= max(4, len(s) * 0.2)
    clean = lambda s: re.sub(r"\s+", " ", re.sub(r"[`*#>\[\]()]|https?://\S+|/[\w./\u4e00-\u9fff-]{12,}", "", s)).strip()
    if k == "想":
        t = clean(raw)
        return (re.split(r"[。！？\n]", t)[0][:60] + "…") if zh(t) else "在想下一步怎么做"
    if k == "说":
        t = clean(raw)
        return t[:80] + ("…" if len(t) > 80 else "") if t else "交了一段回复"
    m = re.match(r"\[([^]]+)\]\s*", raw)
    tool = (m.group(1) if m else "").lower(); body = raw[m.end():] if m else raw
    def base(p):
        mm = re.findall(r"[^\s'\"{}:,]+\.[A-Za-z0-9]{1,5}", p)
        return os.path.basename(mm[-1]) if mm else os.path.basename(p.strip()) or p
    if tool in ("read", "view_image"):
        return f"看文件「{base(body)}」"
    if tool in ("write",):
        return f"写文件「{base(body)}」"
    if tool in ("edit", "multiedit", "apply_patch"):
        return f"改文件「{base(body)}」"
    b = body
    if zh(b[:60]) and not re.search(r"[/=]|\\b(cd|python3|ffmpeg|node)\\b", b[:60]):   # Claude 的工具调用自带中文说明，直接用
        return clean(b)[:60]
    if "豆包遥控" in b:
        mm = re.search(r"豆包遥控\.mjs\S*\s+(\S+)\s*\"?([^\"]*)", b)
        if mm and mm.group(1) in DOUBAO_CMD:
            return DOUBAO_CMD[mm.group(1)].format(a=mm.group(2)[:12])
        return "操作豆包"
    if "录窗口" in b:
        return "结束录屏" if ".stop" in b else "开始录豆包窗口"
    if "假光标" in b:
        return "移动画面里的假光标"
    if "agentbus" in b:
        mm = re.search(r"agentbus\s+ask\s+(\w+)", b)
        return f"给 {mm.group(1)} 派活" if mm else "看协作总线"
    if "lark-cli" in b:
        return "读写飞书表格 / 文档"
    if "search.py" in b:
        return "在表情包库里搜表情包"
    if re.search(r"ffmpeg|ffprobe", b):
        if "gblur" in b or "boxblur" in b: return "给视频打码"
        if "ebur128" in b or "volumedetect" in b or "loudnorm" in b: return "检查 / 调整音量"
        if "-frames:v" in b or "fps=" in b: return "从视频里截图检查"
        if "ffprobe" in b and "ffmpeg" not in b: return "查看视频时长和尺寸"
        return "剪辑 / 处理视频"
    if tool in ("sleep", "wait") or b.startswith('{"duration'):
        return "等一会儿再看结果"
    if "generated_images" in b:
        return "保存刚生成的图片"
    if re.search(r"imagegen|image_gen|生图", b, re.I):
        return "生成图片"
    mm = re.search(r"python3\s+(?:-\S+\s+)*(\S+\.py)", b)
    if mm:
        return f"运行脚本「{base(mm.group(1))}」"
    if re.search(r"\bswiftc?\b", b): return "编译一个小工具"
    if re.search(r"\bcurl\b|fetch\(", b): return "联网查询 / 检查服务"
    if re.search(r"\b(cp|mv|mkdir|rm)\b", b): return "整理文件"
    if re.search(r"\b(cat|head|tail|sed|grep|ls|find|wc)\b", b): return "查看文件内容"
    if re.search(r"cua\.|click|screenshot", b, re.I): return "操作 / 查看页面"
    if tool in ("wait",): return "等待结果"
    EN = [("render", "出片 / 渲染视频"), ("dispatch", "派活给别的 AI"), ("measure", "测量"), ("ocr", "识别画面里的文字"),
          ("mask", "打码"), ("package", "打包素材"), ("backfill", "回填飞书"), ("upload", "上传文件"), ("download", "下载文件"),
          ("fix", "修改"), ("add", "新增内容"), ("write", "写文件"), ("create", "新建"), ("update", "更新"), ("record", "记录"),
          ("test", "测试"), ("check", "检查"), ("inspect", "检查"), ("verify", "核对"), ("read", "查看"), ("show", "查看"),
          ("list", "列出"), ("find", "查找"), ("search", "搜索"), ("count", "统计"), ("run", "运行"), ("build", "制作"),
          ("sample", "抽帧检查"), ("extract", "提取"), ("compare", "对比"), ("move", "移动文件"), ("copy", "复制文件")]
    low = b.lower()
    for en, cn in EN:
        if re.match(rf"\s*{en}", low):
            return cn
    return "执行一条命令"


def newest(pattern):
    fs = presence.listed(H(pattern))
    return fs[0][1] if fs else None


def tail_lines(path, nbytes=400_000):
    with open(path, "rb") as f:
        f.seek(0, 2); size = f.tell(); f.seek(max(0, size - nbytes))
        data = f.read().decode("utf-8", "ignore")
    lines = data.splitlines()
    return lines[1:] if size > nbytes else lines


def iso_ts(s):
    """ISO 时间 → 时间戳。带 Z / +08:00 就按它算；不带的按 UTC（各家 agent 日志写的都是 UTC）。不受夏令时影响。"""
    import datetime as _dt
    try:
        if not s:
            return None
        s = str(s).strip().replace("Z", "+00:00")
        s = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], s, count=1)  # 小数秒统一成 6 位（Python 3.9 只认 3 或 6 位）
        d = _dt.datetime.fromisoformat(s)
        return (d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)).timestamp()
    except ValueError:
        return None


def acts_zcode():
    f = newest("~/.zcode/cli/rollout/model-io-*.jsonl")
    out = []
    if not f:
        return out
    return list(_zcode_log(f, presence.file_key(Path(f))))


@lru_cache(maxsize=3)
def _zcode_log(f, version):
    out = []
    for l in tail_lines(f, 2_000_000)[-40:]:
        try:
            d = json.loads(l)
        except json.JSONDecodeError:
            continue
        r = d.get("response") or {}
        t = iso_ts(d.get("completedAt"))
        for c in r.get("toolCalls") or []:
            i = c.get("input") or {}
            out.append((t, "做", f"[{c.get('name')}] " + short(i.get("description") or i.get("command") or i.get("file_path") or "")))
        if r.get("text"):
            out.append((t, "说", short(r["text"])))
    return out


def acts_codex():
    f = next((p for p in _recent_files("~/.codex/sessions/*/*/*/*.jsonl", 7*86400)
              if not _background_codex(_codex_head(p))), None)
    if not f:
        return []
    return list(_codex_log(f, presence.file_key(Path(f))))


@lru_cache(maxsize=2)
def _codex_log(f, version):
    out = []
    for l in tail_lines(f):
        try:
            d = json.loads(l)
        except json.JSONDecodeError:
            continue
        p = d.get("payload") or {}
        t = iso_ts(d.get("timestamp"))
        if d.get("type") != "response_item":
            continue
        if p.get("type") == "message" and p.get("role") == "assistant":
            for c in p.get("content") or []:
                if c.get("text"):
                    out.append((t, "说", short(c["text"])))
        elif p.get("type") in ("function_call", "custom_tool_call"):
            out.append((t, "做", f"[{p.get('name')}] " + short(p.get("arguments") or p.get("input"), 8192)))
        elif p.get("type") == "reasoning":
            for s in p.get("summary") or []:
                if s.get("text"):
                    out.append((t, "想", short(s["text"])))
    return out


def acts_opencode():
    db = Path.home() / presence.OC
    if not db.is_file():
        return []
    version = (presence.file_key(db), presence.file_key(Path(str(db) + "-wal")))
    return list(presence.unchanged("acts_opencode", (str(db), version), lambda: _oc_log(db), keep=30))


def _oc_log(db):
    with closing(presence.connect(db)) as con:
        out = []
        tables = {x[0] for x in con.execute("select name from sqlite_master where type='table'")}
        # 2.x 新库的 session_message.content 可以是空数组。动作独立写入 session_part。
        # 取有序追加的有限尾部，再按更新时间合并。不要扫描几百 MB 的旧 part 表。
        for table in ("session_part", "session_message", "part"):
            if table not in tables:
                continue
            where = "where type='assistant'" if table=="session_message" else ""
            for stamp,raw in con.execute(f"select time_updated,data from {table} {where} order by rowid desc limit 36"):
                try:
                    obj=json.loads(raw)
                    items=obj.get("content",[]) if table=="session_message" else [obj]
                    for item in reversed(items):
                        if not isinstance(item,dict): continue
                        kind=item.get("type")
                        if kind=="tool":
                            args=(item.get("state") or {}).get("input") or {}
                            detail=(args.get("description") or args.get("command") or args.get("filePath") or args) if isinstance(args,dict) else args
                            out.append((stamp/1000, "做", f"[{item.get('name') or item.get('tool')}] "+short(detail)))
                        elif kind in ("text","reasoning") and item.get("text"):
                            out.append((stamp/1000,"说" if kind=="text" else "想",short(item["text"])))
                except (ValueError,TypeError,AttributeError):
                    continue
                if len(out)>=30: break
            if len(out)>=30: break
        return sorted(dict.fromkeys(reversed(out)),key=lambda x:x[0])[-30:]


AG_ROOTS = ("~/.gemini/antigravity", "~/.gemini/antigravity-cli")  # 反重力桌面 / 命令行 agy 的数据目录
AG_TRANSCRIPT = "/brain/*/.system_generated/logs/transcript.jsonl"  # 一个对话一份，一步一行（追加写）


def acts_antigravity():
    """反重力最近动过的那个对话：PLANNER_RESPONSE 一步里有思考（thinking）、工具调用（tool_calls）、回复（content）。"""
    fs = [f for r in AG_ROOTS for f in _recent_files(r + AG_TRANSCRIPT, 30 * 60)]
    f = max(fs, key=os.path.getmtime) if fs else None
    if not f:
        return []
    return list(_ag_log(f, presence.file_key(Path(f))))


@lru_cache(maxsize=2)
def _ag_log(f, version):
    out = []
    for l in tail_lines(f, 400_000)[-60:]:
        try:
            d = json.loads(l)
        except json.JSONDecodeError:
            continue
        if d.get("type") != "PLANNER_RESPONSE":
            continue
        t = iso_ts(d.get("created_at"))
        if d.get("thinking"):
            out.append((t, "想", short(d["thinking"])))
        for c in d.get("tool_calls") or []:
            i = c.get("args") or {}
            i = {k: (v.strip('"') if isinstance(v, str) else v) for k, v in i.items()} if isinstance(i, dict) else {}
            out.append((t, "做", f"[{c.get('name')}] " + short(i.get("CommandLine") or i.get("Path") or i.get("AbsolutePath") or i.get("TargetFile") or i)))
        if d.get("content"):
            out.append((t, "说", short(d["content"])))
    return out


SOURCES = {"zcode": acts_zcode, "codex": acts_codex, "opencode": acts_opencode, "antigravity": acts_antigravity}


_summed = {}  # 每位队员上一次的动作和写好的短句：没有新动作就不重写


def recent(kind, n=12):
    fn = SOURCES.get(kind)
    if not fn:
        return []
    try:
        acts = [x for x in fn() if x[0]][-n:]
    except Exception:  # 解析失败不是一条新动作，不能因此点亮工作绿圈
        return []
    if _summed.get(kind, (None,))[0] == acts:
        return [dict(x) for x in _summed[kind][1]]
    import worktext
    def summary(k, x):
        if k == "做":
            return worktext.action(x) or plain(k, x)
        if k == "说":
            return short(worktext.redact(x), 400)
        return plain(k, x)
    out = [{"ts": t, "t": time.strftime("%H:%M:%S", time.localtime(t)), "k": k, "plain": summary(k, x)} for t, k, x in acts][::-1]
    _summed[kind] = (acts, out)
    return [dict(x) for x in out]


# ---------- 在不在一轮对话里（直接用 agent 时也能认出“在干活”，不靠派活记录）----------
# 只看日志里的动作时间，模型长时间思考、生图、跑长命令时会几分钟不写日志，被误判成“休息”；
# 所以再看它自己记的“这一轮开始了 / 结束了”。
def _recent_files(pattern, within):
    now = time.time()
    return [f for m, f in presence.listed(H(pattern))[:6] if now - m < within]


_heads = {}  # 首行写完就不会再变


def _codex_head(f):
    try:
        key = (str(f), os.stat(f).st_ino)
    except OSError:
        return {}
    if key not in _heads:
        head = _codex_first(f)
        if not head.get("id"):
            return head
        if len(_heads) > 400:
            _heads.clear()
        _heads[key] = head
    return _heads[key]


def _codex_first(f):
    try:
        with open(f, encoding="utf-8", errors="ignore") as fh:
            p = (json.loads(fh.readline(1024*1024)) or {}).get("payload") or {}
        return p if isinstance(p,dict) else {}
    except (OSError, json.JSONDecodeError, AttributeError):
        return {}


def _background_codex(head):
    """旧版 app-server 同样标为 vscode。后台执行器和原生子对话都不是桌面主位。"""
    source = head.get("source")
    origin = str(head.get("originator") or "").casefold()
    return (origin in {"agentbus","agentbus_worker","codex_exec"} or
            isinstance(source, dict) or source in ("exec","subagent","subAgent"))


@lru_cache(maxsize=64)
def _codex_turn(f, version):
    head = _codex_head(f)
    source = head.get("source")
    if _background_codex(head):
        return None
    origin=(head.get("originator") or "").lower()
    via="desktop" if "desktop" in origin or source=="vscode" else "cli" if source in ("cli","tui") or "cli" in origin else "unknown"
    # 完整的事件行才算。工具结果里引用的 task_started 不计入。
    last=None
    with open(f,"rb") as fh:
        fh.seek(max(0,version[1]-8*1024*1024))
        for line in fh:
            if not line.endswith(b"\n") or b"event_msg" not in line[:160]:continue
            if b"task_" not in line[:256] and b"turn_aborted" not in line[:256]:continue
            try:
                ev=json.loads(line)
                if ev.get("type")!="event_msg":continue
                k=ev["payload"]["type"]
                if k in ("task_started","task_complete","turn_aborted"):last=k
            except (ValueError,KeyError,TypeError,AttributeError):continue
    cwd=head.get("cwd") or ""
    thread=head.get("id") or os.path.basename(f)[-41:-6]
    return last, {"agent":"codex","conv":thread[:12],"thread":thread,
           "title":os.path.basename(cwd.rstrip("/")) or "GPT","cwd":cwd,"t":version[2]/1e9,"via":via}


def sessions_codex(status=None):
    out=[]
    known=False
    for p in presence.recent_paths(Path.home(),".codex/sessions/*/*/*/*.jsonl",1800,24):
        try:
            last=_codex_turn(str(p),presence.file_key(p))
            if last and last[0]:
                known=True
                if last[0]=="task_started":out.append(last[1])
        except (OSError,ValueError,TypeError,AttributeError):continue
    if status is not None and known:
        status["codex"]={x["via"] for x in out}
    return out


def _etime(s):
    d, _, rest = s.strip().rpartition("-")
    parts = [int(x) for x in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return (int(d) if d else 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


SESSIONS = {"codex": sessions_codex}


def live_sessions(kinds=("codex",), *, status=None):
    out = []
    for k in kinds:
        if k=="claude":
            continue
        try:
            out += SESSIONS[k](status) if k=="codex" and status is not None else SESSIONS[k]()
        except Exception:
            pass
    return out


def live_codex():
    return bool(sessions_codex())


def live_antigravity():
    """反重力有对话在一轮中间（含等后台任务、报错后自动重试），判断和悬浮窗的客户端识别是同一份。"""
    for r in AG_ROOTS:
        for f in _recent_files(r + AG_TRANSCRIPT, presence.AG_WAIT):
            try:
                f = Path(f)
                if (presence.gemini_until(f, presence.file_key(f)) or 0) > time.time():
                    return True
            except (OSError, ValueError, TypeError, AttributeError):
                pass
    return False


LIVE = {"codex": live_codex, "antigravity": live_antigravity}


def live(kind, acts=None):
    """这个 agent 现在是不是在一轮对话中间（在干活）。没有轮次标记的看最近 90 秒有没有动作。"""
    fn = LIVE.get(kind)
    try:
        if fn:
            return fn()
    except Exception:
        return False
    return bool(acts) and time.time() - acts[0]["ts"] < 90


# ---------- 新开的对话：被动检测（不靠 agent 自己报到），悬浮窗据此问主人要不要接入 ----------
# 每个函数返回最近 within 秒内**开始**的对话：{agent, conv（完整 id）, cwd, t（开始时间）, first（第一句话）}。
# agentbus 派活起的会话（队员）要排除掉，它们不是主人开的窗口。

def starts_codex(within):
    out = []
    for f in _recent_files("~/.codex/sessions/*/*/*/*.jsonl", within):
        head = _codex_head(f)
        if not head.get("id") or _background_codex(head):
            continue
        t = iso_ts(head.get("timestamp")) or os.path.getctime(f)
        out.append({"agent": "codex", "conv": head["id"], "cwd": head.get("cwd") or "", "t": t})
    return out


def _ro(path):
    """只读打开别家的 SQLite（不加锁、不改 journal 模式）；打不开返回 None，下一轮再试。"""
    import sqlite3
    p = H(path)
    if not os.path.exists(p):
        return None
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=1)
        con.execute("PRAGMA query_only=1")
        return con
    except sqlite3.Error:
        return None


def starts_zcode(within):
    """ZCode 桌面和命令行共用 ~/.zcode/cli/db/db.sqlite：session 一行一个对话；parent_id 有值的是子任务。"""
    con = _ro("~/.zcode/cli/db/db.sqlite")
    if not con:
        return []
    out = []
    try:
        since = (time.time() - within) * 1000
        for sid, t, cwd in con.execute("SELECT id, time_created, directory FROM session WHERE time_created >= ? AND parent_id IS NULL"
                                       " AND time_deleted IS NULL ORDER BY time_created", (since,)):
            first = con.execute("""SELECT json_extract(p.data, '$.text') FROM message m JOIN part p ON p.message_id=m.id
                WHERE m.session_id=? AND json_extract(m.data, '$.role')='user' AND json_extract(p.data, '$.type')='text'
                  AND COALESCE(json_extract(p.data, '$.synthetic'), 0)=0
                ORDER BY m.sequence, m.time_created, p.id LIMIT 1""", (sid,)).fetchone()
            out.append({"agent": "zcode", "conv": sid, "cwd": cwd or "", "t": t / 1000, "first": first[0] if first else None})
    except Exception:
        pass
    finally:
        con.close()
    return out


def starts_opencode(within):
    """OpenCode 2.x 用 session_v2 / session_message；老版本退回 session 表。parent_id / fork 的是子会话，不问。"""
    con = _ro("~/.local/share/opencode/opencode.db")
    if not con:
        return []
    out = []
    since = (time.time() - within) * 1000
    try:
        rows = con.execute("""SELECT s.id, s.time_created, s.directory,
                (SELECT json_extract(m.data, '$.text') FROM session_message m WHERE m.session_id=s.id AND m.type='user' ORDER BY m.seq LIMIT 1)
            FROM session_v2 s WHERE s.time_created >= ? AND s.parent_id IS NULL AND s.fork_session_id IS NULL""", (since,)).fetchall()
    except Exception:
        try:
            rows = con.execute("""SELECT s.id, s.time_created, s.directory,
                    (SELECT json_extract(p.data, '$.text') FROM message m JOIN part p ON p.message_id=m.id
                     WHERE m.session_id=s.id AND json_extract(m.data, '$.role')='user' AND json_extract(p.data, '$.type')='text'
                     ORDER BY m.time_created LIMIT 1)
                FROM session s WHERE s.time_created >= ? AND s.parent_id IS NULL""", (since,)).fetchall()
        except Exception:
            rows = []
    finally:
        con.close()
    return [{"agent": "opencode", "conv": sid, "cwd": cwd or "", "t": t / 1000, "first": first} for sid, t, cwd, first in rows]


def starts_antigravity(within):
    """反重力（桌面 ~/.gemini/antigravity、命令行 agy ~/.gemini/antigravity-cli）：conversations/<UUID>.db 一个对话。
    它的库普通只读打不开，所以不碰库：按新出现的文件找对话，第一句从 brain/<UUID>/…/transcript.jsonl 里读 <USER_REQUEST>。"""
    out = []
    for root in AG_ROOTS:
        for f in _recent_files(root + "/conversations/*.db", within):
            try:
                st = os.stat(f)
            except OSError:
                continue
            uid = os.path.basename(f)[:-3]
            first, helper = None, False
            tr = H(f"{root}/brain/{uid}/.system_generated/logs/transcript.jsonl")
            try:  # 主人开的对话第一步一定是主人的输入（USER_EXPLICIT）；反重力自己起的子对话（比如 Browser Viewer）第一步是系统消息
                with open(tr, encoding="utf-8", errors="ignore") as fh:
                    l = fh.readline()
                    if l:
                        d0 = json.loads(l)
                        if d0.get("type") != "USER_INPUT" or d0.get("source") != "USER_EXPLICIT":
                            helper = True
                        else:
                            m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", d0.get("content") or "", re.S)
                            first = m.group(1) if m else ""
            except (OSError, ValueError):
                pass
            if helper:
                continue
            out.append({"agent": "gemini", "name": "Antigravity", "conv": uid, "cwd": "", "t": getattr(st, "st_birthtime", st.st_ctime), "first": first,
                        "desktop": root == AG_ROOTS[0]})  # 派活只走命令行 agy，桌面目录里的一定是主人自己开的
    return out


def starts_workbuddy(within):
    """WorkBuddy 桌面：~/.workbuddy/workbuddy.db 的 sessions；后台自动化、云端同步的不问。第一句在 projects/*/<id>.jsonl 的 <user_query>。"""
    con = _ro("~/.workbuddy/workbuddy.db")
    if not con:
        return []
    out = []
    try:
        rows = con.execute("""SELECT id, cwd, created_at FROM sessions WHERE created_at >= ? AND deleted_at IS NULL
            AND COALESCE(is_background_automation, 0)=0 AND COALESCE(transport, 'local')='local'""", ((time.time() - within) * 1000,)).fetchall()
    except Exception:
        rows = []
    finally:
        con.close()
    for sid, cwd, t in rows:
        first = None
        for f in glob.glob(H(f"~/.workbuddy/projects/*/{sid}.jsonl"))[:1]:
            try:
                with open(f, encoding="utf-8", errors="ignore") as fh:
                    for _ in range(30):
                        l = fh.readline()
                        if not l:
                            break
                        m = re.search(r"<user_query>(.*?)</user_query>", l, re.S)
                        if m:
                            first = json.loads('"' + m.group(1).replace('"', '\\"') + '"') if "\\" in m.group(1) else m.group(1)
                            break
            except (OSError, ValueError):
                pass
        out.append({"agent": "codebuddy", "name": "WorkBuddy", "conv": sid, "cwd": cwd or "", "t": t / 1000, "first": first})
    return out


STARTS = {"codex": starts_codex, "zcode": starts_zcode, "opencode": starts_opencode,
          "antigravity": starts_antigravity, "workbuddy": starts_workbuddy}

# agentbus 自己派的活：提示词开头是固定模板（core/agentbus.py build_prompt），群聊、聊天室也有固定开头
_DISPATCH = re.compile(r"^\s*(# 你是 .{1,40}在「.*」项目里接活|你在 agentbus 的群聊|【agentbus )")


def _dispatched_ids():
    """派活记录里出现过的会话 id（各项目 bus/sessions.json 的值）。"""
    ids = set()
    try:
        from config import projects, HOME as _HOME
        buses = [p.get("bus") for p in projects().values() if isinstance(p, dict)] + [str(_HOME / "general")]
        for b in buses:
            try:
                ids.update(v for v in json.load(open(os.path.join(b, "sessions.json"))).values() if isinstance(v, str))
            except (OSError, ValueError):
                pass
    except Exception:
        pass
    return ids


def _dispatch_windows():
    """agentbus 派活的开工时刻：在跑的 + 最近 15 分钟收尾的。[(队员底子, 开工时间, 项目文件夹)]。
    派活起的会话 id 要等收尾才写进 sessions.json，运行期间靠“同一个队员、开工那几十秒里新开的对话”认出来。"""
    out = []
    try:
        from config import HOME as _H, LEDGER, agents_dict, projects
        ags, ps, now = agents_dict(), projects(), time.time()
        recs = []
        for f in (_H / "running").glob("*.json"):
            try:
                recs.append(json.load(open(f)))
            except (OSError, ValueError):
                pass
        try:
            with open(LEDGER, "rb") as fh:  # 只看账本末尾
                fh.seek(max(0, os.path.getsize(LEDGER) - 200_000))
                for line in fh.read().decode("utf-8", "ignore").splitlines()[1:]:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if r.get("start") and now - (r.get("end") or r["start"]) < 900:
                        recs.append(r)
        except OSError:
            pass
        for r in recs:
            a = ags.get(r.get("agent")) or {}
            base = a.get("clone_of") or r.get("agent")
            root = (ps.get(r.get("project")) or {}).get("root") if isinstance(ps.get(r.get("project")), dict) else None
            for t in (r.get("start"), r.get("retry_t")):
                if t:
                    out.append((base, float(t), root))
    except Exception:
        pass
    return out


def _from_dispatch(x, wins):
    for base, t0, root in wins:
        if base == x.get("agent") and t0 - 5 <= x["t"] <= t0 + 45:
            if not root or not x.get("cwd") or os.path.realpath(x["cwd"]) == os.path.realpath(root):
                return True
    return False


def new_conversations(within=600):
    """各家新开的对话，去掉 agentbus 派活起的。first=None 表示第一句还没落盘（调用方先等等再问）。"""
    out, mine, wins = [], None, []
    for k, fn in STARTS.items():
        if k == "claude":
            continue
        try:
            for x in fn(within):
                if time.time() - x["t"] >= within:
                    continue
                if x.get("first") and _DISPATCH.search(x["first"]):
                    continue
                if mine is None:
                    mine, wins = _dispatched_ids(), _dispatch_windows()
                if x["conv"] in mine or (k!="codex" and not x.get("desktop") and _from_dispatch(x, wins)):
                    continue
                out.append(x)
        except Exception:
            pass
    return out



# 看对话记录里真的用过 agentbus：调过 agentbus 的工具 / 跑过 agentbus 命令，或者主人自己在对话里说了“agentbus”。
# 派活起的 Codex 会话是队员，不算窗口。每个文件只往后读新增的部分，结果存在 ~/.agentbus/buswin.json。
BUSWIN_CACHE = os.path.join(os.environ.get("AGENTBUS_HOME") or os.path.expanduser("~/.agentbus"), "buswin.json")
_bw = None


# 真的用过 agentbus：调过 agentbus 的 MCP 工具，或者执行过 agentbus 命令（ask / wait / news / post / hello…）。
# 只是聊到 agentbus、窗口名里带 agentbus、读 agentbus 的代码都不算。
_CLI = re.compile(r"(?:^|[\s;&|(\"'`])(?:~/\.local/bin/)?agentbus\s+(?:-p\s+\S+\s+)?(?:ask|wait|news|post|inbox|hello|who|quota|bill|batch|status|hook|move|assign|suggest|lesson)\b")


def _bus_hit(kind, line):
    if "agentbus" not in line:
        return False
    if kind == "claude":
        if '"type":"tool_use"' not in line:
            return False
        if '"name":"mcp__agentbus__' in line:
            return True
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            return False
        for c in (d.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Bash" and _CLI.search(str((c.get("input") or {}).get("command", ""))):
                return True
        return False
    if '"custom_tool_call"' not in line and '"type":"function_call"' not in line:
        return False
    try:
        p = (json.loads(line).get("payload") or {})
    except json.JSONDecodeError:
        return False
    body = str(p.get("input") or p.get("arguments") or "")
    if "agentbus_" in str(p.get("name") or "") or "mcp__agentbus__" in body:  # MCP 工具（GPT 也会在 exec 的代码里调 tools.mcp__agentbus__…）
        return True
    return bool(_CLI.search(body))


def bus_windows(days=7):
    """[(agent, conv12, cwd, mtime)]：近几天接入过 agentbus 的 Claude / GPT 对话窗口。"""
    global _bw
    migrated = False
    if _bw is None:
        try:
            with open(BUSWIN_CACHE) as cache:
                _bw = json.load(cache)
        except (OSError, json.JSONDecodeError):
            _bw = {}
        if _bw.get("_v") == 3:
            # 只迁移当前原生目录的有效记录，不按历史缓存里的路径访问文件。
            _bw["_v"] = 4
            migrated = True
        if _bw.get("_v") != 4:
            _bw = {"_v": 4}
    now, changed, out = time.time(), migrated, []
    for kind, pattern in (("codex", "~/.codex/sessions/*/*/*/*.jsonl"),):
        for f in glob.glob(H(pattern)):
            try:
                st = os.stat(f)
            except OSError:
                continue
            if now - st.st_mtime > days * 86400:
                continue
            c = _bw.get(f) or {"off": 0, "hit": False, "skip": False, "conv": None, "cwd": None}
            if migrated and c.get("off") and not c.get("skip") and _background_codex(_codex_head(f)):
                c.update(skip=True,hit=False)
            if not c["hit"] and not c["skip"] and st.st_size > c["off"]:
                with open(f, "rb") as fh:
                    if c["off"] == 0 and kind == "codex":
                        head = _codex_head(f)
                        if not head:
                            continue  # 写入中的首行下次再看，不能把它当作主位
                        if _background_codex(head):
                            c["skip"] = True
                        c["conv"], c["cwd"] = (head.get("id") or "")[:12], head.get("cwd")
                        fh.seek(0)
                    if kind == "claude":
                        c["conv"] = os.path.basename(f)[:12]
                    fh.seek(c["off"])
                    # 按完整记录推进字节偏移。未写完的尾行留给下一轮，不复制整份日志。
                    while not c["skip"] and c["off"] < st.st_size:
                        raw = fh.readline()
                        if not raw.endswith(b"\n"):
                            break
                        c["off"] = fh.tell()
                        need_cwd = kind == "claude" and c["cwd"] is None
                        if not need_cwd and b"agentbus" not in raw:
                            continue
                        line = raw.decode("utf-8", "ignore")
                        if need_cwd:
                            m = re.search(r'"cwd":"([^"]*)"', line)
                            c["cwd"] = m.group(1) if m else None
                        if _bus_hit(kind, line):
                            c["hit"] = True
                            break
                _bw[f] = c
                changed = True
            if c.get("hit") and not c.get("skip"):
                out.append((kind, c["conv"], c.get("cwd"), st.st_mtime))
    if changed:
        _bw = {k: v for k, v in _bw.items() if k == "_v" or os.path.exists(k)}
        tmp = BUSWIN_CACHE + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(_bw, fh)
        os.replace(tmp, BUSWIN_CACHE)
    return out
