"""需求台账：客户的要求从哪儿来（飞书、聊天、电话）都先原样记一笔，再拆成一条条可检查的要求。

- 原话：主人转来的原文，一字不改，带来源和时间。主人可以在飞书私聊机器人发「需求 …」直接记，也可以让主位用 agentbus_req 记。
- 条目：主位把原话拆成的单条要求，每条写清适用哪批、是新增 / 修改 / 和旧要求矛盾 / 重复 / 澄清，以及怎么检查（检查项）。
  矛盾的先标「待确认」，等主人拍板；修改会把被替代的旧条目作废。
- 生效的条目在派活时自动附进任务书（原话也附上），主位转述丢不掉。
- 新条目生效时：通知本批正在跑的单子（补一句），并跑项目登记的「需求变更」脚本（有的话）。
数据归项目：项目清单（项目.json）的「台账」指向的 json，项目里任何 agent 不接 agentbus 也能直接读写；
没有清单的项目放在总线目录的 需求台账.json。写完跑清单里的「台账生成」（生成人看的 md）。纯记录和规则，不调模型；拆条是主位的活。
「经验」是主人自己总结的做法，和客户要求一样派活时附上，但不触发需求变更。
"""
import json
import subprocess
import sys
import time
from pathlib import Path

from config import HOME, load_json, manifest, project, projects, run_project_cmd, update_json

KINDS = ("新增", "修改", "矛盾", "重复", "澄清", "经验")


def _empty():
    return {"原话": [], "条目": []}


def _file(name=None):
    pname, root, bus, _ = project(name)
    m = manifest(root=str(root)) if pname else {}
    return root / m["台账"] if m.get("台账") else bus / "需求台账.json"


