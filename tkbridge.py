"""Native launch, program events and independent export validation."""

from __future__ import annotations
import re, shutil, time
from pathlib import Path
import tkvendor
import tkops
from tkoffline import Recording, RecordError, _require
from tkstore import Repository, local, tag, write_json, read_json, identity, simple, digest
from tkverify import inspect_file

ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{12}$")
GRAPH_OPS = ("show_cursor", "move_cursor", "zoom", "select_channel")
KEYS = (
    "pin",
    "left",
    "right",
    "expand",
    "compress",
    "pan_left",
    "pan_right",
    "amplify",
    "reduce",
    "raise_curve",
    "lower_curve",
)
MENU_OPS = (
    "file_tab",
    "curve_tab",
    "analysis_tab",
    "auxiliary_tab",
    "help_tab",
    "full_wave",
    "partial_wave",
    "curve_reset",
    "curve_distribute",
    "graph_export",
    "data_export",
    "select_txt",
    "select_mat",
    "select_csv",
    "select_comtrade",
    "select_excel",
    "truecolor",
    "monochrome",
    "accept_color",
    "wizard_next",
    "wizard_back",
    "wizard_cursor",
    "wizard_window",
    "wizard_specified",
    "wizard_export",
    "save_as_shown",
    "acknowledge_save",
    "cancel_dialog",
    "close_wizard",
    "extrema",
    "time_extrema",
    "control_analysis",
    "new_energy_analysis",
    "manual_extract",
    "auto_extract",
    "graph_custom",
    "show_curve",
    "hide_curve",
    "select_primary",
    "select_secondary",
    "select_pu",
    "horizontal_pan",
    "collapse_overlap",
    "analysis_close",
    "storage_2024",
    "storage_charge_time",
    "enlarge_curve",
    "shrink_curve",
    "curve_up",
    "curve_down",
    "stretch_wave",
    "compress_wave",
    "pan_vertical",
)
NAMED_MENU = (
    "file_tab",
    "curve_tab",
    "analysis_tab",
    "auxiliary_tab",
    "help_tab",
    "full_wave",
    "partial_wave",
    "curve_reset",
    "curve_distribute",
    "graph_export",
    "data_export",
    "extrema",
    "time_extrema",
    "control_analysis",
    "new_energy_analysis",
    "manual_extract",
    "auto_extract",
    "graph_custom",
    "show_curve",
    "hide_curve",
    "select_primary",
    "select_secondary",
    "select_pu",
    "horizontal_pan",
    "collapse_overlap",
    "enlarge_curve",
    "shrink_curve",
    "curve_up",
    "curve_down",
    "stretch_wave",
    "compress_wave",
    "pan_vertical",
)
BASE_ACTIONS = GRAPH_OPS + KEYS + MENU_OPS
DRAGS = ("drag_horizontal", "drag_vertical")
EXTRA_MENU = (
    "pick_hidden",
    "accept_hidden",
)
EXTENSIONS = DRAGS + ("exit_pan",) + EXTRA_MENU
ACTIONS = BASE_ACTIONS + EXTENSIONS
ALLOWED_FILES = {
    ".bmp",
    ".txt",
    ".png",
    ".jpg",
    ".jpeg",
    ".mat",
    ".csv",
    ".xls",
    ".xlsx",
    ".cfg",
    ".dat",
    ".hdr",
    ".inf",
}


