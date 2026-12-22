"""Headless operations on a verified TK2 pair. Only standard-library dependencies.
No calls to TKSoft, a windowing subsystem, network services or the clipboard.
"""

from __future__ import annotations

from datetime import timedelta
from html import escape
from math import ceil, isfinite
from pathlib import Path
from xml.etree import ElementTree as ET

from tkoffline import _require
from tkops import at, bounds, cols, seconds, statistics, cursors, crossings
from tkstore import local, digest, tag, write_json

SOURCE = "tk2_independent"
MARK = "独立绘制 · TK2 原始样点"
PALETTE = ("#0e7490", "#7e52b6", "#b55429", "#187857", "#335fa3", "#9d4f7d")
CURSORS = (("red", "R", "#c42f44"), ("yellow", "Y", "#a66605"), ("green", "G", "#087b5a"))


def stamp(r, i):
    return (r.origin + timedelta(milliseconds=i * r.step_ms)).isoformat(" ", timespec="milliseconds")


def _positive(v, key):
    _require(type(v) in (int, float) and isfinite(v) and v > 0, key + " 需要有限正数")
    return v


def converted(r, channel, times, mode, factor):
    """Conversions require a supplied, explicit ratio or nominal value. No inferred CT/PT."""
    (ch,) = cols(r, [channel])
    _require(isinstance(times, list) and 1 <= len(times) <= 64, "需要 1 至 64 个样点")
    _positive(factor, "变比或额定值")
    if mode == "secondary":
        _require(ch.base_unit in ("V", "A"), "二次量仅接受已确认变比的电压或电流")
        k = ch.divisor / factor
        unit, role = ch.base_unit, "primary_over_secondary_in_same_units"
    else:
        _require(mode in ("pu", "percent"), "请选择 secondary、pu 或 percent")
        k = (100 if mode == "percent" else 1) / factor
        unit, role = ("%" if mode == "percent" else "p.u."), "nominal_in_record_unit"
    rows = []
    for t in times:
        i = r.index(seconds(r, t))
        (v,) = r._values(i, (ch,))
        _require(isfinite(v * k), "转换后数值不在范围内")
        rows.append(dict(index0=i, time=stamp(r, i), original=v, value=v * k))
    return dict(
        source=SOURCE,
        channel=ch.info(),
        mode=mode,
        factor=factor,
        factor_basis=role,
        unit=unit,
        points=rows,
        note="按调用者给定参数计算，未猜测设备变比或额定值。",
    )


def segment_statistics(r, channels, segment_ms, start=0, end=None):
    lo, hi = bounds(r, start, end)
    ch = cols(r, channels)
    _require(
        type(segment_ms) is int and segment_ms >= r.step_ms and segment_ms % r.step_ms == 0,
        "分段长度须是记录步长的正整数倍",
    )
    size = segment_ms // r.step_ms
    count = (hi - lo + size - 1) // size
    _require(
        count * len(ch) <= 256 and (hi - lo) * len(ch) <= 25_000_000,
        "最多返回 256 个分段通道组合，处理 2500 万个数值",
    )
    blocks = []
    for a in range(lo, hi, size):
        b = min(hi, a + size)
        s = statistics(r, at(r, a), at(r, b), channels)
        blocks.append(
            dict(
                start_index0=a,
                stop_index0=b,
                start=stamp(r, a),
                end_exclusive=stamp(r, b),
                rows=b - a,
                partial=b - a < size,
                channels=s["channels"],
            )
        )
    return dict(
        source=SOURCE,
        interval="[start,end)",
        segment_ms=segment_ms,
        segments=blocks,
        rows=hi - lo,
        count=count,
        note="保留末尾不足一段的样点。等值极值取首次出现处。",
    )


