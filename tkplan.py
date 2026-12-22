"""TKSoft 2.1.0.1 local display calibration. No desktop input here."""

from __future__ import annotations
import math
from tkoffline import _require
from tkops import seconds


def native_plan(
    r,
    red,
    green,
    screen_width=1707,
    screen_height=912,
    physical_width=2560,
    plot_left=256,
    plot_width=2150,
    yellow=None,
):
    _require(
        (screen_width, screen_height, physical_width, plot_left, plot_width) == (1707, 912, 2560, 256, 2150),
        "当前校准适用于 2560 宽最大化回放和 1707×912 观察图，其他窗口请用两点标定",
    )
    colors = ["red", "green"] if yellow is None else ["red", "yellow", "green"]
    times = [red, green] if yellow is None else [red, yellow, green]
    targets = [r.index(seconds(r, t)) * r.step_ms for t in times]
    _require(len(set(targets)) == len(times), "屏幕游标需落在不同的样点")
    a, b = min(targets), max(targets)
    gap = b - a
    d = r.duration_ms
    t0 = 0.0
    zooms = []
    ratio = screen_width / physical_width
    # The application clamps a drag to at least ten stored intervals on this layout.
    minimum = 10 * r.step_ms
    physical = lambda x: math.floor(x / ratio) - plot_left
    logical = lambda v: (v + plot_left) * ratio

    def lower_odd(x):
        return math.floor((x - 1) * 0.5) * 2 + 1

    def append(start, stop):
        nonlocal d, t0
        new_start = t0 + physical(start) * d / plot_width
        width = d * (physical(stop) - physical(start)) / plot_width
        length = max(minimum, width)
        _require(
            new_start <= a
            and new_start + width >= b
            and 175 <= start < stop <= 1601
            and stop - start >= 6
            and new_start + length <= r.duration_ms + 0.001,
            "目标在显示窗口边界，改用手动选区和两点标定",
        )
        t0, d = new_start, length
        zooms.append(
            dict(
                operation="zoom",
                x=start,
                to_x=stop,
                y=410,
                predicted_from_ms=round(t0, 6),
                predicted_span_ms=round(d, 6),
                drag_ms=round(width, 6),
                limited_by_minimum=width < minimum,
            )
        )

    span = max(minimum * 1.10, gap * 4.3)
    while d > span * 1.52 and len(zooms) < 4:
        count = max(8, round(span * plot_width / d / 3))
        width = 2 * count
        xcenter = logical((a - t0) / d * plot_width)
        x = lower_odd(xcenter - width / 2)
        x = max(x, lower_odd(logical((b - t0) / d * plot_width) - width + width * 0.12) + 2)
        x = max(175, min(1601 - width, x))
        if physical(x) * d / plot_width + t0 > a:
            break
        append(x, x + width)

    def predict(base, length):
        tick = length / plot_width
        choices = []
        for goal in targets:
            # A time is displayed truncated to milliseconds. The observed value at
            # a sample is the first physical plot pixel on/after that sample.
            px = math.ceil((goal - base) / tick - 1e-8)
            x = math.ceil(logical(px))
            # Some physical X positions are not addressable by a scaled click.
            # Move right once from a reachable neighbor in this case.
            if physical(x) > px:
                x -= 1
            n = px - physical(x)
            if n not in (0, 1) or not (180 < x < 1595):
                return None
            choices.append((x, max(0.0, base + px * tick - goal), n))
        return choices

    def quality(q):
        if not q:
            return (9, 1e9)
        offsets = [v[1] for v in q]
        delta = max(offsets) - min(offsets)
        if max(offsets) >= 0.999 or len(set(v[0] for v in q)) < len(q):
            return (9, 1e9)
        tier = 0 if delta < 0.000485 else 1
        center = abs(min(x for x, _, _ in q) + max(x for x, _, _ in q) - 1774)
        # Prefer correct spacing, a direct click over an arrow, then good margins.
        return tier, delta * 10 + sum(c for x, e, c in q) * 0.3 + center * 0.00004 + abs(
            max(offsets) - 0.025
        ) * 0.08

    winner = predict(t0, d)
    best = quality(winner)
    region = None
    # Test all reachable odd-pixel left edges for the minimum time window once.
    if gap < minimum * 0.92 and d > minimum:
        for x in range(175, 1595, 2):
            p = t0 + physical(x) * d / plot_width
            if p > a:
                break
            if p + minimum < b or p + minimum > r.duration_ms:
                continue
            width = 2 * math.ceil(max((b - p) * 1.04, minimum * 0.53) * plot_width / d / 3)
            width = min(1601 - x, width)
            if width < 6 or p + d * width * 1.5 / plot_width < b or d * width * 1.5 / plot_width >= minimum:
                continue
            q = predict(p, minimum)
            score = quality(q)
            if score < best:
                best, region, winner = score, (x, x + width), q
    if best[0] > 0 or not region:
        min_width = max(8, math.ceil(max(minimum, gap * 1.12) * plot_width / d / 3) * 2)
        for width in range(min_width, 1426, 2):
            length = d * width * 1.5 / plot_width
            if length >= d * 0.995:
                break
            left_bound = logical((b - t0) * plot_width / d) - width * 0.95
            right_bound = logical((a - t0) * plot_width / d) - width * 0.05
            first = max(175, lower_odd(left_bound) + 2)
            last = min(1601 - width, lower_odd(right_bound))
            for x in range(first, last + 1, 2):
                p = t0 + physical(x) * d / plot_width
                q = predict(p, length)
                score = quality(q)
                if score < best:
                    best, region, winner = score, (x, x + width), q
    _require(winner and best[0] < 9, "目标位于图边或分辨率不足，用部分波形框选后按实测校准")
    if region:
        append(*region)
    steps = list(zooms)
    for color, goal, (x, error, correct) in zip(colors, targets, winner):
        op = "show_cursor" if color == "red" else "move_cursor"
        steps.append(
            dict(
                operation=op,
                x=x,
                y=435,
                color=color,
                target_ms=goal,
                predicted_offset_ms=round(error - correct * d / plot_width, 7),
            )
        )
        if correct:
            steps.append(
                dict(
                    operation="right",
                    color=color,
                    target_ms=goal,
                    predicted_offset_ms=round(error, 7),
                    recheck_required=True,
                )
            )
        if color != "green":
            steps.append(dict(operation="pin", color=color, target_ms=goal))
    return dict(
        model="TKSoft 2.1.0.1 maximized, local display calibration",
        source="pixel_prediction",
        expected_view=[screen_width, screen_height],
        physical_width=physical_width,
        plot_left=plot_left,
        plot_width=plot_width,
        minimum_span_ms=minimum,
        start_from="full_wave_no_cursors",
        steps=steps,
        predicted_ms_per_physical_pixel=round(d / plot_width, 9),
        target_delta_ms=abs(targets[-1] - targets[0]),
        predicted_delta_ms=round(abs(targets[-1] + winner[-1][1] - targets[0] - winner[0][1]), 6),
        notice="每次只根据本次画面执行一步。箭头微调后再刷新。实际时间差和幅值以稳定后的读回及原厂图为准。",
    )
