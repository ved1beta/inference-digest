"""Checks every claim's quote against its source. What cannot be checked is removed."""
import html
import ipaddress
import re
import socket
import time
from typing import Callable
from urllib.parse import urljoin, urlsplit

import httpx

from .dossier import Dossier, norm_url
from .models import PR, Claim, Research

MIN_QUOTE, MIN_TITLE, MIN_CLAIMS = 15, 8, 3
FETCH_SECONDS = 20


def _plain(text: str) -> str:
    text = re.sub(r"(?m)^[+\-> ]+", "", text)  # diff and quote markers
    text = re.sub(r"[*_`]", "", text).translate(str.maketrans("“”‘’", "\"\"''"))
    return re.sub(r"\s+", " ", text).strip().casefold()


def _page(url: str, dossier: Dossier, fetch: Callable[[str], str | None]) -> str | None:
    known = [t for u, t in dossier.sources.items() if norm_url(u) == norm_url(url)]
    return "\n".join(known) if known else fetch(url)


def verify(r: Research, pr: PR, dossier: Dossier, fetch: Callable[[str], str | None]) -> tuple[Research, int]:
    removed = 0
    cleaned = {}
    for name in Research.model_fields:
        claim = getattr(r, name)
        if not isinstance(claim, Claim):
            continue
        ok = False
        if claim.text and claim.source_url and claim.quote:
            quote = _plain(claim.quote)
            page = _page(claim.source_url, dossier, fetch) if len(quote) >= MIN_QUOTE else None
            ok = page is not None and quote in _plain(page)
        if not ok:
            removed += bool(claim.text)
            cleaned[name] = Claim()
    if r.paper:
        key = norm_url(r.paper.url)
        url = f"https://arxiv.org/abs/{key[6:]}" if key.startswith("arxiv:") else r.paper.url
        page, title = fetch(url), _plain(r.paper.title)
        if page is not None and len(title) >= MIN_TITLE and title in _plain(page):
            cited = (key[6:] if key.startswith("arxiv:") else url) in dossier.text
            cleaned["paper"] = r.paper.model_copy(
                update={"url": url, "provenance": "cited in PR" if cited else "found by us"})
        else:
            removed += 1
            cleaned["paper"] = None
    return r.model_copy(update=cleaned), removed


def confidence(removed: int, kept: int) -> str:
    if kept < MIN_CLAIMS:
        return "low"
    return "high" if removed == 0 else "medium" if removed <= 2 else "low"


def _is_public(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
        return bool(found) and all(ipaddress.ip_address(f[4][0].split("%")[0]).is_global for f in found)
    except (OSError, ValueError):
        return False


def _text(page: str) -> str:
    """Visible text of an HTML page. Single pass: pages are hostile, and regex tag-stripping can go quadratic."""
    out, i = [], 0
    while (j := page.find("<", i)) >= 0:
        out.append(page[i:j])
        hidden = re.compile(r"<(script|style)\b", re.I).match(page, j)
        if hidden:
            end = re.compile(f"</{hidden[1]}", re.I).search(page, j)
            if not end:
                break
            j = end.start()
        close = page.find(">", j)
        if close < 0:
            break
        i = close + 1
    else:
        out.append(page[i:])
    return html.unescape(" ".join(out))


def fetch(url: str) -> str | None:
    """Text of a public web page, or None. URLs come from a model, so private addresses are refused."""
    deadline = time.monotonic() + FETCH_SECONDS
    try:
        with httpx.Client(timeout=10, headers={"User-Agent": "Mozilla/5.0 (compatible; inference-digest)"}) as client:
            for _ in range(5):
                if not _is_public(url):
                    return None
                with client.stream("GET", url) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get("location", ""))
                        continue
                    if r.status_code != 200 or not re.search(r"text|json|xml", r.headers.get("content-type", "")):
                        return None
                    body = b""
                    for chunk in r.iter_bytes():
                        body += chunk
                        if time.monotonic() > deadline:
                            return None
                        if len(body) > 2_000_000:
                            break
                return _text(body.decode("utf-8", "replace"))
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        pass
    return None
