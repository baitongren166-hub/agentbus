"""从执行器日志识别真实的请求错误，只发提醒，不改变执行器或后续派活的状态。"""
import json
import re
import sqlite3
import sys
import time

WINDOW = 300  # 秒：多长时间内重复出现算"反复"

# (类别, 派活状态码, 正则, 次数门槛, 给人看的名字, 建议)
# 状态码沿用 chat.failure_issue 里已有的那几种，界面和飞书的提示文案不用另配。
RULES = (
    ("model", "model", r"provider.no.route|model.not.found|model_not_found|unknown model|unsupported model|"
     r"model\W.{0,60}(?:does not exist|not exist|unavailable|not supported)|模型不存在|模型不可用", 2,
     "模型不可用", "去队员页检查这个队员选的模型，或换个模型再派。"),
    ("auth", "cli_login", r"\b401\b|unauthori[sz]ed|invalid.api.key|incorrect api key|invalid_grant|"
     r"authentication (?:failed|required)|not logged in", 2,
     "认证失败", "这个队员需要重新登录，或检查它的 API key。"),
    ("quota", "quota", r"\b429\b|rate.limit|quota exceeded|insufficient[_ -](?:balance|credits|quota)|usage limit|额度用完|余额不足|欠费|限流", 3,
     "额度不足或被限流", "查看额度，或换一位队员。"),
    ("gateway", "network", r"\b50[0234]\b\W{0,3}(?:bad gateway|service unavailable|gateway time.?out|internal server error)|"
     r"(?:status|code|状态码)\W{0,12}50[0234]\b|unexpected status 50[0234]", 3,
     "服务端 5xx 错误（如 502）", "多半是选的模型或中转地址不通：去队员页换个模型，或换一位队员。"),
    ("network", "network", r"\b(?:ECONNREFUSED|ECONNRESET|ENOTFOUND|ETIMEDOUT)\b|connection (?:refused|reset|closed)|"
     r"could not resolve host|error sending request|stream disconnected|network error|网络异常", 3,
     "连接不上服务", "检查网络和代理，或换一位队员。"),
)
_RULES = [(k, st, re.compile(p, re.I), n, label, advice) for k, st, p, n, label, advice in RULES]
_BY_KEY = {r[0]: r for r in _RULES}


def error_text(line, structured_only=False):
    """从一行日志里取出"错误"那部分文字；不是错误就返回空。
    JSON 行只认错误事件本身（type / subtype 带 error、fail，或 is_error），命令输出、读到的文件内容里出现 502 不算。
    structured_only=True（标准输出）时，非 JSON 的普通文字也不算：那多半是 agent 自己写的话。"""
    s = line.strip()
    if not s:
        return ""
    if s[0] != "{":
        return "" if structured_only else s
    try:
        d = json.loads(s)
    except ValueError:
        return "" if structured_only else s
    if not isinstance(d, dict):
        return ""
    kind = f"{d.get('type') or ''} {d.get('subtype') or ''}".lower()
    item = d.get("item") if isinstance(d.get("item"), dict) else {}
    if "error" in kind or "fail" in kind or d.get("is_error") is True or item.get("type") == "error":
        picked = {k: d.get(k) for k in ("error", "message", "result", "code", "status", "statusCode", "status_code") if d.get(k)}
        if item.get("type") == "error":
            picked["item"] = item.get("message") or item.get("text")
        return json.dumps(picked, ensure_ascii=False)[:2000]
    return ""


def classify(text):
    """错误文字属于哪一类（RULES 的第一列）；哪类都不是返回 None。"""
    for key, _, pattern, *_ in _RULES:
        if pattern.search(text):
            return key
    return None


