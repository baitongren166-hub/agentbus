"""悬浮窗的本地文字规则。只概括动作，不把命令退出当成整单成功。"""
import json
import re
import shlex

_SECRET = re.compile(r"""(?i)(\b(?:[\w-]*(?:token|password|secret|api[_-]?key|credential)|authorization|cookie)["']?\s*[:=]\s*["']?(?:bearer\s+)?|bearer\s+)[^\s,;"']+""")
_SHELL = re.compile(
    r"(?i)(?:^|\s|[;|&('\"：])(?:export|source|cd|pwd|cat|ls|grep|rg|sed|awk|head|tail|less|pgrep|ps|lsof|"
    r"find|mkdir|rm|cp|mv|printf|echo|curl|git|sleep|npm|pnpm|npx|brew|pip3?|cargo|python[0-9.]*|node|"
    r"osascript|swiftc?|xcodebuild|ffmpeg|ffprobe|make|zsh|bash|sh|chmod|kill|pytest|launchctl|adb|xcrun)\s+[-./~'\"$a-zA-Z_0-9]"
    r"|(?:^|[\s;])[a-z_][a-z_0-9]*=\S+|(?:^|\s)(?:/|~/|\./)[^ ]+/|(?:\|\||&&|<<|2>&1|\x60{3}|^\$ |^% |^#\!|^Traceback|^File \"|^[-+]{3} |^@@ )"
    r"|^\s*(?:\{|\[\s*[{\"']|import |from \w+ import |def \w+\(|(?:const|var|let) \w+ |=+|diff --git |[0-9]{2,4}[-:]\d\d[-:])"
    r"|\b(?:os\.environ|subprocess\.|console\.log|print\(|exec_command|apply_patch|mcp__|functions\.exec|tools\.|JSON\.stringify)")
_TOOL = re.compile(r"^(?:跑命令|执行命令|命令行：|终端：|工具调用|用工具|调用工具|(?:\[[\w.-]+\])|[\w.-]*(?:bash|shell|terminal|command|cmd|exec|read_file|write_file|edit_file|patch|script|mcp__)\w*)[\s:：]*", re.I|re.ASCII)
_ERRORS = [(r"permission denied|operation not permitted|EACCES", "权限不足"),
           (r"timed? ?out|deadline exceeded", "等待超时"),
           (r"no such file|not found|ENOENT", "找不到文件或工具"),
           (r"connection refused|ECONNREFUSED", "连接被拒绝"),
           (r"connection reset|disconnected", "连接中断"),
           (r"no space left", "磁盘空间不足")]


def redact(value):
    return re.sub(r"\b(?:sk-|ghp_|github_pat_)[\w-]{10,}", "••••", _SECRET.sub(r"\1••••", str(value or "")))


def command(text):
    t = text.lower()
    device = bool(re.search(r"iphone|苹果遥控|webdriveragent|xcodebuild|\bwda\b|\badb\b|手机操控", t))
    if re.search(r"\b(?:ps|pgrep|lsof)\s", t):
        return "检查手机连接服务进程" if device else "检查后台进程"
    if re.search(r"sop\.md|操作说明|操作手册", t):
        return "查阅操作说明"
    if re.search(r"\b(?:tail|grep|rg|head|cat|less)\s", t) and (".log" in t or "test failed" in t):
        return "查看设备服务日志" if device else "查看运行日志"
    if re.search(r"ffprobe|ffmpeg", t):
        if re.search(r"volumedetect|loudnorm|ebur128|silencedetect", t): return "检查音频和音量"
        if re.search(r"frames:v|fps=|frame_pts", t): return "从视频抽帧检查画面"
        return "检查媒体信息" if "ffprobe" in t else "处理音视频"
    if re.search(r"\b(?:pytest|unittest)\b|(?:npm|cargo|pnpm|go) (?:run )?test\b", t): return "运行自动化测试"
    if re.search(r"(?:npm|cargo|pnpm|go) (?:run )?build\b", t): return "构建应用"
    if "git diff" in t: return "对比代码改动"
    if "git status" in t: return "检查工作区改动"
    if re.search(r"apply_patch|edit_file|write_file|multiedit|write_text|write_bytes", t): return "修改文件"
    if re.search(r"screenshot|view_image|snapshot|emitimage", t): return "查看截图"
    if device:
        if re.search(r"tunnel|connect|status|iproxy|usbmux|list.device|devices\b", t): return "检查手机连接"
        if re.search(r"python|\.py\b|adb\b", t): return "运行手机操作脚本"
        if "xcodebuild" in t: return "运行设备构建工具"
    if re.search(r"\b(?:tail|grep|rg|head|cat|sed|ls|find)\s|read_file|read_text", t):
        return "搜索文件内容" if re.search(r"\b(?:rg|grep)\s", t) else "查看文件内容"
    if re.search(r"web_search|web\.run|browse|search_query", t): return "查找资料"
    if re.search(r"wait|sleep|poll", t): return "等待执行结果"
    if re.search(r"python|node\b|\.sh\b|\.py\b|osascript", t): return "运行辅助脚本"
    if re.search(r"\bcurl\s|fetch\(", t): return "请求服务数据"
    if re.search(r"\b(?:cp|mv|mkdir|rm)\s", t): return "整理文件"
    return "执行工具操作"


