"""Tests for the local network survey.

The scope check is the part that matters. Surveying the network you are sitting
on is the purpose; pointing the same tools at an arbitrary range is a different
activity, and the guard is what keeps the two apart.
"""

from __future__ import annotations

import ipaddress

import pytest
from mcp_network_scan import scan


@pytest.fixture
def fake_net(monkeypatch):
    net = ipaddress.IPv4Network("192.168.1.0/24")
    monkeypatch.setattr(scan, "local_networks", lambda: [net])
    return net


# ---------------------------------------------------------------- scope


def test_an_address_on_the_local_network_is_in_scope(fake_net):
    assert scan.in_scope("192.168.1.42")


@pytest.mark.parametrize("ip", ["8.8.8.8", "1.1.1.1", "203.0.113.7", "10.0.0.5"])
def test_addresses_elsewhere_are_out_of_scope(fake_net, ip):
    assert not scan.in_scope(ip)


def test_nonsense_is_not_in_scope(fake_net):
    assert not scan.in_scope("not-an-address")


@pytest.mark.asyncio
async def test_scanning_out_of_scope_raises(fake_net):
    with pytest.raises(PermissionError, match="not on a network"):
        await scan.port_scan("8.8.8.8")


# ---------------------------------------------------------------- real hosts


@pytest.mark.parametrize("ip", ["192.168.1.255", "192.168.1.0"])
def test_broadcast_and_network_addresses_are_not_devices(fake_net, ip):
    # Both answer a sweep; neither is a thing in your house.
    assert not scan.is_real_host(ip)


def test_an_ordinary_address_is_a_real_host(fake_net):
    assert scan.is_real_host("192.168.1.42")


# ---------------------------------------------------------------- identifying


@pytest.mark.parametrize(
    "mac,expected",
    [("b8:27:eb:11:22:33", "Raspberry Pi"), ("00:17:88:aa:bb:cc", "Philips Hue")],
)
def test_known_vendors_are_named(mac, expected):
    assert scan.vendor_for(mac) == expected


def test_an_unknown_vendor_says_nothing_rather_than_guessing():
    assert scan.vendor_for("de:ad:be:ef:00:11") == ""


def test_vendor_lookup_tolerates_dashes_and_case():
    assert scan.vendor_for("B8-27-EB-11-22-33") == "Raspberry Pi"


@pytest.mark.parametrize(
    "ports,expected",
    [
        ([8123], "home assistant"),
        ([9100], "printer"),
        ([554], "camera"),
        ([1883], "mqtt broker"),
        ([445, 3389], "windows machine"),
        ([], "unknown"),
    ],
)
def test_open_ports_suggest_what_a_device_is(ports, expected):
    assert scan.Device(ip="192.168.1.5", open_ports=ports).guess == expected


def test_a_vendor_can_identify_a_device_with_no_open_ports():
    device = scan.Device(ip="192.168.1.6", mac="00:17:88:1:2:3", vendor="Philips Hue")
    assert device.guess == "hue bridge"


# ---------------------------------------------------------------- inventory


def test_the_inventory_round_trips(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, "INVENTORY", tmp_path / "devices.yaml")
    devices = [
        scan.Device(ip="192.168.1.1", mac="40:86:cb:1:2:3", vendor="Zyxel / ISP router",
                    open_ports=[80, 443], services=["web", "web (tls)"]),
        scan.Device(ip="192.168.1.9", hostname="printer.local", open_ports=[9100]),
    ]
    scan.save(devices, tmp_path / "devices.yaml")

    loaded = scan.load()
    assert [d["ip"] for d in loaded] == ["192.168.1.1", "192.168.1.9"]
    assert loaded[0]["vendor"] == "Zyxel / ISP router"
    assert loaded[1]["guess"] == "printer"


def test_loading_with_no_inventory_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, "INVENTORY", tmp_path / "absent.yaml")
    assert scan.load() == []


# ------------------------------------------------- consumer hardware

# A real Samsung CU7000 on the LAN scanned as "unknown" twice running, because
# the sweep only knocked on 80/443/22/8123/445 — ports a television has no
# reason to open. These pin the fix.


def test_the_sweep_looks_for_more_than_servers():
    assert set(scan.SWEEP_PORTS) > {80, 443, 22, 8123, 445}


@pytest.mark.parametrize(
    "ports,expected",
    [
        ([8001, 8002, 9197], "samsung tv"),
        ([3000, 3001], "lg tv"),
        ([8060], "roku"),
        ([8008], "chromecast / android tv"),
        ([1400], "sonos speaker"),
        ([9999], "tp-link smart plug"),
        ([6668], "tuya smart device"),
        ([6053], "esphome device"),
        ([554], "camera"),
        ([8123], "home assistant"),
    ],
)
def test_devices_are_named_from_the_ports_they_open(ports, expected):
    assert scan.Device(ip="192.168.1.11", open_ports=ports).guess == expected


def test_the_real_television_is_recognised():
    tv = scan.Device(
        ip="192.168.1.11", mac="1c:af:4a:58:95:9c", open_ports=[7000, 8001, 8002, 8080, 9197]
    )
    assert tv.guess == "samsung tv"
    assert tv.vendor == "" or scan.vendor_for(tv.mac) == "Samsung"


# ------------------------------------------------- randomised MACs


@pytest.mark.parametrize("mac", ["76:47:c0:95:6f:dd", "66:2c:2b:33:8a:e9", "12:18:94:ac:18:9e"])
def test_privacy_macs_are_recognised_as_such(mac):
    assert scan.is_randomised(mac)


@pytest.mark.parametrize("mac", ["1c:af:4a:58:95:9c", "40:86:cb:43:78:5f", "b8:27:eb:01:02:03"])
def test_a_real_vendor_mac_is_not_mistaken_for_a_privacy_one(mac):
    assert not scan.is_randomised(mac)


def test_a_phone_reads_as_a_phone_rather_than_a_mystery(fake_net):
    # Three of these showed up as blank "unknown" rows, which reads as
    # something unidentified on the network rather than someone's handset.
    assert scan.Device(ip="192.168.1.18", mac="76:47:c0:95:6f:dd").guess == "phone or laptop"


def test_no_vendor_is_invented_for_a_randomised_mac():
    assert scan.vendor_for("76:47:c0:95:6f:dd") == ""


def test_nonsense_macs_do_not_crash_the_check():
    assert not scan.is_randomised("")
    assert not scan.is_randomised("zz:zz")
