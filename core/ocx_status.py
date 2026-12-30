"""只读本地 GPT 请求元数据。每条会话独立恢复，不把 OpenCodex 会话标识发给界面。"""
import hashlib
import json
import os
import re
import stat
import time
from functools import lru_cache
from pathlib import Path

TAIL_BYTES = 2 * 1024 * 1024
BLOCK = 64 * 1024
STALE_SECONDS = 120


def _gpt_request(row):
    """仪表板的模型列优先。空字段允许回退，拒绝后台审查与实际转给非 GPT 的记录。"""
    def model(key):
        value=row.get(key)
        if not isinstance(value,str):
            return ""
        return re.split(r"[/:]",value.strip().casefold())[-1].strip()
    requested=model("requestedModel")
    shown=model("model") or requested or model("resolvedModel") or model("servedModel")
    served=model("servedModel") or model("resolvedModel") or shown
    def gpt(name):
        return name=="gpt" or name.startswith("gpt-")
    return gpt(shown) and gpt(served) and requested!="codex-auto-review"


def _reverse_rows(f, size):
    """限量倒读；跳过损坏或超长的单行，不把日志全文常驻内存。"""
    floor = max(0, size - TAIL_BYTES)
    end, carry = size, b""
    while end > floor:
        start = max(floor, end - BLOCK)
        f.seek(start)
        data = f.read(end-start) + carry
        head, *lines = data.split(b"\n")
        carry = head if len(head) <= BLOCK else b""
        yield from reversed(lines)
        end = start
    if not floor and carry:
        yield carry


@lru_cache(maxsize=1)
def _read(path, identity):
    # 同一会话按请求时间取最新，时间相同时以最后落盘为准。跨会话绝不互相清除。
    recent, flashes = {}, {}
    old = 0
    cutoff = (time.time() - STALE_SECONDS - 10) * 1000
    with path.open("rb") as f:
        for line in _reverse_rows(f,identity[2]):
            if not line.startswith(b"{"):
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            at = row.get("timestamp")
            if type(at) is not int or not 1_000_000_000_000 <= at < 10_000_000_000_000:
                continue
            old = old + 1 if at < cutoff else 0
            if old > 32 and recent:
                break
            if not _gpt_request(row):
                continue
            key = row.get("conversationId")
            key = key.strip() if isinstance(key,str) and len(key) <= 128 else ""
            status = row.get("status")
            status = status if type(status) is int and 100 <= status <= 599 else None
            if key not in recent or recent[key][0] < at:
                recent[key] = at,status
            if status and status>=400 and at>flashes.get(key,(0,))[0]:
                flashes[key] = at,status
    return recent, flashes


def _results():
    path = Path.home() / ".opencodex" / "usage.jsonl"
    try:
        st = path.stat()
        if not stat.S_ISREG(st.st_mode) or not st.st_size:
            return {},{}
        return _read(path, (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns))
    except OSError:
        return {},{}


def _stale(at, now):
    return not -5 <= now - at / 1000 < STALE_SECONDS


def _summary(rows, now):
    if not rows:
        return None
    def priority(item):
        at, code = item
        severity = (2 if code >= 500 else 1) if code and code>=400 and not _stale(at,now) else 0
        return severity, at
    at, code = max(rows.values(),key=priority)
    return dict(code=code,at=at,stale=_stale(at,now)) if code else None


def latest():
    return _summary(_results()[0],time.time())


# OpenCodex 在日志里用会话 ID 的 SHA-256 前 32 位。只在本机做等值匹配；
# 返回临时标签用于保持圆点位置，标签随本地服务重启而更新。
_LABEL_KEY = os.urandom(16)


def _slot(s):
    return hashlib.blake2s(s.encode(),key=_LABEL_KEY,digest_size=8).hexdigest()


def status(sessions=(),running=()):
    now=time.time()
    rows,recent_failures=_results()
    active={}
    for x in sessions:
        if x.get("agent")=="codex" and isinstance(x.get("thread"),str) and x["thread"]:
            active[x["thread"]]=dict(agent="codex",via=x.get("via") or "unknown")
    for job in running:
        name=job.get("agent") or ""
        if job.get("queued") or (job.get("kind")!="codex" and not re.fullmatch(r"codex(?:-\d+)?",name)):
            continue
        sid=job.get("session")
        model=str(job.get("model") or "").strip()
        if model and not _gpt_request({"model":model}):
            continue
        if isinstance(sid,str) and sid:
            active[sid]=dict(agent=name,via="cli",job=job.get("id"))
    consumed={}
    lanes=[]
    for sid,record in sorted(active.items(),key=lambda item:(item[1]["via"]!="desktop",str(item[0]))):
        if not isinstance(sid,str) or not sid.strip():
            continue
        digest=hashlib.sha256(sid.strip().encode()).hexdigest()[:32]
        matches=[k for k in (sid,digest) if k in rows]
        lane=_slot(digest if digest in matches or not matches else sid)
        consumed.update({key:lane for key in matches})
        at,code=max((rows[k] for k in matches),key=lambda item:item[0],default=(0,None))
        if _stale(at,now):
            code,at=None,0
        lanes.append(dict(record,key=lane,at=at,code=code))
    unknown=[dict(code=code,at=at,key=_slot(k)) for k,(at,code) in rows.items()
             if k not in consumed and code and code>=400 and not _stale(at,now)]
    # 后一请求可能在下次 HUD 刷新前就成功。同一轮异常仍需通知一次，但不要染红已恢复的会话。
    flashes=[dict(code=code,at=at,key=consumed.get(k) or _slot(k)) for k,(at,code) in recent_failures.items()
             if 0<=now-at/1000<4 and rows[k][0]>=at and rows[k][1] and rows[k][1]<400]
    return _summary(rows,now),dict(lanes=lanes,unmatched=unknown,flashes=flashes)
