"""Typed controls for offline analysis. Channel roles must match the actual form."""

from __future__ import annotations
import re, time
from tkoffline import _require

POWER18 = (
    "充电响应分析",
    "放电响应分析",
    "充、放电转换分析",
    "升有功功率调节能力测试",
    "降有功功率调节能力测试",
)
POWER24 = ("充放电时间测试", "充电状态有功功率控制测试", "放电状态有功功率控制测试")
DC = "储能直流分量测试"
REACTIVE18 = "储能无功功率调节能力测试"
REACTIVE24 = "GB/T36548-2024 无功功率调节能力分析"
FORMS = POWER18 + POWER24 + (DC, REACTIVE18, REACTIVE24)
ROLES = (
    "storage_reference",
    "storage_pulse",
    "storage_measured",
    "storage_tolerance",
    "storage_reactive_measured",
)
COMMANDS = set(ROLES) | {"storage18_extract"}
TYPES = (
    "instant_value",
    "fundamental_rms",
    "fundamental_frequency",
    "total_rms",
    "true_rms",
    "pwm_wave",
    "harmonic_value",
)


def available(title, boxes):
    if title not in FORMS:
        return {}
    names = {}
    if title in POWER18 + POWER24:
        names.update(reference=0, pulse=1, measured=2)
        if title in POWER24:
            names.update(tolerance=3)
    elif title == REACTIVE24:
        names.update(reactive_reference=0, pulse=1, reactive_measured=2, measured=3)
    elif title == REACTIVE18:
        names.update(measured=0, reactive_measured=1)
    elif title == DC:
        names.update(measured=0)
    result = {}
    for key, i in names.items():
        if i < len(boxes):
            b = boxes[i]
            result[key] = dict(
                selected=b.get("value"), offered=[x for x in b.get("options", []) if x and x != "请选择"]
            )
    return result


def execute(d, op, params, previous):
    title = previous.get("dialog")
    _require(title in FORMS, "当前表格不支持储能参数")
    if op == "storage18_extract":
        _require(title == REACTIVE18, "仅适用于 2018 无功调节能力表")
        pins = previous.get("pins", {})
        red = pins.get("red", {}).get("elapsed_ms")
        yellow = pins.get("yellow", {}).get("elapsed_ms")
        _require(
            type(red) is int and type(yellow) is int and 0 <= red < yellow and previous.get("cursor_shown"),
            "请先用红、黄游标标出试验范围",
        )
        opts = previous.get("fields", {}).get("options", [])
        _require(
            len(opts) == 2 and [c.unit for c in d.r.select([b["value"] for b in opts])] == ["MW", "Mvar"],
            "请先选择有效有功、无功通道",
        )
        w, nodes = d.dialog([title], 0)
        _require(
            [n[8] for n in nodes if n[1] == 46 and n[5] > 0 and not n[2] & 0x8000]
            == [b["value"] for b in opts],
            "功率通道与上次观察不一致",
        )
        d.press_dialog(title, "提取数据")
        return dict(range_ms=[red, yellow], bounds="red_yellow")
    if title in POWER18 + POWER24:
        max_slot = 4 if title in POWER24 else 3
        _require(op in ROLES[:max_slot], "本表无此参数")
        slot = ROLES.index(op)
        if slot in (0, 1):
            caption = ("设定功率通道", "设定功率脉冲通道")[slot] + (":" if title in POWER18 else "")
            d.press_dialog(title, caption)
            time.sleep(0.16)
    else:
        slots = {
            DC: {"storage_measured": 0},
            REACTIVE18: {"storage_measured": 0, "storage_reactive_measured": 1},
            REACTIVE24: {"storage_measured": 3, "storage_reactive_measured": 2},
        }
        _require(op in slots[title], "该表未开放此参数")
        slot = slots[title][op]
    if op == "storage_tolerance":
        want = params.get("option")
    else:
        channel = d.r.select([params.get("channel")])[0]
        if op != "storage_pulse":
            _require(
                channel.unit == ("Mvar" if op == "storage_reactive_measured" else "MW"),
                "通道单位不符合目标参数",
            )
        want = channel.name
    w, items = d.dialog([title], 0)
    boxes = [c for c in items if c[1] == 46 and c[5] > 0 and not c[2] & 0x8000]
    count = 3 if title in POWER18 else 4 if title in POWER24 else {DC: 1, REACTIVE18: 2, REACTIVE24: 5}[title]
    _require(len(boxes) == count, "储能参数数量与预期不符")
    c = boxes[slot]
    options = [v[7] for v in items if v[0].startswith(c[0] + ".") and v[1] == 34]
    if c[2] & 1 or not want or want not in options:
        return dict(unavailable="同控未提供所选信号或参数，不用其他通道代替", offered=options)
    d.combo([title], slot, want)
    return dict(parameter=op, slot=slot, selected=want)


def results(out):
    from tkpq import decimal

    label = out["title"]
    if label not in FORMS:
        return
    out["roles"] = available(label, out.get("options", []))
    if label == REACTIVE18:
        for t in out["tables"]:
            cols = t["columns"]
            choices = out["roles"]
            if len(cols) != 3 or cols != [
                "日期时间",
                choices["measured"]["selected"] + "(MW)",
                choices["reactive_measured"]["selected"] + "(Mvar)",
            ]:
                continue
            out.update(kind="tksoft_reactive_extraction", columns=cols, partial=t["partial"])
            out["rows"] = [
                dict(zip(cols, row))
                for row in t["rows"]
                if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", row[0])
                and all(decimal(x) is not None for x in row[1:])
            ]
            if out["rows"]:
                out.update(reason=None)
    if label == DC:
        for t in out["tables"]:
            if t["columns"][:4] == ["通道名称", "单位", "直流", "含有率(%)"]:
                out.update(kind="tksoft_dc", columns=t["columns"], partial=t["partial"])
                out["rows"] = [row for row in t["rows"] if decimal(row[2]) is not None]
    if "reference" in out["roles"] and not out["roles"]["reference"]["offered"]:
        out.update(reason="原厂未列出设定功率信号，不能由实测功率推定指令。")
    if "reactive_reference" in out["roles"] and not out["roles"]["reactive_reference"]["offered"]:
        out.update(reason="原厂未列出无功设定命令。")