class ErrorWatch:
    """每次处理完整个数据块。返回值仅供诊断，实际成败由执行器决定。"""

    def __init__(self,work_id=None):
        self.work_id=work_id
        self.recent={}
        self.codes=[]
        self.hits = {}  # 类别 -> [时间, ...]
        self.notified = {}
        self._rest = {}  # 每个来源没读完整的半行

    def feed(self, source, chunk, structured_only=False, now=None):
        now = time.time() if now is None else now
        advisory = None
        lines = (self._rest.pop(source, "") + chunk).split("\n")
        self._rest[source] = lines.pop()  # 最后一段可能是半行，等下次补齐
        for line in lines:
            try:
                text = error_text(line, structured_only)
            except RecursionError:
                continue
            if not text and line.lstrip().startswith("{"):
                try:
                    payload=json.loads(line)
                except (ValueError,TypeError,RecursionError):
                    payload={}
                if isinstance(payload,dict) and (payload.get("type")=="turn.completed" or
                    payload.get("type")=="item.completed" and isinstance(payload.get("item"),dict)
                    and payload["item"].get("type")=="agent_message"):
                    if self.work_id:
                        import desk
                        _record(desk.success,self.work_id)
                    self.codes.clear()
                    self.recent.clear()
                    self.hits.clear()
                    self.notified.clear()
            key = text and classify(text)
            http = text and re.search(r"\b(429|50[0234])\b",text)
            if http and (structured_only or key or re.search(r"(?i)http|request|retry|error|status|code|网关|限流",text)):
                code=http[1]
                key="quota" if code=="429" else "gateway"
                req=re.search(r'(?i)(?:request[ _-]?id|req[ _-]?id|trace[ _-]?id)["\s:=]+([\w-]+)',text)
                attempt=re.search(r'(?i)(?:retry|reconnecting|attempt)\D{0,12}(\d+)',text)
                ident=code+(":"+req[1] if req else (":"+attempt[1] if attempt else ""))
                recent=self.recent.get(ident)
                exhausted=bool(re.search(r"(?i)exceeded retry limit|retries exhausted|retry limit exceeded|max retries exceeded",text))
                if recent and (not exhausted or recent[3]) and 0<=now-recent[0]<=(WINDOW if req else 2.5):
                    if exhausted or req or attempt or source!=recent[1] or "turn.failed" in line or recent[2]:
                        continue
                if len(self.recent)>=128:
                    self.recent.pop(next(iter(self.recent)))
                self.recent[ident]=(now,source,"turn.failed" in line,exhausted)
                self.codes=([(at,x) for at,x in self.codes if 0<=now-at<=WINDOW]+[(now,code)])[-3:]
                msg=None
                if self.work_id:
                    import desk
                    msg=_record(desk.failure,self.work_id,code,exhausted,now)
                elif (len(self.codes)>=3 or exhausted) and self._due("http",now):
                    msg=" / ".join(x for _,x in self.codes)+" · 请检查网络、服务或账号。"
                if msg:
                    advisory=dict(key=key,status="quota" if key=="quota" else "network",
                                  count=len(self.codes),message=msg)
                continue
            if not key:
                continue
            _, status, _, need, label, advice = _BY_KEY[key]
            seen = ([t for t in self.hits.get(key, []) if 0<=now-t<=WINDOW] + [now])[-need:]
            self.hits[key] = seen
            if len(seen)>=need and self._due(key,now):
                msg=f"连续 {need} 次报「{label}」。{advice}"
                advisory=dict(key=key, status=status, count=need, message=msg)
                if self.work_id:
                    import desk
                    _record(desk.warn,self.work_id,msg,now)
        return advisory

    def _due(self,key,now):
        last=self.notified.get(key)
        if last is not None and 0<=now-last<WINDOW:
            return False
        self.notified[key]=now
        return True


def _record(fn,*args):
    # 写提醒出错也不能让正在运行的 CLI 被外层的异常清理逻辑终止。
    try:
        return fn(*args)
    except (sqlite3.Error,OSError,ValueError,TypeError,RecursionError) as exc:
        print("[agentbus] 未能记录请求提醒："+type(exc).__name__,file=sys.stderr)
