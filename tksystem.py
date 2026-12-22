"""Windows integration for the toolkit's own offline replay child.
All coordinates are client-relative. No desktop capture, focus or input injection.
"""

from __future__ import annotations
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import json, os, subprocess, time, threading
from tkoffline import _require, RecordError
import tkvendor
from tkstore import digest

user = ct.WinDLL("user32", use_last_error=True)
kernel = ct.WinDLL("kernel32", use_last_error=True)
H = wt.HWND
D = wt.DWORD
P = ct.POINTER
ENUM = ct.WINFUNCTYPE(wt.BOOL, H, wt.LPARAM)


def function(name, ret, *a, lib=user):
    f = getattr(lib, name)
    f.argtypes = a
    f.restype = ret
    return f


owner = function("GetWindowThreadProcessId", D, H, P(D))
getfg = function("GetForegroundWindow", H)
getxy = function("GetCursorPos", wt.BOOL, P(wt.POINT))
rect = function("GetWindowRect", wt.BOOL, H, P(wt.RECT))
crect = function("GetClientRect", wt.BOOL, H, P(wt.RECT))
toscreen = function("ClientToScreen", wt.BOOL, H, P(wt.POINT))
cls = function("GetClassNameW", ct.c_int, H, wt.LPWSTR, ct.c_int)
caption = function("GetWindowTextW", ct.c_int, H, wt.LPWSTR, ct.c_int)
enum = function("EnumWindows", wt.BOOL, ENUM, wt.LPARAM)
visible = function("IsWindowVisible", wt.BOOL, H)
enabled = function("IsWindowEnabled", wt.BOOL, H)
iconic = function("IsIconic", wt.BOOL, H)
zoomed = function("IsZoomed", wt.BOOL, H)
query = function("QueryFullProcessImageNameW", wt.BOOL, H, D, wt.LPWSTR, P(D), lib=kernel)
openprocess = function("OpenProcess", H, D, wt.BOOL, D, lib=kernel)
closehandle = function("CloseHandle", wt.BOOL, H, lib=kernel)
wait_child = function("WaitForSingleObject", D, H, D, lib=kernel)
child_code = function("GetExitCodeProcess", wt.BOOL, H, P(D), lib=kernel)
times = function("GetProcessTimes", wt.BOOL, H, *([P(wt.FILETIME)] * 4), lib=kernel)
_setdpi = function("SetThreadDpiAwarenessContext", H, H)


def pid_of(h):
    x = D()
    if h:
        owner(h, ct.byref(x))
    return x.value


def xy():
    pos = wt.POINT()
    return (pos.x, pos.y) if getxy(ct.byref(pos)) else None


def identity_of(pid):
    handle = openprocess(0x1000, False, pid)
    _require(handle, "无法核对回放子进程")
    try:
        file = ct.create_unicode_buffer(32768)
        n = D(len(file))
        _require(
            query(handle, 0, file, ct.byref(n)) and Path(file.value) == tkvendor.PROGRAM,
            "不是本工具启动的已验证程序",
        )
        a, b, c, d = [wt.FILETIME() for _ in range(4)]
        _require(times(handle, ct.byref(a), ct.byref(b), ct.byref(c), ct.byref(d)), "无法核实时刻")
        return (a.dwHighDateTime << 32) + a.dwLowDateTime
    finally:
        closehandle(handle)


def field(fn, h):
    out = ct.create_unicode_buffer(1024)
    fn(h, out, len(out))
    return out.value


def window(h):
    r = wt.RECT()
    a = wt.RECT()
    pt = wt.POINT()
    _require(rect(h, ct.byref(r)) and crect(h, ct.byref(a)) and toscreen(h, ct.byref(pt)), "窗口已变化")
    return dict(
        hwnd=h,
        klass=field(cls, h),
        title=field(caption, h),
        rect=[r.left, r.top, r.right, r.bottom],
        client=[pt.x, pt.y, a.right, a.bottom],
        visible=bool(visible(h)),
        enabled=bool(enabled(h)),
        minimized=bool(iconic(h)),
        maximized=bool(zoomed(h)),
    )


def windows(pid):
    old = _setdpi(ct.c_void_p(-4))
    result = []

    @ENUM
    def add(h, ctx):
        if pid_of(h) == pid:
            try:
                result.append(window(h))
            except RecordError:
                pass
        return True

    try:
        enum(add, 0)
        return result
    finally:
        if old:
            _setdpi(old)


class Guard:
    """Observe from the caller's input desktop, without storing application identities or coordinates."""

    def __init__(self):
        self.pid = None
        self.moved = False
        self.switched = False
        self.ticks = 0
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.active = set()
        self.dpi = None
        self.initial = None
        self.same_desktop = True
        self.thread = threading.Thread(target=self.sample, daemon=True)

    def sample(self):
        from tkdesktop import current_name, input_name

        try:
            self.same_desktop = current_name() == input_name()
            if not self.same_desktop:
                return
            first = getfg()
            self.initial = xy()
            while not self.stop.is_set():
                h = getfg()
                self.active.add(pid_of(h))
                self.switched |= first != h
                p = xy()
                if self.initial is not None and p is not None:
                    self.moved |= p != self.initial
                self.ticks += 1
                self.ready.set()
                self.stop.wait(0.008)
            self.same_desktop = current_name() == input_name()
        except (OSError, RecordError):
            self.same_desktop = False
        finally:
            self.ready.set()

    def __enter__(self):
        self.dpi = _setdpi(ct.c_void_p(-4))
        self.thread.start()
        self.ready.wait(2)
        return self

    def __exit__(self, *unused):
        self.stop.set()
        self.thread.join(2)
        if self.dpi:
            _setdpi(self.dpi)

    def summary(self):
        return dict(
            samples=self.ticks,
            tksoft_observed_foreground=self.pid in self.active if self.ticks else None,
            foreground_changed=self.switched if self.ticks else None,
            mouse_moved=self.moved if self.initial is not None else None,
            observed_mouse=self.initial is not None,
            verified_input_desktop=self.same_desktop and self.ticks > 0,
            sends_desktop_input=False,
        )
