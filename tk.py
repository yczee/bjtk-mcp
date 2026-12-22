"""Command-line entry point for offline TK2 long-monitor records."""

from pathlib import Path
import argparse
import json
import sys
from tkoffline import Recording, RecordError


def parser():
    p = argparse.ArgumentParser(description="同控长期监测文件离线读数。不会操作同控窗口或连接设备。")
    p.add_argument("record", type=Path, help="与同名 tkcfg 配套的 tk2")
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("info", help="检查配对并列出通道、单位和时基")
    point = sub.add_parser("point", help="按起点后的秒数读取一个实际样点")
    point.add_argument("seconds")
    pair = sub.add_parser("cursors", help="读取两个数据游标，时间差和幅值差均为绿减红")
    pair.add_argument("red")
    pair.add_argument("green")
    csv = sub.add_parser("csv", help="导出区间 CSV，含起点，不含终点，不覆盖")
    csv.add_argument("start")
    csv.add_argument("end")
    csv.add_argument("output", type=Path)
    for cmd in (point, pair, csv):
        g = cmd.add_mutually_exclusive_group()
        g.add_argument("--channel", type=int, nargs="+", help="一个或多个通道编号，从 1 开始")
        g.add_argument("--name", nargs="+", help="一个或多个精确通道名")
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        r = Recording(a.record)
        channels = getattr(a, "channel", None) or getattr(a, "name", None)
        if a.action == "info":
            result = r.metadata()
        elif a.action == "point":
            result = r.point(a.seconds, channels)
        elif a.action == "cursors":
            result = r.cursors(a.red, a.green, channels)
        elif a.action == "csv":
            result = r.export_csv(a.output, a.start, a.end, channels)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except (OSError, RecordError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
