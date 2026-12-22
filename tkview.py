"""Read back TKSoft's own accessibility tree, preserving empty and duplicate cells."""

from decimal import Decimal
from pathlib import Path
import re
from tkoffline import _require, RecordError
from tkops import seconds
from tkstore import simple


def interval(label):
    text = label.strip()
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*(s|ms)", text)
    if m:
        scale = 1000 if m[2] == "s" else 1
        return float(Decimal(m[1]) * scale), scale * 10 ** (-len(m[1].partition(".")[2]))
    m = re.fullmatch(r"(-?)(?:(\d+)h:)?(\d+)m:(\d{1,2})s", text)
    if m:
        return (-1 if m[1] else 1) * (int(m[2] or "0") * 3600 + int(m[3]) * 60 + int(m[4])) * 1000, 1000
    return None, None


def precise_ms(mark):
    """Use a numeric display comparison only if the label resolves individual milliseconds."""
    step = mark.get("resolution_ms")
    if type(step) in (int, float) and 0 < step <= 1:
        return mark.get("ms")
    return None


def visible_gap(view):
    """A coarse interval may confirm two distinct pins without proving a millisecond delta."""
    interval = view.get("intervals", {}).get("R-G", {})
    red = view.get("pins", {}).get("red", {}).get("elapsed_ms")
    green = view.get("elapsed_ms")
    shown = interval.get("ms", view.get("red_green_display_ms"))
    return (
        type(red) is int
        and type(green) is int
        and red != green
        and type(shown) in (int, float)
        and abs(shown) > 0
    )


def fields(items):
    """Small, typed summary for a single Qt dialog. No unrelated windows or file lists."""
    clean = [v for v in items if not v[2] & 0x8000 and v[5] > 0]
    boxes = []
    for box in [v for v in clean if v[1] == 46]:
        opts = [v[7] for v in items if v[0].startswith(box[0] + ".") and v[1] == 34]
        boxes.append(dict(label=box[7], value=box[8], options=opts[:65]))
    out = dict(
        labels=[v[7] for v in clean if v[1] == 41 and v[7]][:50],
        buttons=[v[7] for v in clean if v[1] == 43 and v[7]][:45],
        choices=[v[7] for v in clean if v[1] in (44, 45) and v[7]][:45],
        checked=[v[7] for v in clean if v[1] in (44, 45) and v[2] & 16][:45],
        edits=[dict(label=v[7], value=v[8]) for v in clean if v[1] == 42][:35],
        options=boxes[:24],
        menu=[v[7] for v in clean if v[1] == 12 and v[0].count(".") == 1 and v[7]][:50],
    )
    if "选择要显示的曲线" in out["labels"]:
        out["hidden"] = [v[7] for v in items if v[1] == 34]
        out["checked"] = [v[7] for v in items if v[1] == 34 and v[2] & 16]
    return {k: v for k, v in out.items() if v}


def tables(items, limit=280):
    out = []
    for v in items:
        if v[1] != 24 or v[2] & 0x8000:
            continue
        children = [n for n in items if n[0].rsplit(".", 1)[0] == v[0]]
        heads = [n[7] for n in children if n[1] == 25]
        cells = [n[7] for n in children if n[1] == 29]
        width = len(heads)
        if not width or width > 60:
            continue
        rows = [
            cells[k : k + width] for k in range(0, len(cells) - width + 1, width) if any(cells[k : k + width])
        ]
        out.append(
            dict(
                columns=heads,
                rows=rows[:64],
                partial=bool(len(cells) % width or len(rows) > 64 or len(children) >= limit),
            )
        )
    return out


def named_rows(t):
    return [dict(zip(t["columns"], row)) for row in t["rows"]]


def table_info(result, items, name, limit=280):
    data = tables(items, limit)
    if data:
        result["tables"] = data
    if not data:
        return
    f = result["fields"]
    if name == "充放电时间测试":
        rows = data[0]["rows"]
        boxes = f.get("options", [])
        if not (
            len(rows) >= 2
            and len(boxes) == 4
            and len(rows[0]) == 15
            and rows[0][0] == "试验次数"
            and rows[1][1] == "响应时间(s)"
        ):
            return
        cols = []
        family = ""
        for key, unit in zip(rows[0], rows[1]):
            family = key or family
            cols.append(family + (" / " + unit if unit else ""))
        if len(set(cols)) != 15:
            return
        labels = ["reference", "pulse", "measured", "tolerance"]
        result["storage"] = dict(
            kind="tksoft_storage_charge_discharge",
            title=name,
            columns=cols,
            input_choices={k: v["value"] for k, v in zip(labels, boxes)},
            rows=[dict(zip(cols, row)) for row in rows[2:]],
            labels=f.get("labels", []),
            partial=data[0]["partial"],
            notice="没有确认的指令、脉冲信号或有效数据行时，不计算响应时间。",
        )
    for t in data:
        cols = t["columns"]
        if len(set(cols)) != len(cols) or not t["rows"]:
            continue
        if name == "时间段极值分析" and cols[0] == "起始时间":
            result["analysis"] = dict(
                kind="tksoft_period_extrema",
                period=f.get("checked"),
                channel=f.get("labels"),
                columns=cols,
                rows=named_rows(t),
                partial=t["partial"],
            )
        if set(["通道名", "最大值", "最小值", "平均值"]).issubset(cols):
            tabs = [
                v[7]
                for v in items
                if v[1] == 37 and re.fullmatch("[红绿黄]-[红绿黄]", v[7]) and not v[2] & 0x8000
            ]
            selected = [v[7] for v in items if v[1] == 60 and v[7] in tabs]
            result["analysis"] = dict(
                kind="tksoft_extrema",
                range_text=next((x for x in f.get("labels", []) if "---" in x), None),
                tabs=selected or tabs,
                columns=cols,
                rows=named_rows(t),
                partial=t["partial"],
            )


