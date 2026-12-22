"""Regression tests on invented metadata and tables only. Never launches the replay application."""

import unittest
from types import SimpleNamespace
import tkpq, tkbridge, tkforms, tkdock, tkactions
from tkoffline import RecordError


class ControlChecks(unittest.TestCase):
    def test_table_sentinel(self):
        v = dict(
            dialog="U - 甩负荷",
            traditional_form={"channel": "U", "kind": "甩负荷"},
            tables=[
                dict(
                    columns=["分析项目", "单位", "分析结果"],
                    rows=[["总分析时间", "s", "3.0"], ["峰值", "kV", "-2147483648"]],
                )
            ],
        )
        x = tkbridge.analysis_summary(v)
        self.assertTrue(x["invalid"])
        self.assertFalse(x["rows"])
        self.assertTrue(x["tables"])
        v["tables"][0]["rows"][1][2] = "2.0"
        self.assertEqual(len(tkbridge.analysis_summary(v)["rows"]), 2)

    def test_no_default_limit_is_data(self):
        v = dict(
            dialog="计算电压偏差统计数据",
            fields={},
            tables=[
                dict(
                    columns=["额定", "单位", "a", "b", "c", "d", "e", "f"],
                    rows=[["-----", "-----", "7", "-3", "-----", "-----", "-----", "-----"]],
                )
            ],
        )
        self.assertFalse(tkpq.summary(v, [])["values_present"])
        v["dialog"] = "谐波信息统计"
        v["tables"] = [dict(columns=[], rows=[]), dict(columns=[], rows=[["2次", "1.2"] + [""] * 9])]
        self.assertFalse(tkpq.summary(v, [])["values_present"])

    def test_deviation_requires_results_and_phase(self):
        row = ["1.0", "kV"] + ["-----"] * 6
        v = dict(
            dialog=tkpq.VOLT,
            fields={},
            tables=[
                dict(
                    columns=[
                        "额定值",
                        "单位",
                        "正偏最大值",
                        "负偏最大值",
                        "绝对值之和",
                        "超限率(%)",
                        "95%大值",
                        "平均值",
                    ],
                    rows=[["-----", "-----", "7", "-3", "-----", "-----", "-----", "-----"], row],
                )
            ],
        )

        def headers(*args):
            return [["", 26, 0, 0, 0, 0, 0, x, ""] for x in args]

        h = headers("限值", "U")
        self.assertFalse(tkpq.summary(v, h)["values_present"])
        row[2:] = ["1", "0", "1", "0", "1", "1"]
        self.assertFalse(tkpq.summary(v, [])["values_present"])
        self.assertFalse(tkpq.summary(v, headers("限值", "A", "B"))["values_present"])
        info = tkpq.summary(v, h)
        self.assertEqual(info["rows"], [row])
        self.assertEqual(info["phase"], "U")
        row[-1] = "-2147483648"
        self.assertFalse(tkpq.summary(v, h)["values_present"])

    def test_reactive(self):
        base = {
            "title": tkforms.REACTIVE18,
            "rows": [],
            "options": [
                dict(value="Active", options=["Active"]),
                dict(value="Reactive", options=["Reactive"]),
            ],
            "tables": [
                dict(
                    columns=["日期时间", "Active(MW)", "Reactive(Mvar)"],
                    partial=False,
                    rows=[["2001-01-02 09:30:00.100", "3", "-4"], ["2001-01-02 09:30:00.300", "6", "-----"]],
                )
            ],
        }
        tkforms.results(base)
        self.assertEqual(len(base["rows"]), 1)
        self.assertEqual(base["rows"][0]["Reactive(Mvar)"], "-4")
        self.assertFalse(
            tkforms.available(tkforms.POWER18[0], [dict(value="请选择", options=["请选择"])])["reference"][
                "offered"
            ]
        )

    def test_harmonic_channels(self):
        tabs = [
            dict(
                columns=["band", "起始时刻", "time", "power"],
                rows=[["low", "2001/01/02 09:30:00", "01:00", "0"]],
            ),
            dict(
                columns=["h"] * 8,
                rows=[
                    ["n", "limit", "IA电流谐波子群", "", "IB电流谐波子群", "", "IC电流谐波子群", ""],
                    [""] * 8,
                ],
            ),
            dict(
                columns=["x"] * 8,
                rows=[
                    ["基波", "-----", "10", "100", "20", "100", "30", "100"],
                    ["2", "8", "", "", "", "", "", ""],
                ],
            ),
        ]
        periods, data = tkpq.svg_rows(tabs)
        self.assertEqual(len(periods), 1)
        self.assertEqual(len(data), 1)
        self.assertIsNone(data[0]["limit_a"])
        self.assertEqual(data[0]["IC"]["amps"], 30)
        self.assertEqual(tkpq.component_title("current_inter", "谐波测量值"), "电流间谐波")
        self.assertEqual(tkpq.component_title("voltage", "谐波信息统计"), "电压谐波子群")

    def test_window_identity(self):
        rec = SimpleNamespace(channels=[SimpleNamespace(name="Phase")])
        self.assertIsNone(tkactions.traditional_title("Other - 阶跃响应", rec))
        self.assertEqual(tkactions.traditional_title("Phase - 阶跃响应", rec)["channel"], "Phase")
        self.assertIsNone(tkactions.traditional_title("Phase - 联机", rec))

    def test_sample_completeness(self):
        self.assertIsNone(tkdock.session_focus({}, [])["focus_observed"])
        event = dict(
            number=1,
            interaction=dict(verified_input_desktop=True, samples=13, tksoft_observed_foreground=False),
        )
        launch = dict(
            startup_observation=dict(samples=10, verified_input_desktop=True, tksoft_observed_foreground=True)
        )
        x = tkdock.session_focus(launch, [event])
        self.assertTrue(x["focus_observed"])
        self.assertEqual(x["input_observations"], 23)
        self.assertFalse(x["sends_desktop_input"])

    def test_dates(self):
        a, b = tkpq.dates("2001/01/02 01:00:00", "2001/01/02 01:00:03")
        self.assertEqual((b - a).seconds, 3)
        for end in ("2001/01/02 01:00:02", "2001/01/03 11:00:00", "bad", ""):
            with self.assertRaises(RecordError):
                tkpq.dates("2001/01/02 01:00:00", end)

    def test_name_bounds(self):
        for name in ("CON", "a/b", "a.b", "../a", "aux", "x:y", " leading", "trail ", "Lpt1", "*"):
            with self.assertRaises(RecordError):
                tkpq.safe_name(name)
        for s in ("NaN", "inf", "-2147483648", "---", "1e309", ""):
            self.assertIsNone(tkpq.decimal(s))

    def test_program_commands(self):
        commands = tkactions.commands()
        self.assertEqual(len(commands), len(set(commands)))
        self.assertTrue(tkpq.COMMANDS.issubset(commands))
        self.assertTrue(tkforms.COMMANDS.issubset(commands))
        self.assertTrue({"run_command", "arbitrary_key", "delete", "online", "device"}.isdisjoint(commands))
        self.assertTrue({"wizard_export", "close_wizard", "storage_measured"}.isdisjoint(tkpq.ALLOWED))


if __name__ == "__main__":
    unittest.main()
