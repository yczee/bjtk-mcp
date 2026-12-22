"""Conservative inspection of TKSoft feature-curve output. Never treat it as a monitoring pair."""

from pathlib import Path
from datetime import datetime
import struct, math, re
from tkoffline import _require
from tkstore import digest, simple


def inspect_feature(path, record):
    p = Path(path)
    _require(simple(p) and p != record.file and 1024 < p.stat().st_size <= 32 * 1024**2, "特性曲线文件异常")
    data = p.read_bytes()
    _require(struct.unpack_from("<III", data) == (1, 2016091203, 1), "未识别的特性文件头")
    nc = len(record.channels)
    stride = 20 + nc * 8
    choices = []
    for n in range(1, min(10000, len(data) // stride) + 1):
        pos = len(data) - n * stride
        if pos < 12 or struct.unpack_from("<I", data, pos - 4)[0] != n * stride:
            continue
        if re.fullmatch(rb"\d{4}/\d\d/\d\d \d\d[:/]\d\d[:/]\d\d\0", data[pos : pos + 20]):
            choices.append((pos, n))
    result = dict(
        format="TK2_FEATURE",
        sha256=digest(p),
        bytes=len(data),
        layout_supported=False,
        note="特性曲线文件与长期监测配对数据不同。保留当时的原厂显示，精确值以原始样点为准。",
    )
    if not choices:
        result.update(warning="特性文件没有可验证的数据行或格式未知。手动模式需先点击记录。")
        return result
    _require(len(choices) == 1, "存在多种特性数据布局解释")
    pos, count = choices[0]
    extracted = []
    for i in range(count):
        at = pos + i * stride
        text = data[at : at + 19].decode("ascii")
        _require(data[at + 19] == 0, "记录时间长度不对")
        stamp = datetime.strptime(text[:10] + " " + text[11:].replace("/", ":"), "%Y/%m/%d %H:%M:%S")
        offset = int((stamp - record.origin).total_seconds() * 1000)
        _require(-1000 <= offset <= record.duration_ms, "特性时间不在当前录波内")
        nums = struct.unpack_from("<" + str(nc) + "d", data, at + 20)
        _require(all(math.isfinite(v) for v in nums), "特性文件包含无效数据")
        if i >= 8:
            continue
        values = [v / c.divisor for v, c in zip(nums, record.channels)]
        match = []
        for j in range(
            max(0, math.ceil(offset / record.step_ms)),
            min(record.samples, math.ceil((offset + 1000) / record.step_ms)),
        ):
            row = record._fmt.unpack_from(record._data, 288 + j * record._fmt.size)
            overlap = sum(a == b for a, b in zip(nums, row))
            if overlap >= max(3, nc // 2):
                match.append((overlap, j, row))
        e = dict(time=text, values=values, possible_source_row=None)
        if match:
            most = max(s[0] for s in match)
            candidates = [s for s in match if s[0] == most]
            if len(candidates) == 1:
                hits, index, row = candidates[0]
                e.update(
                    possible_source_row=index + 1,
                    matching_channels=hits,
                    differences=[
                        dict(
                            number=c.number,
                            name=c.name,
                            file=a / c.divisor,
                            sample=b / c.divisor,
                            equal_to_channels=[f + 1 for f, y in enumerate(row) if y == a],
                        )
                        for c, a, b in zip(record.channels, nums, row)
                        if a != b
                    ],
                )
        extracted.append(e)
    result.update(
        layout_supported=True,
        rows=count,
        columns=nc,
        header_size=pos,
        stride=stride,
        preview=extracted,
        preview_has_mismatches=any(x.get("differences") for x in extracted),
        time_resolution="second",
        note="最多对前 8 条按同一秒内匹配通道最多的唯一样点作参考核对。预览不说明全部正确。",
    )
    return result
