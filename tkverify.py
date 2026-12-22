"""Verify exports made by this installation. Do not relabel a screen capture as a TKSoft graph."""

from __future__ import annotations
import csv, re, struct, math
from datetime import datetime
from pathlib import Path
from tkoffline import _require
from tkstore import simple, digest


def inspect_bmp(path):
    p = Path(path)
    _require(simple(p) and 54 <= p.stat().st_size <= 96 * 1024 * 1024, "找不到合格的位图文件")
    b = p.read_bytes()
    magic, n, _, off = struct.unpack_from("<2sIII", b)
    dib, width, sh, planes, depth, compression = struct.unpack_from("<IiiHHI", b, 14)
    height = abs(sh)
    _require(
        magic == b"BM"
        and n == len(b)
        and dib >= 40
        and off >= 14 + dib
        and 256 <= width <= 12000
        and 150 <= height <= 12000
        and planes == 1
        and depth in (24, 32)
        and compression == 0,
        "未通过无压缩 RGB BMP 头校验",
    )
    row = ((width * depth + 31) // 32) * 4
    cpp = depth // 8
    _require(off + height * row == n, "位图像素长度与文件大小不一致")
    colors = {"red": {}, "green": {}, "yellow": {}}
    nonwhite = 0
    footer = 0
    for y in range(height):
        start = off + (height - 1 - y if sh > 0 else y) * row
        for x, j in enumerate(range(start, start + width * cpp, cpp)):
            bl, g, r = b[j], b[j + 1], b[j + 2]
            if min(bl, g, r) < 200:
                nonwhite += 1
                if y >= height * 0.82:
                    footer += 1
            if y < height * 0.055 or y > height * 0.80:
                continue
            color = (
                "red"
                if r > 165 and r - max(g, bl) > 48
                else "green"
                if g > 165 and g - max(r, bl) > 48
                else "yellow"
                if min(r, g) > 165 and min(g, r) - bl > 48 and abs(g - r) < 40
                else None
            )
            if color:
                counts = colors[color]
                counts[x] = counts.get(x, 0) + 1
    lines = {
        color: sorted(x for x, v in counts.items() if v > height * 0.24) for color, counts in colors.items()
    }
    _require(nonwhite > width * height * 0.005, "位图看起来是空图")
    return dict(
        format="BMP",
        width=width,
        height=height,
        depth=depth,
        bytes=n,
        sha256=digest(p),
        long_colored_columns=lines,
        has_red_green=bool(lines["red"] and lines["green"]),
        footer_ink_pixels=footer,
        check="BMP structure, pixel payload and line colors only",
    )


def as_f32(v):
    return struct.unpack("<f", struct.pack("<f", v))[0]


def as_display(v, divisor):
    """Display hypothesis verified against the reference TXT. Unverified magnitudes stay flagged."""
    s = abs(v / divisor)
    k = 10000 if s < 10 else 1000 if s < 100 else 100
    return math.floor(as_f32(as_f32(v * (k / divisor)) + 0.5)) / k


def inspect_txt(path, r):
    p = Path(path)
    _require(simple(p) and 24 < p.stat().st_size <= 400 * 1024 * 1024, "找不到合格的 TXT 导出文件")
    fmt = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}:[0-9]{3}")
    columns = [(c.name + "(" + c.unit + ")").replace(" ", "") for c in r.channels]
    count = match0 = matchprev = 0
    first = last = first_index = last_index = None
    prev_idx = None
    prev_expected = None
    gap = 0

    def values(i):
        vs = r._fmt.unpack_from(r._data, 288 + r._fmt.size * i)
        return [as_display(v, c.divisor) for v, c in zip(vs, r.channels)]

    with p.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f)
        head = next(rows, [])
        _require(
            head and head[0].strip() == "日期时间" and [x.replace(" ", "") for x in head[1:]] == columns,
            "需要同控的日期时间格式和全部通道，按配置顺序输出",
        )
        for line in rows:
            count += 1
            _require(len(line) == len(head) and count <= r.samples, "行宽或行数不符合录波")
            token = line[0].strip()
            _require(bool(fmt.fullmatch(token)), f"第 {count} 条时间不是标准 ASCII 数字的毫秒格式")
            t = datetime.fromisoformat(token[:-4] + "." + token[-3:])
            delta = t - r.origin
            sec_ms = (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000
            i, rem = divmod(sec_ms, r.step_ms)
            _require(0 <= i < r.samples and rem == 0, f"第 {count} 条时间不在原记录的精确样点上")
            if count == 1:
                first = token
                first_index = i
            if prev_idx is not None and prev_idx + 1 != i:
                gap += 1
            last = token
            last_index = i
            actual = list(map(float, line[1:]))
            _require(all(math.isfinite(v) for v in actual), "非有限导出值")
            expected = values(i)
            old = prev_expected if prev_idx == i - 1 else values(max(i - 1, 0))
            match0 += sum(a != v for a, v in zip(actual, expected))
            matchprev += sum(a != v for a, v in zip(actual, old))
            prev_idx = i
            prev_expected = expected
    _require(count > 0, "导出表中没有数据")
    return dict(
        format="TXT",
        sha256=digest(p),
        rows=count,
        columns=len(columns),
        cells=count * len(columns),
        first=first,
        last=last,
        step_ms=r.step_ms,
        discontinuities=gap,
        time_text="standard_ascii_millisecond",
        unexported_prefix_rows=first_index,
        unexported_tail_rows=r.samples - 1 - last_index,
        wrong_cells_same_index=match0,
        wrong_cells_previous_index=matchprev,
        validated_same_index=(gap == match0 == 0),
        source_sha256=r.sha256,
        explanation="分别比较同时间原始样点和前一个样点，不自动调整时间轴。",
    )


def inspect_csv(path, r):
    """Check the TKSoft 6-decimal native CSV. Do not silently move its time axis."""
    from collections import Counter

    p = Path(path)
    _require(simple(p) and 24 < p.stat().st_size <= 512 * 1024**2, "无效的 CSV 输出")
    with p.open("rb") as fd:
        head = fd.readline(8192)
    enc = "utf-8-sig" if head.startswith((b"\xef\xbb\xbf", "日期时间".encode())) else "gb18030"
    expected = [(c.name + "(" + c.unit + ")").replace(" ", "") for c in r.channels]
    timestamp = re.compile("[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}:[0-9]{3}")
    count = mismatch = 0
    largest = 0.0
    offsets = Counter()
    intervals = Counter()
    first = last = index0 = prev = None
    with p.open(encoding=enc, newline="") as fd:
        rows = csv.reader(fd)
        labels = next(rows, [])
        _require(
            labels
            and labels[0].strip() == "日期时间"
            and [x.replace(" ", "") for x in labels[1:]] == expected,
            "CSV 非默认日期时间格式，或通道次序不符",
        )
        for line in rows:
            _require(
                len(line) == len(labels) and timestamp.fullmatch(line[0]), "CSV 行宽或时间格式不符合预期"
            )
            token = line[0]
            dt = datetime.fromisoformat(token[:-4] + "." + token[-3:]) - r.origin
            ms = (dt.days * 86400 + dt.seconds) * 1000 + dt.microseconds // 1000
            if index0 is None:
                index0 = round(ms / r.step_ms)
                first = token
                _require(abs(ms - index0 * r.step_ms) <= 1, "首时刻偏离样点，无法按行比较")
            index = index0 + count
            _require(0 <= index < r.samples, "CSV 行数超出录波")
            if prev is not None:
                intervals[ms - prev] += 1
            prev = ms
            offsets[ms - index * r.step_ms] += 1
            _require(len(intervals) < 256 and len(offsets) < 256, "时间明显错位，无法继续归纳")
            vals = r._fmt.unpack_from(r._data, 288 + r._fmt.size * index)
            for column, value, text in zip(r.channels, vals, line[1:]):
                v = float(text)
                _require(math.isfinite(value) and math.isfinite(v), "非有限 CSV 或录波值")
                error = abs(value / column.divisor - v)
                largest = max(largest, error)
                mismatch += error > 0.50001e-6
            last = token
            count += 1
    _require(count > 0, "空的 CSV 输出")
    same_time = all(k == 0 for k in offsets)
    return dict(
        format="CSV",
        encoding=enc,
        sha256=digest(p),
        rows=count,
        columns=len(expected),
        cells=count * len(expected),
        first=first,
        last=last,
        reference_step_ms=r.step_ms,
        unexported_prefix_rows=index0,
        unexported_tail_rows=r.samples - index0 - count,
        time_minus_reference_ms={str(k): n for k, n in offsets.items()},
        observed_intervals_ms={str(k): n for k, n in intervals.items()},
        wrong_cells_by_row=mismatch,
        max_abs_difference=largest,
        verified_by_row=mismatch == 0,
        exact_timestamps=same_time,
        validated_same_index=same_time and mismatch == 0,
        source_sha256=r.sha256,
        explanation="逐行按六位小数对照。偏差直方图按原厂时间减样点时间计，保留原始文件，不修补时间。",
    )


def inspect_file(p, r, interval=None):
    ext = p.suffix.lower()
    if ext == ".tk2":
        from tkfeature import inspect_feature

        return inspect_feature(p, r)
    if ext == ".bmp":
        return inspect_bmp(p)
    if ext == ".txt":
        return inspect_txt(p, r)
    if ext == ".csv":
        return inspect_csv(p, r)
    if ext == ".xlsx":
        from tkxlsx import inspect_xlsx

        return inspect_xlsx(p, r, interval)
    _require(
        ext in (".mat", ".jpg", ".jpeg", ".png", ".xls", ".cfg", ".dat", ".hdr", ".inf"), "不支持的输出后缀"
    )
    _require(simple(p) and 0 < p.stat().st_size < 512 * 1024**2, "不是普通的非空导出文件")
    with p.open("rb") as f:
        head = f.read(128)
    kind = {".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".png": b"\x89PNG\r\n\x1a\n"}
    _require(ext not in kind or head.startswith(kind[ext]), "导出标记不符合所选格式")
    return dict(
        format=ext[1:].upper(),
        bytes=p.stat().st_size,
        sha256=digest(p),
        check="file_and_signature_only" if ext in kind else "nonempty_file_only",
    )
