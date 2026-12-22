"""Build the static site from data/ into site/out/ (or --out).

Run: python3 site/build.py
No dependencies beyond the Python standard library.

Layout:
  index.html                  every portal, plus stores paying more than usual
  {site}/index.html           all stores on one portal in one country
  {site}/store/{slug}.html    one store's history, with the same store on other portals
  free.html                   stores paying 100% or more right now
  weekly.html, weekly.xml     the week's highest rates, as a page and an RSS feed
  weekly.txt                  the same list as plain text, ready to paste into a post
  movers.html                 the largest rate increases and drops in the last 24 hours
  categories.html, category/{slug}.html   stores grouped by ShopBack's category
  {site}/store/{slug}.xml     an RSS feed of one store's rate changes
  about.html
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import shutil
from collections import Counter
from pathlib import Path

from icons import svg as icon, category_icon  # noqa: E402  (site/ is on the path when build.py runs)

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
LEARNING_DAYS = 14
FREE_AT = 100.0             # a % rate at or above this pays back the whole purchase
PATTERN_MIN_DAYS = 28       # history needed before a weekday pattern is shown
PATTERN_MIN_BOOSTS = 3
PATTERN_SHARE = 0.6
WEEKLY_TOP = 15
WEEKLY_WEEKS = 4
MOVERS_HOURS = 24
MOVERS_TOP = 15
RECENT_TOP = 20             # rows per region in the list of recent changes
FEED_ITEMS = 20
PANEL_ROWS = 6              # rows per region in each home page list
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
LOGO = ('<svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><rect width="30" height="30" rx="8" fill="#0B6E69"/>'
        '<path d="M6 19c3 0 3-3 6-3s3 3 6 3 3-3 6-3" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/>'
        '<path d="M6 11h18" stroke="#7FD1C7" stroke-width="2.2" stroke-linecap="round"/></svg>')

try:
    from zoneinfo import ZoneInfo
    NZ = ZoneInfo("Pacific/Auckland")
except Exception:  # pragma: no cover
    NZ = dt.timezone.utc

E = html.escape


def parse_iso(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def iso(t):
    return t.isoformat().replace("+00:00", "Z")


def nz_date(s):
    d = parse_iso(s)
    if not d:
        return ""
    d = d.astimezone(NZ)
    return f"{d.day} {d:%b %Y}"


def num(v):
    return f"{v:g}"


def money(v):
    """$40, $17.50, $1,000: cents shown only when there are some."""
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def amt(v, cur="$"):
    """An amount with its currency: $40, RM2, 50 kr (Swedish kronor go after the number)."""
    return f"{money(v)} {cur}" if cur == "kr" else f"{cur}{money(v)}"


def fmt(rate, cur="$", plain=False):
    if not rate:
        return "No cashback"
    v = f"{amt(rate['value'], cur)}" if rate["unit"] == "$" else f"{num(rate['value'])}%"
    if rate.get("up_to") and not plain:
        return f"Up to {v}"
    return v


def name_key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().replace("&", "and"))


def usual_rate(hist, until):
    """Rate held for the longest total time (duration weighted mode)."""
    totals = {}
    for i, h in enumerate(hist):
        start = parse_iso(h["from"])
        end = parse_iso(hist[i + 1]["from"]) if i + 1 < len(hist) else until
        key = (h["headline"]["value"], h["headline"]["unit"])
        totals[key] = totals.get(key, 0) + max((end - start).total_seconds(), 1)
    if not totals:
        return None
    (value, unit), _ = max(totals.items(), key=lambda kv: kv[1])
    return {"value": value, "unit": unit}


def verdict(cur, hist, now):
    if not cur or not hist:
        return "unknown", "No current rate"
    if (now - parse_iso(hist[0]["from"])).days < LEARNING_DAYS:
        return "learning", "Building history"
    usual = usual_rate(hist, now)
    if usual["unit"] != cur["unit"] or cur["value"] == usual["value"]:
        return "usual", "Usual rate"
    return ("high", "Higher than usual") if cur["value"] > usual["value"] else ("low", "Lower than usual")


def is_free(rate):
    return bool(rate) and rate.get("unit") == "%" and rate.get("value", 0) >= FREE_AT


def tier_who(label):
    """"new" or "existing" when a tier's label names the customers it is for."""
    low = (label or "").lower()
    if re.search(r"\bnew\b|first[- ]time", low):
        return "new"
    if re.search(r"\bexisting\b|\breturning\b", low):
        return "existing"
    return None


def tier_name(label):
    return {"new": "New customers", "existing": "Existing customers"}.get(tier_who(label), label)


def tier_line(tiers, sym):
    """"New customers 100%, existing customers 25%" for a listing row."""
    parts = []
    for i, t in enumerate(tiers):
        name = tier_name(t["label"])
        if i and tier_who(t["label"]):
            name = name.lower()
        parts.append(f"{name} {fmt(t['rate'], sym, plain=True)}")
    return ", ".join(parts)


def free_label(r, sym):
    """Badge text for a store paying 100% or more, naming who qualifies and any cap."""
    t = r.get("free_tier")
    if not t:
        c = r.get("cap")
        return f"Free after cashback up to {amt(c['amount'], sym)}" if c else "Free after cashback"
    who = tier_who(t["label"])
    cap = f" up to {amt(t['cap_amount'], sym)}" if t.get("cap_amount") else ""
    if who == "new":
        return f"Free for new customers{cap}"
    if who == "existing":
        return f"Free for existing customers{cap}"
    return f"Free after cashback{cap}" if cap else "Free after cashback"


def record_high(hist):
    """True when today's rate beats every earlier rate on record for the store."""
    if len(hist) < 2:
        return False
    cur = hist[-1]["headline"]
    before = [h["headline"]["value"] for h in hist[:-1] if h["headline"]["unit"] == cur["unit"]]
    return bool(before) and cur["value"] > max(before)


def boost_pattern(hist, usual, now):
    """The weekday a store most often goes above its usual rate, once there is enough history."""
    if not usual or not hist or (now - parse_iso(hist[0]["from"])).days < PATTERN_MIN_DAYS:
        return ""

    def above(h):
        v = h["headline"]
        return v["unit"] == usual["unit"] and v["value"] > usual["value"]
    days = [parse_iso(h["from"]).astimezone(NZ).weekday()
            for i, h in enumerate(hist) if i and above(h) and not above(hist[i - 1])]
    if len(days) < PATTERN_MIN_BOOSTS:
        return ""
    day, count = Counter(days).most_common(1)[0]
    if count / len(days) < PATTERN_SHARE:
        return ""
    return f"Most increases start on a {WEEKDAYS[day]} ({count} of {len(days)} so far)."


def week_start(t):
    """Monday 00:00 New Zealand time for the week holding t, in UTC."""
    d = t.astimezone(NZ)
    d = (d - dt.timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return d.astimezone(dt.timezone.utc)


def peak_in(hist, a, b):
    """Highest % rate a store showed between a and b."""
    best = None
    for i, h in enumerate(hist):
        start = parse_iso(h["from"])
        end = parse_iso(hist[i + 1]["from"]) if i + 1 < len(hist) else parse_iso(h.get("to") or h["from"])
        v = h["headline"]
        if end < a or start >= b or v["unit"] != "%":
            continue
        if not best or v["value"] > best["value"]:
            best = v
    return best


def rate_changes(hist):
    """(previous run, new run) pairs where the headline rate itself changed."""
    out = []
    for prev, h in zip(hist, hist[1:]):
        a, b = prev["headline"], h["headline"]
        if (a["value"], a["unit"]) != (b["value"], b["unit"]):
            out.append((prev, h))
    return out


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower().replace("&", "and")).strip("-")


