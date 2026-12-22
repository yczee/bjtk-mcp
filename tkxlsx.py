"""Read only the observed single-sheet TKSoft XLSX. No repair, extraction or Excel process."""

from __future__ import annotations
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile
import math, re
from tkoffline import RecordError, _require
from tkstore import simple, digest

SHEET = "xl/worksheets/sheet1.xml"
THEME = "xl/theme/theme1.xml"
PARTS = {
    SHEET,
    THEME,
    "xl/workbook.xml",
    "xl/_rels/workbook.xml.rels",
    "docProps/app.xml",
    "docProps/core.xml",
    "xl/sharedStrings.xml",
    "xl/styles.xml",
    "_rels/.rels",
    "[Content_Types].xml",
}
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
EPOCH = datetime(1899, 12, 30)


def safe_data(z, name):
    data = z.read(name)
    _require(
        b"<!DOCTYPE" not in data and b"<!ENTITY" not in data and b"\x00" not in data,
        "只读取普通同控 UTF-8 XML",
    )
    return data


def excel_ms(text):
    _require(bool(re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,18})?", text)), "Excel 日期序列值无效")
    return round(Decimal(text) * 86400000)


def stamp(ms):
    return (EPOCH + timedelta(milliseconds=ms)).isoformat(" ", timespec="milliseconds")


def read_rows(z, r, report):
    items = z.infolist()
    _require(
        len(items) == len(PARTS) and {s.filename for s in items} == PARTS,
        "只支持已核对的同控单表 XLSX。请保留原件，不经第三方重存",
    )
    for s in items:
        _require(
            s.file_size <= (300 * 1024**2 if s.filename == SHEET else 2 * 1024**2) and not s.flag_bits & 1,
            "XLSX 分段过大或加密",
        )
    parts = {}
    bad = []
    for name in sorted(PARTS - {SHEET}):
        content = safe_data(z, name)
        try:
            parts[name] = ET.fromstring(content)
        except ET.ParseError as ex:
            if name != THEME:
                raise
            bad.append(dict(part=name, line=ex.position[0], column0=ex.position[1], error=str(ex)[:150]))
        if name.endswith(".rels"):
            _require(not any(c.get("TargetMode") == "External" for c in parts[name]), "不读取含外部链接的表")
    report["xml_issues"] = bad
    wb = parts["xl/workbook.xml"]
    prop = wb.find(NS + "workbookPr")
    _require(
        len(wb.findall(NS + "sheets/" + NS + "sheet")) == 1
        and (prop is None or prop.get("date1904", "0") in ("0", "false")),
        "不支持多表或 1904 日期系统",
    )
    names = ["".join(n.itertext()) for n in parts["xl/sharedStrings.xml"].findall(NS + "si")]
    cols = ["日期时间"] + [c.name + "(" + c.unit + ")" for c in r.channels]
    # Data are numeric, read using a bounded pull parser. The corrupt theme in some
    # original TKSoft exports must be reported separately from the sheet content.
    seen = 0
    body = None
    closing = False
    previous = b""
    parser = ET.XMLPullParser(events=("start", "end"))
    with z.open(SHEET) as fd:
        while block := fd.read(65536):
            raw = previous + block
            _require(
                b"<!DOCTYPE" not in raw and b"<!ENTITY" not in raw and b"\x00" not in raw,
                "工作表包含不支持的 XML",
            )
            previous = block[-16:]
            parser.feed(block)
            for kind, node in parser.read_events():
                if node.tag == NS + "sheetData":
                    if kind == "start":
                        _require(body is None, "工作表数据区重复")
                        body = node
                    else:
                        closing = True
                if kind != "end" or node.tag != NS + "row":
                    continue
                seen += 1
                _require(
                    body is not None
                    and not closing
                    and seen <= r.samples + 1
                    and node.get("r") == str(seen)
                    and len(node) == len(cols),
                    "工作表顺序、长度或行宽不符",
                )
                values = []
                for i, cell in enumerate(node):
                    _require(
                        cell.tag == NS + "c"
                        and cell.get("r") == chr(65 + i) + str(seen)
                        and len(cell) == 1
                        and cell[0].tag == NS + "v"
                        and cell[0].text is not None,
                        "单元格缺省、含公式或位置不符",
                    )
                    token = cell[0].text
                    if seen == 1:
                        _require(
                            cell.get("t") == "s"
                            and token.isdigit()
                            and int(token) < len(names)
                            and names[int(token)].replace(" ", "") == cols[i].replace(" ", ""),
                            "日期时间、通道名、单位或顺序与源记录不符",
                        )
                    else:
                        _require(
                            cell.get("t", "n") == "n" and len(token) <= 48, "当前只核对纯数值和日期序列值"
                        )
                        values.append(excel_ms(token) if not i else float(token))
                if seen > 1:
                    _require(all(math.isfinite(v) for v in values), "工作表含非有限值")
                    yield values
                body.remove(node)
                node.clear()
        parser.close()
    _require(seen > 0 and closing, "缺少工作表表头或数据区")


