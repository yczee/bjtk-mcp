"""Minimal one-session MCP client for a local terminal. Only connects to the packaged server."""

from __future__ import annotations
import argparse, asyncio, json, site, sys
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if (ROOT / "vendor").is_dir():
    site.addsitedir(str(ROOT / "vendor"))
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@asynccontextmanager
async def session(settings=None):
    args = ["-B", "-s", "-X", "utf8", str(ROOT / "tkserver.py")]
    if settings:
        args.extend(["--settings", str(settings)])
    server = StdioServerParameters(command=sys.executable, args=args, cwd=str(ROOT))
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as client:
            init = await client.initialize()
            yield client, init


async def invoke(client, tool, parameters):
    result = await client.call_tool(tool, parameters)
    if result.isError:
        raise ValueError(" ".join(getattr(x, "text", "") for x in result.content))
    if result.structuredContent is None:
        raise RuntimeError("服务器没有返回结构化结果")
    return result.structuredContent


async def run(options):
    async with session() as (c, init):
        if options.tool == "list-tools":
            return dict(
                protocol=init.protocolVersion,
                server=init.serverInfo.name,
                tools=[t.name for t in (await c.list_tools()).tools],
            )
        args = json.loads(options.arguments)
        if options.file and options.tool == "tk_native_quality":
            args["file"] = options.file
        elif options.file:
            opened = await invoke(c, "tk_open", {"file": options.file})
            if options.tool == "tk_open":
                return opened
            args["record_id"] = opened["record_id"]
        result = await invoke(c, options.tool, args)
        if options.tool == "tk_native_begin" or (options.tool == "tk_native_run" and args.get("keep_open")):
            # SDK for Windows releases its process tree as the stdio session closes.
            # Keep this specific session for the lifetime of its own replay.
            import tkvendor

            if "launch" in result:
                pid = result["launch"]["pid"]
            else:
                job = await invoke(c, "tk_native_status", {"job_id": result["job_id"]})
                pid = job["pid"]
            print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)
            while pid in await asyncio.to_thread(tkvendor.running):
                await asyncio.sleep(3)
            return None
        return result


def main():
    p = argparse.ArgumentParser(description="本机同控 MCP 客户端。配合 --file 在同一个会话内先校验录波。")
    p.add_argument("tool", nargs="?", default="list-tools")
    p.add_argument("arguments", nargs="?", default="{}", help="JSON 参数")
    p.add_argument("--file", help="tk_list 返回的相对路径")
    opts = p.parse_args()
    try:
        data = asyncio.run(run(opts))
        if data is not None:
            print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
    except Exception as e:
        while isinstance(e, BaseExceptionGroup):
            e = e.exceptions[0]
        print(str(e), file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