def rfc822(t):
    return t.astimezone(dt.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")


def cap_unit(cap_text):
    """" per item" from "Capped at $40 per item", or "" when no unit is given."""
    m = re.search(r"\d\s*(per\s+[a-z ]{2,20}?)\s*$", cap_text or "", re.I)
    return f" {m.group(1).lower()}" if m else ""


def term_text(t):
    return t if isinstance(t, str) else t.get("text", "")


def term_whole(text):
    """False for a condition saved before conditions were kept whole, such as one cut at "(e.g."."""
    return text.count("(") == text.count(")") and not re.search(r"\b(?:e\.g|i\.e)\.$", text)


CAP_LINE = re.compile(r"^capp?ed at\b", re.I)


def term_shown(t):
    """False for a line saved before conditions were read only from the terms area: a store guide
    sentence, a question, or a rate table label such as "New Customer". Each store's next check
    replaces these with its real conditions."""
    if isinstance(t, dict):
        return True
    return bool(CAP_LINE.search(t)) or (len(t) <= 100 and t.endswith((".", "!")))


CAP_ONLY = re.compile(r"^(?:note:\s*)?(?:cashback\s+(?:is\s+)?)?capp?ed\s+at\s+(?:[A-Z]{0,3}\$|RM|PHP|₱|฿|€)\s?(?P<num>\d[\d,]*(?:\.\d+)?)"
                      r"(?:\s+(?:cashback\s+)?(?P<per>per\s+[a-z ]{2,20}?))?\s*\.?$", re.I)


def rate_cap(current, terms):
    """The most cashback paid at today's headline rate, as the cashback site lists it.

    From the rate table when it gives caps (only the rows paying the headline rate count), otherwise
    from a condition line that is only a cap, such as "Capped at $33.33 per order". Returns
    {"amount", "high", "per"} (lowest and highest cap, and " per order" or ""), or None."""
    head = current.get("headline") or {}
    if head.get("unit") != "%":
        return None
    tiers = current.get("tiers") or []
    amounts, pers = [], set()
    if any(t.get("cap_amount") for t in tiers):
        match = [t for t in tiers if t["rate"].get("value") == head.get("value") and t["rate"].get("unit") == "%"]
        if not match or not all(t.get("cap_amount") for t in match):
            return None  # some way of earning today's rate has no cap listed
        for t in match:
            amounts.append(float(t["cap_amount"]))
            pers.add(cap_unit(t.get("cap")))
    else:
        for t in terms or []:
            m = CAP_ONLY.match(term_text(t).strip())
            if m:
                amounts.append(float(m.group("num").replace(",", "")))
                pers.add(f" {m.group('per').lower()}" if m.group("per") else "")
    if not amounts:
        return None
    return {"amount": min(amounts), "high": max(amounts), "per": pers.pop() if len(pers) == 1 else ""}


def cap_text(cap, sym):
    """"capped at $33.33 per order", or "capped at $2.47 to $5" where the site lists more than one cap."""
    if not cap:
        return ""
    text = amt(cap['amount'], sym)
    if cap["high"] != cap["amount"]:
        text += f" to {amt(cap['high'], sym)}"
    return f"capped at {text}{cap['per']}"


def cap_small(cap, sym):
    return f'<small class="cap">{E(cap_text(cap, sym))}</small>' if cap else ""


def other_terms(store, tiers):
    """Offer conditions not already shown in the rate breakdown, leaving out any cut short."""
    caps = {(t.get("cap") or "").lower() for t in tiers}
    return [t for t in store.get("terms") or []
            if term_text(t).lower() not in caps and term_whole(term_text(t)) and term_shown(t)]


EXCLUSION_LEAD = re.compile(r"won'?t get|will not get|not eligible|no cashback|exclu", re.I)


def term_heading(lead, portal):
    """How a group of conditions is introduced. ShopBack's "You won't get Cashback on:" becomes
    plain wording that suits both its "Did not..." and "Purchases made..." items."""
    if not lead:
        return ""
    if EXCLUSION_LEAD.search(lead):
        return f"{portal} pays no cashback if any of these apply:"
    return lead.rstrip(":").strip() + ":"


def terms_html(terms, portal, plain=()):
    """Conditions as lists, each group of list items under the sentence that introduces it.
    plain holds extra lines (already written) to show first, ungrouped."""
    groups = [["", list(plain)]] if plain else []
    for t in terms:
        lead = "" if isinstance(t, str) else t.get("lead", "")
        if groups and groups[-1][0] == lead:
            groups[-1][1].append(term_text(t))
        else:
            groups.append([lead, [term_text(t)]])
    out = ""
    for lead, items in groups:
        head = term_heading(lead, portal)
        out += (f'<p class="lead">{E(head)}</p>' if head else "") + "<ul>" + "".join(f"<li>{E(i)}</li>" for i in items) + "</ul>"
    return out


def tier_small(r, sym):
    if len(r.get("tiers") or []) < 2:
        return ""
    return f'<small class="tiers">{E(tier_line(r["tiers"], sym))}</small>'


def chips(r):
    out = ""
    if r.get("free"):
        out += f'<span class="chip free">{E(r.get("free_text") or "Free after cashback")}</span>'
    if r.get("record"):
        out += '<span class="chip record">Best on record</span>'
    return out


AVATAR_TONES = 6


LOGOS: dict[str, str] = {}  # logo key -> file name in /logos/, filled in main()
WIDE_LOGOS: set[str] = set()  # wordmarks at least twice as wide as tall


def logo_key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


PLATFORM_MARKS: dict[str, str] = {}  # cashback site key -> its site icon in /logos/platforms/, filled in main()


def portal_mark(portal):
    """The cashback site's own small icon, shown only as a label beside its name."""
    f = PLATFORM_MARKS.get(logo_key(portal))
    return f'<img class="pm" src="/logos/platforms/{E(f)}" alt="" width="16" height="16" loading="lazy">' if f else ""


def avatar(name, size=""):
    """The store's logo from its own website, or a coloured initials badge where there is none."""
    f = LOGOS.get(logo_key(name))
    if f:
        return (f'<span class="av logo{" wide" if logo_key(name) in WIDE_LOGOS else ""}{" " + size if size else ""}" aria-hidden="true">'
                f'<img src="/logos/{E(f)}" alt="" loading="lazy" decoding="async"></span>')
    words = re.findall(r"[A-Za-z0-9]+", name or "")
    if not words:
        letters = "?"
    elif len(words) == 1:
        letters = words[0][:2]
    else:
        letters = words[0][0] + words[1][0]
    tone = sum(ord(ch) for ch in (name or "").lower()) % AVATAR_TONES
    letters = letters[:1].upper() if len(words) == 1 else letters.upper()
    return f'<span class="av t{tone}{" " + size if size else ""}" aria-hidden="true">{E(letters)}</span>'


def counted(counts, one="store", many="stores", hide=False):
    """Attributes and inner HTML for a number that follows the region selector."""
    total = counts.get("ALL", 0)
    attrs = f' data-c="{E(json.dumps(counts, separators=(",", ":")))}"' + (" data-c-hide" if hide else "")
    inner = (f'<span class="count">{total:,}</span> <span class="unit" data-one="{one}" data-many="{many}">'
             f'{one if total == 1 else many}</span>')
    return attrs, inner


def store_href(r, up=""):
    return f'{up}{r["sid"]}/store/{r["slug"]}.html'


def nz_when(s):
    """20 Dec, 9:08 pm in New Zealand time."""
    if not s:
        return ""
    d = parse_iso(s).astimezone(NZ)
    return f"{d.day} {d:%b}, {d.hour % 12 or 12}:{d:%M} {'am' if d.hour < 12 else 'pm'}"


def nz_full(s):
    """21 Dec 2026, 9:08 pm NZ time, for hover text."""
    d = parse_iso(s).astimezone(NZ)
    return f"{d.day} {d:%b %Y}, {d.hour % 12 or 12}:{d:%M} {'am' if d.hour < 12 else 'pm'} NZ time"


def ago(s, now):
    """How long ago, kept short: 40m ago, 5h ago, then 21 Dec."""
    t = parse_iso(s)
    mins = int((now - t).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 1)}m ago"
    if mins < 24 * 60:
        return f"{mins // 60}h ago"
    d = t.astimezone(NZ)
    return f"{d.day} {d:%b}"


def when_cell(s, now):
    """A short changed time that the page keeps current, with the full time on hover."""
    return f'<time data-ago datetime="{E(s)}" title="{E(nz_full(s))}">{E(ago(s, now))}</time>'


def store_cell(r, href):
    """Store name with its initials badge, for tables."""
    return f'<a class="store" href="{E(href)}">{avatar(r["name"])}<span class="nm" title="{E(r["name"])}">{E(r["name"])}</span></a>'


def chart_svg(hist, now, cur_sym, usual=None, W=720, H=240):
    pts = [h for h in hist if h["headline"]["unit"] == hist[-1]["headline"]["unit"]]
    if not pts:
        return ""
    t0 = parse_iso(pts[0]["from"])
    span = max(now, t0 + dt.timedelta(days=1)) - t0
    # room after today, so a change made in the last few hours sits inside the chart, not on its edge
    t1 = t0 + span + max(span * 0.08, dt.timedelta(hours=3))
    vmax = max(h["headline"]["value"] for h in pts) or 1
    top = vmax * 1.3
    L, R, T, B = 48, 12, 16, 30

    def x(t):
        return L + (W - L - R) * (t - t0).total_seconds() / (t1 - t0).total_seconds()

    def y(v):
        return T + (H - T - B) * (1 - v / top)

    d = []
    for i, h in enumerate(pts):
        start = parse_iso(h["from"])
        end = parse_iso(pts[i + 1]["from"]) if i + 1 < len(pts) else now
        v = h["headline"]["value"]
        d.append(f"{'M' if i == 0 else 'L'}{x(start):.1f},{y(v):.1f} L{x(end):.1f},{y(v):.1f}")
    unit = pts[-1]["headline"]["unit"]
    lab = (lambda v: f"{num(v)} kr" if cur_sym == "kr" else f"{cur_sym}{num(v)}") if unit == "$" else (lambda v: f"{num(v)}%")
    grid = "".join(
        f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="grid"/>'
        f'<text x="{L - 8}" y="{y(v) + 4:.1f}" text-anchor="end" class="axis">{E(lab(round(v, 1)))}</text>'
        for v in (0, vmax / 2, vmax))
    area = " ".join(d) + f" L{x(now):.1f},{y(0):.1f} L{x(t0):.1f},{y(0):.1f} Z"
    uline = ""
    if usual and usual["unit"] == unit:
        uline = f'<line x1="{L}" x2="{W - R}" y1="{y(usual["value"]):.1f}" y2="{y(usual["value"]):.1f}" class="usual"/>'
    # a marker where each change happened, and the latest one named
    marks = ""
    changes = [(a, b) for a, b in zip(pts, pts[1:]) if a["headline"]["value"] != b["headline"]["value"]]
    for a, b in changes:
        marks += f'<circle cx="{x(parse_iso(b["from"])):.1f}" cy="{y(b["headline"]["value"]):.1f}" r="3.5" class="mark"/>'
    if changes:
        a, b = changes[-1]
        cx = x(parse_iso(b["from"]))
        ty = min(y(a["headline"]["value"]), y(b["headline"]["value"])) - 10
        anchor = "end" if cx > W * 0.6 else "start"
        tx = cx - 8 if anchor == "end" else cx + 8
        marks += (f'<text x="{tx:.1f}" y="{max(ty, T + 10):.1f}" text-anchor="{anchor}" class="note">'
                  f'{E(nz_date(b["from"]))}: {E(lab(a["headline"]["value"]))} to {E(lab(b["headline"]["value"]))}</text>')
    xn = x(now)
    dot = f'<circle cx="{xn:.1f}" cy="{y(pts[-1]["headline"]["value"]):.1f}" r="5.5" class="dot"/>'
    return (
        f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="Cashback rate over time">'
        f'{grid}{uline}<path d="{area}" class="area"/><path d="{" ".join(d)}" class="line"/>{marks}{dot}'
        f'<text x="{L}" y="{H - 8}" class="axis">{E(nz_date(iso(t0)))}</text>'
        f'<text x="{min(xn, W - R):.1f}" y="{H - 8}" text-anchor="end" class="axis">Today</text></svg>')


REGION_OF: dict[str, str] = {}   # site id -> country code, set in main()
REGIONS: list[tuple[str, str]] = []  # (code, country name) in config order
FALLBACK_REGION = "ALL"  # visitors outside the tracked countries see every region

