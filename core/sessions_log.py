"""会话记录：通过 agentbus 派活、协作、接入的每个 agent 会话都记在项目里，换主位、主位开了新对话、隔几天回到老项目都找得到。

- 放哪：项目清单（项目.json）的「会话记录」，默认 台账/会话记录.json，旁边生成人看的 会话记录.md；没有清单的项目放在总线目录。
- 队员会话：派活时谁接的、哪个会话、做过哪些批次和岗位、接了几单、上一单读了多少 token、每一单的完整记录（runs/ 里的文件）。
- 主位会话：哪个 agent 的哪个对话窗口在这个项目里当过主位、第一句话、对话记录文件在哪（能找到的话）。
- 派活时 choose() 判断接着哪个会话：同一批次、同一岗位接着上次的；换了批次或岗位、或上次的会话太长就开新的（交接记录和台账会带上），
  并把同 agent 别的会话列出来，派活的人觉得该接着哪个就 --session 指定。纯记录和规则，不调模型。
"""
import os
import re
import time
from pathlib import Path

from config import load_json, manifest, update_json

LONG_JOBS, LONG_INPUT = 8, 3_000_000     # 提示「会话已经很长」
HARD_JOBS, HARD_INPUT = 15, 6_000_000    # 超过就默认开新会话


def path(root, bus=None):
    m = manifest(root=str(root)) if root else {}
    if m:
        return Path(root) / m.get("会话记录", "台账/会话记录.json")
    return Path(bus) / "会话记录.json" if bus else None


def _now():
    return time.strftime("%Y-%m-%d %H:%M")


def _empty():
    return {"队员": [], "主位": []}


def load(root, bus=None):
    p = path(root, bus)
    d = load_json(p, _empty()) if p else _empty()
    return {"队员": d.get("队员") or [], "主位": d.get("主位") or []}


def _write(root, bus, fn):
    p = path(root, bus)
    if not p:
        return
    d = update_json(p, fn, default=_empty())
    try:
        p.with_suffix(".md").write_text(render(d), "utf-8")
    except OSError:
        pass


def _add(lst, x):
    if x and x not in lst:
        lst.append(x)


def note_worker(root, bus, agent, sid, batch, tag, sender, title, record, tok=None):
    """派出去的一单做完：记到这个会话名下。"""
    if not sid:
        return

    def put(d):
        rows = d.setdefault("队员", [])
        r = next((x for x in rows if x["会话"] == sid and x["agent"] == agent), None)
        if not r:
            r = {"agent": agent, "会话": sid, "开始": _now(), "单数": 0, "批次": [], "岗位": [], "派活的": [], "第一单": title, "记录": []}
            rows.append(r)
        r.update(最后=_now(), 单数=r["单数"] + 1, 最近一单=title, 上一单读入=(tok or {}).get("input") or (tok or {}).get("total") or 0)
        _add(r["批次"], batch)
        _add(r["岗位"], tag)
        _add(r["派活的"], sender)
        r["记录"] = (r["记录"] + [record])[-30:] if record else r["记录"]
    _write(root, bus, put)


