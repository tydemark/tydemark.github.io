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
# ShopBack's other markets write the same rate in their own language and currency:
# "< 18% 現金回贈", "최대 2만 9천원 캐시백", "รับเงินคืนสูงสุด 4%", "Cashback Rp250.000", "Bis zu 40€ Cashback".
CB_WORD = r"(?:cash\s*back|現金回饋|現金回贈|现金回馈|캐시백|เงินคืน|返利)"
UPTO_WORD = r"(?:<|up\s*to|upp\s+till|bis\s+zu|最多|最高|최대|สูงสุด|hingga|s/d|upto)"
CUR_PRE = r"(?:US\$|NT\$|HK\$|S\$|A\$|NZ\$|RM|Rp\.?|PHP|₱|฿|€|₩|\$)"
CUR_POST = r"(?:€|원|元|บาท|kr\b)"
_AMOUNT = (r"(?P<up>" + UPTO_WORD + r")?\s*(?P<pre>" + CUR_PRE + r")?\s*(?P<n>\d[\d.,]*)\s*(?P<post>%|" + CUR_POST + r")?")
INTL_BEFORE_RE = re.compile(_AMOUNT + r"\s*" + CB_WORD, re.I)
INTL_AFTER_RE = re.compile(CB_WORD + r"(?:\s*พิเศษ)?\s*" + _AMOUNT, re.I)
KR_MAN_RE = re.compile(r"(\d+)\s*만(?:\s*(\d+)\s*천)?\s*원")
KR_CHEON_RE = re.compile(r"(\d+)\s*천\s*원")
_N = r"(\$)?(\d+(?:\.\d+)?)\s*(%)?"
# Tier table: header "Standard  Upsized", then rows like "Standard Cashback 1% 7%".
TIER_TABLE_RE = re.compile(r"\bstandard\W+upsized\b\W+[A-Za-z][A-Za-z &'-]{0,40}?\s" + _N + r"\s+" + _N, re.I)
STANDARD_RE = re.compile(r"\bstandard\b(?![\W]+upsized)[^%$\d]{0,40}?(?P<cur>\$)?(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>%)?", re.I)
UPSIZED_RE = re.compile(r"\bupsized\b(?![^%$\d]*\bstandard\b)[^%$\d]{0,40}?(?P<cur>\$)?(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>%)?", re.I)
# Offer conditions worth showing beside a high rate: who qualifies and any stated cap.
# ShopBack's generic advice ("check carefully for exclusions and caps") names no rule, so it does not match.
TERMS_RE = re.compile(
    r"new (?:subscribers?|customers?|users?|members?|sign[- ]?ups?)|first[- ](?:time )?(?:purchase|order|transaction|booking|subscription)"
    r"|capp?ed at\s*(?:[A-Z]{0,3}\$|RM|PHP|₱|€)?\s*\d|begrenzt auf \d|max(?:imum)?\.? cashback (?:of |is |per \w+ )?(?:[A-Z]{0,3}\$)?\d"
    r"|only paid (?:upon|after|once)", re.I)
# A list item in the terms area can state a rule in more ways than free text is trusted to.
TERMS_ITEM_RE = re.compile(TERMS_RE.pattern +
    r"|first[- ]time\b|\bwithin \d+ days\b|\bmin(?:imum)?\.? (?:spend|deposit|order|balance|purchase)", re.I)