REGION_JS = """<script>(function(){var R=%s,F=%s,K='tdRegion',sel=document.getElementById('region');
function detect(){var tz='';try{tz=Intl.DateTimeFormat().resolvedOptions().timeZone||''}catch(e){}
var Z=[[/^(Pacific\\/(Auckland|Chatham)|NZ|NZ-CHAT)$/,'NZ'],[/^Australia\\//,'AU'],[/^(Asia\\/Singapore|Singapore)$/,'SG'],
[/^Asia\\/(Kuala_Lumpur|Kuching)$/,'MY'],[/^Asia\\/(Jakarta|Pontianak|Makassar|Jayapura)$/,'ID'],[/^Asia\\/Manila$/,'PH'],
[/^Asia\\/Bangkok$/,'TH'],[/^(Asia\\/Taipei|ROC)$/,'TW'],[/^(Asia\\/(Hong_Kong|Macau)|Hongkong)$/,'HK'],[/^(Asia\\/Seoul|ROK)$/,'KR'],
[/^(America\\/(New_York|Chicago|Denver|Phoenix|Los_Angeles|Anchorage|Juneau|Sitka|Nome|Adak|Yakutat|Metlakatla|Boise|Detroit|Menominee|Indiana\\/.+|Kentucky\\/.+|North_Dakota\\/.+)|Pacific\\/Honolulu|US\\/.+)$/,'US'],
[/^Europe\\/(Berlin|Busingen)$/,'DE'],[/^Europe\\/Stockholm$/,'SE']];
for(var z=0;z<Z.length;z++)if(Z[z][0].test(tz))return Z[z][1];
var ls=navigator.languages||[navigator.language||''];
for(var i=0;i<ls.length;i++){var m=/-([A-Z]{2})$/i.exec(ls[i]||'');if(m&&R.indexOf(m[1].toUpperCase())>-1)return m[1].toUpperCase()}return F}
function ok(c){return c==='ALL'||R.indexOf(c)>-1}
var cur;try{cur=sessionStorage.getItem(K)}catch(e){}if(!cur||!ok(cur))cur=detect();if(!ok(cur))cur='ALL';
function apply(){document.documentElement.setAttribute('data-region',cur);if(sel)sel.value=cur;
var els=document.querySelectorAll('[data-region]');for(var i=0;i<els.length;i++){var e=els[i];if(e===document.documentElement)continue;
e.hidden=!(cur==='ALL'||e.getAttribute('data-region')===cur)}
var only=document.querySelectorAll('[data-only]');for(var j=0;j<only.length;j++)only[j].hidden=only[j].getAttribute('data-only')!==cur;
var bodies=document.querySelectorAll('tbody');for(var b=0;b<bodies.length;b++){var tb=bodies[b],rows=tb.querySelectorAll('tr[data-region]');
if(!rows.length)continue;var vis=0,old=tb.querySelector('tr.none');if(old)old.remove();
var head=tb.parentNode.querySelector('thead th'),num=head&&head.textContent==='#',lim=+tb.getAttribute('data-limit')||0;
for(var r=0;r<rows.length;r++)if(!rows[r].hidden){if(lim&&vis>=lim){rows[r].hidden=true;continue}vis++;if(num)rows[r].cells[0].textContent=vis}
if(!vis){var tr=document.createElement('tr'),td=document.createElement('td');tr.className='none';
td.colSpan=tb.parentNode.querySelectorAll('thead th').length||1;td.textContent='No stores in this region at the moment.';tr.appendChild(td);tb.appendChild(tr)}}
var cs=document.querySelectorAll('[data-c]');for(var k=0;k<cs.length;k++){var el=cs[k],m=JSON.parse(el.getAttribute('data-c')),v=m[cur]||0,
t=el.querySelector('.count')||el,u=el.querySelector('.unit');t.textContent=v.toLocaleString('en');if(u)u.textContent=v===1?u.getAttribute('data-one'):u.getAttribute('data-many');
if(el.hasAttribute('data-c-hide'))el.hidden=!v}
document.dispatchEvent(new Event('tdregion'))}
if(sel)sel.addEventListener('change',function(){cur=sel.value;try{sessionStorage.setItem(K,cur)}catch(e){}apply()});
window.tdRegion=function(){return cur};apply()})();</script>"""


def tag_regions(body):
    """Mark rows and cards that belong to one country so the region selector can filter them."""
    def region_for(fragment):
        m = re.search(r'href="(?:\.\./)*([a-z0-9-]+)/(?:store/|index\.html)', fragment)
        return REGION_OF.get(m.group(1)) if m else None

    def tr(m):
        code = region_for(m.group(2))
        if not code or "data-region" in m.group(1):
            return m.group(0)
        return f'<tr{m.group(1)} data-region="{code}">{m.group(2)}</tr>'
    body = re.sub(r"<tr([^>]*)>(.*?)</tr>", tr, body, flags=re.S)

    def card(m):
        code = REGION_OF.get(m.group(1))
        return m.group(0) + (f' data-region="{code}"' if code else "")
    return re.sub(r'<a class="site-card" href="(?:\.\./)*([a-z0-9-]+)/index\.html"', card, body)


def region_picker():
    if len(REGIONS) < 2:
        return ""
    opts = "".join(f'<option value="{c}">{E(n)}</option>' for c, n in REGIONS) + '<option value="ALL">All regions</option>'
    return f'<label class="region"><span class="sr">Region</span><select id="region">{opts}</select></label>'


NAV = [("free", "free.html", "Free after cashback"), ("movers", "movers.html", "Movers"),
       ("weekly", "weekly.html", "Top this week"), ("categories", "categories.html", "Categories"),
       ("about", "about.html", "How it works")]
SITE_LINKS: list[tuple[str, str]] = []  # (site id, "ShopBack New Zealand"), set in main()


def page(brand, portals, title, body, desc, depth=0, canonical="", feed="", active=""):
    up = "../" * depth
    names = sorted(set(portals))
    owners = " or ".join(names) if len(names) < 3 else ", ".join(names[:-1]) + " or " + names[-1]
    current = ' aria-current="page"'
    nav = "".join(f'<a href="{up}{href}"{current if key == active else ""}>{E(text)}</a>' for key, href, text in NAV)
    browse = "".join(f'<li><a href="{up}{href}">{E(text)}</a></li>' for key, href, text in NAV if key != "about")
    site_links = "".join(f'<li><a href="{up}{sid}/index.html">{E(text)}</a></li>' for sid, text in SITE_LINKS)
    year = dt.datetime.now(NZ).year
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><meta name="description" content="{E(desc)}">
<meta name="theme-color" content="#0B1B2B">
{f'<meta name="google-site-verification" content="{E(brand["google_site_verification"])}">' if brand.get("google_site_verification") else ''}
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}">
{f'<link rel="canonical" href="{E(canonical)}">' if canonical else ''}
<link rel="preload" href="{up}static/fonts/inter-var.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{up}static/style.css">
<link rel="icon" href="{up}static/favicon.svg" type="image/svg+xml">
{f'<link rel="alternate" type="application/rss+xml" title="{E(title)}" href="{E(feed)}">' if feed else ''}</head>
<body><a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="wrap bar"><a class="logo" href="{up}index.html">{LOGO}<span>{E(brand['name'])}</span></a>
<nav class="nav" aria-label="Main">{nav}</nav>{region_picker()}</div></header>
<main id="main">{tag_regions(body)}</main>
<footer class="foot"><div class="wrap"><div class="foot-grid">
<div class="foot-brand"><a class="logo" href="{up}index.html">{LOGO}<span>{E(brand['name'])}</span></a><p>{E(brand.get('tagline', ''))}.</p></div>
<div><h2>Browse</h2><ul>{browse}</ul></div>
<div><h2>Cashback sites</h2><ul>{site_links}</ul></div>
<div><h2>About</h2><ul><li><a href="{up}about.html">How it works</a></li><li><a href="{up}about.html#privacy">Privacy</a></li><li><a href="{up}weekly.xml">Weekly RSS feed</a></li>{consent_link(brand)}</ul></div>
</div><div class="foot-base"><p>{E(brand['name'])} is independent and not affiliated with {E(owners)}. Confirm rates and terms on the cashback site before you buy. Store and cashback site names and logos belong to their owners. To have a logo removed, <a href="https://github.com/tydemark/tydemark.github.io/issues">open an issue on GitHub</a>.</p>
<p>&copy; {year} {E(brand['name'])}</p></div></div></footer>
{REGION_JS % (json.dumps([c for c, _ in REGIONS]), json.dumps(FALLBACK_REGION)) if len(REGIONS) > 1 else ""}{AGO_JS}{consent_banner(brand, up)}</body></html>"""


CONSENT_TEXT = {
    "analytics": "Analytics: counts visits and pages read, so we can see what people use.",
    "ads": "Advertising: lets ad partners show and measure ads, which may use cookies to tailor them.",
}


def consent_on(brand):
    return bool((brand.get("consent") or {}).get("enabled"))


def consent_link(brand):
    if not consent_on(brand):
        return ""
    return '<li><button type="button" class="consent-link" data-consent-open>Cookie settings</button></li>'


def consent_banner(brand, up=""):
    """Cookie consent banner, off unless brand.consent.enabled is true.

    Meets the GDPR, UK PECR and ePrivacy rules as they stand in 2026: Accept all and Reject all
    get equal weight, nothing is pre-ticked, nothing non-essential loads before consent, the choice
    is remembered and can be changed or withdrawn from the footer at any time. Scripts that need
    consent are listed in brand.consent.scripts as {"category": "analytics"|"ads", "src": url} and
    are only added to the page once that category is accepted.
    """
    if not consent_on(brand):
        return ""
    cfg = brand.get("consent") or {}
    cats = [c for c in cfg.get("categories", ["analytics", "ads"]) if c in CONSENT_TEXT]
    if not cats:
        return ""
    scripts = [{"category": x.get("category"), "src": x.get("src")} for x in cfg.get("scripts", [])
               if x.get("category") in cats and str(x.get("src", "")).startswith("https://")]
    version = int(cfg.get("version", 1))
    boxes = "".join(f'<label><input type="checkbox" name="{c}"> <span>{E(CONSENT_TEXT[c])}</span></label>' for c in cats)
    return f"""<div class="consent" id="consent" role="dialog" aria-modal="false" aria-labelledby="consent-title" hidden>
