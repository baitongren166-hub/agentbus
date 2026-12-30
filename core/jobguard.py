"""macOS 派活进程归属。只记录 pid 和内核启动时间，不保存进程参数或环境。"""
import ctypes as C
import os
import signal
import sys
import time
from pathlib import Path

from config import load_json, save_json

MAC = sys.platform == "darwin"
if MAC:
    _proc = C.CDLL("/usr/lib/libproc.dylib")
    _sysctl = C.CDLL(None).sysctl


class _BSDInfo(C.Structure):
    # Darwin sys/proc_info.h, PROC_PIDTBSDINFO
    _fields_ = [(k, C.c_uint32) for k in "flags status xstatus pid ppid uid gid ruid rgid svuid svgid rfu".split()] + [
        ("comm", C.c_char * 16), ("name", C.c_char * 32), ("misc", C.c_uint32 * 6),
        ("sec", C.c_uint64), ("usec", C.c_uint64)]


def _info(pid):
    info = _BSDInfo()
    if MAC and pid and pid > 1 and _proc.proc_pidinfo(pid, 3, 0, C.byref(info), C.sizeof(info)) == C.sizeof(info):
        if info.pid == pid and info.uid == os.getuid() and info.status != 5:  # SZOMB
            return info


def desktop_owner(pid):
    """Read names of same-user ancestors only. Never use argv or a foreground guess."""
    owners = {"antigravity": "gemini", "opencode": "opencode", "zcode": "zcode",
              "workbuddy": "codebuddy", "codex": "codex", "cursor": "cursor"}
    for _ in range(16):
        info = _info(pid)
        if not info:
            break
        name = (info.name or info.comm).decode("utf-8", "ignore").casefold()
        if name in owners:
            return owners[name]
        if name.startswith(("antigravity ", "antigravity-", "antigravity.")) or name == "agy":
            return "gemini"
        if (name in {"terminal", "iterm2", "login", "wezterm", "warp", "ghostty", "agentbus", "agentbus-core"}
                or "claude" in name or "anthropic" in name):
            break
        import desktop_clients
        registered=desktop_clients.registered_host(pid) or desktop_clients.registered_id(name)
        if registered:
            return registered
        pid = info.ppid
    return None


def birth(pid):
    info = _info(pid)
    return info.sec * 1000000 + info.usec if info else None