def transcript_of(agent, sid, cwd):
    """各家把对话记录放在哪（找得到才返回）。"""
    home = Path.home()
    cands = []
    if agent in ("gemini", "antigravity"):
        cands += [home / ".gemini" / d / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl" for d in ("antigravity", "antigravity-cli")]
    return next((str(p) for p in cands if p.exists()), "")


def note_lead(root, agent, sid, cwd, text=""):
    """主位窗口在这个项目里说话了：记一笔（五分钟内重复的不写，钩子每句话都会调）。"""
    if not sid or not root:
        return
    d = load(root)
    r = next((x for x in d["主位"] if x["会话"] == sid), None)
    if r and time.time() - time.mktime(time.strptime(r["最后"], "%Y-%m-%d %H:%M")) < 300:
        return

    def put(d):
        rows = d.setdefault("主位", [])
        r = next((x for x in rows if x["会话"] == sid), None)
        if not r:
            r = {"agent": agent, "会话": sid, "开始": _now(), "文件夹": str(cwd or ""), "第一句": " ".join((text or "").split())[:80]}
            rows.append(r)
        r["最后"] = _now()
        r["对话记录"] = r.get("对话记录") or transcript_of(agent, sid, cwd)
        del rows[:-60]
    _write(root, None, put)


def _fmt(r):
    return f"{r['会话'][:13]}（{'、'.join(r['批次']) or '没记批次'} · {'、'.join(r['岗位']) or '没记岗位'} · {r['单数']} 单 · 最后 {r['最后'][5:]}）"


def choose(root, bus, agent, batch, tag):
    """派活前判断接着哪个会话。返回 (会话号或 None, 为什么, 别的可接会话 [记录])。"""
    rows = sorted((x for x in load(root, bus)["队员"] if x["agent"] == agent), key=lambda x: x.get("最后", ""), reverse=True)
    if not rows:
        return None, "这个项目里还没给它派过活，开新会话", []
    last = rows[0]
    same_batch = not batch or not last["批次"] or batch in last["批次"]
    same_tag = not tag or not last["岗位"] or tag in last["岗位"]
    long = last["单数"] >= HARD_JOBS or (last.get("上一单读入") or 0) >= HARD_INPUT
    if same_batch and same_tag and not long:
        warn = "；会话已经很长，下一单换批次或换一类活时可以 --new" if last["单数"] >= LONG_JOBS or (last.get("上一单读入") or 0) >= LONG_INPUT else ""
        return last["会话"], f"接着上次的会话（同一批次{'、同一岗位' if tag else ''}，已接 {last['单数']} 单）{warn}", []
    why = ("上次的会话已经很长" if long else
           f"上次的会话做的是 {'、'.join(last['批次']) or '别的批次'}，这次是 {batch}" if not same_batch else
           f"上次的会话做的是 {'、'.join(last['岗位'])}，这次是 {tag}")
    alts = [x for x in rows if (not batch or batch in x["批次"]) or (tag and tag in x["岗位"])][:3] or rows[:2]
    return None, f"{why}，开新会话（台账、交接记录会带上）", alts


def alt_text(alts):
    return "；".join(f"--session {x['会话']}：{_fmt(x)}" for x in alts)


def brief(root, bus=None, n_lead=3):
    """握手时给主位看：这个项目以前的主位对话、各队员最近的会话。"""
    d = load(root, bus)
    if not d["主位"] and not d["队员"]:
        return ""
    lines = ["## 这个项目以前的会话（台账/会话记录.md）",
             "接手老项目先看交接记录；要细节再读下面的对话记录。给队员派活时 agentbus 会按批次和岗位判断接着哪个会话，觉得该接别的就 --session 指定。"]
    for r in sorted(d["主位"], key=lambda x: x.get("最后", ""), reverse=True)[:n_lead]:
        lines.append(f"- 主位 {r['agent']} {r['开始'][5:]}–{r['最后'][11:]}「{' '.join((r.get('第一句') or '').split())}」" + (f" 记录：{r['对话记录']}" if r.get("对话记录") else ""))
    latest = {}
    for r in sorted(d["队员"], key=lambda x: x.get("最后", ""), reverse=True):
        latest.setdefault(r["agent"], r)
    for a, r in latest.items():
        lines.append(f"- 队员 {a} 最近的会话 {_fmt(r)}")
    return "\n".join(lines)


def render(d):
    out = ["# 会话记录", "", "> agentbus 自动写，别手改。换主位、开新对话、隔几天回到这个项目，从这里找以前的会话。新的在上面。", "",
           "## 主位会话", ""]
    leads = sorted(d.get("主位") or [], key=lambda x: x.get("最后", ""), reverse=True)
    for r in leads[:15]:  # md 只列最近的；全量在 json
        out.append(f"- **{r['agent']}** {r['开始']} → {r['最后'][5:]}　「{' '.join((r.get('第一句') or '').split())}」　会话 `{r['会话']}`" + (f"　记录 `{r['对话记录']}`" if r.get("对话记录") else ""))
    if not d.get("主位"):
        out.append("（还没有）")
    out += ["", "## 队员会话", ""]
    by = {}
    for r in d.get("队员") or []:
        by.setdefault(r["agent"], []).append(r)
    for a, rows in sorted(by.items()):
        out += [f"### {a}", ""]
        rows = sorted(rows, key=lambda x: x.get("最后", ""), reverse=True)
        if len(rows) > 6:
            out.append(f"（共 {len(rows)} 个会话，这里列最近 6 个；全部在同目录的 会话记录.json）")
        for r in rows[:6]:
            out.append(f"- 会话 `{r['会话']}`：{'、'.join(r['批次']) or '没记批次'} · {'、'.join(r['岗位']) or '没记岗位'} · {r['单数']} 单 · {r['开始'][5:]} → {r['最后'][5:]}"
                       + (f" · 上一单读入约 {r['上一单读入'] // 10000} 万 token" if r.get("上一单读入") else ""))
            out.append(f"  - 第一单：{r.get('第一单') or ''}；最近一单：{r.get('最近一单') or ''}")
            if r["记录"]:
                out.append("  - 记录：" + "、".join(f"`{x}`" for x in r["记录"][-3:]))
        out.append("")
    if not by:
        out.append("（还没有）")
    return "\n".join(out) + "\n"


def rel(p, root):
    try:
        return os.path.relpath(p, root) if str(p).startswith(str(root)) else str(p)
    except ValueError:
        return str(p)
