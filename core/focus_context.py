"""只读前台活动的归属。目录、会话号、对话内容、窗口标题都不会写入统计库。"""
import datetime as dt
import hashlib
import os
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import config
import desk
import presence

NONE=("", "")
WORK={"创作","AI"}
RECENT=90


def tokens(project,sid):
    def token(value):
        return hashlib.blake2s(value.encode("utf8"),digest_size=12).hexdigest() if value else ""
    if not project or project in {config.GENERAL,"通用"}:
        project=""
    return token(project),token(sid)


def _timestamp(head):
    m=re.search(rb'"(?:timestamp|created_at)"\s*:\s*"([0-9T:Zz.+-]+)"',head)
    return dt.datetime.fromisoformat(m[1].decode().replace("Z","+00:00")).timestamp() if m else 0


def _meta(row):
    return re.split(rb'"(?:message|content|output|text)"\s*:',row[:480],1)[0]


def _input(agent,head):
    if agent=="gemini":
        return bool(re.search(rb'"type"\s*:\s*"USER_INPUT"',head)
                    and re.search(rb'"source"\s*:\s*"USER_EXPLICIT"',head))
    return bool(re.search(rb'"type"\s*:\s*"event_msg"',head)
                and re.search(rb'"payload"\s*:\s*\{\s*"type"\s*:\s*"(?:task_started|user_message)"',head))


@lru_cache(maxsize=72)
def _mark(agent,path,version):
    # 只取完整事件的类型、来源和时间。工具内的引用、后台派活、子对话均不算。
    if agent=="codex":
        import activity
        header=activity._codex_head(str(path))
        if not header or activity._background_codex(header):
            return None
        if header.get("source")!="vscode" and "desktop" not in str(header.get("originator") or "").lower():
            return None
        sid=header.get("id")
        cwd=header.get("cwd") or ""
    else:
        sid=path.parents[2].name
        cwd=""
        with path.open("rb") as f:
            if not _input(agent,_meta(f.readline(480))):
                return None
    if not isinstance(sid,str) or not sid:
        return None
    chunk=presence.tail(path,384*1024)
    for line in reversed(chunk.rpartition(b"\n")[0].splitlines()):
        if line.startswith(b"{") and _input(agent,_meta(line)):
            return _timestamp(_meta(line)),sid,cwd
    return None


@lru_cache(maxsize=8)
def _recent(home,agent,tick):
    pattern=(".codex/sessions/*/*/*/*.jsonl" if agent=="codex" else
             ".gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl")
    marks=[]
    for path in presence.recent_paths(home,pattern,RECENT+3,20):
        try:
            mark=_mark(agent,path,presence.file_key(path))
            if mark:
                marks.append(mark)
        except (OSError,TypeError,ValueError,AttributeError,OverflowError):
            continue
    return sorted(marks,reverse=True)


def _viewed(home):
    path=home/presence.OC
    if not path.is_file():
        return []
    with closing(presence.connect(path)) as c:
        return list(c.execute("""SELECT time_viewed/1000.0,id,directory FROM session_v2
            WHERE time_archived IS NULL AND time_viewed>0 AND fork_session_id IS NULL
            ORDER BY time_viewed DESC LIMIT 2"""))


def _project(agent,sid,cwd,t):
    conv=sid[:12]
    choices=set()
    for f,key in ((config.HOME/"joined.json","agent"),(config.ROOMS_FILE,"lead")):
        data=config.load_json(f,{})
        entry=data.get(conv) if isinstance(data,dict) else None
        if not isinstance(entry,dict) or entry.get("declined") or entry.get(key)!=agent:
            continue
        root=entry.get("cwd")
        if isinstance(root,str) and os.path.isabs(root):
            choices.add(config.project_of_dir(root,registered_only=True))
    if cwd and isinstance(cwd,str) and os.path.isabs(cwd):
        choices.add(config.project_of_dir(cwd,registered_only=True))
    if desk.file().is_file():
        try:
            with closing(sqlite3.connect(desk.file().as_uri()+"?mode=ro",uri=True,timeout=.04)) as db:
                choices.update(name for name, in db.execute("""SELECT DISTINCT project FROM groups
                    WHERE owner=? AND conv IN (?,?) AND last>=? AND last<=?
                    AND project IS NOT NULL AND project<>? LIMIT 2""",(agent,conv,sid,t-86400,t+2,config.GENERAL)))
        except sqlite3.Error:
            pass
    choices.discard(None)
    choices.discard("")
    choices.discard(config.GENERAL)
    return choices.pop() if len(choices)==1 else ""


