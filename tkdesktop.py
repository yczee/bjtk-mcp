"""Replay-only Win32 desktop. Never switch the interactive input desktop."""

from __future__ import annotations
import ctypes as ct, os, re, subprocess, threading, uuid
from ctypes import wintypes as w
from tkoffline import _require, RecordError
from tksystem import function, kernel, closehandle, child_code, wait_child, owner, identity_of

H = w.HANDLE
D = w.DWORD
S = w.LPWSTR
P = ct.POINTER
B = w.BOOL


class Startup(ct.Structure):
    _fields_ = [
        ("cb", D),
        ("reserved", S),
        ("desktop", S),
        ("title", S),
        ("x", D),
        ("y", D),
        ("xs", D),
        ("ys", D),
        ("xc", D),
        ("yc", D),
        ("fill", D),
        ("flags", D),
        ("show", w.WORD),
        ("reserved2", w.WORD),
        ("other", ct.c_void_p),
        ("stdin", H),
        ("stdout", H),
        ("stderr", H),
    ]


class ProcessInfo(ct.Structure):
    _fields_ = [("process", H), ("thread", H), ("pid", D), ("tid", D)]


_new = function("CreateDesktopW", H, w.LPCWSTR, S, ct.c_void_p, D, D, ct.c_void_p)
_open = function("OpenDesktopW", H, w.LPCWSTR, D, B, D)
_input = function("OpenInputDesktop", H, D, B, D)
_close = function("CloseDesktop", B, H)
_obj = function("GetUserObjectInformationW", B, H, ct.c_int, ct.c_void_p, D, P(D))
_set = function("SetThreadDesktop", B, H)
_get = function("GetThreadDesktop", H, D)
_station = function("GetProcessWindowStation", H)
_tid = function("GetCurrentThreadId", D, lib=kernel)
_proc = function(
    "CreateProcessW",
    B,
    w.LPCWSTR,
    S,
    ct.c_void_p,
    ct.c_void_p,
    B,
    D,
    ct.c_void_p,
    w.LPCWSTR,
    P(Startup),
    P(ProcessInfo),
    lib=kernel,
)
_LOCAL = threading.local()
ACCESS = 0x1 | 0x2 | 0x4 | 0x40 | 0x80


def checked(ok, what):
    if not ok:
        raise RecordError(f"{what}，Windows 错误 {ct.get_last_error()}")
    return ok


def object_name(h):
    buf = ct.create_unicode_buffer(512)
    n = D()
    checked(_obj(h, 2, buf, ct.sizeof(buf), ct.byref(n)), "无法读取窗口桌面名称")
    return buf.value


def input_name():
    h = checked(_input(0, False, 1), "无法核验当前输入桌面")
    try:
        return object_name(h)
    finally:
        _close(h)


def current_name():
    return object_name(_get(_tid()))


def active_name():
    val = getattr(_LOCAL, "name", None)
    _require(
        val and re.fullmatch(r"BJTK_[0-9a-f]{32}", val) and current_name() == val, "未进入本次回放的临时桌面"
    )
    return val


def verify(hwnd=None):
    name = active_name()
    _require(input_name().casefold() != name.casefold(), "回放与输入桌面相同，停止操作")
    if hwnd:
        from tksystem import ENUM

        enum_desktop = function("EnumDesktopWindows", B, H, ENUM, w.LPARAM)
        seen = []

        @ENUM
        def find(h, _):
            if h == hwnd:
                seen.append(True)
            return True

        checked(enum_desktop(_get(_tid()), find, 0), "无法检查本次桌面")
        _require(seen, "原厂窗口不在预期桌面")
    return name


