"""Keep the vendor's window placement from being left at the edge after a replay."""

from pathlib import Path
import json
from tkstore import simple, local, digest
from tkoffline import _require
import tkvendor


def current():
    p = local(tkvendor.PROGRAM.parent / "ini") / "UserSetting.json"
    _require(simple(p) and p.stat().st_size < 1024 * 1024, "回放设置无法核实")
    return p


def note_projects(folder):
    """Remember whether this installation already has an analysis project list."""
    from tkstore import write_json
    import os

    base = tkvendor.PROGRAM.parent / "ConfigFile"
    existed = not simple(base, folder=True) or os.path.lexists(base / "ParamSetting.xml")
    write_json(folder, "project-layout.private", dict(existed=existed))


def finish_projects(folder, plan):
    """Archive only a new empty list created on opening the reactive analysis form."""
    import os
    from tkstore import read_json

    note = folder / "project-layout.private"
    if not note.exists() or read_json(note).get("existed") is not False:
        return "preexisting_or_not_monitored"
    base = tkvendor.PROGRAM.parent / "ConfigFile"
    path = base / "ParamSetting.xml"
    if not os.path.lexists(path):
        return "unchanged"
    if not simple(base, folder=True) or not simple(path):
        return "review_project_settings"
    blank = b'<?xml version="1.0" encoding="UTF-8"?>\n<Projects/>\n'
    if path.stat().st_size != len(blank) or path.read_bytes() != blank:
        return "review_project_settings"
    stat = path.stat()
    created = stat.st_ctime_ns // 1_000_000
    if created < plan["created_ms"] or abs(stat.st_mtime_ns // 1_000_000 - created) > 1000:
        return "review_project_settings"
    seen = False
    for item in folder.glob("event-*.json"):
        e = read_json(item)
        if (
            e["job_id"] == plan["job_id"]
            and e["operation"] == "storage_reactive"
            and e["snapshot"].get("dialog") == "GB/T36548-2024 无功功率调节能力分析"
            and abs(e["at_ms"] - created) <= 20000
        ):
            seen = True
    target = local(folder) / "generated-empty-project-list.private"
    if not seen or tkvendor.running() or os.path.lexists(target):
        return "review_project_settings"
    if (
        path.stat().st_mtime_ns != stat.st_mtime_ns
        or path.stat().st_ino != stat.st_ino
        or not simple(path)
        or path.read_bytes() != blank
    ):
        return "review_project_settings"
    try:
        path.rename(target)
    except OSError:
        return "review_project_settings"
    return "archived_new_empty_list"


def before(folder):
    note_projects(folder)
    p = current()
    path = folder / "prefs-before.private"
    with path.open("xb") as f:
        f.write(p.read_bytes())
    _require(digest(path) == digest(p), "启动前应用偏好发生变化")
    return digest(path)


def restore(folder, launch):
    original = folder / "prefs-before.private"
    if not launch.get("prefs_sha256"):
        return "not_applicable"
    _require(simple(original) and digest(original) == launch["prefs_sha256"], "本次窗口位置备份已变化")
    p = current()
    old = original.read_bytes()
    after = p.read_bytes()
    if old == after:
        return "unchanged"
    # Only repair the per-dialog preferences produced by the observed test actions.
    # Concurrent or unrelated preference changes must be preserved.
    a = json.loads(old.decode("utf-8-sig"))
    b = json.loads(after.decode("utf-8-sig"))
    if not isinstance(a, dict) or not isinstance(b, dict):
        return "review_changed_settings"
    delta = {k for k in set(a) | set(b) if a.get(k) != b.get(k)}
    from tkstore import read_json

    ops = {read_json(p).get("operation") for p in folder.glob("event-*.json")}
    known = {
        "CESSAnalyDlg": ({op for op in ops if op.startswith("storage18_")}, set()),
        "CPhotovoltaicAnaly2015Dlg": (
            {"pv_control"},
            {"irradiance", "selDiff", "selStep", "selVal", "tempetura"},
        ),
        "CESSAnaly2024Dlg": (
            {"storage_charge_time", "storage_charge_power", "storage_discharge_power"},
            {"valSel"},
        ),
        "CInertiaAnalyDlg": ({"inertia"}, {"selDiff"}),
        "SVGInjectHarmonicsAnalysisDlg": ({"svg_harmonics"}, {"tolerance"}),
        "CFrequencyDisturbance": ({"frequency_grid", "frequency_step"}, set()),
        "AnllyseDlg": (
            {
                "traditional_step",
                "time_constant",
                "pss",
                "load_rejection",
                "deexcitation",
                "voltage_build",
                "sync_analysis",
                "mock_sync",
            },
            {"idxSel", "steady"},
        ),
        "CDampingAnalyDLg": ({"damping"}, set()),
    }
    if not delta or not delta.issubset(known):
        return "review_changed_settings"
    for key in delta:
        allowed, fields = known[key]
        box = b.get(key)
        if not (ops & allowed and isinstance(box, dict)):
            return "review_changed_settings"
        pos = box.get("win")
        if not (
            isinstance(pos, dict)
            and set(pos) == {"h", "w", "x", "y"}
            and all(type(v) is int for v in pos.values())
        ):
            return "review_changed_settings"
        if key not in a:
            if set(box) - fields - {"win"}:
                return "review_changed_settings"
        elif not isinstance(a[key], dict) or {k: v for k, v in box.items() if k != "win"} != {
            k: v for k, v in a[key].items() if k != "win"
        }:
            return "review_changed_settings"
    if tkvendor.running():
        return "review_changed_settings"
    with (folder / "prefs-after.private").open("xb") as f:
        f.write(after)
    _require(p.read_bytes() == after and simple(p), "回放设置在核对期间发生变化")
    with p.open("r+b") as f:
        _require(f.read() == after, "回放设置发生变化")
        f.seek(0)
        f.write(old)
        f.truncate()
    _require(p.read_bytes() == old, "窗口位置复原未通过复核，已保留前后备份")
    return "restored_parked_storage_dialog" if delta == {"CESSAnaly2024Dlg"} else "restored_analysis_layouts"