def resolve(bundle,t,entered=None):
    """仅关联前台应用最近的用户轮次或查看事件。后台执行、多个模糊候选都留空。"""
    agent=presence.BUNDLES.get(bundle)
    home=Path.home()
    try:
        if agent in ("codex","gemini"):
            marks=_recent(home,agent,int(t)//2)
        elif agent=="opencode":
            marks=_viewed(home)
        else:
            import desktop_clients
            if not bundle:
                return NONE
            ids=[k for k,v in desktop_clients.registry().items() if v.get("bundle","").casefold()==bundle.casefold()]
            if len(ids)!=1:
                return NONE
            agent=ids[0]
            marks=sorted(((w["t"],w["conv"],w["cwd"]) for w in desktop_clients.joined_windows(ids,t)),reverse=True)
        if not marks:
            return NONE
        at,sid,cwd=marks[0]
        if not sid or not -2<=t-at<=RECENT or (entered is not None and at<entered-4):
            return NONE
        if len(marks)>1 and at-marks[1][0]<1:
            return NONE
        return tokens(_project(agent,sid,cwd,t),agent+":"+sid)
    except (OSError,TypeError,ValueError,sqlite3.Error,AttributeError,RuntimeError):
        return NONE


def control(since,until):
    """派活按开始时间计数；待验收、退回和失败只计本期交付的最终版本。"""
    out=dict(available=True,dispatched=0,parallel_projects=0,running=0,queued=0,waiting=0,changes=0,failed=0)
    try:
        if not desk.file().exists():
            return out
        with closing(sqlite3.connect(desk.file().as_uri()+"?mode=ro",uri=True,timeout=.08)) as c:
            projects=set()
            jobs=c.execute("""SELECT g.project,w.start,w.end,w.state,w.review,f.child
                FROM work w JOIN groups g ON g.g=w.g LEFT JOIN follows f ON f.parent=w.id
                WHERE w.end IS NULL OR (w.start<=? AND (w.start>=? OR w.end>=?))""",(until,since,since))
            for name,start,end,state,review,child in jobs:
                if since<=start<=until:
                    out["dispatched"]+=1
                if child:
                    continue
                if end is None and state in ("running","steering","stopping","queued","staged"):
                    queued=state in ("queued","staged")
                    out["queued" if queued else "running"]+=1
                    if not queued and name and name!=config.GENERAL:
                        projects.add(name)
                elif end is not None and since<=end<=until:
                    if state in ("replied","taken") and not review:
                        out["waiting"]+=1
                    elif review=="changes":
                        out["changes"]+=1
                    elif state=="failed":
                        out["failed"]+=1
            out["parallel_projects"]=len(projects)
    except (OSError,TypeError,sqlite3.Error):
        out["available"]=False
    return out


class Flow:
    """只在工作中断或有证据的项目转换时切段，不用换应用的次数打分。"""
    def __init__(self):
        self.projects=set()
        self.project_app=""
        self.unknown=self.handoffs=self.sessions=self.interruptions=self.changes=0
        self.longest=self.streak=0
        self.last=self.project=self.sid=""

    def push(self,app,kind,seconds,linked,keys,bar):
        if not linked:
            self.streak=0
            self.project=self.sid=self.last=""
        if kind not in WORK:
            if self.streak and kind!="离开":
                self.interruptions+=1
                bar["breaks"]+=1
            self.streak=0
            self.project=self.sid=self.last=""
            return
        project,sid=keys
        if not project:
            self.unknown+=seconds
        else:
            self.projects.add(project)
            if self.project and self.project!=project:
                self.changes+=1
                bar["breaks"]+=1
                self.streak=0
            elif self.project and self.project_app and self.project_app!=app:
                self.handoffs+=1
            self.project=project
            self.project_app=app
        if self.last==app and sid and self.sid and sid!=self.sid:
            self.sessions+=1
        self.sid=sid
        self.last=app
        self.streak+=seconds
        self.longest=max(self.longest,self.streak)

    def summary(self,switches):
        return dict(total=self.interruptions+self.changes,interruptions=self.interruptions,
                    project_changes=self.changes,app_changes=switches,session_changes=self.sessions,handoffs=self.handoffs)

