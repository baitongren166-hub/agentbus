"""Codex 队员独立存储。桌面端和飞书主位继续使用各自的原生配置。"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import config

# 仅引用资料与配置。不要复制凭据，也不能链接整个 CODEX_HOME、sessions、数据库或记忆。
_SHARED = ("auth.json", "config.toml", "opencodex-catalog.json", "AGENTS.md", "AGENTS.override.md", "hooks.json",
           "rules", "plugins", "vendor_imports")
_PARENT = "AGENTBUS_CODEX_PARENT_HOME"


def _private(path):
    if path.is_symlink():
        raise ValueError("Codex 队员目录不能是链接")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.is_dir() or path.is_symlink():
        raise ValueError("Codex 队员目录异常")
    if os.name == "posix" and path.stat().st_mode & 0o077:
        path.chmod(0o700)


def _share(source, target):
    if target.is_symlink():
        if Path(os.readlink(target)) != source:
            raise ValueError("队员配置链接与登录来源不匹配")
        return
    if target.exists():
        # 空白环境启动时也可能自动产生本地目录，不覆盖用户已有配置。
        if target.is_dir() and target.name in ("rules","plugins","vendor_imports"):
            return
        raise ValueError("队员目录中有同名配置，已保护原文件")
    if source.exists():
        target.symlink_to(source, target_is_directory=source.is_dir())


def _skills(profile, worker):
    # Codex manages skills/.system at startup. Keep that private so the worker cannot
    # update the desktop runtime's built-ins. Link user skills individually.
    source, local = profile/"skills", worker/"skills"
    _private(local)
    if source.is_dir():
        for skill in source.iterdir():
            if skill.name.startswith(".") or not skill.is_dir():
                continue
            target = local/skill.name
            if not target.exists() or target.is_symlink():
                _share(skill, target)


def _rollout(home,sid):
    for pattern in ("sessions/*/*/*/rollout-*-","archived_sessions/rollout-*-"):
        for path in home.glob(pattern+sid+".jsonl"):
            if path.is_file() and path.resolve()==path:
                return path
    return None


def _recorded(sid,root,agent,project):
    """有已结束的 Bus 工单或原有的项目队员记录，才允许从个人目录接旧单。"""
    db=config.HOME/"desk.sqlite3"
    if db.is_file():
        try:
            with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as c:
                rows=c.execute("SELECT root FROM work WHERE kind='codex' AND session=? AND end IS NOT NULL",(sid,))
                if any(path and Path(path).resolve()==root for (path,) in rows):
                    return True
        except sqlite3.Error:
            pass
    if project:
        p=config.projects().get(project) or {}
        if p.get("root") and Path(p["root"]).resolve()==root and p.get("bus"):
            import sessions_log
            bus=Path(p["bus"])
            if any(r.get("会话")==sid and r.get("agent")==agent for r in sessions_log.load(root,bus)["队员"]):
                return True
            if config.load_json(bus/"sessions.json",{}).get(agent)==sid:
                return True
    return False


def _resume(profile,worker,sid,root,agent,project):
    """按需迁入旧派活日志的独立副本。旧目录保持原样，已续写的队员历史永不覆盖。"""
    if not isinstance(sid,str) or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",sid):
        raise ValueError("续跑需要完整的 Codex 队员会话编号")
    if _rollout(worker,sid):
        return
    old=_rollout(profile,sid)
    if not old or not _recorded(sid,root,agent,project):
        raise ValueError("找不到可核验的 Bus 队员历史，未接管个人会话")
    with old.open("rb") as f:
        head=json.loads(f.readline(1024*1024)).get("payload") or {}
    if (head.get("id")!=sid or head.get("originator") not in ("agentbus","codex_exec","agentbus_worker")
            or head.get("source") not in ("vscode","exec","appServer","app_server")
            or not head.get("cwd") or Path(head["cwd"]).resolve()!=root):
        raise ValueError("旧会话来源或项目不匹配，未接管个人会话")
    if old.parent.name=="archived_sessions":
        match=re.match(r"rollout-(\d{4})-(\d{2})-(\d{2})T",old.name)
        if not match:
            raise ValueError("无法确定旧队员会话日期")
        dest=worker/"sessions"/Path(*match.groups())/old.name
    else:
        dest=worker/old.relative_to(profile)
    if dest.resolve()!=dest:
        raise ValueError("队员会话路径异常")
    _private(dest.parent)
    before=old.stat()
    with tempfile.TemporaryDirectory(dir=worker,prefix="import-") as tmp:
        copy=Path(tmp)/"history"
        shutil.copyfile(old,copy)
        copy.chmod(0o600)
        if old.stat().st_mtime_ns!=before.st_mtime_ns or copy.stat().st_size!=before.st_size:
            raise ValueError("原会话仍在更新，请稍后续跑")
        os.link(copy,dest)


def prepare(env, *, session=None, root=None, agent="codex",project=None):
    """只修改派活子进程的环境，先隔离再启动。连续多轮及并发派活共用稳定的队员目录。"""
    default = (Path.home()/".codex").resolve()
    profile = Path(env.get("CODEX_HOME") or default).expanduser().resolve()
    base = config.HOME.resolve()/"codex-workers"
    if base in profile.parents and env.get(_PARENT):
        profile = Path(env[_PARENT]).resolve()
    if base == profile or base in profile.parents or profile in base.resolve().parents or base.is_symlink():
        raise ValueError("Codex 队员存储与个人目录重叠")
    key = "default" if profile == default else hashlib.sha256(os.fsencode(profile)).hexdigest()[:24]
    worker = base/key
    with config.locked("codex-workers"):
        _private(base)
        _private(worker)
        for name in ("sessions", "archived_sessions", "sqlite", "logs"):
            _private(worker/name)
        for p in worker.iterdir():
            if p.is_symlink() and p.name not in _SHARED:
                raise ValueError("Codex 队员数据不能链接到外部")
        for name in _SHARED:
            _share(profile/name,worker/name)
        _skills(profile,worker)
        if session:
            _resume(profile,worker,session,Path(root).resolve(),agent,project)
    for name in ("CODEX_THREAD_ID","CODEX_SESSION_ID","CODEX_TOOL_CALL_ID","CODEX_INTERNAL_ORIGINATOR_OVERRIDE",
                 "CODEX_APP_TOOLS_PIPE_PATH","CODEX_MCP_PARENT_BINDING","CODEX_MCP_PARENT_PID"):
        env.pop(name,None)
    env.update(CODEX_HOME=str(worker), CODEX_SQLITE_HOME=str(worker), AGENTBUS_CODEX_WORKER="1",
               AGENTBUS_CODEX_PARENT_HOME=str(profile))


def flags(env):
    if not env.get("AGENTBUS_CODEX_WORKER"):
        return []
    home = Path(env["CODEX_HOME"])
    return ["-c", "sqlite_home="+json.dumps(str(home),ensure_ascii=False),
            "-c","notify=[]"]



def takeover(key,sid):
    """只将经过校验的目录和队员标记交给终端，绝不导出完整进程环境。"""
    if not isinstance(key,str) or not re.fullmatch(r"default|[0-9a-f]{24}",key):
        raise ValueError("队员目录标识无效")
    home=config.HOME.resolve()/"codex-workers"/key
    if (home.resolve()!=home or not re.fullmatch(r"[0-9a-fA-F-]{36}",sid)
            or not _rollout(home,sid)):
        raise ValueError("独立目录中尚未找到该会话，后台工单保持运行")
    env={"CODEX_HOME":str(home),"CODEX_SQLITE_HOME":str(home),
         "AGENTBUS_CODEX_WORKER":"1","AGENTBUS_DEPTH":"1"}
    cmd=["codex","resume","--include-non-interactive",sid,*flags(env)]
    cfg=home/"config.toml"
    if cfg.is_file() and "[mcp_servers.agentbus]" in cfg.read_text("utf-8",errors="ignore"):
        cmd+=["-c",'mcp_servers.agentbus.env.AGENTBUS_CODEX_WORKER="1"']
    return cmd,env