TERMS_MAX = 5
# Where conditions live on a store page: ShopBack's "Terms and exclusions" area and its parts.
# Text under any other heading (store guides, FAQs, deal round-ups) is editorial and is not read
# as a condition.
TERMS_SECTION_RE = re.compile(r"terms|exclusion|condition|eligib|disclaimer|refund|cancell", re.I)
TERMS_LEAD_RE = re.compile(r"terms|condition|exclu|eligib|qualif|won'?t get|will not get|not eligible|no cashback", re.I)
# Sentence ends that are not real ends: "e.g." and similar abbreviations
NO_SPLIT_AFTER = re.compile(r"(?:\be\.g|\bi\.e|\bincl|\betc|\bapprox|\bmin|\bmax|\bno|\bvs|\bT&Cs?)\.$", re.I)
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
        self.h1 = ""                       # the first <h1>'s text (the store name)
        self._in_h1 = False
        self.after_h1: list[str] = []      # the text blocks that follow the first <h1>
        self.tables: list[list[list[str]]] = []  # each table as rows of cell texts, top-level tables only
        self._table: list[list[str]] | None = None
        self._table_depth = 0
        self._in_cell = False
        # page text in reading order: ("text", data), ("br",) or ("item", lead, text) for each list item
        self.seq: list[tuple] = []
        self._lists: list[str] = []      # lead-in text of each open list
        self._items: list[list[str]] = []  # text of each open list item
        self._heading: list[str] | None = None  # text of the open heading, if any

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
        if tag == "table":
            self._table_depth += 1
            if self._table_depth == 1:
                self._table = []
        elif self._table is not None and self._table_depth == 1:
            if tag == "tr":
                self._table.append([])
            elif tag in ("td", "th"):
                if not self._table:
                    self._table.append([])
                self._table[-1].append("")
                self._in_cell = True
        if tag == "h1" and self.before_h1 is None:
            self.before_h1 = self._last_text
            self._in_h1 = True
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6") and not self._items:
            self._heading = []
            self.seq.append(("heading",))
        if tag in ("br", "p", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "span"):
            self.text.append(" ")
        if tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "section"):
            self.blocks.append("\n")
            if not self._items:
                self.seq.append(("br",))
        if tag in ("ul", "ol"):
            lines = [x for x in "".join(self.blocks).split("\n")[:-1] if x.strip()]
            self._lists.append(" ".join(lines[-1].split()) if lines else "")
        elif tag == "li":
            self._items.append([])

    def handle_endtag(self, tag):
        if tag == "h1" and self._in_h1:
            self._in_h1 = False
            self.after_h1.append("")
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6") and self._heading is not None:
            self.seq.append(("section", " ".join("".join(self._heading).split())))
            self._heading = None
        if tag == "li" and self._items:
            text = " ".join("".join(self._items.pop()).split())
            if text:
                self.seq.append(("item", self._lists[-1] if self._lists else "", text))
        elif tag in ("ul", "ol") and self._lists:
            self._lists.pop()
        if tag in ("td", "th"):
            self._in_cell = False
        elif tag == "table" and self._table_depth:
            self._table_depth -= 1
            if self._table_depth == 0 and self._table is not None:
                self.tables.append(self._table)
                self._table = None
                self._in_cell = False
        if tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "section"):
            self.blocks.append("\n")
            if not self._items:
                self.seq.append(("br",))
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
        if self._in_h1:
            self.h1 += data
        elif self.after_h1 and len(self.after_h1) < 12 and data.strip():
            self.after_h1.append(" ".join(data.split()))
        if self._heading is not None:
            self._heading.append(data)
        if self._items:
            self._items[-1].append(data)
        else:
            self.seq.append(("text", data, self._table_depth > 0))
        if self._in_cell and self._table and self._table[-1]:
            self._table[-1][-1] += data
        if data.strip():
            self._last_text = " ".join(data.split())
        if self._href is not None:
            self._link_text.append(data)


CELL_RATE_RE = re.compile(r"^(?:up\s+to\s+)?(?P<cur>\$)?(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>%)?(?:\s*cash\s*back)?$", re.I)
CAP_RE = re.compile(r"\b(?:capp?ed at|begrenzt auf|max(?:imum)?\.?(?: cashback)?(?: of| is)?)\s*"
                    r"(?:(?:[A-Z]{0,3}\$|RM|PHP|₱|฿|€)\s*(?P<num>\d+(?:\.\d+)?)|(?P<num2>\d+(?:[.,]\d+)?)\s*€)", re.I)


def cap_number(m) -> float:
    return float((m.group("num") or m.group("num2")).replace(",", "."))


