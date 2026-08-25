"""mcp-network-scan — what is actually on the house network.

The survey Home Assistant work starts from: find the devices, work out what
they probably are, and write an inventory the rest of the system can read.

Scoped to the subnets this machine holds an address on. Surveying the network
you are sitting on is the point; an arbitrary range is somebody else's network,
and every tool here refuses one.

Nothing needs administrator rights. The ARP table is readable as a normal user
and a TCP connect is an ordinary socket call, so a survey runs without
elevating anything.
"""

from __future__ import annotations

import asyncio

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from .scan import (
    INVENTORY,
    PORT_MEANING,
    Device,
    arp_table,
    load,
    local_networks,
    port_scan,
    save,
    survey,
    vendor_for,
)

app = Server("mcp-network-scan")


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="survey_network",
            description=(
                "Find everything on the local network and write an inventory.\n\n"
                "Reads the ARP table, sweeps the subnet to wake anything that has not "
                "been spoken to lately, and guesses what each device is from its "
                "vendor and open ports. Saves to data/devices.yaml.\n\n"
                "A quick survey takes under a minute; deep also port-scans every host "
                "and takes several."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "deep": {"type": "boolean", "description": "Port-scan every host found."},
                },
            },
        ),
        Tool(
            name="known_devices",
            description=(
                "The last saved inventory, without scanning again. Use this to answer "
                "'what is on my network' when a survey has already been run."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="scan_host",
            description=(
                "Which services one device is running. Only works for addresses on a "
                "network this machine is attached to."
            ),
            inputSchema={
                "type": "object",
                "properties": {"ip": {"type": "string"}},
                "required": ["ip"],
            },
        ),
        Tool(
            name="network_status",
            description="Which subnets are in scope, and whether an inventory exists yet.",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


def _describe(device: Device) -> str:
    bits = [f"  {device.ip:<16}"]
    bits.append(f"{device.guess:<26}")
    if device.vendor:
        bits.append(device.vendor)
    elif device.hostname:
        bits.append(device.hostname)
    line = "".join(bits).rstrip()
    if device.services:
        line += f"\n{'':<20}{', '.join(device.services)}"
    return line


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "network_status":
        nets = local_networks()
        lines = ["Subnets in scope:"]
        lines.extend(f"  {n}  ({n.num_addresses - 2} addresses)" for n in nets)
        if not nets:
            lines.append("  none — no usable network interface found")
        lines.append("")
        lines.append(
            f"Inventory: {INVENTORY} ({len(load())} devices)"
            if INVENTORY.exists()
            else "Inventory: not written yet — run survey_network"
        )
        lines.append(f"ARP table currently knows {len(arp_table())} host(s).")
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "survey_network":
        deep = bool(arguments.get("deep"))
        devices = await survey(deep=deep)
        if not devices:
            return [
                TextContent(
                    type="text",
                    text="Nothing answered. Are you on a network, and is it not isolating clients?",
                )
            ]

        path = await asyncio.to_thread(save, devices)
        named = [d for d in devices if d.guess != "unknown"]
        lines = [f"{len(devices)} device(s) found, {len(named)} identified:"]
        lines.extend(_describe(d) for d in devices)
        lines.append("")
        lines.append(f"Written to {path}.")
        if not deep:
            lines.append("Run again with deep for a full port scan of each host.")
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "known_devices":
        saved = load()
        if not saved:
            return [TextContent(type="text", text="No inventory yet — run survey_network.")]
        lines = [f"{len(saved)} device(s) from the last survey:"]
        for d in saved:
            label = d.get("guess", "unknown")
            extra = d.get("vendor") or d.get("hostname") or ""
            lines.append(f"  {d['ip']:<16}{label:<26}{extra}".rstrip())
        return [TextContent(type="text", text="\n".join(lines))]

    if name == "scan_host":
        ip = str(arguments["ip"]).strip()
        try:
            ports = await port_scan(ip)
        except PermissionError as exc:
            return [TextContent(type="text", text=f"REFUSED: {exc}")]

        if not ports:
            return [
                TextContent(
                    type="text",
                    text=f"{ip} answered nothing on the ports checked. It may be off, or firewalled.",
                )
            ]
        mac = arp_table().get(ip, "")
        device = Device(ip=ip, mac=mac, vendor=vendor_for(mac) if mac else "", open_ports=ports)
        device.services = [PORT_MEANING.get(p, str(p)) for p in ports]

        lines = [f"{ip} — probably a {device.guess}"]
        if device.vendor:
            lines.append(f"  vendor: {device.vendor}")
        lines.append("  open:")
        lines.extend(f"    {p:<6} {PORT_MEANING.get(p, 'unknown service')}" for p in ports)
        return [TextContent(type="text", text="\n".join(lines))]

    return [TextContent(type="text", text=f"[unknown tool: {name}]")]


async def _amain() -> None:
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
