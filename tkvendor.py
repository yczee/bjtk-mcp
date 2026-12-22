"""Launch only the known installed TKSoft replay binary with a verified local file.
No device setup, network, GUI injection, process takeover or command passthrough.
"""

from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tkoffline import Recording, RecordError

from tkstore import read_json, simple, local

_BINDING = Path(__file__).resolve().with_name("program.local.json")
PROGRAM = _BINDING.parent / "disabled" / "TKSoft(2.0A).exe"
VERSION_HASH = QCH_HASH = None
if _BINDING.exists():
    _data = read_json(_BINDING)
    PROGRAM = Path(_data["program"])
    VERSION_HASH, QCH_HASH = _data["sha256"], _data.get("qch_sha256")


def running() -> list[int]:
    """Return matching replay PIDs only. No shell, WMI, window activation or tasklist."""
    if os.name != "nt":
        raise RecordError("厂商回放只支持已核定的本机 Windows 安装")
    import ctypes as ct
    from ctypes import wintypes as w

    class Entry(ct.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("refs", w.DWORD),
            ("pid", w.DWORD),
            ("heap", ct.c_size_t),
            ("module", w.DWORD),
            ("threads", w.DWORD),
            ("parent", w.DWORD),
            ("priority", w.LONG),
            ("flags", w.DWORD),
            ("exe", w.WCHAR * 260),
        ]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes, snapshot.restype = [w.DWORD, w.DWORD], w.HANDLE
    first, more = kernel.Process32FirstW, kernel.Process32NextW
    for call in (first, more):
        call.argtypes, call.restype = [w.HANDLE, ct.POINTER(Entry)], w.BOOL
    close = kernel.CloseHandle
    close.argtypes, close.restype = [w.HANDLE], w.BOOL
    handle = snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not handle or handle == w.HANDLE(-1).value:
        raise RecordError("无法核对已有回放进程，停止启动")
    try:
        item = Entry()
        item.size = ct.sizeof(Entry)
        if not first(handle, ct.byref(item)):
            raise RecordError("进程清单不可用，停止启动")
        found = []
        while True:
            if item.exe.casefold() == PROGRAM.name.casefold():
                found.append(int(item.pid))
            if not more(handle, ct.byref(item)):
                if ct.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                    raise RecordError("进程清单不完整，停止启动")
                return found
    finally:
        close(handle)


def check_installation():
    if not VERSION_HASH or not PROGRAM.is_absolute() or PROGRAM.name != "TKSoft(2.0A).exe":
        raise RecordError("本机原厂回放未绑定，请先核实安装并使用 configure.py --program")
    from configure import version, EXPECTED

    local(PROGRAM.parent)
    if not simple(PROGRAM) or PROGRAM.resolve() != PROGRAM or version(PROGRAM) != EXPECTED:
        raise RecordError("未找到已验证的本机同控主程序")
    with PROGRAM.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != VERSION_HASH:
            raise RecordError("TKSoft 程序版本已变化，请先重新核实")
    config = local(PROGRAM.parent / "ini") / "emStartup.ini"
    if not simple(config):
        raise RecordError("回放设置路径无效")
    ini = config.read_bytes()
    if re.findall(rb"(?im)^\s*Support104Start\s*=\s*([^\r\n]*)", ini) != [b"0"]:
        raise RecordError("未能确认 104 启动已关闭，停止打开")


def launch(r: Recording, *, background=True):
    if background is not True or r.record_name.startswith("SYNTHETIC_ONLY_"):
        raise RecordError("仅对可信的实际录波启用已绑定的后台回放程序")
    check_installation()
    if r.file.stem != r.record_name or not re.fullmatch(r"[\w\- （）()]+", r.record_name):
        raise RecordError("原厂程序需要保留记录内部原名，请使用原名的配对副本")
    if not re.fullmatch(r"[A-Za-z]:\\.*", str(r.file)) or len(str(r.file)) > 245:
        raise RecordError("本机回放只接受本地短路径")
    occupied = running()
    if occupied:
        raise RecordError(f"已有 TKSoft 进程 {occupied}，未启动，也未切换任何窗口")
    with r.file.open("rb") as f, r.file.with_suffix(".tkcfg").open("rb") as cfg:
        if (
            hashlib.file_digest(f, "sha256").hexdigest() != r.sha256
            or hashlib.file_digest(cfg, "sha256").hexdigest() != r.config_sha256
        ):
            raise RecordError("录波副本已变化，请重新打开")
    from tkdesktop import ReplayProcess, OfflineWindow, verify
    from tksystem import identity_of, windows
    import time

    p = ReplayProcess(r)
    try:
        started = identity_of(p.pid)
        visible = False
        with OfflineWindow(p.pid, started) as desktop:
            stop = time.monotonic() + 20
            while p.poll() is None and time.monotonic() < stop:
                matches = [
                    w
                    for w in windows(p.pid)
                    if w["enabled"]
                    and w["visible"]
                    and w["title"].startswith("TK系列便携式电量记录分析仪")
                    and w["title"].replace("\\", "/").endswith(" - " + r.file.as_posix())
                ]
                if len(matches) == 1:
                    verify(matches[0]["hwnd"])
                    visible = True
                    time.sleep(0.32)
                    break
                time.sleep(0.05)
        code = p.poll()
        if code is not None:
            raise RecordError(f"进程已提前退出（{code}），无法确认文件已打开")
        return dict(
            source="tksoft_file_argument",
            pid=p.pid,
            file=str(r.file),
            desktop_name=verify(),
            mode="background",
            started=started,
            clock="CST-8",
            startup=desktop.summary(),
            exe=str(PROGRAM),
            sha256=r.sha256,
            status="process_started",
            window_confirmed=visible,
            next="等待程序核对回放标题与可用控件",
        )
    finally:
        p.release()