def extra_trace(entries, f):
    """Custom BMP is written after the color prompt. Extracted TK2 has its own confirmation."""
    norm = lambda x: str(x or "").casefold().replace("\\", "/")
    ext = f.suffix.lower()
    if ext not in (".bmp", ".tk2"):
        return None
    start = None
    for ix, e in enumerate(entries):
        op = e["operation"]
        if op in (
            "graph_custom",
            "graph_export",
            "data_export",
            "auto_extract",
            "manual_extract",
            "cancel_dialog",
        ):
            start = ix if op in ("graph_custom", "auto_extract", "manual_extract") else None
        if op != "save_as_shown" or start is None or ix <= start:
            continue
        if norm(entries[ix - 1]["snapshot"].get("save_as")) != norm(f.name):
            continue
        if norm(e.get("detail")) != norm(f):
            continue
        seq = entries[start : ix + 1]
        names = [k["operation"] for k in seq]
        if any(v["snapshot"].get("window") != seq[0]["snapshot"].get("window") for v in seq):
            continue
        cap = dict(start=start + 1, save=ix + 1, operations=names, reported_path=None, window=e["snapshot"])
        if (
            ext == ".bmp"
            and names[0] == "graph_custom"
            and "custom_select" in names
            and "custom_save" in names
        ):
            for follow in entries[ix + 1 : ix + 6]:
                op = follow["operation"]
                if op not in ("truecolor", "monochrome", "observe", "accept_color"):
                    break
                names.append(op)
                if op == "accept_color" and norm(
                    follow["snapshot"].get("file_confirmed_without_receipt")
                ) == norm(f):
                    return dict(cap, confirmed_after_color=follow["number"])
        if ext == ".tk2" and ("extract_save" in names or "auto_begin" in names):
            if norm(e["snapshot"].get("saved_path")) == norm(f):
                return dict(cap, reported_path=ix + 1)
    return None


def match_export(entries, f):
    """Require the named dialog, save request and receipt from one export.
    Readings are frozen at save time, even after more cursor moves or exports.
    """
    norm = lambda x: str(x or "").casefold().replace("\\", "/")
    suffix = f.suffix.lower()
    graph = suffix in (".bmp", ".jpg", ".jpeg", ".png")
    kind = "graph_export" if graph else "data_export"
    selects = {
        ".txt": "select_txt",
        ".mat": "select_mat",
        ".csv": "select_csv",
        ".xls": "select_excel",
        ".xlsx": "select_excel",
        ".dat": "select_comtrade",
        ".cfg": "select_comtrade",
    }
    start = None
    for i, event in enumerate(entries):
        action = event["operation"]
        if action in ("graph_export", "data_export", "graph_custom", "cancel_dialog", "close_wizard"):
            start = i if action == kind else None
        if start is None or action != "save_as_shown":
            continue
        j = start
        start = None
        if i <= j + 1 or norm(entries[i - 1]["snapshot"].get("save_as")) != norm(f.name):
            continue
        ops = [e["operation"] for e in entries[j:i]]
        if graph and "accept_color" not in ops:
            continue
        if not graph:
            picked = [(k, v) for k, v in enumerate(ops) if v in selects.values()]
            if not picked or picked[-1][1] != selects.get(suffix):
                continue
            if "wizard_export" not in ops[picked[-1][0] + 1 :]:
                continue
        during = entries[j : i + 1]
        if len({e["snapshot"].get("window") for e in during}) != 1:
            continue
        matched = None
        for item in entries[i:]:
            if item is not event and item["operation"] != "observe":
                break
            path = item["snapshot"].get("saved_path")
            if path and norm(path) == norm(f):
                matched = item["number"]
                break
        window = next(
            (s["snapshot"] for s in reversed(during) if s["snapshot"].get("elapsed_ms") is not None), {}
        )
        return dict(
            start=j + 1, save=i + 1, reported_path=matched, operations=ops + ["save_as_shown"], window=window
        )
    return extra_trace(entries, f)


def cursor_interval(capture, r):
    """Freeze the interval actually chosen at save, not the original request or last event."""
    if not capture:
        return None
    modes = [
        op for op in capture["operations"] if op in ("wizard_cursor", "wizard_specified", "wizard_window")
    ]
    if not modes or modes[-1] != "wizard_cursor":
        return None
    snap = capture["window"]
    red = snap.get("pins", {}).get("red", {}).get("elapsed_ms")
    green = snap.get("elapsed_ms")
    if (
        type(red) is not int
        or type(green) is not int
        or snap.get("pins", {}).get("yellow")
        or not 0 <= red < green < r.duration_ms
        or red % r.step_ms
        or green % r.step_ms
        or snap.get("red_green_display_ms") != green - red
    ):
        return None
    return dict(
        start_index0=red // r.step_ms,
        stop_index0=green // r.step_ms,
        rows=(green - red) // r.step_ms,
        first=r.point(red / 1000, [1])["time"],
        end_exclusive=r.point(green / 1000, [1])["time"],
        interval="[red,green)",
    )


