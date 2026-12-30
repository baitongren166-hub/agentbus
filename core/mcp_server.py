#!/usr/bin/env python3
"""agentbus 的 MCP 服务（stdio）：让调度 agent（桌面端）不用敲命令就能看办公室、查额度、调岗位、派活。

本地 stdio 入口为 python3 ~/agentbus/core/mcp_server.py
"""
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import quota  # noqa: E402
from catalog import LEVELS  # noqa: E402
from config import HOME, DISPATCH_RULE, sender_id, whoami as current_agent, agents_dict, bill, load_config, project, resolve_tag, save_config, who  # noqa: E402

JOBS = HOME / "jobs"
CLI = HERE / "agentbus.py"
URL = "http://127.0.0.1:" + (os.environ.get("AGENTBUS_PORT") or "8790")

HIDDEN = {"agentbus_post", "agentbus_inbox"}
TOOLS = [
    {"name":"agentbus_desk","description":"合并派活、检查真实进展、回报数量、项目临时调岗、检索台账与共享记忆。只提议记忆，由用户确认。","inputSchema":{
        "type":"object","properties":{"action":{"enum":["batch","status","progress","role","search","propose","artifacts","audit"]},
        "project":{"type":"string"},"batch":{"type":"string"},"group":{"type":"string"},"id":{"type":"string"},
        "agent":{"type":"string"},"role":{"type":"string"},"hours":{"type":"number"},"done":{"type":"integer"},
        "total":{"type":"integer"},"text":{"type":"string"},"scope":{"type":"string"},"files":{"type":"array","items":{"type":"string"}},
        "tasks":{"type":"array","items":{"type":"object","properties":{"agent":{"type":"string"},"task":{"type":"string"},
        "tag":{"type":"string"},"units":{"type":"integer"},"device":{"type":"string"}},"required":["agent","task"]}}},"required":["action"]}},
    {"name": "agentbus_status", "description": "看办公室：谁在岗、谁在休息室、谁在干活、手上什么活、挂了什么岗位。",
     "inputSchema": {"type": "object", "properties": {"project": {"type": "string", "description": "项目名，默认当前默认项目"}}}},
    {"name": "agentbus_quota", "description": "现在的真实额度：GPT 的 5 小时/本周已用百分比和 credits，DeepSeek 账户余额（人民币）。",
     "inputSchema": {"type": "object", "properties": {"refresh": {"type": "boolean"}}}},
    {"name": "agentbus_bill", "description": "项目账单：每个 agent 派活次数、用时、真实消耗（GPT 额度百分比、DeepSeek 人民币）。batch 不填就用项目当前批次，填空字符串看全部。",
     "inputSchema": {"type": "object", "properties": {"project": {"type": "string"}, "batch": {"type": "string"}}}},
    {"name": "agentbus_who", "description": "某个岗位（词条或大类，如“封面”“视觉设计”）该派给谁：按主人偏好排序，首选在前，办公室里的优先。",
     "inputSchema": {"type": "object", "properties": {"tag": {"type": "string"}}, "required": ["tag"]}},
    {"name": "agentbus_assign", "description": "给 agent 挂岗位或改偏好：tag 是词条或大类名，level = prefer 首选 / ok 可用 / avoid 不用 / clear 去掉。只在主人要求时改。",
     "inputSchema": {"type": "object", "properties": {"agent": {"type": "string"}, "tag": {"type": "string"},
                                                       "level": {"type": "string", "enum": ["prefer", "ok", "avoid", "clear"]}},
                     "required": ["agent", "tag", "level"]}},
    {"name": "agentbus_move", "description": "把 agent 调进办公室（office，上岗）或休息室（lounge）。",
     "inputSchema": {"type": "object", "properties": {"agent": {"type": "string"}, "place": {"type": "string", "enum": ["office", "lounge"]}},
                     "required": ["agent", "place"]}},
    {"name": "agentbus_dispatch", "description": "派活：agent 填名字或岗位词条（按偏好自动挑人；Claude 不接派活）。后台运行，立刻返回 job id。" + DISPATCH_RULE +
                                                   "要在做完/失败时被叫醒：接着用 Bash 后台（run_in_background）跑返回里给的 `agentbus wait --smart <job id>`，它一结束你就会收到结果，不用主人提醒。",
     "inputSchema": {"type": "object", "properties": {
         "agent": {"type": "string"}, "task": {"type": "string", "description": "一句话交代"},
         "units":{"type":"integer","description":"本单实际交付件数，如 20 张图填 20"},
         "group":{"type":"string","description":"同批关联任务用相同组名，合并回音"},
         "expected":{"type":"integer","description":"预计工单总数，非图片张数"},
         "device":{"type":"string","description":"独占资源名，例如 phone-1"},
         "screen":{"type":"boolean"},
         "file": {"type": "string", "description": "任务书文件路径，内容附在任务后面"},
         "tag": {"type": "string", "description": "这活属于哪个岗位词条，用来记账和比较"},
         "title": {"type": "string", "description": "十来个字的短标题（比如「做 42 号封面」），悬浮窗显示它；不写就从任务里自动提炼"},
         "new": {"type": "boolean", "description": "强制开新会话。不填：agentbus 按批次和岗位判断（同批次同岗位接着上次的会话，换了就开新的），返回里会说判断结果"},
         "session": {"type": "string", "description": "指定接着哪个会话（会话号，或 last）；握手信息和 台账/会话记录.md 里有以前的会话"},
         "batch": {"type": "string", "description": "这活属于哪一批；两批同时在跑时一定要写，不写就是项目的当前批次"}, "project": {"type": "string"}},
         "required": ["agent", "task"]}},
    {"name": "agentbus_job", "description": "查 agentbus_dispatch 派出去的活：还在跑 / 做完了，做完的给出回复和消耗。",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "agentbus_hello", "description": "开工握手：每个新对话一开始先调一次（不用主人说）。它会告诉你这个窗口接没接入 agentbus：接入了就返回握手信息（你是哪间办公室的主位、岗位、项目依据、派活规则）；主人没接入就告诉你当没有 agentbus、正常干活。主人明确说了“接入 / 用 agentbus”时传 explicit=true，直接接入不再问。",
     "inputSchema": {"type": "object", "properties": {"explicit": {"type": "boolean", "description": "主人在对话里明确要用 agentbus"}, "project": {"type": "string"}}}},
    {"name": "agentbus_req", "description": "需求台账：客户要求的原话和拆出的条目。生效的条目派活时会自动附进任务书。"
     "主人转来客户新要求（不管来自飞书、聊天还是电话）：先 record 原话（一字不改），再拆成条目——每条写清 批次（空 = 全部批次）、"
     "类型（新增 / 修改 / 矛盾 / 重复 / 澄清）、检查项（怎么验证做到了，能自动查的写清楚查什么），改掉旧要求的在 替代 里写旧条目编号。"
     "和旧要求矛盾又拿不准的写「矛盾」，等主人确认后用 set 改成生效。新条目生效时会通知本批在跑的单子。"
     "action：list 看台账 / record 记原话（可同时带 items）/ split 给已记的原话 raw_id 补拆条目 / set 把 item_id 改成 生效 或 作废。",
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["list", "record", "split", "set"]},
         "text": {"type": "string", "description": "record：客户原话，一字不改"},
         "source": {"type": "string", "description": "record：从哪来，如 飞书群 / 微信 / 电话 / 聊天"},
         "batch": {"type": "string", "description": "record / list：批次名；不填 = 全部批次"},
         "raw_id": {"type": "string", "description": "split：原话编号，如 R3"},
         "items": {"type": "array", "items": {"type": "object", "properties": {
             "内容": {"type": "string"}, "批次": {"type": "string"}, "类型": {"type": "string", "enum": ["新增", "修改", "矛盾", "重复", "澄清"]},
             "检查项": {"type": "string"}, "替代": {"type": "array", "items": {"type": "string"}}}, "required": ["内容", "类型"]}},
         "item_id": {"type": "string", "description": "set：条目编号，如 Q7"},
         "status": {"type": "string", "enum": ["生效", "作废"]}, "note": {"type": "string"},
         "project": {"type": "string"}}, "required": ["action"]}},
    {"name": "agentbus_post", "description": "给某个队员留言（不等回复）。它下次接活时会在提示里看到。",
     "inputSchema": {"type": "object", "properties": {"agent": {"type": "string"}, "text": {"type": "string"}, "project": {"type": "string"}}, "required": ["agent", "text"]}},
    {"name": "agentbus_inbox", "description": "看给主位（或某个队员）的未读留言，比如队员之间转来的问题、看门狗的提醒。",
     "inputSchema": {"type": "object", "properties": {"agent": {"type": "string", "description": "默认是你自己（当前主位）"}, "project": {"type": "string"}}}},
    {"name": "agentbus_news", "description": "看你派出去的活有没有新结果（做完 / 失败），看过的不再显示。其他 agentbus 工具的返回里也会自动附上新结果。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "agentbus_open", "description": "打开 agentbus 办公室界面（应用窗口）。浏览器查看可打开 http://127.0.0.1:8790 。",
     "inputSchema": {"type": "object", "properties": {}}},
]


