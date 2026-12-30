"""API 队员：不用装任何命令行工具，直接拿钱包里的账户调模型干活。

一个很小的 agent 循环：模型可以列目录、读文件、写文件（只限项目文件夹），最多 30 轮。
适合文案、改稿、翻译、总结、审稿这类文字活；不能操控电脑、不能上网。
项目在 projects.json 里开了 scripts 白名单的，还能用 run_script 跑项目 `工具/` 里登记过的固定脚本（照 SOP 跑的活）：
  "scripts": ["工具/审核意见/", "工具/录屏/剪气口.py"]   # 以 / 结尾 = 整个文件夹；默认没有 = 关闭
  "script_timeout": 600                               # 单次脚本超时（秒），可省
会话存在 ~/.agentbus/api-sessions/<会话>.json，下次派活能续上。
"""
import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import wallet
from config import HOME, projects

SESS = HOME / "api-sessions"
MAX_STEPS = 30
MAX_READ = 60_000
SCRIPT_DIR = "工具"          # 脚本只能在项目根目录的这个文件夹里
SCRIPT_TIMEOUT = 600
RUNNERS = {".py": "python3", ".sh": "sh"}
SHELL_CHARS = set("|&;<>`$\n")

TOOLS = [
    {"type": "function", "function": {"name": "list_dir", "description": "列出项目里某个文件夹的内容（路径相对项目根目录，空字符串 = 根目录）",
                                      "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "read_file", "description": "读项目里的一个文本文件（相对路径）。很长的文件用 offset 分段读",
                                      "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}},
                                                     "required": ["path"]}}},
    {"type": "function", "function": {"name": "write_file", "description": "在项目里写一个文本文件（相对路径，会覆盖同名文件，文件夹不存在会自动建）",
                                      "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                                                     "required": ["path", "content"]}}},
]
RUN_SCRIPT = {"type": "function", "function": {"name": "run_script", "description": "运行项目里登记过的固定脚本（.py 用 python3、.sh 用 sh，工作目录是项目根目录），返回退出码和输出。"
                                          "script 只写脚本的相对路径，参数一个一个放进 args，不要写 python3、管道或重定向",
                                          "parameters": {"type": "object", "properties": {"script": {"type": "string", "description": "比如 工具/审核意见/版本.py"},
                                                                                          "args": {"type": "array", "items": {"type": "string"}}},
                                                         "required": ["script"]}}}
SYSTEM = ("你是 agentbus 里的 API 队员，通过工具读写项目文件夹里的文件来完成任务。"
          "只能用给你的工具；不能运行命令、不能上网、不能操控电脑，需要这些就在最终回复里说明。"
          "做完后直接给出最终回复（不再调用工具）。")
SYSTEM_SCRIPTS = ("你是 agentbus 里的 API 队员，通过工具读写项目文件夹里的文件、运行项目登记过的固定脚本来完成任务。"
                  "可以用 run_script 跑这些脚本（任务书里写的 `python3 工具/….py 参数` 就拆成 script + args 交给它）：{scripts}。"
                  "除此之外不能运行别的命令、不能上网、不能操控电脑，需要这些就在最终回复里说明。"
                  "脚本输出要照实转述，不要编；出错就把报错原文写进最终回复。"
                  "做完后直接给出最终回复（不再调用工具）。")


class ApiError(Exception):
    pass


def _safe(root, rel):
    p = (Path(root) / (rel or "")).resolve()
    r = Path(root).resolve()
    if p != r and r not in p.parents:
        raise ValueError("只能访问项目文件夹里的文件")
    return p


def _project_cfg(root):
    """root 对应的已登记项目设置（没登记就是空的）。"""
    try:
        r = Path(root).resolve()
        return next((p for k, p in projects().items() if not k.startswith("_") and isinstance(p, dict) and p.get("root")
                     and Path(p["root"]).resolve() == r), {})
    except OSError:
        return {}


def allowed_scripts(root):
    """项目白名单里登记的脚本/文件夹（相对路径，只认 工具/ 下面的），默认空 = 不给 run_script。"""
    from config import manifest
    return [s for s in (manifest(root=str(root)).get("可用脚本") or _project_cfg(root).get("scripts") or [])
            if isinstance(s, str) and s.replace("\\", "/").split("/")[0] == SCRIPT_DIR and ".." not in s.split("/")]


def _check_script(root, rel, args):
    """返回 (解释器, 脚本绝对路径, 参数)；不合规就抛 ValueError。"""
    rel = (rel or "").strip()
    head, _, rest = rel.partition(" ")
    if head in RUNNERS.values() and rest.strip():  # 模型常顺手写成 "python3 工具/x.py"
        rel = rest.strip()
    if not rel or rel.startswith(("/", "~")) or "\\" in rel or ".." in rel.split("/") or any(c in SHELL_CHARS or c.isspace() for c in rel):
        raise ValueError(f"script 只能写 {SCRIPT_DIR}/ 下脚本的相对路径（不带 python3、空格、管道、重定向、..）")
    if not isinstance(args, list) or not all(isinstance(a, (str, int, float)) for a in args):
        raise ValueError("args 要是字符串列表")
    args = [str(a) for a in args]
    for a in args:
        if any(c in SHELL_CHARS for c in a) or ".." in a.replace("\\", "/").split("/"):
            raise ValueError(f"参数里不能有管道、重定向、换行或 ..：{a}")
    r = Path(root).resolve()
    p = (r / rel).resolve()
    tools = r / SCRIPT_DIR
    if tools not in p.parents:
        raise ValueError(f"只能运行项目 {SCRIPT_DIR}/ 里的脚本")
    if p.suffix not in RUNNERS:
        raise ValueError("只能运行 .py 或 .sh 脚本")
    ok = []
    for s in allowed_scripts(root):
        w = (r / s).resolve()
        if tools in (w, *w.parents) and (p == w or (s.endswith("/") and w in p.parents)):
            ok.append(s)
    if not ok:
        raise ValueError(f"{rel} 不在本项目的脚本白名单里（{'、'.join(allowed_scripts(root)) or '白名单为空'}）")
    if not p.is_file():
        raise ValueError(f"没有这个脚本：{rel}")
    return RUNNERS[p.suffix], p, args


def run_script(root, rel, args=None, timeout=None):
    """跑一个白名单脚本，返回 (给模型看的结果, 日志记录)。"""
    t0 = time.time()
    rec = {"run_script": rel, "args": args or []}
    try:
        runner, p, args = _check_script(root, rel, args or [])
    except ValueError as e:
        rec.update(ok=False, error=str(e))
        return f"拒绝运行：{e}", rec
    limit = timeout or int(_project_cfg(root).get("script_timeout") or SCRIPT_TIMEOUT)
    try:
        r = subprocess.run([runner, str(p), *args], cwd=str(Path(root).resolve()), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace", timeout=limit)
        out = f"退出码 {r.returncode}\n{r.stdout}" + (f"\n[stderr]\n{r.stderr}" if r.stderr.strip() else "")
        rec.update(ok=r.returncode == 0, code=r.returncode)
    except subprocess.TimeoutExpired as e:
        tail = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        out = f"超时（{limit} 秒），已停止\n{tail}"
        rec.update(ok=False, error="timeout")
    rec["secs"] = round(time.time() - t0, 1)
    if len(out) > MAX_READ:
        out = out[:MAX_READ // 2] + f"\n\n……（输出太长，中间省略 {len(out) - MAX_READ} 字）……\n\n" + out[-MAX_READ // 2:]
    return out, rec


def _tool(root, name, args, bus=None, me="", calls=None):
    try:
        if name == "run_script":
            out, rec = run_script(root, args.get("script", ""), args.get("args") or [])
            if calls is not None:
                calls.append(rec)
            return out
        if name == "list_dir":
            p = _safe(root, args.get("path", ""))
            items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name))[:300]
            return "\n".join(("📁 " if x.is_dir() else "") + x.name for x in items if not x.name.startswith(".")) or "（空）"
        if name == "read_file":
            p = _safe(root, args["path"])
            t = p.read_text("utf-8", "ignore")
            off = int(args.get("offset") or 0)
            chunk = t[off:off + MAX_READ]
            more = f"\n\n……（还有 {len(t) - off - MAX_READ} 字，用 offset={off + MAX_READ} 接着读）" if len(t) > off + MAX_READ else ""
            return chunk + more
        if name == "write_file":
            p = _safe(root, args["path"])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(args.get("content", ""), "utf-8")
            return f"已写入 {p}（{len(args.get('content', ''))} 字）"
    except Exception as e:
        return f"出错：{e}"
    return "没有这个工具"


def _post(base, key, body, timeout):
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "agentbus"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise ApiError(f"HTTP {e.code}：{e.read().decode('utf-8', 'ignore')[:400]}")


def run(account, model, prompt, root, session=None, effort=None, timeout=600, on_step=None, bus=None, me=""):
    """返回 (回复, 会话 id, 原始记录, token 用量)。"""
    key = wallet.key_of(account)
    acc = wallet.accounts().get(account)
    if not key or not acc:
        raise ApiError(f"钱包里的账户 {account} 读不到 key")
    SESS.mkdir(parents=True, exist_ok=True)
    sid = session or "api-" + uuid.uuid4().hex[:12]
    sf = SESS / f"{sid}.json"
    scripts = allowed_scripts(root)
    system = SYSTEM_SCRIPTS.format(scripts="、".join(scripts)) if scripts else SYSTEM
    msgs = json.loads(sf.read_text("utf-8")) if session and sf.exists() else [{"role": "system", "content": system}]
    if msgs and msgs[0].get("role") == "system":
        msgs[0]["content"] = system  # 续上的会话也按现在的白名单说
    msgs.append({"role": "user", "content": prompt})
    tok = {"input": 0, "output": 0, "cache": 0}
    log = []
    t_end = time.time() + timeout
    text = ""
    for step in range(MAX_STEPS):
        body = {"model": model, "messages": msgs, "tools": TOOLS + ([RUN_SCRIPT] if scripts else [])}
        if effort:
            body["reasoning_effort"] = effort
        res = _post(acc["base"], key, body, max(30, t_end - time.time()))
        u = res.get("usage") or {}
        cached = u.get("prompt_cache_hit_tokens") or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        tok["input"] += (u.get("prompt_tokens") or 0) - cached
        tok["cache"] += cached
        tok["output"] += u.get("completion_tokens") or 0
        m = ((res.get("choices") or [{}])[0]).get("message") or {}
        keep = {"role": "assistant", "content": m.get("content") or ""}
        if m.get("tool_calls"):
            keep["tool_calls"] = m["tool_calls"]
        if m.get("reasoning_content") and m.get("tool_calls"):  # 有的模型要求带回思考内容
            keep["reasoning_content"] = m["reasoning_content"]
        msgs.append(keep)
        log.append({"step": step, "content": keep["content"][:2000], "tools": [c["function"]["name"] for c in m.get("tool_calls") or []]})
        if not m.get("tool_calls"):
            text = keep["content"].strip()
            break
        for c in m["tool_calls"]:
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls = []
            out = _tool(root, c["function"]["name"], args, bus, me, calls)
            log.extend({"step": step, **x} for x in calls)  # 每次跑脚本都记进 run 日志
            if on_step:
                on_step(c["function"]["name"], args.get("path", "") or args.get("script", ""))
            msgs.append({"role": "tool", "tool_call_id": c["id"], "content": out[:MAX_READ]})
        if time.time() > t_end:
            text = "（超时，已停止；可能已经写了一部分文件）"
            break
    else:
        text = text or f"（{MAX_STEPS} 轮还没做完，已停止）"
    # 存会话：工具结果太长的截短，免得越滚越大
    for x in msgs:
        if x.get("role") == "tool" and len(x.get("content", "")) > 4000:
            x["content"] = x["content"][:4000] + "……（已截短）"
    sf.write_text(json.dumps(msgs, ensure_ascii=False), "utf-8")
    return text, sid, "\n".join(json.dumps(x, ensure_ascii=False) for x in log), tok
