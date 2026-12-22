"""Beijing TongKong local MCP server. No listening socket. Protocol only on stdio."""

from __future__ import annotations
import argparse, math, sys, site
from pathlib import Path
from typing import Literal, Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
# A local pip --target vendor install is optional. Use trusted dependencies only.
if (HERE / "vendor").is_dir():
    site.addsitedir(str(HERE / "vendor"))
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import StrictStr, StrictInt, StrictFloat, StrictBool
from tkstore import Repository, read_json
from tkbridge import NativeJobs, ACTIONS, NAMED_MENU, BASE_ACTIONS, EXTENSIONS
import tkbackground
from tkoffline import VERSION, _require
import tkops
import tkvendor, tkplan, tkhelp

Time = StrictStr | StrictFloat | StrictInt
Channel = StrictInt | StrictStr
Channels = list[Channel] | None
RO = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False, idempotentHint=True)
CREATE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False, idempotentHint=False)
OPEN = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False, idempotentHint=True)


def create(repo):
    mcp = FastMCP(
        "DSH · 北京同控本机回放与分析",
        log_level="WARNING",
        instructions=(
            "先 tk_list。按 open_with 分流，电能质量组交给 tk_native_quality，其余经 tk_open 取 record_id。数字时间为从起点算的秒，"
            "也可传现场日期时间，毫秒精确。长期监测采样 10 ms，区间左闭右开。tk_cursors 读取样点。"
            "tk_native_run 用代码在非输入桌面启动本机同控、设标读值导图并正常退出。逐步控制用 tk_native_begin/step/observe/close。"
            "回查原厂记录用 tk_native_history/readback/audit。表格须查 data_check，操作请求不等于完成。区分窗口截图、原厂图与样点，只处理离线文件。"
        ),
    )
    jobs = NativeJobs(repo)

    @mcp.tool(annotations=RO)
    def tk_capabilities() -> dict[str, Any]:
        """返回当前版本支持范围、路径、原生桌面动作名和已知边界。不会启动 TKSoft。"""
        try:
            tkvendor.check_installation()
            installation = "verified_2.1.0.1"
        except (OSError, ValueError) as e:
            installation = str(e)
        from tkactions import commands

        return dict(
            program_actions=commands(),
            version=VERSION,
            protocol="stdio",
            input=str(repo.incoming),
            output=str(repo.output),
            tksoft=str(tkvendor.PROGRAM),
            installation=installation,
            layouts=[
                "TK2 v3 单文件长期监测 20 通道",
                "TK2 v3 单文件长期监测 25 通道",
                "TK2 v12 电能质量 16 通道六文件组",
            ],
            step_ms=10,
            quality_frame_ms=200,
            data="样点、双或三游标、范围、统计、越限、CSV、TXT、MAT v4、XLSX、COMTRADE 2013 FLOAT32",
            native="tk_native_run 整套原厂流程或 tk_native_begin + step + close。tk_native_reactive 做红黄区间提取，tk_native_quality 用于质量组。Windows 交互会话，原厂进程按北京时间回放。",
            desktop="仅本机同一登录会话下临时 Win32 非输入桌面，创建失败即停止。",
            native_actions=list(ACTIONS),
            base_actions=list(BASE_ACTIONS),
            desktop_extensions=list(EXTENSIONS),
            experimental_by_name=list(NAMED_MENU),
            background_tools=[
                "tk_list",
                "tk_open",
                "tk_points",
                "tk_window",
                "tk_statistics",
                "tk_cursors",
                "tk_convert",
                "tk_crossings",
                "tk_segments",
                "tk_step_response",
                "tk_event_windows",
                "tk_export",
                "tk_plot",
            ],
            foreground_input="代码驱动只定向操作自建回放，不发全局键鼠。不切换输入桌面，回放报告记录实际采样。单独解析不启动同控。",
            unsupported=[
                "无头调用厂商内部方法",
                "从任意窗口接管",
                "在线设备、校准、输出控制",
                "未验证的 TK2 布局、合并和多分卷数据",
            ],
        )

    @mcp.tool(annotations=RO)
    def tk_list(offset: StrictInt = 0, limit: StrictInt = 32) -> dict[str, Any]:
        """列出录波箱根层和下一级的 .tk2 文件及 .tkcfg 配对状态。只接受返回的相对文件名。"""
        _require(0 <= offset and 1 <= limit <= 100, "offset 从 0 起，limit 为 1 至 100")
        files = repo.catalog()
        return dict(
            root=str(repo.incoming), count=len(files), offset=offset, files=files[offset : offset + limit]
        )

    @mcp.tool(annotations=OPEN)
    def tk_open(file: StrictStr) -> dict[str, Any]:
        """以只读方式校验同一笔录波和配置，返回本会话编号、时间、通道名及工程单位。不会打开应用窗口。"""
        return repo.open(file)

    @mcp.tool(annotations=RO)
    def tk_points(record_id: StrictStr, times: list[Time], channels: Channels = None) -> dict[str, Any]:
        """读取精确样点。times 可用起点后的十进制秒，或带毫秒的本地日期时间。通道为从 1 起的序号或精确名称。"""
        return dict(record_id=record_id, **tkops.getpoints(repo.record(record_id), times, channels))

    @mcp.tool(annotations=RO)
    def tk_cursors(
        record_id: StrictStr, red: Time, green: Time, channels: Channels = None, yellow: Time | None = None
    ) -> dict[str, Any]:
        """读取红、绿及可选黄游标的原始样点，计算绿减红及其他有符号差值。此工具不移动窗口游标。"""
        return dict(
            record_id=record_id, **tkops.cursors(repo.record(record_id), red, green, channels, yellow)
        )

    @mcp.tool(annotations=RO)
    def tk_window(record_id: StrictStr, start: Time, end: Time, channels: Channels = None) -> dict[str, Any]:
        """读取连续样点矩阵。起点包含、终点排除。上限 512 行且 2048 个数值，长区间请用 tk_export。"""
        return dict(record_id=record_id, **tkops.sample_window(repo.record(record_id), start, end, channels))

    @mcp.tool(annotations=RO)
    def tk_statistics(
        record_id: StrictStr, channels: Channels = None, start: Time = 0, end: Time | None = None
    ) -> dict[str, Any]:
        """对录波存储序列计算首末值、变化量、极值和首次时刻、均值、总体标准差与序列均方根。"""
        return dict(record_id=record_id, **tkops.statistics(repo.record(record_id), start, end, channels))

    @mcp.tool(annotations=RO)
    def tk_crossings(
        record_id: StrictStr,
        channel: Channel,
        threshold: StrictFloat,
        direction: Literal["rising", "falling", "either"] = "either",
        start: Time = 0,
        end: Time | None = None,
        hold_samples: StrictInt = 1,
        limit: StrictInt = 20,
    ) -> dict[str, Any]:
        """按通道工程单位查找越过阈值的首个实际样点。hold_samples 约束连续满足点数，同时返回确认时刻。"""
        return dict(
            record_id=record_id,
            **tkops.crossings(
                repo.record(record_id), channel, threshold, direction, start, end, hold_samples, limit
            ),
        )

    @mcp.tool(annotations=CREATE)
    def tk_export(
        record_id: StrictStr,
        format: Literal["csv", "txt", "mat", "xlsx", "comtrade"] = "csv",
        channels: Channels = None,
        start: Time = 0,
        end: Time | None = None,
        nominal_hz: StrictInt = 50,
    ) -> dict[str, Any]:
        """样点独立导出 CSV、TXT、XLSX、MAT v4 或 COMTRADE 2013 FLOAT32。默认保留不足一秒的末段。COMTRADE 以基本单位保存，标称频率默认 50 Hz，也可指定 60 Hz。"""
        return repo.export(record_id, start, end, channels, format, nominal_hz)

    @mcp.tool(annotations=RO)
    def tk_convert(
        record_id: StrictStr,
        channel: Channel,
        times: list[Time],
        mode: Literal["secondary", "pu", "percent"],
        factor: StrictFloat,
    ) -> dict[str, Any]:
        """按显式给定的同单位一次/二次变比转 V 或 A，或用原通道单位的正额定值算标幺和百分比。只读样点。"""
        return dict(
            record_id=record_id,
            **tkbackground.converted(repo.record(record_id), channel, times, mode, factor),
        )

    @mcp.tool(annotations=RO)
    def tk_segments(
        record_id: StrictStr,
        channels: list[Channel],
        segment_ms: StrictInt,
        start: Time = 0,
        end: Time | None = None,
    ) -> dict[str, Any]:
        """从指定起点按毫秒等长分段，逐通道计算极值、首末值、极差和平均值，保留最后不足一段的数据。"""
        return dict(
            record_id=record_id,
            **tkbackground.segment_statistics(repo.record(record_id), channels, segment_ms, start, end),
        )

    @mcp.tool(annotations=RO)
    def tk_step_response(
        record_id: StrictStr,
        channel: Channel,
        trigger: Time,
        baseline: StrictFloat,
        target: StrictFloat,
        start: Time | None = None,
        end: Time | None = None,
        lower: StrictFloat = 0.1,
        upper: StrictFloat = 0.9,
        tolerance: StrictFloat = 0.02,
        hold_samples: StrictInt = 3,
    ) -> dict[str, Any]:
        """给定起动时刻、初值和目标，按存储序列求阶跃首达时间、超调量和入带时间，不冒充厂商试验结论。"""
        return dict(
            record_id=record_id,
            **tkbackground.response(
                repo.record(record_id),
                channel,
                trigger,
                baseline,
                target,
                start,
                end,
                lower,
                upper,
                tolerance,
                hold_samples,
            ),
        )

    @mcp.tool(annotations=RO)
    def tk_event_windows(
        record_id: StrictStr,
        channel: Channel,
        threshold: StrictFloat,
        direction: Literal["rising", "falling", "either"] = "either",
        start: Time = 0,
        end: Time | None = None,
        before_ms: StrictInt = 100,
        after_ms: StrictInt = 100,
        hold_samples: StrictInt = 1,
        limit: StrictInt = 12,
    ) -> dict[str, Any]:
        """自动查找持续越限的事件，给出前后截取区间和触发点，合并相邻区间。不漏报是否超过上限。"""
        return dict(
            record_id=record_id,
            **tkbackground.event_windows(
                repo.record(record_id),
                channel,
                threshold,
                direction,
                start,
                end,
                before_ms,
                after_ms,
                hold_samples,
                limit,
            ),
        )

    @mcp.tool(annotations=CREATE)
    def tk_plot(
        record_id: StrictStr,
        channels: list[Channel],
        start: Time = 0,
        end: Time | None = None,
        red: Time | None = None,
        green: Time | None = None,
        yellow: Time | None = None,
        theme: Literal["color", "mono"] = "color",
    ) -> dict[str, Any]:
        """后台绘制至多 12 通道的独立 SVG。可指定双游标或三游标，保留分桶极值和游标样点，附数值与回执。无桌面输入，非厂商图。"""
        return tkbackground.plot(repo, record_id, channels, start, end, red, green, yellow, theme)

    @mcp.tool(annotations=RO)
    def tk_native_status(job_id: StrictStr) -> dict[str, Any]:
        """核对回放副本，查看最近的窗口读数、已固定的游标、原始目标、误差与输出文件。可在同一机器上跨会话回查。"""
        return jobs.status(job_id)

    @mcp.tool(annotations=RO)
    def tk_native_history(record_id: StrictStr, limit: StrictInt = 10) -> dict[str, Any]:
        """用当前打开的录波查找同一对文件的本机回放任务号、输出文件名和分析记录号。不会重新打开同控。"""
        return jobs.history(record_id, limit)

    @mcp.tool(annotations=RO)
    def tk_native_readback(
        job_id: StrictStr, observation: StrictInt | None = None, channels: Channels = None
    ) -> dict[str, Any]:
        """读取最近或指定的一次桌面观察。按红、黄、绿游标的实测时钟对照 TK2，分别给出原显示文本、样点和舍入误差。不会替代实时观察。"""
        return jobs.readback(job_id, observation, channels)

    @mcp.tool(annotations=RO)
    def tk_native_audit(job_id: StrictStr, filename: StrictStr) -> dict[str, Any]:
        """只读核验某一次原厂输出，不复制文件。表格先看 data_check，波形图核对 target_check_at_save 及图面。"""
        return jobs.collect(job_id, filename, publish=False)

    @mcp.tool(annotations=RO)
    def tk_native_analysis(job_id: StrictStr, observation: StrictInt | None = None) -> dict[str, Any]:
        """读取原厂极值表、储能充放电时间表和已观察的分析表单或缺通道提示，空表单独标记。默认最近一次，可指定 tk_native_status 的 analysis_observations 编号。符合条件时同时对比原始样点。"""
        return jobs.analysis(job_id, observation)

    @mcp.tool(annotations=CREATE)
    def tk_native_collect(job_id: StrictStr, filename: StrictStr) -> dict[str, Any]:
        """选择 tk_native_status 列出的新文件，按本次保存时的窗口读数检查回执、BMP 结构和游标色线，或核对 TXT、CSV、XLSX 时间和数据。复制原字节至新目录。核实级别见返回值。"""
        return jobs.collect(job_id, filename)

    @mcp.tool(annotations=RO)
    def tk_cursor_position(
        target_ms: StrictFloat, x1: StrictInt, t1_ms: StrictFloat, x2: StrictInt, t2_ms: StrictFloat
    ) -> dict[str, Any]:
        """利用同一视图的两次实测位置和相对毫秒估算目标横坐标，返回采样分辨率提示。不会输入鼠标或改变窗口。"""
        _require(
            0 <= x1 < x2 <= 20000
            and all(map(math.isfinite, (target_ms, t1_ms, t2_ms)))
            and 0 <= t1_ms <= target_ms <= t2_ms <= 1e10
            and t1_ms < t2_ms,
            "使用覆盖目标的同一视图内两对坐标和毫秒",
        )
        dx = (t2_ms - t1_ms) / (x2 - x1)
        x = round(x1 + (target_ms - t1_ms) / dx)
        return dict(
            suggested_x=x,
            ms_per_display_pixel=dx,
            estimated_ms=t1_ms + (x - x1) * dx,
            zoom_recommended=dx > 1,
            confirm="先确认同一视图、实际 G 时间和幅值。像素位置会产生插值。",
        )

    @mcp.tool(annotations=RO)
    def tk_help(query: StrictStr, limit: StrictInt = 5) -> dict[str, Any]:
        """从本机同控的 Qt Help 中检索功能名称、主题和短摘录。例如 游标、阶跃响应、极值分析。"""
        return tkhelp.search(query, limit)

    @mcp.tool(annotations=RO)
    def tk_native_plan(
        record_id: StrictStr,
        red: Time,
        green: Time,
        screen_width: StrictInt = 1707,
        screen_height: StrictInt = 912,
        yellow: Time | None = None,
    ) -> dict[str, Any]:
        """生成本机校准的原厂双或三游标定位方案。只用于最大化、全部波形、未显示游标的已核实窗口。返回预计缩放和坐标，需逐步观察实测。"""
        import tkgrid

        rec = repo.record(record_id)
        precise = tkgrid.plan(rec, red, green, yellow)
        try:
            legacy = tkplan.native_plan(rec, red, green, screen_width, screen_height, yellow=yellow)
        except ValueError:
            if not precise or (screen_width, screen_height) != (1707, 912):
                raise
            legacy = {"legacy_unavailable": True}
        return dict(record_id=record_id, program_plan=precise, **legacy)

    @mcp.tool(annotations=RO)
    def tk_native_commands() -> dict[str, Any]:
        """列出可由代码发给本次回放的操作名、菜单和参数。可见菜单因模式而异。"""
        from tkactions import commands, NAMES, ANALYSIS_MENUS
        from tkprogram import OUTPUTS
        import tkpq

        return dict(
            quality=dict(
                info="六文件组校验",
                svg_harmonics="SVG 注入谐波电流检测",
                **{k: v[2] for k, v in tkpq.WINDOWS.items()},
            ),
            operations=commands(),
            count=len(commands()),
            toolbar=NAMES,
            menus=ANALYSIS_MENUS,
            outputs=list(OUTPUTS),
            parameters={
                "channel": "通道原名或从 1 开始的编号",
                "x": "绘图区客户坐标，物理像素。垂直拖动时是 Y 起点",
                "to": "缩放或拖动终点",
                "option": "range_duration 用毫秒整数字符串，range_start 用 YYYY/MM/DD HH:MM:SS，range_cursors 用 RG/RY/YG，custom_select 用行号 1 到 4，storage_tolerance 用 1%PN 到 10%PN。storage_measured / storage_reactive_measured 用 channel 指定有功 / 无功。pq_svg_period 的 option 为原厂起始时刻",
            },
            caution="菜单名代表代码入口。控件和结果依录波模式而定，注意 unavailable、table、data_check。",
        )

    @mcp.tool(annotations=CREATE)
    def tk_native_quality(
        file: StrictStr,
        analysis: StrictStr = "info",
        channel: Channel | None = None,
        period: StrictStr | None = None,
        x: StrictInt | None = None,
        component: Literal["voltage", "current", "voltage_inter", "current_inter"] | None = None,
        power_bin: StrictInt | None = None,
        sequence: StrictInt | None = None,
        start: StrictStr | None = None,
        end: StrictStr | None = None,
    ) -> dict[str, Any]:
        """第 12 版电能质量六文件组。info 只查结构。原厂项目列表见 tk_native_commands 的 quality。svg_harmonics 指定 Mvar 通道，可传原厂区间起点 YYYY/MM/DD HH:MM:SS，省略取首个有数据的区间。pq_voltage_deviation 须指定 kV 通道。pq_harmonics、pq_unbalance 可传横坐标像素 x。谐波表可选 component，_inter 为间谐波。pq_harmonic_power_bins 须指定 power_bin，0 为背景，1 至 10 为递增的 10% 档，sequence 从 1 开始。先查 pq_power_series。pq_harmonic_statistics 可给同日 start、end，格式 YYYY/MM/DD HH:MM:SS，按原厂 3 秒周期重算。以 values_present、table.partial 和原表为准。"""
        import tkpq

        return tkpq.run(repo, file, analysis, channel, period, x, component, power_bin, sequence, start, end)

    @mcp.tool(annotations=CREATE)
    def tk_native_reactive(
        record_id: StrictStr, active: Channel, reactive: Channel, red: Time, yellow: Time, green: Time
    ) -> dict[str, Any]:
        """同控 2018 储能无功调节。用配对的 MW 和 Mvar 通道，设置红 < 黄 < 绿，原厂按红黄范围提取并返回实测表。区间不足可能为空，检查 values_present。"""
        import tkprogram

        return tkprogram.reactive_extraction(repo, record_id, active, reactive, red, yellow, green)

    @mcp.tool(annotations=CREATE)
    def tk_native_run(
        record_id: StrictStr,
        channel: Channel,
        red: Time | None = None,
        green: Time | None = None,
        yellow: Time | None = None,
        outputs: list[StrictStr] | None = None,
        interval: Literal["full", "cursors", "window"] = "full",
        keep_open: StrictBool = False,
    ) -> dict[str, Any]:
        """一次代码调用，打开原厂 TKSoft、选通道、可选双或三游标、回读、导出或分析并正常退出。outputs 可用 bmp、bmp_bw、custom、custom_bw、txt、csv、xlsx、extrema、time_extrema、traditional_step、observe。表格的 interval 可选全段、双游标或窗口。traditional_step 须先红后绿双游标。非输入桌面，不发全局键鼠。仅当前校准布局。返回 ready 仅代表流程结束，逐项核对 data_check 和 target_check_at_save。"""
        import tkprogram

        return tkprogram.run(repo, record_id, channel, red, green, yellow, outputs, interval, keep_open)

    @mcp.tool(annotations=CREATE)
    def tk_native_begin(
        record_id: StrictStr,
        channel: Channel | None = None,
        red: Time | None = None,
        green: Time | None = None,
        yellow: Time | None = None,
    ) -> dict[str, Any]:
        """为逐步调用启动已安装的同控，并核对本任务的回放窗口。所给目标用于对照，尚未移动游标。只认自己的进程，不接管现有窗口。"""
        import tkprogram

        return tkprogram.begin(repo, record_id, channel, red, green, yellow)

    @mcp.tool(annotations=CREATE)
    def tk_native_observe(job_id: StrictStr) -> dict[str, Any]:
        """刷新代码回放窗口的状态，记录最新操作号、当前通道读数、可见命令、对话框和表格。"""
        import tkprogram

        return tkprogram.interact(repo, job_id, "observe")

    @mcp.tool(annotations=CREATE)
    def tk_native_step(
        job_id: StrictStr,
        observation: StrictInt,
        operation: StrictStr,
        channel: Channel | None = None,
        x: StrictInt | None = None,
        to: StrictInt | None = None,
        option: StrictStr | None = None,
    ) -> dict[str, Any]:
        """只对本工具创建的离线同控窗口执行一个具名动作，并回读结果。用最新事件的 number 作为 observation。命令见 tk_native_commands。不会发送全局键鼠或操作其他窗口。"""
        import tkprogram

        _require(operation != "close", "退出请用 tk_native_close")
        return tkprogram.interact(
            repo, job_id, operation, observation, channel=channel, x=x, to=to, option=option
        )

    @mcp.tool(annotations=CREATE)
    def tk_native_close(
        job_id: StrictStr, observation: StrictInt, cancel_known: StrictBool = False
    ) -> dict[str, Any]:
        """校验最新活动回放和观察号。正常关闭本任务并核对文件。cancel_known 为真时先取消本任务已知的分析和保存窗口，遇到未知内容即停。"""
        import tkprogram

        return tkprogram.interact(repo, job_id, "close", observation, cancel_known=cancel_known)

    @mcp.resource("tksoft://guide")
    def guide() -> str:
        """本机同控离线操作指引。"""
        return (HERE / "README.md").read_text(encoding="utf-8")

    @mcp.resource("tksoft://functions")
    def functions() -> str:
        """同控功能清单、入口和限制。"""
        return (HERE / "ACTIONS.md").read_text(encoding="utf-8")

    return mcp


def main():
    p = argparse.ArgumentParser(description="同控本机 MCP，stdio")
    p.add_argument("--settings", type=Path, default=HERE / "paths.json")
    a = p.parse_args()
    d = read_json(a.settings)
    repo = Repository(*(Path(d[k]) for k in ("input", "output", "jobs")))
    create(repo).run(transport="stdio")


if __name__ == "__main__":
    main()
