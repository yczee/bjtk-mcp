"""Operations on raw TK2 samples. No network or desktop imports."""

from __future__ import annotations
from datetime import datetime
from decimal import Decimal
import math, re
from tkoffline import Recording, RecordError, _require

STAMP = r"([0-9]{4})[-/]([0-9]{2})[-/]([0-9]{2})[ T]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:[.:]([0-9]{1,3}))?"


def seconds(r: Recording, t):
    """Accept seconds from origin or a plant-local timestamp without time-zone conversion."""
    if isinstance(t, str):
        _require(len(t) <= 48, "时间过长")
        m = re.fullmatch(STAMP, t.strip())
        if m:
            try:
                stamp = datetime(*map(int, m.groups()[:6]), int((m[7] or "0").ljust(3, "0")) * 1000)
            except ValueError as e:
                raise RecordError("无效的现场日期时间") from e
            delta = stamp - r.origin
            return Decimal((delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000) / 1000
    return t


def bounds(r, start, end):
    lo = r.index(seconds(r, start))
    hi = r.samples if end is None else r.index(seconds(r, end), endpoint=True)
    _require(lo < hi, "需要非空区间，含起点不含终点")
    return lo, hi


def at(r, i):
    return i * r.step_ms / 1000


def cols(r, channels):
    if channels is None:
        return r.channels
    _require(
        isinstance(channels, (list, tuple))
        and 1 <= len(channels) <= len(r.channels)
        and all(type(c) is int or (isinstance(c, str) and len(c) <= 64) for c in channels),
        "按准确名称或从 1 开始的编号指定通道",
    )
    return r.select(channels)


def getpoints(r, times, channels=None):
    _require(isinstance(times, list) and 1 <= len(times) <= 64, "每次 1 至 64 个时刻")
    ch = cols(r, channels)
    _require(len(times) * len(ch) <= 320, "单次超过 320 个数值，请缩小选择或导出 CSV")
    return dict(
        source="tk2_independent",
        time_basis="record_start_no_shift",
        points=[r.point(seconds(r, t), channels) for t in times],
    )


def cursors(r, red, green, channels=None, yellow=None):
    cols(r, channels)
    out = r.cursors(seconds(r, red), seconds(r, green), channels)
    if yellow is not None:
        y = r.point(seconds(r, yellow), channels)
        out["yellow"] = y
        out["green_minus_yellow_ms"] = (out["green"]["index0"] - y["index0"]) * r.step_ms
        out["yellow_minus_red_ms"] = (y["index0"] - out["red"]["index0"]) * r.step_ms
        out["green_minus_yellow"] = [
            dict(name=g["name"], unit=g["unit"], number=g["number"], value=g["value"] - b["value"])
            for g, b in zip(out["green"]["values"], y["values"])
        ]
    return out


def sample_window(r, start, end, channels=None):
    lo, hi = bounds(r, start, end)
    ch = cols(r, channels)
    _require(hi - lo <= 512 and (hi - lo) * len(ch) <= 2048, "超过单次 512 行或 2048 个值，请导出 CSV")
    return dict(
        source="tk2_independent",
        start_index0=lo,
        stop_index0=hi,
        step_ms=r.step_ms,
        interval="[start,end)",
        columns=[c.info() for c in ch],
        start=r.point(at(r, lo), [ch[0].number])["time"],
        values=[r._values(i, ch) for i in range(lo, hi)],
    )


def statistics(r, start=0, end=None, channels=None):
    lo, hi = bounds(r, start, end)
    ch = cols(r, channels)
    first = r._values(lo, ch)
    mn = first.copy()
    mx = first.copy()
    mi = [lo] * len(ch)
    ma = mi.copy()
    mean = [0.0] * len(ch)
    m2 = mean.copy()
    for k, i in enumerate(range(lo, hi), 1):
        vs = r._values(i, ch)
        for j, v in enumerate(vs):
            if v < mn[j]:
                mn[j] = v
                mi[j] = i
            if v > mx[j]:
                mx[j] = v
                ma[j] = i
            d = v - mean[j]
            mean[j] += d / k
            m2[j] += d * (v - mean[j])
    vals = []
    for j, c in enumerate(ch):
        variance = max(m2[j] / (hi - lo), 0.0)
        vals.append(
            dict(
                name=c.name,
                number=c.number,
                unit=c.unit,
                first=first[j],
                last=vs[j],
                delta=vs[j] - first[j],
                min=mn[j],
                min_at_s=at(r, mi[j]),
                max=mx[j],
                max_at_s=at(r, ma[j]),
                peak_to_peak=mx[j] - mn[j],
                mean=mean[j],
                population_std=math.sqrt(variance),
                series_rms=math.sqrt(mean[j] ** 2 + variance),
            )
        )
    return dict(
        source="tk2_independent",
        scope="stored_series",
        rows=hi - lo,
        start_s=at(r, lo),
        end_exclusive_s=at(r, hi),
        channels=vals,
    )


def crossings(r, channel, threshold, direction="either", start=0, end=None, hold_samples=1, limit=20):
    lo, hi = bounds(r, start, end)
    ch = cols(r, [channel])
    _require(type(threshold) in (float, int) and math.isfinite(threshold), "阈值必须为有限数")
    _require(direction in ("rising", "falling", "either"), "未知越限方向")
    _require(
        type(limit) is int
        and 1 <= limit <= 100
        and type(hold_samples) is int
        and 1 <= hold_samples <= hi - lo,
        "limit 为 1 到 100，持续样点数不能超过区间",
    )
    events = []
    total = 0
    prev = r._values(lo, ch)[0]
    pending = None
    for i in range(lo + 1, hi):
        value = r._values(i, ch)[0]
        if pending:
            up, j, old, v = pending
            if value < threshold if up else value > threshold:
                pending = None
        if pending is None:
            if prev < threshold <= value and direction != "falling":
                pending = (True, i, prev, value)
            elif prev > threshold >= value and direction != "rising":
                pending = (False, i, prev, value)
        if pending:
            up, j, old, v = pending
            if i - j + 1 >= hold_samples:
                total += 1
                if len(events) < limit:
                    events.append(
                        dict(
                            direction="rising" if up else "falling",
                            index0=j,
                            at_s=at(r, j),
                            time=r.point(at(r, j), [channel])["time"],
                            previous=old,
                            value=v,
                            confirmed_at_s=at(r, i),
                        )
                    )
                pending = None
        prev = value
    return dict(
        source="tk2_independent",
        channel=ch[0].info(),
        threshold=threshold,
        hold_samples=hold_samples,
        timing="first_sample_without_interpolation",
        count=total,
        returned=len(events),
        events=events,
    )