<h2 id="consent-title">Cookies on {E(brand['name'])}</h2>
<p>We'd like to use optional cookies for the purposes below. Nothing optional runs unless you accept. You can change your choice at any time from Cookie settings at the bottom of every page. <a href="{up}about.html#privacy">Privacy</a></p>
<fieldset hidden id="consent-choices"><legend class="sr-only">Choose cookies</legend>{boxes}</fieldset>
<div class="consent-actions"><button type="button" data-consent="reject">Reject all</button><button type="button" data-consent="accept">Accept all</button><button type="button" class="alt" data-consent="choose">Choose</button></div>
</div>
<script>(function(){{var K='tdConsent',V={version},C={json.dumps(cats)},S={json.dumps(scripts)},MAX=180*864e5,
box=document.getElementById('consent'),ch=document.getElementById('consent-choices');
function read(){{try{{var r=JSON.parse(localStorage.getItem(K)||'null');if(r&&r.v===V&&Date.now()-r.t<MAX)return r}}catch(e){{}}return null}}
function load(c){{for(var i=0;i<S.length;i++)if(c[S[i].category]&&!S[i].done){{var s=document.createElement('script');s.src=S[i].src;s.async=true;document.head.appendChild(s);S[i].done=1}}}}
function save(c){{var had=read();try{{localStorage.setItem(K,JSON.stringify({{v:V,t:Date.now(),c:c}}))}}catch(e){{}}box.hidden=true;
var withdrawn=had&&C.some(function(k){{return had.c[k]&&!c[k]}});if(withdrawn){{location.reload();return}}load(c)}}
function all(v){{var c={{}};C.forEach(function(k){{c[k]=v}});return c}}
function open(){{var r=read();C.forEach(function(k){{var i=ch.querySelector('input[name="'+k+'"]');if(i)i.checked=!!(r&&r.c[k])}});box.hidden=false;
var b=box.querySelector('button');if(b)b.focus()}}
box.addEventListener('click',function(e){{var a=e.target.getAttribute&&e.target.getAttribute('data-consent');if(!a)return;
if(a==='accept')save(all(true));else if(a==='reject')save(all(false));
else if(a==='choose'){{if(ch.hidden){{ch.hidden=false;e.target.textContent='Save choices'}}else{{var c={{}};C.forEach(function(k){{var i=ch.querySelector('input[name="'+k+'"]');c[k]=!!(i&&i.checked)}});save(c)}}}}}});
var ls=document.querySelectorAll('[data-consent-open]');for(var i=0;i<ls.length;i++)ls[i].addEventListener('click',open);
var r=read();if(r)load(r.c);else box.hidden=false}})();</script>"""


def consent_policy(brand):
    if not consent_on(brand):
        return ""
    cats = [c for c in (brand.get("consent") or {}).get("categories", ["analytics", "ads"]) if c in CONSENT_TEXT]
    items = "".join(f"<li>{E(CONSENT_TEXT[c])}</li>" for c in cats)
    return (f"<p>With your consent only, {E(brand['name'])} also uses optional cookies for:</p><ul>{items}</ul>"
            "<p>Nothing optional loads until you accept. Your choice is kept in your browser for six months. "
            "To change it, use Cookie settings at the bottom of any page.</p>\n")


AGO_JS = """<script>(function(){var M=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'],
t=document.querySelectorAll('time[data-ago]'),n=Date.now();for(var i=0;i<t.length;i++){var d=new Date(t[i].getAttribute('datetime'));
if(isNaN(d))continue;var m=Math.floor((n-d)/60000);if(m<0)continue;if(m<60)t[i].textContent=Math.max(m,1)+'m ago';
else if(m<1440)t[i].textContent=Math.floor(m/60)+'h ago'}})();</script>"""


def referral_box(site):
    r = site.get("referral") or {}
    if not r.get("url"):
        return ""
    portal = site["portal"]
    you = f" and get {E(r['you_get'])} once your first cashback is confirmed" if r.get("you_get") else ""
    return (f'<aside class="ref"><h3>New to {E(portal)}?</h3><p>Join through our referral link{you}. '
            f'Tydemark also receives a referral bonus.</p>'
            f'<a class="btn ghost" href="{E(r["url"])}" rel="sponsored nofollow">Join {E(portal)}</a></aside>')


def verdict_line(vkey, name, portal, best, sym, since=""):
    return {
        "high": f"{name} is paying above its usual rate on {portal}.",
        "low": f"{name} is paying below its usual rate on {portal}. Its best recorded rate is {fmt(best, sym, plain=True)}.",
        "usual": f"{name} is paying its usual rate on {portal}.",
        "learning": f"Tracking began on {since}. The usual rate is set once there are {LEARNING_DAYS} days of history.",
    }.get(vkey, "")


def load_site(data_dir, site_id):
    d = data_dir / site_id
    stores = json.loads((d / "stores.json").read_text(encoding="utf-8")) if (d / "stores.json").exists() else {}
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8")) if (d / "meta.json").exists() else {}
    hist = {}
    for slug, s in stores.items():
        p = d / "history" / f"{slug}.json"
        if s.get("current") and p.exists():
            hist[slug] = json.loads(p.read_text(encoding="utf-8"))
    return stores, meta, hist


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--out", default=str(HERE / "out"))
    a = ap.parse_args()

    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    brand = cfg["brand"]
    # "publish": false keeps collecting a site's rates but leaves it off the public site
    sites = {k: v for k, v in cfg["sites"].items() if v.get("enabled") and v.get("publish", True)}
    REGION_OF.clear()
    REGION_OF.update({sid: s["country"] for sid, s in sites.items()})
    REGIONS.clear()
    SITE_LINKS.clear()
    SITE_LINKS.extend((sid, f"{s_['portal']} {s_['country_name']}") for sid, s_ in sites.items())
    for s in sites.values():
        if s["country"] not in [c for c, _ in REGIONS]:
            REGIONS.append((s["country"], s["country_name"]))
    portals = [s["portal"] for s in sites.values()]
    site_url = brand["site_url"].rstrip("/")
    data_dir = Path(a.data)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copytree(HERE / "static", out / "static")
    logo_index = data_dir / "logos" / "index.json"
    if logo_index.exists():
        (out / "logos").mkdir()
        for rec in json.loads(logo_index.read_text(encoding="utf-8")).values():
            f = rec.get("file")
            if (rec.get("px") or 99) < 32:
                continue  # a 16-pixel favicon looks blurred at badge size: the initials read better
            if f and rec.get("status") != "removed" and re.fullmatch(r"[a-z0-9]+\.(png|ico|jpg|webp|gif|svg)", f) and (data_dir / "logos" / f).exists():
                shutil.copy2(data_dir / "logos" / f, out / "logos" / f)
                LOGOS[logo_key(rec.get("name"))] = f
        commons_index = data_dir / "logos" / "commons.json"
        if commons_index.exists():  # public domain logos saved from Wikimedia Commons win over small site icons
            removed = {k for k, r in json.loads(logo_index.read_text(encoding="utf-8")).items() if r.get("status") == "removed"}
            for k, rec in json.loads(commons_index.read_text(encoding="utf-8")).items():
                f = rec.get("file", "")
                if k in removed:
                    continue
                src = data_dir / "logos" / "commons" / f
                if re.fullmatch(r"[a-z0-9]+\.png", f) and src.exists():
                    old = LOGOS.get(k)
                    if old and old != f and (out / "logos" / old).exists():
                        (out / "logos" / old).unlink()
                    shutil.copy2(src, out / "logos" / f)
                    LOGOS[k] = f
                    if (rec.get("width") or 0) >= 2 * (rec.get("height") or 1):
                        WIDE_LOGOS.add(k)

    platform_index = data_dir / "logos" / "platforms.json"
    if platform_index.exists():
        for k, rec in json.loads(platform_index.read_text(encoding="utf-8")).items():
            f = rec.get("file", "")
            src = data_dir / "logos" / "platforms" / f
            if re.fullmatch(r"[a-z0-9]+\.(png|ico|jpg|webp|gif|svg)", f) and src.exists():
                (out / "logos" / "platforms").mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, out / "logos" / "platforms" / f)
                PLATFORM_MARKS[k] = f

    rows: dict[str, list] = {}
    metas = {}
    for sid in sites:
        stores, meta, hists = load_site(data_dir, sid)
        metas[sid] = meta
        rows[sid] = []
        for slug, s in sorted(stores.items(), key=lambda kv: (kv[1].get("name") or kv[0]).lower()):
            hist = hists.get(slug)
            if not hist:
                continue
            cur = s["current"]["headline"]
            usual = usual_rate(hist, now)
            vkey, vtext = verdict(cur, hist, now)
            rows[sid].append({"sid": sid, "slug": slug, "name": s.get("name") or slug, "store": s, "hist": hist,
                              "cur": cur, "usual": usual, "best": s.get("best") or cur, "v": vkey, "vt": vtext,
                              "free": is_free(cur), "record": record_high(hist),
                              "pattern": boost_pattern(hist, usual, now),
                              "changes": rate_changes(hist), "category": s.get("category"),
                              "tiers": s["current"].get("tiers") or []})
            r_ = rows[sid][-1]
            r_["cap"] = rate_cap(s["current"], s.get("terms"))
            r_["free_tier"] = next((t for t in sorted(r_["tiers"], key=lambda t: -t["rate"]["value"])
                                    if is_free(t["rate"])), None) if r_["free"] else None
            r_["free_text"] = free_label(r_, sites[sid].get("currency", "$"))

    # stores without a category of their own take one from the same store name on another site
    cat_by_name = {}
    for rs in rows.values():
        for r in rs:
            if r["category"]:
                cat_by_name.setdefault(name_key(r["name"]), r["category"])
    for rs in rows.values():
        for r in rs:
            if not r["category"]:
                r["category"] = cat_by_name.get(name_key(r["name"]))

    # the same store on other cashback sites in the same country
    by_country: dict[tuple, list] = {}
    for sid, rs in rows.items():
        for r in rs:
            by_country.setdefault((sites[sid]["country"], name_key(r["name"])), []).append(r)

    urls = [f"{site_url}/", f"{site_url}/about.html"]
    boosted = []
    for sid, site in sites.items():
        sym = site.get("currency", "$")
        label = f"{site['portal']} {site['country_name']}"
        (out / sid / "store").mkdir(parents=True)
        for r in rows[sid]:
            s, hist, cur, usual, best = r["store"], r["hist"], r["cur"], r["usual"], r["best"]
            name, vkey, vtext = r["name"], r["v"], r["vt"]
            if vkey == "high":
                boosted.append((cur["value"] / max(usual["value"], 0.1), r))
            now_cls = "now low" if vkey == "low" else "now"
            tiles = [
                ("Today", fmt(cur, sym), vtext, now_cls),
                ("Usual rate", fmt(usual, sym), "Most common rate", ""),
                ("Best recorded", fmt(best, sym, plain=True), nz_date(best.get("at")), ""),
                ("Changes", str(len(r["changes"])), f"Since {nz_date(hist[0]['from'])}", ""),
            ]
            tile_html = "".join(f'<div class="tile {c}"><span class="k">{E(k)}</span><span class="n">{E(v)}</span>'
                                f'<span class="s">{E(sub)}</span></div>' for k, v, sub, c in tiles)
            tiers = ""
            cs, cu = s["current"].get("standard"), s["current"].get("upsized")
            cur_h = s["current"].get("headline") or {}
            if (not r["tiers"] and cs and cu and cs.get("unit") == cu.get("unit") == cur_h.get("unit")
                    and cu.get("value") == cur_h.get("value") and cs.get("value", 0) < cu.get("value", 0)):
                tiers = f'<p class="note">Upsized from a standard rate of {E(fmt(cs, sym))}.</p>'
            if r["cap"] and not any(t.get("cap_amount") for t in r["tiers"]):
                tiers += f'<p class="note">Cashback at today\'s rate is {E(cap_text(r["cap"], sym))}.</p>'
            if r["pattern"]:
                tiers += f'<p class="note">{E(r["pattern"])}</p>'
            if r["tiers"]:
                trows = "".join(
                    f'<tr><td>{E(t["label"])}</td><td class="r"><b>{E(fmt(t["rate"], sym, plain=True))}</b></td>'
                    f'<td class="r dim">{E(fmt(t["standard"], sym, plain=True)) if t.get("standard") else ""}</td>'
                    f'<td class="dim">{E(amt(t["cap_amount"], sym) + cap_unit(t["cap"])) if t.get("cap_amount") else "No cap listed"}</td></tr>'
                    for t in r["tiers"])
                tiers += ('<div class="box breakdown"><h2 class="box-title">Rate breakdown</h2><table><thead><tr><th>Applies to</th>'
                          '<th class="r">Cashback</th><th class="r">Standard</th><th>Cap</th></tr></thead>'
                          f'<tbody>{trows}</tbody></table></div>')
            terms = other_terms(s, r["tiers"])
            if terms:
                tiers += ('<div class="terms"><h3>Offer conditions</h3>' + terms_html(terms, site["portal"])
                          + f'<p>Source: {E(site["portal"])} store page.</p></div>')
            others = [o for o in by_country.get((site["country"], name_key(name)), []) if o["sid"] != sid]
            elsewhere = ""
            if others:
                items = "".join(
                    f'<a href="../../{E(o["sid"])}/store/{E(o["slug"])}.html"><span><b>{portal_mark(sites[o["sid"]]["portal"])}{E(sites[o["sid"]]["portal"])}</b>'
                    f'<small>{E(o["vt"])}</small></span><strong>{E(fmt(o["cur"], sym))}{cap_small(o["cap"], sym)}</strong></a>' for o in others)
                elsewhere = (f'<section class="wrap"><div class="sec-head"><h2>{E(name)} on other cashback sites</h2></div>'
                             f'<div class="elsewhere">{items}</div></section>')

            def cls(h, i):
                if i == 0:
                    return "r up" if vkey == "high" else "r down" if vkey == "low" else "r"
                return "r"
            runs = []  # one row per headline rate, merging tier-only updates
            for h in hist:
                if runs and runs[-1]["headline"]["value"] == h["headline"]["value"] and runs[-1]["headline"]["unit"] == h["headline"]["unit"]:
                    runs[-1] = dict(runs[-1], to=h["to"])
                else:
                    runs.append(dict(h))
            log = "".join(
                f'<tr><td>{E(nz_date(h["from"]))}</td><td>{E(nz_date(h["to"]))}</td>'
                f'<td class="{cls(h, i)}">{E(fmt(h["headline"], sym))}</td></tr>'
                for i, h in enumerate(reversed(runs)))
            cat_link = (f'<a href="../../category/{E(slugify(r["category"]))}.html">{category_icon(r["category"], 18)}{E(r["category"])}</a>'
                        if r["category"] else "")
            sentence = verdict_line(vkey, name, site["portal"], best, sym, nz_date(hist[0]["from"]))
            store_url = site["base_url"].rstrip("/") + (s.get("path") or "/" + r["slug"])
            chip = f'<span class="chip {vkey}">{E(vtext)}</span>' if vkey in ("high", "low", "usual", "learning") else ""
            chip = chips(r) + chip
            body = f"""<section class="wrap page-head"><p class="crumb"><a href="../../index.html#sites">Cashback sites</a> / <a href="../index.html">{E(label)}</a></p>
