# bjtk-mcp

**版本 2.0.1**　长区间保留同控原始显示精度，并单独返回两端时刻差。

用 Python 或 MCP 控制北京同控 TKSoft 的本地离线回放。可以打开配对录波、定位双游标或三游标、回读数值、读取分析表，并让 TKSoft 自己保存彩色或黑白波形图。需要批量计算时也可以直接读取文件。

[逐项核验表](COVERAGE.md) 列出 147 个动作。其中 95 项验证了操作效果，24 项只核对到菜单或表单，6 项缺少输入，18 项在测试录波上未生效，3 项保持原选项，1 项只有操作记录。具体到读数、图形和数据完整性，仍须看每次回放的核验结果。

本项目为独立开发的非官方工具。仓库仅提供源码和合成测试，使用原厂功能需要自行合法安装受支持的 TKSoft。请只处理你有权使用且来源可信的离线文件。

| 要做的事 | 入口 | 结果从哪里来 |
| --- | --- | --- |
| 取样点、计算区间、越限、分段、阶跃指标 | `tk_cursors`、`tk_statistics` 等 | 直接读取录波，原采样时钟 |
| 导出 CSV、TXT、MAT v4、Excel、COMTRADE 或 SVG | `tk_export`、`tk_plot` | Python 独立生成 |
| 打开同控、布置游标、读分析表、保存 BMP | `tk_native_run` | 本机 TKSoft 窗口与自身导出功能 |
| 自行控制菜单和对话框 | `tk_native_begin`、`tk_native_step`、`tk_native_observe`、`tk_native_close` | 只向当前任务创建的回放进程发送窗口消息 |

## 开始使用

使用 Windows 版 Python 3.11 x64。仅使用 Python 读取文件和控制同控时可直接使用标准库。请把代码和数据分开存放，数据目录应是短路径、可写、非共享的本地目录。路径中不要使用符号链接、目录联接或网络位置。

在仓库根目录打开 PowerShell。第一条命令创建三个互相独立的目录，分别用于输入副本、导出和回放记录。然后把同名 `.tk2` 与 `.tkcfg` 副本放进 `input` 或其下一级子目录，保留原始文件名。

```powershell
python -B -X utf8 configure.py --root ..\bjtk-data
python -B -X utf8 bjtk.py
```

若要使用原厂回放，先确认安装可信、仅用于离线回放且启动配置中 `Support104Start=0`。将下面的路径换为自己的安装路径。程序只读取版本和离线配置，保存本地指纹以检查后续变化。程序绑定不会调整安装或网络设置。版本号与本地指纹只用于识别文件和后续变动，不能鉴别安装来源。

```powershell
python -B -X utf8 configure.py --program "完整安装路径\TKSoft(2.0A).exe"
```

原厂分析窗口可能写入布局偏好。关闭进程时会核对本次操作和已知字段并留备恢复。若无功分析首次打开时创建空项目清单，程序仅在原先不存在、文件内容为空项目、时间与该窗口吻合时将其归档到回放任务。已有项目文件不会被替换。

本地配置保存在 `paths.json` 与 `program.local.json`。已有配置不会被覆盖。请自行保管配置、输入、回放记录和输出。任务目录包含文件副本、路径、通道信息、应用设置备份及导出回执，请勿提交至公共仓库。

## 直接用 Python

先用 `bjtk.files()` 查看可选相对名称，确认选择和通道。示例以一个时长超过 11 秒的录波为例，两个游标相隔 500 毫秒。根据录波调整通道和时刻。

```python
import bjtk

files = bjtk.files()
if len(files) != 1:
    raise ValueError("请按清单明确指定某一份录波")
rec = bjtk.Replay(files[0])
print(rec.info["channels"])
print(rec.cursors(1, 10.00, 10.50))

# 此处开始调用原厂程序
result = rec.run(1, 10.00, 10.50, outputs=["bmp", "extrema"])
if not result["ready"] or not result["finish"]["closed"]:
    raise RuntimeError(result.get("error") or result["finish"])
for item in result["files"]:
    print(item["path"], item["verified_native_export"], item["target_check_at_save"])
print(result["analyses"])
```

三游标可加 `yellow=10.20`。图形输出支持 `bmp`、`bmp_bw`、`custom` 和 `custom_bw`。自定义图片是同控的个性图形功能，可能使用单独的时间范围。不要把同一轮主图的游标自动归到自定义图上。

