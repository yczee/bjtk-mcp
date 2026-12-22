"""Programmatic replay on the installed application. One controlled job at a time."""

from __future__ import annotations
import threading, time, math, os, sys
from contextlib import contextmanager
from pathlib import Path
from tkoffline import RecordError, _require
from tkstore import write_json, simple, local, digest
from tkbridge import NativeJobs
from tkactions import commands, WIZARDS, SELECTIONS, NAMES, ANALYSIS_MENUS, SIMPLE_CLOSE
import tkvendor
from tkops import seconds

_GATE = threading.Lock()


@contextmanager
def exclusive(repo):
    _require(os.name == "nt", "代码控制原厂回放需要 Windows")
    import msvcrt

    _require(_GATE.acquire(False), "另一条回放操作仍在进行中")
    try:
        path = local(repo.jobs) / "replay.lock"
        _require(not path.exists() or simple(path), "回放锁路径不合格")
        with path.open("a+b") as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RecordError("另一客户端正在操作回放") from exc
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        _GATE.release()


from tkdock import audit_focus, session_focus


class Controller:
    """Bind only to a job started in code mode. Never attach to an ordinary open window."""

    def __init__(self, repo, job):
        from tksystem import identity_of

        self.repo = repo
        self.jobs = NativeJobs(repo)
        self.folder, self.plan, self.launch, self.record = self.jobs.get(job)
        _require(
            self.launch.get("mode") == "background"
            and self.launch.get("started")
            and self.launch.get("exe") == str(tkvendor.PROGRAM),
            "只支持本程序建立的代码回放任务",
        )
        self.job = job
        self.pid = self.launch["pid"]
        self.started = self.launch["started"]
        _require(
            type(self.pid) is int and self.pid > 0 and identity_of(self.pid) == self.started,
            "回放应用已关闭或变化",
        )
        self.events = list(self.jobs.events(self.folder, self.plan))
        self.closed = False

    @property
    def previous(self):
        return self.events[-1]["snapshot"] if self.events else {}

    def __enter__(self):
        from tkdesktop import OfflineWindow as Dock
        from tknative import Native

        self.dock = Dock(self.pid, self.started)
        self.dock.__enter__()
        try:
            self.d = Native(self.folder, self.plan, self.launch, self.record)
            self._ready()
            return self
        except BaseException:
            self.dock.__exit__(*sys.exc_info())
            raise

    def __exit__(self, *args):
        self.dock.__exit__(*args)

    def _ready(self):
        d = self.d
        from tkdesktop import verify

        verify(d.main["hwnd"])
        _require(not self.closed and d.main["visible"] and not d.main["minimized"], "回放不可见或已最小化")
        _require(self.dock.thread.is_alive() and not self.dock.errors, "回放窗口布局监测中断")
        if self.events:
            _require(self.previous["window"] == d.main["hwnd"], "回放主窗口与上次观察不符")

    def _record(self, op, params, snap, focus, detail=None):
        n = len(self.events) + 1
        _require(n <= 3000, "本次回放观察过多")
        event = dict(
            number=n,
            job_id=self.job,
            record_id=self.plan["record_id"],
            at_ms=time.time_ns() // 1000000,
            operation=op,
            parameters=params,
            snapshot=snap,
            interaction=focus,
            detail=detail,
        )
        write_json(self.folder, f"event-{n:06d}.json", event)
        self.events.append(event)
        return event

    def _refresh(self, op, prior):
        from tkview import observe

        for attempt in range(6):
            if attempt:
                time.sleep(0.16)
            self.d.refresh()
            self._ready()
            if not self.d.main["enabled"] and not any(w["enabled"] for w in self.d.other):
                continue
            try:
                view = observe(self.d, op, prior)
                if "save_notice" in view and attempt < 5:
                    continue
                if (
                    op in ("storage_2024", "storage_2018", "pv_2015")
                    and len(view.get("menus", [])) < 2
                    and attempt < 4
                ):
                    continue
                if (
                    op in ("accept_color", "wizard_export")
                    and not view.get("save_as")
                    and not view["enabled"]
                    and not view.get("dialog")
                ):
                    continue
                return view
            except RecordError:
                if attempt == 5:
                    raise
        raise RecordError("回放窗口尚未稳定，请重新读取本次任务")

    def step(self, op, **params):
        from tksystem import Guard
        from tkview import observe
        from tksave import wait_output

        _require(op in commands(), "动作未开放")
        import tkpq

        if isinstance(self.record, tkpq.QualityRecord):
            _require(op in tkpq.ALLOWED, "此操作没有在电能质量文件组中核验")
        params = {k: v for k, v in params.items() if v is not None}
        _require(
            set(params) <= {"x", "to", "channel", "option"}
            and all(type(v) in (int, str) and len(str(v)) <= 96 for v in params.values()),
            "无效参数",
        )
        self._ready()
        prior = self.previous
        if op not in (
            "observe",
            "cancel_dialog",
            "menu_cancel",
            "analysis_close",
            "cancel_save",
            "close_wizard",
        ):
            _require(
                prior and prior["dialogs"] == [w["title"] for w in self.d.other],
                "回放弹窗与上次记录不符，请先观察",
            )
        with Guard() as meter:
            meter.pid = self.pid
            result = self.d.execute(op, params, prior)
            if op == "save_as_shown":
                path = Path(result)
                if "自定义保存图片" not in prior.get("dialogs", []):
                    wait_output(path, self.d)
            if op == "accept_color" and "自定义保存图片" in prior.get("dialogs", []):
                save = next((e for e in reversed(self.events) if e["operation"] == "save_as_shown"), None)
                _require(save and Path(save["detail"]).parent == self.folder, "未能确认自定义输出路径")
                wait_output(Path(save["detail"]), self.d)
            if op != "observe":
                time.sleep(
                    1.1
                    if op in tkpq.COMMANDS or op == "storage18_extract"
                    else 0.75
                    if op in ("wizard_export", "accept_color", "custom_save", "extract_save", "auto_begin")
                    else 0.34
                    if op in ("graph_export", "data_export", "save_as_shown", "extrema", "time_extrema")
                    or op in ANALYSIS_MENUS
                    else 0.16
                )
                snap = self._refresh(op, prior)
            else:
                snap = self._refresh(op, prior)
            if op in tkpq.COMMANDS:
                tkpq.check(op, snap, self.record)
            if snap.get("traditional_form"):
                from tkbridge import analysis_summary

                assessed = analysis_summary(snap)
                if assessed.get("invalid"):
                    snap["unavailable"] = assessed["reason"]
            if isinstance(result, dict) and result.get("unavailable"):
                snap["unavailable"] = result["unavailable"]
            if op in (
                "fundamental_frequency",
                "fundamental_rms",
                "harmonic_value",
                "instant_value",
                "total_rms",
                "true_rms",
                "pwm_wave",
            ) and NAMES[op] not in snap.get("checked", []):
                snap["unavailable"] = "未切换到指定的幅值类型 " + NAMES[op]
            if isinstance(result, dict) and "slot" in result:
                opts = snap.get("fields", {}).get("options", [])
                if result["slot"] >= len(opts) or opts[result["slot"]]["value"] != result["selected"]:
                    snap["unavailable"] = "参数选择未稳定，不能确认"
            if op in SELECTIONS and snap["dialog"] == "选择导出文件类型":
                snap["unavailable"] = "本次回放选择该格式后仍在类型页，未能导出。"
            if op in (
                "truecolor",
                "monochrome",
                "wizard_cursor",
                "wizard_window",
                "wizard_specified",
                "time_by_hour",
                "time_by_day",
            ):
                expected = {
                    "truecolor": "真彩色",
                    "monochrome": "黑白色",
                    "wizard_cursor": "游标时间",
                    "wizard_window": "窗口时间",
                    "wizard_specified": "指定时间",
                    "time_by_hour": "小时",
                    "time_by_day": "天",
                }[op]
                if expected not in snap.get("fields", {}).get("checked", []):
                    snap["unavailable"] = "未读回指定选项 " + expected
            if op in (
                "custom_relative",
                "custom_original",
                "storage_per_unit",
                "storage_actual",
                "range_cursors",
            ):
                expected = {
                    "custom_relative": "0.0s",
                    "custom_original": "原始时间",
                    "storage_per_unit": "标幺值",
                    "storage_actual": "有名值",
                    "range_cursors": "采用游标尺位置("
                    + {"RY": "红黄", "YG": "黄绿"}.get(params.get("option"), "红绿")
                    + ")",
                }[op]
                if expected not in snap.get("fields", {}).get("checked", []):
                    snap["unavailable"] = "未读回指定选项 " + expected
            if op in ANALYSIS_MENUS or op in NAMES:
                labels = snap.get("fields", {}).get("labels", [])
                messages = [k for k in labels if "无法进行" in k or "没有发现" in k]
                if messages:
                    snap["unavailable"] = " / ".join(messages)
                if op in ANALYSIS_MENUS and snap.get("menus") and snap["menus"] == prior.get("menus"):
                    snap["unavailable"] = "操作后仍在原菜单，未读到结果窗口"
                if op in (
                    "hydro_analysis",
                    "adaptive_filter",
                    "low_frequency",
                    "harmonic_time",
                    "harmonic_interval",
                    "harmonic_all",
                    "switch_basic",
                    "switch_speed",
                ) and not snap.get("dialogs"):
                    snap["unavailable"] = "未观察到对应分析窗口"
            if op.endswith("_tab") and snap["tab"] != NAMES[op]:
                snap["unavailable"] = "未确认选中的标签"
            if op == "accept_color" and "自定义保存图片" in prior.get("dialogs", []):
                snap["file_confirmed_without_receipt"] = save["detail"]
        return self._record(op, params, snap, audit_focus(meter, self.dock), result)

    def do(self, op, **params):
        out = self.step(op, **params)["snapshot"]
        _require("unavailable" not in out, out.get("unavailable", "操作未确认"))
        return out

    def close(self):
        from tksystem import Guard, openprocess, closehandle, identity_of, wait_child, child_code, D, ct
        from tkprefs import restore, finish_projects

        _require(not self.d.other and self.d.main["enabled"], "存在未关闭的对话框，保留任务")
        # A Qt window can vanish before the process finishes flushing settings.
        # Hold the exact process handle across WM_CLOSE. Never terminate the process.
        child = openprocess(0x101000, False, self.pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        _require(child, "无法观察回放进程退出")
        try:
            _require(identity_of(self.pid) == self.started, "回放应用已变化")
            self.d._ensure(self.d.main)
            with Guard() as meter:
                meter.pid = self.pid
                self.d._send(self.d.main, 0x10, 0, 0)
                status = wait_child(child, 15000)
                _require(status == 0, "尚未确认同控退出，请核对本次回放弹窗")
            code = D()
            _require(child_code(child, ct.byref(code)), "无法核实应用退出状态")
        finally:
            closehandle(child)
        self.closed = True
        closed = dict(
            job_id=self.job,
            closed=True,
            exit_code=code.value,
            project_list=finish_projects(self.folder, self.plan),
            settings=restore(self.folder, self.launch),
            inspected=dict(
                tk2_unchanged=digest(self.record.file) == self.record.sha256,
                tkcfg_unchanged=digest(self.record.file.with_suffix(".tkcfg")) == self.record.config_sha256,
            ),
            interaction=audit_focus(meter, self.dock),
            steps=len(self.events),
        )
        if hasattr(self.record, "members"):
            closed["inspected"]["group_unchanged"] = all(
                simple(self.folder / name) and digest(self.folder / name) == h
                for name, h in self.record.members.items()
            )
        write_json(self.folder, "closed.json", closed)
        return closed

    def tab(self, op):
        if self.previous.get("tab") != NAMES[op]:
            self.do(op)

    def reveal(self, channel):
        (target,) = self.record.select([channel])
        self.tab("curve_tab")
        if target.name not in [c["name"] for c in self.previous["channels"]]:
            self.do("show_curve")
            self.do("pick_hidden", channel=target.number)
            self.do("accept_hidden")
        channels = self.previous["channels"]
        matches = [c for c in channels if c["name"] == target.name]
        _require(len(matches) == 1, "目标通道未正常显示")
        y = matches[0]["y"]
        if not 130 < y < self.d.main["client"][3] * 0.96 or sum(abs(c["y"] - y) < 30 for c in channels) > 1:
            self.do("curve_distribute")
        self.do("select_channel", channel=target.number)

    def position(self, red, green, yellow=None):
        import tkgrid, tkplan

        _require(
            self.d.main["client"][2] == 2560 and self.d.main["client"][3] >= 680,
            "当前窗口物理宽度与定位标定不符，未继续盲选",
        )
        self.tab("curve_tab")
        attempt = []
        for aligned in (True, False):
            if aligned:
                target = tkgrid.plan(self.record, red, green, yellow=yellow)
                if not target:
                    continue
                ratio = 1
            else:
                target = tkplan.native_plan(self.record, red, green, yellow=yellow)
                ratio = target["physical_width"] / target["expected_view"][0]
            if self.previous.get("cursor_shown"):
                self.do("show_cursor", x=1331)
            self.do("full_wave")
            ok = True
            for i, spec in enumerate(target["steps"]):
                operation = spec["operation"]
                opts = {
                    key: math.floor(spec[src] * ratio)
                    for key, src in [("x", "x"), ("to", "to" if aligned else "to_x")]
                    if src in spec
                }
                if "option" in spec:
                    opts["option"] = spec["option"]
                if operation == "pin" and self.previous["elapsed_ms"] != spec["target_ms"]:
                    ok = False
                    break
                view = self.do(operation, **opts)
                if operation in ("show_cursor", "move_cursor", "right", "left"):
                    future = target["steps"][i + 1 : i + 2]
                    if future and future[0]["operation"] in ("right", "left"):
                        continue
                    if view["elapsed_ms"] != spec["target_ms"]:
                        ok = False
                        break
            attempt.append(dict(model=target["model"], span_ms=target.get("span_ms"), clocks_match=ok))
            if ok:
                break
        self.calibration = attempt
        _require(ok, "同控实际时刻与目标不同，未继续导出")
        from tkview import visible_gap

        _require(visible_gap(view), "红绿游标没有形成有效区间")
        if yellow is not None:
            _require(
                view["pins"].get("yellow")
                and all(abs(view["intervals"].get(k, {}).get("ms") or 0) > 0 for k in ("R-Y", "Y-G")),
                "未读到黄色游标间隔",
            )
        return view

    def save(self, expected):
        previous = self.previous
        if not previous.get("save_as"):
            previous = self.do("observe")
        _require(previous.get("save_as"), previous.get("save_notice", "没有预期另存为窗口"))
        _require(Path(previous["save_as"]).suffix.lower() == expected, "当前导出类型与请求不同")
        if (self.folder / previous["save_as"]).exists():
            previous = self.do("fresh_name")
        name = previous["save_as"]
        self.do("save_as_shown")
        return name

    def graph(self, color):
        _require(color in ("truecolor", "monochrome"), "颜色不支持")
        self.tab("file_tab")
        self.do("graph_export")
        self.do(color)
        self.do("accept_color")
        name = self.save(".bmp")
        if self.previous.get("dialog") != "提示":
            self.do("observe")
        _require(self.previous.get("saved_path") == str(self.folder / name), "同控返回的保存路径与预期不一致")
        self.do("acknowledge_save")
        return name

    def custom(self, channel, color):
        self.tab("file_tab")
        self.do("graph_custom")
        self.do("custom_select", channel=channel, option="1")
        self.do("custom_apply")
        self.do("custom_save")
        name = self.save(".bmp")
        self.do(color)
        self.do("accept_color")
        self.do("cancel_dialog")
        return name

    def data(self, fmt, interval):
        self.tab("file_tab")
        pick = {"txt": "select_txt", "csv": "select_csv", "xlsx": "select_excel"}[fmt]
        self.do("data_export")
        self.do(pick)
        self.do("wizard_next")
        if interval == "cursors":
            _require(
                self.previous.get("pins", {}).get("red") and not self.previous["pins"].get("yellow"),
                "游标时间导出要求一对红绿游标",
            )
            self.do("wizard_cursor")
        elif interval == "window":
            self.do("wizard_window")
        else:
            _require(
                "指定时间" in self.previous.get("fields", {}).get("checked", []), "向导未默认选中指定时间"
            )
        self.do("wizard_next")
        self.do("wizard_next")
        self.do("wizard_export")
        name = self.save(SELECTIONS[pick])
        self.do("close_wizard")
        return name

    def cleanup(self):
        """Cancel only known test forms. Never accept an unexpected prompt."""
        for _ in range(6):
            self.d.refresh()
            if not self.d.other:
                return self.close()
            active = [w for w in self.d.other if w["enabled"]]
            if not active:
                time.sleep(0.2)
                continue
            if any(w["klass"].startswith("Qt5QWindowPopup") for w in active):
                self.step("menu_cancel")
                continue
            if len(active) != 1:
                break
            w = active[0]
            name = w["title"]
            if w["klass"] == "#32770":
                self.step("cancel_save")
            elif name in SIMPLE_CLOSE or name in ("警告", "保存配置") or self.d.known_analysis(name):
                self.step("cancel_dialog")
            elif name == "提示" and self.previous.get("saved_path"):
                self.step(
                    "feature_ok"
                    if self.previous["saved_path"].lower().endswith(".tk2")
                    else "acknowledge_save"
                )
            else:
                break
        return dict(
            job_id=self.job, closed=False, reason="遇到未知对话框，保留任务，请用 tk_native_observe 核对"
        )

    def report(self):
        return session_focus(self.launch, self.events)

    def data_result(self, name):
        return self.jobs.collect(self.job, name)

    def task(self, outputs, channel, red, green, yellow, interval, reactive=None):
        self.do("observe")
        self.reveal(channel)
        if red is not None:
            self.position(red, green, yellow)
        result = dict(
            job_id=self.job,
            record_id=self.plan["record_id"],
            source="installed_tksoft",
            ready=True,
            steps=0,
            files=[],
            analyses=[],
            cursor_readback=None,
        )
        if red is not None:
            result["cursor_readback"] = self.jobs.readback(self.job)
        if reactive is not None:
            self.tab("analysis_tab")
            self.do("new_energy_analysis")
            self.do("storage_2018")
            self.do("storage18_reactive")
            self.do("storage_measured", channel=channel)
            self.do("storage_reactive_measured", channel=reactive)
            self.do("storage18_extract")
            info = self.jobs.analysis(self.job, len(self.events))
            result.update(reactive_extraction=info, values_present=info["has_rows"])
            self.do("analysis_close")
        for what in outputs:
            if what == "observe":
                continue
            if what == "traditional_step":
                self.tab("analysis_tab")
                self.do("control_analysis")
                view = self.do(what)
                form = view.get("traditional_form", {})
                _require(
                    form.get("kind") == "阶跃响应"
                    and form.get("channel") == self.record.select([channel])[0].name,
                    "阶跃分析通道不符",
                )
                info = self.jobs.analysis(self.job, len(self.events))
                _require(info["has_rows"] and not info["table"].get("invalid"), "未取得有效阶跃分析值")
                rows = info["table"]["rows"]
                duration = next(
                    (
                        row["分析结果"]
                        for row in rows
                        if row["分析项目"] == "总分析时间" and row["单位"] == "s"
                    ),
                    None,
                )
                span = view["elapsed_ms"] - view["pins"]["red"]["elapsed_ms"]
                _require(duration and abs(float(duration) * 1000 - span) < 0.1, "分析时长与游标区间不一致")
                info["checked_interval_ms"] = span
                result["analyses"].append(info)
                self.do("analysis_close")
                continue
            if what in ("extrema", "time_extrema"):
                self.tab("analysis_tab")
                view = self.do(what)
                _require(view.get("analysis"), "本次录波没有可读取的分析表")
                result["analyses"].append(self.jobs.analysis(self.job))
                self.do("analysis_close")
                continue
            if what in ("bmp", "bmp_bw"):
                name = self.graph("truecolor" if what == "bmp" else "monochrome")
            elif what in ("custom", "custom_bw"):
                name = self.custom(channel, "truecolor" if what == "custom" else "monochrome")
            else:
                name = self.data(what, interval)
            checked = self.data_result(name)
            info = {
                k: checked.get(k)
                for k in (
                    "path",
                    "filename",
                    "receipt_path",
                    "verified_native_export",
                    "origin_confirmed",
                    "source",
                    "data_check",
                    "target_check_at_save",
                    "saved_path_readback",
                    "time_and_values_aligned",
                    "verification",
                )
            }
            info["requested"] = what
            result["files"].append(info)
        if result["files"]:
            failed = []
            for f in result["files"]:
                issues = list((f.get("data_check") or {}).get("issues", []))
                if not f.get("verified_native_export"):
                    issues.append("原厂文件结构或来源未通过核验")
                if f.get("data_check") and not f["data_check"].get("all_checks_passed") and not issues:
                    issues.append("文件与原始序列未完全对齐")
                if (f.get("target_check_at_save") or {}).get("clocks_match") is False:
                    issues.append("保存时游标时刻未通过核对")
                if issues:
                    failed.append(dict(output=f["requested"], issues=issues))
            result.update(file_checks_passed=not failed, file_warnings=failed)
        result.update(
            steps=len(self.events), interaction=self.report(), calibration=getattr(self, "calibration", [])
        )
        return result


OUTPUTS = (
    "bmp",
    "bmp_bw",
    "custom",
    "custom_bw",
    "txt",
    "csv",
    "xlsx",
    "extrema",
    "time_extrema",
    "traditional_step",
    "observe",
)


def _goal(outputs):
    return next((k for k in outputs if k in ("bmp", "txt", "csv", "xlsx")), "observe")


def _begin(repo, ident, channel, red, green, yellow, goal):
    jobs = NativeJobs(repo)
    opened = jobs.start(ident, channel, red, green, yellow, goal, background=True)
    opened["startup_observation"] = opened["launch"]["startup_observation"]
    return opened


def _on_desktop(repo, job, func, *args, **kwargs):
    _require(os.name == "nt", "原厂回放需要 Windows")
    from tkdesktop import invoke

    name = None
    if job is not None:
        launch = NativeJobs(repo).get(job)[2]
        name = launch.get("desktop_name")
        _require(name and launch.get("mode") == "background", "此任务未使用本版临时回放桌面")
    return invoke(name, func, repo, *args, **kwargs)


def begin(repo, ident, channel=None, red=None, green=None, yellow=None):
    return _on_desktop(repo, None, _open_here, ident, channel, red, green, yellow)


def interact(repo, job, op, observation=None, **kwargs):
    return _on_desktop(repo, job, _interact_here, job, op, observation, **kwargs)


def cleanup(repo, job):
    def cancel_and_close(repo):
        with exclusive(repo), Controller(repo, job) as c:
            return c.cleanup()

    return _on_desktop(repo, job, cancel_and_close)


def run(
    repo, ident, channel, red=None, green=None, yellow=None, outputs=None, interval="full", keep_open=False
):
    return _on_desktop(
        repo, None, _run_here, ident, channel, red, green, yellow, outputs, interval, keep_open
    )


def _open_here(repo, ident, channel=None, red=None, green=None, yellow=None):
    with exclusive(repo):
        out = _begin(repo, ident, channel, red, green, yellow, "observe")
        with Controller(repo, out["job_id"]) as c:
            out["event"] = c.step("observe")
            out["launch"].update(
                window_confirmed=True, next="使用 tk_native_step，传入最新观察号和受支持的操作名"
            )
            return out


def _interact_here(repo, job, op, observation=None, **kwargs):
    with exclusive(repo), Controller(repo, job) as c:
        if op != "observe":
            _require(
                type(observation) is int and observation == len(c.events) and observation > 0,
                "观察号已变化，请先用 tk_native_observe 读取新状态",
            )
        if op == "close":
            return c.cleanup() if kwargs.get("cancel_known") is True else c.close()
        return c.step(op, **kwargs)


def reactive_extraction(repo, ident, active, reactive, red, yellow, green):
    rec = repo.record(ident)
    a, q = rec.select([active, reactive])
    _require(a.unit == "MW" and q.unit == "Mvar", "请分别选择实测有功 MW 和无功 Mvar 通道")
    times = [rec.index(seconds(rec, t)) for t in (red, yellow, green)]
    _require(times[0] < times[1] < times[2], "须满足红 < 黄 < 绿，提取范围是红黄之间")
    return _on_desktop(
        repo, None, _run_here, ident, active, red, green, yellow, ["observe"], "full", False, reactive
    )


def _run_here(
    repo,
    ident,
    channel,
    red=None,
    green=None,
    yellow=None,
    outputs=None,
    interval="full",
    keep_open=False,
    reactive=None,
):
    outputs = ["bmp"] if outputs is None else outputs
    _require(
        isinstance(outputs, list)
        and 1 <= len(outputs) <= len(OUTPUTS)
        and all(k in OUTPUTS for k in outputs)
        and len(set(outputs)) == len(outputs),
        "输出类型重复或不受支持",
    )
    _require(interval in ("full", "cursors", "window"), "区间须为 full、cursors 或 window")
    rec = repo.record(ident)
    rec.select([channel])
    if "traditional_step" in outputs:
        _require(
            red is not None
            and green is not None
            and yellow is None
            and rec.index(seconds(rec, red)) < rec.index(seconds(rec, green)),
            "阶跃响应需要先红后绿的双游标区间",
        )
    if red is not None:
        _require(green is not None, "需成对提供红绿时刻")
        if interval == "cursors":
            _require(
                yellow is None and rec.index(seconds(rec, red)) < rec.index(seconds(rec, green)),
                "按游标导出时只使用先红后绿的双游标",
            )
    else:
        _require(green is None and yellow is None and interval != "cursors", "必须成对指定游标")
    with exclusive(repo):
        started = _begin(repo, ident, channel, red, green, yellow, _goal(outputs))
        job = started["job_id"]
        result = dict(job_id=job, record_id=ident, ready=False)
        try:
            with Controller(repo, job) as d:
                try:
                    result = d.task(outputs, channel, red, green, yellow, interval, reactive)
                except Exception as exc:
                    result.update(
                        error=str(exc),
                        steps=len(d.events),
                        last=d.events[-1] if d.events else None,
                        interaction=d.report(),
                        available_files=[p.name for p in d.jobs.files(d.folder)],
                    )
                if not keep_open:
                    try:
                        result["finish"] = d.cleanup()
                    except Exception as exc:
                        result["finish"] = dict(closed=d.closed, reason=str(exc))
                else:
                    result["finish"] = dict(closed=False, kept=True)
        except Exception as exc:
            result.update(error=str(exc), finish=dict(closed=False))
        if not keep_open and (not result["finish"].get("closed") or result["finish"].get("exit_code", 0)):
            result.update(
                ready=False, error=result.get("error") or result["finish"].get("reason") or "原厂程序异常退出"
            )
        result["startup_observation"] = started["startup_observation"]
        result["clock"] = started["launch"].get("clock")
        return result
