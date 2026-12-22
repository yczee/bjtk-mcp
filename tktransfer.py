"""Independent exports. Does not call TKSoft and does not adjust its output files."""

from __future__ import annotations
from datetime import timedelta
from math import isfinite
from struct import Struct
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED
from tkoffline import HEADER, _require
from tkops import at
from tkstore import digest, tag, local, write_json


def transfer(repo, ident, r, lo, hi, ch, fmt, nominal_hz):
    folder = local(repo.output) / ("raw-" + tag())
    folder.mkdir()
    if fmt == "comtrade":
        extra = exchange(folder, r, lo, hi, ch, nominal_hz)
    elif fmt == "xlsx":
        extra = workbook(folder, r, lo, hi, ch)
    else:
        raise ValueError("不支持的独立格式")
    paths = extra.pop("files")
    out = dict(
        source="tk2_independent",
        record_id=ident,
        record_sha256=r.sha256,
        config_sha256=r.config_sha256,
        format=fmt,
        rows=hi - lo,
        start_index0=lo,
        stop_index0=hi,
        start_s=at(r, lo),
        end_exclusive_s=at(r, hi),
        step_ms=r.step_ms,
        origin=r.origin.isoformat(" ", timespec="milliseconds"),
        channels=[c.info() for c in ch],
        path=str(paths[0]),
        sha256=digest(paths[0]),
        bytes=paths[0].stat().st_size,
        files=[dict(path=str(p), bytes=p.stat().st_size, sha256=digest(p)) for p in paths],
        **extra,
    )
    write_json(folder, "verified.json", out)
    return out


def exchange(folder, r, lo, hi, ch, hz):
    """2013 FLOAT32. Original binary32 channels in base units, one rate, no dummy signals."""
    _require(type(hz) is int and hz in (50, 60), "请指定 50 或 60 Hz 标称频率")
    cfg = folder / "samples.cfg"
    dat = folder / "samples.dat"
    count = hi - lo
    n = len(ch)
    unit = r.step_ms * 1000
    multiplier = 1 if (count - 1) * unit < 4294967295 else 1000
    tick = unit // multiplier
    _require((count - 1) * tick < 4294967295, "记录过长，请拆成多个时段")
    size = r._fmt.size
    row = Struct("<II" + str(n) + "f")
    minimum = [float("inf")] * n
    maximum = [-float("inf")] * n

    def values(index):
        raw = r._fmt.unpack_from(r._data, HEADER + index * size)
        return tuple(raw[c.number - 1] for c in ch)

    with dat.open("xb") as out:
        for j in range(count):
            vs = values(lo + j)
            for k, v in enumerate(vs):
                _require(isfinite(v) and v > -3.4028234663852886e38, "遇到无效或缺失的 FLOAT32 数据")
                minimum[k] = min(minimum[k], v)
                maximum[k] = max(maximum[k], v)
            out.write(row.pack(j + 1, j * tick, *vs))
    start = r.origin + timedelta(milliseconds=lo * r.step_ms)
    clock = start.strftime("%d/%m/%Y,%H:%M:%S.%f")
    # Keep non-ASCII channel names and their full units in the adjacent JSON mapping.
    ids = [f"CH{c.number:02d}" for c in ch]
    lines = ["OFFLINE,TK2,2013", f"{n},{n}A,0D"]
    for k, c in enumerate(ch):
        low = minimum[k]
        high = maximum[k]
        if low == high:
            low, high = low - max(abs(low) * 0.01, 1e-6), high + max(abs(high) * 0.01, 1e-6)
        lines.append(f"{k + 1},{ids[k]},,,{c.base_unit or '1'},1,0,0,{low:.9g},{high:.9g},1,1,P")
    lines.extend(
        [
            str(hz),
            "1",
            f"{1000 / r.step_ms:g},{count}",
            clock,
            clock,
            "FLOAT32",
            str(multiplier),
            "x,x",
            "F,3",
        ]
    )
    with cfg.open("x", encoding="ascii", newline="") as target:
        target.write("\r\n".join(lines) + "\r\n")
    _require(
        cfg.read_bytes().decode("ascii").splitlines() == lines and dat.stat().st_size == count * row.size,
        "配置或数据长度有误",
    )
    with dat.open("rb") as f:
        for j in range(count):
            no, t, *vs = row.unpack(f.read(row.size))
            _require(
                no == j + 1 and multiplier * t == j * unit and tuple(vs) == values(lo + j),
                "COMTRADE 数据回读不符",
            )
    return dict(
        files=[cfg, dat],
        variables=ids,
        verification="all_rows_relative_time_and_base_values",
        revision="2013",
        encoding="FLOAT32",
        start_time=start.isoformat(" ", timespec="milliseconds"),
        nominal_hz=hz,
        analog=n,
        digital=0,
        time_multiplier=multiplier,
        note="长期监测的存储序列，采用原始基本单位。区间起点兼作交换文件参考触发时刻。未推断设备事件、现场时区、同步质量或相别。原名见 channels。",
    )


SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def column(n):
    text = ""
    while n:
        n, i = divmod(n - 1, 26)
        text = chr(65 + i) + text
    return text


def workbook(folder, r, lo, hi, ch):
    """Write streamable, single-sheet XLSX. Dates are text, numbers remain numeric."""
    count = hi - lo
    _require(count <= 1048575, "单张工作表最多容纳 1048575 个样点")
    dest = folder / "samples.xlsx"
    names = ["index0", "elapsed_ms", "local_time"] + [
        f"CH{c.number:02d} {c.name}" + (f" ({c.unit})" if c.unit else "") for c in ch
    ]
    columns = [column(i + 1) for i in range(len(names))]
    types = [("workbook", "sheet.main"), ("worksheets/sheet1", "worksheet"), ("styles", "styles")]
    extra = "".join(
        f'<Override PartName="/xl/{part}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.{kind}+xml"/>'
        for part, kind in types
    )
    content = f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{extra}</Types>'
    base = f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    book = f'<workbook xmlns="{SS}" xmlns:r="{REL}"><sheets><sheet name="Samples" sheetId="1" r:id="rId1"/></sheets></workbook>'
    links = f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{REL}/styles" Target="styles.xml"/></Relationships>'
    styles = f'''<styleSheet xmlns="{SS}">
<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF145465"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFill="1" applyFont="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>'''
    area = f"A1:{columns[-1]}{count + 1}"
    begin = f'''<worksheet xmlns="{SS}"><dimension ref="{area}"/><sheetViews><sheetView workbookViewId="0"><pane xSplit="3" ySplit="1" topLeftCell="D2" activePane="bottomRight" state="frozen"/></sheetView></sheetViews>
<cols><col min="1" max="2" width="17" customWidth="1"/><col min="3" max="3" width="29" customWidth="1"/><col min="4" max="{len(names)}" width="23" customWidth="1"/></cols><sheetData>'''

    def row_xml(j, vals):
        cols = [f'<row r="{j}"' + (' ht="24" customHeight="1"' if j == 1 else "") + ">"]
        for key, v in zip(columns, vals):
            if isinstance(v, str):
                cols.append(
                    f'<c r="{key}{j}" s="{int(j == 1)}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
                )
            else:
                cols.append(f'<c r="{key}{j}"><v>{v}</v></c>')
        return ("".join(cols) + "</row>").encode("utf8")

    def rows():
        return r.rows(at(r, lo), at(r, hi), [c.number for c in ch])

    with ZipFile(dest, "x", compression=ZIP_DEFLATED, compresslevel=3) as z:
        for name, s in [
            ("[Content_Types].xml", content),
            ("_rels/.rels", base),
            ("xl/workbook.xml", book),
            ("xl/_rels/workbook.xml.rels", links),
            ("xl/styles.xml", styles),
        ]:
            ET.fromstring(s)
            z.writestr(name, s)
        with z.open("xl/worksheets/sheet1.xml", "w") as stream:
            stream.write(begin.encode())
            stream.write(row_xml(1, names))
            for j, row in enumerate(rows(), 2):
                stream.write(row_xml(j, row))
            stream.write(f'</sheetData><autoFilter ref="{area}"/></worksheet>'.encode())
    with ZipFile(dest) as z, z.open("xl/worksheets/sheet1.xml") as sheet:
        actual = 0
        expected = rows()
        for _, node in ET.iterparse(sheet, events=("end",)):
            if node.tag != "{" + SS + "}row":
                continue
            data = ["".join(cell.itertext()) for cell in node]
            if not actual:
                _require(data == names, "工作表列名不符")
            else:
                ref = next(expected, ())
                _require(
                    len(data) == len(ref)
                    and data[:3] == list(map(str, ref[:3]))
                    and tuple(map(float, data[3:])) == tuple(ref[3:]),
                    "独立 XLSX 样点或时间不符",
                )
            actual += 1
            node.clear()
        _require(actual == count + 1 and next(expected, None) is None, "独立 XLSX 行数不符")
    return dict(
        files=[dest],
        variables=names,
        verification="all_rows_time_index_values",
        note="独立工作表，时刻按文本保留毫秒。打开后电子表格软件可能进一步舍入数值。",
    )
