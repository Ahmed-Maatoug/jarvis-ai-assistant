"""Tests for web search and page reading.

The URL guard carries the weight. This machine runs Freqtrade on 127.0.0.1:8080
and Home Assistant on localhost:8123, so a fetch tool that can be talked into
reaching loopback hands over the local network. Everything else here is
convenience; that part is security.
"""

from __future__ import annotations

import pytest
from mcp_search.fetch import UnsafeURL, assert_public_url, readable_text


# ---------------------------------------------------------------- url guard


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080/api/v1/status",   # Freqtrade
        "http://localhost:8123",                 # Home Assistant
        "http://0.0.0.0:8000",
        "http://169.254.169.254/latest/meta-data/",  # cloud metadata
        "http://192.168.1.1",
        "http://10.0.0.5",
        "http://172.16.0.1",
        "http://[::1]:8123",
    ],
)
def test_private_and_loopback_addresses_are_refused(url):
    with pytest.raises(UnsafeURL):
        assert_public_url(url)


@pytest.mark.parametrize("url", ["file:///C:/Users/thund/jarvis/.env", "ftp://example.com", "gopher://x"])
def test_only_http_schemes_are_allowed(url):
    with pytest.raises(UnsafeURL, match="only http and https"):
        assert_public_url(url)


def test_missing_host_is_refused():
    with pytest.raises(UnsafeURL):
        assert_public_url("http://")


def test_unresolvable_host_is_refused():
    with pytest.raises(UnsafeURL, match="could not resolve"):
        assert_public_url("http://this-host-does-not-exist.invalid")


def test_a_real_public_address_is_allowed():
    assert_public_url("https://example.com") is None


# ---------------------------------------------------------------- extraction


def test_navigation_and_scripts_are_stripped():
    html = """
    <html><body>
      <nav>Home About Contact</nav>
      <script>tracking()</script>
      <style>.a{color:red}</style>
      <article><p>The actual answer lives here.</p></article>
      <footer>Copyright</footer>
    </body></html>
    """
    text = readable_text(html)
    assert "The actual answer lives here." in text
    for noise in ("tracking()", "color:red", "Home About Contact", "Copyright"):
        assert noise not in text


def test_article_is_preferred_over_body():
    html = "<body><p>sidebar junk</p><article><p>real content</p></article></body>"
    assert "real content" in readable_text(html)


def test_falls_back_to_body_without_an_article():
    html = "<body><p>only content</p></body>"
    assert "only content" in readable_text(html)


def test_long_pages_are_truncated_with_a_marker():
    html = "<body><article>" + "<p>filler sentence here</p>" * 2000 + "</article></body>"
    out = readable_text(html, limit=500)
    assert len(out) < 800
    assert "[truncated]" in out


def test_empty_page_says_so_rather_than_returning_nothing():
    assert "no readable text" in readable_text("<html><body></body></html>")


# ---------------------------------------------------------------- provider choice


def test_provider_follows_whichever_key_is_set(monkeypatch):
    from mcp_search import providers

    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    assert providers.active_provider() == "duckduckgo"

    monkeypatch.setenv("BRAVE_API_KEY", "x")
    assert providers.active_provider() == "brave"

    # Tavily wins when both are present.
    monkeypatch.setenv("TAVILY_API_KEY", "y")
    assert providers.active_provider() == "tavily"
