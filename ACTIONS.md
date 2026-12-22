# 操作手册

## 选择调用方式

| 场景 | 推荐入口 | 核对项 |
| --- | --- | --- |
| 浏览录波和通道 | `tk_list` → `tk_open` | 文件配对、通道、起点、采样间隔与总行数 |
| 精确读数 | `tk_points`、`tk_cursors`、`tk_window` | 采样点索引、单位和毫秒时间 |
| 统计与事件 | `tk_statistics`、`tk_crossings`、`tk_segments`、`tk_step_response`、`tk_event_windows` | 选定信号、时间范围、阈值和持续样点 |
| 单位转换与成图 | `tk_convert`、`tk_plot`、`tk_export` | 输入单位、基准值、数据来源和回读校验 |
| 查询本机能力 | `tk_capabilities`、`tk_help`、`tk_native_commands` | 软件版本、可用帮助和动作名 |
| 原厂回放 | `tk_native_run` | 通道、时间差、读数、输出路径与正常退出 |
| 逐步回放 | `tk_native_begin`、`tk_native_step`、`tk_native_observe`、`tk_native_close` | 每一步的观察号、窗口标题和可见控件 |
| 估算坐标 | `tk_native_plan`、`tk_cursor_position` | 估算值还需与同控实际时间核对 |
| 查询原厂记录 | `tk_native_history`、`tk_native_status`、`tk_native_readback`、`tk_native_analysis` | 任务号、观察号、原厂表和样点对照 |
| 检查或收集已有文件 | `tk_native_audit`、`tk_native_collect` | 保存回执、输出结构、时间与数值核对 |

## 原厂控制

从 `tk_list` 的结果里选择配对录波，在同一个会话中依次调用以下工具。把示例中的名称和标识替换成实际的返回值。

```text
tk_open            {"file":"示例.tk2"}
tk_cursors         {"record_id":"记录标识","channels":[1],"red":10.0,"green":10.5}
tk_native_run      {"record_id":"记录标识","channel":1,"red":10.0,"green":10.5,"outputs":["bmp","extrema"]}
tk_native_status   {"job_id":"回放任务号"}
tk_native_analysis {"job_id":"回放任务号"}
```

要保存原厂数据表，可将 `outputs` 设为 `["txt","csv","xlsx"]`，并将 `interval` 设为 `"cursors"`。此选项只用于一对先红后绿的游标。默认 `"full"` 输出全时段，`"window"` 对应当前可见时间窗。原厂向导实际可选项取决于记录类型。

逐步操作时先用 `tk_native_begin` 取得 `job_id` 与 `event.number`，将这个数字作为 `tk_native_step` 的 `observation`。下一步必须使用刚返回的 `number`。对话框有变化或请求超时时先用 `tk_native_observe` 核对，避免重复提交保存。保持 MCP 会话，直至关闭当前回放。手动逐步操作适合核对特殊菜单，一般导出用单次调用更方便。

```python
import bjtk

rec = bjtk.Replay("示例.tk2")
with rec.controls() as control:
    control.step("analysis_tab")
    form = control.step("time_extrema")
    print(form.get("analysis"), form.get("unavailable"))
    if form.get("dialog") == "时间段极值分析":
        control.step("time_by_day")
        print(control.view.get("analysis"))
        control.step("analysis_close")
print(control.finish)
```

### 返回值的读法

原厂状态栏可能只显示分和秒。自 2.0.1 起，分辨率粗于 1 ms 时，`displayed_delta_ms` 与 `displayed_interval_matches` 保持空值，`displayed_interval` 中保留原文字、显示量和分辨率。两个游标的时刻差单独放在 `green_minus_red_clock_ms`，不能把取整后的秒数当作精确毫秒数。

缩略视图会把两个数用斜线并列显示。此时 `paired_display_values` 分开保存两项与原始样点的对照，`matching_candidates` 从 1 开始编号。若无法确认唯一的界面读数，`displayed_values_match_raw_rounding` 保持空值。请另看原厂图下方的游标附表。

