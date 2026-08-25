"""Finding what is on the house network.

Scoped to the local subnet on purpose. Surveying the network you are sitting on
is what this is for — it is how Home Assistant learns your house — and pointing
it at an arbitrary range is a different activity entirely. `local_networks`
reads the interfaces this machine actually holds an address on, and everything
else works from that list.

Nothing here needs administrator rights. The ARP table is readable as a normal
user, and a TCP connect is an ordinary socket call, so a survey works without
elevating anything.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

INVENTORY = Path("data/devices.yaml")

# Ports worth knowing about, and what having one open usually means. Chosen for
# what tells you about a device rather than for coverage.
PORT_MEANING: dict[int, str] = {
    22: "ssh",
    80: "web",
    443: "web (tls)",
    445: "windows file sharing",
    554: "rtsp camera",
    1883: "mqtt",
    3389: "remote desktop",
    5000: "web service",
    5353: "mdns",
    8009: "chromecast",
    8080: "web (alt)",
    8123: "home assistant",
    8443: "web (tls alt)",
    9100: "printer",
    32400: "plex",
    # Consumer hardware rarely listens on the ports above. A TV, a smart plug
    # and a camera all answered ARP but showed nothing on the original list,
    # so they scanned as "unknown" and looked like they were not there.
    631: "printer (ipp)",
    1400: "sonos",
    3000: "lg webos tv",
    3001: "lg webos tv (tls)",
    5555: "adb (android tv)",
    6053: "esphome device",
    6668: "tuya / smart life device",
    7000: "airplay",
    8001: "samsung tv",
    8002: "samsung tv (tls)",
    8008: "chromecast / android tv",
    8060: "roku",
    8554: "rtsp camera (alt)",
    9197: "samsung tv (dial)",
    9999: "tp-link kasa",
    20060: "sony bravia",
    49152: "upnp",
    55443: "yeelight",
}

# What a discovery sweep knocks on. The original five (80/443/22/8123/445)
# describe servers, not houses — they missed a television sitting in plain
# sight. These are the ports that distinguish one kind of device from another.
SWEEP_PORTS: list[int] = [
    80, 443, 22, 445, 8123, 8080,
    8001, 8008, 8060, 3000, 1400, 7000,
    9999, 6668, 6053, 554, 9100,
]

# Enough OUI prefixes to name the things people actually have. A full IEEE
# registry is megabytes and needs updating; this covers the common cases and
# says "unknown" honestly for the rest.
OUI: dict[str, str] = {
    "40:86:cb": "Zyxel / ISP router",
    "b8:27:eb": "Raspberry Pi",
    "dc:a6:32": "Raspberry Pi",
    "e4:5f:01": "Raspberry Pi",
    "00:17:88": "Philips Hue",
    "ec:fa:bc": "Espressif (smart plug / DIY)",
    "24:62:ab": "Espressif (smart plug / DIY)",
    "50:02:91": "Espressif (smart plug / DIY)",
    "68:c6:3a": "Espressif (smart plug / DIY)",
    "b0:be:76": "TP-Link",
    "50:c7:bf": "TP-Link Kasa",
    "1c:3b:f3": "TP-Link",
    "ac:84:c6": "TP-Link",
    "18:b4:30": "Nest",
    "44:61:32": "Ecobee",
    "d8:3a:dd": "Raspberry Pi",
    "00:1a:11": "Google",
    "f4:f5:d8": "Google / Chromecast",
    "3c:5a:b4": "Google",
    "a4:77:33": "Google",
    "00:04:20": "Sony",
    "ac:bc:32": "Apple",
    "f0:18:98": "Apple",
    "00:0c:29": "VMware (virtual)",
    "00:50:56": "VMware (virtual)",
    "00:15:5d": "Hyper-V (virtual)",
    "1c:af:4a": "Samsung",
    "8c:79:f5": "Samsung",
    "d0:59:e4": "Samsung",
    "00:1d:ba": "Sony",
    "cc:b8:a8": "LG Electronics",
    "b4:e6:2a": "LG Electronics",
    "b0:a7:37": "Roku",
    "d8:31:34": "Roku",
    "5c:aa:fd": "Sonos",
    "78:28:ca": "Sonos",
}


@dataclass(slots=True)
class Device:
    ip: str
    mac: str = ""
    vendor: str = ""
    hostname: str = ""
    open_ports: list[int] = field(default_factory=list)
    services: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def guess(self) -> str:
        """What this thing probably is, from whatever was learned."""
        if 8123 in self.open_ports:
            return "home assistant"
        if 32400 in self.open_ports:
            return "media server"
        if 9100 in self.open_ports:
            return "printer"
        if 554 in self.open_ports:
            return "camera"
        if 1883 in self.open_ports:
            return "mqtt broker"
        if {8001, 8002, 9197} & set(self.open_ports):
            return "samsung tv"
        if {3000, 3001} & set(self.open_ports):
            return "lg tv"
        if 8060 in self.open_ports:
            return "roku"
        if {8008, 8009, 5555} & set(self.open_ports):
            return "chromecast / android tv"
        if 1400 in self.open_ports:
            return "sonos speaker"
        if 9999 in self.open_ports:
            return "tp-link smart plug"
        if 6668 in self.open_ports:
            return "tuya smart device"
        if 6053 in self.open_ports:
            return "esphome device"
        if 3389 in self.open_ports or 445 in self.open_ports:
            return "windows machine"
        if 7000 in self.open_ports:
            return "airplay device"
        # A randomised MAC is a privacy feature phones and laptops use. Smart
        # home hardware does not bother, so this is a reliable tell.
        if is_randomised(self.mac):
            return "phone or laptop"
        if self.vendor and "Espressif" in self.vendor:
            return "smart plug or DIY device"
        if self.vendor and "Hue" in self.vendor:
            return "hue bridge"
        if self.vendor and "router" in self.vendor.lower():
            return "router"
        return "unknown"


def is_randomised(mac: str) -> bool:
    """Whether a MAC is a locally administered (privacy) address.

    Bit 1 of the first octet marks it. Phones rotate these per network, which
    is why they never match a vendor and should not be reported as unknown
    mystery hardware.
    """
    try:
        return bool(int(mac.split(":")[0], 16) & 0b10)
    except (ValueError, IndexError):
        return False


def vendor_for(mac: str) -> str:
    if is_randomised(mac):
        return ""
    return OUI.get(mac.lower()[:8].replace("-", ":"), "")


def local_networks() -> list[ipaddress.IPv4Network]:
    """Subnets this machine is actually on.

    Everything is scoped to these. A survey of the network you are sitting on
    is the whole purpose; an arbitrary range is somebody else's network.
    """
    import psutil

    nets: list[ipaddress.IPv4Network] = []
    for addrs in psutil.net_if_addrs().values():
        for addr in addrs:
            if getattr(addr, "family", None) is None or not addr.address:
                continue
            if ":" in addr.address or not addr.netmask:
                continue
            try:
                ip = ipaddress.IPv4Address(addr.address)
            except ipaddress.AddressValueError:
                continue
            if ip.is_loopback or ip.is_link_local:
                continue
            try:
                net = ipaddress.IPv4Network(f"{addr.address}/{addr.netmask}", strict=False)
            except ValueError:
                continue
            # A /16 sweep is 65k probes; anything larger than a /22 is not a
            # house network and is almost certainly a virtual adapter.
            if net.prefixlen >= 22 and net not in nets:
                nets.append(net)
    return nets


def is_real_host(ip: str) -> bool:
    """Whether an address can be a device at all.

    The broadcast and network addresses answer ARP and show up in a sweep, but
    listing 192.168.1.255 as a device is just noise.
    """
    try:
        address = ipaddress.IPv4Address(ip)
    except ipaddress.AddressValueError:
        return False
    return not any(
        address == net.broadcast_address or address == net.network_address
        for net in local_networks()
    )


def in_scope(ip: str) -> bool:
    try:
        address = ipaddress.IPv4Address(ip)
    except ipaddress.AddressValueError:
        return False
    return any(address in net for net in local_networks())


_ARP_LINE = re.compile(
    r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}"
    r"[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2})"
)


def arp_table() -> dict[str, str]:
    """IP to MAC, as the operating system already knows it.

    Free and instant — the machine has been collecting this all along. It only
    lists devices that have been talked to recently, which is why a sweep runs
    first when you want the whole picture.
    """
    try:
        out = subprocess.run(
            ["arp", "-a"], capture_output=True, text=True, timeout=20,
            stdin=subprocess.DEVNULL,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {}

    found: dict[str, str] = {}
    for ip, mac in _ARP_LINE.findall(out):
        if in_scope(ip) and is_real_host(ip):
            found[ip] = mac.lower().replace("-", ":")
    return found


async def _probe(ip: str, port: int, timeout: float) -> bool:
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, port), timeout=timeout
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001
            pass
        return True
    except (OSError, asyncio.TimeoutError):
        return False


async def sweep(network: ipaddress.IPv4Network, ports: list[int] | None = None,
                timeout: float = 0.4, concurrency: int = 256) -> dict[str, list[int]]:
    """Find hosts by trying to connect to them.

    A TCP connect rather than an ICMP ping, because ping needs a raw socket and
    therefore administrator rights, while a connection attempt does not — and a
    refused connection proves a host is there just as well as a reply does.
    """
    ports = ports or SWEEP_PORTS
    gate = asyncio.Semaphore(concurrency)
    results: dict[str, list[int]] = {}

    async def check(ip: str) -> None:
        async with gate:
            open_ports = [p for p in ports if await _probe(ip, p, timeout)]
            if open_ports:
                results[ip] = open_ports

    hosts = [str(h) for h in network.hosts()]
    await asyncio.gather(*(check(ip) for ip in hosts))
    return results


async def port_scan(ip: str, ports: list[int] | None = None,
                    timeout: float = 0.6) -> list[int]:
    """Which of the interesting ports one host has open."""
    if not in_scope(ip):
        raise PermissionError(f"{ip} is not on a network this machine is attached to")
    ports = ports or list(PORT_MEANING)
    found = await asyncio.gather(*(_probe(ip, p, timeout) for p in ports))
    return [p for p, ok in zip(ports, found) if ok]


def hostname_for(ip: str) -> str:
    import socket

    try:
        return socket.gethostbyaddr(ip)[0]
    except (OSError, socket.herror):
        return ""


async def survey(deep: bool = False) -> list[Device]:
    """Everything findable on the local networks.

    ARP first because it is free, then a sweep to wake up anything that has not
    been spoken to lately, then a port scan per host when a deep survey is
    asked for.
    """
    known = arp_table()
    devices: dict[str, Device] = {
        ip: Device(ip=ip, mac=mac, vendor=vendor_for(mac)) for ip, mac in known.items()
    }

    for net in local_networks():
        for ip, ports in (await sweep(net)).items():
            device = devices.setdefault(ip, Device(ip=ip))
            device.open_ports = sorted(set(device.open_ports) | set(ports))

    # The sweep populates the ARP table, so reading it again fills in MACs for
    # anything that only answered just now.
    for ip, mac in arp_table().items():
        if ip in devices and not devices[ip].mac:
            devices[ip].mac = mac
            devices[ip].vendor = vendor_for(mac)

    for device in devices.values():
        if deep:
            device.open_ports = await port_scan(device.ip)
        device.services = [PORT_MEANING.get(p, str(p)) for p in device.open_ports]
        device.hostname = await asyncio.to_thread(hostname_for, device.ip)

    real = [d for d in devices.values() if is_real_host(d.ip)]
    return sorted(real, key=lambda d: ipaddress.IPv4Address(d.ip))


def save(devices: list[Device], path: Path | None = None) -> Path:
    """Write the inventory where Home Assistant work can pick it up."""
    target = path or INVENTORY
    target.parent.mkdir(parents=True, exist_ok=True)

    lines = ["# Devices found on the local network. Regenerate with survey_network.", "devices:"]
    for d in devices:
        lines.append(f"  - ip: {d.ip}")
        for key in ("mac", "vendor", "hostname", "note"):
            value = getattr(d, key)
            if value:
                lines.append(f"    {key}: {value}")
        lines.append(f"    guess: {d.guess}")
        if d.open_ports:
            lines.append(f"    ports: [{', '.join(str(p) for p in d.open_ports)}]")
        if d.services:
            lines.append(f"    services: [{', '.join(d.services)}]")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def load() -> list[dict]:
    """Read back the saved inventory, without needing a YAML parser."""
    if not INVENTORY.exists():
        return []
    out: list[dict] = []
    current: dict | None = None
    for raw in INVENTORY.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("- ip:"):
            current = {"ip": line.split(":", 1)[1].strip()}
            out.append(current)
        elif current is not None and ":" in line and not line.startswith("#"):
            key, _, value = line.partition(":")
            current[key.strip()] = value.strip()
    return out


def as_dict(device: Device) -> dict:
    data = asdict(device)
    data["guess"] = device.guess
    return data
