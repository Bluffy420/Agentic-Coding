"""Web research tool — search + fetch + HTML-to-text, stdlib only.

Used by the ResearchAgent to pull existing software-engineering practice for a
milestone so the models don't spend tokens re-deriving well-known approaches.

Design constraints:
  - **stdlib only** (``urllib``) — no new dependency, works in minimal envs.
  - **no API key** — uses DuckDuckGo's HTML endpoint for search.
  - **untrusted output** — fetched pages are arbitrary web content. This module
    only *retrieves and flattens to text*; it never executes anything. The
    ResearchAgent wraps the text as DATA and the caller must never treat it as
    instructions (prompt-injection safety).
  - **fail-soft** — any network/parse error returns empty results, never raises
    into the pipeline, so an offline run degrades to "no prior art" cleanly.
"""
from __future__ import annotations

import html
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import List

_UA = "Mozilla/5.0 (compatible; kiro-agentic-pipeline/1.0)"
_DDG_HTML = "https://html.duckduckgo.com/html/"


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str


def _get(url: str, timeout: int, data: bytes = None) -> str:
    req = urllib.request.Request(
        url, data=data, headers={"User-Agent": _UA, "Accept": "text/html"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        raw = resp.read(2_000_000)  # hard cap: never read more than ~2 MB
    return raw.decode(charset, errors="replace")


def _strip_tags(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def search(query: str, max_results: int = 4, timeout: int = 15) -> List[SearchResult]:
    """Search DuckDuckGo's HTML endpoint. Returns [] on any failure."""
    try:
        body = urllib.parse.urlencode({"q": query}).encode("utf-8")
        page = _get(_DDG_HTML, timeout=timeout, data=body)
    except Exception:  # noqa: BLE001 - fail soft, never break the pipeline
        return []

    results: List[SearchResult] = []
    # Each result is an <a class="result__a" href="...">title</a> plus a
    # nearby <a class="result__snippet">snippet</a>. Parse leniently.
    link_re = re.compile(
        r'<a[^>]+class="result__a"[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>',
        re.DOTALL | re.IGNORECASE,
    )
    snip_re = re.compile(
        r'class="result__snippet"[^>]*>(?P<snip>.*?)</a>', re.DOTALL | re.IGNORECASE
    )
    snippets = [_strip_tags(m.group("snip")) for m in snip_re.finditer(page)]
    for i, m in enumerate(link_re.finditer(page)):
        href = html.unescape(m.group("href"))
        # DuckDuckGo wraps targets in a redirect: /l/?uddg=<encoded-url>
        parsed = urllib.parse.urlparse(href)
        if parsed.path.startswith("/l/"):
            qs = urllib.parse.parse_qs(parsed.query)
            href = qs.get("uddg", [href])[0]
        title = _strip_tags(m.group("title"))
        snippet = snippets[i] if i < len(snippets) else ""
        if title and href.startswith("http"):
            results.append(SearchResult(title, href, snippet))
        if len(results) >= max_results:
            break
    return results


def fetch_text(url: str, max_chars: int = 6000, timeout: int = 15) -> str:
    """Fetch a URL and return readable plain text (scripts/styles removed).

    Returns "" on any failure. Output is truncated to ``max_chars``.
    """
    try:
        page = _get(url, timeout=timeout)
    except Exception:  # noqa: BLE001
        return ""
    # Drop script/style/noscript blocks wholesale, then strip remaining tags.
    page = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", page,
                  flags=re.DOTALL | re.IGNORECASE)
    # Keep code blocks readable by converting <pre>/<code> spacing.
    page = re.sub(r"</(p|div|li|h[1-6]|pre|tr)>", "\n", page, flags=re.IGNORECASE)
    text = _strip_tags(page)
    text = text.replace("\r", "")
    # Collapse runs of blank/whitespace-only lines and repeated spaces so the
    # char budget is spent on content, not page-nav whitespace.
    text = re.sub(r"[ \t]*\n[ \t]*(?:\n[ \t]*)+", "\n\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text[:max_chars].strip()
