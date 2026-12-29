"""Fetch a cited page so CODE can check a published nutrition panel (B6). Allow-list only, per redirect hop.

The research agent may say "this chain page prints 540 kcal". We never store that claim as such: the worker
downloads the cited URL itself (https, trusted domain, size cap) and records.verify_panel() checks every
claimed number is printed on the page. A page we cannot read means the panel is rejected.
"""
from __future__ import annotations

import html
import ipaddress
import re
import socket
from typing import Callable
from urllib.parse import urlparse

import httpx

from app.providers.resilience import ProviderError, guarded

MAX_BYTES = 2_000_000
_TAGS = re.compile(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", re.S | re.I)


def domain_of(url: str) -> str | None:
    try:
        u = urlparse(url)
    except ValueError:
        return None
    if u.scheme not in ("https", "http") or not u.hostname:
        return None
    return u.hostname.lower().removeprefix("www.")


def page_text(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAGS.sub(" ", raw))).strip()


def _public_only(host: str) -> bool:
    """Every address the host resolves to must be globally routable (no loopback, RFC1918, link-local, metadata)."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    addrs = {i[4][0] for i in infos}
    return bool(addrs) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)


class PageFetcher:
    """Redirects are NOT followed automatically. Each hop (including the first) must be https, pass the caller's
    allow(domain) check (the trusted-domain list) and resolve only to public IPs, before any request is sent.
    Residual risk: DNS can change between our resolve and httpx's connect (rebinding); acceptable for an
    allow-listed set of public nutrition/brand sites, revisit if the list ever becomes user-editable."""
    MAX_HOPS = 3

    def __init__(self, timeout: float = 8.0, max_bytes: int = MAX_BYTES, client: httpx.Client | None = None,
                 host_ok: Callable[[str], bool] = _public_only):
        self.timeout, self.max_bytes, self.host_ok = timeout, max_bytes, host_ok
        self.client = client or httpx.Client(timeout=timeout, follow_redirects=False,
                                             headers={"User-Agent": "BiteMe.ai nutrition verifier"})

    def _hop_ok(self, url: str, allow: Callable[[str], bool] | None) -> str | None:
        u = urlparse(url)
        dom = domain_of(url)
        if u.scheme != "https" or not dom or (u.port not in (None, 443)):
            return None
        if allow is not None and not allow(dom):
            return None
        return dom if self.host_ok(u.hostname) else None

    def _get(self, url: str, allow) -> tuple[str | None, str]:
        for _ in range(self.MAX_HOPS + 1):
            dom = self._hop_ok(url, allow)
            if dom is None:
                return None, ""
            with self.client.stream("GET", url) as r:
                if r.status_code in (301, 302, 303, 307, 308):
                    loc = r.headers.get("location")
                    if not loc:
                        return None, ""
                    url = str(httpx.URL(url).join(loc))
                    continue
                if r.status_code >= 500 or r.status_code == 429:
                    raise ProviderError("web_fetch", f"HTTP {r.status_code}")
                if r.status_code >= 400:
                    return None, ""
                buf = b""
                for chunk in r.iter_bytes():
                    buf += chunk
                    if len(buf) > self.max_bytes:
                        break
                return dom, buf[: self.max_bytes].decode(r.encoding or "utf-8", "replace")
        return None, ""                                    # too many redirects

    def text(self, url: str, allow: Callable[[str], bool] | None = None) -> tuple[str | None, str]:
        """Returns (final_domain, visible text) or (None, "") if any hop is refused or the page is unreadable."""
        if not url.lower().startswith("https://"):
            return None, ""
        final, body = guarded("web_fetch", self._get, url, allow)
        return (final, page_text(body)) if body else (None, "")