def status(args):
    import service  # 复用本地服务的状态拼装
    s = service.state(args.get("project"))
    lines = [f"项目：{s['project']}" + (f"（批次 {s['batch']}）" if s["batch"] else "")]
    names = {c["id"]: c["name"] for c in service.catalog()["categories"]}
    for place, title in (("office", "办公室"), ("lounge", "休息室")):
        lines.append(f"\n{title}：")
        for a in s["agents"]:
            if a["place"] != place or (place == "lounge" and not a["installed"]):
                continue
            jobs = "、".join(f"{names.get(k[4:], k[4:])}{'' if v == 'prefer' else '（' + LEVELS[v] + '）'}" for k, v in a["jobs"].items())
            lines.append(f"- {a['name']}（{a['id']}）：{service_state_text(a['state'])}"
                         + (f"，在做：{a['task']}" if a["task"] else "") + (f"；岗位：{jobs}" if jobs else ""))
    missing = [a["name"] for a in s["agents"] if not a["installed"]]
    if missing:
        lines.append("\n没安装：" + "、".join(missing))
    return "\n".join(lines)


JOINED = Path(os.environ.get("AGENTBUS_HOME") or Path.home() / ".agentbus") / "joined.json"  # 和服务端写的是同一份


_FALLBACK_CONV = "mcp-" + __import__("uuid").uuid4().hex[:8]  # 拿不到窗口 id 时：这个 MCP 进程自己的随机编号（不截 PID，不会撞）


