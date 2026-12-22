"""Exercise the real MCP server over stdio using generated data only."""

import asyncio
import argparse
from pathlib import Path
from tkclient import session, invoke
from test_synthetic import setup


async def run(parent):
    async with session(setup(parent)) as (client, init):
        tools = {t.name for t in (await client.list_tools()).tools}
        assert {"tk_list", "tk_open", "tk_cursors", "tk_native_run", "tk_native_step", "tk_export"} <= tools
        assert len(tools) == 31 and {"tk_native_quality", "tk_native_reactive"} <= tools
        resources = (await client.list_resources()).resources
        assert len(resources) == 2
        for item in resources:
            assert len((await client.read_resource(item.uri)).contents[0].text) > 200
        caps = await invoke(client, "tk_native_commands", {})
        assert caps["count"] == len(set(caps["operations"])) == 172
        assert (await invoke(client, "tk_capabilities", {}))["version"] == "2.1.0"
        assert "tk_native_action" not in tools and "tk_native_start" not in tools
        cat = await invoke(client, "tk_list", {})
        for item in cat["files"]:
            rec = await invoke(client, "tk_open", {"file": item["file"]})
            args = dict(record_id=rec["record_id"], channels=[1, 2])
            read = await invoke(client, "tk_cursors", dict(args, red=0, green=0.01))
            assert read["green_minus_red_ms"] == 10
            inputs = [
                ("tk_convert", dict(channel=1, times=[0], mode="pu", factor=10.0), "points"),
                ("tk_segments", dict(channels=[1], segment_ms=100), "segments"),
                ("tk_event_windows", dict(channel=1, threshold=0.0), "events"),
                ("tk_step_response", dict(channel=1, trigger=0, baseline=-15.5, target=84.5), "upper_hit"),
                ("tk_plot", dict(channels=[1], red=0.01, green=0.20), "path"),
            ]
            for tool, params, field in inputs:
                data = await invoke(client, tool, dict(params, record_id=rec["record_id"]))
                assert data[field] and data["source"] == "tk2_independent"
            for fmt in ("xlsx", "comtrade"):
                out = await invoke(client, "tk_export", dict(args, format=fmt))
                assert out["rows"] == 128
            response = await client.call_tool("tk_cursors", dict(args, red=0, green=0.015))
            assert response.isError
        assert len(cat["files"]) == 2
        print(
            init.protocolVersion,
            len(tools),
            "tools",
            len(resources),
            "resources",
            caps["count"],
            "commands",
            "PASS",
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--work", required=True, type=Path)
    asyncio.run(run(p.parse_args().work.absolute()))
