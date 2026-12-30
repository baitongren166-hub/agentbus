#!/usr/bin/env python3
"""agentbus：本机 agent 之间派活、传话、记账的小总线。

  agentbus ask codex "任务"            派活给 codex，等它做完，打印回复（同一项目自动接着上次的会话）
       --new 开新会话  --file 任务书  --tag 封面（记到这个岗位下，以后好比较谁干得好）
  agentbus ask 封面 "任务"             不写 agent 写岗位：按偏好自动挑首选的 agent
  agentbus post claude "消息"          给某个 agent 留言（--from 写自己是谁）
  agentbus inbox codex                 看给 codex 的未读留言
  agentbus board [-n 30]               看项目任务板最近记录
  agentbus agents                      列出所有 agent、装没装、在办公室还是休息室
  agentbus who 封面                    这个岗位谁来干（按偏好排）
  agentbus suggest 封面                各 agent 干这类活的历史：次数、用时、花费，给调度做参考
  agentbus assign codex 视觉设计 prefer  给 agent 挂岗位（大类或词条；prefer 首选 / ok 可用 / avoid 不用 / clear 去掉）
  agentbus move zcode lounge           把 agent 挪到休息室（office 办公室）
  agentbus quota                       现在的真实额度：GPT 百分比、DeepSeek 余额
  agentbus bill [--batch 名]           本项目的账单（每个 agent 真实花了多少）
  agentbus batch 项目-1111             设定当前批次，之后派的活都记在这个批次下
  agentbus project list|use 名字|new 名字   项目：每个项目有自己的阵容、职能和项目说明；use 无 = 通用

项目登记在 ~/.agentbus/projects.json：{名字: {"root": 项目目录, "bus": 总线目录}}。
总线目录里放 brief.md（所有 agent 共用的项目说明）、roles/<agent>.md（各自分工）、
board.jsonl（任务板）、sessions.json（各 agent 的会话 id）、runs/（每次派活的完整记录）。
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobguard
import routing
import desk
import streams
import quota  # noqa: E402
from catalog import CATEGORIES, LEVELS  # noqa: E402
from config import (CLAUDE_SEALED, HOME, URL, DISPATCH_RULE, update_json, agents_dict, bill, dispatch_backend, doubao_cli_cmd, installed, ledger_add, ledger_read, load_config,  # noqa: E402
                    load_json, now, project, resolve_tag, save_config, save_json, sealed, set_batch, who)

MAX_DEPTH = 2  # agent 再派活给别的 agent 最多两层，防止互相踢皮球
RUNNING = HOME / "running"


def conv_id():
    """协同会话：哪一个主位窗口在派活。Claude 每个对话有自己的 CLAUDE_CODE_SESSION_ID；
    agentbus 派出去的 agent 再派活时会带上 AGENTBUS_CONV，归到同一个协同会话。"""
    e = os.environ
    return e.get("AGENTBUS_CONV") or e.get("ANTIGRAVITY_CONVERSATION_ID") or e.get("AGY_SESSION_ID") or e.get("CODEX_THREAD_ID") or e.get("CODEX_SESSION_ID") or ""


def sess_key(agent_id, conv):
    # 同一个项目里给同一个 agent 派活，就接着它上次的会话——换主位窗口、换主位都一样（sessions.json 本来就按项目放）。
    # 要不要开新会话由派活的人判断（--new）。飞书话题、聊天室这类独立窗口还是各续各的。
    return f"{agent_id}@{conv[:12]}" if conv and (conv.startswith(("fs-", "chat-")) or _topic_window()) else agent_id


def short_title(task, limit=26):
    """从任务原文提炼一句短标题（悬浮窗胶囊用）：去掉「按附带任务书…」这类开头和 markdown，取第一句，按显示宽度截短（中文算 2）。"""
    import re as _re
    t = str(task or "").strip()
    t = _re.sub(r"^【[^】]{0,40}】", "", t)  # 【agentbus 聊天室 · 频道…】
    t = _re.sub(r"^.{0,24}?(在群里找你|在群里 @ 了你)[：:]\s*", "", t)  # 聊天室派活：标题用消息本身
    t = _re.split(r"\n\s*#|\n\n", t, maxsplit=1)[0]  # 后面附的任务书正文不要
    t = _re.sub(r"^(这是[^：:]{0,20}[：:]\s*)", "", t)
    t = _re.sub(r"^(请|麻烦)?(你)?(按|根据|照)(附带|附件|附上)?(的)?(最新)?(的)?(任务书|说明|要求)(里的要求)?[，,：:、\s]*", "", t)
    t = _re.sub(r"^(帮我|请|麻烦你?)\s*", "", t)
    t = _re.sub(r"[`*#>]+", "", t).replace("\n", " ").strip()
    first = _re.split(r"[。；;！!？?\n]", t, maxsplit=1)[0].strip() or t
    if sum(2 if ord(c) > 0x2e80 else 1 for c in first) > limit:  # 还太长：先试第一个逗号前
        head = _re.split(r"[，,：:]", first, maxsplit=1)[0].strip()
        if sum(2 if ord(c) > 0x2e80 else 1 for c in head) >= 8:
            first = head
    out, w = "", 0
    for c in first:
        w += 2 if ord(c) > 0x2e80 else 1
        if w > limit:
            return out.rstrip("，,、 ") + "…"
        out += c
    return out


def board_add(bus, **rec):
    rec = {"t": now(), **rec}
    with open(bus / "board.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def board_read(bus):
    p = bus / "board.jsonl"
    if not p.exists():
        return []
    out = []
    for l in p.read_text("utf-8").splitlines():
        try:
            out.append(json.loads(l))
        except json.JSONDecodeError:
            pass
    return out


def _read_text(p):
    try:
        return Path(p).read_text("utf-8", "ignore")
    except OSError:
        return ""


def build_prompt(agent, name, root, bus, task, sender, shared_block="", *, batch=None):
    parts = [f"# 你是 {agent}，在「{name}」项目里接活，派活的是 {sender}"]
    for f in (bus / "brief.md", bus / "roles" / f"{agent}.md"):
        if f.exists():
            parts.append(f.read_text("utf-8").strip())
    from config import project_brief
    if pbrief := project_brief(root,agent=agent,batch=batch):
        parts.append(pbrief)
    if shared_block:
        parts.append(shared_block)
    members = agents_dict()
    others = "、".join(a for a, v in members.items() if v.get("run") and not routing.reason(a, agent, members) and not routing.reason(a, sender, members))
    parts.append(f"""## 协作方式