def response(
    r,
    channel,
    trigger,
    baseline,
    target,
    start=None,
    end=None,
    lower=0.1,
    upper=0.9,
    tolerance=0.02,
    hold_samples=3,
):
    """Stored-series step metrics relative to a user-supplied trigger. No compliance judgement."""
    (ch,) = cols(r, [channel])
    t0 = r.index(seconds(r, trigger))
    lo, hi = bounds(r, trigger if start is None else start, end)
    _require(
        lo <= t0 < hi and type(hold_samples) is int and 1 <= hold_samples <= hi - t0,
        "起动时刻和持续样点须落在分析区间中",
    )
    _require(
        all(type(v) in (int, float) and isfinite(v) for v in (baseline, target, lower, upper, tolerance)),
        "参数必须为有限实数",
    )
    span = target - baseline
    _require(
        isfinite(span) and span != 0 and 0 < lower < upper <= 1 and 0 < tolerance < 1,
        "需非零阶跃、0 < 起点比例 < 终点比例 ≤ 1 和正容差比例",
    )
    a = b = stable = onset = None
    peak = float("-inf")
    previous = None
    pre_crossed = False
    for i in range(max(lo, t0 - 1), hi):
        (v,) = r._values(i, (ch,))
        p = (v - baseline) / span
        _require(isfinite(p) and isfinite(p * 100), "归一化超出数值范围")
        if i < t0:
            previous = p
            continue
        if i == t0:
            pre_crossed = p >= lower and (previous is None or previous >= lower)
        if a is None and p >= lower:
            a = i
        if b is None and p >= upper:
            b = i
        if abs(p - 1) <= tolerance + 1e-12:
            if onset is None:
                onset = i
            if stable is None and i - onset + 1 >= hold_samples:
                stable = onset
        else:
            onset = None
        if p > peak:
            peak, peak_at = p, i

    def event(i):
        if i is None:
            return None
        return dict(
            index0=i,
            time=stamp(r, i),
            elapsed_from_trigger_ms=(i - t0) * r.step_ms,
            value=r._values(i, (ch,))[0],
        )

    final = onset if onset is not None and hi - onset >= hold_samples else None
    return dict(
        source=SOURCE,
        channel=ch.info(),
        trigger=event(t0),
        baseline=baseline,
        target=target,
        step_ms=r.step_ms,
        fractions=[lower, upper],
        tolerance_fraction_of_step=tolerance,
        hold_samples=hold_samples,
        lower_hit=event(a),
        upper_hit=event(b),
        left_censored=pre_crossed,
        rise_ms=(b - a) * r.step_ms if a is not None and b is not None and not pre_crossed else None,
        first_held_in_band=event(stable),
        final_held_in_band=event(final),
        peak=event(peak_at),
        overshoot_percent=max(0.0, (peak - 1) * 100),
        note="按给定起点和终值，沿阶跃方向取首个实际样点。起动前缺参照且起点已越限时不报上升时间。末次入带只在分析窗内有效，不作标准符合性判定。",
    )