def parse_tiers(tables: list[list[list[str]]], headline: dict | None) -> list[dict]:
    """Read ShopBack's rate table into one entry per customer group or product.

    A row with a label and one or two rates is a tier (standard rate first when two are shown);
    a row holding only "Capped at $40 per item" belongs to the tier above it. A table counts only
    when one of its rates is the page's headline rate, so other stores' offers are never read.
    """
    if not headline:
        return []
    for rows in tables:
        tiers: list[dict] = []
        # Headed "Standard  Upsized", the second rate is today's and the first is the usual one.
        # Headed "Standard" alone, any further column is a members' rate (ShopBack Plus), so the
        # standard rate is today's rate.
        upsized_col = True
        for row in rows:
            cells = [" ".join(c.split()) for c in row]
            cells = [c for c in cells if c]
            if not cells:
                continue
            if any(c.lower() == "standard" for c in cells):
                upsized_col = any(c.lower() == "upsized" for c in cells)
                continue
            rates = [m for m in (CELL_RATE_RE.match(c) for c in cells[1:]) if m]
            if rates and not CELL_RATE_RE.match(cells[0]):
                value, unit = _num(rates[-1] if upsized_col else rates[0])
                tier = {"label": cells[0], "rate": {"value": value, "unit": unit}}
                if len(rates) >= 2 and upsized_col:
                    sv, su = _num(rates[0])
                    tier["standard"] = {"value": sv, "unit": su}
                tiers.append(tier)
            elif len(cells) == 1 and tiers and CAP_RE.search(cells[0]) and "cap" not in tiers[-1]:
                tiers[-1]["cap"] = cells[0]
                tiers[-1]["cap_amount"] = cap_number(CAP_RE.search(cells[0]))
        if any(t["rate"]["value"] == headline["value"] and t["rate"]["unit"] == headline["unit"] for t in tiers):
            if len(tiers) >= 2 or any("cap" in t for t in tiers):
                return tiers
            return []
    return []


def _sentences(line: str) -> list[str]:
    """Split a line into sentences without breaking after "e.g." and similar abbreviations."""
    out: list[str] = []
    for part in re.split(r"(?<=[.!?])\s+", line):
        if out and NO_SPLIT_AFTER.search(out[-1]):
            out[-1] += " " + part
        else:
            out.append(part)
    return out


def _whole(text: str) -> bool:
    """A condition worth showing on its own: brackets closed and not ending mid-thought."""
    return (text.count("(") == text.count(")") and not NO_SPLIT_AFTER.search(text)
            and not re.search(r"[,:;(\-]$", text))


def parse_terms(seq: list[tuple]) -> list:
    """Offer conditions in page order.

    A list item is kept whole as one condition, with the sentence that introduces its list
    (such as "You won't get Cashback on:") as its lead, so it never reads out of context.
    Other text is split into sentences. Anything cut short is left out rather than shown in part.
    Only the terms area of the page is read: text under other headings is store editorial, and
    inside the rate table only cap lines count, since the table's labels are shown as tiers.
    """
    found: list = []
    seen: set[str] = set()
    line: list[str] = []
    in_table = False
    section: str | None = None  # heading above the current text; None before any heading

    def in_terms() -> bool:
        return section is None or bool(TERMS_SECTION_RE.search(section))

    def take(text, lead="", pattern=TERMS_RE):
        text = " ".join(text.split())
        if (not text or text.lower() in seen or len(text) > TERMS_LEN or not pattern.search(text)
                or text.endswith("?") or re.search(r"\bupsized\b", text, re.I) or not _whole(text)):
            return
        seen.add(text.lower())
        found.append({"lead": lead, "text": text} if lead else text)

    def flush():
        nonlocal in_table
        joined = " ".join("".join(line).split())
        if in_table:
            if CAP_RE.search(joined):
                take(joined)
        elif in_terms():
            for sentence in _sentences(joined):
                take(sentence)
        line.clear()
        in_table = False

    for entry in seq:
        kind = entry[0]
        if kind == "text":
            if entry[2] and not in_table:
                flush()
                in_table = True
            elif not entry[2] and in_table:
                flush()
            line.append(entry[1])
            continue
        flush()
        if kind == "heading":
            section = ""          # the heading's own words are never a condition
        elif kind == "section":
            section = entry[1]
        elif kind == "item":
            lead = entry[1]
            if in_terms() or TERMS_LEAD_RE.search(lead):
                take(entry[2], lead if 2 <= len(lead) <= 80 else "", TERMS_ITEM_RE)
    flush()
    return found[:TERMS_MAX]


def _num(m) -> tuple[float, str]:
    unit = "$" if m.group("cur") else "%"
    return float(m.group("num")), unit


