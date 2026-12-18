#!/usr/bin/env python3
"""Start a built-in Aqara lighting effect on both Permanent Outdoor Lights H1 strands.

Usage: python3 aqara_effect.py <effect_id>

Sends the AqaraLighting cluster (0x115FFC0F) command startEffect to Matter
nodes 3 (upper strand) and 13 (lower strand), endpoint 1. Never writes any
attributes.
"""
from __future__ import annotations

import asyncio
import sys
import uuid

URLS = ("ws://127.0.0.1:5580/ws", "ws://matter-server:5580/ws")
NODES = (3, 13)
ENDPOINT_ID = 1
CLUSTER_ID = 291503119  # 0x115FFC0F AqaraLighting
CONNECT_TIMEOUT = 5
REPLY_TIMEOUT = 20


def parse_effect_id(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[1].strip().isdigit():
        raise SystemExit("usage: aqara_effect.py <effect_id>")
    return int(argv[1].strip())


async def connect(session: aiohttp.ClientSession) -> aiohttp.ClientWebSocketResponse:
    errors = []
    for url in URLS:
        try:
            ws = await session.ws_connect(
                url,
                timeout=aiohttp.ClientWSTimeout(ws_close=CONNECT_TIMEOUT),
                max_msg_size=0,
            )
        except Exception as err:  # connection refused, DNS failure, timeout
            errors.append(f"{url}: {err!r}")
            continue
        # The server greets each client with a ServerInfoMessage.
        try:
            await asyncio.wait_for(ws.receive(), CONNECT_TIMEOUT)
        except Exception:
            pass
        return ws
    raise ConnectionError("; ".join(errors))


async def start_effect(
    ws: aiohttp.ClientWebSocketResponse, node_id: int, effect_id: int
) -> None:
    message_id = uuid.uuid4().hex
    await ws.send_json(
        {
            "message_id": message_id,
            "command": "device_command",
            "args": {
                "node_id": node_id,
                "endpoint_id": ENDPOINT_ID,
                "cluster_id": CLUSTER_ID,
                "command_name": "startEffect",
                "payload": {"effectId": effect_id},
            },
        }
    )
    while True:
        msg = await asyncio.wait_for(ws.receive_json(), REPLY_TIMEOUT)
        if not isinstance(msg, dict) or msg.get("message_id") != message_id:
            continue
        if msg.get("error_code") is not None or "result" not in msg:
            raise RuntimeError(
                f"node {node_id}: {msg.get('error_code')} {msg.get('details')}"
            )
        return


async def main(effect_id: int) -> int:
    timeout = aiohttp.ClientTimeout(total=60)
    failures = []
    async with aiohttp.ClientSession(timeout=timeout) as session:
        try:
            ws = await connect(session)
        except Exception as err:
            print(f"aqara_effect: cannot reach Matter server: {err}", file=sys.stderr)
            return 1
        async with ws:
            for node_id in NODES:
                try:
                    await start_effect(ws, node_id, effect_id)
                    print(f"aqara_effect: effect {effect_id} started on node {node_id}")
                except Exception as err:
                    failures.append(f"node {node_id}: {err!r}")
    for failure in failures:
        print(f"aqara_effect: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    EFFECT_ID = parse_effect_id(sys.argv)
    import aiohttp

    sys.exit(asyncio.run(main(EFFECT_ID)))
