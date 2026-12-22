"""Power-quality recordings. Keep the TK2 frame clock separate from the TK10 plot extent."""

from __future__ import annotations
from pathlib import Path
from datetime import datetime
import math, re, shutil, struct, time, hashlib
from tkoffline import Channel, _require, _string, _read
from tkstore import digest, simple, local, tag, write_json, read_json

WINDOWS = {
    "pq_harmonics": ("实时值", "谐波及间谐波", "谐波测量值"),
    "pq_harmonic_statistics": ("全时域统计", "谐波及间谐波", "谐波全时域统计"),
    "pq_harmonic_power_bins": ("功率区间统计", "谐波及间谐波", "谐波信息统计"),
    "pq_unbalance": ("实时值", "不平衡度", "不平衡度测量值"),
    "pq_unbalance_statistics": ("全时域统计", "不平衡度", "不平衡度全时域统计"),
    "pq_flicker": ("全时域统计", "闪变", "电压闪变统计"),
    "pq_voltage_fluctuation": ("全时域统计", "波动量", "电压波动量全时域统计"),
    "pq_power_changes": ("功率区间及变化量", "功率变化量", "功率变化量统计信息"),
    "pq_power_series": ("功率区间及变化量", "10分钟序列", "有功功率区间10分钟序列统计(平均功率法)"),
    "pq_voltage_deviation": ("全时域统计", "电压偏差", "计算电压偏差统计数据"),
    "pq_frequency_deviation": ("全时域统计", "频率偏差", "计算时间周期选择"),
}
SVG = "SVG注入谐波电流检测"
COMMANDS = set(WINDOWS) | {
    "pq_tab",
    "pq_recalculate",
    "pq_frequency_confirm",
    "pq_svg_channel",
    "pq_svg_scan",
    "pq_svg_period",
}
FORMS = tuple(t[2] for k, t in WINDOWS.items() if k != "pq_power_series")
FORMAT = "tk2_v12_pq"
MAX_SIDE = 64 * 1024 * 1024


def safe_name(name):
    _require(
        0 < len(name) <= 160
        and name == name.strip()
        and re.fullmatch(r"[\w\- （）()]+", name)
        and not re.fullmatch(r"(?i:aux|con|prn|nul|com\d|lpt\d)", name),
        "电能质量配套文件名称异常",
    )
    return name


def known(title, r):
    if not isinstance(r, QualityRecord):
        return False
    return title in FORMS or any(
        title == c.name + "通道10%" + WINDOWS["pq_power_series"][2] for c in r.channels if c.unit == "MW"
    )