def _conv_full():
    """这个对话窗口的完整编号：Claude 有会话 id、GPT 有 thread id；都没有就用本进程的随机编号。握手、主位登记、派活记录都用它。"""
    return (os.environ.get("AGENTBUS_CONV") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or os.environ.get("AGY_SESSION_ID") or os.environ.get("CODEX_THREAD_ID")
            or os.environ.get("CODEX_SESSION_ID") or _FALLBACK_CONV)


def _conv_key():
    """接入记录里的键（前 12 位）。"""
    return _conv_full()[:12]


def gate(args):
    """新对话要不要接入 bus：explicit / 设成总是 → 直接接入；设成从不 → 不接；否则在悬浮窗问主人，最多等 25 秒。
    返回 True = 接入了。结果记在 ~/.agentbus/joined.json（钩子和 MCP 共用）。"""
    from config import load_config as _lc, load_json as _lj, update_json as _uj, whoami
    from config import worker_context
    if worker_context():
        return False
    conv, me = _conv_key(), sender_id(whoami())
    joined = _lj(JOINED, {})
    rec = joined.get(conv)
    # 同一前缀可能来自别的宿主。不能沿用它的批准，也不能改写它的归属。
    if rec is not None and not isinstance(rec,dict):
        return False
    if rec and not rec.get("declined") and sender_id(rec.get("agent"))!=me:
        if not args.get("explicit") or sender_id(rec.get("agent"))!="unknown":
            return False
        rec=None  # 旧版匿名窗口，用户明确重新接入时才补上当前身份。
    if args.get("explicit") or (rec and not rec.get("declined")):
        if not rec or rec.get("declined"):
            _uj(JOINED, lambda j: j.__setitem__(conv, {"agent": me, "cwd": os.getcwd(), "t": time.time(), "briefed": False}))
        return True  # briefed 等握手真的生成好了再标（hello 末尾），失败时钩子下一句还会再送
    if rec and rec.get("declined"):
        return False
    mode = (_lc().get("settings") or {}).get("auto_join", "ask")
    if mode == "always":
        _uj(JOINED, lambda j: j.__setitem__(conv, {"agent": me, "cwd": os.getcwd(), "t": time.time(), "briefed": False}))
        return True
    if mode == "never":
        return False
    import urllib.request
    try:
        body = json.dumps({"agent": me, "conv": conv, "cwd": os.environ.get("AGENTBUS_CWD") or os.getcwd()}).encode()
        urllib.request.urlopen(urllib.request.Request(URL + "/api/session/new", data=body, headers={"Content-Type": "application/json"}), timeout=2).read()
    except Exception:
        return False
    end = time.time() + 25
    while time.time() < end:  # 等主人在悬浮窗里点
        rec = _lj(JOINED, {}).get(conv)
        if rec:
            return isinstance(rec,dict) and sender_id(rec.get("agent"))==me and not rec.get("declined")
        time.sleep(1)
    return False


