"""Bounded, local file catalog, content IDs and verified, non-clobbering exports."""

from __future__ import annotations
from dataclasses import dataclass
import csv, hashlib, json, math, os, re, shutil, stat, struct
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from array import array
import sys
from tkoffline import Recording, RecordError, _require
from tkops import at, bounds, cols

MAX_CATALOG = 512


def digest(f):
    with f.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def tag():
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:12]


def identity(r):
    return "tk-" + hashlib.sha256((r.sha256 + "|" + r.config_sha256).encode("ascii")).hexdigest()[:32]


def simple(p, *, folder=False):
    try:
        s = p.lstat()
    except (FileNotFoundError, OSError):
        return False
    if getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or stat.S_ISLNK(s.st_mode):
        return False
    return stat.S_ISDIR(s.st_mode) if folder else (stat.S_ISREG(s.st_mode) and s.st_nlink == 1)


def local(path):
    p = Path(path)
    _require(
        p.is_absolute() and ".." not in p.parts and not str(p).startswith(("\\\\", "//")),
        "目录必须是本机绝对路径",
    )
    for a in list(p.parents)[::-1] + [p]:
        _require(simple(a, folder=True), "目录缺失或包含重解析点")
    _require(p.resolve() == p, "目录规范化前后不一致")
    return p