class QualityRecord:
    """Validate six related files without inventing missing measurement channels."""

    def __init__(self, path):
        p = Path(path)
        local(p.parent)
        cfg = p.with_suffix(".tkcfg")
        _require(p.suffix.lower() == ".tk2" and simple(p) and simple(cfg), "电能质量模式需要本机原名配对副本")
        b = _read(cfg, 19580)
        u = lambda pos: struct.unpack_from("<I", b, pos)[0]
        _require(
            len(b) == 19580
            and struct.unpack_from("<III", b) == (12, 2021032301, 1)
            and (u(18447), u(18451), u(18731), u(18735), u(18739), u(19024), u(19288), u(19292), u(19572))
            == (1, 280, 16, 1, 280, 260, 1, 284, 3),
            "只支持已经核验的第 12 版 16 通道单记录电能质量文件组",
        )
        stem = safe_name(p.stem)
        names = [safe_name(_string(b[pos : pos + 256])) for pos in (18475, 18763, 19028, 19296)]
        _require(stem == names[0] == names[2] and len(set(names)) == 3, "原名与配置中的文件清单不一致")
        sizes = {".tk2": 288 + u(18471) * 4, ".tkcfg": 19580, ".tkh": u(19019) * 2632, ".tk10": u(19576) * 24}
        _require(
            0 < u(18471)
            and u(18471) % 16 == 0
            and u(19019) * 113 == u(18759)
            and 0 < u(19019)
            and 0 < u(19576),
            "质量记录计数不一致",
        )
        files = [
            p,
            cfg,
            p.with_name(names[1] + ".tkh"),
            p.with_name(names[3] + ".tk10"),
            p.with_suffix(".tks"),
            p.with_suffix(".tkl"),
        ]
        self.members = {}
        for f in files:
            _require(
                f.parent == p.parent and simple(f) and 0 < f.stat().st_size <= MAX_SIDE,
                "缺文件、链接或大小超出本版范围 " + f.suffix,
            )
            if f.suffix.lower() in sizes:
                _require(f.stat().st_size == sizes[f.suffix.lower()], "文件计数与实际大小不符 " + f.suffix)
            self.members[f.name] = digest(f)
        _require(self.members[cfg.name] == hashlib.sha256(b).hexdigest(), "读取期间配置变化")
        with p.open("rb") as f:
            header = f.read(288)
        _require(
            struct.unpack_from("<II", header) == (12, 260)
            and _string(header[8:268]) == stem
            and struct.unpack_from("<I", header, 268)[0] == 1
            and header[272:288] == b[18455:18471],
            "电能质量记录头、起点或分卷不匹配",
        )
        yr, mo, week, day, h, m, s, ms = struct.unpack_from("<8H", header, 272)
        self.origin = datetime(yr, mo, day, h, m, s, ms * 1000)
        _require((self.origin.weekday() + 1) % 7 == week, "记录日期校验失败")
        duration, scale = struct.unpack_from("<fI", b, 17126)
        self.duration_ms = u(19576) * 10
        self.samples = u(18471) // 16
        self.step_ms = 200
        _require(
            math.isfinite(duration)
            and scale == 10
            and abs(duration * 1000 - self.duration_ms) < 0.5
            and u(19019) * 15 == self.samples
            and 0 <= self.duration_ms - 200 * self.samples <= 10000,
            "图形跨度、200 ms 帧和谐波统计计数未通过交叉核对",
        )
        channels = []
        units = {
            "kV": ("V", 1000),
            "A": ("A", 1),
            "MW": ("W", 1000000),
            "Mvar": ("var", 1000000),
            "Hz": ("Hz", 1),
        }
        for i in range(16):
            a = 13422 + i * 232
            label = _string(b[a : a + 16])
            unit = _string(b[a + 76 : a + 84])
            _require(
                label
                and label.isprintable()
                and unit in units
                and struct.unpack_from("<f", b, a + 40)[0] == 10,
                "未核验的质量通道或单位",
            )
            base, k = units[unit]
            _require(_string(b[a + 84 : a + 92]) in ("", base), "存储单位冲突")
            channels.append(Channel(i + 1, label, unit, k, base, bool(b[a + 16])))
        _require(len({c.name for c in channels}) == 16, "通道名不唯一")
        self.channels = tuple(channels)
        self.file = p
        self.record_name = stem
        self.sha256 = self.members[p.name]
        self.config_sha256 = self.members[cfg.name]
        self.id = "pq-" + hashlib.sha256("".join(self.members.values()).encode("ascii")).hexdigest()[:32]

    def metadata(self):
        return dict(
            format=FORMAT,
            record_id=self.id,
            start=self.origin.isoformat(" ", timespec="milliseconds"),
            members=len(self.members),
            tk2_frames=self.samples,
            frame_ms=self.step_ms,
            frame_span_ms=self.samples * self.step_ms,
            plot_span_ms=self.duration_ms,
            harmonic_windows=self.samples // 15,
            channels=[c.info() for c in self.channels],
            note="第 12 版为多文件电能质量试验。曲线总跨度与主记录时长可不同，位置按原厂回读时刻报告，不能套用普通长期监测的采样时钟。",
        )

    def select(self, keys):
        _require(isinstance(keys, (list, tuple)) and keys, "请选择通道")
        out = []
        for key in keys:
            rows = [
                c
                for c in self.channels
                if (type(key) is int and c.number == key) or (isinstance(key, str) and c.name == key)
            ]
            _require(len(rows) == 1, "没有这个质量通道")
            out.append(rows[0])
        return tuple(out)

    def copy(self, folder):
        folder = local(folder)
        for name, sha in self.members.items():
            src = self.file.with_name(name)
            _require(simple(src) and src.stat().st_size <= MAX_SIDE, "源文件已变")
            out = folder / name
            with src.open("rb") as s, out.open("xb") as g:
                shutil.copyfileobj(s, g)
            _require(digest(out) == sha, "电能质量回放副本已变化")
        r = QualityRecord(folder / self.file.name)
        _require(r.id == self.id, "文件组身份变化")
        return r


