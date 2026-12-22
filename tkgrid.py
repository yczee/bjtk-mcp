"""Choose an exact, common time scale in TKSoft's plot before placing its cursors."""

from __future__ import annotations
from math import gcd, ceil, log
from functools import lru_cache
from tkoffline import _require
from tkops import seconds


@lru_cache(maxsize=512)
def factors(n):
    terms = [1]
    k = 2
    while k * k <= n:
        group = list(terms)
        while n % k == 0:
            n //= k
            group = [t * k for t in group]
            terms += group
        k = 3 if k == 2 else k + 2
    if n > 1:
        terms += [t * n for t in terms]
    return sorted(terms)


def widths(count, w):
    if count == 1:
        yield ()
    if 12 <= count <= w - 10:
        yield (count,)
    if count < 144 or count > (w - 10) ** 2:
        return
    for a in factors(count):
        b = count // a
        if 12 <= a <= w - 10 and 12 <= b <= w - 10:
            yield a, b


def plan(r, red, green, yellow=None, width=2560):
    _require(width == 2560, "精确缩放只在已校准的 2560 像素宽度上使用")
    colors = ["red", "green"] if yellow is None else ["red", "yellow", "green"]
    requested = [red, green] if yellow is None else [red, yellow, green]
    times = [r.index(seconds(r, t)) * r.step_ms for t in requested]
    _require(len(set(times)) == len(times), "游标时刻不能相同")
    w = 2150
    left = 256
    lo = min(times)
    hi = max(times)
    gap = hi - lo
    middle = (lo + hi) / 2
    span_ideal = max(100, gap * 1.78)
    # An integer millisecond duration S passes through every requested time if S divides W*gcd(T).
    # Dragging a window of B physical columns multiplies its duration by B/W.
    best = None
    spans = sorted(
        (
            s
            for s in factors(w * gcd(*times))
            if max(100, gap + 1) <= s <= min(r.duration_ms, max(10750, gap * 8))
        ),
        key=lambda s: abs(log(s / span_ideal)),
    )
    for span in spans:
        cost = abs(log(span / span_ideal)) + (0 if span % 1075 == 0 else 0.10)
        if best and cost > best[0]:
            continue
        for depth in range(3):
            prod = span * w**depth
            for duration in reversed(factors(prod)):
                if duration < max(hi + 1, span):
                    break
                if duration > r.duration_ms:
                    continue
                for widths_px in widths(prod // duration, w):
                    if len(widths_px) != depth:
                        continue
                    origin = 0
                    length = duration
                    zooms = []
                    # Select the nearest centered drag whose offset is itself a whole number of final pixels.
                    for n, B in enumerate(widths_px):
                        numerator = w ** (depth - n)
                        denom = widths_px[-1] if n or depth == 1 else B * widths_px[1]
                        step = denom // gcd(numerator, denom)
                        low = max(4, ceil((hi - origin) * w / length) - B)
                        high = min(w - B - 4, int((lo - origin) * w / length))
                        idx = min(
                            high // step,
                            max(ceil(low / step), round(((middle - origin) * w / length - B / 2) / step)),
                        )
                        start = idx * step
                        if not low <= start <= high:
                            break
                        origin += start * length / w
                        length *= B / w
                        zooms.append(dict(operation="zoom", x=left + start, to=left + start + B))
                    if len(zooms) != depth:
                        continue
                    px = [round((t - origin) * w / span) for t in times]
                    if any(abs(origin + p * span / w - t) > 1e-6 for t, p in zip(times, px)):
                        continue
                    if not 0 <= min(px) < max(px) <= w - 1:
                        continue
                    margin = min(min(px), w - max(px))
                    if depth and margin < 8:
                        continue
                    score = (
                        cost
                        + abs((min(px) + max(px)) / w - 1) * 0.55
                        + depth * 0.06
                        + (0.025 if duration != r.duration_ms else 0)
                    )
                    if margin < 32:
                        score += 0.8
                    if best and score >= best[0]:
                        continue
                    steps = []
                    if duration != r.duration_ms:
                        steps.extend(
                            [
                                dict(operation="partial_wave"),
                                dict(operation="range_duration", option=str(duration)),
                                dict(operation="range_apply"),
                            ]
                        )
                    steps += zooms
                    for color, t, x in zip(colors, times, px):
                        placed = max(4, min(w - 4, x))
                        steps.append(
                            dict(
                                operation="show_cursor" if color == "red" else "move_cursor",
                                x=left + placed,
                                color=color,
                                target_ms=t,
                            )
                        )
                        for _ in range(abs(x - placed)):
                            steps.append(
                                dict(operation="left" if x < placed else "right", color=color, target_ms=t)
                            )
                        if color != "green":
                            steps.append(dict(operation="pin", color=color, target_ms=t))
                    best = (
                        score,
                        dict(
                            model="aligned_physical_pixels",
                            source="pixel_prediction",
                            physical_width=width,
                            plot_left=left,
                            plot_width=w,
                            initial_span_ms=duration,
                            span_ms=span,
                            start_ms=round(origin, 8),
                            predicted_ms_per_physical_pixel=span / w,
                            steps=steps,
                            target_delta_ms=abs(times[-1] - times[0]),
                            notice="图上读数仍需复核。以同控回读、原厂图和原始样点三者分别为准。",
                        ),
                    )
    return best[1] if best else None
