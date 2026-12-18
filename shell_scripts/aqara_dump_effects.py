#!/usr/bin/env python3
"""Temporary read-only dump of Aqara built-in effects (attribute 1/291503119/5)."""
import asyncio, json, sys, uuid
import aiohttp

OUT = "/config/www/aqara_effects_dump.json"
URLS = ["ws://127.0.0.1:5580/ws", "ws://matter-server:5580/ws"]

async def run():
    out = {}
    timeout = aiohttp.ClientTimeout(total=40)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        ws = None
        for u in URLS:
            try:
                ws = await s.ws_connect(u, max_msg_size=0)
                out["url"] = u
                break
            except Exception as e:
                out.setdefault("connect_errors", []).append(f"{u}: {e!r}")
        if ws is None:
            return out
        async with ws:
            try:
                await asyncio.wait_for(ws.receive(), 10)
            except Exception:
                pass
            async def call(cmd, args):
                mid = uuid.uuid4().hex
                await ws.send_json({"message_id": mid, "command": cmd, "args": args})
                while True:
                    m = await asyncio.wait_for(ws.receive_json(), 25)
                    if isinstance(m, dict) and m.get("message_id") == mid:
                        return m
            for node in (3, 13):
                for attr in ("1/291503119/5", "1/291503119/6", "1/291503119/8"):
                    try:
                        out[f"{node}:{attr}"] = await call("read_attribute", {"node_id": node, "attribute_path": attr})
                    except Exception as e:
                        out[f"{node}:{attr}"] = {"error": repr(e)}
    return out

res = asyncio.run(run())
json.dump(res, open(OUT, "w"), indent=1, default=str)
