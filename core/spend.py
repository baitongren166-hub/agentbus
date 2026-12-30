"""消耗明细：把账本整理成一单一行，界面在本地按时间、项目、批次、队员、岗位随意切。

三种额度各算各的，不硬加：DeepSeek 是真金白银（余额差），GPT 是周额度百分比（和付费 credits），
token 所有队员都有。拿不到数据的单照实标出来，不当成 0。
"""
import threading
import time

import config
import streams

_lock = threading.Lock()
_cache = {"key": None, "rows": []}


def _codex_like(agent, agents):
    return str((agents.get(agent) or {}).get("run") or agent).startswith("codex")


def _tokens(r, agents):
    """(新输入, 缓存命中, 输出)。codex 报的输入里已经含缓存，直接相加会算两遍。"""
    t = r.get("tokens") or {}
    i, c, o = (max(0, int(t.get(k) or 0)) for k in ("input", "cache", "output"))
    if _codex_like(r.get("agent"), agents) and c <= i:
        i -= c
    return i, c, o


def _title(r):
    text = streams.clean(str(r.get("title") or r.get("task") or "")).strip()
    line = next((x.strip(" #*-　") for x in text.splitlines() if x.strip(" #*-　")), "")
    return line[:60] or "未写任务"


def rows():
    try:
        st = config.LEDGER.stat()
    except FileNotFoundError:
        return []
    key = (st.st_ino, st.st_size, st.st_mtime_ns)
    with _lock:
        if _cache["key"] == key:
            return _cache["rows"]
        agents = config.agents_dict(config.load_config())
        out = []
        for r in config._merge_overlaps(config._settled()):
            c, b = r.get("cost") or {}, r.get("billing") or "none"
            num = lambda k: max(0.0, float(c[k])) if isinstance(c.get(k), (int, float)) else 0.0  # 中途充值、额度重置会出负数
            i, h, o = _tokens(r, agents)
            metered = b in ("deepseek", "codex")
            out.append({
                "id": r.get("id", ""), "t": int(r.get("start") or 0), "s": int(r.get("seconds") or 0),
                "p": r.get("project") or "无项目", "b": r.get("batch") or "", "a": r.get("agent") or "",
                "g": r.get("tag") or "", "n": _title(r), "m": str(r.get("brain") or ""),
                "cny": round(num("cny"), 4) if b == "deepseek" else 0, "wk": round(num("weekly"), 2) if b == "codex" else 0,
                "cr": round(num("credits"), 3) if b == "codex" else 0, "ti": i, "tc": h, "to": o,
                # 0 = 这一单没记到花费，1 = 准，2 = 几单同时跑、按比例分的，3 = 这种队员本来就没有花费读数
                "k": 3 if not metered else 0 if not c.get("ok") else 2 if c.get("merged") else 1,
                "ok": bool(r.get("ok")), "d": bool(r.get("desk_group")),
            })
        out.sort(key=lambda r: r["t"])
        _cache.update(key=key, rows=out)
        return out


def detail(key):
    """一单的全部底细：交代、回复、谁派的、接的哪次会话、同一会话前后几单。只读账本。"""
    book = config._settled()
    r = next((x for x in book if x.get("id") == key), None)
    if not r:
        raise ValueError("账本里没有这一单")
    conv = r.get("conv") or ""
    chain = sorted((x for x in book if conv and x.get("conv") == conv and x.get("agent") == r.get("agent")), key=lambda x: x.get("start") or 0)
    at = next((i for i, x in enumerate(chain) if x.get("id") == key), 0)
    clean = lambda v: streams.clean(str(v or "")).strip()
    return {"id": key, "task": clean(r.get("task")), "reply": clean(r.get("reply")), "frm": r.get("frm") or "", "end": r.get("end") or 0,
            "status": r.get("status") or "", "backend": r.get("backend") or "", "note": (r.get("cost") or {}).get("note") or "",
            "why": r.get("会话决定") or "", "overlap": list(r.get("overlap") or []), "turn": at + 1, "turns": len(chain),
            "chain": [x.get("id") for x in chain[max(0, at - 4):at + 5]]}


def report(days=0):
    days = max(0, int(days or 0))
    since = time.time() - days * 86400 if days else 0
    data = [r for r in rows() if r["t"] >= since]
    return {"now": time.time(), "rows": data}


def summary(days=7):
    """给问答助手看的一小段：最近几天各项目花了多少。"""
    now = time.localtime()
    start = time.mktime((now.tm_year, now.tm_mon, now.tm_mday - max(0, int(days) - 1), 0, 0, 0, 0, 0, -1))
    per, total = {}, {"单": 0, "元": 0.0, "GPT周额度%": 0.0, "token": 0}
    for r in rows():
        if r["t"] < start:
            continue
        for d in (total, per.setdefault(r["p"], dict.fromkeys(total, 0))):
            d["单"] += 1
            d["元"] = round(d["元"] + r["cny"], 2)
            d["GPT周额度%"] = round(d["GPT周额度%"] + r["wk"], 1)
            d["token"] += r["ti"] + r["tc"] + r["to"]
    top = sorted(per.items(), key=lambda kv: -kv[1]["token"])[:8]
    return {"从": time.strftime("%m-%d", time.localtime(start)), "合计": total, "按项目": dict(top)}
