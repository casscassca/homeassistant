#!/usr/bin/env python3
"""Set a lighting effect on both Permanent Outdoor Lights H1 strands.

Usage:
  python3 aqara_effect.py <effect_id>        built-in Aqara effect (startEffect)
  python3 aqara_effect.py static <preset>   static, non-moving color pattern
                                            (previewEffect), e.g.
                                            christmas_static, candy_cane_static

Sends AqaraLighting cluster (0x115FFC0F) commands to Matter nodes 3 (upper
strand) and 13 (lower strand), endpoint 1. Never writes any attributes.
"""
from __future__ import annotations

import asyncio
import base64
import sys
import uuid

URLS = ("ws://127.0.0.1:5580/ws", "ws://matter-server:5580/ws")
NODES = (3, 13)
ENDPOINT_ID = 1
CLUSTER_ID = 291503119  # 0x115FFC0F AqaraLighting
CONNECT_TIMEOUT = 5
REPLY_TIMEOUT = 20


# Static pattern colors. XY colors are CIE x/y scaled to 0-65535 (sRGB).
RED = ("xy", 41943, 21627)  # #ff0000
GREEN = ("xy", 19661, 39322)  # #00ff00
WHITE = ("xy", 20495, 21563)  # #ffffff
WARM_WHITE = ("xy", 28588, 26613)  # 3000 K (same as Reset to white lights)

# Static presets: colors that repeat light by light along the strand and do
# not move (SegmentStaticEffect, UnitLoop pattern, one light per color).
STATIC_PRESETS: dict[str, list[tuple]] = {
    "christmas_static": [RED, GREEN, WARM_WHITE],
    "candy_cane_static": [RED, WHITE],
}


def cbor_uint(major: int, value: int) -> bytes:
    head = major << 5
    if value < 24:
        return bytes([head | value])
    if value < 0x100:
        return bytes([head | 24, value])
    if value < 0x10000:
        return bytes([head | 25]) + value.to_bytes(2, "big")
    return bytes([head | 26]) + value.to_bytes(4, "big")


def encode_static_pattern(colors: list[tuple]) -> bytes:
    """EffectData for a static repeating pattern (header 01 00 + CBOR map).

    {0: 3 (SegmentStaticEffect), 1: 1 (UnitLoop), 15: n, 16: [{9: 1, color}]}
    """
    n = len(colors)
    out = bytes([0x01, 0x00])  # ProtocolVersion 0x01, Flags 0x00
    out += cbor_uint(5, 4)  # map of 4
    out += cbor_uint(0, 0) + cbor_uint(0, 3)  # ActionType: SegmentStaticEffect
    out += cbor_uint(0, 1) + cbor_uint(0, 1)  # SegmentPattern: UnitLoop
    out += cbor_uint(0, 15) + cbor_uint(0, n)  # SegmentCount
    out += cbor_uint(0, 16) + cbor_uint(4, n)  # SegmentList
    for color in colors:
        out += cbor_uint(5, 2)  # map of 2
        out += cbor_uint(0, 9) + cbor_uint(0, 1)  # LedGridCount: 1
        if color[0] == "ct":
            out += cbor_uint(0, 3) + cbor_uint(0, color[1])  # ColorTemp
        else:
            xy = (color[1] << 16) | color[2]
            out += cbor_uint(0, 4) + cbor_uint(0, xy)  # ColorXY
    return out


def parse_args(argv: list[str]) -> tuple[str, object]:
    usage = "usage: aqara_effect.py <effect_id> | aqara_effect.py static <preset>"
    if len(argv) == 2 and argv[1].strip().isdigit():
        return "startEffect", {"effectId": int(argv[1].strip())}
    if len(argv) == 3 and argv[1].strip() == "static":
        preset = argv[2].strip()
        if preset not in STATIC_PRESETS:
            raise SystemExit(f"unknown static preset {preset!r}; " + usage)
        data = encode_static_pattern(STATIC_PRESETS[preset])
        return "previewEffect", {"effectData": base64.b64encode(data).decode()}
    raise SystemExit(usage)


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


async def send_effect(
    ws: aiohttp.ClientWebSocketResponse,
    node_id: int,
    command_name: str,
    payload: dict,
) -> object:
    message_id = uuid.uuid4().hex
    await ws.send_json(
        {
            "message_id": message_id,
            "command": "device_command",
            "args": {
                "node_id": node_id,
                "endpoint_id": ENDPOINT_ID,
                "cluster_id": CLUSTER_ID,
                "command_name": command_name,
                "payload": payload,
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
        result = msg["result"]
        # Command responses carry a Lighting status code (tag 0); 0 is Success.
        if isinstance(result, dict):
            status = result.get("status", result.get("0"))
            if status not in (None, 0):
                raise RuntimeError(f"node {node_id}: {command_name} status {status}")
        return result


async def main(command_name: str, payload: dict, label: str) -> int:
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
                    result = await send_effect(ws, node_id, command_name, payload)
                    print(
                        f"aqara_effect: {label} ({command_name}) sent to node {node_id}: {result!r}"
                    )
                except Exception as err:
                    failures.append(f"node {node_id}: {err!r}")
    for failure in failures:
        print(f"aqara_effect: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    COMMAND_NAME, PAYLOAD = parse_args(sys.argv)
    import aiohttp

    sys.exit(asyncio.run(main(COMMAND_NAME, PAYLOAD, " ".join(sys.argv[1:]))))
