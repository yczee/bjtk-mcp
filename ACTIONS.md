# DSH 北京同控 MCP 操作手册

[开始使用](README.md) · [逐项实测](COVERAGE.md) · [免责声明](DISCLAIMER.md)

## 回放与数据分流

`tk_list` 的 `open_with` 提示使用哪个入口。保留配套文件的原名和相对位置。试验数据、设置、回执和结果仅用于本地复核。请先备份并核对联机功能已关闭。

### 普通录波

`tk_open` 返回会话内有效的 `record_id`。数字时间表示相对记录起点的秒数，现场日期时间可写成 `2001/01/02 08:00:00.120`。从文件读取精确点值使用 `tk_cursors`。调用 `tk_native_run` 时传入一个通道、可选的红绿或红黄绿时刻，并选择 `outputs`。

| 输出 | 核对事项 |
|---|---|
| `bmp`、`bmp_bw` | 使用原厂图形保存命令。检查保存时游标、导出来源与文件格式 |
| `custom`、`custom_bw` | 使用个性图形功能。当前保持原始时间，图像时长至少一秒。个性图排版与常规图不同 |
| `txt`、`csv`、`xlsx` | 可选 `interval="full"`、`"cursors"` 或 `"window"`。按游标导出要求先红后绿且不设置黄游标 |
| `extrema`、`time_extrema` | 读取原厂极值、时间段极值表。比较条件符合时才附带原始样点对照 |
| `traditional_step` | 需要匹配的阶跃试验与先红后绿的双游标，核对窗口名、通道和分析时长。空值、异常值单独处理 |
| `observe` | 只观察。默认随后正常关闭 |

`ready` 只表示操作流程结束。文件还要看 `file_checks_passed` 与 `file_warnings`，每项细看 `verification`、`data_check`、`target_check_at_save`。看到失败信息请保留原件并按样点重新核对。`finish` 内的 `closed`、`exit_code`、`inspected`、`settings`、`desktop_released` 分别记录正常关闭、退出码、回放副本、偏好与桌面释放情况。系统可能延后释放窗口对象，可用 `tk_native_status` 再查。`review_changed_settings` 提示需要人工核对，程序不会覆盖无法识别的配置变动。

### 2018 储能无功调节

使用 `tk_native_reactive(record_id, active, reactive, red, yellow, green)`。传入同一测点对应的实测有功和无功通道，单位分别为 MW 与 Mvar。原厂使用红黄区间做提取，要求红 < 黄 < 绿。`values_present` 为真时读取 `reactive_extraction.table.rows`，窗口内返回的日期时间和显示精度按原样保留。短区间、缺参数和不匹配的工况可能只有表头。

```python
import bjtk
rec = bjtk.Replay("示例.tk2")
print(rec.info["channels"])
# 确认通道物理意义、单位和试验区间后再调用
result = rec.reactive_extraction(active="P", reactive="Q", red=10, yellow=90, green=95)
print(result.get("values_present"), result.get("reactive_extraction"))
```

逐步调用时可在相应表单使用 `storage_measured`、`storage_reactive_measured` 传入 `channel`，再在 2018 无功表用 `storage18_extract`。其余储能项目的实测功率、无功和设定值各有不同作用。设定通道未列出时不自动替代，不能从普通电压、电流推定脉冲信号。

### 电能质量文件组

完整保留 `.tk2`、`.tkcfg`、`.tk10`、`.tkh`、`.tks`、`.tkl`。名称可能不同，须与配置中的文件清单对应。用 `tk_native_quality(file, analysis, ...)` 直接传 `tk_list` 返回的相对路径。`info` 不启动同控，其他分析单次打开、读取、关闭。

| analysis | 用途与参数 |
|---|---|
| `info` | 文件组身份、主帧数、时间跨度和通道。质量组编号用于区分记录，不替代普通 `tk_open` |
| `pq_harmonics`、`pq_unbalance` | 光标处谐波或不平衡度。可给原厂客户区内横坐标 `x`，以 `displayed_time` 核对实际显示时刻 |
| `pq_harmonic_statistics` | 全时域谐波统计。可成对给同日的 `start` 和 `end`，精确到秒，间隔至少 3 秒，原厂按 3 秒周期重算。未提供时间时保留原厂现成统计，部分列可能为空 |
| `pq_power_series` | 查看原厂各功率区间的 10 分钟序列数 |
| `pq_harmonic_power_bins` | 根据上一步指定 `power_bin` 与 `sequence`。0 为背景，1 为 0 至 10% 档，2 为 10 至 20% 档，依次到 10 为大于 90% 档。序列号从 1 开始。检查 `table.selection`，未找到序列就停止 |
| `pq_power_changes`、`pq_unbalance_statistics`、`pq_flicker` | 分别读取功率变化量、不平衡度全时域统计、原厂各相闪变表 |
| `pq_frequency_deviation`、`pq_voltage_fluctuation` | 频率偏差选用原厂 0.2 秒周期，电压波动量使用原厂统计计算 |
| `pq_voltage_deviation` | 指定单一 kV 通道。核对通道勾选、相名、额定值、单位，按 0.2 秒周期统计正负偏差、绝对值之和、超限率、95% 大值和平均值。默认限值与占位符不计入结果 |
| `svg_harmonics` | 对明确指定的 Mvar 通道扫描无功区间。可给原厂起始时刻 `period`，省略取首个有数据的区间。原厂表中的限值、电流幅值和含有率分列 |

三个谐波项目可选 `component` 为 `voltage`、`current`、`voltage_inter`、`current_inter`。后两项分别是电压和电流的间谐波。数据区、表头与分组可能各在一张原厂子表中，查 `table.tables` 保留顺序。`table.rows` 只收计入读数的行。应用会限制返回行数，`table.partial` 为真时不得按全表处理。不能把闪变的空白列补成零。

```python
import bjtk
file = "质量组/示例.tk2"
print(bjtk.quality(file))
print(bjtk.quality(file, "pq_power_series"))
# 以下示例要求录波中确实存在相应的功率档、序列和时刻
tab = bjtk.quality(file, "pq_harmonic_power_bins", power_bin=4, sequence=1, component="current")
print(tab.get("values_present"), tab.get("table", {}).get("selection"))
interval = bjtk.quality(file, "pq_harmonic_statistics", start="2001/01/02 08:05:00", end="2001/01/02 08:15:00")
print(interval.get("recalculated"), interval.get("error"))
```

## 多客户端与退出

始终使用同一套配置和任务目录。保留现有同控实例。一次回放结束前，其他客户端可以进行文件计算，第二次原厂启动会停止。分步调用保留当前 stdio 会话，逐次检查返回的观察号和弹窗。若只需一组结果，建议优先使用单次调用。关闭前确认是否有未提交的操作。`tk_native_close` 默认只在无待处理弹窗时退出，`cancel_known=true` 允许取消本次回放已知窗口。遇到未识别的弹窗请停止并记录任务号，不能把未经核实的提示当作成功关闭。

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