<div class="title-row">{avatar(name, "lg")}<h1>{E(name)} cashback history</h1>{chip}</div><p class="lede">{E(sentence)}</p>
<p class="meta">{cat_link}<a href="{E(r['slug'])}.xml">{icon("rss", 18)}RSS feed</a></p></section>
<section class="wrap tight"><div class="tiles">{tile_html}</div>{tiers}
<div class="card"><div class="chart-head"><h2>Rate over time</h2><div class="legend"><span><i></i>Cashback rate</span><span><i class="u"></i>Usual rate</span></div></div>
{chart_svg(hist, now, sym, usual, W=1040, H=300)}</div>
<div class="cta"><a class="btn" href="{E(store_url)}" rel="nofollow">View {E(name)} on {E(site['portal'])}{icon("arrow", 18)}</a></div></section>
{elsewhere}
<section class="wrap"><div class="split"><div class="box"><h2 class="box-title">Every change</h2><table><thead><tr><th>From</th><th>Last seen</th><th class="r">Rate</th></tr></thead>
<tbody>{log}</tbody></table></div>{referral_box(site)}</div></section>"""
            desc = (f"{name} cashback on {label}: {fmt(cur, sym)} today. "
                    f"Usual rate, best recorded rate and every change since {nz_date(hist[0]['from'])}.")
            (out / sid / "store" / f"{r['slug']}.html").write_text(
                page(brand, portals, f"{name} cashback rate history, {label} | {brand['name']}", body, desc, depth=2,
                     canonical=f"{site_url}/{sid}/store/{r['slug']}.html", feed=f"{r['slug']}.xml"), encoding="utf-8")
            urls.append(f"{site_url}/{sid}/store/{r['slug']}.html")
            # RSS feed of this store's rate changes, newest first
            page_url = f"{site_url}/{sid}/store/{r['slug']}.html"
            items = ""
            for prev, h in list(reversed(r["changes"]))[:FEED_ITEMS]:
                was, new, on = fmt(prev["headline"], sym), fmt(h["headline"], sym), nz_date(h["from"])
                items += (f"<item><title>{E(f'{name} on {label}: {new}, was {was}')}</title><link>{E(page_url)}</link>"
                          f"<guid isPermaLink=\"false\">tydemark-{sid}-{r['slug']}-{h['from']}</guid>"
                          f"<pubDate>{rfc822(parse_iso(h['from']))}</pubDate>"
                          f"<description>{E(f'{name} cashback on {label} changed from {was} to {new} on {on}.')}</description></item>")
            began, feed_title = nz_date(hist[0]["from"]), f"{name} cashback rate on {label} | {brand['name']}"
            if not items:
                items = (f"<item><title>{E(f'{name} on {label}: {fmt(cur, sym)}')}</title><link>{E(page_url)}</link>"
                         f"<guid isPermaLink=\"false\">tydemark-{sid}-{r['slug']}-{hist[0]['from']}</guid>"
                         f"<pubDate>{rfc822(parse_iso(hist[0]['from']))}</pubDate>"
                         f"<description>{E(f'Tracking began on {began} at {fmt(cur, sym)}.')}</description></item>")
            (out / sid / "store" / f"{r['slug']}.xml").write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
                f"<title>{E(feed_title)}</title><link>{E(page_url)}</link>"
                f"<description>{E(f'Every cashback rate change for {name} on {label}.')}</description>{items}</channel></rss>\n",
                encoding="utf-8")

        table = "".join(
            f'<tr data-n="{E(r["name"].lower())}"><td>{store_cell(r, "store/" + r["slug"] + ".html")}</td>'
            f'<td class="r"><b>{E(fmt(r["cur"], sym))}</b>{tier_small(r, sym)}{cap_small(r["cap"], sym)}</td><td class="r dim">{E(fmt(r["usual"], sym))}</td>'
            f'<td class="r dim">{E(fmt(r["best"], sym, plain=True))}</td>'
            f'<td class="chips">{chips(r)}<span class="chip {r["v"]}">{E(r["vt"])}</span></td></tr>' for r in rows[sid])
        empty = '<tr><td colspan="5">No rates recorded yet.</td></tr>'
        meta = metas[sid]
        since = meta.get("collecting_since")
        last = (meta.get("last_run") or {}).get("finished")
        stamp = (f"Tracking {len(rows[sid])} stores since {E(nz_date(since))}. Last checked {E(nz_date(last))}."
                 if since else "Tracking starts soon.")
        ref = referral_box(site)
        body = f"""<section class="wrap page-head"><p class="crumb"><a href="../index.html#sites">Cashback sites</a></p>
