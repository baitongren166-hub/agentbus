"""派活与飞书主位共用的 Codex App Server 客户端，作为现有工单看门狗管理的执行器运行。"""
import queue
import time
import threading
import hashlib
import json
import os
import subprocess
import sys
from collections import deque
from pathlib import Path


class RpcError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class AppServer:
    def __init__(self, cmd, cwd=None, env=None):
        self.cmd, self.cwd, self.env = cmd, cwd, env
        self.pending = deque()
        self.seq = 0

    def __enter__(self):
        self.proc = subprocess.Popen(self.cmd, cwd=self.cwd, env=self.env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.lines=queue.Queue()
        def read():
            try:
                for line in self.proc.stdout:
                    self.lines.put(line)
            finally:
                self.lines.put(None)
        self.reader=threading.Thread(target=read,daemon=True)
        self.reader.start()
        return self

    def __exit__(self, *_):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.reader.join(timeout=1)
        self.proc.stdout.close()

    def send(self, **msg):
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def receive(self,timeout=None):
        while True:
            try:
                line=self.lines.get(timeout=timeout)
            except queue.Empty:
                return None
            if not line:
                raise RpcError("Codex App Server 连接已结束")
            msg = json.loads(line)
            if "method" in msg and "id" in msg:
                self.send(id=msg["id"], error={"code": -32601, "message": "当前后台回合不支持此交互"})
            else:
                return msg

    def call(self, method, **params):
        self.seq += 1
        self.send(id=self.seq, method=method, params=params)
        deadline=time.monotonic()+(12 if method in ("turn/steer","turn/interrupt") else 90)
        while True:
            msg = self.receive(max(0,deadline-time.monotonic()))
            if msg is None:
                raise RpcError("未及时收到执行器回执 "+method)
            if msg.get("id") == self.seq:
                if "error" in msg:
                    error = msg["error"]
                    raise RpcError(f"{method}: {error.get('message') or error}", error.get("code"))
                return msg["result"]
            self.pending.append(msg)

    def initialize(self):
        client = "agentbus_worker" if (self.env or {}).get("AGENTBUS_CODEX_WORKER") else "agentbus"
        self.call("initialize", clientInfo={"name": client, "title": "AgentBus", "version": "1.0"},
                  capabilities={"experimentalApi": True})
        self.send(method="initialized")

    def next_event(self, timeout=None):
        return self.pending.popleft() if self.pending else self.receive(timeout)


def project_id(server, root):
    """精确匹配已有项目，未登记的飞书项目根使用原生项目 API 登记。"""
    matches, cursor = set(), None
    while True:
        try:
            page = server.call("project/list", cursor=cursor, limit=100)
        except RpcError as err:
            if err.code == -32601:
                return None
            raise
        for project in page["data"]:
            if any(Path(r["path"]).resolve() == Path(root) for r in project["roots"]):
                matches.add(project["id"])
        cursor = page.get("nextCursor")
        if not cursor:
            break
    if matches:
        return next(iter(matches)) if len(matches) == 1 else None
    folder = Path(root)
    key = "agentbus:" + hashlib.sha256(root.encode()).hexdigest()
    return server.call("project/create", idempotencyKey=key, name=folder.name or root,
                       roots=[{"path": root}])["project"]["id"]


def emit(event_type, **fields):
    print(json.dumps({"type": event_type, **fields}, ensure_ascii=False), flush=True)


def _item_event(method, item):
    """转成 jobs.events 已读的 Codex 事件格式。"""
    kind = {"agentMessage": "agent_message", "commandExecution": "command_execution",
            "fileChange": "file_change", "mcpToolCall": "mcp_tool_call", "webSearch": "web_search",
            "reasoning": "reasoning"}.get(item["type"])
    if not kind:
        return
    item = {**item, "type": kind}
    if kind == "command_execution":
        item.update(exit_code=item.get("exitCode"), aggregated_output=item.get("aggregatedOutput"))
    elif kind == "reasoning":
        return
    emit(method.replace("/", "."), item=item)


def turn(server, root, prompt, session=None, title="", model=None, effort=None, live_file=None,topic=True):
    # 队员的历史写入独立目录。飞书主位仍能续接自己的原生桌面话题。
    settings = {"cwd": root, "approvalPolicy": "never", "sandbox": "danger-full-access"}
    if model:
        settings["model"] = model
    if session:
        thread = server.call("thread/resume", threadId=session, excludeTurns=True, **settings)["thread"]
    else:
        pid = project_id(server, root) if topic else None
        if pid:
            settings["projectId"] = pid
        thread = server.call("thread/start", ephemeral=False, **settings)["thread"]
    sid = thread["id"]
    if session and sid != session:
        raise RpcError("Codex 返回了不同的会话 ID")
    emit("thread.started", thread_id=sid)
    if title and not session:
        try:
            server.call("thread/name/set", threadId=sid, name=title)
        except RpcError as err:
            emit("thread.name_failed", message=str(err))
    server.pending.clear()
    settings = {"effort": effort} if effort else {}
    active = server.call("turn/start", threadId=sid, input=[{"type": "text", "text": prompt}], **settings)["turn"]["id"]
    answer, baseline, usage = "", None, {}
    if live_file:
        import jobs
        from config import update_json
        path=Path(live_file)
        def register(row):
            if not row or row.get("stop"):
                raise RpcError("工单已结束")
            row.update(turn=active,session=sid)
        update_json(path,register)
    while True:
        if live_file:
            notes=jobs.incoming(path)
            if notes:
                try:
                    result=server.call("turn/steer",threadId=sid,expectedTurnId=active,
                        input=[{"type":"text","text":n["text"]} for n in notes])
                    if not isinstance(result,dict) or result.get("turnId")!=active:
                        raise RpcError("回合已切换")
                except (RpcError,OSError,ValueError) as err:
                    if isinstance(err,RpcError) and str(err).startswith("turn/steer:"):
                        emit("bus.steer",state="fallback",message="此回合不支持插话，先中断再按原会话继续")
                        update_json(path,lambda row:row.update(interrupt=True,turn=None))
                        try:
                            server.call("turn/interrupt",threadId=sid,turnId=active)
                        except RpcError:
                            pass
                        return False
                    jobs.delivered(path,notes)
                    emit("bus.steer",state="uncertain",message="未收到可靠插话回执，已停止自动重复提交，请核查")
                    raise
                jobs.delivered(path,notes)
                emit("bus.steer",state="accepted",message="当前回合已收到调整，执行结果以最终交付为准")
        msg = server.next_event(0.25) if live_file else server.next_event()
        if msg is None:
            continue
        method, data = msg.get("method"), msg.get("params") or {}
        if data.get("threadId") != sid:
            continue
        if method == "turn/completed" and data["turn"]["id"] == active:
            if live_file:
                update_json(path,lambda row:row.update(turn=None))
            result = data["turn"]
            if result["status"] != "completed":
                emit("turn.failed", error=result.get("error") or {"message": result["status"]})
                return False
            emit("turn.completed", usage=usage, reply=answer)
            return True
        if data.get("turnId") != active:
            continue
        if method in ("item/agentMessage/delta","item/commandExecution/outputDelta"):
            if data.get("itemId") and data.get("delta"):
                emit("bus.stream",kind="say" if "agentMessage" in method else "command",
                     item_id=data["itemId"],delta=data["delta"])
        elif method in ("item/started", "item/completed"):
            item = data["item"]
            _item_event(method, item)
            if method == "item/completed" and item["type"] == "agentMessage":
                answer = item.get("text") or answer
        elif method == "thread/tokenUsage/updated":
            tok = data["tokenUsage"]
            fields = {"input_tokens": "inputTokens", "cached_input_tokens": "cachedInputTokens",
                      "output_tokens": "outputTokens"}
            if baseline is None:
                baseline = {f: tok["total"].get(f, 0) - tok["last"].get(f, 0) for f in fields.values()}
            usage = {k: max(0, tok["total"].get(f, 0) - baseline[f]) for k, f in fields.items()}
        elif method == "error":
            emit("error", error=data.get("error"))


def main():
    try:
        args = json.load(sys.stdin)
        env = dict(os.environ)
        env.pop("CODEX_INTERNAL_ORIGINATOR_OVERRIDE", None)
        with AppServer(args.pop("cmd"), cwd=args["root"], env=env) as server:
            server.initialize()
            ok = turn(server, **args)
        return 0 if ok else 1
    except (RpcError, OSError, ValueError) as err:
        emit("error", message=str(err))
        return 1
