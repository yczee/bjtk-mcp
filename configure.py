"""Set up a local inbox. No device configuration, network, credentials, or vendor software bundled."""

from __future__ import annotations
import argparse
import ctypes
import json
import os
from pathlib import Path
import re
from tkstore import simple, local, write_json, digest, Repository
from tkoffline import _require

HERE = Path(__file__).resolve().parent
EXE = "TKSoft(2.0A).exe"
EXPECTED = (2, 1, 0, 1)


def version(file):
    """Read the EXE file version without running it."""
    from ctypes import wintypes as wt

    dll = ctypes.WinDLL("version", use_last_error=True)
    size = dll.GetFileVersionInfoSizeW
    size.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)]
    size.restype = wt.DWORD
    n = size(str(file), None)
    _require(0 < n <= 4 * 1024 * 1024, "无法读取文件版本")
    buf = ctypes.create_string_buffer(n)
    read = dll.GetFileVersionInfoW
    read.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p]
    read.restype = wt.BOOL
    _require(read(str(file), 0, n, buf), "读取版本失败")
    query = dll.VerQueryValueW
    query.argtypes = [ctypes.c_void_p, wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wt.UINT)]
    query.restype = wt.BOOL
    ptr, length = ctypes.c_void_p(), wt.UINT()
    _require(query(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)) and length.value >= 52, "缺少版本信息")
    data = ctypes.cast(ptr, ctypes.POINTER(wt.DWORD))
    _require(data[0] == 0xFEEF04BD, "文件版本块无效")
    a, b = data[2], data[3]
    return a >> 16, a & 65535, b >> 16, b & 65535


def binding(file):
    _require(os.name == "nt", "原厂回放仅支持 Windows")
    file = file.absolute()
    local(file.parent)
    _require(
        simple(file) and file.name == EXE and file.resolve() == file, "需提供可信的本机 TKSoft 程序原路径"
    )
    _require(version(file) == EXPECTED, "仅验证过 TKSoft 2.1.0.1")
    ini = local(file.parent / "ini") / "emStartup.ini"
    _require(
        simple(ini) and re.findall(rb"(?im)^\s*Support104Start\s*=\s*([^\r\n]*)", ini.read_bytes()) == [b"0"],
        "无法确认 104 启动已关闭。请勿使用此安装回放。",
    )
    help_file = file.parent / "documentation" / "tkmanual.qch"
    return dict(
        program=str(file), sha256=digest(file), qch_sha256=digest(help_file) if simple(help_file) else None
    )


def main():
    p = argparse.ArgumentParser(description="只创建本机配置。已存在的配置不会被覆盖。")
    p.add_argument("--root", type=Path, help="新建或复用仓库外的专用本地数据目录")
    p.add_argument("--program", type=Path, help="仅可绑定你已确认来源且配置为离线的 TKSoft(2.0A).exe")
    a = p.parse_args()
    if not (a.root or a.program):
        p.error("请选择 --root 或 --program，也可同时指定")
    install = binding(a.program) if a.program else None
    if install:
        _require(not (HERE / "program.local.json").exists(), "已有程序绑定，未替换")
    if a.root:
        _require(not (HERE / "paths.json").exists(), "已有目录配置，未替换")
        target = a.root.absolute()
        _require(
            target != HERE and HERE not in target.parents and target not in HERE.parents,
            "数据目录与代码目录不能重叠",
        )
        _require(not str(target).startswith(("\\\\", "//")) and ".." not in target.parts, "仅接受本地路径")
        local(next(d for d in (target, *target.parents) if d.exists()))
        target.mkdir(parents=True, exist_ok=True)
        names = ("input", "output", "jobs")
        paths = {name: local(target) / name for name in names}
        for d in paths.values():
            d.mkdir(exist_ok=True)
        Repository(*paths.values())
        write_json(HERE, "paths.json", {k: str(v) for k, v in paths.items()})
        print("录波副本目录", paths["input"])
    if install:
        write_json(HERE, "program.local.json", install)
        print("本机安装已绑定。程序更新后将拒绝调用。")


if __name__ == "__main__":
    main()
