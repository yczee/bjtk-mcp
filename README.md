# DSH 的北京同控 MCP

在 DSH 中用代码回放北京同控 TKSoft 录波。可以定位红黄绿游标，读取采样值与同控显示值，生成同控原厂 BMP，读取原厂分析表。也可以单独使用 Python 接口。

**个人独立项目，非厂商官方产品。只用于有权处理的离线副本。请先阅读[使用范围与免责声明](DISCLAIMER.md)。** 原厂程序和录波由使用者自行提供，仓库不包含这些内容。现场操作、保护控制和正式试验判定均不在适用范围内。

[安装与使用](#安装与使用) · [操作手册](ACTIONS.md) · [逐项实测与限制](COVERAGE.md) · [免责声明](DISCLAIMER.md)

## 2.1.0 的变化

| 要做的事 | 调用入口 | 数据从哪里来 |
|---|---|---|
| 读取采样值、三游标差值、越限和区间统计 | `tk_open`、`tk_cursors`、`tk_statistics` 等 | Python 按录波文件读取，不启动同控 |
| 设置同控游标、导出彩色或黑白波形、读取极值和阶跃表 | `tk_native_run` | 本机原厂软件实际回放并执行命令 |
| 查看或操作同控某个离线窗口 | `tk_native_begin`、`tk_native_step`、`tk_native_observe`、`tk_native_close` | 本次回放的窗口状态和操作回执 |
| 按红黄区间提取储能有功和无功 | `tk_native_reactive` | 原厂 2018 版无功调节表 |
| 谐波、间谐波、功率分档、SVG 注入谐波电流等 | `tk_native_quality` | 第 12 版六文件组和原厂电能质量表 |
| 另存 CSV、TXT、MAT v4、XLSX、COMTRADE 或绘制 SVG | `tk_export`、`tk_plot` | 独立生成，保留来源标记 |

共 31 个 MCP 工具。`tk_native_commands` 列出 172 个具名操作，包含需要特定信号的菜单、表单和受限入口。**登记数量不代表全部计算通过。** 原 147 项按原口径累计核验 105 项，其中本轮补验通过 10 项。其余 42 项的可用部分、失败条件及所需信号见[逐项记录](COVERAGE.md)。

### 运行时会占用鼠标吗

原厂回放在当前登录会话里创建临时的 Windows 非输入桌面，通过程序启动参数和窗口控件操作已安装的同控。用户的输入桌面保持不变，不切换前台、不发送全局键鼠，不使用剪贴板。不能建立或验证临时桌面就停止该次操作。已有 TKSoft 实例时保留它，不接管窗口。多个客户端共用同一任务目录时，同一时间只进行一次原厂回放。

仍需已登录的交互式 Windows 会话和兼容的图形环境。这个机制没有提供无界面的厂商 SDK，也不提供文件、网络或权限隔离。回放启动及每步都有抽样监测，`interaction.focus_observed` 与 `finish.desktop_released` 分别反映前台采样和临时桌面释放确认。请同时核对 `observations_valid`。监测不能保证其他系统组件或其他版本的行为。

## 安装与使用

准备 Windows x64、Python 3.11 和可信的本地程序目录。在项目目录执行以下命令。建议把用户数据放在仓库外的专用本地目录。

```powershell
python -B -s -X utf8 configure.py --root ..\bjtk-data
python -m pip install --only-binary=:all: --require-hashes --target vendor -r requirements-mcp-win-py311.txt
python -B -s -X utf8 tkclient.py list-tools
```

仅使用 Python 文件接口时，可跳过 MCP 依赖安装。把文件副本放进 `input` 或其下一层子目录。同名文件组放在不同子目录，保留原文件名。`output` 存放导出结果，`jobs` 存放回放副本、事件和设置备份。运行前检查可用空间，不要提交配置、任务目录和输出文件。

原厂回放需要另行绑定来源可信且配置为离线的中文 TKSoft 2.0A，已核验文件版本 2.1.0.1。请将示例中的路径换成自己的实际安装路径。

```powershell
python -B -s -X utf8 configure.py --program "完整安装路径\TKSoft(2.0A).exe"
python -B -s -X utf8 tkclient.py tk_capabilities
```

绑定工具在本地记录所选文件的版本和摘要。摘要用于发现后续变化，不能鉴定首次选择的程序是否可信。启动前还会检查 `Support104Start` 为 0。请自行确认其他联机功能关闭，保持与生产网络和仪器隔离。

### 在 DSH 中添加 MCP

在 DSH 的 MCP 设置中添加本地标准输入输出服务。路径填写绝对路径，参数各占一项，文件路径含空格时仍作为单个参数。

| 字段 | 建议值 |
|---|---|
| 名称 | `bjtk` |
| 传输 | `stdio` |
| 命令 | 本机 Python 3.11 的完整程序路径 |
| 参数，依次填写 | `-B`、`-s`、`-X`、`utf8`、`项目目录\tkserver.py` |
| 工作目录 | 项目目录的完整路径 |
| 启动超时 | 45 秒，即 `45000` ms |
| 单次调用超时 | 600 秒，即 `600000` ms |

启用后刷新服务或新开会话。先调用 `tk_capabilities` 检查版本，再调用 `tk_list`。服务只通过 stdio 工作，无需在网络上公开端口。DSH 的调用记录可能含有敏感数据，事先确认数据的使用范围。

- `open_with = tk_open` 对应普通录波。用 `tk_open(file)` 得到当前会话的 `record_id`，再调用采样或回放工具。
- `open_with = tk_native_quality` 对应电能质量组。先查 `analysis="info"` 核对六个文件与通道，再选分析类型。目录标记仅用于分流，正式打开时才验证文件结构。
- 跨会话回查原厂任务时使用 `job_id`。导出前核对游标及窗口，导出后核对文件回执与实际内容。完成后确认 `finish.closed` 与 `finish.exit_code`。

### 直接用 Python

以下名称、通道和时刻仅作调用示例，需按自己的录波调整。只对可信的原厂录波启用回放。

```python
import bjtk

print(bjtk.files())
rec = bjtk.Replay("示例.tk2")
print(rec.info["channels"])
print(rec.cursors(1, red=10.00, yellow=10.10, green=10.20))

result = rec.run(1, red=10.00, yellow=10.10, green=10.20, outputs=["bmp", "extrema"])
if not result["ready"]:
    raise RuntimeError(result.get("error"))
print(result["cursor_readback"]["colors"])
print(result["files"][0]["path"], result["files"][0]["verified_native_export"])
print(result["interaction"], result["finish"])
```

## 读数与交付边界

- 普通录波仅覆盖 TK2 v3、单记录长期监测、20 或 25 通道、10 ms 采样。通道从 1 开始，样点索引从 0 开始，数字时间以记录起点为零。原始数据区间含起点、不含终点。其他布局需分别验证。
- 电能质量只支持已核验的 v12、16 通道、单记录六文件组。主文件的 200 ms 帧与图形跨度分开报告。不要将其当作普通 10 ms 记录。
- 原厂子进程按北京时间回放，不改 Windows 的系统时区。使用其他时间基准时须另行核对。在 2560 物理像素宽的原厂客户区标定过自动定位。布局不符或读回时刻不符时停止，避免生成错误标注。
- 同控图形通过原厂保存命令生成。窗口观察、原厂 BMP 与独立 SVG 分开记录。原厂 TXT、CSV、XLSX 可能截短或存在样点偏移。`origin_confirmed` 记录来源，`verified_native_export` 包含文件核验。请另查每个文件的 `time_and_values_aligned`、`data_check` 和任务的 `file_checks_passed`、`file_warnings`。`ready` 表示流程执行完成，不能据此判定表格与原始采样一致。不要用原厂画面替代精确采样值。
- 原厂表可能只有标题、限值或占位符。请查 `values_present`、`has_rows`、`partial` 和 `unavailable`。每项分析需要匹配的试验工况和信号。项目不对试验是否合格作出判定。
- 原厂程序可能写入窗口偏好。正常关闭后只对与本次操作匹配的已知布局做留备恢复。遇到其他改动会保留现场并返回 `review_changed_settings`。首次打开无功表产生的空工程清单只在来源和内容均核实时归档。

## 本地复验

运行以下测试会在指定目录创建一份新的测试结果。合成数据只用于文件与协议测试，不会提交给原厂程序。

```powershell
python -B -s -X utf8 test_controls.py
python -B -s -X utf8 test_synthetic.py --work ..\bjtk-data
python -B -s -X utf8 test_stdio.py --work ..\bjtk-data
```

实现采用 Windows 的[桌面对象](https://learn.microsoft.com/en-us/windows/win32/winstation/desktops)、[启动桌面参数](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/ns-processthreadsapi-startupinfow)和[线程桌面关联](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setthreaddesktop)。测试覆盖与已知风险见[操作清单](COVERAGE.md)及[免责声明](DISCLAIMER.md)。