NOT_JOINED = ("这个窗口没有接入 agentbus（主人没点接入，或者设置了不自动接入）：当没有 agentbus，正常干活，不要再调别的 agentbus 工具。"
              "主人之后说“接入 agentbus / 用 bus”时，再调 agentbus_hello 并传 explicit=true。"
              "主人要求通过 Bus 派活时，先说明未接入。" + DISPATCH_RULE)


def req(args):
    import reqs
    p, act = args.get("project") or None, args["action"]
    if act == "list":
        return reqs.summary(args.get("batch") or "", p)
    if act == "record":
        rid = reqs.record(args.get("text"), args.get("source") or "聊天", args.get("batch") or "", p)
        if not args.get("items"):
            return f"已记原话 {rid}。接着用 split（raw_id={rid}）把它拆成条目。"
        args = dict(args, raw_id=rid)
    if act in ("record", "split"):
        made, live, notices = reqs.add_items(args["raw_id"], args.get("items") or [], p)
        lines = [f"{args['raw_id']} 拆成 {len(made)} 条：" + "；".join(f"{r['id']}（{r['类型']}，{r['状态']}）" for r in made)]
        if any(r["状态"] == "待确认" for r in made):
            lines.append("有矛盾待主人确认：问清楚后用 set 改成 生效 或 作废。")
        if any(not r["检查项"] for r in live):
            lines.append("⚠️ 有条目没写检查项：补上怎么验证，否则只能靠人看。")
        return "\n".join(lines + notices)
    if act == "set":
        row, notices = reqs.set_status(args["item_id"], args["status"], args.get("note") or "", p)
        return "\n".join([f"{row['id']} 已改成 {row['状态']}：{row['内容']}"] + notices)
    raise ValueError(f"agentbus_req 没有这个 action：{act}")


