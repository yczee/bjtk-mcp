"""Read Windows MSAA for TKSoft in the owning Python client.
The COM binding implements only the documented IAccessible read calls.
"""

from __future__ import annotations
import ctypes as ct
import uuid
from contextlib import contextmanager
from ctypes import wintypes as wt
from tkoffline import _require, RecordError
from tksystem import identity_of, pid_of, _setdpi, function
from functools import lru_cache

ptr = ct.c_void_p
lng = ct.c_long
P = ct.POINTER
ref = ct.byref
ole = ct.WinDLL("ole32")
oleacc = ct.WinDLL("oleacc")
aut = ct.WinDLL("oleaut32")
iid = ct.create_string_buffer(uuid.UUID("618736e0-3c3d-11cf-810c-00aa00389b71").bytes_le)


class Value(ct.Union):
    _fields_ = [("integer", lng), ("dispatch", ptr), ("pair", ptr * 2), ("real", ct.c_double)]


class Variant(ct.Structure):
    _fields_ = [("vt", ct.c_ushort), ("reserved", ct.c_ushort * 3), ("data", Value)]

    def __init__(self, v=0):
        super().__init__()
        self.vt = 3
        self.data.integer = v


_require(ct.sizeof(Variant) == (24 if ct.sizeof(ptr) == 8 else 16), "无效的 COM 数据类型")

initialise = function("CoInitializeEx", lng, ptr, wt.DWORD, lib=ole)
finish = function("CoUninitialize", None, lib=ole)
clear = function("VariantClear", lng, P(Variant), lib=aut)
free = function("SysFreeString", None, ptr, lib=aut)
root_of = function("AccessibleObjectFromWindow", lng, wt.HWND, wt.DWORD, ptr, P(ptr), lib=oleacc)
children = function("AccessibleChildren", lng, ptr, lng, lng, P(Variant), P(lng), lib=oleacc)
methods = {
    "query": (0, ptr, P(ptr)),
    "release": (2,),
    "count": (8, P(lng)),
    "name": (10, Variant, P(ptr)),
    "value": (11, Variant, P(ptr)),
    "role": (13, Variant, P(Variant)),
    "state": (14, Variant, P(Variant)),
    "location": (22, P(lng), P(lng), P(lng), P(lng), Variant),
}


@lru_cache(maxsize=128)
def prototype(which, address):
    return ct.WINFUNCTYPE(lng, ptr, *methods[which][1:])(address)


def call(obj, which, *args):
    address = ct.cast(obj, P(P(ptr))).contents[methods[which][0]]
    return prototype(which, address)(obj, *args)


@contextmanager
def reader(hwnd, pid, started):
    _require(pid_of(hwnd) == pid and identity_of(pid) == started, "控件所属进程与启动记录不符")
    old = _setdpi(ptr(-4))
    hr = initialise(None, 2)
    _require(hr in (0, 1, -2147417850), "无法初始化当前线程的 COM 读取器")
    root = ptr()
    try:
        status = root_of(hwnd, 0xFFFFFFFC, iid, ref(root))
        _require(status == 0 and root.value, "本窗口没有返回可访问对象")
        yield root
    finally:
        if root.value:
            call(root, "release")
        if hr in (0, 1):
            finish()
        if old:
            _setdpi(old)


def string(obj, idx, which):
    val = ptr()
    try:
        ok = call(obj, which, idx, ref(val))
        return ct.wstring_at(val.value)[:512] if ok == 0 and val.value else ""
    finally:
        if val.value:
            free(val)


def num(obj, idx, which):
    val = Variant()
    try:
        return val.data.integer if call(obj, which, idx, ref(val)) == 0 and val.vt == 3 else 0
    finally:
        clear(ref(val))


def read_nodes(hwnd, pid, started, *, table_limit=280):
    """Enumerate the verified child by client object, bounding the number of nodes."""
    rows = []

    def walk(obj, idx, path, depth):
        _require(len(rows) < 3000 and depth < 32, "窗口内容过长，停止读取")
        a, b, c, d = lng(), lng(), lng(), lng()
        call(obj, "location", ref(a), ref(b), ref(c), ref(d), idx)
        role = num(obj, idx, "role")
        state = num(obj, idx, "state")
        name = string(obj, idx, "name")
        val = (
            string(obj, idx, "value")
            if role not in (9, 10, 16, 20, 25, 26, 29, 33, 34, 41, 43, 45, 47)
            else ""
        )
        rows.append([path, role, state, a.value, b.value, c.value, d.value, name, val])
        if idx.data.integer != 0 or state & 0x8000 and depth > 0 or role == 24 and not table_limit:
            return
        n = lng()
        if call(obj, "count", ref(n)) != 0 or n.value <= 0:
            return
        if role == 24:
            n.value = min(n.value, table_limit)
        _require(n.value <= 3000, "窗口子项过多")
        items = (Variant * n.value)()
        got = lng()
        status = children(obj, 0, n, items, ref(got))
        try:
            if status < 0:
                return
            for i in range(got.value):
                v = items[i]
                child = path + "." + str(i)
                if v.vt == 9 and v.data.dispatch:
                    dest = ptr()
                    if call(v.data.dispatch, "query", iid, ref(dest)) == 0 and dest.value:
                        try:
                            walk(dest, Variant(), child, depth + 1)
                        finally:
                            call(dest, "release")
                elif v.vt == 3 and v.data.integer > 0:
                    walk(obj, v, child, depth + 1)
        finally:
            for i in range(got.value):
                clear(ref(items[i]))

    with reader(hwnd, pid, started) as root:
        walk(root, Variant(), "0", 0)
    return rows
