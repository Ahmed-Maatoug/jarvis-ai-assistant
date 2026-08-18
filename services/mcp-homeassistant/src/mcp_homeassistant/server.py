"""mcp-homeassistant — the physical world.

Home Assistant already speaks to Zigbee, Matter, Hue, TP-Link and the rest, so
Jarvis talks to Home Assistant rather than to twenty different protocols.

Configuration is two values in `.env`:

    HA_URL=http://homeassistant.local:8123
    HA_TOKEN=<long-lived access token>

The token comes from your HA profile page, right at the bottom. Without it the
tools still load and explain what is missing, so a half-configured setup
degrades to a clear message rather than a crash.
"""

from __future__ import annotations

import asyncio
import json
import os

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

app = Server("mcp-homeassistant")

HA_URL = (os.environ.get("HA_URL") or "").rstrip("/")
HA_TOKEN = os.environ.get("HA_TOKEN") or ""
TIMEOUT = 15.0

# Domains worth surfacing. HA exposes hundreds of entities, most of them
# diagnostic noise; listing everything buries the six lights you care about.
USEFUL_DOMAINS = (
    "light", "switch", "fan", "climate", "cover", "lock",
    "media_player", "sensor", "binary_sensor", "scene", "script", "vacuum",
)


def _configured() -> str | None:
    if not HA_URL or not HA_TOKEN:
        return (
            "Home Assistant is not configured. Set HA_URL and HA_TOKEN in "
            "C:/Users/thund/jarvis/.env, then restart Jarvis. The token is a "
            "long-lived access token from your Home Assistant profile page."
        )
    return None


async def _call(method: str, path: str, payload: dict | None = None) -> tuple[bool, object]:
    import httpx

    headers = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}
    url = f"{HA_URL}/api/{path.lstrip('/')}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            res = await client.request(method, url, headers=headers, json=payload)
        if res.status_code == 401:
            return False, "Home Assistant rejected the token (401). It may have expired."
        if res.status_code >= 400:
            return False, f"Home Assistant returned {res.status_code}: {res.text[:200]}"
        return True, res.json() if res.text else {}
    except Exception as exc:  # noqa: BLE001
        return False, f"Could not reach Home Assistant at {HA_URL}: {str(exc)[:160]}"


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="ha_devices",
            description=(
                "List the devices Home Assistant controls, with their current state. "
                "Filter by domain (light, switch, sensor, climate...) or by a word in "
                "the name. Read this before acting so you use real entity ids."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "domain": {"type": "string", "description": "e.g. light, switch, sensor"},
                    "search": {"type": "string", "description": "Match part of the name."},
                },
            },
        ),
        Tool(
            name="ha_control",
            description=(
                "Turn something on or off, or set its brightness, colour or temperature. "
                "Use the entity_id from ha_devices, e.g. light.living_room."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "entity_id": {"type": "string"},
                    "action": {
                        "type": "string",
                        "enum": ["turn_on", "turn_off", "toggle"],
                    },
                    "brightness_pct": {"type": "integer", "description": "0-100, lights only."},
                    "color_name": {"type": "string", "description": "e.g. warm white, red."},
                    "temperature": {"type": "number", "description": "Target temp, climate only."},
                },
                "required": ["entity_id", "action"],
            },
        ),
        Tool(
            name="ha_scene",
            description="Activate a scene or run a script by entity id.",
            inputSchema={
                "type": "object",
                "properties": {"entity_id": {"type": "string"}},
                "required": ["entity_id"],
            },
        ),
        Tool(
            name="ha_status",
            description="Check whether Home Assistant is reachable and configured.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "ha_status":
        if msg := _configured():
            return [TextContent(type="text", text=msg)]
        ok, data = await _call("GET", "config")
        if not ok:
            return [TextContent(type="text", text=str(data))]
        info = data if isinstance(data, dict) else {}
        return [
            TextContent(
                type="text",
                text=(
                    f"Connected to Home Assistant '{info.get('location_name', '?')}' "
                    f"(version {info.get('version', '?')}) at {HA_URL}."
                ),
            )
        ]

    if msg := _configured():
        return [TextContent(type="text", text=msg)]

    if name == "ha_devices":
        ok, data = await _call("GET", "states")
        if not ok:
            return [TextContent(type="text", text=str(data))]
        domain = (arguments.get("domain") or "").strip().lower()
        search = (arguments.get("search") or "").strip().lower()

        rows = []
        for ent in data if isinstance(data, list) else []:
            eid = ent.get("entity_id", "")
            dom = eid.split(".")[0]
            if domain and dom != domain:
                continue
            if not domain and dom not in USEFUL_DOMAINS:
                continue
            friendly = (ent.get("attributes") or {}).get("friendly_name", eid)
            if search and search not in friendly.lower() and search not in eid.lower():
                continue
            unit = (ent.get("attributes") or {}).get("unit_of_measurement", "")
            rows.append(f"{eid}  [{friendly}]  = {ent.get('state')}{unit}")

        text = "\n".join(sorted(rows)[:120]) or "(no matching devices)"
        return [TextContent(type="text", text=text)]

    if name == "ha_control":
        entity = arguments["entity_id"]
        domain = entity.split(".")[0]
        service = arguments["action"]
        payload: dict = {"entity_id": entity}
        if (pct := arguments.get("brightness_pct")) is not None:
            payload["brightness_pct"] = int(pct)
        if color := arguments.get("color_name"):
            payload["color_name"] = color
        if (temp := arguments.get("temperature")) is not None:
            payload["temperature"] = float(temp)
            service = "set_temperature"
        ok, data = await _call("POST", f"services/{domain}/{service}", payload)
        return [
            TextContent(
                type="text",
                text=f"{service} sent to {entity}" if ok else str(data),
            )
        ]

    if name == "ha_scene":
        entity = arguments["entity_id"]
        domain = entity.split(".")[0]
        ok, data = await _call("POST", f"services/{domain}/turn_on", {"entity_id": entity})
        return [TextContent(type="text", text=f"activated {entity}" if ok else str(data))]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
