"""Actions on a verified TKSoft replay child only. No desktop-wide input or command strings."""

from tksystem import ct, wt, H, function, windows, window, pid_of, identity_of, Path, time
from tkoffline import _require
from tksystem import _setdpi
from tkread import read_nodes
from tkactions import (
    NAMES,
    WIZARDS,
    SIMPLE_CLOSE,
    ANALYSIS_MENUS,
    SELECTIONS,
    commands,
    ANALYSIS_WINDOWS,
    NOTICES,
)
import re

post = function("PostMessageW", wt.BOOL, H, ct.c_uint, wt.WPARAM, wt.LPARAM)


def active_main(w, plan):
    return w["title"].startswith("TK系列便携式电量记录分析仪") and w["title"].replace("\\", "/").endswith(
        " - " + Path(plan["path"]).as_posix()
    )


class Native:
    def __init__(self, folder, plan, launch, r):
        _require(
            launch.get("mode") == "background"
            and launch["file"] == plan["path"]
            and r.file == Path(plan["path"]),
            "只处理本驱动创建的离线任务",
        )
        self.folder, self.plan, self.meta, self.r = folder, plan, launch, r
        self.pid, self.started = launch["pid"], launch["started"]
        self.refresh()

    def refresh(self):
        _require(identity_of(self.pid) == self.started, "回放进程身份已变化")
        ws = windows(self.pid)
        mains = [w for w in ws if active_main(w, self.plan)]
        _require(len(mains) == 1, "未找到本任务的独立回放标题")
        self.main = mains[0]
        self.nodes = read_nodes(self.main["hwnd"], self.pid, self.started)
        ws = windows(self.pid)
        current = [w for w in ws if w["hwnd"] == self.main["hwnd"] and active_main(w, self.plan)]
        _require(len(current) == 1, "读取期间回放窗口发生变化")
        if current[0]["client"] != self.main["client"]:
            self.nodes = read_nodes(self.main["hwnd"], self.pid, self.started)
        self.main = current[0]

        def overlay(w):
            return (
                self.meta.get("desktop_name")
                and w["klass"] in ("UAC_InputIndicatorOverlayWnd", "UAC Input Indicator")
                and not w["title"]
                and 0 < w["client"][2] == w["client"][3] <= 128
            )

        self.other = [
            w
            for w in ws
            if w != self.main
            and w["visible"]
            and w["client"][2] > 5
            and w["klass"] not in ("IME", "MSCTFIME UI", "SysShadow", "tooltips_class32")
            and not overlay(w)
        ]
        _require(len(self.nodes) > 5, "本机同控没有提供可用的控件树")
        return self

    def _ensure(self, w):
        _require(
            pid_of(w["hwnd"]) == self.pid and identity_of(self.pid) == self.started, "目标窗口已变，停止操作"
        )
        matches = [v for v in windows(self.pid) if v["hwnd"] == w["hwnd"]]
        _require(
            len(matches) == 1 and matches[0] == w and w["enabled"] and not w["minimized"] and w["visible"],
            "窗口已变、最小化或不可用",
        )
        _require(active_main(window(self.main["hwnd"]), self.plan), "回放文件已变")

    def _send(self, w, msg, flag, param):
        old = _setdpi(ct.c_void_p(-4))
        try:
            _require(
                pid_of(w["hwnd"]) == self.pid and post(w["hwnd"], msg, flag, param),
                "本机操作未被接受，未使用全局输入",
            )
        finally:
            if old:
                _setdpi(old)

    def _point(self, w, x, y):
        a, b, width, height = w["client"]
        _require(
            type(x) is type(y) is int and 0 <= x < width < 32767 and 0 <= y < height < 32767,
            "控件位置在目标窗口外",
        )
        return y << 16 | x

    def _click(self, w, x, y, double=False):
        self._ensure(w)
        item = self._point(w, x, y)
        self._send(w, 0x200, 0, item)
        self._send(w, 0x201, 1, item)
        self._send(w, 0x202, 0, item)
        if double:
            self._send(w, 0x203, 1, item)
            self._send(w, 0x202, 0, item)

    def control(self, name, roles, items=None):
        hits = [
            v
            for v in (items if items is not None else self.nodes)
            if v[1] in roles and v[7] == name and not v[2] & 0x8000
        ]
        _require(len(hits) == 1, "同控控件缺失或不唯一 " + name)
        c = hits[0]
        _require(not c[2] & 1 and c[5] > 1 and c[6] > 1, "同控控件当前不可用 " + name)
        return c

    def button(self, op):
        _require(op in NAMES and not self.other and self.main["enabled"], "请先处理当前回放弹窗")
        c = self.control(NAMES[op], (37,) if op.endswith("_tab") else (43, 45))
        x0, y0, _, _ = self.main["client"]
        x, y = c[3] + c[5] // 2 - x0, c[4] + c[6] // 2 - y0
        _require(0 <= y < 230, "只支持同控离线工具栏")
        self._click(self.main, x, y)
        return (x, y)

    def press(self, op):
        keys = {
            "left": 0x25,
            "right": 0x27,
            "pin": 0x0D,
            "raise_curve": 0x26,
            "lower_curve": 0x28,
            "amplify": 0xBB,
            "reduce": 0xBD,
            "exit_pan": 0x1B,
        }
        _require(op in keys and not self.other, "当前不支持该快捷键")
        self.key(self.main, keys[op])

    def key(self, w, vk):
        self._ensure(w)
        sc = function("MapVirtualKeyW", ct.c_uint, ct.c_uint, ct.c_uint)(vk, 0)
        data = 1 | (sc << 16) | ((1 << 24) if vk in [0x25, 0x26, 0x27, 0x28, 0x23, 0x24] else 0)
        self._send(w, 0x100, vk, data)
        self._send(w, 0x101, vk, data | 0xC0000000)

    def choose(self, channel):
        (ch,) = self.r.select([channel])
        hits = [
            v
            for v in self.nodes
            if v[1] == 41 and v[7].split("\n")[0].strip() == ch.name and "\n" in v[7] and not v[2] & 0x8000
        ]
        _require(len(hits) == 1 and not self.other, "通道未显示或无法唯一定位")
        c = hits[0]
        u, v, width, height = self.main["client"]
        x = c[3] + c[5] // 2 - u
        y = c[4] + c[6] // 2 - v
        _require(0 < x < width * 0.1 and height * 0.085 < y < height * 0.98, "需要可见的左侧通道")
        self._click(self.main, x, y)
        return x, y

    def graph(self, op, x, to=None):
        w = self.main
        _require(not self.other and op in ("zoom", "show_cursor", "move_cursor"), "需要单独的曲线窗口")
        a, b, width, height = w["client"]
        check = lambda k: type(k) is int and 0.10 * width + 2 < k < 0.94 * width - 2
        _require(check(x), "超出绘图区")
        y = height // 2
        if op == "zoom":
            _require(check(to) and to - x >= 5, "缩放终点无效")
            self._ensure(w)
            item = self._point(w, x, y)
            self._send(w, 0x200, 0, item)
            self._send(w, 0x201, 1, item)
            time.sleep(0.05)
            for j in (1, 2, 3, 4):
                self._send(w, 0x200, 1, self._point(w, x + (to - x) * j // 4, y + j))
                time.sleep(0.025)
            self._send(w, 0x202, 0, self._point(w, to, y + 4))
        else:
            self._click(w, x, y, op == "show_cursor")
        return x, to

    def known_analysis(self, title):
        from tkactions import traditional_title
        import tkpq

        return (
            title in ANALYSIS_WINDOWS or bool(traditional_title(title, self.r)) or tkpq.known(title, self.r)
        )

    def close_dialog(self):
        z = [
            w
            for w in self.other
            if w["title"] in ("时间段极值分析", "曲线分析", "离线分析", "极值分析", "充放电时间测试")
            or self.known_analysis(w["title"])
        ]
        _require(len(z) == 1 and len(self.other) == 1, "没有单一可关闭的分析窗口")
        self._ensure(z[0])
        self._send(z[0], 0x10, 0, 0)

    def dialog(self, allowed, table_limit=280):
        active = [w for w in self.other if w["enabled"]]
        _require(len(active) == 1, "需要单一的预期对话框")
        w = active[0]
        _require(w["title"] in allowed, "当前回放对话框不匹配 " + w["title"])
        self._ensure(w)
        items = read_nodes(w["hwnd"], self.pid, self.started, table_limit=table_limit)
        return w, items

    def modal(self, op):
        choices = {
            "truecolor": "真彩色",
            "monochrome": "黑白色",
            "accept_color": "确定",
            "color_cancel": "取消",
        }
        _require(op in choices, "不支持该模式")
        w, items = self.dialog(["保存色彩选择"])
        c = self.control(choices[op], (43, 45), items)
        x0, y0, _, _ = w["client"]
        self._click(w, c[3] + c[5] // 2 - x0, c[4] + c[6] // 2 - y0)

    def saved(self):
        w, items = self.dialog(["提示"])
        lines = [v[7] for v in items if v[1] == 41 and v[7].startswith("已保存至：")]
        _require(len(lines) == 1, "没有找到同控的保存回执")
        p = Path(lines[0].split("：", 1)[1])
        from tkstore import simple

        _require(p.parent == self.folder and simple(p) and p.stat().st_size > 0, "保存位置或文件校验失败")
        return w, items, p

    def ok(self):
        w, items, p = self.saved()
        self.click_item(w, self.control("OK", (43,), items))

    def click_item(self, w, c):
        x0, y0, _, _ = w["client"]
        self._click(w, c[3] + c[5] // 2 - x0, c[4] + c[6] // 2 - y0)

    def wizard(self, op):
        options = {
            "select_csv": "CSV",
            "select_excel": "Excel",
            "select_mat": "MATLAB",
            "select_comtrade": "ComTrade",
            "select_txt": "Txt",
            "wizard_window": "窗口时间",
            "wizard_specified": "指定时间",
            "wizard_cursor": "游标时间",
            "wizard_next": "下一步",
            "wizard_back": "上一步",
            "wizard_export": "导出",
        }
        w, items = self.dialog(WIZARDS)
        c = self.control(options[op], (43, 44, 45), items)
        self.click_item(w, c)

    def dismiss(self, allowed):
        w, items = self.dialog(allowed, 0)
        _require(w["klass"].startswith("Qt5QWindow"), "当前对话框不可关闭")
        self._send(w, 0x10, 0, 0)

    def cancel_form(self):
        active = [w for w in self.other if w["enabled"]]
        if len(active) == 1 and active[0]["title"] in ("警告", "保存配置"):
            title = active[0]["title"]
            w, items = self.dialog([title], 0)
            labels = [node[7] for node in items if node[1] == 41 and node[7] and not node[2] & 0x8000]
            ok = (
                title == "保存配置"
                and "是否保存当前配置?" in labels
                and any(p["title"] in ANALYSIS_WINDOWS for p in self.other)
            )
            ok = ok or (title == "警告" and len(labels) == 1 and labels[0].startswith(NOTICES))
            _require(ok, "未识别的提示，保留任务")
            return self.dismiss([title])
        if len(active) == 1 and self.known_analysis(active[0]["title"]):
            return self.close_dialog()
        return self.dismiss(SIMPLE_CLOSE)

    def close_wizard(self):
        self.dismiss(WIZARDS)

    def custom_cell(self, index):
        w, items = self.dialog(["自定义保存图片"])
        cells = [v for v in items if v[1] == 29]
        _require(len(cells) == 28 and 0 <= index < 4, "没有对应的曲线行")
        c = cells[7 * index]
        u, v = w["client"][:2]
        self._click(w, c[3] + c[5] // 2 - u, c[4] + c[6] // 2 - v, True)

    def custom_pick(self, number):
        (ch,) = self.r.select([number])
        _require(
            len(self.other) == 2 and any(w["title"] == "自定义保存图片" for w in self.other),
            "没有自定义图的通道菜单",
        )
        (w,) = [w for w in self.other if w["klass"].startswith("Qt5QWindowPopup")]
        items = read_nodes(w["hwnd"], self.pid, self.started)
        chan = [v[7] for v in items if v[1] == 34]
        _require(
            chan[1:] == [c.name for c in self.r.channels] and chan[number] == ch.name, "通道菜单不符合预期"
        )
        self.key(w, 0x24)
        if number == len(self.r.channels):
            self.key(w, 0x23)
        else:
            for _ in range(number):
                self.key(w, 0x28)
        time.sleep(0.1)
        chosen = [v[7] for v in read_nodes(w["hwnd"], self.pid, self.started) if v[1] == 34 and v[2] & 2]
        _require(chosen == [ch.name], "未能选中通道，已停止确认")
        self.key(w, 0xD)

    def popup(self):
        choices = [w for w in self.other if w["klass"].startswith("Qt5QWindowPopup") and w["enabled"]]
        _require(len(choices) == 1 and len(self.other) == 1, "没有可唯一确认的菜单")
        w = choices[0]
        items = read_nodes(w["hwnd"], self.pid, self.started)
        _require(any(v[1] == 12 for v in items), "当前不是菜单")
        return w, items

    def menu_cancel(self):
        for _ in range(4):
            menus = [w for w in self.other if w["klass"].startswith("Qt5QWindowPopup") and w["enabled"]]
            if not menus:
                break
            w = menus[-1]
            self.key(w, 0x1B)
            time.sleep(0.1)
            self.refresh()
        _require(not [w for w in self.other if w["klass"].startswith("Qt5QWindowPopup")], "菜单未收起")

    def extract_cmd(self, op):
        w, items = self.dialog(["抽取特征数据"], 0)
        c = self.control(
            {"extract_add": "记录", "extract_rules": "取值规则》", "extract_save": "保存文件"}[op],
            (43,),
            items,
        )
        self.click_item(w, c)

    def feature_ok(self):
        w, items = self.dialog(["提示"])
        candidates = [
            Path(v[7].split("已经保存完毕")[0][4:])
            for v in items
            if v[1] == 41 and v[7].startswith("当前文件")
        ]
        _require(
            len(candidates) == 1
            and candidates[0].parent == self.folder
            and candidates[0].suffix.lower() == ".tk2"
            and candidates[0] != self.r.file,
            "未收到特性曲线文件名",
        )
        p = candidates[0]
        from tkstore import simple

        _require(
            any(
                v[1] == 41 and "已经保存完毕,是否关闭当前窗口" in v[7] and p.as_posix() in v[7] for v in items
            )
            and simple(p)
            and p.stat().st_size > 0
            and any(v["title"] in ("抽取特征数据", "自动抽取特征数据参数设置") for v in self.other),
            "未确认特性曲线已保存",
        )
        self.click_item(w, self.control("OK", (43,), items))

    def auto_begin(self):
        w, items = self.dialog(["自动抽取特征数据参数设置"])
        self.click_item(w, self.control("开始", (43,), items))

    def pick_menu(self, caption):
        hits = []
        for w in self.other:
            if w["klass"].startswith("Qt5QWindowPopup") and w["enabled"]:
                for node in read_nodes(w["hwnd"], self.pid, self.started):
                    if (
                        node[0].count(".") == 1
                        and node[1] == 12
                        and node[7] == caption
                        and not node[2] & 0x8001
                    ):
                        hits.append((w, node))
        _require(len(hits) == 1, "菜单未展开或不可用")
        w, node = hits[0]
        menu = [
            v
            for v in read_nodes(w["hwnd"], self.pid, self.started)
            if v[0].count(".") == 1 and v[1] == 12 and v[7] and not v[2] & 0x8001
        ]
        submenu = len(self.other) == 1 and caption.startswith("GB_T ")
        index = next((i for i, v in enumerate(menu) if v[2] & 4), -1)
        steps = ([v[7] for v in menu].index(caption) - index) % len(menu)
        if index == -1 and steps == 0:
            steps = len(menu)
        for _ in range(steps):
            self.key(w, 0x28)
        time.sleep(0.08)
        selected = [
            v
            for v in read_nodes(w["hwnd"], self.pid, self.started)
            if v[1] == 12 and v[2] & 4 and v[0].count(".") == 1
        ]
        _require([v[7] for v in selected] == [caption], "菜单焦点不符")
        self.key(w, 0x27 if submenu else 0x0D)

    def combo(self, titles, slot, value):
        w, items = self.dialog(titles, 0)
        boxes = [c for c in items if c[1] == 46 and c[5] > 0 and not c[2] & 0x8000]
        _require(0 <= slot < len(boxes), "参数选择框不存在")
        c = boxes[slot]
        _require(not c[2] & 1, "当前参数框不可用")
        options = [v[7] for v in items if v[0].startswith(c[0] + ".") and v[1] == 34]
        _require(value and options.count(value) == 1, "选项不可用 " + str(value))
        if c[8] == value:
            return
        self._click(w, c[3] - w["client"][0] + c[5] - 10, c[4] - w["client"][1] + c[6] // 2)
        time.sleep(0.24)
        menus = [
            a
            for a in windows(self.pid)
            if a["visible"] and a["klass"].startswith("Qt5QWindowPopup") and a["enabled"]
        ]
        _require(len(menus) == 1, "没有展开预期参数列表")
        menu = menus[0]

        def menu_items():
            return [v for v in read_nodes(menu["hwnd"], self.pid, self.started) if v[1] == 34]

        _require([v[7] for v in menu_items()] == options, "展开的列表与参数不一致")
        self.key(menu, 0x24)
        for _ in range(options.index(value)):
            self.key(menu, 0x28)
        time.sleep(0.08)
        _require([v[7] for v in menu_items() if v[2] & 2] == [value], "待选项不符")
        self.key(menu, 0xD)
        time.sleep(0.16)
        values = [
            v[8]
            for v in read_nodes(w["hwnd"], self.pid, self.started, table_limit=0)
            if v[1] == 46 and v[5] > 0 and not v[2] & 0x8000
        ]
        _require(slot < len(values) and values[slot] == value, "选择参数后回读不匹配")

    def modeless(self, act, x=None, to=None):
        _require(
            len(self.other) == 1
            and self.main["enabled"]
            and self.other[0]["title"] in ("充放电时间测试", "抽取特征数据")
            and self.other[0]["enabled"],
            "不符合可联动条件",
        )
        old = self.other
        try:
            self.other = []
            if act in ("pin", "left", "right"):
                self.press(act)
            else:
                self.graph(act, x, to)
        finally:
            self.other = old

    def custom_cmd(self, act):
        w, items = self.dialog(["自定义保存图片"])
        names = {
            "custom_apply": "应用",
            "custom_save": "保存图片",
            "custom_original": "原始时间",
            "custom_relative": "0.0s",
        }
        cells = [v for v in items if v[1] == 29]
        if act in ("custom_apply", "custom_save"):
            _require(len(cells) == 28 and any(cells[i][7] for i in (1, 8, 15, 22)), "需要先指定通道")
            lengths = [v[8] for v in items if v[1] == 42 and not v[2] & 32768]
            _require(
                len(lengths) == 5 and any(t.isdigit() and int(t) > 0 for t in lengths[1:]),
                "自定义图时长须满一秒",
            )
        pick = self.control(names[act], (43, 45), items)
        if pick[1] == 45:
            self._click(
                w, pick[3] + min(10, pick[5] // 2) - w["client"][0], pick[4] + pick[6] // 2 - w["client"][1]
            )
        else:
            self.click_item(w, pick)

    def drag(self, op, start, end):
        w = self.main
        _require(not self.other and op in ("drag_horizontal", "drag_vertical"), "需要单独的曲线窗口")
        self._ensure(w)
        _, _, ww, hh = w["client"]
        vertical = op == "drag_vertical"
        size = hh if vertical else ww
        low, high = (0.24, 0.83) if vertical else (0.14, 0.90)
        _require(
            all(type(x) is int and low * size < x < high * size for x in (start, end))
            and abs(end - start) >= 5,
            "拖动范围不在绘图区",
        )

        def point(n):
            return self._point(w, ww // 2, n) if vertical else self._point(w, n, hh // 2)

        self._send(w, 0x200, 0, point(start))
        self._send(w, 0x201, 1, point(start))
        for step in range(1, 6):
            time.sleep(0.032)
            self._send(w, 0x200, 1, point(start + (end - start) * step // 5))
        self._send(w, 0x202, 0, point(end))

    def press_dialog(self, title, caption):
        w, items = self.dialog([title], 0)
        self.click_item(w, self.control(caption, (43, 44, 45), items))

    def execute(self, op, parameters, previous):
        from tksave import commit, unique_name, cancel

        _require(op in commands(), "未开放的同控操作")
        if op == "observe":
            return
        a = parameters
        x, to, channel, option = (a.get(k) for k in ("x", "to", "channel", "option"))

        def number():
            _require(channel is not None, "请指定通道")
            return self.r.select([channel])[0].number

        import tkpq

        if op in tkpq.COMMANDS:
            return tkpq.execute(self, op, a, previous)
        if op in ("pss", "time_constant", "load_rejection", "voltage_build", "deexcitation") and (
            previous.get("pins") or any(k.get("ms") for k in previous.get("intervals", {}).values())
        ):
            return dict(
                unavailable="带游标的长期监测样本上曾发生异常退出或无效值，本版仅开放无游标表单，未提交计算"
            )
        import tkforms

        if op in tkforms.COMMANDS:
            return tkforms.execute(self, op, a, previous)
        if op in tkforms.TYPES and channel is not None:
            self.choose(number())
            return dict(method="select_channel_and_verify_display_type", channel=channel)
        if op in NAMES:
            self.button(op)
        elif op in ANALYSIS_MENUS:
            self.pick_menu(ANALYSIS_MENUS[op])
        elif op == "select_channel":
            self.choose(number())
        elif op in ("pin", "left", "right", "show_cursor", "move_cursor", "zoom"):
            if self.other:
                self.modeless(op, x, to)
            elif op in ("pin", "left", "right"):
                self.press(op)
            else:
                self.graph(op, x, to)
        elif op in ("amplify", "reduce", "raise_curve", "lower_curve", "exit_pan"):
            self.press(op)
        elif op in ("expand", "compress"):
            self.button("stretch_wave" if op == "expand" else "compress_wave")
        elif op in ("pan_left", "pan_right"):
            self.button("horizontal_pan")
            time.sleep(0.15)
            self.refresh()
            _require(not self.other, "未能切换到实时平移")
            center = self.main["client"][2] // 2
            self.drag(
                "drag_horizontal", center, center + (-1 if op == "pan_left" else 1) * max(6, center // 20)
            )
            time.sleep(0.1)
            self.refresh()
            self.press("exit_pan")
        elif op in ("drag_vertical", "drag_horizontal"):
            self.drag(op, x, to)
        elif op in ("truecolor", "monochrome", "accept_color"):
            self.modal(op)
        elif op in SELECTIONS or op.startswith("wizard_"):
            self.wizard(op)
        elif op == "save_as_shown":
            _require(previous.get("save_as"), "请先观察保存窗口")
            from tksave import save_details

            dest = save_details(self)[-1]
            _require(dest.name == previous["save_as"], "保存文件名已变化")
            return str(commit(self, dest.suffix.lower()))
        elif op == "acknowledge_save":
            self.ok()
        elif op == "fresh_name":
            return unique_name(self).name
        elif op == "cancel_save":
            cancel(self)
        elif op == "close_wizard":
            self.close_wizard()
        elif op == "cancel_dialog":
            self.cancel_form()
        elif op == "analysis_close":
            self.close_dialog()
        elif op == "menu_cancel":
            self.menu_cancel()
        elif op in ("time_by_day", "time_by_hour"):
            self.press_dialog("时间段极值分析", "天" if op == "time_by_day" else "小时")
        elif op == "custom_select":
            self.custom_cell(int(option or 1) - 1)
            time.sleep(0.24)
            self.refresh()
            self.custom_pick(number())
        elif op.startswith("custom_"):
            self.custom_cmd(op)
        elif op.startswith("extract_"):
            self.extract_cmd(op)
        elif op == "auto_begin":
            self.auto_begin()
        elif op == "feature_ok":
            self.feature_ok()
        elif op in ("auto_x", "auto_y"):
            self.combo(["自动抽取特征数据参数设置"], int(op == "auto_y"), self.r.channels[number() - 1].name)
        elif op in ("storage_per_unit", "storage_actual"):
            w, items = self.dialog(
                ("充放电时间测试", "充电状态有功功率控制测试", "放电状态有功功率控制测试"), 0
            )
            self.press_dialog(w["title"], "标幺值" if op == "storage_per_unit" else "有名值")
        elif op == "range_duration":
            self.duration(option)
        elif op == "range_start":
            self.range_start(option)
        elif op == "range_cursors":
            self.range_cursors(previous, option or "RG")
        elif op == "range_apply":
            self.press_dialog("波形显示时间段选择", "确定")
        elif op == "pick_hidden":
            self.hidden_pick(number())
        elif op == "accept_hidden":
            self.press_dialog("显示隐藏的曲线", "确定")
        else:
            raise ValueError("当前命令尚未实现")

    def hidden_pick(self, number):
        w, items = self.dialog(["显示隐藏的曲线"])
        target = self.r.channels[number - 1].name
        choices = [v for v in items if v[1] == 34]
        names = [v[7] for v in choices]
        _require(names.count(target) == 1, "未在隐藏曲线列表中找到唯一通道")
        c = choices[names.index(target)]
        if c[2] & 0x8000:
            self.key(w, 0x24)
            for _ in range(names.index(target)):
                self.key(w, 0x28)
            time.sleep(0.13)
            w, items = self.dialog(["显示隐藏的曲线"])
            c = self.control(target, (34,), items)
        ax, ay = w["client"][:2]
        self._click(w, c[3] + 10 - ax, c[4] + c[6] // 2 - ay)

    def duration(self, milliseconds):
        _require(
            isinstance(milliseconds, str) and re.fullmatch(r"[0-9]{1,10}", milliseconds), "时长单位是整数毫秒"
        )
        ms = int(milliseconds)
        _require(100 <= ms <= self.r.duration_ms, "时长超出当前记录或小于 100 毫秒")
        w, items = self.dialog(["波形显示时间段选择"])
        edits = [v for v in items if v[1] == 42 and v[5] > 0 and not v[2] & 0x8001]
        _require(
            len(edits) == 6 and any(v[1] == 44 and v[7] == "指定时间范围" and v[2] & 16 for v in items),
            "请打开指定时间范围",
        )
        seconds, fraction = divmod(ms, 1000)
        minutes, sec = divmod(seconds, 60)
        hours, minute = divmod(minutes, 60)
        days, hour = divmod(hours, 24)
        for node, num in zip(edits[1:], (days, hour, minute, sec, fraction)):
            if node[8] == str(num):
                continue
            self.click_item(w, node)
            self.key(w, 0x23)
            for _ in range(len(node[8])):
                self.key(w, 0x08)
            for c in str(num):
                self.key(w, ord(c))
            time.sleep(0.07)
            updated = next(v for v in read_nodes(w["hwnd"], self.pid, self.started) if v[0] == node[0])
            _require(updated[8].isdigit() and int(updated[8]) == num, "输入时长后回读不符 " + updated[8])

    def range_cursors(self, previous, pair):
        from tkview import visible_gap

        _require(previous.get("cursor_shown") and visible_gap(previous), "请先显示并固定一对不同位置的游标")
        _require(
            pair in ("RG", "RY", "YG") and (pair == "RG" or previous["pins"].get("yellow")),
            "选择 RG 或三游标的 RY、YG 区间",
        )
        name = "波形显示时间段选择"
        w, items = self.dialog([name], 0)
        group = self.control("指定时间范围", (44,), items)
        if group[2] & 16:
            self._click(w, group[3] + 13 - w["client"][0], group[4] + 13 - w["client"][1])
            time.sleep(0.22)
            w, items = self.dialog([name], 0)
            _require(not self.control("指定时间范围", (44,), items)[2] & 16, "无法切换到游标尺范围")
        caption = "采用游标尺位置(" + {"RG": "红绿", "RY": "红黄", "YG": "黄绿"}[pair] + ")"
        radio = self.control(caption, (45,), items)
        if not radio[2] & 16:
            self._click(w, radio[3] + 10 - w["client"][0], radio[4] + radio[6] // 2 - w["client"][1])

    def range_start(self, stamp):
        from datetime import datetime, timedelta

        _require(
            isinstance(stamp, str)
            and re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", stamp or ""),
            "起始时刻使用 YYYY/MM/DD HH:MM:SS",
        )
        req = datetime.strptime(stamp, "%Y/%m/%d %H:%M:%S")
        _require(
            self.r.origin.replace(microsecond=0)
            <= req
            < self.r.origin + timedelta(milliseconds=self.r.duration_ms),
            "起点超出记录",
        )
        w, items = self.dialog(["波形显示时间段选择"])
        changes = [v for v in items if v[1] == 42 and v[5] > 0 and not v[2] & 0x8001]
        _require(
            len(changes) == 6 and any(v[1] == 44 and v[7] == "指定时间范围" and v[2] & 16 for v in items),
            "请打开指定时间范围",
        )
        dst = changes[0]
        old = datetime.strptime(dst[8], "%Y/%m/%d %H:%M:%S")
        self._click(w, dst[3] + 7 - w["client"][0], dst[4] + dst[6] // 2 - w["client"][1])
        for i, (a, b) in enumerate(zip(old.timetuple()[:6], req.timetuple()[:6])):
            if i:
                self.key(w, 9)
            _require(abs(a - b) <= 60, "日期跨度超出允许范围")
            for _ in range(abs(a - b)):
                self.key(w, 0x26 if a < b else 0x28)
        time.sleep(0.14)
        after = next(v[8] for v in read_nodes(w["hwnd"], self.pid, self.started) if v[0] == dst[0])
        _require(after == stamp, "指定起点未生效，当前 " + after)
