"""ZCode headless 事件桥。只转发当前主会话对外可见的正文、工具和结果。"""
import json
import re
import subprocess
import sys

import streams


def valid(sid):
    return isinstance(sid, str) and bool(re.fullmatch(r"sess_[a-zA-Z0-9_-]{1,128}", sid))


def records(lines, expected=None):
    """流式输出会混有其他事件。只从生命周期事件绑定，不从工具参数或子会话猜测编号。"""
    bound = None
    for line in lines:
        if len(line) > streams.MAX_LINE:
            continue
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict):
            continue
        kind, sid = obj.get("type"), obj.get("sessionId")
        if not valid(sid):
            continue
        if bound is None:
            if kind not in ("session.created", "session.resumed", "turn.started", "turn.failed", "result"):
                continue
            if expected and sid != expected:
                raise ValueError("ZCode 没有接上指定会话，已停止本轮")
            bound = sid
            yield dict(type="session.resumed" if expected else "session.created",sessionId=sid)
        elif sid != bound:
            continue
        data = obj.get("payload")
        data = data if isinstance(data,dict) else {}
        base = dict(type=kind,sessionId=sid)
        if kind == "result":
            usage = obj.get("usage") or {}
            usage = {k:v for k,v in usage.items() if isinstance(v,int) and k in
                     ("inputTokens","outputTokens","cacheReadTokens")} if isinstance(usage,dict) else {}
            yield dict(base,response=streams.clean(obj.get("response")),usage=usage)
        elif kind == "turn.failed":
            reason = data.get("error") or data.get("message") or obj.get("error") or "ZCode 回合失败"
            if isinstance(reason, dict):
                reason = reason.get("message") or reason.get("code") or "ZCode 回合失败"
            yield dict(base,error=streams.clean(reason))
        elif kind == "model.streaming" and data.get("kind")=="text_delta" and data.get("delta"):
            yield dict(type="bus.stream",kind="say",sessionId=sid,
                       item_id=str(data.get("assistantMessageId") or obj.get("turnId") or "reply")[:120],
                       delta=streams.clean(data["delta"]))
        elif kind == "tool.updated":
            op = data.get("toolCallId")
            step = data.get("kind")
            if not op or step not in ("scheduled","started","result","error"):
                continue
            payload = dict(kind=step,toolCallId=str(op)[:120],toolName=data.get("toolName"))
            if step in ("scheduled","started"):
                payload["input"]=data.get("input")
            else:
                result = data.get("result")
                result = result if isinstance(result,dict) else {}
                payload["success"]=step!="error" and result.get("success") is not False
                payload["output"]=result.get("content") or result.get("error") or data.get("error")
            yield dict(base,payload=streams.scrub(payload))


def run(request):
    import pf
    sid=request.get("session")
    if sid and not valid(sid):
        raise ValueError("无效的 ZCode 续跑编号")
    cmd=pf.resolve(["zcode","-p",request["prompt"],"--cwd",request["root"],
                    "--output-format","stream-json","--mode","yolo"])
    if sid:
        cmd+=["--resume",sid]
    # 与桥进程处在同一个工单进程组，沿用 Bus 的停止和完整清理逻辑。
    with subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          text=True,encoding="utf-8",errors="replace") as child:
        try:
            for item in records(child.stdout,sid):
                print(json.dumps(item,ensure_ascii=False),flush=True)
        except BaseException:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    child.kill()
            raise
        return child.wait()


def main():
    try:
        return run(json.load(sys.stdin))
    except (OSError,ValueError,KeyError) as exc:
        print("ZCode 执行出错："+streams.clean(exc),file=sys.stderr)
        return 1

