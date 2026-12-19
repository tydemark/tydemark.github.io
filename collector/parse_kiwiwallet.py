"""Parse Kiwiwallet's all-retailers page (/Retailer/GetAll).

Each retailer appears as a link to /{slug} holding its name, followed by its
rate as plain text ("20% Cashback") and a "View All Offers" link. One request
returns every retailer, so Kiwiwallet needs one page a day.
"""
from __future__ import annotations

import re
import urllib.parse
from html.parser import HTMLParser

from parse_shopback import parse_rate_text

SKIP_TEXT = {"view all offers", "shop now", "view offer", "view offers"}


def safe_slug(path: str) -> str:
    s = urllib.parse.unquote(path).lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


class _Walker(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base.rstrip("/")
        self.out: dict[str, dict] = {}
        self._href = None
        self._text: list[str] = []
        self._current = None  # (slug, name, path)
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag == "a":
            self._href = dict(attrs).get("href") or ""
            self._text = []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        if tag == "a" and self._href is not None:
            text = " ".join("".join(self._text).split())
            href = self._href
            self._href = None
            path = href[len(self.base):] if href.startswith(self.base) else href
            path = path.split("?", 1)[0].split("#", 1)[0]
            if not re.fullmatch(r"/[A-Za-z0-9%._-]+", path) or not text or text.lower() in SKIP_TEXT:
                return
            if parse_rate_text(text):  # a link whose text is itself a rate
                self._assign(text)
                return
            slug = safe_slug(path[1:])
            if slug:
                self._current = (slug, text, path)

    def handle_data(self, data):
        if self._skip:
            return
        if self._href is not None:
            self._text.append(data)
            return
        if data.strip():
            self._assign(data)

    def _assign(self, text):
        if not self._current:
            return
        rate = parse_rate_text(text)
        if not rate:
            return
        slug, name, path = self._current
        if slug not in self.out:
            self.out[slug] = {"name": name, "path": path, "headline": rate}
        self._current = None


def parse_all_retailers(raw_html: str, base_url: str) -> dict[str, dict]:
    w = _Walker(base_url)
    w.feed(raw_html)
    return w.out