# 从命令结构里只拿动作和文件名。忽略路径、环境赋值、内嵌程序及未识别的参数。
_FILE = re.compile(r"[\w一-龥][\w. ()+\-]{0,85}\.(?:log|txt|md|jsonl?|csv|tsv|ya?ml|toml|xml|html?|css|[cm]?[jt]sx?|py|go|rs|swift|sh|zsh|sql|db|sqlite|pdf|docx?|xlsx?|pptx?|srt|ass|mp4|mov|mkv|webm|m4[av]|mp3|wav|flac|png|jpe?g|webp|gif|raw|blend)", re.I)
_PRIVATE = re.compile(r"(?i)token|secret|password|credential|cookie|api[_-]?key|bearer|[a-z0-9_-]{32,}|sk-|ghp_|私钥|密码|密钥")
_READ = {"cat", "less", "tail", "head", "sed", "rg", "grep", "awk", "wc", "ls", "find", "read", "read_file"}


def filename(arg):
    if any(x in arg for x in ("://", "?", "=", "••", "\n")):
        return ""
    name = arg.replace("\\", "/").rsplit("/", 1)[-1]
    return name if _FILE.fullmatch(name) and not _PRIVATE.search(name) else ""


def _commands(body):
    # -lc 的外层引号包住整串命令，不能当成单个参数。
    body = re.sub(r"^(?:/\S+/)?(?:ba|z)?sh -lc ", "", body.strip())
    if body[:1] in ("'", '"') and body[-1:] == body[:1]:
        body = body[1:-1]
    end = None
    for line in body.splitlines()[:100]:
        if end:
            if line.strip() == end:
                end = None
            continue
        heredoc = re.search(r"""<<-?\s*['"]?(\w+)""", line)
        if heredoc:
            end = heredoc[1]
            line = line[:heredoc.start()]
        lex = shlex.shlex(line, posix=True, punctuation_chars=";&|<>")
        lex.whitespace_split = True
        args = []
        try:
            for arg in lex:
                if arg and arg[0] in ";&|":
                    if args:
                        yield args
                    args = []
                else:
                    args.append(arg)
        except ValueError:
            pass
        if args:
            yield args


def action(value):
    """保留复合命令中真正运行的脚本、输入文件和输出目标，供简报和时间线共用。"""
    raw = redact(str(value or "")[:8192])
    body = _TOOL.sub("", raw, count=1).strip()
    if body.startswith("{"):
        try:
            obj = json.loads(body)
        except ValueError:
            return ""
        if not isinstance(obj, dict):
            return ""
        body = obj.get("cmd") or obj.get("command") or obj.get("path") or obj.get("file_path")
        if not isinstance(body, str):
            return ""
    groups = {}

    def add(label, name):
        if name:
            groups.setdefault(label, {})[name] = None

    for args in _commands(body):
        start = 0
        while start < len(args) and re.match(r"^\w+=", args[start]):
            start += 1
        args = args[start:]
        if not args:
            continue
        exe = args[0].split("/")[-1].lower()
        if exe in ("export", "env", "cd", "source", "echo", "printf", "curl"):
            continue
        if len(args) == 1 and filename(args[0]) and raw != body:
            add("修改" if re.search(r"edit|write|patch", raw[:25], re.I) else "查看", filename(args[0]))
            continue
        files = []
        for i, arg in enumerate(args[1:], 1):
            if arg.startswith("-") or _PRIVATE.search(args[i-1]) and args[i-1].startswith("-"):
                continue
            name = filename(arg)
            if name and args[i-1] in (">", ">>"):
                add("写入", name)
            elif name:
                files.append(name)
        if exe in ("rg", "grep") and not _PRIVATE.search(" ".join(args)):
            # 只取简单的搜索词，跳过选项值、复杂表达式和可能的凭据。
            query = next((arg for arg in args[1:] if not arg.startswith("-")), "")
            if (re.fullmatch(r"[a-zA-Z_一-龥][\w. -]{1,25}", query) and
                    not _PRIVATE.search(query) and not filename(query) and
                    not re.search(r"[-][gABCe]|--(?:glob|context|regexp|file)", " ".join(args[1:]))):
                add("搜索", "「" + query + "」")
        if not files:
            continue
        if exe in _READ:
            for name in files:
                label = "搜索" if exe in ("rg", "grep") else "查看日志" if name.lower().endswith(".log") else "查看"
                add(label, name)
        elif exe in ("ffmpeg", "ffprobe"):
            add(command(" ".join(args)), files[0])
            if exe == "ffmpeg" and len(files) > 1:
                add("输出", files[-1])
        elif exe in ("pytest", "python", "python3", "node", "bash", "sh", "zsh") or exe.startswith("python3."):
            if exe == "pytest" or "pytest" in args or "unittest" in args:
                add("测试", files[0])
            elif "-c" not in args and "-m" not in args and "-e" not in args:
                add("运行", files[0])
                if len(files) > 1:
                    add("处理", files[1])
        elif exe == "git" and args[1] == "diff":
            add("对比改动", files[0])
        elif exe in ("cp", "mv", "rm", "edit_file", "write_file"):
            add({"cp":"复制", "mv":"移动", "rm":"删除"}.get(exe, "修改"), files[0])
    parts = []
    for label in sorted(groups, key=lambda k: {"运行": 0, "测试": 0, "写入": 2}.get(k, 1)):
        names = list(groups[label])
        parts.append(label + " " + "、".join(names[:2]) + (f" 等 {len(names)} 个文件" if len(names)>2 else ""))
    summary = " · ".join(parts[:3])
    return summary[:159] + "…" if len(summary) > 160 else summary


