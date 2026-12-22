"""Read the two verified TK v3 long-monitor layouts without TKSoft or a device.

Public entry points: Recording(path), rec.point(...), rec.cursors(...), rec.rows(...).
Only the on-disk time axis is used. No implicit sample shift or resampling.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterator, Sequence

VERSION = "2.0.0"
HEADER = 288
STRIDE = 232
# Only accept layouts exercised against locally paired files.
LAYOUTS = {(14444, 20): 8203, (18459, 25): 11058}
SCALES = {"kV": ("V", 1000), "A": ("A", 1), "MW": ("W", 1000000), "Mvar": ("var", 1000000), "": ("", 1)}
MAX_RECORD_BYTES = 512 * 1024 * 1024
STEP_MS = 10


class RecordError(ValueError):
    """Input cannot be interpreted without guessing."""


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise RecordError(message)


def _string(buf: bytes) -> str:
    try:
        return buf.partition(b"\0")[0].decode("gbk").strip()
    except UnicodeError as exc:
        raise RecordError("配置的文字编码与已验证格式不一致") from exc


def _read(path: Path, limit: int) -> bytes:
    _require(path.is_file(), f"找不到文件 {path.name}")
    sz = path.stat().st_size
    _require(0 < sz <= limit, f"{path.name} 大小超出已支持范围")
    with path.open("rb") as f:
        data = f.read(limit + 1 if sz == limit else sz + 1)
    _require(len(data) == sz, f"文件正在变化，请先复制完整录波 {path.name}")
    return data


def _num(value: str | int | float | Decimal) -> Decimal:
    try:
        raw = str(value).strip()
        _require(0 < len(raw) <= 48 and raw.isascii() and "_" not in raw, "秒数格式无效")
        v = Decimal(raw)
    except (ValueError, InvalidOperation) as exc:
        raise RecordError("时间必须为十进制秒数") from exc
    _require(v.is_finite() and 0 <= v <= 10_000_000, "秒数无效或超出范围")
    _require(abs(v.as_tuple().exponent) <= 48, "秒数小数位或指数超出范围")
    return v


def _stamp(value: datetime) -> str:
    return value.isoformat(" ", timespec="milliseconds")


@dataclass(frozen=True)
class Channel:
    number: int  # 1-based, matching user-facing order
    name: str
    unit: str
    divisor: int
    base_unit: str
    display_flag: bool

    def info(self) -> dict:
        return dict(
            number=self.number,
            name=self.name,
            unit=self.unit,
            base_unit=self.base_unit,
            divisor=self.divisor,
            display_flag=self.display_flag,
        )


class Recording:
    """An immutable in-memory snapshot, opened strictly read-only."""

    def __init__(self, path: str | Path):
        path = Path(path)
        _require(path.suffix.lower() == ".tk2", "请传入与同名 .tkcfg 配套的 .tk2 文件")
        cfg = _read(path.with_suffix(".tkcfg"), max(k[0] for k in LAYOUTS))
        _require(len(cfg) in {k[0] for k in LAYOUTS}, "尚未验证这种配置长度或多分卷配置")
        _require(struct.unpack_from("<III", cfg) == (3, 2016091203, 1), "尚未验证这一版配置")
        _require(struct.unpack_from("<II", cfg, len(cfg) - 288) == (1, 280), "只支持单记录配置")
        (n,) = struct.unpack_from("<I", cfg, len(cfg) - 4)
        start = LAYOUTS.get((len(cfg), n))
        _require(start is not None and start + STRIDE * n == len(cfg) - 1601, "不支持该通道表结构")
        (count,) = struct.unpack_from("<I", cfg, len(cfg) - 264)
        _require(count > 0 and count % n == 0, "配置记录数与通道数不相符")
        expected = HEADER + count * 4
        _require(expected <= MAX_RECORD_BYTES, "超出本工具的单记录读取上限")
        data = _read(path, expected)
        _require(
            len(data) == expected and struct.unpack_from("<II", data) == (3, 260),
            "数据长度或文件类型不匹配，不能按长期监测记录解释",
        )
        _require(struct.unpack_from("<I", data, 268) == (1,), "只支持经核对的第一分卷")
        _require(data[272:288] == cfg[-280:-264], "数据和配置的记录起始时间不一致")
        label = _string(data[8:268])
        _require(
            bool(label) and label.isprintable() and label == _string(cfg[-260:-4]),
            "数据与配置的内部记录名不一致",
        )
        year, month, weekday, day, hour, minute, second, ms = struct.unpack_from("<8H", data, 272)
        try:
            self.origin = datetime(year, month, day, hour, minute, second, ms * 1000)
        except ValueError as exc:
            raise RecordError("录波起点时间无效") from exc
        _require(weekday == (self.origin.weekday() + 1) % 7, "录波日期与星期不符")
        self.samples = count // n
        self.duration_ms = self.samples * STEP_MS
        self.last_ms = self.duration_ms - STEP_MS
        duration, interval = struct.unpack_from("<fI", cfg, start + n * STRIDE - 8)
        _require(
            interval == STEP_MS and math.isfinite(duration) and abs(duration * 1000 - self.duration_ms) < 0.5,
            "记录间隔、总时长和行数未能相互印证",
        )
        chs = []
        for i in range(n):
            pos = start + STRIDE * i
            name = _string(cfg[pos : pos + 16])
            unit = _string(cfg[pos + 76 : pos + 84])
            stored = _string(cfg[pos + 84 : pos + 92])
            (step,) = struct.unpack_from("<f", cfg, pos + 40)
            _require(step == interval, f"通道 {i + 1} 记录步长不一致")
            _require(name and name.isprintable(), f"通道 {i + 1} 名称无效")
            _require(unit in SCALES, f"暂不支持第 {i + 1} 路单位 {unit!r}")
            base, divider = SCALES[unit]
            _require(stored in ("", base), f"第 {i + 1} 路存储单位与显示单位不符")
            chs.append(Channel(i + 1, name, unit, divider, base, bool(cfg[pos + 16])))
        self.channels = tuple(chs)
        self._fmt = struct.Struct(f"<{n}f")
        self._data = data
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.config_sha256 = hashlib.sha256(cfg).hexdigest()
        self.record_name = label
        self.file = path.resolve()
        self.step_ms = interval

    def metadata(self) -> dict:
        return dict(
            source="tk2_independent",
            time_basis="record_start_no_shift",
            record=self.record_name,
            sha256=self.sha256,
            cfg_sha256=self.config_sha256,
            start=_stamp(self.origin),
            step_ms=self.step_ms,
            rows=self.samples,
            duration_s=self.duration_ms / 1000,
            last_sample_s=self.last_ms / 1000,
            channels=[c.info() for c in self.channels],
        )

    def select(self, keys: Sequence[str | int] | None = None) -> tuple[Channel, ...]:
        if keys is None:
            return self.channels
        _require(bool(keys) and not isinstance(keys, (str, bytes)), "请用列表提供至少一个通道")
        result = []
        for key in keys:
            if type(key) is int:
                _require(1 <= key <= len(self.channels), "通道编号从 1 开始，且不得超过通道数")
                item = self.channels[key - 1]
            else:
                hits = [c for c in self.channels if c.name == key]
                _require(len(hits) == 1, f"通道 {key!r} 不存在或重名，请用通道编号")
                item = hits[0]
            _require(item not in result, "同一通道仅能选一次")
            result.append(item)
        return tuple(result)

    def index(self, seconds, *, endpoint=False) -> int:
        value = _num(seconds)
        _require(value <= Decimal(self.duration_ms) / 1000, "时间超出本条记录")
        num, den = value.as_integer_ratio()
        i, rem = divmod(num * 1000, den * self.step_ms)
        _require(rem == 0, f"该时刻不在 {self.step_ms} ms 样点上，请明确选取相邻样点")
        _require(i < self.samples or (endpoint and i == self.samples), "此时刻是记录右边界，没有样点")
        return i

    def _values(self, i: int, cols: Sequence[Channel]) -> list[float]:
        _require(0 <= i < self.samples, "无效的原始索引")
        row = self._fmt.unpack_from(self._data, HEADER + i * self._fmt.size)
        result = [row[c.number - 1] / c.divisor for c in cols]
        _require(all(map(math.isfinite, result)), f"第 {i + 1} 行存在非有限值")
        return result

    def point(self, seconds, channels=None) -> dict:
        cols = self.select(channels)
        i = self.index(seconds)
        elapsed = i * self.step_ms
        return dict(
            source="tk2_independent",
            index0=i,
            row1=i + 1,
            seconds=elapsed / 1000,
            time=_stamp(self.origin + timedelta(milliseconds=elapsed)),
            values=[
                dict(number=c.number, name=c.name, unit=c.unit, value=v)
                for c, v in zip(cols, self._values(i, cols))
            ],
        )

    def cursors(self, red_s, green_s, channels=None) -> dict:
        """Data cursors. Times are exact record offsets. No TKSoft GUI input is sent."""
        r, g = self.point(red_s, channels), self.point(green_s, channels)
        return dict(
            source="tk2_data_cursors",
            tksoft_window_changed=False,
            red=r,
            green=g,
            green_minus_red_ms=(g["index0"] - r["index0"]) * self.step_ms,
            green_minus_red=[
                dict(number=a["number"], name=a["name"], unit=a["unit"], value=b["value"] - a["value"])
                for a, b in zip(r["values"], g["values"])
            ],
        )

    def rows(self, start_s, end_s, channels=None) -> Iterator[tuple]:
        """Yield (index0, elapsed_ms, absolute_time, ...engineering units) for [start,end)."""
        cols = self.select(channels)
        lo, hi = self.index(start_s), self.index(end_s, endpoint=True)
        _require(lo < hi, "范围须满足起点 < 终点，含起点、不含终点")
        for i in range(lo, hi):
            elapsed = i * self.step_ms
            yield (i, elapsed, _stamp(self.origin + timedelta(milliseconds=elapsed)), *self._values(i, cols))

    def export_csv(self, dest, start_s, end_s, channels=None) -> dict:
        path = Path(dest)
        _require(path.suffix.lower() == ".csv", "输出文件应以 .csv 结尾")
        cols = self.select(channels)
        lo, hi = self.index(start_s), self.index(end_s, endpoint=True)
        _require(lo < hi, "开始时刻必须早于结束时刻")
        # Channel names come from files. Prefixing the number avoids spreadsheet formulas.
        headings = ["index0", "elapsed_ms", "local_time"] + [
            f"CH{c.number:02d} {c.name}" + (f" ({c.unit})" if c.unit else "") for c in cols
        ]
        # Do not publish a CSV if an invalid input row lies in the selected interval.
        for i in range(lo, hi):
            self._values(i, cols)
        with path.open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(headings)
            writer.writerows(self.rows(start_s, end_s, channels))
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        return dict(
            source="tk2_independent",
            file=str(path.resolve()),
            rows=hi - lo,
            interval="start_included_end_excluded",
            start_index0=lo,
            stop_index0=hi,
            columns=headings,
            sha256=digest,
        )