def _intl_number(raw: str) -> float | None:
    """Read 6,5 or 1.4 as a decimal and 250.000 or 15,000 as thousands."""
    raw = raw.rstrip(".,")
    if not raw:
        return None
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw):
        raw = re.sub(r"[.,]", "", raw)
    elif "," in raw and "." not in raw:
        raw = raw.replace(",", ".")
    else:
        raw = raw.replace(",", "")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_intl_rate(text: str) -> dict | None:
    """A rate written in a ShopBack market's own language and currency, or None."""
    text = KR_MAN_RE.sub(lambda m: f"{int(m.group(1)) * 10000 + int(m.group(2) or 0) * 1000}원", text or "")
    text = KR_CHEON_RE.sub(lambda m: f"{int(m.group(1)) * 1000}원", text)
    found = []
    for rx in (INTL_BEFORE_RE, INTL_AFTER_RE):
        for m in rx.finditer(text):
            pct = m.group("post") == "%"
            money = bool(m.group("pre") or (m.group("post") and not pct))
            if pct == money:          # a bare number, or a number with both % and a currency
                continue
            value = _intl_number(m.group("n"))
            if value is None:
                continue
            found.append((m.start(), {"value": value, "unit": "%" if pct else "$", "up_to": bool(m.group("up"))}))
    if not found:
        return None
    return min(found, key=lambda f: f[0])[1]


def parse_rate_text(text: str) -> dict | None:
    """Turn "Up to 8% Cashback" into {"value": 8.0, "unit": "%", "up_to": True}.

    Reads every ShopBack market's wording and currency ("< 18% 現金回贈", "Bis zu 40€ Cashback"),
    then falls back to the plain English pattern.
    """
    rate = parse_intl_rate(text)
    if rate:
        return rate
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
    h1 = " ".join(p.h1.split())
    if headline is None and h1:
        # Some markets (ShopBack DE) write a title with no rate: the rate is the first line under the store name
        for line in p.after_h1[1:]:
            rate = parse_rate_text(line)
            if rate and re.fullmatch(r"\W*(?:" + UPTO_WORD + r"|cashback|\s|[\d.,%€$]|" + CB_WORD + "|" + CUR_PRE + "|" + CUR_POST
                                     + r")+\W*", line, re.I):
                name, headline = h1, rate
                break
    if name is None:
        tm = TITLE_RE.match(title) or TITLE_RE.match(og)
        name = h1 or (tm.group("name").strip() if tm else (title or og or None))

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
    terms = parse_terms(p.seq)
    if terms:
        result["terms"] = terms
    tiers = parse_tiers(p.tables, headline)
    if tiers:
        result["tiers"] = tiers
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


_STORE_PATH_RE = re.compile(r"/[a-z0-9][a-z0-9-]*")
_WAS_RE = re.compile(r"(?P<cur>\$)?(?P<num>\d+(?:\.\d+)?)\s*(?P<pct>%)?")


class _Cards(HTMLParser):
    """Store tiles on a listing page: each store link plus the text that follows it."""

    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = base
        self.cards: list[dict] = []
        self._skip = 0
        self._del = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag in ("del", "s", "strike"):
            self._del += 1
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            path = href[len(self.base):] if href.startswith(self.base) else href
            path = path.split("?", 1)[0].split("#", 1)[0]
            if _STORE_PATH_RE.fullmatch(path):
                self.cards.append({"slug": path[1:], "text": [], "was": []})
        if tag in ("p", "div", "span", "br", "li", "strong", "b") and self.cards:
            self.cards[-1]["text"].append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        elif tag in ("del", "s", "strike") and self._del:
            self._del -= 1

    def handle_data(self, data):
        if self._skip or not self.cards:
            return
        (self.cards[-1]["was"] if self._del else self.cards[-1]["text"]).append(data)


def parse_store_cards(raw_html: str, base_url: str) -> dict[str, dict]:
    """Read store tiles on a listing page such as /upsizes-today or /brands.

    Returns {slug: {"rate": headline, "upsized": bool, "was": rate or None}} for each tile
    that shows a rate. The store link may wrap the tile or sit beside it, so the text from
    one store link up to the next is taken as that store's tile.
    """
    p = _Cards(base_url.rstrip("/"))
    p.feed(raw_html)
    out: dict[str, dict] = {}
    for card in p.cards:
        text = " ".join("".join(card["text"]).split())
        rate = parse_rate_text(text)
        if not rate or card["slug"] in out:
            continue
        was = None
        wm = _WAS_RE.search(" ".join("".join(card["was"]).split()))
        if wm:
            value, unit = _num(wm)
            was = {"value": value, "unit": unit, "up_to": False}
        out[card["slug"]] = {"rate": rate, "upsized": bool(re.search(r"\bupsized\b", text, re.I)), "was": was}
    return out