def _write(name, fn):
    """改台账（在锁里），再让项目重新生成人看的版本。"""
    update_json(_file(name), fn, default=_empty())
    pname, root, _, _ = project(name)
    cmd = manifest(root=str(root)).get("台账生成")
    if cmd:
        try:
            run_project_cmd(root, cmd, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass


def _now():
    return time.strftime("%Y-%m-%d %H:%M")


def _next(rows, prefix):
    return f"{prefix}{max([int(r['id'][1:]) for r in rows] or [0]) + 1}"


def load(name=None):
    d = load_json(_file(name), _empty())
    return {"原话": d.get("原话") or [], "条目": d.get("条目") or []}


def record(text, source="聊天", batch="", name=None):
    """记一段原话，返回它的编号。"""
    text = (text or "").strip()
    if not text:
        raise ValueError("原话是空的")
    out = {}

    def put(d):
        out["id"] = _next(d["原话"], "R")
        d["原话"].append({"id": out["id"], "时间": _now(), "来源": source, "批次": batch, "原文": text, "已拆": False})
    _write(name, put)
    return out["id"]


def add_items(raw_id, items, name=None):
    """把原话拆出的条目记进台账。items 每项：内容、批次（空 = 全部）、类型（KINDS）、检查项、替代（被它改掉的旧条目编号）。
    返回 (新条目, 这次真正生效的条目, 生效后做了什么)。"""
    made = []

    def put(d):
        raw = next((r for r in d["原话"] if r["id"] == raw_id), None)
        if not raw:
            raise ValueError(f"没有原话 {raw_id}")
        for it in items:
            kind = it.get("类型") or "新增"
            if kind not in KINDS:
                raise ValueError(f"类型只能是 {'、'.join(KINDS)}")
            if not (it.get("内容") or "").strip():
                raise ValueError("条目内容是空的")
            row = {"id": _next(d["条目"], "Q"), "原话": raw_id, "时间": _now(), "内容": it["内容"].strip(),
                   "批次": it.get("批次", raw.get("批次") or ""), "类型": kind, "检查项": (it.get("检查项") or "").strip(),
                   "替代": list(it.get("替代") or []),
                   "状态": {"矛盾": "待确认", "重复": "作废"}.get(kind, "生效")}
            if it.get("提出"):
                row["提出"] = it["提出"]
            if row["状态"] == "生效":
                _retire(d, row)
            d["条目"].append(row)
            made.append(row)
        raw["已拆"] = True
    _write(name, put)
    live = [r for r in made if r["状态"] == "生效"]
    notices = on_change(live, name) if live else []
    return made, live, notices


def _retire(d, row):
    for old in d["条目"]:
        if old["id"] in row["替代"] and old["状态"] != "作废":
            old["状态"], old["作废原因"] = "作废", f"被 {row['id']} 替代"


def set_status(item_id, status, note="", name=None):
    """主人拍板：待确认 → 生效 / 作废，或者把生效的作废掉。"""
    if status not in ("生效", "作废"):
        raise ValueError("状态只能改成 生效 或 作废")
    hit = {}

    def put(d):
        row = next((r for r in d["条目"] if r["id"] == item_id), None)
        if not row:
            raise ValueError(f"没有条目 {item_id}")
        row["状态"] = status
        if note:
            row["备注"] = note
        if status == "生效":
            _retire(d, row)
        hit.update(row)
    _write(name, put)
    return hit, (on_change([hit], name) if status == "生效" else [])


def effective(batch="", name=None):
    """对这批生效的条目（批次为空的算全部批次都适用）。"""
    return [r for r in load(name)["条目"] if r["状态"] == "生效" and (not r["批次"] or not batch or r["批次"] == batch)]


def pending(name=None):
    """还要主位或主人处理的：没拆的原话、待确认的矛盾。"""
    d = load(name)
    return [r for r in d["原话"] if not r.get("已拆")], [r for r in d["条目"] if r["状态"] == "待确认"]


def prompt_block(batch="", name=None):
    """派活时附进任务书的一段。没有生效条目就返回空字符串。"""
    rows = effective(batch, name)
    if not rows:
        return ""
    raws = {r["id"]: r for r in load(name)["原话"]}
    lines = ["## 这批的要求（需求台账，生效中；和任务书冲突时以这里为准，拿不准就在回复里提出来）"]
    for r in rows:
        if r["类型"] not in ("经验", "澄清"):  # 澄清是加条撤条这类机械记录，派活不用带
            check = f"（检查：{r['检查项']}）" if r["检查项"] else ""
            who = f"〔{r['提出']}〕" if r.get("提出") else ""
            lines.append(f"- {r['id']} {who}{r['内容']}{check}")
    if any(r["类型"] == "经验" for r in rows):
        lines.append("\n## 主人总结的经验（照做）")
        lines += [f"- {r['id']} {r['内容']}" for r in rows if r["类型"] == "经验"]
    # 原话不再附进任务书（一批常有几 KB），留在台账里；条目和检查项够用，拿不准让队员去翻台账
    lines.append("\n要求的原话在项目的需求台账里（按条目编号找），拿不准就去翻。")
    return "\n".join(lines)


def on_change(rows, name=None):
    """新要求生效：通知本批正在跑的单子，跑项目登记的「需求变更」脚本。返回做了什么（给主位看）。"""
    import jobs
    pname, root, _, _ = project(name)
    done = []
    for batch in sorted({r["批次"] for r in rows}):
        text = "客户有新要求，请按这个调整，已做完的部分对照检查：\n" + "\n".join(
            f"- {r['id']} {r['内容']}" + (f"（检查：{r['检查项']}）" if r["检查项"] else "") for r in rows if r["批次"] == batch)
        for f in sorted((HOME / "running").glob("*.json")):
            rec = load_json(f, {})
            if rec.get("project") != pname or (batch and rec.get("batch") != batch):
                continue
            try:
                jobs.add_note(dict(rec, _file=str(f)), text)
                done.append(f"已通知在跑的单子：{rec.get('agent')}「{rec.get('title') or rec.get('id')}」")
            except ValueError as e:
                done.append(f"没通知到 {rec.get('agent')}：{e}")
        hook = manifest(root=str(root)).get("需求变更") or ((projects().get(pname) or {}).get("on_requirement") if isinstance(projects().get(pname), dict) else None)
        changed = [r["id"] for r in rows if r["批次"] == batch and r["类型"] not in ("澄清", "经验")]  # 澄清、经验不改做法，不用重来
        if hook and batch and changed:  # 例：["工具/某脚本.py", "{批次}", "{原因}"]
            why = "需求变更：" + "、".join(changed)
            p = run_project_cmd(root, hook, 批次=batch, 原因=why)
            done.append(f"跑了需求变更脚本（{batch}）：" + ((p.stdout + p.stderr).strip()[-200:] or f"退出码 {p.returncode}"))
    return done


def summary(batch="", name=None):
    """给主位和界面看的文字版。"""
    d = load(name)
    raws, conflicts = pending(name)
    out = []
    if raws:
        out.append("待拆的原话：\n" + "\n".join(f"- {r['id']} [{r['时间']} · {r['来源']}{' · ' + r['批次'] if r['批次'] else ''}] {r['原文']}" for r in raws))
    if conflicts:
        out.append("待主人确认的矛盾：\n" + "\n".join(f"- {r['id']} {r['内容']}（和 {'、'.join(r['替代']) or '旧要求'} 冲突）" for r in conflicts))
    live = effective(batch, name)
    out.append(f"生效中（{batch or '全部批次'}）：\n" + ("\n".join(
        f"- {r['id']} [{r['批次'] or '全部'}] {r['内容']}" + (f"（检查：{r['检查项']}）" if r["检查项"] else "（⚠️ 还没有检查项）") for r in live) or "- 无"))
    out.append(f"共 {len(d['原话'])} 段原话、{len(d['条目'])} 条条目")
    return "\n\n".join(out)