def main_view(d, op, prior=None):
    prior = prior or {}
    a, b, width, height = d.main["client"]
    nodes = [v for v in d.nodes if not v[2] & 0x8000]
    controls = [v[7] for v in nodes if v[1] in (43, 45) and v[7] and 0 <= v[4] - b <= 220]
    tab = next((n[7] for n in nodes if n[1] == 60 and n[7]), None)
    lines = [v for v in nodes if v[1] == 41 and v[7]]
    channel_labels = [c.name for c in d.r.channels]
    channels = []
    values = []
    scales = []
    for node in lines:
        line = node[7].strip()
        if "\n" not in line:
            continue
        name, number = line.split("\n", 1)
        if name.strip() in channel_labels:
            values.append(name.strip() + " " + number.strip())
            channels.append(dict(name=name.strip(), text=number.strip(), y=node[4] + node[6] // 2 - b))
        elif node[3] - a > width * 0.9:
            scales.append(" ".join(line.split()))
    clock = next((v[7] for v in lines if v[7].startswith("G:")), None)
    match = re.search(r"G:(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d[:.]\d{3})", clock or "")
    stamp = match[1] if match else None
    rel = int(seconds(d.r, stamp) * 1000) if stamp else None
    if rel is not None and not 0 <= rel < d.r.duration_ms:
        rel = None
        stamp = None
    marks = {}
    for key, raw in re.findall(r"Δ([RYG]-[RYG]):\s*([^Δ]+)", clock or ""):
        value, res = interval(raw)
        marks[key] = dict(ms=value, resolution_ms=res, display=raw.strip())
    pins = dict(prior.get("pins", {}))
    shown = prior.get("cursor_shown", False)
    if op == "show_cursor":
        shown = not shown
        pins = {}
    if op == "pin" and prior.get("time") and shown:
        if "yellow" in pins:
            pins = {}
        else:
            k = "yellow" if "red" in pins else "red"
            pins[k] = {k: prior.get(k) for k in ["time", "elapsed_ms", "values"]}
    return dict(
        window=d.main["hwnd"],
        transport="child_windows_messages",
        client=[width, height],
        enabled=d.main["enabled"],
        tab=tab,
        available=list(dict.fromkeys(controls)),
        checked=[v[7] for v in nodes if v[1] in (44, 45) and v[2] & 16 and v[7]],
        time=stamp,
        elapsed_ms=rel,
        cursors=clock,
        red_green_display_ms=precise_ms(marks.get("R-G", {})),
        intervals=marks,
        values=values,
        channels=channels,
        scales=scales,
        pins=pins,
        cursor_shown=shown,
        pin_basis="submitted_at_previous_readback_verify_interval_and_export",
        dialog=None,
        dialogs=[],
    )


def observe(d, op, prior=None):
    from tkread import read_nodes

    result = main_view(d, op, prior)
    active = [w for w in d.other if w["enabled"]]
    result["dialogs"] = [w["title"] for w in d.other]
    if not active:
        return result
    menus = []
    for w in active:
        name = w["title"]
        if w["klass"] == "#32770":
            result["dialog"] = name
            from tksave import save_details

            try:
                result["save_as"] = save_details(d)[-1].name
            except RecordError as err:
                result["save_notice"] = str(err)
            continue
        if not w["klass"].startswith("Qt5QWindow"):
            result["dialog"] = "未识别窗口"
            continue
        import tkpq
        from tkactions import traditional_title

        pq = isinstance(d.r, tkpq.QualityRecord) and (tkpq.known(name, d.r) or name == tkpq.SVG)
        limit = 900 if pq else 280
        items = read_nodes(w["hwnd"], d.pid, d.started, table_limit=limit)
        f = fields(items)
        if w["klass"].startswith("Qt5QWindowPopup"):
            menus.append(f.get("menu") or [v[7] for v in items if v[1] == 34][:64])
        else:
            result.update(dialog=name, fields=f)
            table_info(result, items, name, limit)
            traditional = traditional_title(name, d.r)
            if traditional:
                result["traditional_form"] = traditional
            if pq:
                result["quality_form"] = tkpq.summary(result, items)
            for table in result.get("tables", []):
                if table["columns"] == ["文件", "进度", "打开"] and len(table["rows"]) == 1:
                    p = Path(table["rows"][0][0])
                    if p.parent == d.folder and simple(p):
                        result["output_table_path"] = str(p)
            for text in f.get("labels", []):
                path = None
                if text.startswith("已保存至："):
                    path = text.split("：", 1)[-1]
                if text.startswith("当前文件") and "已经保存完毕" in text:
                    path = text[4:].split("已经保存完毕")[0]
                if path and Path(path).parent == d.folder and Path(path) != d.r.file and simple(Path(path)):
                    result["saved_path"] = str(Path(path))
    if menus:
        result.update(menus=menus, dialog="菜单")
    return result
