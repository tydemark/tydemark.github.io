"""Parse ShopBack store pages and the all-stores list.

Only the public store page HTML is read. The headline rate comes from the
page <title> (for example "Kathmandu | 7% Cashback, Promo & Discount Codes"),
which has been stable across ShopBack regions. Standard and upsized tiers are
read from the page text when present and are treated as extra detail.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

RATE_RE = re.compile(
    r"(?P<up_to>up\s+to\s+)?(?P<cur>\$)?(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>%)?\s*cash\s*back",
    re.I,
)
TITLE_RE = re.compile(r"^\s*(?P<name>.+?)\s*\|\s*(?P<rest>.+)$", re.S)
_N = r"(\$)?(\d+(?:\.\d+)?)\s*(%)?"
# Tier table: header "Standard  Upsized", then rows like "Standard Cashback 1% 7%".
TIER_TABLE_RE = re.compile(r"\bstandard\W+upsized\b\W+[A-Za-z][A-Za-z &'-]{0,40}?\s" + _N + r"\s+" + _N, re.I)
STANDARD_RE = re.compile(r"\bstandard\b(?![\W]+upsized)[^%$\d]{0,40}?(?P<cur>\$)?(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>%)?", re.I)
UPSIZED_RE = re.compile(r"\bupsized\b(?![^%$\d]*\bstandard\b)[^%$\d]{0,40}?(?P<cur>\$)?(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>%)?", re.I)
# Offer conditions worth showing beside a high rate: who qualifies and any stated cap.
# ShopBack's generic advice ("check carefully for exclusions and caps") names no rule, so it does not match.
TERMS_RE = re.compile(
    r"new (?:subscribers?|customers?|users?|members?|sign[- ]?ups?)|first[- ](?:time )?(?:purchase|order|transaction|booking|subscription)"
    r"|capp?ed at\s*(?:[A-Z]{0,3}\$)?\d|max(?:imum)?\.? cashback (?:of |is |per \w+ )?(?:[A-Z]{0,3}\$)?\d"
    r"|only paid (?:upon|after|once)", re.I)
TERMS_MAX = 3
TERMS_LEN = 220
PAY_ONLY_RE = re.compile(r"with\s+shopback\s+pay\b", re.I)
WAS_RE = re.compile(r"\b(?:was|prev(?:iously)?\.?)\s*(?:up\s+to\s+)?(?P<cur>\$)?(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>%)?", re.I)


class _TextAndMeta(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta: dict[str, str] = {}
        self.links: list[tuple[str, str]] = []  # (href, text)
        self._in_title = False
        self._skip = 0
        self._href: str | None = None
        self._link_text: list[str] = []
        self.text: list[str] = []
        self.blocks: list[str] = []   # the same text with a line break at each block element
        self._last_text = ""          # last visible text seen so far
        self.before_h1: str | None = None  # the text just before the first <h1> (ShopBack's category label)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag == "meta":
            key = a.get("property") or a.get("name")
            if key and a.get("content") is not None:
                self.meta[key.lower()] = a["content"]
        elif tag == "a":
            self._href = a.get("href")
            self._link_text = []
        if tag == "h1" and self.before_h1 is None:
            self.before_h1 = self._last_text
        if tag in ("br", "p", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "span"):
            self.text.append(" ")
        if tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "section"):
            self.blocks.append("\n")

    def handle_endtag(self, tag):
        if tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "section"):
            self.blocks.append("\n")
        if tag == "title":
            self._in_title = False
        elif tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        elif tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._link_text).split())))
            self._href = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip:
            return
        self.text.append(data)
        self.blocks.append(data)
        if data.strip():
            self._last_text = " ".join(data.split())
        if self._href is not None:
            self._link_text.append(data)


def _num(m) -> tuple[float, str]:
    unit = "$" if m.group("cur") else "%"
    return float(m.group("num")), unit


def parse_rate_text(text: str) -> dict | None:
    """Turn "Up to 8% Cashback" into {"value": 8.0, "unit": "%", "up_to": True}."""
    m = RATE_RE.search(text or "")
    if not m:
        return None
    value, unit = _num(m)
    return {"value": value, "unit": unit, "up_to": bool(m.group("up_to"))}


def parse_store_page(raw_html: str) -> dict:
    """Return a dict with name, headline rate and optional tiers.

    status is "ok" when a headline rate was found, otherwise "no_rate".
    """
    p = _TextAndMeta()
    p.feed(raw_html)
    title = html.unescape(" ".join(p.title.split()))
    og = html.unescape(p.meta.get("og:title", ""))

    name = None
    headline = None
    for candidate in (title, og):
        tm = TITLE_RE.match(candidate)
        if tm:
            rate = parse_rate_text(tm.group("rest"))
            if rate:
                name, headline = tm.group("name").strip(), rate
                break
    if name is None:
        tm = TITLE_RE.match(title) or TITLE_RE.match(og)
        name = tm.group("name").strip() if tm else (title or og or None)

    body = " ".join("".join(p.text).split())
    status = "ok" if headline else "no_rate"
    if not headline and PAY_ONLY_RE.search(title or og):
        # In-store ShopBack Pay offers (common on ShopBack SG) are not online cashback rates
        status = "pay_only"
    result = {"name": name, "status": status, "headline": headline}

    tm = TIER_TABLE_RE.search(body)
    if tm:
        cur1, n1, _p1, cur2, n2, _p2 = tm.groups()
        result["standard"] = {"value": float(n1), "unit": "$" if cur1 else "%"}
        result["upsized"] = {"value": float(n2), "unit": "$" if cur2 else "%"}
    else:
        sm = STANDARD_RE.search(body)
        um = UPSIZED_RE.search(body)
        if sm:
            result["standard"] = dict(zip(("value", "unit"), _num(sm)))
        if um:
            result["upsized"] = dict(zip(("value", "unit"), _num(um)))
    # Keep tiers only when they describe this store's headline rate. Elsewhere on the
    # page ShopBack lists other stores' upsized offers, which must not be read as this one's.
    st, up = result.get("standard"), result.get("upsized")
    if headline is None or up is None or up != {"value": headline["value"], "unit": headline["unit"]} \
            or (st is not None and (st["unit"] != up["unit"] or st["value"] >= up["value"])):
        result.pop("standard", None)
        result.pop("upsized", None)
    cat = (p.before_h1 or "").strip()
    if (2 <= len(cat) <= 40 and cat.lower() != (name or "").lower() and not re.search(r"\d|%|cashback", cat, re.I)
            and len(cat.split()) <= 5):
        result["category"] = cat
    terms = []
    for sentence in re.split(r"\n+|(?<=[.!?])\s+", "".join(p.blocks)):
        sentence = " ".join(sentence.split())
        if (TERMS_RE.search(sentence) and len(sentence) <= TERMS_LEN and sentence not in terms
                and not re.search(r"\bupsized\b", sentence, re.I)):
            terms.append(sentence)
        if len(terms) >= TERMS_MAX:
            break
    if terms:
        result["terms"] = terms
    wm = WAS_RE.search(body)
    if wm:
        result["was"] = dict(zip(("value", "unit"), _num(wm)))
    return result


def parse_hot_list(raw_html: str, base_url: str) -> dict[str, dict]:
    """Parse store tiles on the all-stores page into {slug: headline rate}.

    A tile is a link to a top-level store path whose text contains a rate.
    Only used as a hint for which stores to check first.
    """
    p = _TextAndMeta()
    p.feed(raw_html)
    out: dict[str, dict] = {}
    base = base_url.rstrip("/")
    for href, text in p.links:
        if not href:
            continue
        path = href[len(base):] if href.startswith(base) else href
        path = path.split("?", 1)[0].split("#", 1)[0]
        if not re.fullmatch(r"/[a-z0-9][a-z0-9-]*", path):
            continue
        rate = parse_rate_text(text)
        if rate and path[1:] not in out:
            out[path[1:]] = rate
    return out


def parse_sitemap(xml_text: str, base_url: str) -> list[str]:
    base = base_url.rstrip("/")
    slugs = []
    for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml_text):
        loc = html.unescape(loc)
        if not loc.startswith(base + "/"):
            continue
        path = loc[len(base) + 1:].split("?", 1)[0].rstrip("/")
        if re.fullmatch(r"[a-z0-9][a-z0-9-]*", path):
            slugs.append(path)
    return sorted(set(slugs))
