"""CLI 公开输出的逐行投影，保留原顺序。隐藏推理字段、凭据和二进制附件。"""
import json
import re

ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
SECRET = re.compile(r'''(?ix)
 ((?:["']?\b(?:authorization|proxy-authorization|api[_-]?key|access[_-]?token|auth[_-]?token|refresh[_-]?token|password|passwd|secret|cookie|set-cookie|x-api-key|(?:\w+_)(?:token|password|secret|api_key))["']?\s*[:=]\s*|--(?:token|password|api-key)\s+)(?:(?:bearer|basic)\s+)?)
 ("(?:\\.|[^"\\])*"|'[^']*'|[^\s,;]+)
 ''')
TOKEN = re.compile(r"(?i)\b(?:sk-[\w-]{10,}|gh[pousr]_[a-z0-9]{16,}|github_pat_[a-z0-9_]{18,}|AKIA[A-Z0-9]{16}|eyJ[\w-]{8,}\.[\w-]+\.[\w-]+|bearer\s+\S{8,})")
BLOB = re.compile(r"(?:data:[^ \n,]{0,100};base64,)?[a-zA-Z0-9+/_=-]{320,}")
HIDDEN = {"reasoning","thinking","reasoning_content","chain_of_thought","analysis","signature","encrypted_content","thought","inlineData"}
PRIVATE = re.compile(r"(?is)-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----.*?(?:-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|\Z)")
MASKED_KEY = re.compile(r"(?i)^(?:authorization|proxy-authorization|x-api-key|api[_-]?key|(?:.*[_-])?(?:token|password|passwd|secret|api_key)|accessToken|refreshToken|authToken|cookie|set-cookie|private[_-]?key)$")
META = re.compile(r"(?i)(?:reasoning|thinking|chain[_-]?of[_-]?thought|thoughtSignature|redacted_thinking|encrypted_content|(?:^|[/_.])(?:analysis|thought)(?:$|[/_.]))")
MAX_LINE=4*1024*1024


def clean(s):
    s=str(s or "")
    s=PRIVATE.sub("[已隐藏]",ANSI.sub("",s).replace("\x00",""))
    s=re.sub(r"(?is)<(?:think|thinking|analysis)>.*?(?:</(?:think|thinking|analysis)>|\Z)","",s)
    s=re.sub(r"(?im)((?:^|\s)(?:set-)?cookie:\s*)[^\n]+",r"\1[已隐藏]",s)
    s=re.sub(r"(?i)([?&](?:token|sig|signature|x-amz-signature|key|auth|access_token)=)[^&#\s]+",r"\1[已隐藏]",s)
    s=re.sub(r"(?i)(https?://)[^\s/@]+:[^\s/@]+@",r"\1[已隐藏]@",s)
    return BLOB.sub("[二进制已省略]",TOKEN.sub("[已隐藏]",SECRET.sub(r"\1[已隐藏]",s)))


def scrub(v):
    """在序列化之前按字段脱敏，保留 JSON 结构和布尔、数字类型。"""
    if isinstance(v,dict):
        typ=str(v.get("type") or v.get("event") or v.get("method") or v.get("step_type") or "")
        if typ in ("image","image_url","input_image") or META.search(typ) or v.get("thought") is True:
            return None
        out={}
        for k,s in v.items():
            k=str(k)
            if k in HIDDEN or META.search(k):
                continue
            out[k]="[已隐藏]" if MASKED_KEY.fullmatch(k) else scrub(s)
        return out
    if isinstance(v,list):
        return [scrub(s) for s in v]
    if isinstance(v,str):
        return clean(v)
    return v


def public_json(line):
    try:
        obj=json.loads(line)
        safe=scrub(obj)
        if safe is None or isinstance(safe,dict) and any(k in safe and safe[k] is None for k in ("item","step_update")):
            return ""
        return json.dumps(safe,ensure_ascii=False,allow_nan=False)
    except (ValueError,RecursionError,TypeError):
        return ""


def render(x):
    if x is None:
        return ""
    if not isinstance(x,str):
        x=json.dumps(scrub(x),ensure_ascii=False,indent=2)
    return clean(x)


def event(kind,text="",output="",*,op="",status="",code=None):
    return dict(kind=kind, text=render(text), detail=render(output), op=str(op or "")[:140],
                status=str(status or "")[:36],code=code if isinstance(code,int) else None)


def tool(toolname,params,output=None,op="",state="",code=None):
    p=params if isinstance(params,dict) else {}
    cmd=next((p[k] for k in ("command","cmd","CommandLine","commandLine","script") if p.get(k)),None)
    if cmd and isinstance(cmd,list):
        import shlex
        cmd=shlex.join([str(c) for c in cmd])
    args=render(params) if params else ""
    out=render(output)
    if not cmd and args:
        out=args+("\n\n"+out if out else "")
    return event("command" if cmd else "tool",cmd or toolname or "工具",out,op=op,status=state,code=code)