def invoke(name, func, *args, **kwargs):
    """One clean GUI thread per call. The host's own thread stays on its desktop."""
    _require(object_name(_station()).lower() == "winsta0", "只支持已登录的 Windows 会话")
    if name is not None:
        _require(isinstance(name, str) and re.fullmatch(r"BJTK_[0-9a-f]{32}", name), "无效的回放桌面标识")
    creating = name is None
    name = name or "BJTK_" + uuid.uuid4().hex
    _require(name.casefold() != input_name().casefold(), "不能使用当前输入桌面")
    handle = checked(
        _new(name, None, None, 0, ACCESS, None) if creating else _open(name, 0, False, ACCESS),
        "无法创建或重新连接临时窗口桌面，不转到当前桌面",
    )
    result = []
    failure = []
    worker = []

    def target():
        try:
            thread_open = function("OpenThread", H, D, B, D, lib=kernel)
            worker.append(checked(thread_open(0x100000, False, _tid()), "无法等待窗口线程"))
            checked(_set(handle), "无法关联回放线程")
            _LOCAL.name = name
            verify()
            result.append(func(*args, **kwargs))
        except BaseException as ex:
            failure.append(ex)

    try:
        th = threading.Thread(target=target, name="tksoft-replay")
        th.start()
        th.join()
        if worker:
            try:
                _require(wait_child(worker[0], 10000) == 0, "回放线程未退出")
            finally:
                closehandle(worker[0])
    finally:
        checked(_close(handle), "无法释放回放桌面句柄")
    if failure:
        raise failure[0]
    value = result[0]
    if isinstance(value, dict):
        end = value.get("finish") or value
        if isinstance(end, dict) and end.get("closed") is True:
            import time

            began = time.monotonic()
            end["desktop_released"] = released(name, timeout=12)
            end["release_check_ms"] = round((time.monotonic() - began) * 1000)
    return value


def released(name, timeout=0):
    """Only ERROR_FILE_NOT_FOUND counts as confirmation after closing the final handle."""
    import time

    _require(isinstance(name, str) and re.fullmatch(r"BJTK_[0-9a-f]{32}", name), "无效的回放桌面标识")
    stop = time.monotonic() + max(0, min(15, timeout))
    pause = 0.08
    while True:
        handle = _open(name, 0, False, ACCESS)
        if not handle:
            return ct.get_last_error() == 2
        checked(_close(handle), "无法释放检查句柄")
        left = stop - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(pause, left))
        pause = min(1, pause * 2)


class ReplayProcess:
    """Fixed, verified local executable and replay path only."""

    def __init__(self, r):
        from tkvendor import PROGRAM

        self.handle = None
        name = verify()
        si = Startup()
        si.cb = ct.sizeof(si)
        si.desktop = "WinSta0\\" + name
        line = ct.create_unicode_buffer(subprocess.list2cmdline([str(PROGRAM), str(r.file)]))
        allowed = {
            "SYSTEMROOT",
            "WINDIR",
            "SYSTEMDRIVE",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROGRAMW6432",
            "COMMONPROGRAMFILES",
            "COMMONPROGRAMFILES(X86)",
            "COMMONPROGRAMW6432",
            "PROGRAMDATA",
            "TEMP",
            "TMP",
            "APPDATA",
            "LOCALAPPDATA",
            "USERPROFILE",
            "USERNAME",
            "USERDOMAIN",
            "ALLUSERSPROFILE",
            "HOMEDRIVE",
            "HOMEPATH",
            "PUBLIC",
            "COMPUTERNAME",
            "PROCESSOR_ARCHITECTURE",
            "OS",
            "NUMBER_OF_PROCESSORS",
            "COMSPEC",
            "SESSIONNAME",
        }
        env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        env["TZ"] = "CST-8"
        env["PATH"] = os.pathsep.join(
            (
                str(PROGRAM.parent),
                os.path.join(os.environ["SYSTEMROOT"], "System32"),
                os.environ["SYSTEMROOT"],
            )
        )
        block = ct.create_unicode_buffer(
            "\0".join(k + "=" + env[k] for k in sorted(env, key=str.casefold)) + "\0"
        )
        info = ProcessInfo()
        checked(
            _proc(
                str(PROGRAM),
                line,
                None,
                None,
                False,
                0x08000400,
                block,
                str(PROGRAM.parent),
                ct.byref(si),
                ct.byref(info),
            ),
            "无法在临时桌面启动同控",
        )
        closehandle(info.thread)
        self.handle = info.process
        self.pid = info.pid

    def poll(self):
        if wait_child(self.handle, 0) == 258:
            return None
        v = D()
        checked(child_code(self.handle, ct.byref(v)), "无法核对同控退出状态")
        return v.value

    def release(self):
        if self.handle:
            closehandle(self.handle)
            self.handle = None

    def __del__(self):
        self.release()


class OfflineWindow:
    def __init__(self, pid, started):
        self.pid = pid
        self.started = started
        self.thread = threading.current_thread()
        self.errors = []

    def __enter__(self):
        verify()
        _require(identity_of(self.pid) == self.started, "原厂进程已变化")
        return self

    def __exit__(self, *args):
        pass

    def summary(self):
        verify()
        return dict(mode="private_win32_desktop", input_separate=True)
