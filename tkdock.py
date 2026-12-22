"""Non-activating layout for a verified, locally launched replay only."""

import ctypes as ct, threading, time
from ctypes import wintypes as wt
from tksystem import (
    function,
    user,
    H,
    D,
    P,
    cls,
    field,
    visible,
    window,
    windows,
    identity_of,
    pid_of,
    getfg,
    _setdpi,
)
from tkoffline import _require

pos = function("SetWindowPos", wt.BOOL, H, H, ct.c_int, ct.c_int, ct.c_int, ct.c_int, ct.c_uint)
show = function("ShowWindow", wt.BOOL, H, ct.c_int)
metrics = function("GetSystemMetrics", ct.c_int, ct.c_int)
flags = function("GetWindowLongW", wt.LONG, H, ct.c_int)
style = function("SetWindowLongW", wt.LONG, H, ct.c_int, wt.LONG)
ancestor = function("GetAncestor", H, H, ct.c_uint)


def park(w, pid, bottom=True):
    h = w["hwnd"]
    _require(pid_of(h) == pid, "窗口归属变化")
    x = metrics(76) + metrics(78) - 1 - (w["client"][0] - w["rect"][0])
    y = metrics(77) + metrics(79) - 1 - (w["client"][1] - w["rect"][1]) if bottom else 10
    _require(pos(h, 1, x, y, 0, 0, 0x1 | 0x10 | 0x200), "窗口停靠失败")


def match(h, pid):
    return (
        h
        and pid_of(h) == pid
        and ancestor(h, 2) == h
        and (field(cls, h).startswith("Qt5QWindow") or field(cls, h) == "#32770")
    )


EVENT = ct.WINFUNCTYPE(None, H, D, H, wt.LONG, wt.LONG, D, D)
hook = function("SetWinEventHook", H, D, D, H, EVENT, D, D, D)
unhook = function("UnhookWinEvent", wt.BOOL, H)
peek = function("PeekMessageW", wt.BOOL, P(wt.MSG), H, ct.c_uint, ct.c_uint, ct.c_uint)
dispatch = function("DispatchMessageW", wt.LPARAM, P(wt.MSG))


class Dock:
    def __init__(self, pid, started):
        self.pid, self.started = pid, started
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.first = threading.Event()
        self.quit = threading.Event()
        self.active = False
        self.system_events = 0
        self.had_focus = False
        self.restores = 0
        self.dirty = True
        self.errors = []
        self.trace = []
        self.seen = set()

    def work(self):
        pid = self.pid
        _setdpi(ct.c_void_p(-4))

        @EVENT
        def created(reg, evt, h, obj, child, th, t):
            if obj or child or not match(h, pid):
                return
            try:
                self.dirty = True
                if evt == 3:
                    self.active = True
                    self.system_events += 1
                    self.had_focus |= getfg() == h
                old = flags(h, -20)
                if not old & 0x8000000:
                    style(h, -20, old | 0x8000000)
                if len(self.trace) < 30:
                    self.trace.append(
                        [evt, field(cls, h), bool(visible(h)), bool(flags(h, -20) & 0x8000000), getfg() == h]
                    )
            except Exception as ex:
                self.errors.append(str(ex))

        hooks = [hook(a, b, None, created, pid, 0, 0) for a, b in [(0x8000, 0x8002), (3, 3)]]
        try:
            _require(all(hooks), "无法监测本次回放")
            message = wt.MSG()
            next_check = 0.0
            while not self.quit.is_set():
                while peek(ct.byref(message), None, 0, 0, 1):
                    dispatch(ct.byref(message))
                now = time.monotonic()
                if not self.dirty and now < next_check:
                    self.quit.wait(0.007)
                    continue
                next_check = now + 0.18
                self.dirty = False
                try:
                    if identity_of(pid) != self.started:
                        break
                except ValueError:
                    break
                items = windows(pid)
                visible_items = [
                    w
                    for w in items
                    if match(w["hwnd"], pid) and w["visible"] and not w["minimized"] and w["client"][2] >= 6
                ]
                can_restore = [
                    w
                    for w in visible_items
                    if w["title"] not in ("", "正在打开", "录波控制") and "Popup" not in w["klass"]
                ]
                if getfg() in [w["hwnd"] for w in can_restore] and self.restores < 3:
                    self.restores += 1
                    self.had_focus = True
                    self.active = True
                    for w in reversed(can_restore):
                        if match(w["hwnd"], pid) and visible(w["hwnd"]):
                            show(w["hwnd"], 6)
                    time.sleep(0.025)
                    for w in reversed(can_restore):
                        if match(w["hwnd"], pid) and visible(w["hwnd"]) and window(w["hwnd"])["minimized"]:
                            show(w["hwnd"], 4)
                            park(w, pid)
                for w in items:
                    h = w["hwnd"]
                    if not match(h, pid):
                        continue
                    old = flags(h, -20)
                    if not old & 0x8000000:
                        style(h, -20, old | 0x8000000)
                    if not w["visible"] or w["client"][2] < 6 or w["minimized"]:
                        continue
                    if h not in self.seen:
                        park(w, pid)
                    self.seen.add(h)
                self.first.set()
                self.quit.wait(0.006)
        except Exception as ex:
            self.errors.append(str(ex))
        finally:
            self.first.set()
            for reg in hooks:
                if reg:
                    unhook(reg)

    def __enter__(self):
        self.thread.start()
        self.first.wait(1)
        _require(not self.errors and self.thread.is_alive(), "无法监测回放进程 " + str(self.errors))
        return self

    def __exit__(self, *args):
        self.quit.set()
        self.thread.join(2)

    def summary(self):
        return dict(
            parked_windows=len(self.seen),
            foreground_events=self.system_events,
            observed_focus=self.had_focus,
            release_attempts=self.restores,
            errors=self.errors[:3],
        )