HZ = "全时域频率偏差统计"
FORMS = FORMS + (HZ,)
COMMANDS |= {
    "pq_frequency_calculate",
    "pq_voltage_select",
    "pq_bin_select",
    "pq_component",
    "pq_harmonic_range",
    "pq_harmonic_confirm",
}
ALLOWED = COMMANDS | {
    "observe",
    "analysis_tab",
    "show_cursor",
    "move_cursor",
    "new_energy_analysis",
    "menu_cancel",
    "cancel_dialog",
    "analysis_close",
    "svg_harmonics",
    "curve_tab",
    "full_wave",
}
STAMP = re.compile(r"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d")


def decimal(x):
    if (
        isinstance(x, str)
        and len(x) < 40
        and re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", x.strip())
    ):
        y = float(x)
        if math.isfinite(y) and y != -2147483648:
            return y


def svg_rows(tables):
    periods = []
    harmonics = []
    if len(tables) != 3:
        return periods, harmonics
    left, head, body = tables
    if len(left["columns"]) != 4 or left["columns"][1] != "起始时刻" or len(head["rows"]) != 2:
        return periods, harmonics
    for row in left["rows"]:
        if STAMP.fullmatch(row[1]) and decimal(row[3]) is not None:
            periods.append(dict(time=row[1], duration=row[2], mean_mvar=decimal(row[3]), band_mvar=row[0]))
    if (
        len(body["columns"]) != 8
        or head["rows"][0][2::2] != ["IA电流谐波子群", "IB电流谐波子群", "IC电流谐波子群"]
        or not body["rows"]
        or body["rows"][0][0] != "基波"
    ):
        return periods, harmonics
    for row in body["rows"]:
        order = 1 if row[0] == "基波" else int(row[0]) if row[0].isdecimal() else None
        if order is None or not any(decimal(x) is not None for x in row[2:]):
            continue
        item = dict(order=order, limit_a=decimal(row[1]))
        for k, start in zip(("IA", "IB", "IC"), (2, 4, 6)):
            item[k] = dict(amps=decimal(row[start]), percent=decimal(row[start + 1]))
        harmonics.append(item)
    return periods, harmonics


COMPONENTS = {
    "voltage": "电压谐波",
    "current": "电流谐波",
    "voltage_inter": "电压间谐波",
    "current_inter": "电流间谐波",
}
BANDS = ("背景区间", "0~10区间") + tuple(f"{i}~{i + 10}区间" for i in range(10, 90, 10)) + ("大于90区间",)
HARMONIC_FORMS = ("谐波测量值", "谐波全时域统计", "谐波信息统计")


def component_title(component, title):
    _require(component in COMPONENTS and title in HARMONIC_FORMS, "谐波分组或主窗口不匹配")
    return COMPONENTS[component] + ("" if title == "谐波测量值" else "子群")


DATE_DISPLAY = "%Y年%m月%d日 %H:%M:%S"
DATE_PARAM = "%Y/%m/%d %H:%M:%S"


def dates(start, end):
    _require(
        all(isinstance(t, str) and STAMP.fullmatch(t) for t in (start, end)),
        "谐波重算的起止时刻必须成对，使用 YYYY/MM/DD HH:MM:SS",
    )
    a, b = [datetime.strptime(t, DATE_PARAM) for t in (start, end)]
    _require(
        a.date() == b.date() and (b - a).total_seconds() >= 3, "本版只支持同一天内、不短于 3 秒的谐波区间"
    )
    return a, b


