"""本地共享记忆。台账和项目文档原地引用，候选须经人工确认。"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

import config


def bucket(name, root):
    return hashlib.sha256((str(name) + "\n" + str(Path(root).resolve())).encode()).hexdigest()[:20]


def _store():
    return config.HOME / "shared"


def _read(path):
    try:
        if path.is_symlink() or path.stat().st_size > 16384:
            return
        meta, text = path.read_text("utf-8").split("\n\n", 1)
        r = json.loads(meta.removeprefix("<!-- ").removesuffix(" -->"))
        if r.get("id") == path.stem:
            r["text"] = text.strip()
            return r
    except (OSError, UnicodeError, TypeError, ValueError, AttributeError):
        return


def _write(row):
    d = _store() / row["bucket"]
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    if d.is_symlink() or d.parent.is_symlink():
        raise ValueError("共享记忆目录不能是链接")
    path = d / (row["id"] + ".md")
    meta = json.dumps({k:v for k,v in row.items() if k != "text"}, ensure_ascii=False)
    tmp = path.with_suffix(".tmp-" + str(os.getpid()))
    tmp.write_text("<!-- " + meta + " -->\n\n" + row["text"] + "\n","utf-8")
    tmp.chmod(0o600)
    os.replace(tmp, path)
    return row


def entries(name, root, batch="", agent="", review=False):
    rows=[]
    for area in (bucket(name, root), "global"):
        folder = _store() / area
        if folder.is_symlink() or _store().is_symlink():
            continue
        for f in folder.glob("*.md"):
            r=_read(f)
            if not r or r.get("bucket") != area:
                continue
            if not review and (r.get("state") != "approved" or
                    (r.get("batch") and r["batch"] != batch) or
                    (r.get("agent") and r["agent"] != agent)):
                continue
            if review == "all" or r.get("state") != "archived":
                rows.append(r)
    return sorted(rows,key=lambda r:r.get("time",0),reverse=True)


def propose(name,root,text,*,scope="project",agent="",batch="",source="手动"):
    import streams
    text = str(text).strip()
    if not text or len(text)>1200 or streams.clean(text) != text or "\x00" in text:
        raise ValueError("请写 1 至 1200 字，去掉密钥和二进制数据")
    if scope not in ("project","global","batch","agent") or (scope=="batch" and not batch) or (scope=="agent" and not agent):
        raise ValueError("请指定有效的记忆范围、批次或队员")
    area = "global" if scope=="global" else bucket(name,root)
    row=dict(bucket=area,scope=scope,agent=agent[:70] if scope=="agent" else "",
             batch=batch[:160] if scope=="batch" else "",text=text)
    key=json.dumps(dict(row,text="".join(text.split()).casefold()),ensure_ascii=False,sort_keys=True)
    row.update(id=hashlib.sha256(key.encode()).hexdigest()[:20],state="pending",source=streams.clean(source)[:120],time=int(time.time()))
    with config.locked("shared-memory"):
        old=_read(_store()/area/(row["id"]+".md"))
        if old and old.get("state") != "archived":
            return old
        return _write(row)


def review(name, root, key, approve):
    with config.locked("shared-memory"):
        row=next((r for r in entries(name,root,review="all") if r["id"]==key),None)  # 归档的也认，点错了能撤回
        if not row:
            raise ValueError("找不到这条候选")
        row.update(state="approved" if approve else "archived",time=int(time.time()))
        return _write(row)


def _document(base, value):
    if not isinstance(value,str) or not value.strip() or "\0" in value:
        return
    rel=Path(value.strip())
    if rel.is_absolute() or any(x.startswith(".") or x in {"node_modules","packs","playbook","历史","归档"} for x in rel.parts):
        return
    p=base/rel
    if p.suffix.casefold() not in {".md",".txt",".markdown"} or p.stem.endswith(("-归档","-旧版")):
        return
    try:
        if p.resolve()==p and p.is_file() and p.stat().st_size<=512000:
            return p
    except (OSError, ValueError, RuntimeError):
        return


def batch_document(base,m,batch):
    if isinstance(batch,str) and batch and Path(batch).name==batch and isinstance(m.get("台账"),str) and m["台账"]:
        return _document(base,str(Path(m["台账"]).parent/"批次"/(batch+".md")))


def _manual(base,item,agent):
    # 允许清单为人附加括号说明，保留文件名中合法的空格与括号。
    if not isinstance(item,str):
        return
    direct=_document(base,item)
    if direct:
        return direct
    match=re.match(r"^\s*([^（(]+?\.(?:md|txt|markdown))\s*(?:[（(]|的最后)",item,re.I)
    if not match:
        return
    name=match[1]
    if name=="AGENTS.md" and "GEMINI.md" in item and config.sender_id(agent)=="gemini":
        return _document(base,"GEMINI.md") or _document(base,name)
    return _document(base,name)


def guides(root,m,batch,agent):
    """只沿清单和手册点名的入口，不扫描项目树，不复制或写回项目文档。"""
    base=Path(root).resolve()
    scoped=batch_document(base,m,batch)
    if scoped:
        yield "本批台账",scoped
    ledger=Path(m["台账"]) if isinstance(m.get("台账"),str) and m["台账"].strip() else None
    ledger=ledger.with_suffix(".md") if ledger and ledger.name else None
    for key in ("开工必读","项目经验","复盘经验","交接记录","SOP"):
        items=m.get(key) or []
        for item in items if isinstance(items,list) else [items]:
            p=_manual(base,item,agent)
            if not p or (scoped and ledger and p==base/ledger):
                continue
            if p==base/str(m.get("交接记录") or ""):
                yield "交接记录",p
                continue
            yield key,p
            if key=="开工必读" and p.name in ("AGENTS.md","GEMINI.md"):
                try:
                    manual=p.read_text("utf-8",errors="replace")
                except OSError:
                    continue
                for ref in ("复盘经验/00-索引.md","复盘经验/通用经验.md"):
                    if ref in manual and (guide:=_document(base,ref)):
                        yield "复盘经验",guide


def documents(root,batch=None,agent=""):
    base=Path(root).resolve()
    m=config.manifest(root=str(base))
    batch=m.get("当前批次","") if batch is None else batch
    seen=set()
    indexes=[]
    for key,p in guides(base,m,batch,agent):
        if p in seen:
            continue
        seen.add(p)
        yield key,p
        if p.name=="00-索引.md":
            indexes.append(p)
        if len(seen)>=32:
            return
    # 只跟进索引明确标出的当前文档一层，防止递归、软链接和归档回流。
    for index in indexes:
        try:
            refs=re.findall(r"`([^`\r\n]{1,180}\.(?:md|txt|markdown))`",index.read_text("utf-8",errors="replace"),re.I)
        except OSError:
            continue
        for ref in dict.fromkeys(refs):
            if any(x in ref for x in ("<",">","*","..")) or Path(ref).is_absolute():
                continue
            p=_document(base,str(index.parent.relative_to(base)/ref))
            if p and p not in seen:
                seen.add(p)
                yield "复盘经验",p
                if len(seen)>=32:
                    return


def terms(q):
    q=q.casefold()[:400]
    parts=set(re.findall(r"[a-z0-9_]{2,}|[\u3400-\u9fff]",q))
    return {s for s in parts if len(s)>1} | {a+b for a,b in zip(q,q[1:]) if a>="\u3400" and b>="\u3400"}


def rank(rows, query, limit):
    query=str(query or "").casefold().strip()
    words=terms(query)
    def score(row):
        body=(row["text"]+" "+row.get("source","")).casefold()
        return (20 if query in body else 0)+sum(1 for w in words if w in body)
    ranked=sorted(((score(r),r) for r in rows),key=lambda t:-t[0])
    return [r for v,r in ranked if v>0][:limit]


def search(name,root,query="",agent="",batch=""):
    import streams,reqs
    if not batch:
        batch=config.manifest(root=str(root)).get("当前批次") or ""
    rows=[dict(text=streams.clean(str(r["内容"]))[:500],source="台账 "+str(r["id"]),scope="ledger")
          for r in reqs.effective(batch,name) if not r.get("批次") or r.get("批次")==batch]
    for key,p in documents(root,batch,agent):
        try:
            text=config.last_handoff(root,batch=batch) if key=="交接记录" else p.read_text("utf-8",errors="replace")
            paragraphs=re.split(r"\n(?=[#|])|\n\s*\n",text)
        except OSError:
            continue
        for block in paragraphs[:360]:
            if block.strip():
                rows.append(dict(source=key+" · "+str(p.relative_to(Path(root).resolve())),
                    scope="document",text=streams.clean(block.strip())[:550]))
    rows+=entries(name,root,batch,agent)
    return rank(rows,query,12) if query else rows[:12]


def brief(name, root, agent, batch, tag, task):
    """仅发送经确认且匹配的短条目。项目文档保持单一来源。"""
    import streams
    rows=entries(name,root,batch,agent)
    query=" ".join(filter(None,[tag,task]))
    picked=rank(rows,query,4) if query else [r for r in rows if r.get("scope") in ("agent","global")][:2]
    if not picked:
        return ""
    return "## 已确认的参考记忆（冲突时以当前指令、有效台账和项目规程为准）\n" + "\n".join(
        "- ["+r["id"][:6]+"] "+streams.clean(r["text"])[:220] for r in picked)[:760]