def write_json(folder, name, result):
    with (folder / name).open("x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)


def read_json(path):
    _require(simple(path) and path.stat().st_size <= 256 * 1024, "无效的任务记录")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_mat_v4(path, r, lo, hi, ch):
    """MATLAB level 4, little endian, one real column vector per channel."""
    n = hi - lo
    names = ["t_s"] + ["CH%02d" % c.number for c in ch]
    with path.open("xb") as f:

        def header(name, length):
            var = (name + "\0").encode("ascii")
            f.write(struct.pack("<5i", 0, length, 1, 0, len(var)))
            f.write(var)

        def doubles(values):
            block = array("d", values)
            if sys.byteorder != "little":
                block.byteswap()
            block.tofile(f)

        header("origin_ymdhms_ms", 7)
        d = r.origin
        doubles([d.year, d.month, d.day, d.hour, d.minute, d.second, d.microsecond // 1000])
        header("step_ms", 1)
        doubles([r.step_ms])
        for j, name in enumerate(names):
            header(name, n)
            for start in range(lo, hi, 32768):
                ends = min(hi, start + 32768)
                if j == 0:
                    doubles(at(r, i) for i in range(start, ends))
                else:
                    c = ch[j - 1]
                    values = (
                        struct.unpack_from("<f", r._data, 288 + (i * len(r.channels) + c.number - 1) * 4)[0]
                        / c.divisor
                        for i in range(start, ends)
                    )

                    def good(buf):
                        for v in buf:
                            _require(math.isfinite(v), "导出遇到非有限数据")
                            yield v

                    doubles(good(values))
    expected = sum(
        20 + len(k) + 1 + count * 8
        for k, count in [("origin_ymdhms_ms", 7), ("step_ms", 1)] + [(name, n) for name in names]
    )
    _require(path.stat().st_size == expected, "MAT 长度校验失败")
    return names


@dataclass
class Repository:
    incoming: Path
    output: Path
    jobs: Path

    def __post_init__(self):
        self.incoming, self.output, self.jobs = map(local, (self.incoming, self.output, self.jobs))
        roots = (self.incoming, self.output, self.jobs)
        _require(
            len(set(roots)) == 3 and not any(a in b.parents for a in roots for b in roots),
            "录波、导出、回放目录必须分开",
        )
        self.opened = {}

    def catalog(self):
        root = local(self.incoming)
        entries = []

        def visit(folder):
            for p in folder.iterdir():
                if p.suffix.lower() == ".tk2" and simple(p):
                    cfg = p.with_suffix(".tkcfg")
                    key = p.relative_to(root).as_posix()
                    if len(key) <= 220 and key.isprintable():
                        with p.open("rb") as f:
                            quality = f.read(8) == b"\x0c\0\0\0\x04\x01\0\0"
                        entries.append(
                            dict(
                                file=key,
                                size=p.stat().st_size,
                                paired=simple(cfg),
                                open_with="tk_native_quality" if quality else "tk_open",
                            )
                        )
                        _require(len(entries) <= MAX_CATALOG, "文件超过 512 份，请缩减工作集中录波数量")
                elif folder == root and simple(p, folder=True):
                    visit(p)

        visit(root)
        return sorted(entries, key=lambda x: x["file"])

    def resolve(self, key):
        _require(
            isinstance(key, str) and 1 <= len(key) <= 220 and "\\" not in key and ":" not in key,
            "从 tk_list 选择返回的相对文件名",
        )
        matches = [entry for entry in self.catalog() if entry["file"] == key]
        _require(len(matches) == 1 and matches[0]["paired"], "文件不在可读清单中或缺同名 .tkcfg")
        p = self.incoming / key
        _require(
            local(p.parent).is_relative_to(self.incoming) and simple(p) and simple(p.with_suffix(".tkcfg")),
            "仅支持根目录下普通文件副本",
        )
        return p

    def open(self, key):
        r = Recording(self.resolve(key))
        ident = identity(r)
        self.opened[ident] = key
        return dict(record_id=ident, file=key, **r.metadata())

    def record(self, ident):
        _require(isinstance(ident, str) and ident in self.opened, "未知录波标识，请在当前会话调用 tk_open")
        r = Recording(self.resolve(self.opened[ident]))
        _require(identity(r) == ident, "录波或配置已改变，请重新打开")
        return r

    def copy_for_gui(self, ident, job_dir):
        r = self.record(ident)
        _require(
            r.file.stem == r.record_name and len(str(job_dir / r.file.name)) < 235,
            "回放需要保留内部原名并采用较短路径",
        )
        for src, h in [(r.file, r.sha256), (r.file.with_suffix(".tkcfg"), r.config_sha256)]:
            dest = job_dir / src.name
            with src.open("rb") as s, dest.open("xb") as d:
                shutil.copyfileobj(s, d)
            _require(digest(dest) == h, "复制录波后校验不一致")
        return Recording(job_dir / r.file.name)

    def export(self, ident, start=0, end=None, channels=None, fmt="csv", nominal_hz=50):
        r = self.record(ident)
        lo, hi = bounds(r, start, end)
        ch = cols(r, channels)
        _require(fmt in ("csv", "txt", "mat", "xlsx", "comtrade"), "未知的样点导出格式")
        _require((hi - lo) * len(ch) <= 25_000_000, "单次导出不超过 2500 万个值，请缩小区间")
        if fmt in ("xlsx", "comtrade"):
            from tktransfer import transfer

            return transfer(self, ident, r, lo, hi, ch, fmt, nominal_hz)
        folder = local(self.output) / ("raw-" + tag())
        folder.mkdir()
        tmp = folder / ("writing." + fmt)
        dest = folder / ("samples." + fmt)
        if fmt in ("csv", "txt"):
            # Preserve datetime to the millisecond as text in the tab-separated file.
            # These headers identify this as an independent export, never a native TXT.
            delim = "," if fmt == "csv" else "\t"
            if fmt == "csv":
                variables = r.export_csv(tmp, at(r, lo), at(r, hi), channels)["columns"]
            else:
                variables = ["index0", "elapsed_ms", "local_time"] + [
                    f"CH{c.number:02d} {c.name}" + (f" ({c.unit})" if c.unit else "") for c in ch
                ]
                with tmp.open("x", encoding="utf-8-sig", newline="") as f:
                    wr = csv.writer(f, delimiter=delim)
                    wr.writerow(variables)
                    for i, ms, clock, *vals in r.rows(at(r, lo), at(r, hi), channels):
                        wr.writerow([i, ms, clock[:-4] + ":" + clock[-3:], *vals])
            with tmp.open(encoding="utf-8-sig", newline="") as f:
                rd = csv.reader(f, delimiter=delim)
                _require(next(rd) == variables, "导出表头错误")
                for i, ms, clock, *vals in r.rows(at(r, lo), at(r, hi), channels):
                    row = next(rd, [])
                    if fmt == "txt":
                        clock = clock[:-4] + ":" + clock[-3:]
                    _require(
                        row[:3] == [str(i), str(ms), clock] and list(map(float, row[3:])) == vals,
                        f"导出后读回第 {i} 个样点不一致",
                    )
                _require(next(rd, None) is None, "导出行数超出区间")
        else:
            variables = write_mat_v4(tmp, r, lo, hi, ch)
        _require(not dest.exists(), "目标已存在")
        tmp.rename(dest)
        out = dict(
            source="tk2_independent",
            record_id=ident,
            record_sha256=r.sha256,
            config_sha256=r.config_sha256,
            format=fmt,
            rows=hi - lo,
            start_index0=lo,
            stop_index0=hi,
            start_s=at(r, lo),
            end_exclusive_s=at(r, hi),
            verification="all_rows_time_index_values" if fmt in ("csv", "txt") else "v4_binary_length",
            separator={"csv": "comma", "txt": "tab"}.get(fmt),
            step_ms=r.step_ms,
            origin=r.origin.isoformat(" ", timespec="milliseconds"),
            variables=variables,
            channels=[c.info() for c in ch],
            path=str(dest),
            sha256=digest(dest),
            bytes=dest.stat().st_size,
        )
        write_json(folder, "verified.json", out)
        return out