def harmonic_range(d, option):
    _require(isinstance(option, str) and option.count("|") == 1, "请用竖线分隔两个时刻")
    request = dates(*option.split("|"))

    def read():
        w, items = d.dialog(["谐波全时域统计"], 0)
        edits = [v for v in items if v[1] == 42 and v[5] > 0 and not v[2] & 0x8001]
        _require(len(edits) == 2, "谐波日期选项不完整")
        return w, edits, tuple(datetime.strptime(v[8], DATE_DISPLAY) for v in edits)

    w, edits, limits = read()
    _require(
        limits[0].date() == limits[1].date() and limits[0] <= request[0] < request[1] <= limits[1],
        "起止时刻超出本表可选范围或跨越日期",
    )
    for index in range(2):
        w, edits, shown = read()
        if shown[index] == request[index]:
            continue
        entry = edits[index]
        d._click(w, entry[3] + 8 - w["client"][0], entry[4] + entry[6] // 2 - w["client"][1])
        for i, (current, target) in enumerate(
            zip(shown[index].timetuple()[:6], request[index].timetuple()[:6])
        ):
            if i:
                d.key(w, 9)
            for _ in range(abs(target - current)):
                d.key(w, 0x26 if current < target else 0x28)
        time.sleep(0.24)
        _require(read()[-1][index] == request[index], "谐波起止时刻与请求不符，未提交")
    _require(read()[-1] == request, "谐波时间范围变化")
    return dict(confirmed=[t.strftime(DATE_PARAM) for t in request])


def select_bin(d, index, sequence):
    """Select a measured sequence. A limit-only parent table has no results."""
    _require(
        type(index) is int and 0 <= index < len(BANDS) and type(sequence) is int and 1 <= sequence <= 60,
        "功率区间编号或序列号超出范围",
    )

    def tree():
        w, items = d.dialog(["谐波信息统计"], 0)
        return w, [v for v in items if v[1] == 36 and v[5] > 0 and not v[2] & 0x8000]

    def expand(label):
        w, nodes = tree()
        matches = [n for n in nodes if n[7].strip() == label]
        _require(len(matches) == 1, "选定功率区间缺失或不唯一")
        hit = matches[0]
        if not hit[2] & 0x200:
            d._click(w, hit[3] + hit[5] // 2 - w["client"][0], hit[4] + hit[6] // 2 - w["client"][1], True)
            time.sleep(0.40)

    w, initial = tree()
    _require([n[7] for n in initial] == ["实测值", "净发生值"], "请从新开的功率区间表开始")
    expand("实测值")
    w, nodes = tree()
    _require(tuple(n[7].strip() for n in nodes[1:-1]) == BANDS, "功率区间表布局不符")
    name = BANDS[index]
    expand(name)
    w, nodes = tree()
    _require(
        [n[7].strip() for n in nodes if n[2] & 0x200] == ["实测值", name],
        "同控未在对应功率区间展开有效序列，请查 pq_power_series",
    )
    group = None
    for node in nodes:
        match = re.fullmatch(r"序列\s+(\d+)\s*~\s*(\d+)", node[7])
        if match and int(match[1]) <= sequence <= int(match[2]):
            _require(group is None, "存在多个可能的序列分组")
            group = node[7]
    if group:
        expand(group)
        w, nodes = tree()
        _require(
            [n[7].strip() for n in nodes if n[2] & 0x200] == ["实测值", name, group], "原厂序列分组没有展开"
        )
    item = d.control("序列 " + str(sequence), (36,), nodes)
    d.click_item(w, item)
    time.sleep(0.32)
    w, nodes = tree()
    _require([n[7] for n in nodes if n[2] & 2] == ["序列 " + str(sequence)], "未确认区间中的目标序列")
    return dict(power_bin=index, label=name, sequence=sequence, group=group)


VOLT = WINDOWS["pq_voltage_deviation"][2]
CYCLE = WINDOWS["pq_frequency_deviation"][2]


def voltage_channel(d, signal):
    """The check box is part of the combo itself. A changed caption alone selects no rows."""
    from tkview import tables

    def inspect():
        w, items = d.dialog([VOLT])
        box = [n for n in items if n[1] == 46 and n[5] > 22 and not n[2] & 0x8001]
        _require(len(box) == 1 and box[0][8] == signal.name, "电压通道未选定")
        labels = [v[7] for v in items if v[1] == 26]
        return w, box[0], labels, tables(items)

    d.combo([VOLT], 0, signal.name)
    w, c, labels, t = inspect()
    if labels == ["限值"]:
        d._click(w, c[3] - w["client"][0] + 14, c[4] - w["client"][1] + c[6] // 2)
        time.sleep(0.4)
        d.refresh()
        w, c, labels, t = inspect()
    _require(
        labels == ["限值", signal.name] and len(t) == 1 and len(t[0]["rows"]) == 2,
        "未能在电压偏差表核实所选的单一通道",
    )
    data = t[0]["rows"][1]
    _require(
        t[0]["columns"][:2] == ["额定值", "单位"] and (decimal(data[0]) or 0) > 0 and data[1] == signal.unit,
        "电压偏差表缺少原厂额定值或单位不符",
    )
    return dict(phase=signal.name, rated=data[0], unit=signal.unit)


def voltage_calculate(d, previous):
    q = previous.get("quality_form", {})
    _require(q.get("phase") and not q.get("values_present"), "请先选择并核实电压通道")
    d.press_dialog(VOLT, "开始计算")
    time.sleep(0.65)
    d.refresh()
    _require(len(d.other) == 2 and {w["title"] for w in d.other} == {CYCLE, VOLT}, "未进入电压偏差周期选择")
    d.combo([CYCLE], 0, "0.2S")
    d.press_dialog(CYCLE, "确定")
    return dict(period="0.2S", phase=q["phase"])


def summary(view, items):
    """Use measured columns, never a default threshold, row name or heading as a measurement."""
    tables = view.get("tables", [])
    title = view["dialog"]
    fields = view["fields"]
    out = dict(
        kind="tksoft_quality",
        title=title,
        fields=fields,
        rows=[],
        tables=tables,
        partial=any(t.get("partial") for t in tables),
        cursor_display=view.get("time"),
    )
    if title in HARMONIC_FORMS:
        out["tabs"] = [n[7] for n in items if n[1] == 60 and not n[2] & 0x8000]
        out["selection"] = [
            n[7].strip() for n in items if n[1] == 36 and n[2] & (0x200 | 2) and not n[2] & 0x8000
        ]
    if title == VOLT:
        labels = [n[7] for n in items if n[1] == 26]
        if (
            len(labels) == 2
            and labels[0] == "限值"
            and len(tables) == 1
            and len(tables[0]["rows"]) == 2
            and tables[0]["columns"]
            == ["额定值", "单位", "正偏最大值", "负偏最大值", "绝对值之和", "超限率(%)", "95%大值", "平均值"]
        ):
            row = tables[0]["rows"][1]
            if len(row) == 8 and row[1] == "kV" and (decimal(row[0]) or 0) > 0:
                out.update(
                    phase=labels[1], rated=row[0], unit=row[1], data_table=0, columns=tables[0]["columns"]
                )
                if all(decimal(v) is not None for v in row[2:]):
                    out["rows"] = [row]
    elif title == SVG:
        periods, values = svg_rows(tables)
        out.update(periods=periods, rows=values)
    else:
        rule = {
            "谐波测量值": (0, (1, 3, 5)),
            "谐波全时域统计": (1, (2, 5, 8)),
            "谐波信息统计": (1, (2, 5, 8)),
            "不平衡度测量值": (0, (2,)),
            "不平衡度全时域统计": (0, (2,)),
            "电压波动量全时域统计": (1, (2, 3, 4, 5, 6, 7)),
            "功率变化量统计信息": (0, (2,)),
            HZ: (0, (0, 1, 2, 3, 4)),
        }
        if title.endswith(WINDOWS["pq_power_series"][2]):
            rule[title] = (0, (3,))
        if title in rule:
            index, measured = rule[title]
            if index < len(tables):
                out.update(data_table=index, columns=tables[index]["columns"])
                out["rows"] = [
                    row
                    for row in tables[index]["rows"]
                    if any(i < len(row) and decimal(row[i]) is not None for i in measured)
                ]
        elif title == "电压闪变统计":
            out["rows"] = [
                dict(table=i, row=row)
                for i, t in enumerate(tables)
                for row in t["rows"]
                if STAMP.fullmatch(row[0]) and any(decimal(x) is not None for x in row[1:])
            ]
    out["values_present"] = bool(out["rows"])
    if not out["rows"]:
        out["reason"] = "当前页没有确认的实测单元格。保留原表，空值与限值均不代作测量值。"
    return out


def execute(d, op, a, previous):
    _require(
        isinstance(d.r, QualityRecord) and "(电能质量)" in d.main["title"], "此操作要求经核验的电能质量文件组"
    )
    if op == "pq_tab":
        return d.button(op)
    if op in WINDOWS:
        from tkactions import NAMES

        _require(
            not d.other and d.main["enabled"] and previous.get("tab") == NAMES["pq_tab"], "请先进入电能质量页"
        )
        group, caption, _ = WINDOWS[op]
        anchor = d.control(group, (43,))
        branch = anchor[0].rsplit(".", 1)[0]
        ctrl = d.control(caption, (43,), [v for v in d.nodes if v[0].rsplit(".", 1)[0] == branch])
        _require(0 <= ctrl[4] - d.main["client"][1] < 171, "目标不在质量工具栏")
        d.click_item(d.main, ctrl)
    elif op == "pq_harmonic_range":
        return harmonic_range(d, a.get("option"))
    elif op == "pq_harmonic_confirm":
        title = WINDOWS["pq_frequency_deviation"][2]
        _require(
            len(d.other) == 2 and {w["title"] for w in d.other} == {title, "谐波全时域统计"},
            "未进入谐波周期选择",
        )
        d.combo([title], 0, "3S")
        d.press_dialog(title, "确定")
    elif op == "pq_bin_select":
        return select_bin(d, a.get("x"), a.get("to"))
    elif op == "pq_component":
        title = previous.get("dialog")
        tab = component_title(a.get("option"), title)
        w, items = d.dialog([title], 0)
        d.click_item(w, d.control(tab, (37,), items))
        return dict(tab=tab)
    elif op in ("pq_svg_channel", "pq_voltage_select"):
        signal = d.r.select([a.get("channel")])[0]
        svg = op == "pq_svg_channel"
        _require(signal.unit == ("Mvar" if svg else "kV"), "所选通道不符合原厂项目的量纲")
        if not svg:
            return voltage_channel(d, signal)
        d.combo([SVG], 0, signal.name)
    elif op == "pq_svg_scan":
        w, items = d.dialog([SVG], 0)
        options = [v[8] for v in items if v[1] == 46 and v[5] > 0 and not v[2] & 0x8000]
        _require(len(options) == 1 and d.r.select(options)[0].unit == "Mvar", "请先选原厂无功通道")
        d.press_dialog(SVG, "开始扫描")
    elif op == "pq_svg_period":
        w, items = d.dialog([SVG], 900)
        from tkview import tables

        periods, _ = svg_rows(tables(items, 900))
        stamp = a.get("option")
        _require(
            isinstance(stamp, str)
            and STAMP.fullmatch(stamp)
            and [p["time"] for p in periods].count(stamp) == 1,
            "请选择已扫描到的唯一起始时刻",
        )
        cell = d.control(stamp, (29,), items)
        d.click_item(w, cell)
        return dict(selected=next(p for p in periods if p["time"] == stamp))
    elif op == "pq_frequency_confirm":
        title = WINDOWS["pq_frequency_deviation"][2]
        _require(a.get("option", "0.2S") == "0.2S", "仅核验 0.2S 计算周期")
        d.combo([title], 0, "0.2S")
        d.press_dialog(title, "确定")
    elif op == "pq_frequency_calculate":
        d.press_dialog(HZ, "计算")
    elif op == "pq_recalculate":
        acts = {
            "谐波全时域统计": "重新计算统计数据",
            "不平衡度全时域统计": "重新计算",
            "计算电压偏差统计数据": "开始计算",
            "电压波动量全时域统计": "计算统计数据",
            "功率变化量统计信息": "重新计算",
        }
        title = previous.get("dialog")
        _require(title in acts, "该统计表没有已核实的计算操作")
        if title == VOLT:
            return voltage_calculate(d, previous)
        d.press_dialog(title, acts[title])
    else:
        raise ValueError("未开放的电能质量指令")


def check(op, v, r):
    name = v.get("dialog", "")
    if op in WINDOWS:
        if (op == "pq_power_series" and (not known(name, r) or not name.endswith(WINDOWS[op][2]))) or (
            op != "pq_power_series" and name != WINDOWS[op][2]
        ):
            v["unavailable"] = "未回读预期的电能质量表"
    if op in ("pq_frequency_confirm", "pq_frequency_calculate") and name != HZ:
        v["unavailable"] = "未回读频率统计表"
    if op.startswith("pq_svg_") and name != SVG:
        v["unavailable"] = "未回读谐波电流分析表"


def run(
    repo,
    file,
    analysis="info",
    channel=None,
    period=None,
    x=None,
    component=None,
    power_bin=None,
    sequence=None,
    start=None,
    end=None,
):
    """Read metadata without launching TKSoft, or run a single checked native analysis."""
    r = QualityRecord(repo.resolve(file))
    _require(analysis in ("info", "svg_harmonics", *WINDOWS), "未核验的电能质量分析")
    svg = analysis == "svg_harmonics"
    _require(
        period is None or (svg and isinstance(period, str) and STAMP.fullmatch(period)),
        "无效的无功区间起始时刻",
    )
    _require(
        x is None or (analysis in ("pq_harmonics", "pq_unbalance") and type(x) is int and 260 <= x <= 2390),
        "仅实时测量接受曲线的物理像素横坐标",
    )
    if svg or analysis == "pq_voltage_deviation":
        unit = "Mvar" if svg else "kV"
        _require(r.select([channel])[0].unit == unit, "请明确指定原厂可选的 " + unit + " 通道")
    else:
        _require(channel is None, "该分析读取原厂整表，无单通道输入")
    _require(
        component is None
        or (
            component in COMPONENTS
            and analysis in ("pq_harmonics", "pq_harmonic_statistics", "pq_harmonic_power_bins")
        ),
        "仅谐波表可选择电压、电流、谐波或间谐波",
    )
    if analysis == "pq_harmonic_power_bins":
        _require(
            type(power_bin) is int
            and power_bin in range(11)
            and (sequence is None or type(sequence) is int and 1 <= sequence <= 60),
            "须指定 power_bin (0 为背景，1 至 10 对应逐级区间)，可先查 pq_power_series",
        )
    else:
        _require(power_bin is None and sequence is None, "仅谐波功率区间需要序列号")
    if start is not None or end is not None:
        _require(analysis == "pq_harmonic_statistics", "仅谐波全时域统计可按绝对时刻重算")
        dates(start, end)
    if analysis == "info":
        return r.metadata()
    import tkprogram

    return tkprogram._on_desktop(
        repo, None, _run, r, analysis, channel, period, x, component, power_bin, sequence, start, end
    )


def _run(repo, source, analysis, channel, period, x, component, power_bin, sequence, start, end):
    import tkvendor, tkprefs, tkprogram
    from tksystem import Guard

    with tkprogram.exclusive(repo):
        tkvendor.check_installation()
        _require(not tkvendor.running(), "已打开同控，保留原有窗口")
        job = tag()
        folder = local(repo.jobs) / job
        folder.mkdir()
        r = source.copy(folder)
        plan = dict(
            schema=1,
            job_id=job,
            record_id=r.id,
            path=str(r.file),
            exe=str(tkvendor.PROGRAM),
            format=FORMAT,
            created_ms=time.time_ns() // 1_000_000,
            goal=analysis,
            origin=r.origin.isoformat(" ", timespec="milliseconds"),
            step_ms=r.step_ms,
            duration_ms=r.duration_ms,
            sha256=r.sha256,
            cfg_sha256=r.config_sha256,
            members=r.members,
            channels=[c.info() for c in r.channels],
            raw_targets=None,
        )
        write_json(folder, "job.json", plan)
        prefs = tkprefs.before(folder)
        with Guard() as meter:
            launch = tkvendor.launch(r, background=True)
            meter.pid = launch["pid"]
        launch.update(prefs_sha256=prefs, startup_observation=meter.summary())
        write_json(folder, "launch.json", launch)
        result = dict(
            job_id=job,
            record_id=r.id,
            source="installed_tksoft",
            analysis=analysis,
            ready=False,
            values_present=False,
            finish=dict(closed=False),
            format=FORMAT,
        )
        try:
            with tkprogram.Controller(repo, job) as c:
                try:
                    v = c.do("observe")
                    _require("(电能质量)" in c.d.main["title"], "同控没有进入电能质量回放模式")
                    if analysis == "svg_harmonics":
                        c.tab("analysis_tab")
                        c.do("new_energy_analysis")
                        c.do("svg_harmonics")
                        c.do("pq_svg_channel", channel=channel)
                        v = c.do("pq_svg_scan")
                        options = v.get("quality_form", {}).get("periods", [])
                        result["periods"] = options
                        if options:
                            wanted = period if period is not None else options[0]["time"]
                            v = c.do("pq_svg_period", option=wanted)
                            result.update(
                                selected_time=wanted,
                                period_source="requested" if period else "first_measured",
                            )
                        else:
                            _require(period is None, "未发现指定的无功区间")
                    else:
                        if analysis in ("pq_harmonics", "pq_unbalance"):
                            _require(v["client"][0] == 2560, "屏幕宽度不符合已核验的实时值布局")
                            pixel = 1678 if x is None else x
                            v = c.do("show_cursor", x=pixel)
                            _require(v.get("time"), "未回读到当前光标时刻")
                            result.update(pixel=pixel, displayed_time=v["time"])
                        c.tab("pq_tab")
                        v = c.do(analysis)
                        if analysis == "pq_frequency_deviation":
                            c.do("pq_frequency_confirm")
                            v = c.do("pq_frequency_calculate")
                        elif analysis == "pq_voltage_deviation":
                            chosen = c.do("pq_voltage_select", channel=channel).get("quality_form", {})
                            v = c.do("pq_recalculate")
                            checked = v.get("quality_form", {})
                            _require(
                                checked.get("phase") == r.select([channel])[0].name == chosen.get("phase")
                                and checked.get("rated") == chosen.get("rated")
                                and checked.get("values_present"),
                                "电压通道、额定值或回读统计项不完整",
                            )
                            result.update(channel=channel, period="0.2S")
                        elif analysis == "pq_voltage_fluctuation":
                            v = c.do("pq_recalculate")
                        if analysis == "pq_harmonic_statistics" and start is not None:
                            c.do("pq_harmonic_range", option=start + "|" + end)
                            c.do("pq_recalculate")
                            v = c.do("pq_harmonic_confirm")
                            expected = [t.strftime(DATE_DISPLAY) for t in dates(start, end)]
                            _require(
                                v.get("dialog") == "谐波全时域统计"
                                and [q["value"] for q in v["fields"].get("edits", [])] == expected,
                                "谐波重算后时刻不符",
                            )
                            result.update(recalculated=dict(start=start, end=end, period="3S"))
                        if power_bin is not None:
                            v = c.do("pq_bin_select", x=power_bin, to=sequence or 1)
                            group = c.events[-1]["detail"].get("group")
                            result.update(
                                power_bin=power_bin,
                                power_band=BANDS[power_bin],
                                sequence=sequence or 1,
                                sequence_group=group,
                            )
                        if component:
                            expected = component_title(component, v.get("dialog"))
                            if expected not in v.get("quality_form", {}).get("tabs", []):
                                v = c.do("pq_component", option=component)
                            _require(expected in v.get("quality_form", {}).get("tabs", []), "未确认谐波类型")
                            result["component"] = component
                    table = v.get("quality_form")
                    if power_bin is not None:
                        _require(
                            table
                            and table.get("selection")
                            == ["实测值", BANDS[power_bin]]
                            + ([group] if group else [])
                            + ["序列 " + str(sequence or 1)],
                            "结果不在指定的实测功率序列",
                        )
                    _require(table, "未识别此分析表")
                    result.update(
                        table=table,
                        observation=len(c.events),
                        ready=True,
                        values_present=table["values_present"],
                        note="表格按原厂显示保留，默认时间范围、单位、限值和空列请查 fields 与 tables。实时光标用显示值，非主帧精确定位。",
                    )
                    c.do("analysis_close")
                except Exception as ex:
                    result.update(ready=False, error=str(ex))
                finally:
                    result.update(steps=len(c.events), interaction=c.report())
                    result["finish"] = c.cleanup()
        except Exception as ex:
            result.update(ready=False, error=str(ex))
        finish = result["finish"]
        if (
            not finish.get("closed")
            or finish.get("exit_code") != 0
            or not finish.get("inspected", {}).get("group_unchanged")
        ):
            result.update(ready=False, error=result.get("error") or "未能确认正常结束及完整文件组")
        return result