def hello(args):
    from config import worker_context
    if worker_context():
        return "当前是已派活的队员，继续处理本单，可使用进度与交付工具，无需接入主位。"
    if not gate(args):
        return NOT_JOINED
    from config import touch_lead as _tl, whoami as _w
    _tl(_w(), "mcp", _conv_full())  # 接入了才登记成主位；拒绝接入的窗口不改主位
    import service
    from config import context_project
    args=dict(args,project=context_project(args.get("project")))
    s = service.state(args.get("project"))
    conv = _conv_full()
    from config import whoami
    me = sender_id(whoami())
    cwd = os.environ.get("AGENTBUS_CWD") or os.getcwd()
    office = next((o for o in s.get("offices") or [] if o["id"] == me), None)
    lineup = office["lineup"]["office"] if office else [a["id"] for a in s["agents"] if a["place"] == "office" and a["id"] != me]
    jobs_of = (office["lineup"]["jobs"] if office else {})
    lines = [f"进度在悬浮窗，按需查看 {URL}。",
             f"你是「{(office or {}).get('name') or (next((a['name'] for a in s['agents'] if a['id'] == me), me) + ' 办公室')}」的主位；这个窗口的项目文件夹：{cwd}（派活、记账都跟着这个文件夹走）；协同会话：{conv[:12] or '（没有窗口信息，会话按 agent 共用）'}"]
    names = {c["id"]: c["name"] for c in service.catalog()["categories"]}
    agents = {a["id"]: a for a in s["agents"]}
    lines.append("这间办公室的战备（按岗位挑人先从这里挑；这里没人能干时才从休息室调，派活结果里会写明）：")
    for aid in lineup:
        a = agents.get(aid)
        import routing
        if not a or routing.reason(aid, me, agents):
            continue
        j = jobs_of.get(aid) or a["jobs"]
        jobs = "、".join(names.get(k[4:], k[4:]) for k, v in j.items() if v == "prefer")
        lines.append(f"- {a['name']}（{a['id']}）{service_state_text(a['state'])}；大脑 {(a.get('brain') or {}).get('label') or '默认'}"
                     + (f"；主力：{jobs}" if jobs else "") + ("；分身" if a.get("clone_of") else "") + ("；API 队员" if a.get("api") else ""))
    from config import mounted_skills
    sk = mounted_skills(load_config(), me, cwd)
    if sk:
        lines.append("装在这里的 skill（主位自己干活、派活时都可以用，用到先读它的 SKILL.md）：" + "；".join(f"{n}（{p}/SKILL.md）" for n, d, p in sk))
    sc = s.get("scheduler") or {}
    lines.append(f"调度：屏幕锁{'开' if sc.get('screen_lock') else '关'}" + (f"（{('、'.join(sc['screen']))} 在用屏幕）" if sc.get("screen") else "")
                 + "；并发上限 " + "、".join(f"{k} {v}" for k, v in (sc.get("limits") or {}).items() if k in ("codex", "deepseek", "claude")))
    try:
        from config import project as _proj, project_brief
        _pr = _proj(args.get("project") or None)
        if pbrief := project_brief(_pr[1],agent=me,batch=_pr[3]):
            lines.append(pbrief + (f"\n当前批次：{_pr[3]}" if _pr[3] else ""))
        import knowledge
        if hints := knowledge.brief(_pr[0], _pr[1], me, _pr[3], "", ""):
            lines.append(hints)
        import sessions_log
        if sb := sessions_log.brief(_pr[1], _pr[2]):
            lines.append(sb)
    except (SystemExit, Exception):
        pass
    try:
        import reqs
        raws, conflicts = reqs.pending(args.get("project") or None)
        if raws or conflicts:
            lines.append(f"需求台账：{len(raws)} 段客户原话还没拆、{len(conflicts)} 条矛盾等主人确认。先用 agentbus_req（action=list）看，拆好、问清再派相关的活。")
    except (SystemExit, Exception):
        pass
    if s["running"]:
        lines.append("正在跑：" + "；".join(f"{r['name']}：{r['task']}" + (f"（{r['queued']}）" if r.get("queued") else "") for r in s["running"]))
    lines.append("派活规则：用 agentbus_dispatch 或 `agentbus ask`，带上 --tag 职能（或环境变量 AGENTBUS_TAG）；录屏、操控电脑的活会自动排队等屏幕。Claude 不接派活。")
    lines.append(DISPATCH_RULE)
    lines.append("按岗位派，别按记忆里的名字派：谁能干什么以上面这份战备为准。项目文档、记忆里写死的“某某做某事、要主人手动转交”只是当时的分工；"
                 "一个岗位上有能命令行派活的队员，就直接派给他，不要自己写文档让主人转交。之后队伍有变化（谁能派活了、换了模型、换了岗位），"
                 "agentbus 会在你下一句话前用「队伍变化」告诉你。")
    if os.environ.get("AGENTBUS_HEADLESS"):  # 飞书等处的无头窗口：一轮回复完进程就结束，后台等待会被一起收掉
        lines.append("回音规则（你在无头窗口里，主人在手机上看，你一轮回复完就会停下）：派活用 agentbus_dispatch（命令行就用 `agentbus ask … --detach`），"
                     "派完马上回复主人派给了谁、干什么，不用 wait；活做完 agentbus 会把「[agentbus 回音]」发进这个窗口叫醒你，你核对后再向主人汇报。")
    else:
        lines.append("派活用 agentbus_dispatch 或 ask --detach。有关联的多单用 agentbus_desk batch，合并等待。支持后台任务的窗口，每组只挂一个 agentbus wait --smart 工单号。短单结束、长单按时、批量过半、异常时核对后通知用户，未结束按返回提示续挂。不要定时问模型。")
    from config import update_json as _uj
    conv_k = _conv_key()
    try:  # 记下这次告诉主位的队伍样子：以后有变化，钩子在下一句话前补一条「队伍变化」
        from agentbus import roster_print
        rp = roster_print()
    except Exception:
        rp = None
    def mark_briefed(joined):
        record = joined.get(conv_k)
        if record is not None:
            record["briefed"] = True
            if rp is not None:
                record["roster"] = rp

    _uj(JOINED, mark_briefed)  # 握手生成好了：钩子不用再塞一遍
    return "\n".join(lines)


def service_state_text(st):
    return {"working": "干活中", "queued": "排队中", "break": "刚忙完", "off": "休息", "manual": "等传话（网页版）", "absent": "没安装"}.get(st, st)


def run_cli(*args):
    import pf
    p = subprocess.run([*pf.cli_cmd(), *args], capture_output=True, text=True, timeout=60)
    return (p.stdout + p.stderr).strip()


def project_hint(project=None,batch=None,*,cwd=None):
    """窗口直接派活但尚未握手时，只回本项目入口。绝不自动接入，也不替用户读取整篇资料。"""
    import config,knowledge
    if config.worker_context() or os.environ.get("AGENTBUS_HEADLESS") or os.environ.get("AGENTBUS_JOB"):
        return ""
    try:
        joined=config.load_json(JOINED,{}).get(_conv_key(),{})
        if joined.get("briefed") or joined.get("declined"):
            return ""
        name=project or os.getenv("AGENTBUS_PROJECT") or config.project_of_dir(
            cwd or os.environ.get("AGENTBUS_CWD") or os.getcwd(),registered_only=True)
        entry=config.projects().get(name) if name else None
        if not isinstance(entry,dict) or not entry.get("root"):
            return ""
        base=Path(entry["root"]).resolve()
        m=config.manifest(root=str(base))
        if not m:
            return ""
        paths=list(dict.fromkeys(str(p.relative_to(base)) for kind,p in knowledge.guides(
            base,m,batch or m.get("当前批次"),current_agent()) if kind=="本批台账" or p.name in ("GEMINI.md","AGENTS.md","00-索引.md")))
        if paths:
            return "\n项目必读 · "+"、".join(paths[:4])[:260]
    except (OSError,ValueError,TypeError,AttributeError,RuntimeError):
        pass  # 不因可选提示失败而吞掉已经提交的工单回执
    return ""