<div class="title-row"><span class="flag">{E(site["country"])}</span><h1>{E(label)} cashback history</h1></div>
<p class="stamp">{stamp}</p></section>
<section class="wrap tight"><div class="box"><div class="list-head"><h2>All stores</h2>
<label class="search">{icon("search", 18)}<input id="q" type="search" placeholder="Search stores" aria-label="Search stores"></label></div>
<table class="stores"><thead><tr><th>Store</th><th class="r">Today</th><th class="r">Usual</th><th class="r">Best recorded</th><th></th></tr></thead>
<tbody>{table or empty}</tbody></table></div></section>
{f'<section class="wrap">{ref}</section>' if ref else ''}
<script>document.getElementById('q').addEventListener('input',function(e){{var q=e.target.value.toLowerCase();
document.querySelectorAll('.stores tbody tr[data-n]').forEach(function(r){{r.style.display=r.dataset.n.indexOf(q)>-1?'':'none'}})}});</script>"""
        (out / sid / "index.html").write_text(
            page(brand, portals, f"{label} cashback rate history | {brand['name']}", body,
                 f"Cashback rate history for every {label} store, with each store's usual rate and best recorded rate.",
                 depth=1, canonical=f"{site_url}/{sid}/"), encoding="utf-8")
        urls.append(f"{site_url}/{sid}/")

    boosted.sort(key=lambda b: -b[0])
    all_rows = [r for rs in rows.values() for r in rs]
    codes = [c for c, _ in REGIONS]

    def by_region(items, region_of):
        counts = {"ALL": 0, **{c: 0 for c in codes}}
        for it in items:
            counts["ALL"] += 1
            counts[region_of(it)] = counts.get(region_of(it), 0) + 1
        return counts

    def region_rows(rs, limit):
        """The first `limit` rows of each region, so every region has a full list."""
        seen: dict[str, int] = {}
        out_rs = []
        for r in rs:
            code = REGION_OF[r["sid"]]
            seen[code] = seen.get(code, 0) + 1
            if seen[code] <= limit:
                out_rs.append(r)
        return out_rs

    def sym_of(r):
        return sites[r["sid"]].get("currency", "$")

    def site_name(r):
        return f'{sites[r["sid"]]["portal"]} {sites[r["sid"]]["country"]}'

    categories: dict[str, list] = {}
    for r in all_rows:
        if r["category"]:
            categories.setdefault(r["category"], []).append(r)

    def cat_tile(c, rs, href, hide=False):
        attrs, inner = counted(by_region(rs, lambda r: REGION_OF[r["sid"]]), hide=hide)
        return (f'<a class="cat-tile" href="{E(href)}"{attrs}><span class="cat-ic">{category_icon(c)}</span>'
                f'<span class="cat-name">{E(c)}</span><span class="cat-n">{inner}</span></a>')
    cat_section = ""
    if categories:
        top = sorted(categories.items(), key=lambda kv: (-len(kv[1]), kv[0].lower()))[:12]
        cat_section = (f'<section class="wrap"><div class="sec-head"><h2>Browse by category</h2>'
                       f'<a class="more" href="categories.html">All {len(categories)} categories{icon("arrow", 16)}</a></div>'
                       f'<div class="cat-grid">{"".join(cat_tile(c, rs, "category/" + slugify(c) + ".html", hide=True) for c, rs in top)}</div></section>')

    free_rows = sorted((r for r in all_rows if r["free"]), key=lambda r: (-r["cur"]["value"], r["name"].lower()))

    def band(n_free, only):
        return (f'<section class="wrap"{only}><a class="band" href="free.html"><span class="band-ic">{icon("gift", 26)}</span>'
                f'<span class="band-text"><b>{n_free} {"store is" if n_free == 1 else "stores are"} free after cashback right now</b>'
                f'<small>100% or more back, with each offer\'s conditions.</small></span>'
                f'<span class="go">View list{icon("arrow", 18)}</span></a></section>')
    free_band = ""
    if free_rows:
        if len(REGIONS) > 1:
            free_band = band(len(free_rows), ' data-only="ALL"')
            for code, _ in REGIONS:
                n = sum(1 for r in free_rows if REGION_OF[r["sid"]] == code)
                if n:
                    free_band += band(n, f' data-only="{code}"')
        else:
            free_band = band(len(free_rows), "")

    def panel(title, ic, head_cells, body_rows, empty, more="", limit=PANEL_ROWS):
        if body_rows:
            table = (f'<table class="compact"><thead><tr>{head_cells}</tr></thead>'
                     f'<tbody data-limit="{limit}">{body_rows}</tbody></table>')
        else:
            table = f'<div class="empty">{icon(ic, 28)}<p>{empty}</p></div>'
        return (f'<div class="panel"><div class="panel-head"><h2>{icon(ic, 20)}{E(title)}</h2>{more}</div>{table}</div>')

    if boosted:
        lead = region_rows([r for _, r in boosted], PANEL_ROWS)
        lead_panel = panel("Paying more than usual", "up",
                           '<th>Store</th><th class="r">Usually</th><th class="r">Today</th>',
                           "".join(f'<tr><td>{store_cell(r, store_href(r))}<small class="site">{portal_mark(sites[r["sid"]]["portal"])}{E(site_name(r))}</small></td>'
                                   f'<td class="r dim">{E(fmt(r["usual"], sym_of(r)))}</td>'
                                   f'<td class="r"><span class="pill">{E(fmt(r["cur"], sym_of(r)))}</span>{cap_small(r["cap"], sym_of(r))}</td></tr>' for r in lead), "")
    else:
        # equal rates: uncapped first, then the higher cap, so a capped 100% does not push out an open one
        pct = sorted((r for r in all_rows if r["cur"]["unit"] == "%"),
                     key=lambda r: (-r["cur"]["value"], r["cap"] is not None, -(r["cap"] or {}).get("amount", 0), r["name"].lower()))
        lead = region_rows(pct, PANEL_ROWS)
        lead_panel = panel("Highest rates today", "trophy", '<th>Store</th><th class="r">Today</th>',
                           "".join(f'<tr><td>{store_cell(r, store_href(r))}<small class="site">{portal_mark(sites[r["sid"]]["portal"])}{E(site_name(r))}</small></td>'
                                   f'<td class="r"><span class="pill">{E(fmt(r["cur"], sym_of(r)))}</span>{cap_small(r["cap"], sym_of(r))}</td></tr>' for r in lead),
                           "No rates recorded yet.", f'<a class="more" href="weekly.html">Top this week{icon("arrow", 16)}</a>')
    recent = sorted(((parse_iso(h["from"]), prev, h, r) for r in all_rows for prev, h in r["changes"]),
                    key=lambda m: m[0], reverse=True)

    def change_rows(ms, up=""):
        return "".join(
            f'<tr><td>{store_cell(r, store_href(r, up))}<small class="site">{portal_mark(sites[r["sid"]]["portal"])}{E(site_name(r))}</small></td>'
            f'<td class="r nowrap"><span class="was">{E(fmt(prev["headline"], sym_of(r)))}</span>{icon("arrow", 14, "ic to")}'
            f'<b class="{"up" if h["headline"]["value"] > prev["headline"]["value"] else "down"}">{E(fmt(h["headline"], sym_of(r)))}</b>'
            f'{cap_small(r["cap"], sym_of(r)) if h is r["hist"][-1] or (h is r["changes"][-1][1] and h["headline"] == r["cur"]) else ""}</td>'
            f'<td class="r dim nowrap when">{when_cell(h["from"], now)}</td></tr>' for _, prev, h, r in ms)
    seen_ids: dict[str, int] = {}
    recent_shown = []
    for m in recent:
        code = REGION_OF[m[3]["sid"]]
        seen_ids[code] = seen_ids.get(code, 0) + 1
        if seen_ids[code] <= PANEL_ROWS:
            recent_shown.append(m)
    recent_panel = panel("Latest rate changes", "history", '<th>Store</th><th class="r">Rate</th><th class="r">Changed</th>',
                         change_rows(recent_shown), "No rate changes recorded yet.",
                         f'<a class="more" href="movers.html">Movers{icon("arrow", 16)}</a>')

    def site_card(sid, s):
        last = (metas[sid].get("last_run") or {}).get("finished")
        n = len(rows[sid])
        return (f'<a class="site-card" href="{E(sid)}/index.html"><span class="flag">{E(s["country"])}</span>'
                f'<span class="site-body"><span class="k">{E(s["country_name"])}</span><span class="n">{portal_mark(s["portal"])}{E(s["portal"])}</span>'
                f'<span class="s">{n:,} {"store" if n == 1 else "stores"} tracked{" &middot; checked " + E(nz_when(last)) if last else ""}</span></span>'
                f'<span class="go">{icon("arrow", 20)}</span></a>')
    site_cards = "".join(site_card(sid, s) for sid, s in sites.items())
    total = sum(len(r) for r in rows.values())
    names = sorted(set(portals))
    portal_names = ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)
    countries = []
    for s_ in sites.values():
        if s_["country_name"] not in countries:
            countries.append(s_["country_name"])
    country_text = ", ".join(countries[:-1]) + " and " + countries[-1] if len(countries) > 1 else "".join(countries)

    def stat(ic, counts, one, many):
        attrs, _ = counted(counts)
        n = counts.get("ALL", 0)
        return (f'<div class="stat"{attrs}><span class="stat-ic">{icon(ic, 22)}</span><b class="count">{n:,}</b>'
                f'<span class="unit" data-one="{one}" data-many="{many}">{one if n == 1 else many}</span></div>')
    last_runs = [(m.get("last_run") or {}).get("finished") for m in metas.values()]
    last_runs = [t for t in last_runs if t]
    updated = max(last_runs) if last_runs else ""
    stats_html = (stat("grid", by_region(all_rows, lambda r: REGION_OF[r["sid"]]), "store tracked", "stores tracked")
                  + stat("globe", by_region(list(sites.values()), lambda s_: s_["country"]), "cashback site", "cashback sites")
                  + stat("history", by_region(recent, lambda m: REGION_OF[m[3]["sid"]]), "rate change recorded", "rate changes recorded")
                  + (f'<div class="stat"><span class="stat-ic">{icon("clock", 22)}</span>'
                     f'<b><time data-local datetime="{E(updated)}">{E(nz_when(updated))}</time></b><span>last update</span></div>'
                     if updated else ""))

    # hero card: the most boosted store, else the store with the most changes
    def pick_feature(code=None):
        def mine(r):
            return code is None or REGION_OF[r["sid"]] == code
        boosted_here = [r for _, r in boosted if mine(r)]
        if boosted_here:
            return boosted_here[0]
        return max((r for rs in rows.values() for r in rs if mine(r)), key=lambda r: len(r["changes"]), default=None)

    def feature_card(feature, only=""):
        fsym = sym_of(feature)
        fsite = sites[feature["sid"]]
        flag = f'<span class="chip {feature["v"]}">{E(feature["vt"])}</span>' if feature["v"] in ("high", "low", "usual") else ""
        return (f'<a class="hero-card"{only} href="{E(store_href(feature))}">'
                f'<span class="hc-head">{avatar(feature["name"])}<span><span class="k">{E(feature["name"])}</span>'
                f'<span class="s">{portal_mark(fsite["portal"])}{E(fsite["portal"])} {E(fsite["country_name"])}</span></span>{flag}</span>'
                f'<span class="n">{E(fmt(feature["cur"], fsym))}</span>'
                f'{"<span class=hc-cap>" + E(cap_text(feature["cap"], fsym)) + "</span>" if feature["cap"] else ""}'
                f'{chart_svg(feature["hist"], now, fsym, feature["usual"], W=400, H=190)}'
                f'<span class="hc-foot"><span>Tracked since {E(nz_date(feature["hist"][0]["from"]))}</span>'
                f'<span class="go">Full history{icon("arrow", 16)}</span></span></a>')
    hero_card = ""
    feature = pick_feature()
    if feature and len(REGIONS) > 1:
        hero_card = feature_card(feature, ' data-only="ALL"')
        for code, _ in REGIONS:
            f_ = pick_feature(code)
            if f_:
                hero_card += feature_card(f_, f' data-only="{code}"')
    elif feature:
        hero_card = feature_card(feature)
    index = [{"n": r["name"], "u": store_href(r), "p": site_name(r)} for r in all_rows]
    (out / "search.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    search_js = """<script>(function(){var q=document.getElementById('hero-q'),ul=document.getElementById('hits'),idx=null;
function show(){var v=q.value.trim().toLowerCase();ul.innerHTML='';if(!v||!idx)return;
var reg=window.tdRegion?window.tdRegion():'ALL',RO=%s;
function local(s){return reg==='ALL'||RO[s.u.split('/')[0]]===reg?0:1}
var hits=idx.filter(function(s){return s.n.toLowerCase().indexOf(v)>-1}).sort(function(a,b){return local(a)-local(b)}).slice(0,8);
if(!hits.length){var li=document.createElement('li');li.className='miss';li.textContent='No store matches that name.';ul.appendChild(li);return}
hits.forEach(function(s){
var li=document.createElement('li'),a=document.createElement('a'),b=document.createElement('b'),sp=document.createElement('span');
a.href=s.u;b.textContent=s.n;sp.textContent=s.p;a.appendChild(b);a.appendChild(sp);li.appendChild(a);ul.appendChild(li)})}
q.addEventListener('focus',function(){if(!idx)fetch('search.json').then(function(r){return r.json()}).then(function(d){idx=d;show()})});
q.addEventListener('input',show);document.addEventListener('tdregion',show)})();
(function(){var t=document.querySelectorAll('time[data-local]');for(var i=0;i<t.length;i++){var d=new Date(t[i].getAttribute('datetime'));
if(!isNaN(d))t[i].textContent=d.toLocaleString('en-NZ',{day:'numeric',month:'short',hour:'numeric',minute:'2-digit'})}})();</script>""" % json.dumps(REGION_OF)
    body = f"""<section class="hero"><div class="wrap hero-grid"><div class="hero-text">