def event_windows(
    r,
    channel,
    threshold,
    direction="either",
    start=0,
    end=None,
    before_ms=100,
    after_ms=100,
    hold_samples=1,
    limit=12,
):
    """Find trigger windows. Overlapping windows merge, the trigger sample is included."""
    lo, hi = bounds(r, start, end)
    _require(
        all(type(v) is int and 0 <= v <= r.duration_ms and v % r.step_ms == 0 for v in (before_ms, after_ms)),
        "事件前后长度须为记录步长的倍数，且不大于录波长度",
    )
    hit = crossings(r, channel, threshold, direction, start, end, hold_samples, limit)
    groups = []
    for e in hit["events"]:
        idx = e["index0"]
        a, b = max(lo, idx - before_ms // r.step_ms), min(hi, idx + 1 + after_ms // r.step_ms)
        if groups and groups[-1][1] >= a:
            groups[-1][1] = max(groups[-1][1], b)
            groups[-1][2].append(idx)
        else:
            groups.append([a, b, [idx]])
    return dict(
        source=SOURCE,
        total_events=hit["count"],
        returned_events=hit["returned"],
        truncated=hit["count"] > hit["returned"],
        channel=hit["channel"],
        threshold=threshold,
        direction=direction,
        hold_samples=hold_samples,
        before_ms=before_ms,
        after_ms=after_ms,
        interval="[start,end)",
        events=hit["events"],
        windows=[
            dict(
                start_s=at(r, a),
                end_exclusive_s=at(r, b),
                start=stamp(r, a),
                end_exclusive=stamp(r, b),
                rows=b - a,
                trigger_indices=ids,
            )
            for a, b, ids in groups
        ],
        note="事件前后按实际样点截取，交叠及相邻窗口合并。将返回的秒数交给 tk_export 可导出各段。",
    )


def envelope(r, ch, lo, hi, pixels, pins=()):
    """First, minimum, maximum and last in temporal order for each horizontal bucket."""
    _require(type(pixels) is int and 1 <= pixels <= 4096, "水平分桶数无效")
    _require(0 <= lo < hi <= r.samples and all(lo <= i < hi for i in pins), "绘图区间无效")
    points = {}
    n = hi - lo
    buckets = min(n, pixels)
    for j in range(buckets):
        a, b = lo + j * n // buckets, lo + (j + 1) * n // buckets
        mn = mx = first = r._values(a, (ch,))[0]
        mi = ma = a
        v = first
        for i in range(a + 1, b):
            v = r._values(i, (ch,))[0]
            if v < mn:
                mn, mi = v, i
            if v > mx:
                mx, ma = v, i
        points[a], points[mi], points[ma], points[b - 1] = first, mn, mx, v
    for i in pins:
        points[i] = r._values(i, (ch,))[0]
    return sorted(points.items())


def fmt(v):
    return f"{v:.7g}" if v else "0"


def svg_wave(r, chs, lo, hi, marks, mono=False):
    """Self-contained data drawing. No scripts, CSS imports, remote fonts or external image links."""
    w, left, right = 1400, 200, 1358
    head, row = 154, 200
    bottom = head + len(chs) * row
    h = bottom + (168 + 38 * len(chs) if marks else 94)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">',
        f"<title>{MARK}</title>",
        "<desc>TK2 独立绘图。原始采样点按时间顺序连接，分桶时保留首尾和极值。非厂商导图。</desc>",
        '<rect width="100%" height="100%" fill="#fff"/>',
        '<g font-family="Segoe UI,Microsoft YaHei,Noto Sans CJK SC,sans-serif">',
    ]
    text, muted, grid = ("#151515", "#444444", "#d1d1d1") if mono else ("#142e41", "#436174", "#d9e4eb")

    def label(x, y, s, size=17, color=text, weight=400, anchor="start"):
        out.append(
            f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" fill="{color}" font-weight="{weight}" text-anchor="{anchor}">{escape(str(s))}</text>'
        )

    def line(x1, y1, x2, y2, color=grid, width=1, dash=""):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(
            f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{color}" stroke-width="{width}"{d}/>'
        )

    def px(i):
        return left + (right - left) * (i - lo) / max(1, hi - lo - 1)

    label(42, 51, "录波趋势", 31, text, 700)
    label(right, 48, MARK, 18, muted, 600, "end")
    label(42, 91, f"{stamp(r, lo)}   —   {stamp(r, hi - 1)}", 22, text, 500)
    label(right, 91, f"{hi - lo:,} 点 / 通道    ·    步长 {r.step_ms} ms", 18, muted, 500, "end")
    line(42, 112, right, 112, muted, 1.3)
    label(42, 141, "通道及量程", 15, muted)
    label(left, 141, "横轴为相对录波起点的秒数", 15, muted)
    label(right, 141, "各通道独立刻度", 15, muted, 400, "end")
    pins = [point["index0"] for _, _, _, point in marks]
    summaries = []
    ticks = min(6, hi - lo - 1)
    tick_idx = [lo + round(i * (hi - lo - 1) / max(ticks, 1)) for i in range(ticks + 1)]
    for k, ch in enumerate(chs):
        color = text if mono else PALETTE[k % len(PALETTE)]
        top = head + row * k
        pts = envelope(r, ch, lo, hi, right - left, pins)
        vmin, vmax = min(v for i, v in pts), max(v for i, v in pts)
        span = vmax - vmin
        if span == 0:
            span = max(abs(vmin) * 0.05, 1e-6)
        mid = (vmin + vmax) / 2

        def py(v):
            return top + row / 2 - (row - 48) * (v - mid) / span

        out.append(f'<g id="channel-{ch.number}">')
        line(42, top, right, top)
        for i in tick_idx:
            line(px(i), top, px(i), top + row)
        for y in [top + row * 0.25, top + row * 0.5, top + row * 0.75]:
            line(left, y, right, y, grid, 1, "4 6")
        if vmin < 0 < vmax:
            line(left, py(0), right, py(0), muted, 1, "8 5")
        label(42, top + 28, f"CH {ch.number:02d}   {ch.unit}", 16, color, 600)
        label(
            42,
            top + 61,
            ch.name,
            min(21, int(137 / max(1, sum(1 if ord(c) > 127 else 0.56 for c in ch.name)))),
            text,
            650,
        )
        label(42, top + 111, "最大   " + fmt(vmax), 15, muted)
        label(42, top + 139, "最小   " + fmt(vmin), 15, muted)
        coord = " ".join(f"{px(i):.3f},{py(v):.3f}" for i, v in pts)
        out.append(
            f'<polyline points="{coord}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>'
        )
        if len(pts) == 1:
            out.append(f'<circle cx="{left}" cy="{py(vmin):.2f}" r="3" fill="{color}"/>')
        for m, (role, short, ink, point) in enumerate(marks):
            ink = text if mono else ink
            x = px(point["index0"])
            v = point["values"][k]["value"]
            line(x, top, x, top + row, ink, 1.5, {"red": "", "green": "8 5", "yellow": "2 4"}[role])
            out.append(
                f'<circle cx="{x:.3f}" cy="{py(v):.3f}" r="3.8" fill="{ink}" stroke="#fff"><title>{short} · {escape(point["time"])} · {v}</title></circle>'
            )
        out.append("</g>")
        summaries.append(
            dict(
                number=ch.number,
                name=ch.name,
                unit=ch.unit,
                vertices=len(pts),
                min=vmin,
                max=vmax,
                includes_pins=all(i in dict(pts) for i in pins),
            )
        )
    line(42, bottom, right, bottom, muted)
    for i in tick_idx:
        label(px(i), bottom + 28, f"{at(r, i):.3f}", 16, muted, 400, "middle")
    if marks:
        line(42, bottom + 52, right, bottom + 52, grid)
        label(42, bottom + 82, "样点读数", 19, text, 650)
        xcol = [335, 671, 1007] if len(marks) == 3 else [416, 881]
        for x, (role, short, ink, p) in zip(xcol, marks):
            label(x, bottom + 82, short + "   " + p["time"], 18, text if mono else ink, 650)
        for k, ch in enumerate(chs):
            y = bottom + 121 + k * 38
            label(42, y, f"CH {ch.number:02d}    {ch.name}", 16)
            for x, (_, _, _, p) in zip(xcol, marks):
                label(x, y, f"{p['values'][k]['value']:.10g} {ch.unit}", 17)
    label(42, h - 22, "独立绘图，非同控原厂导图。密集波形保留每个横向分段的首尾和极值。", 15, muted)
    if marks:
        delta = next(p["index0"] for key, _, _, p in marks if key == "green") - next(
            p["index0"] for key, _, _, p in marks if key == "red"
        )
        label(right, h - 22, f"ΔG−R    {delta * r.step_ms} ms", 17, text, 600, "end")
    out += ["</g>", "</svg>"]
    return "\n".join(out), summaries


