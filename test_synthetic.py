"""Generate independent parser fixtures. Never open these artificial files in TKSoft."""

from __future__ import annotations
import argparse
from pathlib import Path
import json
import struct
from hashlib import sha256
from uuid import uuid4
from tkstore import Repository, write_json, local
from tkoffline import RecordError
import bjtk


def fixture(folder, channels):
    """Two header variants filled only with constants, a ramp, and zeros."""
    size, start = {20: (14444, 8203), 25: (18459, 11058)}[channels]
    samples = 128
    label = ("SYNTHETIC_ONLY_" + str(channels)).encode("ascii")
    data = bytearray(288)
    cfg = bytearray(size)
    struct.pack_into("<III", cfg, 0, 3, 2016091203, 1)
    struct.pack_into("<II", cfg, size - 288, 1, 280)
    struct.pack_into("<8H", cfg, size - 280, 2001, 1, 1, 1, 0, 0, 0, 123)
    struct.pack_into("<I", cfg, size - 264, channels * samples)
    cfg[-260 : -260 + len(label)] = label
    struct.pack_into("<I", cfg, size - 4, channels)
    struct.pack_into("<II", data, 0, 3, 260)
    data[8 : 8 + len(label)] = label
    struct.pack_into("<I", data, 268, 1)
    data[272:288] = cfg[-280:-264]
    for ch in range(channels):
        offset = start + 232 * ch
        name = f"Signal{ch + 1:02d}".encode("ascii")
        cfg[offset : offset + len(name)] = name
        cfg[offset + 16] = 1
        cfg[offset + 76] = cfg[offset + 84] = ord("A")
        struct.pack_into("<f", cfg, offset + 40, 10.0)
    struct.pack_into("<fI", cfg, start + channels * 232 - 8, samples / 100, 10)
    for row in range(samples):
        for ch in range(channels):
            data.extend(struct.pack("<f", row + ch - 15.5))
    for ext, payload in ((".tk2", data), (".tkcfg", cfg)):
        with (folder / (label.decode() + ext)).open("xb") as f:
            f.write(payload)


def setup(parent):
    root = local(parent) / ("synthetic-" + uuid4().hex[:12])
    root.mkdir()
    dirs = {k: root / k for k in ("input", "output", "jobs")}
    for d in dirs.values():
        d.mkdir()
    write_json(root, "settings.json", {k: str(v) for k, v in dirs.items()})
    for channels in (20, 25):
        fixture(dirs["input"], channels)
    return root / "settings.json"


def rejected(fn):
    try:
        fn()
    except (RecordError, ValueError):
        return
    raise AssertionError("Unsafe or ambiguous input accepted")


def interval_precision():
    from tkview import interval, precise_ms
    from tkbridge import display_candidates

    signal = dict(name="Signal01", unit="A", number=1, value=2.125)
    pair = display_candidates(signal, ["Signal01 2.30/2.125A"])
    assert [i["within_display_rounding"] for i in pair] == [False, True]
    assert len(display_candidates(signal, ["Signal01 2.125A"])) == 1
    assert display_candidates(signal, ["Signal01 2.125V"]) == []
    assert display_candidates(signal, ["Signal01 2.125A", "Signal01 2.125A"]) == []
    for text, shown, resolution, precise in (
        ("10.000ms", 10, 0.001, 10),
        ("1.250s", 1250, 1, 1250),
        ("1.2s", 1200, 100, None),
        ("02m:13s", 133000, 1000, None),
        ("1h:00m:00s", 3600000, 1000, None),
        ("", None, None, None),
    ):
        value, step = interval(text)
        assert value == shown and step == resolution
        assert precise_ms(dict(ms=value, resolution_ms=step)) == precise


def main():
    interval_precision()
    p = argparse.ArgumentParser(description="Use an existing, private work directory outside the code tree.")
    p.add_argument("--work", required=True, type=Path)
    settings = setup(p.parse_args().work.absolute())
    files = bjtk.files(settings)
    assert len(files) == 2
    formats = ["csv", "txt", "mat", "xlsx", "comtrade"]
    for file, n in zip(files, (20, 25)):
        rec = bjtk.Replay(file, settings)
        raw = rec.repo.record(rec.id)
        assert len(raw.channels) == n and raw.samples == 128
        r = rec.cursors(1, 0.10, 0.30, 0.20)
        assert r["red"]["values"][0]["value"] == -5.5
        assert r["green_minus_red_ms"] == 200 and r["green_minus_yellow_ms"] == 100
        assert r["green_minus_red"][0]["value"] == 20
        assert raw.point(1.27, [n])["values"][0]["value"] == 127 + n - 1 - 15.5
        assert rec.points([0, 0.01], [1])["points"][0]["values"][0]["value"] == -15.5
        assert rec.window(0, 0.10, [1])["values"][-1][0] == -6.5
        assert rec.statistics([1])["rows"] == 128
        assert rec.crossings(1, 0.0)["count"] == 1
        assert rec.convert(1, [0], "pu", 10.0)["points"][0]["value"] == -1.55
        assert rec.segments([1], 100)["count"] == 13
        assert rec.event_windows(1, 0.0)["total_events"] == 1
        assert rec.step_response(1, 0, -15.5, 84.5)["upper_hit"] is not None
        image = rec.plot([1, 2], red=0.10, green=0.20)
        assert not image["native_export"] and not image["desktop_input"]
        assert Path(image["path"]).read_text(encoding="utf-8").count("</svg>") == 1
        rejected(lambda: rec.cursors(1, 0.005, 0.20))
        rejected(lambda: rec.cursors(0, 0, 0.10))
        rejected(lambda: raw.point(1.28, [1]))
        rejected(lambda: rec.repo.open("../" + file))
        for fmt in formats:
            out = rec.repo.export(rec.id, 0, 1.28, [1, n], fmt)
            assert out["source"] == "tk2_independent" and out["rows"] == 128
            for item in out.get("files", [out]):
                assert sha256(Path(item["path"]).read_bytes()).hexdigest() == item["sha256"]
    print(
        json.dumps(
            dict(
                layouts=[20, 25],
                rows=128,
                exports=10,
                rejected=8,
                interval_checks=6,
                display_checks=4,
                native=False,
            )
        )
    )


if __name__ == "__main__":
    main()