def inspect_xlsx(path, r, interval=None):
    """Compare order and time separately, never adjust the recording or infer a time zone."""
    p = Path(path)
    _require(simple(p) and 0 < p.stat().st_size <= 256 * 1024**2, "需要普通同控 XLSX 文件")
    report = dict(
        format="XLSX",
        bytes=p.stat().st_size,
        sha256=digest(p),
        source_sha256=r.sha256,
        rows=0,
        cells=0,
        columns=len(r.channels),
        reference_step_ms=r.step_ms,
        date_system="Excel_1900_no_timezone",
        expected_interval=interval,
        verified_by_row=False,
        validated_same_index=False,
        exact_timestamps=False,
    )
    origin = r.origin - EPOCH
    origin = (origin.days * 86400 + origin.seconds) * 1000 + origin.microseconds // 1000
    start = interval["start_index0"] if interval else None
    times = Counter()
    gaps = Counter()
    wrong = {-1: 0, 0: 0, 1: 0}
    prev = None
    max_err = 0.0
    try:
        with ZipFile(p) as z:
            for row in read_rows(z, r, report):
                ms = row[0]
                if prev is None:
                    report["first"] = stamp(ms)
                    if start is None:
                        k = round((ms - origin) / r.step_ms)
                        if 0 <= k < r.samples and abs(ms - origin - k * r.step_ms) <= 1:
                            start = k
                else:
                    gaps[ms - prev] += 1
                prev = ms
                if start is not None:
                    i = start + report["rows"]
                    times[ms - origin - i * r.step_ms] += 1
                    for off in wrong:
                        if wrong[off] is None:
                            continue
                        if not 0 <= i + off < r.samples:
                            wrong[off] = None
                            continue
                        expected = r._values(i + off, r.channels)
                        for actual, v in zip(row[1:], expected):
                            wrong[off] += not math.isclose(actual, v, rel_tol=1e-13, abs_tol=1e-10)
                            if off == 0:
                                max_err = max(max_err, abs(actual - v))
                report["rows"] += 1
                _require(len(times) < 256 and len(gaps) < 256, "工作表时间严重错位")
    except (BadZipFile, ET.ParseError, InvalidOperation, OverflowError, ValueError, RuntimeError) as exc:
        if isinstance(exc, RecordError):
            raise
        raise RecordError("同控 XLSX 不完整或格式异常") from exc
    n = report["rows"]
    report.update(
        cells=n * len(r.channels),
        has_rows=bool(n),
        header_only=not n,
        workbook_xml_well_formed=not report["xml_issues"],
        reference_start_index0=start,
        reference_basis="observed_cursor_pair" if interval else "first_timestamp_if_in_record",
        row_count_matches=n == interval["rows"] if interval else None,
        time_minus_reference_ms={str(k): v for k, v in times.items()},
        observed_intervals_ms={str(k): v for k, v in gaps.items()},
    )
    if n:
        report["last"] = stamp(prev)
    if n and start is not None:
        correct = wrong[0] == 0
        same_time = set(times) == {0}
        report.update(
            wrong_cells_by_index_offset={str(k): v for k, v in wrong.items()},
            exact_timestamps=same_time,
            verified_by_row=correct,
            validated_same_index=correct and same_time,
            matching_index_offsets=[k for k, v in wrong.items() if v == 0],
            max_abs_difference_by_row=max_err,
        )
    report["explanation"] = (
        "不换时区、不移动原数据。偏移 −1 表示对照红游标起算的前一条样点。主题 XML 另行检查，不能由工作表可读推断整个文件正常。"
    )
    return report
