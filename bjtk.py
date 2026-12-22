"""Direct Python entry point. A registered MCP client is optional."""

from __future__ import annotations
import argparse, json
from pathlib import Path
import tkops, tkprogram, tkbackground
from tkstore import read_json, Repository


def repository(settings=None):
    path = Path(settings) if settings else Path(__file__).with_name("paths.json")
    cfg = read_json(path)
    return Repository(*(Path(cfg[k]) for k in ("input", "output", "jobs")))


def files(settings=None):
    """Return the catalog keys for paired recordings in the configured input folder."""
    return [row["file"] for row in repository(settings).catalog() if row["paired"]]


def quality(
    file,
    analysis="info",
    *,
    channel=None,
    period=None,
    x=None,
    component=None,
    power_bin=None,
    sequence=None,
    start=None,
    end=None,
    settings=None,
):
    """Return v12 information or an installed application's power-quality table."""
    import tkpq

    return tkpq.run(
        repository(settings), file, analysis, channel, period, x, component, power_bin, sequence, start, end
    )


class Replay:
    def __init__(self, file, settings=None):
        self.repo = repository(settings)
        self.info = self.repo.open(file)
        self.id = self.info["record_id"]

    @property
    def recording(self):
        """Return a checked snapshot of the selected paired files."""
        return self.repo.record(self.id)

    def points(self, times, channels=None):
        return tkops.getpoints(self.recording, times, channels)

    def window(self, start, end, channels=None):
        return tkops.sample_window(self.recording, start, end, channels)

    def statistics(self, channels=None, start=0, end=None):
        return tkops.statistics(self.recording, start, end, channels)

    def crossings(self, channel, threshold, **options):
        return tkops.crossings(self.recording, channel, threshold, **options)

    def convert(self, channel, times, mode, factor):
        return tkbackground.converted(self.recording, channel, times, mode, factor)

    def segments(self, channels, segment_ms, start=0, end=None):
        return tkbackground.segment_statistics(self.recording, channels, segment_ms, start, end)

    def step_response(self, channel, trigger, baseline, target, **options):
        return tkbackground.response(self.recording, channel, trigger, baseline, target, **options)

    def event_windows(self, channel, threshold, **options):
        return tkbackground.event_windows(self.recording, channel, threshold, **options)

    def export(self, format="csv", channels=None, start=0, end=None, *, nominal_hz=50):
        """Independent data export. No vendor executable is started."""
        return self.repo.export(self.id, start, end, channels, format, nominal_hz)

    def plot(self, channels, start=0, end=None, **options):
        """Independent SVG. For an original vendor BMP, use run()."""
        return tkbackground.plot(self.repo, self.id, channels, start, end, **options)

    def history(self, limit=10):
        return tkprogram.NativeJobs(self.repo).history(self.id, limit)

    def cursors(self, channel, red, green, yellow=None):
        """Exact stored samples. Does not start a Windows program."""
        return tkops.cursors(self.repo.record(self.id), red, green, [channel], yellow)

    def run(self, channel, red=None, green=None, yellow=None, *, outputs=None, interval="full"):
        """Open TKSoft, verify the selected channel and cursors, export and close."""
        return tkprogram.run(self.repo, self.id, channel, red, green, yellow, outputs, interval)

    def reactive_extraction(self, active, reactive, red, yellow, green):
        """TKSoft 2018 reactive test. The vendor uses the red-yellow interval."""
        return tkprogram.reactive_extraction(self.repo, self.id, active, reactive, red, yellow, green)

    def controls(self, channel=None):
        return Controls(self, channel)


class Controls:
    """Context manager for code-driven menus. Inspect 'view' after each action."""

    def __init__(self, replay, channel):
        self.replay = replay
        self.channel = channel
        self.job = None
        self.event = None
        self.finish = None

    def __enter__(self):
        opened = tkprogram.begin(self.replay.repo, self.replay.id, self.channel)
        self.job = opened["job_id"]
        self.event = opened["event"]
        return self

    @property
    def view(self):
        return self.event["snapshot"]

    def step(self, operation, **params):
        self.event = tkprogram.interact(self.replay.repo, self.job, operation, self.event["number"], **params)
        return self.view

    def observe(self):
        self.event = tkprogram.interact(self.replay.repo, self.job, "observe")
        return self.view

    def analysis(self, observation=None):
        return tkprogram.NativeJobs(self.replay.repo).analysis(self.job, observation)

    def status(self):
        return tkprogram.NativeJobs(self.replay.repo).status(self.job)

    def readback(self, observation=None, channels=None):
        return tkprogram.NativeJobs(self.replay.repo).readback(self.job, observation, channels)

    def collect(self, filename):
        return tkprogram.NativeJobs(self.replay.repo).collect(self.job, filename)

    def __exit__(self, *args):
        self.finish = tkprogram.cleanup(self.replay.repo, self.job)
        if not self.finish.get("closed") and not args[0]:
            raise RuntimeError("对话框未关闭，保留回放任务 " + self.job)


def main():
    p = argparse.ArgumentParser(description="北京同控离线调用。不传文件时列出配对录波。")
    p.add_argument("file", nargs="?")
    p.add_argument("--settings", type=Path)
    p.add_argument("--channel", help="通道名或从 1 开始的编号")
    p.add_argument("--red")
    p.add_argument("--green")
    p.add_argument("--yellow")
    p.add_argument("--raw", action="store_true", help="只取原始游标样点")
    p.add_argument("--outputs", nargs="+", choices=tkprogram.OUTPUTS, default=["bmp"])
    p.add_argument("--interval", choices=["full", "cursors", "window"], default="full")
    args = p.parse_args()
    if not args.file:
        out = files(args.settings)
    else:
        rec = Replay(args.file, args.settings)
        if not args.channel:
            out = rec.info
        else:
            channel = int(args.channel) if args.channel.isdecimal() else args.channel
            flags = (channel, args.red, args.green, args.yellow)
            if args.raw:
                if not (args.red and args.green):
                    p.error("--raw 需要 --red 和 --green")
                out = rec.cursors(*flags)
            else:
                out = rec.run(*flags, outputs=args.outputs, interval=args.interval)
    print(json.dumps(out, ensure_ascii=False, allow_nan=False, indent=2))
    if isinstance(out, dict) and (
        "ready" in out and (not out["ready"] or not out.get("finish", {}).get("closed"))
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