def zcode_notice(text):
    """只认已核实的例行检查结果，含其他诊断信息的同一行照常展示。"""
    return bool(re.fullmatch(r"ZCode Built-in (?:skipped \(not-due\)|unchanged revision=\d+ source=CDN)",
                             clean(text).strip()))


def zcode_cancel(text):
    return bool(re.fullmatch(r"(?:Error: )?Turn was cancelled\.?(?: \(traceId: [0-9A-Za-z_-]+\))?",
                             clean(text).strip()))


class Reader:
    """每轮独立，分块到达的正文在同一条记录追加，重复的工具阶段合并。"""
    def __init__(self,kind):
        self.kind=kind
        self.interrupted=False
        self.session=None
        self.bound=False
        self.parts={}
        self.serial=0
        self.skip=set()
        self.lastops={}
        self.turn=0
        self.open_think=set()
        self.open_key=set()

    def feed(self,chunk,err=False,end=False):
        tail=self.parts.pop(err,b"")+chunk
        ls=tail.split(b"\n")
        if not end:
            self.parts[err]=ls.pop()
            if len(self.parts[err])>MAX_LINE:
                self.parts[err]=b""
                self.skip.add(err)
                yield event("system","单条记录超过 4 MB，已跳过该条。")
        for raw in ls:
            if err in self.skip:
                self.skip.remove(err)
                continue
            if len(raw)>MAX_LINE:
                yield event("system","单条记录超过 4 MB，已跳过该条。")
                continue
            line=raw.decode("utf-8","replace").rstrip("\r")
            if not line.strip():
                continue
            if err in self.open_key:
                if re.search(r"-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",line):
                    self.open_key.remove(err)
                continue
            if not line.lstrip().startswith("{") and "PRIVATE KEY-----" in line and "-----BEGIN" in line and "-----END" not in line:
                self.open_key.add(err)
            if err in self.open_think:
                m=re.search(r"</(?:think|thinking|analysis)>",line,re.I)
                if not m:
                    continue
                line=line[m.end():]
                self.open_think.remove(err)
            if not line.lstrip().startswith("{") and re.search(r"<(?:think|thinking|analysis)>",line,re.I) and not re.search(r"</(?:think|thinking|analysis)>",line,re.I):
                self.open_think.add(err)
            try:
                obj=json.loads(line)
            except (TypeError,ValueError,RecursionError):
                if line.lstrip().startswith("{") and ('"reasoning"' in line or '"thinking"' in line or '"encrypted_content"' in line):
                    continue
                obj=None
            if isinstance(obj,dict):
                try:
                    yield from self.parse(obj,err)
                except (KeyError,TypeError,ValueError,AttributeError,RecursionError):
                    yield event("system","这条 CLI 事件格式无法识别。")
            elif isinstance(obj,list) and all(isinstance(d,dict) for d in obj):
                for d in obj:
                    try:
                        yield from self.parse(d,err)
                    except (KeyError,TypeError,ValueError,AttributeError,RecursionError):
                        yield event("system","这条 CLI 事件格式无法识别。")
            elif clean(line).strip():
                if err and self.kind=="zcode" and (zcode_notice(line) or (self.interrupted and zcode_cancel(line))):
                    continue
                yield event("stderr" if err else "stdout",line)

    def parse(self,d,err=False):
        t=d.get("type") or d.get("event") or d.get("method") or ""
        if META.search(str(t)) or d.get("thought") is True or t in HIDDEN:
            return
        if self.kind=="zcode" and not err:
            if t in ("session.created","session.resumed"):
                from zcode_stream import valid
                if valid(d.get("sessionId")) and not self.session:
                    self.session=d["sessionId"]
                return
            if t=="tool.updated":
                p=d.get("payload") or {}
                step=p.get("kind")
                op=p.get("toolCallId")
                name=p.get("toolName")
                if step in ("scheduled","started"):
                    if op not in self.lastops:
                        self.lastops[op]=name
                        yield tool(name,p.get("input"),op=op,state="running")
                elif step in ("result","error"):
                    name=self.lastops.pop(op,None) or name
                    yield tool(name,None,p.get("output"),op,"completed" if p.get("success") else "failed")
                return
            if t=="result":
                return  # desk.finish 一次写入交付，避免结尾重复
            if t=="turn.failed" and self.interrupted and zcode_cancel(d.get("error")):
                return
        if t in ("error","turn.failed","failure") or d.get("is_error"):
            e=d.get("error") or d.get("message") or d.get("result") or d
            yield event("error",e.get("message") or e if isinstance(e,dict) else e)
        elif t in ("turn.started","turn/started","thread.started","turn.completed","thread/started"):
            if t in ("turn.started","turn/started"):
                self.turn+=1
        elif t=="bus.stream" and d.get("item_id"):
            op=str(self.turn)+"."+str(d["item_id"])
            if d.get("kind")=="say":
                yield dict(event("say",d.get("delta"),op=op,status="running"),append=True)
            elif d.get("kind")=="command":
                yield dict(event("command","",d.get("delta"),op=op,status="running"),append_output=True)
        elif t in ("item.started","item.completed","item/started","item/completed"):
            i=d.get("item") or (d.get("params") or {}).get("item") or {}
            ty=i.get("type")
            done=t.endswith("completed")
            op=str(self.turn)+"."+str(i.get("id") or "") if i.get("id") else ""
            st=i.get("status") or ("completed" if done else "running")
            if ty in ("command_execution","commandExecution"):
                yield event("command",i.get("command") or "",i.get("aggregated_output") or i.get("aggregatedOutput") or "",op=op,status=st,code=i.get("exit_code",i.get("exitCode")))
            elif ty in ("mcp_tool_call","mcpToolCall","dynamicToolCall"):
                yield tool(".".join(filter(None,[i.get("server"),i.get("tool")])),i.get("arguments"),i.get("result") or i.get("error"),op,st)
            elif ty in ("file_change","fileChange"):
                yield event("file","、".join(c.get("path","") for c in i.get("changes",[])),i.get("changes"),op=op,status=st)
            elif ty in ("web_search","webSearch"):
                yield event("tool",i.get("query"),i.get("action"),op=op,status=st)
            elif ty in ("agent_message","agentMessage","error") and done:
                yield event("error" if ty=="error" else "say",i.get("text") or i.get("message"),op=op,status=st)
            elif ty=="todo_list":
                yield event("plan","计划",i.get("items"),op=op)
        elif t=="step_update":
            s=d.get("step_update") or {}
            info=s.get("tool_info") or {}
            op=s.get("step_id") or s.get("step_index") or s.get("index") or d.get("step_id")
            st=s.get("state")
            if s.get("step_type")=="tool":
                name=s.get("tool_name") or "工具"
                if st=="ACTIVE" or name not in self.lastops:
                    self.serial+=1
                    self.lastops[name]="tool-"+str(self.serial)
                yield tool(name,info.get("parameters"),info.get("output") or info.get("error"),op or self.lastops[name],st,info.get("exit_code"))
            elif s.get("step_type")=="agent_response":
                if s.get("text_delta"):
                    yield dict(event("say",s["text_delta"],op=op or "a"+str(self.serial)),append=True)
                elif s.get("text"):
                    yield event("say",s["text"],op=op or "a"+str(self.serial))
                if st=="DONE":
                    self.serial+=1
        elif t=="tool_use":
            p=d.get("part") or d
            s=p.get("state") or {}
            yield tool(p.get("tool") or p.get("name"),s.get("input") or p.get("input"),s.get("output") or s.get("error"),p.get("callID") or p.get("id"),s.get("status"))
        elif t in ("tool_call","tool_result"):
            yield tool(d.get("name"),d.get("arguments") or d.get("input"),d.get("output") or d.get("content") or d.get("text"),d.get("tool_call_id") or d.get("tool_use_id") or d.get("id"),d.get("status"))
        elif t in ("assistant","user","message") or isinstance(d.get("content"),list):
            msg=d.get("message") or d
            content=msg.get("content") if isinstance(msg,dict) else msg
            for part in content if isinstance(content,list) else [content]:
                if isinstance(part,str) and part:
                    yield event("user" if t=="user" else "say",part)
                elif isinstance(part,dict) and part.get("type") in ("tool_use","tool_result","text"):
                    yield from self.parse(part)
        elif t=="text":
            yield event("say",(d.get("part") or d).get("text"))
        elif t=="result":
            res=d.get("result")
            if isinstance(res,str):
                yield event("say",res)
            elif isinstance(res,dict) and res.get("status") not in (None,"SUCCESS","ok"):
                yield event("error",res)
        elif t=="bus.steer":
            yield event("control",d.get("message"),status=d.get("state"))
        elif t=="bus.progress":
            yield event("progress",d.get("message"),status="reported")
        elif not t and isinstance(d.get("response") or d.get("result"),str):
            yield event("say",d.get("response") or d.get("result"))
        elif not t and err and d.get("error"):
            yield event("error",d["error"])
        elif t not in ("system","init","finish","start","step_start","step_finish","usage","token_count","thread.status","session","heartbeat") and not re.search(r"thinking|reasoning|thought|analysis",str(t),re.I):
            if self.kind in ("generic","doubao","zcode","api") or err:
                yield event("stderr" if err else "stdout",scrub(d))