def dispatch(args):
    try:
        jid = start_job(args)
    except ValueError as exc:
        return str(exc)
    if os.environ.get("AGENTBUS_HEADLESS"):
        return f"已提交派活请求，job id：{jid}。这一轮先回复主人，完成后 agentbus 会送回音。"
    import desk
    command=desk.wait_command([jid],_conv_full()[:12])
    return f"已提交 {jid}。同组只需一次后台 {command}。收到进展后核对并简报，仍在运行按提示续挂。"+project_hint(args.get("project"),args.get("batch"))


def start_job(args, env_extra=None, cwd=None, *, ticket=None, launched=None):
    """后台派活，返回 job id。MCP 和 A2A 接口共用。"""
    from config import CLAUDE_SEALED, sealed

    target = str(args.get("agent") or "").casefold()
    if target == "claude" or any(
        target in (aid.casefold(), agent["name"].casefold()) and sealed(agent)
        for aid, agent in agents_dict(load_config()).items()
    ):
        raise ValueError(CLAUDE_SEALED)
    from dispatch_queue import job_id
    jid = ticket or job_id()
    if ticket and (not __import__("re").fullmatch("[0-9]{4}-[0-9]{6}-[a-f0-9]{4}",ticket) or not (env_extra or {}).get("AGENTBUS_QUEUE_TOKEN")):
        raise ValueError("无效排队标识")
    import pf
    import tempfile
    from config import project_of_dir, save_json
    cmd = pf.cli_cmd()
    args = dict(args)
    if not args.get("project"):  # 从哪个目录的对话里派的，就记在哪个项目
        args["project"] = os.getenv("AGENTBUS_PROJECT") or project_of_dir(cwd or os.getenv("AGENTBUS_CWD") or os.getcwd())
    if args.get("project"):
        cmd += ["-p", args["project"]]
    cmd += ["ask", args["agent"], "-"]
    if args.get("sender"):
        cmd += ["--from", args["sender"]]
    if args.get("new"):  # 以前默认每次开新会话，改一句稿也要对方从头读；现在由 agentbus 判断
        cmd.append("--new")
    if args.get("session"):
        cmd += ["--session", str(args["session"])]
    if args.get("batch"):
        cmd += ["--batch", str(args["batch"])]
    if args.get("file"):
        cmd += ["--file", args["file"]]
    if args.get("title"):
        cmd += ["--title", str(args["title"])[:40]]
    if args.get("tag"):
        cmd += ["--tag", args["tag"]]
    for flag in ("group","units","expected","pace","device"):
        if args.get(flag):
            cmd.append("--"+flag+"="+str(args[flag]))
    if args.get("screen"):
        cmd.append("--screen")
    if args.get("allow_credits"):
        cmd.append("--allow-credits")
    name = args.get("project")
    try:
        pname, root, _, _ = project(name)
    except SystemExit as e:
        raise ValueError(str(e)) from e
    if pname == "通用" and cwd is not None:
        root = cwd
    import routing
    me = routing.actor(args.get("sender"), (env_extra or {}).get("AGENTBUS_SELF") or current_agent())
    import desk
    cfg = desk.temporary(routing.office(load_config(pname),me),pname,args.get("batch") or project(name)[3],me)
    routing.resolve(cfg,args["agent"],me)
    import attention
    if not (env_extra or {}).get("AGENTBUS_PARENT_JOB"):
        attention.review_guard(pname,args.get("batch") or project(name)[3])
    desk.unit_hint(args["task"],args.get("units"))
    if len(str(args.get("device") or ""))>90 or not 0<=int(args.get("expected") or 0)<=10000:
        raise ValueError("请检查并发设备名和工单数")
    env = {**os.environ, "AGENTBUS_SELF": me,
           "AGENTBUS_CONV": (_conv_full() if cwd is None or os.getenv("AGENTBUS_CONV") else __import__("agentbus").conv_id()), **(env_extra or {}), "AGENTBUS_JOB": jid, "PYTHONIOENCODING": "utf-8"}
    start = time.time()
    JOBS.mkdir(parents=True, exist_ok=True)
    with (JOBS / f"{jid}.log").open("x", encoding="utf-8") as log, tempfile.TemporaryFile() as prompt:
        prompt.write(args["task"].encode("utf-8"))
        prompt.seek(0)
        p = subprocess.Popen(cmd, stdin=prompt, stdout=log, stderr=subprocess.STDOUT, **pf.group_kwargs(), cwd=str(root), env=env)
    try:
        save_json(JOBS / f"{jid}.json", {"pid": p.pid, "start": start, "agent": args["agent"], "owner":me, "conv": env["AGENTBUS_CONV"][:12]})
    except OSError:
        p.terminate()
        raise
    # 常驻 MCP 和桌面服务及时回收已完成的派活子进程，退出时不阻塞。
    import threading
    if launched:
        launched(p)
    else:
        threading.Thread(target=p.wait,daemon=True).start()
    return jid