def _list(mode, value):
    capacity = 64 if mode == 6 else 2048
    while capacity <= 131072:
        buf = (C.c_int * capacity)()
        size = _proc.proc_listpids(mode, value, buf, C.sizeof(buf))
        if size < 0:
            raise OSError("无法读取进程列表")
        if size < C.sizeof(buf):
            return [p for p in buf[:size // C.sizeof(C.c_int)] if p > 1 and p != os.getpid()]
        capacity *= 2
    raise OSError("进程列表过长")


def _flags(pid, tag=None, *, service_only=False):
    # KERN_PROCARGS2。先跳过 argc 个参数，再精确匹配环境项，命令文本里提到单号不算。
    mib = (C.c_int * 3)(1, 49, pid)
    buf = C.create_string_buffer(262144)
    size = C.c_size_t(len(buf))
    if _sysctl(mib, 3, buf, C.byref(size), None, 0) or size.value <= 4:
        return False, False
    data = buf[:size.value]
    argc = int.from_bytes(data[:4], "little")
    pos = data.find(b"\0", 4)
    if pos < 0 or not 0 < argc < 32768:
        return False, False
    while pos < len(data) and not data[pos]:
        pos += 1
    args = data[pos:].split(b"\0", argc)
    argv = args[:argc]
    service = b"serve --service" in argv or any(
        a == b"serve" and b == b"--service" for a, b in zip(argv, argv[1:]))
    shared = service or (not service_only and (b"opencode-pty daemon" in argv or any(
        a.endswith(b"opencode-pty") and b == b"daemon" for a, b in zip(argv, argv[1:]))))
    match = bool(tag and len(args) > argc and b"\0AGENTBUS_RUN=" + tag.encode() + b"\0" in b"\0" + args[-1])
    return shared, match


def _shared_parent(pid):
    seen = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        if _flags(pid)[0]:
            return True
        info = _info(pid)
        if not info:
            break
        pid = info.ppid
    return False


def has_service():
    for pid in _list(4, os.getuid()):  # PROC_UID_ONLY
        info = _info(pid)
        if info and b"opencode" in info.comm.lower() and _flags(pid, service_only=True)[0]:
            return True
    return False


def tagged(tag, since=0):
    if not tag:
        return {}
    out = {}
    for pid in _list(4, os.getuid()):
        stamp = birth(pid)
        if stamp and stamp >= since and _flags(pid, tag)[1] and not _shared_parent(pid):
            out[pid] = stamp
    return out


class Guard:
    """派活时连续取样。脚本换组、清空环境、父进程退出后仍可按启动时间确认归属。"""
    def __init__(self, rec):
        self.file = Path(rec["_file"]).with_suffix(".children") if rec.get("_file") else None
        self.tag = rec.get("run")
        self.since = int((rec.get("start") or 0) * 1000000) - 1000000
        self.owned = {}
        self.uncertain = False
        self.add(rec.get("worker"), rec.get("worker_birth"))
        self.read()

    def add(self, pid, stamp):
        if pid == os.getpid():
            self.uncertain = True
        elif pid:
            if stamp:
                self.owned[int(pid)] = stamp
            elif birth(pid):
                self.uncertain = True  # 旧版记录没有启动时间，不凭裸 PID 发信号

    def read(self):
        if self.file:
            try:
                for pid, stamp in load_json(self.file, {}).items():
                    self.add(int(pid), stamp)
            except (AttributeError, OSError, TypeError, ValueError):
                self.uncertain = True

    def collect(self, scan=False, skip_children=None):
        if scan:
            self.read()
            self.owned.update(tagged(self.tag, self.since))
        live = {}
        todo = list(self.owned.items())
        while todo:
            pid, stamp = todo.pop()
            if pid in live or birth(pid) != stamp or _flags(pid)[0]:
                continue
            live[pid] = stamp
            if pid == skip_children:
                continue  # 外层被通知后只负责记账与回复
            for child in _list(6, pid):  # PROC_PPID_ONLY
                info = _info(child)
                if info and info.ppid == pid and birth(pid) == stamp:
                    todo.append((child, info.sec * 1000000 + info.usec))
        self.owned = live

    def wait(self, process, seconds):
        end = time.monotonic() + seconds
        while process.poll() is None:
            before = self.owned
            try:
                self.collect()
                if self.file and before != self.owned:
                    save_json(self.file, self.owned)
            except OSError:
                self.uncertain = True
            delay = end - time.monotonic()
            if delay <= 0:
                return
            time.sleep(min(0.25, delay))

    def stop(self, rec):
        # 先留住树，再通知调度进程写回复。避免按名字、进程组或延时裸 PID 强杀。
        self.add(rec.get("pid"), rec.get("pid_birth"))
        root = rec.get("pid")
        sent = {}
        for t in (0, .1, .35, .8, 1.1, 1.4):
            if t:
                time.sleep(max(0, start + t - time.monotonic()))
            try:
                self.collect(scan=t in (0, .35, .8, 1.4), skip_children=root if t else None)
            except OSError:
                self.uncertain = True
            if t == 0:
                start = time.monotonic()
            for pid, stamp in sorted(self.owned.items(), key=lambda pair: pair[0] != root):
                if (pid, stamp) not in sent:
                    sig = signal.SIGTERM
                    sent[pid, stamp] = t
                elif pid != root and t - sent[pid, stamp] >= .7:
                    sig = signal.SIGKILL
                else:
                    continue
                if not _flags(pid)[0] and birth(pid) == stamp:
                    try:
                        os.kill(pid, sig)
                    except ProcessLookupError:
                        pass
                    except OSError:
                        self.uncertain = True
        # 外层可能在记账，不强杀。最后再查一遍，覆盖 TERM 期间另起的后台脚本。
        while root in self.owned and birth(root) == self.owned[root] and time.monotonic() - start < 5:
            time.sleep(.1)
        try:
            self.collect(scan=True, skip_children=root)
        except OSError:
            self.uncertain = True
        return sorted(self.owned)
