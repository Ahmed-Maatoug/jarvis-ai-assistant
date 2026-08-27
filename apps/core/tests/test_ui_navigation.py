"""Tests for Jarvis driving the console.

The loopback restriction is the part that matters. The console is deliberately
served on the LAN so a phone can use it, which means without this check any
device on the network could yank somebody else's screen between views.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from jarvis_core.api import ui as ui_api


@pytest.fixture
def client(monkeypatch):
    sent: list[dict] = []

    class FakeRegistry:
        roles = ["console"]

        async def broadcast(self, message, exclude=None):
            sent.append(message)

    monkeypatch.setattr(ui_api, "clients", FakeRegistry())
    app = FastAPI()
    app.include_router(ui_api.router)
    # TestClient reports its host as "testclient" by default, which the
    # loopback guard correctly refuses — so say where we are calling from.
    c = TestClient(app, client=("127.0.0.1", 51234))
    c.sent = sent  # type: ignore[attr-defined]
    return c


def test_navigating_broadcasts_to_the_console(client):
    response = client.post("/api/ui/navigate", json={"view": "assembly"})
    assert response.status_code == 200
    assert response.json()["view"] == "assembly"
    assert client.sent == [{"type": "navigate", "view": "assembly"}]  # type: ignore[attr-defined]


@pytest.mark.parametrize("view", ["console", "workshop", "assembly", "skills"])
def test_every_real_view_is_accepted(client, view):
    assert client.post("/api/ui/navigate", json={"view": view}).status_code == 200


def test_case_and_padding_are_tolerated(client):
    assert client.post("/api/ui/navigate", json={"view": "  ASSEMBLY "}).status_code == 200


def test_an_unknown_view_is_rejected_and_nothing_is_sent(client):
    response = client.post("/api/ui/navigate", json={"view": "hologram"})
    assert response.status_code == 400
    assert client.sent == []  # type: ignore[attr-defined]


def test_missing_view_is_rejected(client):
    assert client.post("/api/ui/navigate", json={}).status_code == 400


def test_views_match_the_consoles_own_switcher():
    # If these drift, Jarvis can ask for a view the UI cannot show. Keep in
    # step with ConsoleView in store.ts and the rail in HUD.tsx.
    assert set(ui_api.VIEWS) == {
        "console", "workshop", "assembly", "chemicals", "lab", "video", "games",
        "skills",
    }


# ---------------------------------------------------------------- loopback


class _Req:
    def __init__(self, host: str | None) -> None:
        self.client = type("C", (), {"host": host})() if host is not None else None


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "::1",
        "localhost",
        # Core binds dual-stack, so IPv4 loopback arrives mapped like this.
        "::ffff:127.0.0.1",
        "127.0.0.5",
    ],
)
def test_local_callers_are_allowed(host):
    assert ui_api._require_local(_Req(host)) is None


@pytest.mark.parametrize(
    "host",
    ["192.168.1.50", "10.0.0.2", "203.0.113.9", "", "::ffff:192.168.1.50", "not-an-ip"],
)
def test_remote_callers_are_refused(host):
    # A phone on the LAN must not be able to drive the desktop console.
    with pytest.raises(HTTPException) as excinfo:
        ui_api._require_local(_Req(host))
    assert excinfo.value.status_code == 403


def test_a_caller_with_no_client_info_is_refused():
    with pytest.raises(HTTPException):
        ui_api._require_local(_Req(None))