<p class="eyebrow">Cashback rate history</p>
<h1>Know a good cashback rate when you see one.</h1>
<p class="lede">{E(brand['name'])} records every cashback rate change on {E(portal_names)}, so you can see each store's usual rate, its best rate and how today compares.</p>
<form class="find" role="search" onsubmit="return false"><label for="hero-q" class="sr">Search stores</label>
<span class="find-ic">{icon("search", 20)}</span><input id="hero-q" type="search" placeholder="Search {total:,} stores" autocomplete="off"><ul id="hits"></ul></form>
<p class="quick"><a href="free.html">{icon("gift", 16)}Free after cashback</a><a href="movers.html">{icon("trend", 16)}Biggest movers</a><a href="weekly.html">{icon("trophy", 16)}Top this week</a></p></div>
{hero_card}</div></section>
<section class="wrap stats"><div class="stat-row">{stats_html}</div></section>
{free_band}
<section class="wrap"><div class="panels">{lead_panel}{recent_panel}</div></section>
{cat_section}
<section class="wrap" id="sites"><div class="sec-head"><h2>Cashback sites</h2></div><div class="cards sites">{site_cards}</div></section>
<section class="wrap how"><div class="sec-head"><h2>How it works</h2><a class="more" href="about.html">More about {E(brand['name'])}{icon("arrow", 16)}</a></div><div class="steps">
<div><span class="step-ic">{icon("clock", 24)}</span><h3>Checked every day</h3><p>Stores whose rates move are checked every few hours, and the rest once a day.</p></div>
<div><span class="step-ic">{icon("history", 24)}</span><h3>Every change recorded</h3><p>Each new rate is saved with the date it changed.</p></div>
<div><span class="step-ic">{icon("scale", 24)}</span><h3>Compared with the usual</h3><p>The usual rate is the one a store offers on the most days. Today's rate is shown against it.</p></div>
</div></section>
{search_js}"""
    (out / "index.html").write_text(page(brand, portals, f"{brand['name']}: {brand['tagline']}", body,
                                         f"Cashback rate history for {portal_names} stores in {country_text}, with each store's usual rate, best recorded rate and current offers.",
                                         canonical=f"{site_url}/"), encoding="utf-8")

    # free after cashback
    def conditions(r):
        sym = sym_of(r)
        items = []
        ft = r.get("free_tier")
        if ft:
            who = tier_who(ft["label"])
            if who == "new":
                items.append("New customers only.")
            elif who == "existing":
                items.append("Existing customers only.")
            elif len(r["tiers"]) > 1:
                items.append(f"Applies to {ft['label']} only.")
            if ft.get("cap_amount"):
                cap = f"{amt(ft['cap_amount'], sym)}"
                items.append(f"Cashback is capped at {cap}{cap_unit(ft['cap'])}, so spending above {cap} is not paid back.")
            for t in r["tiers"]:
                if t is ft:
                    continue
                capped = f", capped at {amt(t['cap_amount'], sym)}{cap_unit(t['cap'])}" if t.get("cap_amount") else ""
                items.append(f"{tier_name(t['label'])} get {fmt(t['rate'], sym, plain=True)}{capped}.")
        rest = other_terms(r["store"], r["tiers"])
        if items or rest:
            return terms_html(rest, sites[r["sid"]]["portal"], plain=items)
        return f'None listed by {E(sites[r["sid"]]["portal"])}.'

    def free_rate(r):
        ft = r.get("free_tier")
        if ft and ft.get("cap_amount"):
            return f'{fmt(ft["rate"], sym_of(r), plain=True)} up to {amt(ft["cap_amount"], sym_of(r))}'
        if not ft and r["cap"]:
            return f'{fmt(r["cur"], sym_of(r), plain=True)} up to {amt(r["cap"]["amount"], sym_of(r))}'
        return fmt(ft["rate"] if ft else r["cur"], sym_of(r), plain=bool(ft))
    free_table = "".join(
        f'<tr><td>{store_cell(r, store_href(r))}'
        f'{"<small class=tiers>" + E(r["free_text"]) + "</small>" if r.get("free_tier") and tier_who(r["free_tier"]["label"]) else ""}</td>'
        f'<td class="dim">{portal_mark(sites[r["sid"]]["portal"])}{E(site_name(r))}</td>'
        f'<td class="r"><span class="pill">{E(free_rate(r))}</span></td>'
        f'<td class="dim">{E(nz_date(r["store"].get("current_since")))}</td>'
        f'<td class="cond">{conditions(r)}</td></tr>' for r in free_rows)
    free_empty = '<tr class="none"><td colspan="5">No store is paying 100% or more at the moment.</td></tr>'
    free_body = f"""<section class="wrap page-head"><div class="title-row"><span class="head-ic">{icon("gift", 26)}</span><h1>Free after cashback</h1></div>
<p class="lede">Stores currently paying 100% or more back, highest first.</p></section>
<section class="wrap tight"><div class="box"><table class="wide"><thead><tr><th>Store</th><th>Cashback site</th><th class="r">Cashback</th><th>Since</th><th>Conditions</th></tr></thead>
<tbody>{free_table or free_empty}</tbody></table></div>
<p class="note">Offers at this level often carry a cap or apply to new customers only.</p></section>"""
    (out / "free.html").write_text(page(brand, portals, f"Free after cashback | {brand['name']}", free_body,
                                        "Stores paying 100% or more cashback right now, with each offer's conditions.",
                                        canonical=f"{site_url}/free.html", active="free"), encoding="utf-8")
    urls.append(f"{site_url}/free.html")

    # weekly top rates: the highest % rate each store reached in each New Zealand week (Monday to Sunday)
    def nz_day(t, year=False):
        d = t.astimezone(NZ)
        return f"{d.day} {d:%b %Y}" if year else f"{d.day} {d:%b}"

    def week_rows(a, b):
        out_rows = []
        for r in all_rows:
            pk = peak_in(r["hist"], a, b)
            if pk:
                out_rows.append((pk, r))
        out_rows.sort(key=lambda pr: (-pr[0]["value"], pr[1]["name"].lower()))
        return out_rows[:WEEKLY_TOP]

    first_seen = min((parse_iso(r["hist"][0]["from"]) for r in all_rows), default=now)
    this_week = week_start(now)
    weeks = []
    a = this_week
    for _ in range(WEEKLY_WEEKS + 1):
        b = a + dt.timedelta(days=7)
        if b <= first_seen:
            break
        weeks.append((a, b, week_rows(a, min(b, now))))
        a = week_start(a - dt.timedelta(hours=12))

    def week_label(a, b):
        last = (b - dt.timedelta(seconds=1))
        return f"{nz_day(a)} to {nz_day(last, year=True)}"

    def week_table(wr):
        if not wr:
            return f'<div class="empty">{icon("clock", 28)}<p>No rates recorded for this week yet.</p></div>'
        body_rows = "".join(
            f'<tr><td class="dim">{i}</td><td><span class="cell-row">{store_cell(r, store_href(r))}{chips(r)}</span></td>'
            f'<td class="dim">{portal_mark(sites[r["sid"]]["portal"])}{E(site_name(r))}</td><td class="r"><span class="pill">{E(fmt(pk, sym_of(r)))}</span></td>'
            f'<td class="r dim">{E(fmt(r["usual"], sym_of(r)))}</td><td class="r">{E(fmt(r["cur"], sym_of(r)))}{cap_small(r["cap"], sym_of(r))}</td></tr>'
            for i, (pk, r) in enumerate(wr, 1))
        return (f'<div class="box"><table class="wide"><thead><tr><th>#</th><th>Store</th><th>Cashback site</th>'
                f'<th class="r">Peak</th><th class="r">Usually</th><th class="r">Now</th></tr></thead>'
                f'<tbody>{body_rows}</tbody></table></div>')
    sections = ""
    for i, (a, b, wr) in enumerate(weeks[:2]):
        title = "This week so far" if i == 0 else "Last week"
        sections += (f'<section class="wrap{" tight" if i == 0 else ""}"><div class="sec-head"><div><h2>{title}</h2>'
                     f'<p class="sub">{E(week_label(a, b))}</p></div></div>{week_table(wr)}</section>')
    weekly_body = f"""<section class="wrap page-head"><div class="title-row"><span class="head-ic">{icon("trophy", 26)}</span><h1>Top cashback rates this week</h1></div>