如果只想取值，在命令行加 `--raw` 即可。以下的文件名需替换成清单里的相对名称。

```powershell
python -B -X utf8 bjtk.py "示例.tk2" --channel 1 --red 10 --green 10.50 --raw
python -B -X utf8 bjtk.py "示例.tk2" --channel 1 --red 10 --green 10.50 --outputs bmp extrema
```

## 接入 MCP

需要 MCP 时，从锁定清单安装依赖。以下命令将依赖放在仓库内被忽略的 `vendor` 目录。不要使用来历不明的依赖目录。

```powershell
python -m pip install --only-binary=:all: --require-hashes --target vendor -r requirements-mcp-win-py311.txt
python -B -X utf8 tkclient.py list-tools
python -B -X utf8 tkclient.py tk_native_commands
```

在客户端添加一个本地 stdio 服务。命令填 Python 可执行文件的绝对路径，参数依次填 `-B`、`-s`、`-X`、`utf8` 和 `tkserver.py` 的绝对路径。对于支持 TOML 的客户端，可参考下面的写法。替换两处占位路径。多格式导出可能超过两分钟，可将单次工具超时设为 600 秒。

```toml
[mcp_servers.bjtk]
command = 'Python程序的完整路径'
args = ['-B', '-s', '-X', 'utf8', '项目目录\tkserver.py']
tool_timeout_sec = 600
```

先调用 `tk_list` 和 `tk_open`。在同一 MCP 会话里，把返回的 `record_id` 传给后续工具。跨会话查询使用 `job_id`。服务器本身不启动 HTTP 监听。MCP 客户端可能把结果交给模型，请根据数据保密要求选用客户端。

## 实测边界

- 当前验证范围为 TK2 v3 单记录长期监测、10 ms 采样、20 或 25 通道。多分卷、其他记录类型和单位需要分别验证。通道从 1 开始，样点索引从 0 开始。数字时间以记录起点为零，取值必须落在采样点上。区间含起点、不含终点。
- 原厂控制在 Windows、TKSoft 2.0A 文件版本 2.1.0.1、中文界面验证。当前游标标定使用 2560 像素宽的客户区，测试显示器为 2560 × 1440、缩放 150%。其他布局或时间目标可能被拒绝。请勿在任务期间更改屏幕布局。已有同控实例时会停止启动。
- 原厂程序需要登录中的交互式 Windows 桌面。控制器在同一桌面将回放窗口置底并移至工作区边缘，通过 Windows 辅助功能读回控件。它不会发送全局键鼠输入，也不使用系统剪贴板。启动或弹窗时仍可能短暂切换焦点，锁屏、服务会话、远程断开和完全无窗口运行均未验证。
- 回放子进程按北京时间处理，保留 Windows 的时区设置。当前分析以录波中的日期和时刻为准。其他地区的录波需先核对时区。显示时间正常也要单独核对 TXT、CSV 和 Excel 的时刻、行数、末段与数值，实测某些原厂文件出现截短和样点错位。
- 原厂图来自同控文件导出，未使用屏幕截图或重绘。请结合保存回执、游标色线、时间差和原始样点核验图形，最终人工确认图中通道和标注。原厂数据表请看 `data_check.all_checks_passed`，不能仅凭 `ready` 判断数据准确。
- 使用前关闭在线设备和采集操作。本项目没有为控制设备、接线、触发、校准或网络采集提供接口。遇到陌生提示时会保留任务以便检查，不会自动同意保存或覆盖。

## 验证与参考

```powershell
python -B -X utf8 test_synthetic.py --work ..\bjtk-data
python -B -X utf8 test_stdio.py --work ..\bjtk-data
```

两项测试仅在指定工作目录创建合成数据和测试输出。合成文件只供解析器测试，禁止交给原厂软件。第二项需要 MCP 依赖。记录、核验和异常处理见 [操作手册](ACTIONS.md)。

已有实例检测使用 [Windows 进程快照](https://learn.microsoft.com/en-us/windows/win32/api/tlhelp32/nf-tlhelp32-createtoolhelp32snapshot)。原理参考 [Windows 辅助功能接口](https://learn.microsoft.com/en-us/windows/win32/api/oleacc/nf-oleacc-accessibleobjectfromwindow) 与 [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)。这些是通用技术资料。同控软件、商标、手册和原厂输出归各自的权利人所有，项目与厂商无隶属或认证关系。