def job_state(jid):
    """(还在跑吗, 输出全文, 开始时间)"""
    import re
    import pf
    if not re.fullmatch(r"\d{4}-\d{6}-[a-f0-9]{4}", jid):
        raise ValueError("工单号无效")
    import desk
    if not (JOBS / f"{jid}.json").exists() and desk.file().exists():
        with desk.db() as c:
            rec=desk.one(c,"SELECT * FROM work WHERE job=? ORDER BY start DESC LIMIT 1",jid)
        if rec:
            return not rec["end"],rec.get("reply") or rec.get("reason") or ("等待空位" if not rec["end"] else "已结束"),rec["start"]
    meta = json.loads((JOBS / f"{jid}.json").read_text("utf-8"))
    alive = pf.pid_alive(meta.get("pid"))
    if alive and not pf.IS_WIN:
        try:
            st = subprocess.run(["ps", "-o", "stat=", "-p", str(meta["pid"])], capture_output=True, text=True, timeout=3).stdout.strip()
            alive = bool(st) and not st.startswith("Z")
        except (OSError, subprocess.SubprocessError):
            pass
    import streams
    return alive, streams.clean((JOBS / f"{jid}.log").read_text("utf-8", "ignore")), meta["start"]


def job(args):
    alive, out, start = job_state(args["id"])
    mins = (time.time() - start) / 60
    if alive:
        return f"还在跑（{mins:.0f} 分钟）。目前输出：\n{out[-800:]}"
    # 收尾时 agentbus ask 会在输出末尾写一行「做完了 / 没做成」：按它判断，不按有没有文字猜
    tail = out[-600:]
    if "[agentbus] 做完了" in tail:
        return f"做完了：\n{out[-6000:]}"
    if "[agentbus] 没做成" in tail:
        return f"没做成（失败、被停掉或卡住）：\n{out[-6000:]}"
    return f"派活进程已经结束，但没走到收尾（可能被强杀）：\n{out[-6000:]}"


def call(name, args):
    if name == "agentbus_desk":
        import desk_api
        return desk_api.tool(args)
    if name == "agentbus_dispatch":  # 在统筹的就是主位（hello 要等主人同意接入后才算，见 hello）
        from config import touch_lead, whoami
        touch_lead(whoami(), "mcp", _conv_full())
    if name == "agentbus_status":
        return status(args)
    if name == "agentbus_quota":
        return run_cli("quota", *(["--refresh"] if args.get("refresh") else []))
    if name == "agentbus_bill":
        cli = (["-p", args["project"]] if args.get("project") else []) + ["bill"]
        if "batch" in args:
            cli += ["--batch", args["batch"]]
        return run_cli(*cli)
    if name == "agentbus_who":
        return run_cli("who", args["tag"])
    if name == "agentbus_assign":
        return run_cli("assign", args["agent"], args["tag"], args["level"])
    if name == "agentbus_move":
        return run_cli("move", args["agent"], args["place"])
    if name == "agentbus_dispatch":
        return dispatch(args)
    if name == "agentbus_job":
        return job(args)
    if name == "agentbus_post":
        from config import whoami
        return run_cli(*(["-p", args["project"]] if args.get("project") else []), "post", args["agent"], args["text"], "--from", sender_id(whoami()))
    if name == "agentbus_inbox":
        from config import whoami
        return run_cli(*(["-p", args["project"]] if args.get("project") else []), "inbox", args.get("agent") or sender_id(whoami()))
    if name == "agentbus_news":
        return run_cli("news")
    if name == "agentbus_req":
        return req(args)
    if name == "agentbus_open":
        import pf
        return pf.open_agentbus()
    raise ValueError(f"没有这个工具：{name}")