def assess_data(report, interval, trace, r):
    if report["format"] not in ("XLSX", "TXT", "CSV"):
        return None
    issues = []
    if not trace:
        issues.append("没有与此文件匹配的完整保存步骤")
    n = report["rows"]
    if not n:
        issues.append("仅有表头，没有样点")
    if report.get("xml_issues"):
        issues.append("工作簿主题 XML 无法正常解析")
    expected = interval["rows"] if interval else r.samples
    first = report.get("reference_start_index0", report.get("unexported_prefix_rows"))
    origin = interval["start_index0"] if interval else 0
    if n != expected:
        issues.append(f"按对照区间预期 {expected} 行，实际 {n} 行")
    if first != origin:
        issues.append("没有从对照区间的起点开始")
    if n and report.get("exact_timestamps") is False:
        issues.append("时间列与原始采样时钟不一致")
    if report.get("discontinuities"):
        issues.append("时间列不连续")
    if n and report.get("verified_by_row", report.get("wrong_cells_same_index") == 0) is not True:
        issues.append("逐行数值不一致或对照起点无法确定")
    if n and (
        report.get("matching_index_offsets") == [-1]
        or report.get("wrong_cells_previous_index") == 0
        and report.get("wrong_cells_same_index", 0) > 0
    ):
        issues.append("实际数值与前一条样点吻合。未移动时间轴")
    all_ok = bool(trace and not issues and report.get("validated_same_index"))
    return dict(
        basis="saved_red_green" if interval else "full_record_comparison",
        requested_interval=interval,
        expected_rows=expected,
        actual_rows=n,
        rows_below_reference=expected - n,
        reference_start_index0=origin,
        all_checks_passed=all_ok,
        issues=issues,
        recommendation=(
            "可按导出精度使用" if all_ok else "精确计算请按 TK2 原样点取值。非全段导出时也要复核所选范围"
        ),
    )


def display_candidates(ch, lines):
    """Retain a slash-separated pair from a compressed view without inventing a single cursor value."""
    digits = r"([+-]?[0-9]+(?:\.[0-9]+)?)"
    rx = re.compile(
        re.escape(ch["name"]) + r"\s+" + digits + r"(?:\s*/\s*" + digits + r")?" + re.escape(ch["unit"])
    )
    matches = [m for line in lines if (m := rx.fullmatch(line))]
    if len(matches) != 1:
        return []
    out = []
    for literal in matches[0].groups():
        if literal is None:
            continue
        places = len(literal.partition(".")[2])
        error = float(literal) - ch["value"]
        out.append(
            dict(
                name=ch["name"],
                number=ch["number"],
                unit=ch["unit"],
                display=literal,
                display_minus_raw=round(error, 10),
                within_display_rounding=abs(error) <= 0.5 * 10 ** (-places) + 1e-10,
            )
        )
    return out


def analysis_summary(view):
    """Keep the form text and separate blank row labels from populated analysis cells."""
    from tkactions import ANALYSIS_WINDOWS, NOTICES

    name = view.get("dialog")
    f = view.get("fields", {})
    labels = f.get("labels", [])
    if name == "警告" and any(m.startswith(NOTICES) for m in labels):
        return dict(kind="tksoft_input_warning", title=name, reason=" / ".join(labels), rows=[])
    if view.get("quality_form"):
        return view["quality_form"]
    if name not in ANALYSIS_WINDOWS and not view.get("traditional_form"):
        return None
    items = view.get("tables", [])
    warnings = [m for m in labels if "无法" in m or "没有发现" in m or "请用" in m]
    out = dict(
        kind="tksoft_analysis_form",
        title=name,
        options=f.get("options", []),
        labels=labels,
        reason=" / ".join(warnings) or None,
        tables=items,
        rows=[],
    )
    for t in items:
        if t.get("columns") == ["分析项目", "单位", "分析结果"]:
            out.update(kind="tksoft_analysis_results", populated_columns="分析结果")
            out["rows"] += [
                dict(zip(t["columns"], r))
                for r in t.get("rows", [])
                if len(r) == 3 and r[2].strip() not in ("", "--", "---", "-")
            ]
    import tkforms

    tkforms.results(out)
    if view.get("traditional_form"):
        out.update(view["traditional_form"])
        out["kind"] = "tksoft_traditional"
        if any(
            re.search(r"(?i)-2147483648|\b(?:nan|inf)\b|#(?:IND|INF)", field)
            for t in items
            for row in t.get("rows", [])
            for field in row
        ):
            out.update(rows=[], invalid=True, reason="原厂表中存在无效数值，未作为分析结果")
    return out