def tool_action(tool, params):
    if not isinstance(params, dict):
        return ""
    cmd = params.get("command") or params.get("CommandLine") or params.get("cmd")
    if isinstance(cmd, str):
        return action(cmd)
    for key in ("filePath", "file_path", "path", "AbsolutePath", "TargetFile"):
        name = filename(str(params.get(key) or ""))
        if name:
            return ("修改 " if re.search(r"edit|write|patch", str(tool), re.I) else "查看 ") + name
    return ""


def outcome(output):
    """只摘取有明确含义的数字，不把日志、源码、终端回显当成模型回复。"""
    text = str(output or "")[-4096:]
    tests = re.findall(r"\b(\d+) (passed|failed|skipped|errors?)\b", text)
    if tests:
        labels = {"passed":"通过", "failed":"失败", "skipped":"跳过", "error":"出错", "errors":"出错"}
        return "，".join(n + " 项" + labels[k] for n, k in tests[-4:])
    ran = re.search(r"Ran (\d+) tests? in [0-9.]+s\s+OK\b", text)
    if ran:
        return f"已运行 {ran[1]} 项测试，结果 OK"
    frames = re.findall(r"\bframe=\s*(\d+).*?\btime=(\d+:\d+:\d+)", text)
    if frames:
        n, t = frames[-1]
        return f"已处理 {n} 帧 · {t}"
    return ""


def is_code(text):
    return _TOOL.match(text) or _SHELL.search(text) or re.match(r"^[\w.]+[:：]\s*[/~{]", text, re.ASCII)


def describe(value, kind="", detail=""):
    text = " ".join(redact(value).split())
    if not text:
        return ""
    if kind == "错":
        for pat, label in _ERRORS:
            if re.search(pat, text + " " + detail[:500], re.I):
                return label
    prefix = _TOOL.match(text)
    body = text[prefix.end():].strip() if prefix else text
    if not prefix and not _SHELL.search(text) and re.match(r"^(?:[A-Za-z_][\w.-]*：|\[[A-Z]+\])", text):
        _, _, body = text.partition("：")
        if body and re.search(r"[\u4e00-\u9fff]{3}", body) and not is_code(body):
            return body.strip()[:110]
        if kind == "做":
            return command(text)
    if prefix and re.search(r"[\u4e00-\u9fff]{3}", body) and not _SHELL.search(body) and not re.search(r"[{}<>;/=]", body):
        return body[:110]
    if is_code(text) or re.match(r"^(?:INFO|DEBUG|WARN|ERROR|\[\d+\]|\[.*?\] (?:INFO|DEBUG|ERROR))\b", text):
        if kind == "错": return "操作失败，详见原始记录"
        return command(text + " " + detail[:240] if text.startswith(("用工具", "调用工具")) else text)
    return text[:110] + ("…" if len(text) > 110 else "")


def compact(events):
    """通过调用标识配对，保留乱序完成、失败和回复。连续重复步骤按次数折叠。"""
    rows, pending = [], {}
    for e in events:
        k, text, ident = e["k"], e["text"], e.get("op")
        # 模型公开回复即使提到命令也保留原话。
        label = redact(text) if k == "说" else e.get("action") or describe(text, k, e.get("detail") or "")
        note = e.get("outcome", "")
        if k == "做" and ident:
            pending[ident] = len(rows)
        if k in ("结果", "错") and ident in pending:
            i = pending.pop(ident)
            previous, rows[i] = rows[i], None
            label = previous["text"] + (" · " + label if k == "错" else "")
        elif k in ("结果", "错") and e.get("fallback"):
            label = e["fallback"] + (" · " + label if k == "错" else "")
        elif k == "结果" and text == "命令完成":
            continue
        rows.append(dict(k=k, t=e.get("t") or "", text=label, count=1, outcome=note))
    merged = []
    for row in filter(None, rows):
        if (merged and row["k"] in ("做", "结果") and row["outcome"] == merged[-1]["outcome"] and
                (merged[-1]["k"], merged[-1]["text"]) == (row["k"], row["text"])):
            merged[-1].update(count=merged[-1]["count"]+1, t=row["t"])
        else:
            merged.append(row)
    return merged