- `ready` 说明流程是否完成，`finish.closed` 说明是否确认进程结束。正常退出后可检查 `finish.exit_code` 和 `finish.inspected`。若选择 `keep_open`，需要自己调用关闭工具。
- 查看 `cursor_readback` 和 `target_check_at_save`。窗口显示值可能经过取整、插值或量纲换算，`exact_values` 保留录波样点。目标在记录起点、终点或过密时，可能无法在当前视图准确定位。
- `verified_native_export` 只涉及原厂保存与文件核验。表格行数、时间列和逐样点对照以 `data_check` 为准。只要精确核对失败，优先用 `tk_export` 重新从原始样点生成，并保留来源说明。
- 常规 BMP 的 `target_check_at_save` 可核对色线、时刻、间隔和显示值。软件的个性图形采用自己的版式，不能直接套用普通图的色线判断。
- `unavailable` 表示未读回目标状态，常见原因有录波类型不支持、缺少设定值或没有相关计算通道。请查看 `fields`、`menus`、`tables` 和 `analysis` 原文。只有标题、参数或空表时不能报告分析数值。
- `tk_native_collect` 只从当前回放目录取经核对的文件，以新目录保留原字节并附校验记录。遇到未知保存位置、覆盖提示或意外窗口，保留现场核查。个人配置如出现 `review_changed_settings`，应先核对任务目录的备份和当前设置，避免覆盖他人的修改。

## 更多 Python 接口

已创建的 `rec` 可直接调用 `points`、`cursors`、`window`、`statistics`、`crossings`、`convert`、`segments`、`step_response`、`event_windows`、`export`、`plot` 和 `history`。在 `with rec.controls() as control` 内可使用 `step`、`observe`、`status`、`readback`、`analysis` 和 `collect`。回放实例由上下文管理器关闭，遇到未知弹窗时先核对 `control.finish` 中的原因。

```python
print(rec.window(0, 0.1, channels=[1]))
print(rec.statistics([1], start=0, end=1))
print(rec.export("xlsx", [1], start=0, end=1))
print(rec.export("comtrade", [1], start=0, end=1, nominal_hz=50))
```

## 部分操作顺序

| 目标 | 顺序和参数 |
| --- | --- |
| 时间段极值 | `analysis_tab → time_extrema → time_by_hour / time_by_day → analysis_close` |
| 充放电时间 | `analysis_tab → new_energy_analysis → storage_2024 → storage_charge_time`，检查选项后再选通道 |
| 查看传统电站分析 | `analysis_tab → control_analysis`，从返回的 `menus` 选择已知子项 |
| 手动抽取 | 显示游标后进入 `analysis_tab → manual_extract → extract_add → extract_save`，对照原始通道复核结果 |
| 窗口时间范围 | `curve_tab → partial_wave → range_duration → range_apply`，`option` 传毫秒整数字符串 |
| 放大曲线 | `curve_tab → select_channel → enlarge_curve`，`channel` 为通道名或从 1 开始的编号 |
| 撤销未提交的窗口操作 | `menu_cancel`、`cancel_save`、`close_wizard`、`cancel_dialog` 或 `analysis_close`，按当前窗口选择 |

使用录波片段时，固定双游标后可在部分波形窗口调用 `range_cursors` 并传 `option="RG"`，核对已选范围后再调用 `range_apply`。三游标的 RY 和 YG 区间需分别核验。

动作名称、工具栏映射和各参数以 `tk_native_commands` 实际返回为准。菜单出现只代表存在入口。此项目不提供任意窗口句柄、任意按键、设备命令或脚本执行参数。

## 文件格式与精度

- `tk_export` 的自建 CSV、TXT、XLSX 使用样点的显示单位。MATLAB v4 中 `t_s` 表示相对时间，`CH01` 等变量按通道编号排列，起始时刻另存为 `origin_ymdhms_ms`。
- COMTRADE 2013 使用 FLOAT32 数据，保留采样时刻和原存储基本单位。务必同时保存 CFG 与 DAT。标称频率由调用者提供，默认 50 Hz，也可指定 60 Hz。
- 区间统计严格使用原采样点。用于调节分析的设定通道、稳态窗口和功率基准应由试验条件确定。不能替用户选一个名称相似的信号来代替缺失的指令、频率或开关状态。
