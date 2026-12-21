"""Parsers for Mr. Rebates (US), Sunshine Rewards (US) and Refunder (Sweden).

Mr. Rebates lists every store and its rate on its all-stores pages, one page per
letter. Refunder lists all of its stores and rates on one page (/butiker).
Sunshine Rewards has no list with rates, so its store pages are read one at a
time from the stores in its sitemap.
"""
from __future__ import annotations

import html
import re

from parse_kiwiwallet import safe_slug
from parse_shopback import parse_rate_text

_TAGS = re.compile(r"<[^>]+>")


def _text(fragment: str) -> str:
    return " ".join(html.unescape(_TAGS.sub(" ", fragment)).split())


def _add(out: dict, name: str, path: str, rate: dict, key: str) -> None:
    slug = safe_slug(name) or key
    if slug in out and out[slug]["path"] != path:
        slug = f"{slug}-{key}"
    out.setdefault(slug, {"name": name, "path": path, "headline": rate})


# ---- Mr. Rebates ----------------------------------------------------------

_MR_LETTER = re.compile(r'href="(?:/merchants/)?all_merchants\.asp\?letter=([a-z0-9#%]{1,3})"', re.I)
_MR_ROW = re.compile(
    r'class="StoreName"[^>]*>(?P<name>[^<]+)</a>.{0,600}?href="(?P<path>/merchant\.asp\?id=(?P<id>\d+))"'
    r'.{0,600}?CashBackSmaller"[^>]*>(?P<rate>[^<]*)<', re.S)


def mrrebates_letter_paths(raw_html: str) -> list[str]:
    seen = []
    for letter in _MR_LETTER.findall(raw_html):
        p = f"/merchants/all_merchants.asp?letter={letter.lower()}"
        if p not in seen:
            seen.append(p)
    return seen


def parse_mrrebates_list(raw_html: str, base_url: str = "") -> dict[str, dict]:
    out: dict[str, dict] = {}
    for m in _MR_ROW.finditer(raw_html):
        rate = parse_rate_text(_text(m.group("rate")))
        name = _text(m.group("name"))
        if rate and name:
            _add(out, name, m.group("path"), rate, m.group("id"))
    return out


# ---- Refunder --------------------------------------------------------------

_RF_CARD = re.compile(r'<a\b[^>]*href="(?:https://www\.refunder\.se)?(?P<path>/butiker/(?!kategori/)'
                      r'[a-z0-9-]+-(?P<id>\d+))"[^>]*>(?P<body>.*?)</a>', re.S)
_RF_NAME = re.compile(r"<h3\b[^>]*>(.*?)</h3>", re.S)
_RF_RATE = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S)
_DEL = re.compile(r"<(del|s)\b[^>]*>.*?</\1>", re.S)


def parse_refunder_list(raw_html: str, base_url: str = "") -> dict[str, dict]:
    out: dict[str, dict] = {}
    for m in _RF_CARD.finditer(raw_html):
        body = m.group("body")
        nm = _RF_NAME.search(body)
        if not nm:
            continue
        name = _text(nm.group(1))
        rate = None
        for pm in _RF_RATE.finditer(body):
            line = _text(_DEL.sub(" ", pm.group(1)))
            line = re.sub(r"\bTidigare\b", " ", line)   # "Tidigare 3% 4% cashback": the struck-out rate is the old one
            if re.search(r"cashback", line, re.I):
                rate = parse_rate_text(line)
                if rate:
                    break
        if name and rate:
            _add(out, name, m.group("path"), rate, m.group("id"))
    return out


# ---- Sunshine Rewards ------------------------------------------------------

_SR_LOC = re.compile(r"<loc>\s*https://www\.sunshinerewards\.com(/shopping/[^/<\s]+/)\s*</loc>", re.I)
_SR_EARN = re.compile(r"\bEarn\s+(?P<up>up\s+to\s+)?(?:(?P<cur>\$)\s*(?P<n1>\d[\d,]*(?:\.\d+)?)|(?P<n2>\d+(?:\.\d+)?)\s*%)"
                      r"\s+(?:cash\s*)?back\b", re.I)
_SR_NONE = re.compile(r"unable to provide cash back", re.I)
_SR_OG = re.compile(r'<meta\s+property="og:title"\s+content="([^"]*)"', re.I)
_SR_H1 = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.S)
_SR_RED = re.compile(r'<font color="#FF0000"[^>]*>(.*?)</font>', re.S | re.I)


def sunshine_store_paths(sitemap_xml: str) -> dict[str, str]:
    """slug -> path for each /shopping/<Name>/ page in sitemap.php."""
    out = {}
    for path in _SR_LOC.findall(sitemap_xml):
        slug = safe_slug(path[len("/shopping/"):-1])
        if slug:
            out.setdefault(slug, path)
    return out


def parse_sunshine_page(raw_html: str) -> dict:
    name = None
    og = _SR_OG.search(raw_html)
    if og:
        name = re.sub(r"\s*-\s*Cash Back.*$", "", html.unescape(og.group(1))).strip() or None
    if not name:
        h1 = _SR_H1.search(raw_html)
        if h1:
            name = re.sub(r"\s*Cash Back and Deals\s*$", "", _text(h1.group(1)), flags=re.I).strip() or None
    headline = None
    terms = None
    for block in _SR_RED.findall(raw_html):
        text = _text(block)
        m = _SR_EARN.search(text)
        if m:
            value = float((m.group("n1") or m.group("n2")).replace(",", ""))
            headline = {"value": value, "unit": "$" if m.group("cur") else "%", "up_to": bool(m.group("up"))}
            rest = text[m.end():].strip(" ,.*")
            if rest:
                terms = ("Earn " + text[m.start() + 5:]).rstrip(" *")[:220]
            break
    if headline is None and _SR_NONE.search(raw_html):
        return {"name": name, "status": "no_rate", "headline": None}
    result = {"name": name, "status": "ok" if headline else "no_rate", "headline": headline}
    if terms:
        result["terms"] = [terms]
    return result