- 项目目录：{root}
- 卡住了、要别人拍板，或者想把一块杂活转给别的 agent：`agentbus ask <agent> "..."`（agent 可选：{others}）
- 派活方式：{DISPATCH_RULE}
- 要用户本人做的事（登录、付款、手机实拍）不要硬做，在最终回复里写清楚
- 文件交付时运行 agentbus submit 相对路径… 登记项目内产物，提交不等于通过验收。\n- 收工前自检：你这单启动过的后台进程（录屏、投屏、转码、预览服务、浏览器、模拟器等）逐个确认已退出，没退的按你启动时记下的进程号停掉；别人的、分不清是谁的不要动。停不掉的在最终回复里写明进程名和进程号
- 最终回复只写：做了什么、产出文件的完整路径、没做完/有疑问的地方。不要客套""")
    parts.append("## 这次的任务\n" + task)
    return "\n\n".join(parts)


def _events(stdout):
    for line in stdout.splitlines():
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def load_json_str(s):
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return {}


def codebuddy_result(stdout):
    from jobs import codebuddy_terminal

    whole = load_json_str(stdout)
    if isinstance(whole, dict) and (whole.get("type") == "result" or "result" in whole):
        return whole
    return codebuddy_terminal(reversed(whole if isinstance(whole, list) else list(_events(stdout))))


class Stalled(Exception):
    """agent 太久没动静（没有新输出、自己的会话日志也不再更新）。"""


# 只在结束时才输出结果的 agent，用它自己的会话日志判断还活着没
# 看门狗只认与派活会话号相符的日志，避免把其他窗口的活动算进来。
ACTIVITY_LOGS = {"zcode": "~/.zcode/cli/rollout/model-io-*.jsonl", "codex": "~/.codex/sessions/*/*/*/rollout-*.jsonl",
                 "agy": "~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript_full.jsonl"}  # 反重力 -p json 跑完才输出，只能看它的会话记录


def watchdog_cfg(kind=None):
    """看门狗的起步时限（分钟）和重试次数。idle_min 可以是一个数，也可以按执行器分：{"default": 10, "agy": 20}。
    这只是起步值：_run 里还会看进程组的 CPU、按这单自己出现过的最长安静间隔往上放宽，不是死线。"""
    w = load_config().get("watchdog") or {}
    idle = w.get("idle_min", 10)
    if isinstance(idle, dict):
        idle = idle.get(kind) or idle.get("default", 10)
    return float(os.environ.get("AGENTBUS_IDLE_MIN") or idle), int(os.environ.get("AGENTBUS_RETRIES") or w.get("retries", 1))


def _group_cpu(pgid):
    """执行器整个进程组累计用了多少 CPU 秒（拿不到就 None）。在跑命令、编译、转码时它会涨，说明没卡死。"""
    if pf_is_win():
        return None
    try:
        out = subprocess.run(["ps", "-A", "-o", "pgid=,time="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    total = 0.0
    for line in out.splitlines():
        parts = line.split()
        if len(parts) != 2 or parts[0] != str(pgid):
            continue
        t = parts[1].replace("-", ":").split(":")  # [[dd-]hh:]mm:ss.xx
        try:
            secs = [float(x) for x in t]
        except ValueError:
            continue
        mult = [1, 60, 3600, 86400]
        total += sum(v * mult[i] for i, v in enumerate(reversed(secs)))
    return total


PEEK_MAX = 256 * 1024  # 报错指纹每轮最多读这么多新输出


def _peek(f, path, offset, size):
    """读执行器正在写的输出文件里 offset 起的新内容，不动它的写入位置（执行器和这里共用同一个打开的文件）。
    Windows 没有 pread：有路径的另开一个只读句柄读，没路径的（临时文件）就不读。"""
    size = min(size, PEEK_MAX)
    if hasattr(os, "pread"):
        return os.pread(f.fileno(), size, offset)
    if not path:
        return b""
    with open(path, "rb") as g:
        g.seek(offset)
        return g.read(size)


def _own_log_probe(kind, session, env=None):
    """返回一个函数：这次派活自己的会话日志最近一次更新的时间（没有就 0）。"""
    import glob
    pattern = ACTIVITY_LOGS.get(kind)
    if kind == "codex" and (env or {}).get("CODEX_HOME"):
        pattern = os.path.join(glob.escape(env["CODEX_HOME"]),"sessions","*","*","*","rollout-*.jsonl")
    if not pattern or not session:
        none = lambda: 0  # noqa: E731
        none.mine = set()
        return none
    mine = set()

    def probe():
        latest = 0
        for f in glob.glob(os.path.expanduser(pattern)):
            path = Path(f)
            if session not in path.parts and path.stem not in (session, "model-io-" + session) and not (
                kind == "codex" and path.stem.endswith("-" + session)
            ):
                continue
            try:
                latest = max(latest, path.stat().st_mtime)
            except OSError:
                continue
            mine.add(f)
        return latest
    probe.mine = mine
    return probe


def pf_is_win():
    import pf
    return pf.IS_WIN


class _NoStart(Exception):
    """排完队发现不能开工（比如额度用完会扣付费 credits）：不跑，直接收尾写回复。"""


class DispatchBlocked(Exception):
    def __init__(self, code, detail="", session=None):
        super().__init__(detail)
        self.code = code
        self.session = session


def cli_result(result, kind=None):
    """认证失败有时也会返回退出码 0（例如 CodeBuddy）。"""
    stdout = result.stdout.strip()
    error_result = codebuddy_result(stdout) if kind == "codebuddy" else (load_json_str(stdout) if '"is_error"' in stdout else {})
    if result.returncode or not stdout or (isinstance(error_result, dict) and error_result.get("is_error") is True):
        output = str(error_result.get("result") or error_result.get("error") or "") if kind == "codebuddy" and error_result else stdout
        detail = "\n".join(s for s in (result.stderr.strip(), output) if s)
        if re.search(r"not logged in|not signed in|login[_ ](?:is )?required|authentication (?:required|failed)|"
                     r"please (?:log in|login|sign in|use /login)|(?:请先|尚未|未)登录|invalid_grant", detail, re.I):
            raise DispatchBlocked("cli_login", detail[:800])
        if result.returncode in (126, 127) and re.search(r"command not found|exec format error|no such file or directory", result.stderr, re.I):
            raise DispatchBlocked("cli_unavailable", result.stderr.strip()[:800])
    return result


_CUR = {}  # 这次派活的 running 记录路径（_run 往里登记执行器进程）


def _topic_window():
    return bool(os.environ.get("AGENTBUS_WINDOW") and os.environ.get("AGENTBUS_FEISHU"))


def _remember_session(path, key, sid):
    update_json(path, lambda sessions: sessions.update({key: sid}))


def _bind_topic_session(sid):
    binding = _CUR.get("topic_binding")
    if binding and sid:
        _remember_session(*binding, sid)


def _sigterm(*_):
    raise KeyboardInterrupt  # 被喊停（SIGTERM）：走和 Ctrl+C 一样的收尾，停掉执行器、写“被停掉了”的回复


def _run(kind, cmd, input=None, cwd=None, env=None, capture_output=True, text=True, session=None):
    """像 subprocess.run 一样跑 agent，但边跑边看它有没有动静。动静有三种：新输出、自己的会话日志更新、
    进程组 CPU 在涨。三样都停了才开始算安静；安静时限从 watchdog_cfg 的起步值开始，
    这单里出现过多长的安静又自己恢复了，时限就放宽到它的 2 倍（慢的 agent 不会被误杀）。
    超过时限才整组杀掉、抛 Stalled，由 cmd_ask 开新会话重试。"""
    import tempfile
    import pf
    if sealed({"run": kind, "cmd": cmd}):
        raise DispatchBlocked("sealed", CLAUDE_SEALED)
    idle_min, _ = watchdog_cfg(kind)
    cmd = pf.resolve(cmd)
    live = _CUR.get("live")  # 输出实时写进这单自己的文件：界面上边跑边看它在干什么（几轮补充接着往后写）
    out = open(live, "a+", encoding="utf-8") if live else tempfile.TemporaryFile("w+", encoding="utf-8")
    out.seek(0, 2)
    start_at = out.tell()
    err = tempfile.TemporaryFile("w+", encoding="utf-8")
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                             stdout=out, stderr=err, text=True, **pf.group_kwargs())
    except OSError as e:
        out.close()
        err.close()
        if e.filename == cmd[0]:
            raise DispatchBlocked("cli_unavailable", str(e)) from e
        raise
    guard = None
    try:  # 从起进程那一刻就在保护里：登记途中被喊停也会把执行器整组停掉
        if _CUR.get("running"):  # 登记实际执行器的进程组：停止时连它一起停（它和外层不在同一组）
            try:
                store = Path(env["CODEX_HOME"]).name if kind=="codex" and (env or {}).get("AGENTBUS_CODEX_WORKER") else None
                rec = update_json(_CUR["running"], lambda row: row.update(worker=p.pid, worker_birth=jobguard.birth(p.pid),
                    turn=None, logs=[], session=session, out_offset=start_at, codex_worker=store,
                    session_ready=False if kind=="zcode" else None))
                if jobguard.MAC:
                    guard = jobguard.Guard(dict(rec, _file=str(_CUR["running"])))
                if rec.get("cancel"):  # 登记前主人已经点了停止
                    raise KeyboardInterrupt
            except OSError:
                pass
    except BaseException:
        if guard:
            guard.stop({})
        else:
            pf.kill_tree(p)
        p.wait()
        raise
    if input is not None:  # 另开线程写提示：执行器暂时不读 stdin 时也不会卡住，看门狗照常计时
        import threading

        def feed():
            try:
                p.stdin.write(input)
                p.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass
        threading.Thread(target=feed, daemon=True).start()
    last, sizes = time.time(), (start_at, 0)
    bound_session = session
    own_log = _own_log_probe(kind, session, env)
    logged = set()
    limit = idle_min * 60  # 起步时限，下面按这单的实际节奏放宽
    cpu, cpu_t = None, 0.0
    import health
    work_id=_CUR.get("work_id")
    reader=streams.Reader(kind)
    prefix=__import__("uuid").uuid4().hex[:8]+"."
    errors, read_to = health.ErrorWatch(work_id), [start_at, 0]  # 报错指纹：标准输出只认错误事件，错误输出整行都看
    try:
        while True:
            if p.poll() is None:
                delay = 0.45 if time.time()-last<60 else 1.5
                if guard:
                    guard.wait(p,delay)
                else:
                    time.sleep(delay)
            exited=p.poll() is not None
            prev=last
            now_sizes = (os.fstat(out.fileno()).st_size, os.fstat(err.fileno()).st_size)
            for i,(f,path) in enumerate(((out,live),(err,None))):
                while read_to[i]<now_sizes[i] or exited:
                    chunk=_peek(f,path,read_to[i],now_sizes[i]-read_to[i]) if read_to[i]<now_sizes[i] else b""
                    read_to[i]+=len(chunk)
                    end=exited and read_to[i]>=now_sizes[i]
                    if work_id:
                        if kind=="zcode" and chunk and _CUR.get("running"):
                            state=load_json(_CUR["running"],{})
                            reader.interrupted=bool(state.get("stop") or state.get("interrupt"))
                        events=list(reader.feed(chunk,err=bool(i),end=end))
                        if kind=="zcode" and reader.session and _CUR.get("running") and not reader.bound:
                            if not session or session==reader.session:
                                bound_session=reader.session
                                update_json(_CUR["running"],lambda row: row.update(session=bound_session,session_ready=True))
                                own_log=_own_log_probe(kind,bound_session,env)
                                _bind_topic_session(bound_session)
                                reader.bound=True
                                if session:
                                    desk.annotate(work_id,"control","已接回 ZCode 原会话")
                        desk.ingest(work_id,events,prefix)
                    errors.feed(i,chunk.decode("utf-8","replace")+("\n" if end else ""),structured_only=i==0)
                    if not chunk or end:
                        break
            if exited:
                break
            if now_sizes != sizes:
                if not bound_session and live and (kind in ACTIVITY_LOGS or _CUR.get("topic_binding")) and now_sizes[0] > sizes[0]:
                    from jobs import session_of
                    bound_session = session_of({"out": str(live), "kind": kind, "out_offset": start_at})
                    if bound_session:
                        own_log = _own_log_probe(kind, bound_session, env)
                        if _CUR.get("running"):
                            update_json(_CUR["running"], lambda row: row.update(session=bound_session))
                        _bind_topic_session(bound_session)
                sizes, last = now_sizes, time.time()
            last = max(last, own_log())
            if own_log.mine - logged and _CUR.get("running"):  # 找到了它这单自己的会话日志：登记上，界面从这里读过程
                logged = set(own_log.mine)
                try:
                    update_json(_CUR["running"], lambda row: row.update(logs=sorted(logged)))
                except OSError:
                    pass
            if time.time() - cpu_t >= 30:  # CPU 30 秒查一次就够
                cpu_t, now_cpu = time.time(), _group_cpu(p.pid)
                if now_cpu is not None and cpu is not None and now_cpu - cpu > 1:
                    last = time.time()
                cpu = now_cpu if now_cpu is not None else cpu
            if last > prev:  # 安静了一段又有动静：这单本来就会这么久不出声，时限放宽到这段的 2 倍
                limit = max(limit, (last - prev) * 2)
            if time.time() - last > limit:
                raise Stalled(f"{max(1, round((time.time() - last) / 60))} 分钟没有任何动静（新输出、会话日志、CPU 都没变）")
    except BaseException:  # 卡住、被喊停、任何意外：先把执行器整组停掉再往外抛，不留野进程
        import jobs
        sid = bound_session or (jobs.session_of({"out": str(live), "kind": kind, "out_offset": start_at, "session": session}) if live else session)
        stopped = _CUR.get("running") and load_json(_CUR["running"], {}).get("stop")
        if p.poll() is not None:
            pass
        elif guard:
            # 悬浮窗停单由服务统一收尾，避免两次中止。手动中断、看门狗和服务意外退出也有本地兜底。
            if stopped:
                try:
                    p.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    guard.stop({})
            else:
                guard.stop({})
                jobs.abort_session(kind, sid)
            p.poll()
        else:
            jobs.abort_session(kind, sid)
            tree = pf.descendants([p.pid])
            pf.kill_tree(p)
            p.wait()
            pf.kill_pids(tree, grace=1)
            pf.kill_tagged((env or {}).get("AGENTBUS_RUN"), grace=1)
        out.close()
        err.close()
        raise
    out.seek(start_at)
    err.seek(0)
    res = subprocess.CompletedProcess(cmd, p.returncode, out.read(), err.read())
    out.close()
    err.close()
    if _CUR.get("running") and load_json(_CUR["running"],{}).get("interrupt"):
        return res
    return cli_result(res, kind)


def _utf16_title(title):
    return title.encode("utf-16-le")[:40].decode("utf-16-le", errors="ignore").rstrip()


def _run_doubao(root, prompt, session, run_file, env, title=""):
    """先拿到受理回执，再按会话和任务 ID 等待，避免超时后重复提交。"""
    import pf
    cmd = doubao_cli_cmd()
    if not cmd:
        return "（豆包没开工：找不到 doubao-cli，请安装后重试。）", session, "", None
    env = dict(env, DOUBAO_CLI_DISABLE_AUTO_UPDATE="1")
    prefix = [*cmd, "sessions"]
    submit = [*prefix, "send", session] if session else [*prefix, "create", "--mode", "work"]
    if title and not session:
        try:
            projects = _run("doubao", [*cmd, "projects", "list", "--timeout", "15", "--json"], cwd=root, env=env)
            payload = load_json_str(projects.stdout)
            rows = payload.get("projects") or [] if projects.returncode == 0 and isinstance(payload, dict) else []
            ids = {p["id"] for p in rows if isinstance(p, dict) and p.get("name") == root.name and p.get("id")}
            if len(ids) == 1:
                submit += ["--project", next(iter(ids))]
        except (Stalled, OSError):
            pass  # 查项目失败时仍可在豆包最近会话里继续。
    submit += ["--runtime", "cloud", "--timeout", "60", "--json"]
    if len(prompt.encode("utf-8")) > min(pf.ARG_LIMIT, 100_000):
        attachment = run_file.with_suffix(".prompt.md")
        attachment.parent.mkdir(parents=True, exist_ok=True)
        attachment.write_text(prompt, "utf-8")
        submit += ["--attach", str(attachment)]
        prompt = "请读取附上的任务书全文并按要求完成。"

    log = []

    def call(args, active_session=None):
        result = _run("doubao", args, cwd=root, env=env, capture_output=True, text=True, session=active_session)
        value = load_json_str(result.stdout)
        if not isinstance(value, dict):
            value = {}
        fields = ("platform", "accepted", "conversationId", "runId", "status", "reply", "error", "message")
        event = {k: value[k] for k in fields if k in value}
        error = str(value.get("message") or result.stderr).strip()[:500]
        if result.returncode and error:
            event.setdefault("platform", "headless")
            event.setdefault("message", error)
        if event:
            log.append(json.dumps(event, ensure_ascii=False))
        return value, error

    try:
        receipt, error = call([*submit, "--", prompt], session)
    except Stalled:
        return "（豆包提交超时：没有拿到回执，请先核对豆包里的任务状态。）", session, "", None
    sid, turn = receipt.get("conversationId"), receipt.get("runId")
    if not (receipt.get("accepted") is True and isinstance(sid, str) and sid and isinstance(turn, str) and turn):
        if receipt.get("error") == "login_required" or "login is required" in error.lower():
            error = "请在 AgentBus 队员页打开「登录豆包 Headless」，用手机豆包扫码。"
        return f"（豆包没接上：{error or '未取得任务回执，请先核对豆包里的任务状态。'}）", session, "\n".join(log), None
    if session and sid != session:
        return "（豆包出错：返回了不同的会话 ID，请在豆包核对已受理的任务。）", session, "\n".join(log), None

    _bind_topic_session(sid)
    if _CUR.get("running"):
        update_json(_CUR["running"], lambda current: current.update(session=sid, doubao_run=turn))
    if title and not session:
        try:
            renamed, _ = call([*prefix, "rename", sid, _utf16_title(title), "--timeout", "15", "--json"], sid)
            if renamed.get("verified") is not True:
                print("[agentbus] 豆包会话标题未确认，接手时可用会话 ID 核对。", file=sys.stderr, flush=True)
        except (DispatchBlocked, Stalled, OSError):
            print("[agentbus] 豆包会话改名暂未完成，继续等待原任务。", file=sys.stderr, flush=True)
    try:
        result, error = call([*prefix, "wait", sid, "--run", turn, "--timeout", "900", "--json"], sid)
    except Stalled:
        result, error = {}, "等待超时"
    except DispatchBlocked as e:
        raise DispatchBlocked(e.code, f"会话 {sid}，任务 {turn} 已受理，请查询原任务。{e}", sid) from e
    status = result.get("status")
    reply = result.get("reply")
    answer = reply.get("text") if isinstance(reply, dict) else None
    if (status == "completed" and result.get("conversationId") == sid and result.get("runId") == turn
            and isinstance(answer, str) and answer.strip()):
        return answer.strip(), sid, "\n".join(log), None
    why = {"waiting_input": "等待用户在豆包里确认", "completed": "没有回复"}.get(status, error or status or "未返回结果")
    text = f"（豆包没做完：{why}。会话 {sid}，任务 {turn}。）"
    return text, sid, "\n".join(log), None


def _codex_mcp_flags(env):
    import codex_workers
    flags = codex_workers.flags(env)
    codex_home = Path(env.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    if (env.get("AGENTBUS_DESK_ID") or env.get("AGENTBUS_HEADLESS")) and "[mcp_servers.agentbus]" in _read_text(codex_home / "config.toml"):
        # Codex 起 MCP 时显式传话题路由，派活与回音才会归到这一个窗口。
        for k in ("AGENTBUS_CONV","AGENTBUS_CODEX_WORKER","AGENTBUS_HEADLESS","AGENTBUS_FEISHU","AGENTBUS_SELF","AGENTBUS_DESK_ID","AGENTBUS_DEPTH","AGENTBUS_CHAIN","AGENTBUS_PORT","AGENTBUS_HOME"):
            if env.get(k):
                flags += ["-c", f"mcp_servers.agentbus.env.{k}={json.dumps(env[k])}"]
    return flags


def _codex_result(p, sid, text=""):
    tok, errs, failed = {"input": 0, "output": 0, "cache": 0}, [], False
    for ev in _events(p.stdout):
        typ = ev.get("type")
        if typ == "thread.started":
            sid = ev.get("thread_id") or sid
        elif typ in ("error", "turn.failed"):
            failed = failed or typ == "turn.failed"
            er = ev.get("error") if isinstance(ev.get("error"), dict) else {}
            errs.append(er.get("message") or ev.get("message") or str(ev)[:200])
        elif typ == "turn.completed":
            text = ev.get("reply", text).strip()
            u = ev.get("usage") or {}
            tok["input"] += u.get("input_tokens", 0)
            tok["cache"] += u.get("cached_input_tokens", 0)
            tok["output"] += u.get("output_tokens", 0)
    if failed or p.returncode or (not text and errs):
        detail = "；".join(dict.fromkeys(errs)) or p.stderr.strip() or f"退出码 {p.returncode}"
        return f"（codex 出错：{detail[:600]}）", sid, p.stdout, tok
    return text or f"（codex 没有回复，退出码 {p.returncode}）\n{p.stderr[-2000:]}", sid, p.stdout, tok


def _dsh_headless():
    import pf
    bundled = Path("/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh")
    candidates = [pf.which("dsh"), str(bundled) if sys.platform == "darwin" and bundled.is_file() else None]
    for exe in filter(None, candidates):
        try:
            help_text = subprocess.run([exe, "headless", "--help"], capture_output=True, text=True, timeout=8)
        except (OSError, subprocess.SubprocessError):
            continue
        if help_text.returncode == 0 and "--session-id" in help_text.stdout and "--json" in help_text.stdout:
            return exe
    return None


def run_agent(agent_id, a, root, prompt, session, run_file):
    """跑一次 agent，返回 (回复文本, 新会话 id, 原始输出, token 用量)。"""
    if sealed(a) or sealed(agent_id):
        raise DispatchBlocked("sealed", CLAUDE_SEALED)
    import brains
    brain = brains.chosen(load_config(_CUR.get("project")), agent_id)  # 主人给这个队员（分身）选的模型和思考强度——每次开工现读，战备里改了下一单就生效
    used = " ".join(x for x in (brain.get("model"), brain.get("effort") and f"强度 {brain['effort']}") if x) or "它自己的默认"
    if brain and a["run"] in ("dsh", "doubao", "generic", "codebuddy") and not brains.generic_flags(a.get("bin") or "", brain):
        used = "它自己的默认（它的命令行不支持换模型）"
    if "claude" in str(brain.get("model") or "").casefold():
        raise DispatchBlocked("sealed",CLAUDE_SEALED)
    if _CUR.get("brain") != used:
        _CUR["brain"] = used
        print(f"[agentbus] {a['name']} 这单用：{used}（战备里选的）", file=sys.stderr, flush=True)
        if _CUR.get("running"):
            try:
                update_json(_CUR["running"], lambda row: row.update(brain=used))
            except OSError:
                pass
    guard = str(HOME / "guard")  # 锁死 Claude：派出去的 agent 调 claude 命令会被 guard/claude 拦下
    env = dict(os.environ, PATH=guard + os.pathsep + os.environ.get("PATH", ""), PWD=str(root), AGENTBUS_SELF=agent_id, AGENTBUS_CHAIN=routing.extend_chain(_CUR.get("sender") or routing.actor()), AGENTBUS_DEPTH=str(int(os.environ.get("AGENTBUS_DEPTH", "0")) + 1), AGENTBUS_CONV=conv_id(),
               AGENTBUS_DESK_ID=_CUR.get("work_id",""), AGENTBUS_RUN=run_file.name)  # 这单的标记：停单时按它找齐这单起的全部进程（setsid / nohup 出去的也跟着带）
    topic = _topic_window()
    title = env.pop("AGENTBUS_TOPIC_TITLE", "") if topic else ""
    env.pop("AGENTBUS_HEADLESS", None)
    env.pop("AGENTBUS_PARENT_JOB",None)
    env.pop("AGENTBUS_QUEUE_TOKEN",None)
    env.pop("AGENTBUS_JOB",None)
    if env.pop("AGENTBUS_WINDOW", None):  # 无头窗口是主位不是队员：层数不加，接入握手时按无头的规矩给它说怎么等回音
        env.update(AGENTBUS_DEPTH=os.environ.get("AGENTBUS_DEPTH", "0"), AGENTBUS_HEADLESS="1")
    kind = a["run"]
    import pf
    if len(prompt) > pf.ARG_LIMIT and kind not in ("codex", "claude", "api", "doubao"):
        # Windows 上命令行参数有长度上限：长任务书写成文件，参数里只放一句“去读它”
        pf_file = run_file.with_suffix(".prompt.md")
        pf_file.parent.mkdir(parents=True, exist_ok=True)
        pf_file.write_text(prompt, "utf-8")
        prompt = f"完整任务书在 {pf_file}，先完整读一遍，再按里面的要求开工。"
    if kind == "codex":
        import codex_workers
        if not topic and not env.get("AGENTBUS_HEADLESS"):
            try:
                codex_workers.prepare(env,session=session,root=root,agent=agent_id,project=_CUR.get("project"))
            except (OSError,ValueError,RuntimeError) as err:
                raise DispatchBlocked("codex_storage",f"Codex 队员存储不可用，未使用桌面会话。{err}") from err
        if topic or (_CUR.get("work_id") and load_config(_CUR.get("project")).get("live_steer",True)):
            cmd = [sys.executable]
            if not getattr(sys, "frozen", False):
                cmd += [str(Path(__file__).with_name("entry.py"))]
            cmd += ["codex-thread"]
            request = {"cmd": pf.resolve(["codex", "app-server", *_codex_mcp_flags(env)]),
                       "root": str(Path(root).resolve()), "prompt": prompt, "session": session,
                       "title": title, "model": brain.get("model"), "effort": brain.get("effort"),
                       "live_file":str(_CUR["running"]) if _CUR.get("work_id") else None, "topic":topic}
            p = _run(kind, cmd, input=json.dumps(request), cwd=root, env=env, session=session)
            return _codex_result(p, session)
        out = run_file.with_suffix(".last.md")
        if out.exists():
            # 每轮输出用独立文件，避免失败时读取上一轮回复。
            import uuid
            out = run_file.with_suffix(f".{uuid.uuid4().hex[:8]}.last.md")
        base = ["--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox", "--json", "-o", str(out)] + brains.flags("codex", brain)
        base += _codex_mcp_flags(env)
        cmd = ["codex", "exec", "resume", session, *base, "-"] if session else ["codex", "exec", *base, "-"]
        p = _run(kind, cmd, input=prompt, cwd=root, env=env, capture_output=True, text=True, session=session)
        text = out.read_text("utf-8").strip() if out.exists() else ""
        result = _codex_result(p, session, text)
        if text and result[0] == text and out != run_file.with_suffix(".last.md"):
            out.replace(run_file.with_suffix(".last.md"))
        return result
    if kind == "agy":  # 反重力 CLI：-p 单次执行，stream-json 边跑边吐每一步（init 带会话号，最后一条 result 和 json 格式的结果一样）
        cmd = ["agy", "-p", prompt, "--output-format", "stream-json", "--dangerously-skip-permissions"] + brains.flags("agy", brain)
        if session:
            cmd += ["--conversation", session]
        p = _run(kind, cmd, cwd=root, env=env, capture_output=True, text=True, session=session)
        d, sid, said = None, session, ""
        for ev in _events(p.stdout):
            if ev.get("event") == "init":
                sid = ev.get("conversation_id") or sid
            elif ev.get("event") == "step_update" and (ev.get("step_update") or {}).get("step_type") == "agent_response":
                said += (ev["step_update"].get("text_delta") or "")
            elif ev.get("event") == "result":
                d = ev.get("result") or {}
        if d is None:  # 没跑完（被停下、出错）：有说过的话就先交这些
            return (said.strip() or f"（反重力没有回复，退出码 {p.returncode}）\n{(p.stderr or '')[-1500:]}"), sid, p.stdout, None
        u = d.get("usage") or {}
        tok = {"input": int(u.get("input_tokens") or 0), "output": int(u.get("output_tokens") or 0) + int(u.get("thinking_tokens") or 0),
               "cache": int(u.get("cache_read_tokens") or 0)}
        text = (d.get("response") or "").strip()
        if d.get("status") not in (None, "SUCCESS") and not text:
            text = f"（反重力出错：{d.get('status')}）"
        return text or "（反重力没有回复）", d.get("conversation_id") or sid, p.stdout, tok
    if kind == "opencode":
        model = brains.opencode_model(brain, os.environ.get("AGENTBUS_DEEPSEEK_MODEL", "deepseek/deepseek-flash"))
        cmd = ["opencode", "run", "-m", model, "--format", "json", "--auto"]
        if session:
            if topic:
                # run --session 在找不到 ID 时会创建会话。先在同一个后台校验 ID。
                from urllib.parse import quote
                check = _run(kind, ["opencode", "api", "GET", f"/api/session/{quote(session, safe='')}"],
                             cwd=root, env=env, session=session)
                payload = load_json_str(check.stdout)
                info = (payload.get("data") or {}) if isinstance(payload, dict) else {}
                if check.returncode or info.get("id") != session or (info.get("time") or {}).get("archived"):
                    return "（OpenCode 没接上：原会话不存在、已归档或后台不可用。）", session, "", None
            cmd += ["--session", session]
        elif title:
            cmd += ["--title", title]
        p = _run(kind, cmd + [prompt], cwd=root, env=env, capture_output=True, text=True, session=session)
        sid, texts, tok, errs = session, [], {"input": 0, "output": 0, "cache": 0}, []
        for ev in _events(p.stdout):
            if topic and session and ev.get("sessionID") not in (None, session):
                return "（OpenCode 出错：后台返回了不同的会话 ID。）", session, p.stdout, None
            sid = ev.get("sessionID") or sid
            if ev.get("type") == "error":  # 比如模型下线：provider.no-route
                er = ev.get("error") or {}
                errs.append(er.get("message") or er.get("type") or str(er)[:200])
            if ev.get("type") == "text":
                texts.append(ev["part"].get("text", ""))
            if ev.get("type") == "step_finish":
                t = (ev.get("part") or {}).get("tokens") or {}
                tok["input"] += t.get("input", 0)
                tok["output"] += t.get("output", 0) + t.get("reasoning", 0)
                tok["cache"] += (t.get("cache") or {}).get("read", 0)
        # 只要最后一段文字，前面是它边干活边念叨的
        text = texts[-1].strip() if texts else ""
        if not text and errs:
            return f"（opencode 出错：{'；'.join(errs)[:500]}）", sid, p.stdout, tok
        return text or f"（opencode 没有回复，退出码 {p.returncode}）\n{p.stderr[-2000:]}", sid, p.stdout, tok
    if kind == "zcode":
        # zcode 没有 --model：主人在 agentbus 里选了模型的话，开工那几秒临时换它的默认模型（brains.zcode_brain）
        cmd=[sys.executable]
        if not getattr(sys,"frozen",False):
            cmd.append(str(Path(__file__).with_name("entry.py")))
        cmd.append("zcode-stream")
        body=json.dumps(dict(prompt=prompt,root=str(root),session=session),ensure_ascii=False)
        with brains.zcode_brain(brain):
            p=_run(kind,cmd,input=body,cwd=root,env=env,session=session)
        import streams, zcode_stream
        whole=None
        sid=session
        failure=""
        for event in _events(p.stdout):
            if not isinstance(event,dict):
                continue
            key=event.get("sessionId")
            if zcode_stream.valid(key):
                if sid and key!=sid:
                    return "（ZCode 没接上指定会话，已停止。）",session,p.stdout,None
                sid=key
            if event.get("type")=="result":
                whole=event
            if event.get("type")=="turn.failed":
                failure=str(event.get("error") or "")
        if whole and whole.get("response") and p.returncode==0:
            u=whole.get("usage") or {}
            tok={"input":u.get("inputTokens",0)-u.get("cacheReadTokens",0),
                 "output":u.get("outputTokens",0),"cache":u.get("cacheReadTokens",0)}
            return whole["response"].strip(),sid,p.stdout,tok
        errors=[s for s in p.stderr.splitlines() if not streams.zcode_notice(s)]
        detail=failure or "\n".join(errors)[-1600:]
        return f"（ZCode 没有回复，退出码 {p.returncode}）\n{detail}",sid,p.stdout,None
    if kind == "api":
        import api_agent
        def tool_feedback(tool,path):
            if _CUR.get("work_id"):
                import streams,desk
                desk.ingest(_CUR["work_id"],[streams.event("tool",str(tool),str(path),status="completed")])
        try:
            text, sid, raw, tok = api_agent.run(a["account"], brain.get("model") or a["model"], prompt, root, session, brain.get("effort"),
                                                timeout=watchdog_cfg("api")[0] * 60 * 3, bus=run_file.parent.parent, me=agent_id,on_step=tool_feedback)
        except api_agent.ApiError as e:
            import health,streams
            if _CUR.get("work_id"):
                health.ErrorWatch(_CUR["work_id"]).feed("api",str(e)+"\n")
            return f"（{a['name']} 调用出错：{streams.clean(e)}）", session, "", None
        return text, sid, raw, tok
    if kind == "dsh":
        if topic:
            exe = _dsh_headless()
            if not exe:
                return "（DSH 没开工：当前 CLI 不支持 headless --json 和 --session-id，请升级 DeepSeek Harness。）", session, "", None
            cmd = [exe, "headless", "--json"]
            if session:
                cmd += ["--session-id", session]
            p = _run(kind, [*cmd, "-"], input=prompt, cwd=root, env=env, session=session)
            from jobs import event_session
            events = list(_events(p.stdout))
            sid = event_session(events, kind) or session
            final = next((ev for ev in reversed(events) if ev.get("type") == "final"), {})
            if session and sid != session:
                return "（DSH 出错：返回了不同的会话 ID。）", session, p.stdout, None
            if p.returncode == 0 and final.get("sessionId") == sid and final.get("text"):
                return final["text"].strip(), sid, p.stdout, None
            detail = p.stderr.strip() or str(final.get("reason") or "无最终回复")
            return f"（DSH 出错：{detail[-800:]}）", sid, p.stdout, None
        p = _run(kind, ["dsh", "--profile", "headless", *brains.generic_flags(a.get("bin") or "dsh", brain), prompt], cwd=root, env=env, capture_output=True, text=True)
        return _plain_cli_reply(a, p), session, p.stdout, None
    if kind == "codebuddy":
        cmd = ["codebuddy", "-p", "-y", "--verbose", "--output-format", "stream-json"] + brains.generic_flags(a.get("bin") or "codebuddy", brain)
        if session:
            cmd += ["--resume", session]
        p = _run(kind, cmd + [prompt], cwd=root, env=env, capture_output=True, text=True, session=session)
        res = codebuddy_result(p.stdout)
        from jobs import event_session
        sid = res.get("session_id") or event_session(_events(p.stdout), "codebuddy") or session
        if p.returncode == 0 and not res.get("is_error") and res.get("result"):
            return res["result"], sid, p.stdout, None
        detail = res.get("result") or res.get("error")
        if not res:
            summary = f"CodeBuddy CLI 提前退出，未返回最终结果，退出码 {p.returncode}"
        else:
            summary = f"CodeBuddy CLI 执行出错或没有回复，退出码 {p.returncode}"
        diagnostic = str(detail or p.stderr).strip()
        reply = f"（{summary}）" + (f"\n{diagnostic[-2000:]}" if diagnostic else "")
        return reply, sid, p.stdout, None
    if kind == "doubao":
        return _run_doubao(root, prompt, session, run_file, env, title=(title or "附件") if topic else "")
    if kind == "generic":
        cmd = [x.replace("{prompt}", prompt) for x in a["cmd"]]
        cmd = cmd[:1] + brains.generic_flags(a.get("bin") or cmd[0], brain) + cmd[1:]
        p = _run(kind, cmd, cwd=root, env=env, capture_output=True, text=True)
        return _plain_cli_reply(a, p), session, p.stdout, None
    sys.exit(f"{a['name']} 不能用命令行派活（{a.get('desc', '')}）")


def _plain_cli_reply(agent, result):
    if result.returncode:
        detail = (result.stderr.strip() or result.stdout.strip())[-2000:]
        return f"（执行出错：{agent['name']} 的 CLI 退出码为 {result.returncode}）\n{detail}".strip()
    return result.stdout.strip() or f"（没有回复：{agent['name']} 的 CLI 未返回内容）"


def inbox(bus, agent, mark=False):
    read = load_json(bus / "read.json", {})
    recs = board_read(bus)
    start = read.get(agent, 0)
    msgs = [r for r in recs[start:] if r.get("kind") == "msg" and r.get("to") == agent]
    if mark:
        from config import update_json
        update_json(bus / "read.json", lambda d: d.__setitem__(agent, max(d.get(agent, 0), len(recs))))
    return msgs


def overlapping(billing, me):
    """同一种计费、同时在跑的其他派活（它们的消耗会混进余额差里）。"""
    out = []
    for f in RUNNING.glob("*.json"):
        r = load_json(f, {})
        if r.get("billing") == billing and r.get("id") != me:
            out.append(r.get("id"))
    return out


def fmt_cost(billing, c):
    if not c or not c.get("ok"):
        return "额度：" + ((c or {}).get("note") or "没有数据")
    if billing == "codex":
        s = f"GPT 额度：5 小时 +{c.get('five_hour') or 0:g}%、本周 +{c.get('weekly') or 0:g}%"
        if c.get("credits"):
            s += f"、credits -{c['credits']:g}"
        return s + ("（" + c["note"] + "）" if c.get("note") else "")
    if billing in ("deepseek", "free"):
        return f"花费：¥{c.get('cny') or 0:.2f}" + ("（DeepSeek 扣费可能晚几分钟入账，几分钟后会自动补查）" if billing == "deepseek" else "")
    return ""


def cmd_ask(a):
    if int(os.environ.get("AGENTBUS_DEPTH", "0")) >= MAX_DEPTH:
        sys.exit("派活层数到顶了，这件事请自己做完或在回复里交给总指挥。")
    if getattr(a, "detach", False):  # 后台派：交给独立的派活进程，主位这一轮结束（连带它起的子进程被收掉）也不受影响
        import mcp_server
        try:
            jid = mcp_server.start_job({"agent": a.agent, "task": sys.stdin.read() if a.task == "-" else a.task, "new": a.new,
                                        "tag": a.tag or os.environ.get("AGENTBUS_TAG"), "file": a.file, "title": a.title,
                                        "project": a.project or os.environ.get("AGENTBUS_PROJECT"), "sender": a.sender,
                                        "group": a.group,"units":a.units,"device":a.device,"expected":a.expected,"pace":a.pace,"screen":a.screen,
                                        "batch": a.batch, "session": a.session, "allow_credits": a.allow_credits}, cwd=os.getcwd())
        except (OSError, ValueError) as e:
            sys.exit(str(e))
        print(f"[agentbus] 已提交 {jid}。同组仅需一次后台 agentbus wait --smart {jid}，按回执续挂。"+mcp_server.project_hint(a.project,a.batch,cwd=os.getcwd()))
        return
    if a.project is None and not os.environ.get("AGENTBUS_PROJECT"):
        from config import project_of_dir
        a.project = project_of_dir()  # 从哪个项目目录派的就记在哪个项目下
    name, root, bus, batch = project(a.project)
    if not os.environ.get("AGENTBUS_WINDOW") and not os.environ.get("AGENTBUS_CHAT"):
        import mcp_server
        if hint:=mcp_server.project_hint(name,a.batch or batch):
            print("[agentbus] "+hint.strip(),file=sys.stderr)
    cfg = load_config(name)  # 明确指定了项目就用那个项目的阵容和职能，不用全局“当前项目”的
    agents = agents_dict(cfg)
    me = routing.actor(a.sender)
    cfg = desk.temporary(routing.office(cfg, me),name,a.batch or batch,me)
    try:
        agent_id, role = routing.resolve(cfg, a.agent, me)
    except ValueError as e:
        sys.exit(str(e))
    tag = a.tag or os.environ.get("AGENTBUS_TAG") or role
    if role:
        print(f"[agentbus] 「{role}」派给 {agents[agent_id]['name']}", file=sys.stderr)
    _CUR.update(sender=me,project=name)
    ag = agents[agent_id]
    if sealed(ag, cfg):
        sys.exit(CLAUDE_SEALED)
    backend = dispatch_backend(ag)
    task = sys.stdin.read() if a.task == "-" else a.task
    if a.file:
        task += "\n\n" + Path(a.file).read_text("utf-8")
    from config import touch_lead
    sender = me
    if not os.environ.get("AGENTBUS_CHAT") and not os.environ.get("AGENTBUS_FEISHU"):  # 消息窗口里的接力、飞书话题的主位都不改电脑上的主位
        touch_lead(sender, "ask", conv_id())
    batch = a.batch or batch  # 两批同时在跑时派活的人指定；不写就是项目的当前批次
    sessions = load_json(bus / "sessions.json", {})
    conv = conv_id()
    key = sess_key(agent_id, conv)
    # 接着哪个会话：同一批次、同一岗位接着上次的；换了批次或岗位、或会话太长就开新的；派活的人可以 --new / --session 改判
    import sessions_log
    alts = []
    if a.new:
        session, sess_why = None, "派活的人要求开新会话"
    elif a.session:
        session = sessions.get(key) if a.session == "last" else a.session
        sess_why = f"派活的人指定接着会话 {str(session)[:13]}"
    elif key != agent_id:  # 飞书话题、聊天室这类独立窗口：各续各的
        session, sess_why = sessions.get(key), "接着这个窗口自己的会话"
    else:
        session, sess_why, alts = sessions_log.choose(root, bus, agent_id, batch, tag)
        if session is None and not sessions_log.load(root, bus)["队员"] and sessions.get(key):  # 还没有会话记录的老项目
            session, sess_why = sessions.get(key), "接着上次的会话（这个项目还没有会话记录）"
    print(f"[agentbus] {ag['name']} 的会话：{sess_why}" + (f"\n[agentbus] 想接着以前的会话就重派并加 {sessions_log.alt_text(alts)}" if alts else ""), file=sys.stderr)
    topic = _topic_window()
    if topic:
        _CUR["topic_binding"] = (bus / "sessions.json", key)
    stamp = dt.datetime.now().strftime("%m%d-%H%M%S")
    import uuid
    while True:  # 同一秒派给同一个队员的两单也各有各的记录、输出文件和账本 id
        run_file = bus / "runs" / f"{stamp}-{uuid.uuid4().hex[:4]}-{agent_id}"
        if not run_file.with_suffix(".md").exists() and not (RUNNING / (run_file.name + ".json")).exists():
            break
    if os.getenv("AGENTBUS_QUEUE_TOKEN"):
        job=os.getenv("AGENTBUS_JOB","")
        if not re.fullmatch(r"\d{4}-\d{6}-[a-f0-9]{4}",job) or not re.fullmatch(r"[\w-]+",agent_id):
            sys.exit("工单编号无效")
        run_file=bus/"runs"/(job+"-"+agent_id)
        if any(run_file.with_suffix(ext).exists() for ext in (".md",".live",".jsonl")) or (RUNNING/(run_file.name+".json")).exists():
            sys.exit("已有相同工单号，未启动")
    run_id = f"{name}/{run_file.name}"
    import knowledge
    block = knowledge.brief(name, root, agent_id, batch, tag, task)
    from config import mounted_skills
    sk = mounted_skills(cfg, sender, str(root))
    if sk:  # 主人给这间办公室 / 这个文件夹装的 skill：只给目录和说明，用到哪个再读（不把整份塞进来）
        block += "\n\n## 这里装了这些 skill（用得上就先完整读它的 SKILL.md 再照做）\n" + "\n".join(f"- {n}：{d[:160]}（{p}/SKILL.md）" for n, d, p in sk)
    import reqs
    if req_block := reqs.prompt_block(batch, name):  # 需求台账里对这批生效的客户要求 + 原话，主位转述丢不掉
        block += ("\n\n" if block else "") + req_block
    # 飞书等处新开的对话窗口（无头主位）：主人的话原样交过去，不套队员的身份说明，它自己接入 bus
    prompt = task if os.environ.get("AGENTBUS_WINDOW") else build_prompt(agent_id, name, root, bus, task, sender, block,batch=batch)
    billing = ag.get("billing", "none")
    RUNNING.mkdir(parents=True, exist_ok=True)
    running = RUNNING / (run_file.name + ".json")
    _CUR["running"] = running
    _CUR["live"] = run_file.with_suffix(".live")
    if not pf_is_win():
        import signal
        signal.signal(signal.SIGTERM, _sigterm)
    t0 = time.time()
    first = task.split("\n")[0][:80]
    import brains
    model = (brains.chosen(load_config(name), agent_id) or {}).get("model")
    try:
        import attention
        if not os.getenv("AGENTBUS_PARENT_JOB"):
            attention.review_guard(name,batch)
        units,unit=desk.unit_hint(task,getattr(a,"units",0))
    except ValueError as e:
        sys.exit(str(e))
    if units and units>1:
        prompt+=f"\n\n本单共 {units} {unit}。只在实际产出后运行 agentbus progress 已完成数 {units}（换成数字）；如命令不可用，请在公开消息写“已完成 n/{units}”。不要推测进度。"
    # 先登记“在跑”（界面、agentbus wait 马上能看到），再去查额度（查余额要几秒）
    save_json(running, {"id": run_id, "agent": agent_id, "billing": billing, "project": name, "start": t0, "conv": conv[:12],
                        "task": first, "title": (getattr(a, "title", None) or "").strip()[:40] or short_title(a.task if a.task != "-" else task), "pid": os.getpid(), "pid_birth": jobguard.birth(os.getpid()), "frm": sender, "tag": tag, "batch": batch, "run": run_file.name,
                        "kind": ag.get("run"), "backend": backend, "out": str(_CUR["live"]), "session": session, "channel": os.environ.get("AGENTBUS_CHAT"),
                        "job": os.environ.get("AGENTBUS_JOB")})
    try:
        rec=load_json(running,{})
        group_id=desk.register(rec,root,task,parent=os.getenv("AGENTBUS_PARENT_JOB") or "",units=units,group=getattr(a,"group",""),expected=getattr(a,"expected",0),
            pace=getattr(a,"pace",900),device=getattr(a,"device",""),model=model)
        _CUR["work_id"]=run_id
        update_json(running,lambda row:row.update(desk_group=group_id,device=getattr(a,"device","")))
    except Exception as exc:
        running.unlink(missing_ok=True)
        sys.exit("登记工单失败，未启动执行器："+str(exc))
    try:
        before = quota.snapshot(billing)
    except Exception as e:
        before = {"ok": False, "error": str(e)}
    # 额度用完后 opencodex 会转去扣付费 credits：没有明确允许就不派
    def credits_block(q):
        if billing == "codex" and q.get("ok") and not a.allow_credits and max(q.get("weekly") or 0, q.get("five_hour") or 0) >= 100:
            return (f"GPT 额度用完了（本周 {q.get('weekly')}%、5 小时 {q.get('five_hour')}%），再派会扣付费 credits"
                    f"（现在 {q.get('credits')}）。确定要用就加 --allow-credits，或者换别的 agent。")
    update_json(running, lambda row: row.update(before=_slim(before)))
    board_add(bus, kind="task", frm=sender, to=agent_id, text=task, run=run_file.name, tag=tag, batch=batch, conv=conv[:12], backend=backend)
    print(f"[agentbus] {sender} → {agent_id}（{'续上次会话' if session else '新会话'}）开始 {now()}", file=sys.stderr, flush=True)
    _, retries = watchdog_cfg()
    import scheduler
    text, sid, raw, tok, ok, status = None, session, "", None, False, "error"
    sched = scheduler.acquire(agent_id, ag, tag, getattr(a, "screen", False), running, first)
    sched.extra_locks=[(label,str(value)) for label,value in (("设备",getattr(a,"device","")),("会话",session)) if value]
    original_prompt = prompt
    try:
        if why := credits_block(before):
            text, status = f"（没开工：{why}）", "quota"
            raise _NoStart()
        if not backend:
            raise DispatchBlocked("cli_unavailable")
        sched.__enter__()  # 先排队：屏幕锁、钱包并发
        desk.setstate(run_id,"running")
        if sched.waited > 1:  # 等过队：开工时间和额度起点从现在算
            t0 = time.time()
            before = quota.snapshot(billing, refresh=True)
            update_json(running, lambda row: row.update(start=t0, before=_slim(before)))

        def admit(attempt):
            """每次真正启动前按主人现在的设置再查一遍：排队 / 重试期间重新封印了、额度用完了，就不开工。"""
            from config import sealed as _sealed
            cfg2 = load_config(name)
            if why := desk.gate(group_id):
                return why
            if _sealed(agents_dict(cfg2).get(agent_id) or ag, cfg2):
                return f"{ag['name']} 已被封印，这单没开工"
            if billing == "codex" and not a.allow_credits:
                q = before if attempt == 0 else quota.snapshot(billing, refresh=True)
                return credits_block(q)
        for attempt in range(retries + 1):
            if load_json(running,{}).get("stop"):
                raise KeyboardInterrupt
            why = admit(attempt)
            if why:
                text = "（没开工：" + ("排队期间" if attempt == 0 else "重试前") + why + "）"
                status = "quota" if why.startswith("GPT 额度") else "not_started"
                raise _NoStart()
            try:
                text, sid, raw, tok = run_agent(agent_id, ag, root, prompt, session, run_file)
                text, sid, raw, tok = _follow_ups(agent_id, ag, root, prompt, session, run_file, running, text, sid, raw, tok, bus, sender)
                ok = not _looks_failed(text)
                status = "ok" if ok else "failed"
                if ok:
                    desk.success(run_id)
                break
            except Stalled as e:
                if load_json(running,{}).get("stop"):
                    raise KeyboardInterrupt
                note = f"{ag['name']} {e}，已停掉"
                if topic:
                    # 回合可能已经提交。保留 ID，下次由主人决定是否继续。
                    text, status = f"（{note}。可用「回电脑接手」查看原会话。）", "stalled"
                    break
                if attempt < retries:
                    note += f"，开新会话重试（第 {attempt + 1} 次）"
                    import jobs
                    previous_notes = [n["text"] for n in jobs.notes({"_file": str(running)}) if n.get("used")]
                    prompt = original_prompt + ("\n\n## 注意：上一次接这个活中途卡住、被 agentbus 停掉了\n"
                               "先检查项目里已经产出的文件，合格的不要重做，把剩下的做完。回复里说明哪些是这次补的。")
                    if previous_notes:
                        prompt += "\n\n## 主人已发来的补充\n" + "\n".join(f"- {note}" for note in previous_notes)
                    session = None
                    update_json(running, lambda row: row.update(retry=attempt + 1, retry_t=time.time(), stalled=str(e)))
                print(f"[agentbus] {note}", file=sys.stderr, flush=True)
                board_add(bus, kind="msg", frm="agentbus", to=sender, text=note, run=run_file.name)
        else:
            text, status = f"（{ag['name']} 连续卡住 {retries + 1} 次，已停止。可能已经产出了一部分文件，请检查后再派。）", "stalled"
        if load_json(running, {}).get("stop"):  # 主人在界面里停的：执行器可能先倒下、外层没收到信号，回复照样写成“主人停了”
            raise KeyboardInterrupt
    except DispatchBlocked as e:
        from logins import dispatch_action
        from urllib.parse import quote
        status = e.code
        sid = e.session or sid
        action = dispatch_action(ag, status)
        if status == "sealed":
            text = CLAUDE_SEALED
        elif status == "codex_storage":
            text = "（Codex 队员会话未通过隔离检查，已停止本次启动。）"
        elif status == "cli_login":
            text = f"（{ag['name']} 的 CLI 需要登录。）"
            if action:
                text += f"\n请在 AgentBus 队员页选择「{action['label']}」：{URL}/#hero/{quote(agent_id, safe='')}"
        else:
            text = f"（{ag['name']} 的 CLI 不可用。）"
            if action:
                text += "\n要改用桌面端吗？请先取得用户明确同意。"
        if str(e) and status != "sealed":
            text += "\n" + str(e)
    except _NoStart:
        pass
    except KeyboardInterrupt:
        ok = False
        record = load_json(running, {})
        if record.get("doubao_run") and record.get("session"):
            sid = record["session"]
            text = f"（已停止等待豆包。豆包已受理，会话 {sid}，任务 {record['doubao_run']}。请在豆包里确认状态或停止任务。）"
        elif record.get("takeover"):
            text = f"（主人接管了这单：{ag['name']} 的会话已经在终端里由主人接着聊，这单先不算做完。等主人说做完了再检查产出，不要重派。）"
        else:
            text = f"（这单被主人在 agentbus 里停掉了：{ag['name']} 没做完。先别重派，问主人要不要换做法。）"
        status = "stopped"
    except BaseException as e:  # 任何意外都要留下回复，不能让主位干等
        import traceback
        text = f"（agentbus 派活出错，{ag['name']} 没做完：{type(e).__name__}: {e}）"
        raw = raw or traceback.format_exc()
    finally:
        if not pf_is_win():
            import signal
            signal.signal(signal.SIGTERM, signal.SIG_IGN)  # 收尾（记账、写回复）不能再被打断
        if topic and not sid:
            import jobs
            sid = jobs.session_of(load_json(running, {}))
        try:
            sched.__exit__(None, None, None)
        except Exception:
            pass
        others = overlapping(billing, run_id)
        # 先收尾（记账、写回复），最后才撤掉“在跑”记录：收尾哪一步出错，界面和 wait 也还看得到这单、会补一条失败回复
        try:
            _finish(locals())
        except Exception as e:
            try:
                board_add(bus, kind="reply", frm=agent_id, to=sender, text=f"（{ag['name']} 这单收尾时出错：{type(e).__name__}: {e}。回复可能不全，去产出目录看看。）\n\n{(text or '')[:1500]}",
                          run=run_file.name, tag=tag, batch=batch, ok=False, conv=conv[:12])
            except Exception:
                pass
            print(f"[agentbus] 收尾出错：{e}", file=sys.stderr)
        try:
            desk.finish(run_id,status,text,sid or load_json(running,{}).get("session"))
        except Exception as err:
            print(f"[agentbus] 工作台收尾异常：{err}",file=sys.stderr)
        _CUR.clear()
        running.unlink(missing_ok=True)
        running.with_suffix(".children").unlink(missing_ok=True)
    sys.exit(0 if ok else 1)


def _follow_ups(agent_id, ag, root, prompt, session, run_file, running, text, sid, raw, tok, bus, sender):
    """主人在界面里补充了话：这一轮跑完（或被“停下改”打断）后，接着同一个会话发给队员，直到没有新的补充。
    所有执行器通用：靠的是各家都能续会话；续不上（没拿到会话号）就开新会话，带上原任务和补充。"""
    import jobs
    rounds = 0
    while True:
        from config import locked
        with locked(running.stem):
            rec = load_json(running, {})
            cut = rec.pop("interrupt", None)
            if cut:
                save_json(running, rec)
        if rec.get("stop") or rec.get("cancel"):
            raise KeyboardInterrupt
        extra = jobs.take_notes(running, close_when_empty=True)
        if not extra:
            break
        rounds += 1
        board_add(bus, kind="msg", frm="user", to=agent_id, text="（在 agentbus 里补充）" + "\n".join(extra), run=run_file.name)
        follow = ("## 主人刚补充的话（在你干活时从 agentbus 发来）\n" + "\n".join(f"- {x}" for x in extra)
                  + ("\n\n你刚才那一轮被主人中途停下了。" if cut else "") + "\n\n按补充调整，接着把活做完；回复照常交（说明按补充改了什么）。")
        resume = sid or rec.get("session") or jobs.session_of(rec) or session
        if ag.get("run")=="zcode" and not resume:
            return "（ZCode 没接上原会话，已保留调整记录，未重新派活。）",None,raw,tok
        if not resume:
            follow = prompt + "\n\n" + follow + "\n先检查项目里已经产出的文件，合格的不要重做。"
        update_json(running, lambda row: row.update(round=rounds + 1))
        if _CUR.get("work_id"):
            if load_json(running,{}).get("stop"):
                raise KeyboardInterrupt
            desk.annotate(_CUR["work_id"],"control","正在接回 ZCode 原会话" if ag.get("run")=="zcode"
                          else "正在按新要求续跑"+("原会话" if resume else "，未获得会话号，已带上原任务"))
        text, sid2, raw2, tok2 = run_agent(agent_id, ag, root, follow, resume, run_file)
        sid = sid2 or resume
        raw = (raw or "") + "\n" + (raw2 or "")
        if tok2:
            tok = {k: (tok or {}).get(k, 0) + v if isinstance(v, (int, float)) else v for k, v in tok2.items()} if tok else tok2
    if rounds and text and not _looks_failed(text):
        text = f"（中途主人补充了 {rounds} 次，已按补充调整）\n\n{text}"
    return text, sid, raw, tok


def _looks_failed(text):
    """回复是 agentbus 自己补的“没回复 / 出错 / 卡住”就算失败（队员正常交的回复里说没做成，也照常算交了回复）。"""
    t = (text or "").strip()
    return not t or (t.startswith("（") and any(k in t[:60] for k in ("没有回复", "提前退出", "出错", "卡住", "没接上", "调用出错", "停掉", "已停止", "超时", "没做完", "没开工")))


def _finish(v):
    """派活收尾：记账、写回复、提醒派活的人。无论成功、失败、出错都会走到这里。"""
    a, ag, bus, name, batch, billing = v["a"], v["ag"], v["bus"], v["name"], v["batch"], v["billing"]
    agent_id, sender, conv, tag, run_file, run_id = v["agent_id"], v["sender"], v["conv"], v["tag"], v["run_file"], v["run_id"]
    text, sid, raw, tok, ok, t0 = v["text"], v["sid"], v["raw"], v["tok"], v["ok"], v["t0"]
    text = text or f"（{ag['name']} 没有回复）"
    t1 = time.time()
    if sid:
        try:
            _remember_session(bus / "sessions.json", sess_key(agent_id, conv), sid)
            import sessions_log  # 记进项目的会话记录：以后换主位、开新对话都找得到
            sessions_log.note_worker(v["root"], bus, agent_id, sid, batch, tag, sender, v.get("first"),
                                     sessions_log.rel(run_file.with_suffix(".md"), v["root"]), tok)
        except TimeoutError:
            pass
    try:
        after = quota.snapshot(billing, refresh=True)
        cost = quota.delta(billing, v["before"], after)
    except Exception as e:
        after, cost = {"ok": False}, {"ok": False, "note": f"额度没查到：{e}"}
    if v["others"] and cost.get("ok"):
        cost["note"] = "同时还有别的活在用同一个额度，单条数字偏大；账单里会合并计算"
    if tok:
        tok["total"] = sum(x for k, x in tok.items() if k in ("input", "output", "cache") and isinstance(x, int))
    stamp = run_file.name.split("-" + agent_id)[0]
    run_file.with_suffix(".md").write_text(
        f"# {sender} → {agent_id}  {stamp}\n会话：{sid}\n会话决定：{v.get('sess_why', '')}\n\n## 发出的完整提示\n\n{v['prompt']}\n\n## 回复\n\n{text}\n", "utf-8")
    live = run_file.with_suffix(".live")
    if live.exists() and live.stat().st_size:  # 保留所有轮次逐行输出，避免重试覆盖上一轮
        raw = live.read_text("utf-8", errors="replace")
    run_file.with_suffix(".jsonl").write_text(raw or "", "utf-8")
    live.unlink(missing_ok=True)  # 实时输出已经整份进了 .jsonl
    (RUNNING / (run_file.name + ".notes.jsonl")).unlink(missing_ok=True)
    ledger_add({"id": run_id, "desk_group":v.get("group_id"),"project": name, "batch": batch, "agent": agent_id, "billing": billing, "tag": tag,
                "task": v["first"], "start": t0, "end": t1, "seconds": round(t1 - t0), "ok": ok, "status": v.get("status") or ("ok" if ok else "failed"), "frm": sender,
                "reply": text[:600], "before": _slim(v["before"]), "after": _slim(after), "cost": cost, "tokens": tok, "overlap": v["others"],
                "settle_at": t1 + 240 if billing == "deepseek" else None, "conv": conv[:12], "会话决定": v.get("sess_why"), "brain": _CUR.get("brain"), "backend": v.get("backend"), "job": os.environ.get("AGENTBUS_JOB")})
    board_add(bus, kind="reply", frm=agent_id, to=sender, text=text, run=run_file.name, tag=tag, batch=batch,
              cost=cost, seconds=round(t1 - t0), ok=ok, status=v.get("status"), conv=conv[:12])
    if os.environ.get("AGENTBUS_CHAT"):  # 消息里 @ 来的活：回复发回群里；回复里 @ 了别人就接力派下去（有循环保护）
        try:
            import chat
            channel = os.environ["AGENTBUS_CHAT"]
            if ok:
                chat.send(channel, text, frm=agent_id, hops=int(os.environ.get("AGENTBUS_CHAT_HOPS", "0")), cwd=str(root),
                          reply_job=os.environ.get("AGENTBUS_JOB"))
            else:
                chat.failure(channel, ag, v.get("status"), text, reply_job=os.environ.get("AGENTBUS_JOB"),
                             source=os.environ.get("AGENTBUS_CHAT_SOURCE"), retried=a.allow_credits)
        except Exception as e:
            print(f"[agentbus] 回复发回群里失败：{e}", file=sys.stderr)
    print(text)
    print(f"\n[agentbus] {'做完了' if ok else '没做成'}，用时 {round((t1 - t0) / 60, 1)} 分钟；{fmt_cost(billing, cost)}" + (f"\n[agentbus] 会话 {sid}（{v.get('sess_why', '')}）" if sid else ""), file=sys.stderr)


def lead_of_cfg(cfg):
    from config import active_lead
    return active_lead(cfg)


def _slim(q):
    keep = ("ok", "five_hour", "weekly", "credits", "total", "by_key", "error", "stale")
    return {k: q[k] for k in keep if k in q}


# ---------- 回音：派出去的活做完 / 失败，派活的人一定能知道 ----------
SEEN = HOME / "seen.json"


def _me():
    """看结果的人是谁：有协同会话按会话分（两个窗口各看各的），没有就按身份。"""
    from config import whoami, sender_id
    c = conv_id()
    return ("conv:" + c[:12]) if c else ("who:" + sender_id(whoami()))


def _mine(r, me):
    return (me.startswith("conv:") and r.get("conv") == me[5:]) or (me.startswith("who:") and r.get("frm") == me[4:] and not r.get("conv"))


def _result_text(r, full=False):
    c = r.get("cost") or {}
    head = f"{'✅' if r.get('ok', True) else '❌'} {r['agent']}｜{r.get('task') or ''}（{round((r.get('seconds') or 0) / 60, 1)} 分钟"
    head += f"，{fmt_cost(r.get('billing'), c)}）" if c.get("ok") else "）"
    body = (r.get("reply") or "（回复见任务板）").strip()
    return head + "\n" + (body if full else body[:400] + ("…" if len(body) > 400 else ""))


def unseen_results(mark=True, me=None):
    """这个窗口（或这位主位）派出去、做完了、还没看过的活。"""
    from config import _settled
    me = me or _me()
    seen = load_json(SEEN, {})
    since = seen.get(me, time.time() - 6 * 3600)
    out = [r for r in _settled() if r.get("end", 0) > since and _mine(r, me) and not r.get("desk_group")]
    if mark and out:
        from config import update_json
        t = max(r["end"] for r in out)
        update_json(SEEN, lambda d: d.__setitem__(me, max(d.get(me, 0), t)))
    return out


def cmd_news(a):
    extra=desk.receive(_me(),not a.peek)
    if extra:
        print(extra)
    rs = unseen_results(mark=not a.peek)
    if not rs:
        if not a.hook and not extra:
            print("没有新结果。")
        return
    print(("[agentbus 回音] 你派出去的活有新结果，先处理再继续：\n" if a.hook else "") + "\n\n".join(_result_text(r) for r in rs))


def _my_running(me):
    return {r.get("id"): r for r in (load_json(f, {}) for f in RUNNING.glob("*.json")) if _mine(r, me)}


def cmd_wait(a):
    """新派活按组等关键节点，--all 和 --task 保留原有语义。"""
    if getattr(a,"smart",False) or (not a.task and not a.all and not getattr(a,"legacy",False)
        and not any(not r.get("desk_group") for r in _my_running(_me()).values())):
        me=_me()
        if getattr(a,"window",None):
            if not a.jobs or not re.fullmatch(r"mcp-[a-f0-9]{8}",a.window):
                sys.exit("窗口标识与派活回执不符")
            if me.startswith("conv:") and me!="conv:"+a.window:
                sys.exit("当前窗口与派活回执不符")
            me="conv:"+a.window
        print(desk.wait(a.jobs,me,a.timeout))
        return
    if a.task:
        conv = conv_id()[:12]
        if not conv:
            sys.exit("拿不到这个窗口的对话编号，--task 只能在主位窗口的 Bash 里跑")
        WAITERS.mkdir(parents=True, exist_ok=True)
        save_json(WAITERS / f"{conv}.json", {"pid": os.getpid(), "t": time.time()})
        deadline = time.time() + (a.timeout if a.timeout != 240 else 24 * 60) * 60
        try:
            while time.time() < deadline:
                if task := take_lead_task(None, conv, targeted=True):
                    print("[agentbus 主人交代] " + task + "\n（照做；做完再 Bash 后台挂上 `agentbus wait --task`）")
                    return
                time.sleep(5)
            print("等了一天没有交代；要继续等就再挂上")
        finally:
            (WAITERS / f"{conv}.json").unlink(missing_ok=True)
        return
    me = _me()
    jobs = []
    for jid in a.jobs:
        jf = HOME / "jobs" / f"{jid}.json"
        if jf.exists():
            jobs.append(load_json(jf, {}).get("pid"))
    deadline = time.time() + a.timeout * 60
    grace = time.time() + 20
    waiting, recs = None, {}
    def all_running():
        return {r.get("id"): r for r in (load_json(f, {}) for f in RUNNING.glob("*.json")) if r.get("id")}
    while True:
        cur = _my_running(me)
        if jobs:  # 指定了 job：按派活进程认，不管是哪个窗口派的
            if waiting is None:
                time.sleep(3)  # 后台派活刚起，running 记录可能还没写
            cur = {k: r for k, r in all_running().items() if r.get("pid") in jobs}
        if waiting is None and not cur and time.time() < grace:
            time.sleep(2)  # 刚派出去的活登记要一两秒：先等一会儿再下结论
            continue
        if waiting is None:
            waiting = set(cur)
            if not waiting:
                if jobs:  # 指定的 job 已经结束（或者没起来）：直接给它的输出，启动失败的原因也在里面
                    import mcp_server
                    print("\n\n".join(mcp_server.job({"id": j}) for j in a.jobs if (HOME / "jobs" / f"{j}.json").exists()))
                    return
                rs = unseen_results()
                print("\n\n".join(_result_text(r, True) for r in rs) if rs else "现在没有你派出去、还在跑的活。")
                return
            print(f"[agentbus] 在等 {len(waiting)} 单：" + "；".join(f"{r['agent']}：{r.get('task')}" for r in cur.values()), file=sys.stderr, flush=True)
        for k, r in cur.items():
            recs.setdefault(k, r)
        done = waiting - set(cur)
        if done and (not a.all or not (waiting & set(cur))):
            # 进程结束前还要查一次额度、记账，最多再等 90 秒；进程还活着就不算“没了”
            end_by, got = time.time() + 90, {}
            while True:
                got = {r["id"]: r for r in load_ledger_ids(done)}
                busy = [i for i in done if i not in got and _pid_alive(recs[i].get("pid"))]
                if not busy or time.time() > end_by:
                    break
                time.sleep(2)
            others = [r for r in unseen_results() if r["id"] not in done]  # 顺便标成已读
            for i in done:
                if i in got:
                    print(_result_text(got[i], True) + "\n")
                else:
                    print(f"❌ {recs[i].get('agent')}｜{recs[i].get('task')}：派活进程没了，没留下回复（可能被杀掉或电脑睡眠）。去任务板 / 产出目录看看做到哪了。\n")
            if others:
                print("另外还有这些新结果：\n" + "\n\n".join(_result_text(r) for r in others) + "\n")
            left = waiting & set(_my_running(me))
            if left:
                print(f"[agentbus] 还有 {len(left)} 单在跑；要继续等就再后台跑一次 agentbus wait。")
            sys.exit(0 if all(i in got and got[i].get("ok", True) for i in done) else 1)
        if time.time() > deadline:
            print(f"[agentbus] 等了 {a.timeout:g} 分钟还没做完：" + "；".join(f"{r['agent']}：{r.get('task')}" for r in cur.values()))
            sys.exit(2)
        time.sleep(5)


def _pid_alive(pid):
    import pf
    return pf.pid_alive(pid)


def load_ledger_ids(ids):
    from config import ledger_read
    return [r for r in ledger_read() if r.get("id") in ids]


# ---------- 新对话自动接入：Claude / GPT 的钩子调这里 ----------
# 会话开始（SessionStart）→ 告诉悬浮窗“有新对话，接不接入 bus？”；主人点了接入 → 这个窗口下一次发消息（UserPromptSubmit）时
# 把 bus 的上下文塞进对话，只塞一次；之后每次只附上派出去的活的新结果。设置 auto_join：ask（默认）/ always / never。
JOINED = HOME / "joined.json"


def _hook_input():
    try:
        return json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, ValueError):
        return {}


def _post(path, body):
    import urllib.request
    try:
        from config import URL as _URL
        req = urllib.request.Request(_URL + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        pass


def roster_print(cfg=None):
    """队伍现在的样子（谁能命令行派活、用什么模型、主力岗位），只读配置、不跑命令，钩子里每句话都能算。"""
    from config import sealed
    from catalog import CATEGORIES
    cfg = cfg or load_config()
    cats = {cid: cname for cid, cname, _ in CATEGORIES}
    out = {}
    for aid, a in agents_dict(cfg).items():
        if a.get("hidden"):
            continue
        try:
            if not installed(a):
                continue
        except Exception:
            continue
        b = (cfg.get("brains") or {}).get(aid) or {}
        out[aid] = {"name": a["name"], "can": bool(a.get("run")) and a.get("billing") != "manual" and not sealed(a, cfg),
                    "brain": " ".join(x for x in (b.get("model"), b.get("effort")) if x),
                    "jobs": sorted((cats.get(k[4:], k[4:]) + "（整类）" if k.startswith("cat:") else k[4:])
                                   for k, v in ((cfg.get("jobs") or {}).get(aid) or {}).items() if v == "prefer")}
    return out


def roster_news(old, new):
    """和上次告诉主位的比，队伍变了什么。主位照着改做法，主人不用再专门去说。"""
    lines = []
    for aid, n in new.items():
        o = old.get(aid)
        jobs = "、".join(n["jobs"])
        if o is None:
            lines.append(f"新队员 {n['name']}（{aid}）：{'能命令行派活' if n['can'] else '只能主人手动传话'}" + (f"，主力 {jobs}" if jobs else ""))
            continue
        if n["can"] and not o["can"]:
            lines.append(f"{n['name']}（{aid}）现在能命令行派活了：以前要主人手动转交给它的活（{jobs or '它负责的那些'}），"
                         f"以后直接 `agentbus ask {aid}` 或按岗位 --tag 派，不要再写文档让主人转交")
        elif o["can"] and not n["can"]:
            lines.append(f"{n['name']} 现在不能派活了（封印了或改成了网页版）：它的活改派别人，或请主人手动")
        if n["brain"] != o["brain"]:
            lines.append(f"{n['name']} 的模型换成了 {n['brain'] or '它自己的默认'}（派活时自动用，任务里不用写）")
        if n["jobs"] != o["jobs"]:
            lines.append(f"{n['name']} 的主力岗位改成：{jobs or '无'}")
    lines += [f"{o['name']} 已经不在队伍里了，别再派给它" for aid, o in old.items() if aid not in new]
    return lines


def join_brief(agent):
    """接入 bus 时塞给这个窗口的上下文：和 MCP 握手（agentbus_hello）同一份。"""
    try:
        import mcp_server
        os.environ.setdefault("AGENTBUS_SELF", agent)
        return mcp_server.hello({})  # 文件夹由 cmd_hook 设好的 AGENTBUS_CWD 给
    except Exception as e:
        print(f"agentbus 握手信息没取到：{e}", file=sys.stderr)
        return None


def _ag_user_turn(sid):
    """反重力这次调用模型是不是紧跟着主人刚发的话（对话记录最后一步是 USER_INPUT），而不是一轮里的后续步骤。"""
    if not sid or not re.fullmatch(r"[\w-]+", sid):
        return False
    from activity import AG_ROOTS, tail_lines
    for r in AG_ROOTS:
        f = os.path.expanduser(f"{r}/brain/{sid}/.system_generated/logs/transcript.jsonl")
        if os.path.exists(f):
            try:
                return json.loads(tail_lines(f, 100_000)[-1]).get("type") == "USER_INPUT"
            except (OSError, ValueError, IndexError):
                return False
    return False


def _project_root_of(cwd):
    """从这个文件夹往上找带项目清单（项目.json）的项目目录。"""
    from config import MANIFEST
    p = Path(cwd or os.getcwd())
    for d in (p, *p.parents):
        if (d / MANIFEST).is_file():
            return d
    return None


BOARD_SEEN = HOME / "board_seen.json"


def board_news(agent, cwd, user_text=""):
    """协作板：别的 agent 和主人在这个 agent 参与的板上新写了什么（项目清单的「协作新消息」）。没登记、没新东西就是空字符串。
    钩子每一步都会调：板子文件没变过就直接返回，不跑项目脚本。"""
    from config import manifest, run_project_cmd
    root = _project_root_of(cwd)
    m = manifest(root=str(root)) if root else {}
    if not m.get("协作新消息"):
        return ""
    if user_text and m.get("协作记主人"):  # 主人对这个 agent 说的话，同一块板上的其他 agent 也看得到
        run_project_cmd(root, m["协作记主人"], timeout=5, agent=agent, text=user_text[:400])
    d = root / m.get("协作板", "台账/协作")
    mt = max([f.stat().st_mtime for f in d.glob("*.jsonl") if not f.name.startswith(".")] or [0]) if d.is_dir() else 0
    key = f"{agent}@{root}"
    if not mt or load_json(BOARD_SEEN, {}).get(key) == mt:
        return ""
    out = run_project_cmd(root, m["协作新消息"], timeout=5, agent=agent).stdout.strip()
    update_json(BOARD_SEEN, lambda s: s.__setitem__(key, mt))
    return "" if not out or out.startswith("没有新消息") else out


LEAD_SEEN = HOME / "lead_seen.json"
BATCH_NAMES = HOME / "batch_names.json"


def _batch_names(root):
    """项目登记的批次名（项目清单的「批次们」，两分钟缓存一次）。没登记就是空。"""
    from config import manifest, run_project_cmd
    key = str(root)
    c = load_json(BATCH_NAMES, {}).get(key) or {}
    if time.time() - c.get("t", 0) < 120:
        return c.get("names", [])
    names = []
    if args := manifest(root=key).get("批次们"):
        try:
            names = json.loads(run_project_cmd(root, args, timeout=10).stdout or "[]")
        except (ValueError, OSError, subprocess.TimeoutExpired):
            names = c.get("names", [])
    update_json(BATCH_NAMES, lambda d: d.__setitem__(key, {"t": time.time(), "names": names}))
    return names


LONG_STEPS = (150, 250, 350, 450)


def long_window_tip(sid):
    """主位窗口越用越长，每一步都要把整段对话重读一遍。
    数工具步数（不读对话内容），到 150 / 250 / … 步提醒一次：写交接、开新窗口接着干。"""
    n = {}

    def bump(d):
        x = d.setdefault(sid, {}); x["步"] = x.get("步", 0) + 1; n["v"] = x["步"]
    update_json(WINDOWS, bump)
    if n.get("v") in LONG_STEPS:
        return (f"[agentbus 省额度] 这个窗口已经 {n['v']} 步了：越往后每一步都要重读越长的对话，额度消耗翻倍涨。"
                "手上这件事告一段落就写交接，请主人开个新窗口接着干，新窗口按会话记录能接上。")
    return ""


def note_batches(sid, cwd, text, loose=False):
    """这个窗口碰过哪些批次：命令、派活参数里出现完整批次名就记下（loose：主人的话里说了「春季活动」这类简称，记成这类最新的那批）。
    台账推送按它分：批次条目只推给碰过这批的窗口，两个窗口各跑一批时互不打扰。"""
    root = _project_root_of(cwd) if cwd else None
    if not sid or not root or not text:
        return
    names = _batch_names(root)
    hit = [b for b in names if b in text]
    if loose and not hit:
        for b in names:  # names 新的在前
            short = re.sub(r"-?\d{1,2}\.\d{1,2}(-\d{1,2}\.\d{1,2})?$", "", b)
            if len(short) >= 2 and short in text and not any(short in h for h in hit):
                hit.append(b)
    if hit:
        update_json(WINDOWS, lambda d: d.setdefault(sid, {}).setdefault("批次", {}).update({b: time.time() for b in hit}))


def lead_news(agent, sid, cwd):
    """主位窗口开着的时候，主人新记的台账条目（项目清单的「台账」）：下一步就送进去，不用新开窗口。
    只送项目整体的和这个窗口碰过的批次的（note_batches）。
    按窗口记看到哪了；窗口第一次来只记下现状不送。文件没变过就直接返回。"""
    from config import manifest
    root = _project_root_of(cwd)
    if not root or not sid:
        return ""
    led = root / manifest(root=str(root)).get("台账", "台账/需求台账.json")
    mt = led.stat().st_mtime if led.is_file() else 0
    key = f"{agent}:{sid}@{root}"
    seen = load_json(LEAD_SEEN, {}).get(key)
    if seen and seen.get("台账") == mt:
        return ""
    try:
        items = json.loads(led.read_text(encoding="utf-8")).get("条目", []) if mt else []
    except (OSError, ValueError):
        items = []
    live = {r["id"]: r for r in items if r.get("状态") == "生效"}
    mine = (load_json(WINDOWS, {}).get(sid) or {}).get("批次") or {}  # 这个窗口碰过的批次：别的批次的条目不推（不浪费额度、不打断）
    new = [r for i, r in live.items() if i not in set(seen.get("ids", [])) and (not r.get("批次") or r["批次"] in mine)] if seen else []

    def put(d):
        d[key] = {"台账": mt, "ids": list(live)}
        if len(d) > 300:  # 只留最近的窗口
            for k in list(d)[:-300]:
                d.pop(k)
    update_json(LEAD_SEEN, put)
    return ("[agentbus 台账有新条目，照做；已经做完的部分对照检查]\n" + "\n".join(
        f"- {r['id']} [{r.get('批次') or '整个项目'} · {r.get('类型')}] {r['内容']}" for r in new)) if new else ""


def cmd_hook(a):
    d = _hook_input()
    cwd = d.get("cwd") or (d.get("workspacePaths") or [None])[0]
    from config import worker_context
    worker = worker_context(d.get("transcript_path") if a.agent=="codex" else None)
    if a.event == "tool" or worker:
        # 每一步之间（Claude 用完工具）和被派活起来的队员：只送协作板的新消息，和点名给这个窗口的交代，别的都不管
        out = []
        try:
            if a.event != "session":
                if not worker:
                    sid0 = d.get("session_id") or d.get("conversationId") or ""
                    note_window(a.agent, sid0, cwd, "干")
                    if task := take_lead_task(a.agent, sid0[:12], targeted=True):
                        out.append("[agentbus 主人交代，手上的活告一段落就做] " + task)
                    note_batches(sid0, cwd, json.dumps(d.get("tool_input") or "", ensure_ascii=False))
                    if a.agent == "claude" and (tip := long_window_tip(sid0)):
                        out.append(tip)
                    if news := lead_news(a.agent, sid0, cwd):
                        out.append(news)
                if news := board_news(a.agent, cwd):
                    out.append(news)
        except Exception:
            pass
        if out:
            print(hook_output(a.agent, a.event, "\n\n".join(out)))
        return
    # 被派活起来的 agent（队员）：它的新会话不是主人开的窗口——不问接入、不塞握手、不报回音（派活时 agentbus 会设这些环境变量）
    if os.environ.get("AGENTBUS_CHAT") or os.environ.get("AGENTBUS_FEISHU"):
        return
    # 各家钩子的输入字段名不一样：Claude/Codex/ZCode/CodeBuddy 是 session_id，反重力是 camelCase 的 conversationId
    sid = d.get("session_id") or d.get("thread_id") or d.get("conversationId") or d.get("sessionId") or d.get("sessionID") or ""
    d.setdefault("session_id", sid)
    if not d.get("cwd") and d.get("workspacePaths"):
        d["cwd"] = (d["workspacePaths"] or [None])[0]
    conv = sid[:12]
    agent = a.agent
    if conv:
        os.environ["AGENTBUS_CONV"] = d.get("session_id") or conv
    if d.get("cwd"):
        os.environ["AGENTBUS_CWD"] = d["cwd"]
    joined = load_json(JOINED, {})
    mode = (load_config().get("settings") or {}).get("auto_join", "ask")
    out = []
    if a.event == "session":
        if conv and conv not in joined and d.get("source", "startup") in ("startup", "clear", None):  # 点过“不了”的也算决定过
            if mode == "always":
                rec = {"agent": agent, "cwd": d.get("cwd"), "t": time.time(), "briefed": False}
                joined = update_json(JOINED, lambda j: j.setdefault(conv, rec) and None)
            elif mode == "ask" and agent != "gemini":  # 反重力的子对话也会触发钩子、文件夹也报不准：它的新对话交给被动检测（能认出子对话）
                _post("/api/session/new", {"agent": agent, "conv": conv, "cwd": d.get("cwd") or os.getcwd()})
        if conv in joined and joined[conv].get("briefed"):  # 续上以前接入过的窗口：提醒一句
            out.append("（这个窗口已接入 agentbus，按 bus 的规矩派活、等回音。）")
    elif a.event == "prompt":
        j = joined.get(conv)
        user_turn = agent != "gemini" or _ag_user_turn(d.get("session_id"))  # 反重力每次调模型都会到这里，只有主人发话那次算「说」
        try:
            note_window(agent, d.get("session_id"), d.get("cwd"), "说" if user_turn else "干")
            if task := take_lead_task(agent, conv, targeted=True):  # 点名给这个窗口的（不管接没接入 bus）
                out.append("[agentbus 主人交代] " + task)
        except Exception as e:
            print(f"agentbus 窗口记录没写上：{e}", file=sys.stderr)
        # 反重力的新对话靠被动检测，询问在主人发出第一句后才弹、15 秒没理就收起：主人下一次发话时补问一次（服务那边只补一次）
        if not j and agent == "gemini" and mode == "ask" and _ag_user_turn(d.get("session_id")):
            _post("/api/session/new", {"agent": agent, "conv": conv, "again": True})
        if j and not j.get("briefed") and not j.get("declined"):
            brief = join_brief(agent)
            if brief:  # 握手生成成功才算送到；失败这次只提示一句，下一句话再试
                out.append("[agentbus] 主人在悬浮窗里让这个窗口接入了 agentbus，你是这个窗口的主位，下面是握手信息，照它的规矩干活：\n" + brief)
                update_json(JOINED, lambda jj: jj.get(conv, {}).__setitem__("briefed", True) if conv in jj else None)
                from config import touch_lead
                touch_lead(agent, "mcp", conv)
            else:
                out.append("（这个窗口已接入 agentbus，但握手信息这次没取到，下一句话会再试；也可以直接调 agentbus_hello。）")
        if j and j.get("briefed") and not j.get("declined"):  # 队伍变了（谁能派活了、换了模型、换了岗位）：主动告诉主位
            try:
                now_r = roster_print()
                news = roster_news(j["roster"], now_r) if isinstance(j.get("roster"), dict) else []
                if news or not isinstance(j.get("roster"), dict):
                    update_json(JOINED, lambda jj: jj.get(conv, {}).__setitem__("roster", now_r) if conv in jj else None)
                if news:
                    out.append("[agentbus 队伍变化] 下面这些从现在起生效，按它调整派活（和项目文档里写的旧分工冲突时以这里为准）：\n"
                               + "\n".join(f"- {x}" for x in news))
            except Exception as e:
                print(f"agentbus 队伍变化没算出来：{e}", file=sys.stderr)
        if report := desk.receive(_me()):
            out.append("[agentbus 回音] "+report)
        rs = unseen_results()
        if rs:
            out.append("[agentbus 回音] 你派出去的活有新结果，先处理再继续：\n" + "\n\n".join(_result_text(r) for r in rs))
        if j and j.get("briefed") and not j.get("declined"):  # 主人在 agentbus 界面上交代给主位的事（比如一键接入飞书）：交给第一个开口的主位窗口
            task = take_lead_task(agent, conv)
            if task:
                out.append("[agentbus 主人交代] " + task)
        try:  # 协作板：反重力每次调用模型前都会走到这里（干活中途也算），Claude 是主人发话时；主人的话顺手记到板上
            said = d.get("prompt") if agent != "gemini" or _ag_user_turn(d.get("session_id")) else ""
            if d.get("session_id") and (proot := _project_root_of(d.get("cwd"))):  # 这个窗口在项目里干活：记进会话记录（五分钟记一次）
                import sessions_log
                sessions_log.note_lead(proot, agent, d["session_id"], d.get("cwd"), said or "")
            news = board_news(agent, d.get("cwd"), said or d.get("userPrompt") or "")
            if news:
                out.append(news)
            sid1 = d.get("session_id") or d.get("conversationId") or ""
            note_batches(sid1, d.get("cwd"), said or "", loose=True)
            if news := lead_news(agent, sid1, d.get("cwd")):
                out.append(news)
        except Exception as e:
            print(f"agentbus 协作板没读到：{e}", file=sys.stderr)
    if out:
        print(hook_output(agent, a.event, "\n\n".join(out)))


LEAD_TASKS = HOME / "lead_tasks.json"


def add_lead_task(text, agent=None, conv=None):
    """主人在界面上点了要主位去办的事：记下来，主位窗口下一句话时送进去（一天内有效）。同一件事给同一个窗口只留最新一条（给不同窗口各留一条）。"""
    update_json(LEAD_TASKS, lambda d: d.update(tasks=[t for t in d.get("tasks", []) if (t.get("text"), t.get("conv")) != (text, conv)] + [{"text": text, "t": time.time(), "agent": agent, "conv": conv}]))


def take_lead_task(agent=None, conv=None, targeted=False):
    """取一条交代。targeted=True 只取点名给这个窗口的。"""
    got = {}

    def pop(d):
        ts = [t for t in d.get("tasks", []) if time.time() - t.get("t", 0) < 86400]
        for i, task in enumerate(ts):
            if targeted and task.get("conv") != conv:
                continue
            if (agent is None or task.get("agent") in (None, agent)) and task.get("conv") in (None, conv):
                got["t"] = ts.pop(i)
                break
        d["tasks"] = ts
    update_json(LEAD_TASKS, pop)
    return (got.get("t") or {}).get("text")


# ---------- 主人正在用哪个窗口：钩子看到主人说话、窗口干活时各记一笔 ----------
WINDOWS = HOME / "windows.json"
WAITERS = HOME / "waiters"


def note_window(agent, sid, cwd, kind):
    """kind：说 = 主人在这个窗口发了话；干 = 窗口在干活（用工具 / 调模型）。干活的二十秒内只记一次。"""
    if not sid:
        return
    w = load_json(WINDOWS, {}).get(sid) or {}
    if kind == "干" and time.time() - w.get("干", 0) < 20:
        return
    root = _project_root_of(cwd) if cwd else None

    def put(d):
        x = d.setdefault(sid, {})
        x.update(agent=agent, cwd=cwd or x.get("cwd", ""), root=str(root) if root else x.get("root", ""), **{kind: time.time()})
        for k in [k for k, v in d.items() if time.time() - max(v.get("说", 0), v.get("干", 0)) > 3 * 86400]:
            d.pop(k)
    update_json(WINDOWS, put)


def _waiter_alive(conv):
    rec = load_json(WAITERS / f"{conv}.json", {})
    try:
        return bool(rec.get("pid")) and (os.kill(rec["pid"], 0) or True)
    except OSError:
        return False


def hook_output(agent, event, text):
    """按各家钩子要的格式输出，才会真正进模型上下文：
    Claude 纯文本；Codex / ZCode / CodeBuddy(WorkBuddy) 要 hookSpecificOutput JSON；反重力要 injectSteps。"""
    ev = {"session": "SessionStart", "tool": "PostToolUse"}.get(event, "UserPromptSubmit")
    if agent in ("antigravity", "gemini"):  # 队员 gemini 就是反重力
        return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": text}}]}, ensure_ascii=False)
    if event == "tool":  # Claude 的 PostToolUse：纯文本进不了上下文，要 additionalContext
        return json.dumps({"hookSpecificOutput": {"hookEventName": ev, "additionalContext": text}}, ensure_ascii=False)
    if agent in ("codex", "zcode", "codebuddy"):
        return json.dumps({"hookSpecificOutput": {"hookEventName": ev, "additionalContext": text}}, ensure_ascii=False)
    return text


def cmd_hello(a):
    """兜底的接入方式：主人把接入口令贴进对话框，agent 自己跑这条命令拿握手（不需要钩子，也不需要 MCP）。"""
    import mcp_server
    if a.agent:
        os.environ["AGENTBUS_SELF"] = a.agent
    os.environ.setdefault("AGENTBUS_CWD", os.getcwd())
    print(mcp_server.hello({"explicit": True, "project": a.project}))


def cmd_post(a):
    _, _, bus, _ = project(a.project)
    board_add(bus, kind="msg", frm=a.sender or os.environ.get("AGENTBUS_SELF", "user"), to=a.agent, text=a.text)
    print("已留言")


def cmd_inbox(a):
    _, _, bus, _ = project(a.project)
    msgs = inbox(bus, a.agent, mark=not a.peek)
    for m in msgs:
        print(f"[{m['t']}] {m['frm']}：{m['text']}")
    if not msgs:
        print("没有未读留言")


def cmd_board(a):
    _, _, bus, _ = project(a.project)
    for r in board_read(bus)[-a.n:]:
        arrow = {"task": "派活", "reply": "回复", "msg": "留言"}.get(r["kind"], r["kind"])
        text = r["text"] if a.full else r["text"].replace("\n", " ")[:160]
        print(f"[{r['t']}] {r.get('frm', r.get('from'))} → {r['to']} {arrow}：{text}")


def cmd_agents(a):
    cfg = load_config()
    office = cfg["roster"]["office"]
    for k, v in agents_dict(cfg).items():
        where = "办公室" if k in office else "休息室"
        ok = "已装" if installed(v) else "未装"
        print(f"{k:11s} {v['name']:16s} {where}  {ok}  {v.get('desc', '')}")


def cmd_who(a):
    me = routing.actor()
    project_name,_,_,batch=project(a.project)
    cfg = desk.temporary(routing.office(load_config(project_name), me),project_name,batch,me)
    agents = agents_dict(cfg)
    def available(label):
        return routing.candidates(cfg, label, me, agents)
    key, label = resolve_tag(a.tag)
    if key.startswith("cat:"):
        cid = key[4:]
        tags = next(t for c, _, t in CATEGORIES if c == cid)
        for t in tags:
            names = "、".join(f"{r['name']}（{LEVELS[r['level']]}）" for r in available(t)) or "没人"
            print(f"{t}：{names}")
        return
    rows = available(label)
    if not rows:
        print(f"「{label}」还没分配给谁")
    for r in rows:
        print(f"{r['name']:16s} {LEVELS[r['level']]}（按{r['via']}）{'' if r['in_office'] else '  在休息室'}")


def cmd_suggest(a):
    _, label = resolve_tag(a.tag)
    recs = [r for r in ledger_read() if r.get("tag") == label and not r.get("type")]
    if not recs:
        print(f"「{label}」还没有派活记录。派活时加 --tag {label}，以后就能比较。")
    per = {}
    for r in recs:
        s = per.setdefault(r["agent"], {"n": 0, "sec": 0, "cny": 0.0, "weekly": 0.0})
        s["n"] += 1
        s["sec"] += r.get("seconds") or 0
        c = r.get("cost") or {}
        s["cny"] += c.get("cny") or 0
        s["weekly"] += c.get("weekly") or 0
    names = agents_dict()
    for aid, s in sorted(per.items(), key=lambda x: -x[1]["n"]):
        extra = f"平均 ¥{s['cny'] / s['n']:.2f}" if s["cny"] else (f"平均周额度 {s['weekly'] / s['n']:.1f}%" if s["weekly"] else "")
        print(f"{names.get(aid, {}).get('name', aid):16s} {s['n']} 次，平均 {s['sec'] / s['n'] / 60:.1f} 分钟 {extra}")
    cfg = load_config()
    cur = who(cfg, label)
    if cur:
        print("当前偏好：" + "、".join(f"{r['name']}（{LEVELS[r['level']]}）" for r in cur))


def _cfg_txn(fn):
    """命令行改配置：读→改→写整段在配置锁里，不会把别处（界面、钩子）刚改的设置用旧快照盖回去。"""
    import functools

    @functools.wraps(fn)
    def run(a):
        from config import locked
        with locked("config"):
            return fn(a)
    return run


@_cfg_txn
def cmd_assign(a):
    cfg = load_config()
    if a.agent not in agents_dict(cfg):
        sys.exit(f"不认识的 agent：{a.agent}")
    key, label = resolve_tag(a.tag)
    jobs = cfg["jobs"].setdefault(a.agent, {})
    if a.level == "clear":
        jobs.pop(key, None)
    else:
        jobs[key] = a.level
    save_config(cfg)
    print(f"{a.agent}：{label} → {LEVELS.get(a.level, '去掉')}")


@_cfg_txn
def cmd_move(a):
    cfg = load_config()
    if a.agent not in agents_dict(cfg):
        sys.exit(f"不认识的 agent：{a.agent}")
    for k in ("office", "lounge"):
        if a.agent in cfg["roster"][k]:
            cfg["roster"][k].remove(a.agent)
    cfg["roster"][a.place].append(a.agent)
    save_config(cfg)
    print(f"{a.agent} 去了{'办公室' if a.place == 'office' else '休息室'}")


def cmd_quota(a):
    c = quota.codex(refresh=a.refresh)
    if c.get("ok"):
        print(f"GPT（{c.get('plan') or 'Codex'}）：5 小时已用 {c.get('five_hour')}%，本周已用 {c.get('weekly')}%，credits {c.get('credits')}")
    else:
        print("GPT：" + c.get("error", "读不到"))
    d = quota.deepseek()
    for acc in d.get("accounts") or []:
        print(f"DeepSeek 余额：¥{acc['balance']:.2f}（{'、'.join(sorted(set(acc['used_by'])))} 在用）")
    for e in d.get("errors") or []:
        print("DeepSeek 读取失败：" + e)
    print("Claude：" + quota.claude()["error"])


def cmd_bill(a):
    name, _, _, batch = project(a.project)
    b = bill(name, a.batch if a.batch is not None else (batch or None))
    names = agents_dict()
    print(f"项目「{name}」{'批次 ' + (a.batch or batch) if (a.batch or batch) else '全部'}：")
    for r in b["per_agent"]:
        parts = [f"{r['runs']} 次", f"{r['seconds'] / 60:.0f} 分钟"]
        if r["cny"]:
            parts.append(f"¥{r['cny']:.2f}")
        if r["weekly"] or r["five_hour"]:
            parts.append(f"GPT 周额度 {r['weekly']:g}% / 5 小时 {r['five_hour']:g}%")
        if r["unknown"]:
            parts.append(f"{r['unknown']} 次没有额度数据")
        if r.get("estimated"):
            parts.append(f"{r['estimated']} 次和缺 token 的单同时跑、按时长估算")
        print(f"  {names.get(r['agent'], {}).get('name', r['agent']):16s} " + "，".join(parts))
    print(f"  合计花费 ¥{b['total_cny']:.2f}")


def cmd_batch(a):
    name, _, _, _ = project(a.project)
    set_batch(name, a.name)
    print(f"项目「{name}」当前批次：{a.name or '（不分批）'}")


def cmd_project(a):
    from config import create_project, current_project, projects, set_current
    if a.action == "list":
        cur = current_project()
        print(("* " if not cur else "  ") + "无（通用）")
        for k, v in projects().items():
            if not k.startswith("_"):
                print(("* " if k == cur else "  ") + f"{k}  {v['root']}")
    elif a.action == "use":
        set_current("" if a.name in (None, "无", "通用") else a.name)
        print(f"当前项目：{a.name or '无'}")
    elif a.action == "new":
        create_project(a.name, a.root)
        set_current(a.name)
        print(f"已新建并切到项目「{a.name}」，项目说明在 ~/.agentbus/projects/{a.name}/brief.md")


def main():
    if sys.argv[1:]==["--drain-desk"]:
        from dispatch_queue import drain
        return drain()
    ap = argparse.ArgumentParser(prog="agentbus")
    ap.add_argument("-p", "--project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    import desk_api
    desk_api.cli(sub)
    s = sub.add_parser("ask"); s.add_argument("agent", help="agent 名字，或者岗位词条"); s.add_argument("task")
    s.add_argument("--screen", action="store_true", help="这活要占屏幕/鼠标（录屏、操控电脑）；岗位是录屏这类时会自动判断")
    s.add_argument("--batch", help="这活属于哪一批（两批同时在跑时写；不写就是项目的当前批次）")
    s.add_argument("--session", help="接着哪个会话：会话号，或 last = 这个队员最近的会话（不写由 agentbus 按批次和岗位判断）")
    s.add_argument("--new", action="store_true", help="开新会话"); s.add_argument("--file", help="把文件内容附在任务后面")
    s.add_argument("--tag", help="这活属于哪个岗位词条"); s.add_argument("--from", dest="sender")
    s.add_argument("--title", help="十来个字的短标题，悬浮窗和任务列表显示它（不写就从任务里自动提炼）")
    s.add_argument("--allow-credits", action="store_true", help="GPT 额度用完后仍然派（会扣付费 credits）")
    s.add_argument("--units",type=int,default=0,help="本单交付件数，未指定则按任务判断")
    s.add_argument("--group",default="",help="同一主位、项目和批次内合并回音")
    s.add_argument("--expected",type=int,default=0,help="任务组预计工单数")
    s.add_argument("--pace",type=int,default=900,help="首轮进度检查秒数")
    s.add_argument("--device",default="",help="互斥资源名，如 phone-1")
    s.add_argument("--detach", action="store_true", help="后台派：马上返回工单号，做完有回音（无头主位用，派活进程不跟着主位退出）"); s.set_defaults(f=cmd_ask)
    s = sub.add_parser("feishu", help="飞书接入：setup <App ID> / code / status / on / off / lead <agent> / unbind")
    s.add_argument("args", nargs="*")
    s.add_argument("--again", action="store_true", help="重新输入飞书 App Secret")
    s.set_defaults(f=lambda a: __import__("feishu").cli(a.args + (["--again"] if a.again else [])))
    s = sub.add_parser("wait", help="每组只需后台等一次。到半程、长任务检查点、异常或终态才返回")
    s.add_argument("jobs", nargs="*", help="MCP 派活返回的 job id，不写就等这个窗口派出去的全部")
    s.add_argument("--all", action="store_true", help="等全部做完才返回"); s.add_argument("--timeout", type=float, default=240, help="最多等几分钟")
    s.add_argument("--task", action="store_true", help="等主人交代给这个窗口的事，来了就返回、叫醒这个窗口")
    s.add_argument("--smart",action="store_true",help="合并等待半程、定时、异常和终态进展")
    s.add_argument("--window",help="未传会话号的桌面端使用回执里的临时窗口号")
    s.add_argument("--legacy",action="store_true",help="兼容旧工单，任意一单完成就返回")
    s.set_defaults(f=cmd_wait)
    s = sub.add_parser("news", help="看派出去的活有没有新结果（看过的不再显示）")
    s.add_argument("--peek", action="store_true"); s.add_argument("--hook", action="store_true", help="给 Claude Code 钩子用：没有就什么都不打印")
    s.set_defaults(f=cmd_news)
    s = sub.add_parser("chat-talk", help="聊天室群聊的主循环（服务在后台起，不用手动跑）")
    s.add_argument("channel"); s.add_argument("msg"); s.set_defaults(f=lambda a: __import__("chat").run_talk(a.channel, a.msg))
    s = sub.add_parser("hook", help="给 Claude / GPT 的钩子用：session = 新对话开始，prompt = 主人发了一条消息")
    s.add_argument("event", choices=["session", "prompt", "tool"]); s.add_argument("--agent", default="claude"); s.set_defaults(f=cmd_hook)
    s = sub.add_parser("hello", help="接入 agentbus：输出握手信息（主人把接入口令贴进对话框时，agent 跑这条）")
    s.add_argument("--agent", help="你是哪个 agent（codex / zcode / opencode …）"); s.set_defaults(f=cmd_hello)
    s = sub.add_parser("post"); s.add_argument("agent"); s.add_argument("text")
    s.add_argument("--from", dest="sender"); s.set_defaults(f=cmd_post)
    s = sub.add_parser("inbox"); s.add_argument("agent"); s.add_argument("--peek", action="store_true"); s.set_defaults(f=cmd_inbox)
    s = sub.add_parser("board"); s.add_argument("-n", type=int, default=30); s.add_argument("--full", action="store_true"); s.set_defaults(f=cmd_board)
    s = sub.add_parser("agents"); s.set_defaults(f=cmd_agents)
    s = sub.add_parser("who"); s.add_argument("tag"); s.set_defaults(f=cmd_who)
    s = sub.add_parser("suggest"); s.add_argument("tag"); s.set_defaults(f=cmd_suggest)
    s = sub.add_parser("assign"); s.add_argument("agent"); s.add_argument("tag")
    s.add_argument("level", choices=["prefer", "ok", "avoid", "clear"]); s.set_defaults(f=cmd_assign)
    s = sub.add_parser("move"); s.add_argument("agent"); s.add_argument("place", choices=["office", "lounge"]); s.set_defaults(f=cmd_move)
    s = sub.add_parser("quota"); s.add_argument("--refresh", action="store_true"); s.set_defaults(f=cmd_quota)
    s = sub.add_parser("bill"); s.add_argument("--batch"); s.set_defaults(f=cmd_bill)
    s = sub.add_parser("project", help="项目：list / use <名字或 无> / new <名字> [--root 目录]")
    s.add_argument("action", choices=["list", "use", "new"]); s.add_argument("name", nargs="?"); s.add_argument("--root")
    s.set_defaults(f=cmd_project)
    s = sub.add_parser("batch"); s.add_argument("name", nargs="?", default=""); s.set_defaults(f=cmd_batch)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
