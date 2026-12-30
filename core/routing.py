"""派活前的同源检查。窗口和被派出的队员携带身份，项目偏好只参与候选排序。"""
import os
from pathlib import Path
import config


def actor(claim=None, detected=None):
    actual = config.sender_id(config.whoami() if detected is None else detected)
    return actual if actual != "unknown" else config.sender_id(claim)


def family(key, agents):
    key = config.sender_id(str(key or ""))
    a = agents.get(key, {})
    exe = a.get("bin") or ""
    if isinstance(a.get("cmd"), list) and a["cmd"]:
        exe = a["cmd"][0]
    if a.get("run") in ("gemini", "agy") or Path(str(exe)).stem.casefold() in ("agy", "gemini"):
        return "gemini"
    return config.sender_id(a.get("clone_of") or key).casefold()


def exclusions(me, agents):
    return {family(a, agents) for a in [me, *os.getenv("AGENTBUS_CHAIN", "").split(",")] if a and a != "unknown"}


def reason(key, me, agents):
    if config.sealed(agents.get(key) or {"id": key}):
        return config.CLAUDE_SEALED
    f = family(key, agents)
    if f in exclusions(me, agents):
        return "已拦截自派。%s 是本单的主位、上游或同一执行器的分身。请直接完成，或另选其他队员。" % (agents[key].get("name") or key)
    if me == "unknown" and f == "gemini":
        return "无法确认发单窗口，已暂停派给反重力以免自派。请先从主位接入 Bus，或在独立终端写明 --from。"
    return ""


def candidates(cfg, label, me, agents, *, ready=True):
    rows=[r for r in config.who(cfg, label) if not reason(r["id"], me, agents)
            and (not ready or config.dispatch_backend(agents[r["id"]]))]
    first=(cfg.get("_temporary") or {}).get(label)
    if first and first in agents and not reason(first,me,agents) and (not ready or config.dispatch_backend(agents[first])):
        rows=[dict(id=first,name=agents[first]["name"],level="prefer",via="临时指定",in_office=True)]+[r for r in rows if r["id"]!=first]
    return rows


def resolve(cfg, target, me):
    agents = config.agents_dict(cfg)
    token = str(target or "").strip().casefold()
    key = next((k for k, a in agents.items() if token in (k.casefold(), str(a["name"]).casefold())), None)
    if key is None and config.sender_id(token) == "gemini" and "gemini" in agents:
        key = "gemini"
    if key is None:
        kind, label = config.resolve_tag(target)
        rows = candidates(cfg, label, me, agents) if kind.startswith("tag:") else []
        if not rows:
            raise ValueError(f"「{label}」没有其他可用队员。已排除主位、上游、封印和不可用的执行器，请直接完成或另选。")
        return rows[0]["id"], label
    blocked = reason(key, me, agents)
    if blocked:
        raise ValueError(blocked)
    return key, None


def office(cfg, me):
    own = (cfg.get("office_lineups") or {}).get(me)
    if not own:
        return cfg
    return dict(cfg, roster=dict(cfg["roster"], office=own.get("office", [])), jobs=own.get("jobs") or cfg["jobs"])


def extend_chain(me):
    chain = os.getenv("AGENTBUS_CHAIN", "").split(",")
    return ",".join(x for x in [*chain, me] if x and x not in ("unknown", "user"))