def has_analysis(e):
    view = e["snapshot"]
    return bool(view.get("analysis") or view.get("storage") or analysis_summary(view))


class NativeJobs:
    def __init__(self, repo: Repository):
        self.repo = repo

    def start(self, ident, channel=None, red=None, green=None, yellow=None, goal="bmp", *, background=True):
        _require(background, "仅支持临时回放桌面")
        r = self.repo.record(ident)
        _require(goal in ("bmp", "txt", "mat", "csv", "xlsx", "observe"), "未知回放目标")
        _require(
            (red is None) == (green is None) and (yellow is None or red is not None),
            "红绿目标须同时指定，黄色为可选",
        )
        selected = [channel] if channel is not None else [c.number for c in r.channels if c.display_flag]
        if not selected:
            selected = [1]
        tkops.cols(r, selected)
        requested = None
        if red is not None:
            requested = tkops.cursors(r, red, green, selected, yellow)
            indices = [requested[k]["index0"] for k in ("red", "green", "yellow") if k in requested]
            _require(len(set(indices)) == len(indices), "显示多个游标须指定不同时刻")
        tkvendor.check_installation()
        _require(not tkvendor.running(), "检测到已打开的 TKSoft。保留当前窗口，未切换录波。")
        job = tag()
        folder = local(self.repo.jobs) / job
        folder.mkdir()
        replay = self.repo.copy_for_gui(ident, folder)
        plan = dict(
            schema=1,
            job_id=job,
            record_id=ident,
            path=str(replay.file),
            exe=str(tkvendor.PROGRAM),
            created_ms=time.time_ns() // 1_000_000,
            goal=goal,
            origin=r.origin.isoformat(" ", timespec="milliseconds"),
            step_ms=r.step_ms,
            duration_ms=r.duration_ms,
            sha256=r.sha256,
            cfg_sha256=r.config_sha256,
            channels=[c.info() for c in r.select(selected)],
            raw_targets=requested,
        )
        if requested is not None:
            from tkplan import native_plan

            try:
                plan["proposed_view"] = native_plan(r, red, green, yellow=yellow)
            except RecordError as ex:
                plan["calibration_notice"] = str(ex)
        write_json(folder, "job.json", plan)
        from tkprefs import before
        from tksystem import Guard

        prefs = before(folder)
        with Guard() as meter:
            receipt = tkvendor.launch(replay, background=True)
            meter.pid = receipt["pid"]
        receipt.update(prefs_sha256=prefs, startup_observation=meter.summary())
        write_json(folder, "launch.json", receipt)
        return dict(
            job_id=job,
            record_id=ident,
            launch=receipt,
            goal=goal,
            plan=str(folder / "job.json"),
            proposed_view=plan.get("proposed_view"),
            calibration_notice=plan.get("calibration_notice"),
        )

    def get(self, job):
        _require(isinstance(job, str) and ID.fullmatch(job), "无效的回放任务编号")
        folder = local(local(self.repo.jobs) / job)
        plan = read_json(folder / "job.json")
        launch = read_json(folder / "launch.json")
        _require(
            plan.get("job_id") == job
            and plan.get("schema") == 1
            and plan.get("path") == launch.get("file")
            and launch.get("sha256") == plan.get("sha256")
            and Path(plan.get("exe", "")) == tkvendor.PROGRAM,
            "回放标识不一致",
        )
        p = Path(plan["path"])
        _require(
            p.parent == folder
            and p.suffix.lower() == ".tk2"
            and simple(p)
            and simple(p.with_suffix(".tkcfg")),
            "回放副本或路径不符合预期",
        )
        from tkpq import FORMAT, QualityRecord

        if plan.get("format") == FORMAT:
            r = QualityRecord(p)
            _require(r.members == plan["members"], "电能质量文件组已变化")
            actual_id = r.id
        else:
            r = Recording(p)
            actual_id = identity(r)
        _require(
            actual_id == plan["record_id"]
            and r.sha256 == plan["sha256"]
            and r.config_sha256 == plan["cfg_sha256"],
            "回放副本或设置已变化，需另起任务",
        )
        return folder, plan, launch, r

    @staticmethod
    def events(folder, plan):
        paths = sorted(
            p for p in folder.glob("event-*.json") if re.fullmatch(r"event-[0-9]{6}\.json", p.name)
        )
        _require(len(paths) <= 3000, "回放步骤过多，请另建任务")
        for i, p in enumerate(paths, 1):
            event = read_json(p)
            _require(
                p.name == f"event-{i:06d}.json"
                and event.get("job_id") == plan["job_id"]
                and event.get("number") == i
                and event.get("record_id") == plan["record_id"],
                "观察记录不连续，停止发送动作",
            )
            # Preserve old on-disk evidence. Reinterpret only the explicit resolution field in memory.
            snap = event.get("snapshot", {})
            mark = snap.get("intervals", {}).get("R-G")
            if mark is not None:
                from tkview import precise_ms

                snap["red_green_display_ms"] = precise_ms(mark)
            yield event

    @staticmethod
    def files(folder):
        return sorted(
            [
                p
                for p in folder.iterdir()
                if simple(p)
                and (
                    p.suffix.lower() in ALLOWED_FILES
                    or (
                        p.suffix.lower() == ".tk2"
                        and not p.with_suffix(".tkcfg").exists()
                        and (
                            p.stem.endswith("_特性曲线")
                            or (p.stem.startswith("TKSoft-") and ID.fullmatch(p.stem[7:]))
                        )
                    )
                )
            ]
        )

    @staticmethod
    def compare(plan, r, view):
        comparison = {}
        if plan.get("raw_targets"):
            for color in ("red", "yellow", "green"):
                raw = plan["raw_targets"].get(color)
                if not raw:
                    continue
                req = raw["index0"] * r.step_ms
                readback = view if color == "green" else view.get("pins", {}).get(color, {})
                actual = readback.get("elapsed_ms")
                numbers = []
                pairs = []
                for ch in raw["values"]:
                    found = display_candidates(ch, readback.get("values", []))
                    if len(found) == 1:
                        numbers.append(found[0])
                    if len(found) == 2:
                        pairs.append(
                            dict(
                                number=ch["number"],
                                name=ch["name"],
                                unit=ch["unit"],
                                candidates=found,
                                matching_candidates=[
                                    i + 1 for i, v in enumerate(found) if v["within_display_rounding"]
                                ],
                                note="同控缩略视图显示两个值，不能仅凭斜线中的一项判定游标所取数值。",
                            )
                        )
                comparison[color] = dict(
                    requested_ms=req,
                    displayed_ms=actual,
                    display_minus_target_ms=actual - req if type(actual) is int else None,
                    exact_values=raw["values"],
                    screen_values=numbers,
                    paired_display_values=pairs,
                )
        return comparison

    def readback(self, job, observation=None, channels=None):
        """Read one historical UI observation, never manufacture a pin or an exact sample."""
        folder, plan, launch, r = self.get(job)
        _require(not plan.get("format"), "电能质量任务请从 tk_native_analysis 读取原厂表，不按普通采样点回算")
        events = list(self.events(folder, plan))
        _require(bool(events), "还未观察到回放窗口")
        k = len(events) if observation is None else observation
        _require(type(k) is int and 1 <= k <= len(events), "没有指定的回放观察")
        event = events[k - 1]
        view = event["snapshot"]
        pins = view.get("pins", {})
        _require(
            view.get("time") and type(view.get("elapsed_ms")) is int,
            "该观察没有状态栏时间，请用波形主界面的观察号",
        )
        selected = [
            c.number
            for c in tkops.cols(
                r, channels if channels is not None else [q["number"] for q in plan["channels"]]
            )
        ]
        colors = {}
        exact = {}
        for color in ("red", "yellow", "green"):
            s = view if color == "green" else pins.get(color)
            if not s:
                continue
            ms = s["elapsed_ms"]
            _require(type(ms) is int and 0 <= ms < r.duration_ms, "显示时间超出本条记录")
            date = tkops.seconds(r, s["time"])
            _require(not isinstance(date, str) and date * 1000 == ms, "窗口日期与相对毫秒不一致")
            i, rem = divmod(ms, r.step_ms)
            point = dict(
                clock=s["time"],
                elapsed_ms=ms,
                visible_text=s.get("values", []),
                on_grid=not rem,
                source="green_status" if color == "green" else "pin_event",
            )
            if not rem:
                exact[color] = r.point(ms / 1000, selected)
                point["raw"] = exact[color]
            else:
                point["neighboring_sample_ms"] = [j * r.step_ms for j in (i, i + 1) if j < r.samples]
            colors[color] = point
        compared = self.compare({"raw_targets": exact}, r, view)
        for color, q in compared.items():
            colors[color]["screen_values"] = q["screen_values"]
            colors[color]["paired_display_values"] = q["paired_display_values"]
            colors[color]["all_values_within_rounding"] = (
                all(z["within_display_rounding"] for z in q["screen_values"])
                if len(q["screen_values"]) == len(q["exact_values"])
                else None
            )
        clock_delta = None
        delta_match = None
        if "red" in colors:
            clock_delta = colors["green"]["elapsed_ms"] - colors["red"]["elapsed_ms"]
            ms = view.get("red_green_display_ms")
            if type(ms) in (int, float):
                delta_match = abs(clock_delta) == abs(ms)
        return dict(
            source="tksoft_saved_observation",
            job_id=job,
            record_id=plan["record_id"],
            observation=event["number"],
            observed_at_ms=event["at_ms"],
            operation=event["operation"],
            status_bar=view.get("cursors"),
            colors=colors,
            green_minus_red_clock_ms=clock_delta,
            displayed_delta_ms=view.get("red_green_display_ms"),
            displayed_interval_matches=delta_match,
            displayed_interval=view.get("intervals", {}).get("R-G")
            or view.get("displayed_intervals", {}).get("red_green"),
            record_sha256=r.sha256,
            notes="历史观察。固定值取自当时按回车的窗口，绿色取自本次状态栏。时钟与样点对齐不保证画面没有插值。隐藏游标后状态栏可能保留旧时间，请对照波形图。",
        )

    def history(self, ident, limit=10):
        _require(type(limit) is int and 1 <= limit <= 50, "最多列出 50 条回放")
        r = self.repo.record(ident)
        found = []
        for folder in sorted(local(self.repo.jobs).iterdir(), reverse=True):
            if not ID.fullmatch(folder.name) or not simple(folder, folder=True):
                continue
            if not simple(folder / "job.json") or not simple(folder / "launch.json"):
                continue
            plan = read_json(folder / "job.json")
            if (
                plan.get("record_id") != ident
                or plan.get("sha256") != r.sha256
                or plan.get("cfg_sha256") != r.config_sha256
            ):
                continue
            steps = list(self.events(folder, plan))
            found.append(
                dict(
                    job_id=folder.name,
                    created_ms=plan["created_ms"],
                    goal=plan["goal"],
                    observation_count=len(steps),
                    files=[q.name for q in self.files(folder)],
                    analyses=[e["number"] for e in steps if has_analysis(e)],
                )
            )
            if len(found) == limit:
                break
        return dict(
            record_id=ident,
            jobs=found,
            note="按同一对文件查找回放记录。此清单不校验输出，使用 tk_native_audit 核对文件内容。",
        )

    def analysis(self, job, observation=None):
        """Read the actual saved Qt analysis table, alongside a raw comparison."""
        folder, plan, launch, r = self.get(job)
        candidates = [e for e in self.events(folder, plan) if has_analysis(e)]
        available = [e["number"] for e in candidates]
        if observation is not None:
            candidates = [e for e in candidates if e["number"] == observation]
        _require(candidates, "没有对应的原厂表。请核对任务号，打开同控极值分析或储能充放电时间测试后观察窗口")
        event = candidates[-1]
        view = event["snapshot"]
        if view.get("storage"):
            storage = view["storage"]
            return dict(
                source="tksoft_desktop_table",
                job_id=job,
                record_id=plan["record_id"],
                available_observations=available,
                observation=event["number"],
                time=event["at_ms"],
                table=storage,
                has_rows=bool(storage["rows"]),
                comparison=None,
                note="保留同控实测输入和显示行。读到空表只说明界面可访问，不代表已测出响应时间。",
            )
        if not view.get("analysis"):
            table = analysis_summary(view)
            return dict(
                source="tksoft_desktop_table",
                job_id=job,
                record_id=plan["record_id"],
                available_observations=available,
                observation=event["number"],
                time=event["at_ms"],
                table=table,
                has_rows=bool(table["rows"]),
                comparison=None,
                note="保留原厂窗口原文与表格，rows 只列已识别的结果。未核实通道、试验条件和区间前，不可作为结论。",
            )
        table = view["analysis"]
        if table.get("kind") == "tksoft_period_extrema":
            return dict(
                source="tksoft_desktop_table",
                job_id=job,
                record_id=plan["record_id"],
                available_observations=available,
                observation=event["number"],
                time=event["at_ms"],
                table=table,
                has_rows=bool(table.get("rows")),
                comparison=None,
                note="保留原厂按小时或天显示的表。时段边界和平均值可能不同于原始样点统计。",
            )
        _require(
            table.get("kind") == "tksoft_extrema" and 0 < len(table["rows"]) <= len(r.channels),
            "缺少可识别的原厂表",
        )
        result = dict(
            source="tksoft_desktop_table",
            job_id=job,
            record_id=plan["record_id"],
            available_observations=available,
            observation=event["number"],
            time=event["at_ms"],
            table=table,
            cursors=view.get("cursors"),
            comparison=None,
            note="原厂表按显示文本保留。仅对齐双游标、一次值和对应单位时附加原始样点左闭右开比较。",
        )
        red = view.get("pins", {}).get("red", {}).get("elapsed_ms")
        green = view.get("elapsed_ms")
        if (
            type(red) is not int
            or type(green) is not int
            or not (0 <= red < green < r.duration_ms)
            or red % r.step_ms
            or green % r.step_ms
            or view.get("pins", {}).get("yellow")
            or view.get("red_green_display_ms") != green - red
            or table.get("tabs") != ["红-绿"]
        ):
            return result
        names = [row.get("通道名") for row in table["rows"]]
        if len(names) != len(set(names)) or not all(names):
            return result
        try:
            stats = tkops.statistics(r, red / 1000, green / 1000, names)
        except (RecordError, ValueError):
            return result
        pairs = {
            "最大值": "max",
            "最小值": "min",
            "平均值": "mean",
            "峰谷差": "peak_to_peak",
            "初值": "first",
            "末值": "last",
            "始末差": "delta",
        }
        compared = []
        for row, ch in zip(table["rows"], stats["channels"]):
            if (
                row.get("工程量类型") != "一次值"
                or row.get("单位") != ch["unit"]
                or row.get("通道名") != ch["name"]
            ):
                return result
            for column, field in [*pairs.items(), ("始末变化率", None)]:
                text = row.get(column, "")
                if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", text):
                    continue
                raw = ch[field] if field else ch["delta"] * 1000 / (green - red)
                error = float(text) - raw
                places = len(text.partition(".")[2])
                compared.append(
                    dict(
                        channel=ch["name"],
                        column=column,
                        native=text,
                        raw=raw,
                        within_rounding=abs(error) <= 0.5 * 10 ** (-places) + 1e-9,
                    )
                )
        if compared:
            result.update(
                comparison=dict(
                    source="tk2_independent",
                    interval="[red,green)",
                    start_ms=red,
                    stop_ms=green,
                    rows=stats["rows"],
                    fields=compared,
                    all_compared_match=all(c["within_rounding"] for c in compared),
                    complete=len(compared) == len(names) * 8,
                )
            )
        return result

    def status(self, job):
        folder, plan, launch, r = self.get(job)
        events = list(self.events(folder, plan))
        last = events[-1] if events else None
        view = last["snapshot"] if last else {}
        comparison = self.compare(plan, r, view)
        running = launch["pid"] in tkvendor.running()
        released = None
        if not running and launch.get("desktop_name"):
            from tkdesktop import released as gone

            released = gone(launch["desktop_name"])
        return dict(
            job_id=job,
            goal=plan["goal"],
            pid=launch["pid"],
            running=running,
            desktop_released=released,
            window_confirmed=bool(events),
            observation_count=len(events),
            last_event=last,
            analysis_observations=[e["number"] for e in events if has_analysis(e)],
            target_check=comparison,
            available_files=[p.name for p in self.files(folder)],
            transport=launch.get("mode"),
            warning="上次观察的窗口值可能包含像素插值。采样值请使用 exact_values。保存回执和文件核验另查 tk_native_collect。",
        )

    def collect(self, job, filename, *, publish=True):
        folder, plan, launch, r = self.get(job)
        _require(not plan.get("format"), "电能质量任务只返回原厂表格")
        candidates = [f for f in self.files(folder) if f.name == filename]
        _require(len(candidates) == 1, "请先调用 tk_native_status 选择生成的文件")
        f = candidates[0]
        _require(f.stat().st_mtime_ns // 1_000_000 >= plan["created_ms"] - 1000, "文件早于回放任务")
        entries = list(self.events(folder, plan))
        ops = [s["operation"] for s in entries]
        bmp = f.suffix.lower() == ".bmp"
        capture = match_export(entries, f)
        chosen_range = cursor_interval(capture, r)
        report = inspect_file(f, r, chosen_range)
        trail = bool(capture)
        saved = bool(trail and capture["reported_path"])
        evidence = report.get("verified_by_row", report.get("validated_same_index", False))
        verified = bool(
            trail
            and (
                (saved or capture.get("confirmed_after_color"))
                if bmp
                else saved
                if report["format"] == "TK2_FEATURE"
                else evidence and not report.get("xml_issues")
            )
        )
        snap = capture["window"] if trail else {}
        comparison = self.compare(plan, r, snap)
        interval = snap.get("red_green_display_ms")
        check = dict(
            red_green_display_ms=interval,
            color_lines=report.get("has_red_green"),
            readback_at_save=bool(snap),
        )
        if "red" in comparison and "green" in comparison:
            target = abs(comparison["green"]["requested_ms"] - comparison["red"]["requested_ms"])
            check.update(
                target_interval_ms=target,
                clocks_match=all(v["display_minus_target_ms"] == 0 for v in comparison.values()),
                interval_match=interval == target if interval is not None else None,
                displayed_interval=snap.get("intervals", {}).get("R-G")
                or snap.get("displayed_intervals", {}).get("red_green"),
                paired_display_values={
                    c: v["paired_display_values"] for c, v in comparison.items() if v["paired_display_values"]
                },
                displayed_values_match_raw_rounding=(
                    all(
                        item["within_display_rounding"]
                        for v in comparison.values()
                        for item in v["screen_values"]
                    )
                    if all(len(v["screen_values"]) == len(v["exact_values"]) for v in comparison.values())
                    else None
                ),
            )
        if bmp:
            check["channel_selection_seen"] = bool(capture and "select_channel" in ops[: capture["start"]])
            check["visual_content_review_required"] = True
        result = dict(
            source="tksoft_native" if verified else "file_in_job_unconfirmed",
            job_id=job,
            record_id=plan["record_id"],
            record_sha256=r.sha256,
            window_file=str(r.file),
            filename=filename,
            verified_native_export=verified,
            origin_confirmed=bool(trail and (saved or verified or snap.get("output_table_path") == str(f))),
            time_and_values_aligned=report.get("validated_same_index"),
            data_check=assess_data(report, chosen_range, trail, r),
            action_trace=trail,
            saved_path_readback=saved,
            observed_actions=ops,
            verification=report,
            targets=comparison,
            target_check_at_save=check,
            capture=capture,
            last_window_readback=entries[-1] if entries else None,
            precision_note=(
                "图形需目视核对通道、游标标记和图下附表。显示值可能有插值。"
                if bmp
                else "保存步骤与时间、覆盖、数值分别核对。请查看 data_check，禁止按导出完成提示推断可用。"
            ),
        )
        if not publish:
            result.update(published=False, job_file=str(f))
            return result
        target = local(self.repo.output) / ("native-" + tag())
        target.mkdir()
        dest = target / f.name
        with f.open("rb") as s, dest.open("xb") as d:
            shutil.copyfileobj(s, d)
        _require(digest(dest) == report["sha256"] == digest(f), "收集过程中输出发生变化，不计成功")
        result.update(published=True, path=str(dest), receipt_path=str(target / "verification.json"))
        write_json(target, "verification.json", result)
        return result