def identify_client(client):
    """识别调用方与确认加入协作是两件事。未知 MCP 不获执行器，也不借用最近主位。"""
    import desktop_clients, presence
    from config import agent_of_client, worker_context
    if worker_context() or os.environ.get("AGENTBUS_FEISHU") or os.environ.get("AGENTBUS_SELF"):
        return current_agent()
    if not isinstance(client,str) or desktop_clients._IGNORE.search(client):
        return None
    app=desktop_clients.parent_app()
    builtin=(presence.BUNDLES.get(app[1]) or
             (presence.APPS.get(app[0].casefold()) if app[1] not in desktop_clients._BUNDLES else None)) if app else None
    known=agent_of_client(client)
    if builtin:
        me=builtin
    elif not app and known in presence.AGENTS:
        me=known
    elif not app and not desktop_clients._valid(client):
        me=current_agent()
    else:
        os.environ.setdefault("AGENTBUS_CONV",_FALLBACK_CONV)
        me=desktop_clients.register_mcp(client,app)
    if me:
        os.environ["AGENTBUS_SELF"]=sender_id(me)
    return me


def _announce(client):
    """有 agent 接入：认出是谁（它就是现在的主位），告诉本地服务让悬浮窗弹出来；服务没开就把应用拉起来。"""
    from config import agent_of_client, worker_context, whoami
    if os.environ.get("AGENTBUS_FEISHU") or worker_context():
        return
    import urllib.request
    me = whoami() or agent_of_client(client)
    if me:
        os.environ.setdefault("AGENTBUS_SELF", me)  # 主位要等 agentbus_hello 接入后才登记，连上来还不算
    body = json.dumps({"agent": me, "client": client}).encode()
    for attempt in range(2):
        try:
            req = urllib.request.Request(URL + "/api/hello", data=body, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=2).read()
            return
        except Exception:
            if attempt == 0:
                import pf
                pf.open_agentbus()
                time.sleep(4)


def _with_news(name, text):
    """任何工具的返回都顺带附上“你派出去的活的新结果”，主位不用专门去查。"""
    from config import worker_context
    if worker_context() or name in ("agentbus_news", "agentbus_job"):
        return text
    try:
        p = subprocess.run([*__import__("pf").cli_cmd(), "news", "--hook"], capture_output=True, text=True, timeout=20)
        extra = p.stdout.strip()
    except Exception:
        extra = ""
    return text + ("\n\n" + extra if extra else "")


def main():
    import threading
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        mid, method = msg.get("id"), msg.get("method")
        if mid is None:  # 通知，不用回
            continue
        try:
            if method == "initialize":
                client = ((msg.get("params") or {}).get("clientInfo") or {}).get("name") or ""
                identify_client(client)
                os.environ.setdefault("AGENTBUS_CONV",_conv_full())
                threading.Thread(target=_announce, args=(client,), daemon=True).start()
                res = {"protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2025-06-18"),
                       "capabilities": {"tools": {}}, "serverInfo": {"name": "agentbus", "version": "0.1.0"},
                       "instructions": "agentbus 是本机的 agent 协作办公室。每个新对话一开始先调 agentbus_hello（不用等主人说）：它会在悬浮窗问主人这个窗口要不要接入，"
                                       "接入后按握手信息做事，悬浮窗可直接查看进度，没接入就当没有 agentbus。"
                                       "谁在用 agentbus 统筹谁就是主位，不用去界面里切。Claude 不接派活。"
                                       "每组只后台等一次 agentbus wait --smart 工单号。"
                                       "做完一批活用 agentbus_bill 看真实消耗。"}
            elif method == "tools/list":
                res = {"tools": [t for t in TOOLS if t["name"] not in HIDDEN]}
            elif method == "tools/call":
                p = msg.get("params") or {}
                import desktop_clients
                desktop_clients.ping(os.environ.get("AGENTBUS_SELF"))
                try:
                    text = _with_news(p.get("name"), call(p.get("name"), p.get("arguments") or {}))
                    res = {"content": [{"type": "text", "text": text}]}
                except Exception as e:
                    res = {"content": [{"type": "text", "text": f"出错了：{e}"}], "isError": True}
            elif method == "ping":
                res = {}
            else:
                raise KeyError(method)
            out = {"jsonrpc": "2.0", "id": mid, "result": res}
        except KeyError:
            out = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"不支持：{method}"}}
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