def plot(repo, ident, channels, start=0, end=None, red=None, green=None, yellow=None, theme="color"):
    r = repo.record(ident)
    lo, hi = bounds(r, start, end)
    ch = cols(r, channels)
    _require(
        1 <= len(ch) <= 12 and (hi - lo) * len(ch) <= 12_000_000, "每次绘图支持 1 至 12 路，最多 1200 万个值"
    )
    _require(theme in ("color", "mono"), "主题应为 color 或 mono")
    _require(
        (red is None) == (green is None) and (yellow is None or red is not None),
        "请同时给出红绿游标，黄色可选",
    )
    readings = cursors(r, red, green, channels, yellow) if red is not None else {}
    marks = [(name, short, color, readings[name]) for name, short, color in CURSORS if name in readings]
    _require(len({m[3]["index0"] for m in marks}) == len(marks), "绘图时游标不能重合")
    svg, series = svg_wave(r, ch, lo, hi, marks, theme == "mono")
    root = ET.fromstring(svg)
    _require(
        len(root.findall(".//{*}polyline")) == len(ch)
        and len(root.findall(".//{*}circle")) == len(ch) * (len(marks) + int(hi - lo == 1)),
        "矢量图结构复核失败",
    )
    folder = local(repo.output) / ("plot-" + tag())
    folder.mkdir()
    dest = folder / "wave.svg"
    with dest.open("xb") as f:
        f.write(svg.encode("utf8"))
    _require(dest.read_bytes() == svg.encode("utf8"), "绘图回读失败")
    result = dict(
        source=SOURCE,
        native_export=False,
        desktop_input=False,
        record_id=ident,
        format="SVG",
        record_sha256=r.sha256,
        config_sha256=r.config_sha256,
        path=str(dest),
        sha256=digest(dest),
        bytes=dest.stat().st_size,
        theme=theme,
        series=series,
        rows=hi - lo,
        step_ms=r.step_ms,
        start_index0=lo,
        stop_index0=hi,
        first=stamp(r, lo),
        last=stamp(r, hi - 1),
        interval="[start,end)",
        readings=readings,
        reduction="ordered bucket first/min/max/last plus exact cursor indices",
        verification="xml_structure_channel_count_marker_count_byte_readback",
        note="独立从 TK2 样点绘制。不调用桌面，不是原厂图形文件或截图。",
    )
    write_json(folder, "verified.json", result)
    return result