<p class="lede">The highest rate each store reached on {E(portal_names)}. Weeks run Monday to Sunday, New Zealand time.</p>
<p class="meta"><a href="weekly.xml">{icon("rss", 18)}RSS feed</a></p></section>
{sections}"""
    (out / "weekly.html").write_text(page(brand, portals, f"Top cashback rates this week | {brand['name']}", weekly_body,
                                          f"This week's highest cashback rates across {portal_names}.",
                                          canonical=f"{site_url}/weekly.html", active="weekly"), encoding="utf-8")
    urls.append(f"{site_url}/weekly.html")

    def week_text(a, b, wr, so_far):
        head = f"Top cashback rates {'this week so far' if so_far else 'this week'} ({week_label(a, b)})"
        lines = [head, ""]
        for i, (pk, r) in enumerate(wr[:10], 1):
            extra = " (free after cashback)" if is_free(pk) else ""
            lines.append(f"{i}. {r['name']} on {site_name(r)}: {fmt(pk, sym_of(r))}{extra}")
        lines += ["", f"Full rate history for every store: {site_url}/weekly.html"]
        return "\n".join(lines) + "\n"

    done = [w for w in weeks if w[1] <= now and w[2]]
    pick = done[0] if done else (weeks[0] if weeks else None)
    (out / "weekly.txt").write_text(week_text(pick[0], pick[1], pick[2], pick[1] > now) if pick and pick[2]
                                    else "No rates recorded yet.\n", encoding="utf-8")
    items = ""
    for a, b, wr in weeks:
        if not wr:
            continue
        so_far = b > now
        desc = "".join(f"<li>{E(r['name'])} on {E(site_name(r))}: {E(fmt(pk, sym_of(r)))}</li>" for pk, r in wr[:10])
        items += (f"<item><title>{E(('Top cashback rates so far, ' if so_far else 'Top cashback rates, ') + week_label(a, b))}</title>"
                  f"<link>{E(site_url)}/weekly.html</link><guid isPermaLink=\"false\">tydemark-week-{a.astimezone(NZ):%Y-%m-%d}</guid>"
                  f"<pubDate>{min(b, now):%a, %d %b %Y %H:%M:%S} +0000</pubDate>"
                  f"<description>{E('<ol>' + desc + '</ol>')}</description></item>")
    (out / "weekly.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
        f"<title>{E(brand['name'])}: top cashback rates each week</title><link>{E(site_url)}/weekly.html</link>"
        f"<description>The highest cashback rates of each week across the sites {E(brand['name'])} tracks.</description>"
        f"{items}</channel></rss>\n", encoding="utf-8")

    # biggest movers: rate changes in the last 24 hours, largest relative move first
    since = now - dt.timedelta(hours=MOVERS_HOURS)
    ups, downs = [], []
    for r in all_rows:
        for prev, h in r["changes"]:
            if parse_iso(h["from"]) < since:
                continue
            a, b = prev["headline"], h["headline"]
            if a["unit"] != b["unit"]:
                continue
            ratio = (b["value"] - a["value"]) / max(a["value"], 0.1)
            (ups if ratio > 0 else downs).append((ratio, prev, h, r))
    ups.sort(key=lambda m: -m[0])
    downs.sort(key=lambda m: m[0])

    def per_region(ms, limit):
        seen: dict[str, int] = {}
        kept = []
        for m in ms:
            code = REGION_OF[m[3]["sid"]]
            seen[code] = seen.get(code, 0) + 1
            if seen[code] <= limit:
                kept.append(m)
        return kept
    change_head = '<th>Store</th><th class="r">Rate</th><th class="r">Changed</th>'
    up_panel = panel("Biggest increases", "up", change_head, change_rows(per_region(ups, MOVERS_TOP)),
                     "No store has raised its rate in the last 24 hours.", limit=MOVERS_TOP)
    down_panel = panel("Biggest drops", "down", change_head, change_rows(per_region(downs, MOVERS_TOP)),
                       "No store has lowered its rate in the last 24 hours.", limit=MOVERS_TOP)
    log_panel = panel("All recent changes", "history", change_head, change_rows(per_region(recent, RECENT_TOP)),
                      "No rate changes recorded yet.", limit=RECENT_TOP)
    movers_body = f"""<section class="wrap page-head"><div class="title-row"><span class="head-ic">{icon("trend", 26)}</span><h1>Biggest movers</h1></div>
<p class="lede">The largest cashback rate increases and drops in the last 24 hours, ranked by size of change. Times are New Zealand time.</p></section>
<section class="wrap tight"><div class="panels">{up_panel}{down_panel}</div></section>
<section class="wrap">{log_panel}</section>"""
    (out / "movers.html").write_text(page(brand, portals, f"Biggest cashback rate movers today | {brand['name']}", movers_body,
                                          f"The largest cashback rate increases and drops in the last 24 hours across {portal_names}.",
                                          canonical=f"{site_url}/movers.html", active="movers"), encoding="utf-8")
    urls.append(f"{site_url}/movers.html")

    # category pages
    (out / "category").mkdir()
    cat_cards = ""
    for c, rs in sorted(categories.items(), key=lambda kv: kv[0].lower()):
        rs = sorted(rs, key=lambda r: (r["name"].lower(), r["sid"]))
        rows_html = "".join(
            f'<tr><td>{store_cell(r, store_href(r, "../"))}</td>'
            f'<td class="dim">{portal_mark(sites[r["sid"]]["portal"])}{E(site_name(r))}</td><td class="r"><b>{E(fmt(r["cur"], sym_of(r)))}</b>{tier_small(r, sym_of(r))}{cap_small(r["cap"], sym_of(r))}</td>'
            f'<td class="r dim">{E(fmt(r["usual"], sym_of(r)))}</td>'
            f'<td class="chips">{chips(r)}<span class="chip {r["v"]}">{E(r["vt"])}</span></td></tr>' for r in rs)
        c_attrs, c_inner = counted(by_region(rs, lambda r: REGION_OF[r["sid"]]))
        body_c = f"""<section class="wrap page-head"><p class="crumb"><a href="../categories.html">Categories</a></p>
<div class="title-row"><span class="head-ic">{category_icon(c, 26)}</span><h1>{E(c)} cashback rates</h1></div>
<p class="lede"><span{c_attrs}>{c_inner}</span> on {E(portal_names)}, with today's rate and the usual rate.</p></section>
<section class="wrap tight"><div class="box"><table class="wide"><thead><tr><th>Store</th><th>Cashback site</th>
<th class="r">Today</th><th class="r">Usual</th><th></th></tr></thead><tbody>{rows_html}</tbody></table></div></section>"""
        slug_c = slugify(c)
        (out / "category" / f"{slug_c}.html").write_text(
            page(brand, portals, f"{c} cashback rates | {brand['name']}", body_c,
                 f"Current and usual cashback rates for {len(rs)} {c.lower()} stores on {portal_names}.",
                 depth=1, canonical=f"{site_url}/category/{slug_c}.html", active="categories"), encoding="utf-8")
        urls.append(f"{site_url}/category/{slug_c}.html")
        cat_cards += cat_tile(c, rs, f"category/{slug_c}.html", hide=True)
    cats_body = f"""<section class="wrap page-head"><div class="title-row"><span class="head-ic">{icon("grid", 26)}</span><h1>Categories</h1></div>
<p class="lede">Stores grouped by the category ShopBack lists them under.</p></section>
<section class="wrap tight">{f'<div class="cat-grid">{cat_cards}</div>' if cat_cards else '<p class="note">No categories recorded yet.</p>'}</section>"""
    (out / "categories.html").write_text(page(brand, portals, f"Cashback rates by category | {brand['name']}", cats_body,
                                              f"Cashback rates by store category across {portal_names}.",
                                              canonical=f"{site_url}/categories.html", active="categories"), encoding="utf-8")
    urls.append(f"{site_url}/categories.html")

    contact = brand.get("contact_email")
    names = [f"{s['portal']} {s['country_name']}" for s in sites.values()]
    portal_list = ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)
    pays = ""
    if any((s_.get("referral") or {}).get("url") for s_ in sites.values()):
        pays = ("<h2>Referral links</h2>\n<p>Links marked as referral links pay Tydemark a bonus when you join a cashback "
                "site through them and your first cashback is confirmed. There is no cost to you.</p>\n")
    about = f"""<section class="wrap page-head"><div class="title-row"><h1>How {E(brand['name'])} works</h1></div></section>
<section class="wrap tight"><div class="card prose">
<h2>What we record</h2>
<p>{E(brand['name'])} reads the public store pages of {E(portal_list)} and records each store's cashback rate. Stores whose rates move are checked every few hours, and the rest once a day. Every change is saved with its date, building a record of each store's usual rate, best rate and how often it rises.</p>
<p>The usual rate is the rate a store has offered on the most days since tracking began. A rate above it is marked Higher than usual.</p>
<p>Free after cashback marks a rate of 100% or more of the purchase price, before any cap. Best on record marks a rate higher than any previously recorded for that store.</p>
<h2>How we collect it</h2>
<p>Only pages visible without signing in are read. {E(brand['name'])} follows each site's robots.txt, including any requested delay between pages, and identifies its crawler by name. Requests are spaced out over the hour, and if a site asks for a pause, collection stops for that site until the pause is over.</p>
<h2>Before you buy</h2>
<p>Rates change without notice, and some apply only to certain products or customers. Confirm the rate and terms on the cashback site before you buy.</p>
{pays}<h2>Independent</h2>
<p>{E(brand['name'])} is not affiliated with, endorsed by or sponsored by any cashback site it tracks. All trademarks belong to their owners.</p>
<h2 id="privacy">Privacy, cookies and storage</h2>
<p>{E(brand['name'])} sets no cookies and uses no analytics, ads or tracking. Fonts, logos and scripts all load from this site.</p>
<p>The region shown is worked out in your browser from your device's time zone and language. If you pick a region, that choice is kept in your browser until you close the tab. Neither is sent to us or anyone else.</p>
<p>The site is hosted on GitHub Pages. GitHub logs visitors' IP addresses for security, as set out in <a href="https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement">GitHub's privacy statement</a>. {E(brand['name'])} has no access to those logs.</p>
{consent_policy(brand)}<p>Links to a cashback site or store take you to that site, where its own privacy policy and cookies apply.</p>
{f'<h2>Contact</h2><p><a href="mailto:{E(contact)}">{E(contact)}</a></p>' if contact else ''}
</div></section>"""
    (out / "about.html").write_text(page(brand, portals, f"How it works | {brand['name']}", about,
                                         f"How {brand['name']} records cashback rates.",
                                         canonical=f"{site_url}/about.html", active="about"), encoding="utf-8")

    (out / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                     + "".join(f"<url><loc>{E(u)}</loc></url>" for u in urls) + "</urlset>\n", encoding="utf-8")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {site_url}/sitemap.xml\n", encoding="utf-8")
    (out / ".nojekyll").write_text("")
    print(f"Built {total} store pages across {len(sites)} sites into {out}")


if __name__ == "__main__":
    main()
