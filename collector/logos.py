#!/usr/bin/env python3
"""Store logos, taken from each store's own website.

For each store name not yet looked up (or looked up more than LOOKUP_DAYS ago),
the store's own domain is guessed from its name and the cashback site's country
(drmartens.co.nz, then drmartens.com, and so on). A guess counts only when the
home page's title or site name contains the store's name and the page is not a
domain sale page. The logo is the icon that home page declares: its Apple touch
icon first, then its largest icon, then /favicon.ico.

Nothing is read from ShopBack or Kiwiwallet. Every domain's robots.txt is
honoured, a refused or failed guess is not retried until the next lookup, and
each run is capped by time and store count.

Output: data/logos/index.json and one image per found logo in data/logos/.
Stores with no logo keep their lettermark on the site.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import robots  # noqa: E402

LOOKUP_DAYS = 30
RULE = 2  # lookups made before rule 2 could take a .com logo when the store's country site refused us
LOCAL_TLDS = (".co.nz", ".nz", ".com.au", ".com.sg", ".sg")
MAX_ICON_BYTES = 200_000
MAX_PAGE_BYTES = 1_500_000
TLDS = {"NZ": ["co.nz", "com", "nz"], "AU": ["com.au", "com"], "SG": ["com.sg", "sg", "com"]}
DROP_WORDS = r"\b(official store|official|store|online|promo codes?|discount codes?|new zealand|australia|singapore|nz|au|sg)\b"
SALE_PAGE = re.compile(r"for sale|buy this domain|domain (?:name )?is|parked|parking|coming soon|under construction", re.I)
DOMAIN_IN_NAME = re.compile(r"\b([a-z0-9][a-z0-9-]*\.(?:co\.nz|com\.au|com\.sg|com|net|nz|sg|io|co))\b", re.I)


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def logo_key(name: str) -> str:
    """The file name and index key for a store name: lower-case letters and digits."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def name_label(name: str) -> str:
    """The store's name with country and store words removed, as letters and digits."""
    s = (name or "").lower().replace("&", " and ").replace("+", " ")
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(DROP_WORDS, " ", s)
    return re.sub(r"[^a-z0-9]", "", s)


def candidates(name: str, country: str) -> list[str]:
    """Domains to try for a store, most likely first."""
    out: list[str] = []
    m = DOMAIN_IN_NAME.search(name or "")
    if m:
        out.append(m.group(1).lower())
    s = (name or "").lower().replace("&", " and ").replace("+", " ")
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(DROP_WORDS, " ", s)
    words = re.findall(r"[a-z0-9]+", s)
    labels = []
    if words:
        labels.append("".join(words))
        if len(words) > 1:
            labels.append("-".join(words))
    for label in labels:
        if len(label) < 3:
            continue
        for tld in TLDS.get(country, ["com"]):
            d = f"{label}.{tld}"
            if d not in out:
                out.append(d)
    return out


class _Head(HTMLParser):
    """Title, site name and icon links from a home page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.names: list[str] = []
        self.icons: list[dict] = []
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            if a.get("property", "").lower() == "og:site_name" or a.get("name", "").lower() == "application-name":
                self.names.append(a.get("content", ""))
        elif tag == "link" and a.get("href"):
            rel = a.get("rel", "").lower().split()
            if "apple-touch-icon" in rel or "apple-touch-icon-precomposed" in rel or "icon" in rel:
                self.icons.append({"href": a["href"], "rel": rel, "sizes": a.get("sizes", ""), "type": a.get("type", "")})

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def read_head(html: str) -> _Head:
    p = _Head()
    try:
        p.feed(html)
    except Exception:  # noqa: BLE001  (a broken page is a failed guess, not a failed run)
        pass
    return p


def names_store(head: _Head, label: str) -> bool:
    """True when the page's title or site name contains the store's name and is not a domain sale page."""
    texts = [head.title] + head.names
    if any(SALE_PAGE.search(t or "") for t in texts):
        return False
    return any(label and label in re.sub(r"[^a-z0-9]", "", (t or "").lower().replace("&", "and")) for t in texts)


def _size(icon: dict) -> int:
    if "svg" in icon["type"] or icon["href"].lower().split("?")[0].endswith(".svg"):
        return 512
    best = 0
    for m in re.finditer(r"(\d+)x(\d+)", icon["sizes"]):
        best = max(best, int(m.group(1)))
    return best


def pick_icon(head: _Head, page_url: str) -> list[str]:
    """Icon addresses to try, best first: Apple touch icon, largest icon, then /favicon.ico."""
    touch = [i for i in head.icons if any(r.startswith("apple-touch-icon") for r in i["rel"])]
    plain = [i for i in head.icons if "icon" in i["rel"]]
    ordered = sorted(touch, key=lambda i: -(_size(i) or 180)) + sorted(plain, key=lambda i: -_size(i))
    out = [urllib.parse.urljoin(page_url, i["href"]) for i in ordered if not i["href"].startswith("data:")]
    out.append(urllib.parse.urljoin(page_url, "/favicon.ico"))
    seen, uniq = set(), []
    for u in out:
        if u.startswith("https://") and u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq


def image_ext(data: bytes) -> str | None:
    """The file type of an icon, from its first bytes, or None if it is not an image we keep."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"\x00\x00\x01\x00":
        return "ico"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    head = data[:2000].lstrip().lower()
    if (head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head)) \
            and b"<script" not in data.lower() and b"javascript:" not in data.lower():
        return "svg"
    return None


class Web:
    """Plain GET requests with the collector's name, one second apart, robots.txt checked per host."""

    def __init__(self, ua: str, delay: float = 1.0):
        self.ua = ua
        self.delay = delay
        self._last = 0.0
        self.requests = 0
        self._robots: dict[str, robots.Robots | None] = {}
        self.ctx = ssl.create_default_context()

    def get(self, url: str, limit: int) -> tuple[int, str, bytes, str]:
        """Returns (status, final url, body, content type). Status 0 for a network or TLS failure."""
        wait = self._last + self.delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.requests += 1
        req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept": "*/*", "Accept-Language": "en"})
        try:
            with urllib.request.urlopen(req, timeout=15, context=self.ctx) as r:
                return r.status, r.geturl(), r.read(limit + 1), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return e.code, url, b"", ""
        except Exception:  # noqa: BLE001  (DNS, TLS and timeouts all mean "no logo from here")
            return 0, url, b"", ""
        finally:
            self._last = time.monotonic()

    def allowed(self, url: str) -> bool:
        parts = urllib.parse.urlsplit(url)
        host = parts.netloc.lower()
        if host not in self._robots:
            st, _, body, _ = self.get(f"https://{host}/robots.txt", 300_000)
            if st in (401, 403, 429, 503):
                self._robots[host] = None  # the host refused us: leave it alone
            else:
                self._robots[host] = robots.Robots(body.decode("utf-8", "replace") if st == 200 else "", self.ua)
        rp = self._robots[host]
        return rp is not None and rp.can_fetch(url)


def find_logo(web: Web, name: str, country: str) -> dict:
    label = name_label(name)
    if len(label) < 3:
        return {"status": "none", "why": "short name"}
    for domain in candidates(name, country):
        home = f"https://www.{domain}/"
        local = not domain.endswith(".com")
        if not web.allowed(home):
            if local:
                # the store's own country site exists but is closed to us: stop here rather
                # than take a logo from a .com of the same name that may be another business
                return {"status": "none", "why": "store site closed to robots"}
            continue
        st, final, body, _ = web.get(home, MAX_PAGE_BYTES)
        if st != 200 or not body:
            if local and st:
                return {"status": "none", "why": f"store site answered {st}"}
            continue
        head = read_head(body[:MAX_PAGE_BYTES].decode("utf-8", "replace"))
        if not names_store(head, label):
            continue
        for icon_url in pick_icon(head, final):
            if not web.allowed(icon_url):
                continue
            ist, _, data, _ = web.get(icon_url, MAX_ICON_BYTES)
            if ist != 200 or len(data) > MAX_ICON_BYTES or len(data) < 100:
                continue
            ext = image_ext(data)
            if ext:
                return {"status": "ok", "domain": urllib.parse.urlsplit(final).netloc.lower(),
                        "ext": ext, "data": data}
        return {"status": "none", "why": "no icon", "domain": urllib.parse.urlsplit(final).netloc.lower()}
    return {"status": "none", "why": "no site found"}


def needs_recheck(rec: dict) -> bool:
    """A logo found under the old rule on a non-country domain, looked up again under the current rule."""
    return bool(rec.get("file")) and rec.get("rule", 1) < RULE and not rec.get("domain", "").endswith(LOCAL_TLDS)


def store_names(data_dir: Path, config: dict) -> dict[str, tuple[str, str, int]]:
    """{key: (name, country, sites carrying it)} for every store with a name."""
    out: dict[str, list] = {}
    order = {"NZ": 0, "AU": 1, "SG": 2}
    for sid, cfg in config["sites"].items():
        p = data_dir / sid / "stores.json"
        if not cfg.get("enabled") or not p.exists():
            continue
        for s in json.loads(p.read_text(encoding="utf-8")).values():
            name = s.get("name")
            if not name:
                continue
            k = logo_key(name)
            if not k:
                continue
            if k not in out:
                out[k] = [name, cfg.get("country", ""), 0]
            elif order.get(cfg.get("country"), 9) < order.get(out[k][1], 9):
                out[k][1] = cfg.get("country", "")
            out[k][2] += 1
    return {k: tuple(v) for k, v in out.items()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--max-stores", type=int, default=150)
    ap.add_argument("--max-seconds", type=int, default=900)
    a = ap.parse_args()
    data_dir = Path(a.data)
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    ua = config["user_agent"].format(site_url=config["brand"]["site_url"].rstrip("/"))
    logo_dir = data_dir / "logos"
    logo_dir.mkdir(parents=True, exist_ok=True)
    index_path = logo_dir / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}

    t0 = now()
    stores = store_names(data_dir, config)

    def due(k):
        rec = index.get(k)
        if not rec:
            return True
        if rec.get("status") == "removed":
            return False  # taken down on request: never looked up again
        if needs_recheck(rec):
            return True
        checked = dt.datetime.strptime(rec["checked"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        return (t0 - checked).days >= LOOKUP_DAYS

    queue = sorted((k for k in stores if due(k)),
                   key=lambda k: (not needs_recheck(index.get(k, {})), k in index, -stores[k][2], k))[: a.max_stores]
    web = Web(ua)
    start = time.monotonic()
    found = tried = 0
    for k in queue:
        if time.monotonic() - start > a.max_seconds:
            break
        name, country, _ = stores[k]
        res = find_logo(web, name, country)
        tried += 1
        rec = {"name": name, "checked": iso(now()), "status": res["status"], "rule": RULE}
        if res.get("domain"):
            rec["domain"] = res["domain"]
        old = index.get(k, {}).get("file")
        if res["status"] == "ok":
            fname = f"{k}.{res['ext']}"
            (logo_dir / fname).write_bytes(res["data"])
            rec["file"] = fname
            found += 1
            if old and old != fname and (logo_dir / old).exists():
                (logo_dir / old).unlink()
        elif old and (logo_dir / old).exists() and not res.get("why", "").startswith("store site"):
            rec["file"] = old  # keep last month's logo when this lookup failed
            rec["status"] = "ok"
        elif old and (logo_dir / old).exists():
            (logo_dir / old).unlink()  # the store's own country site refused us: the old logo may be another business's
        index[k] = rec
        index_path.write_text(json.dumps(index, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    have = sum(1 for r in index.values() if r.get("file"))
    print(f"Looked up {tried} stores, found {found} logos, {web.requests} requests; "
          f"{have} of {len(stores)} stores have a logo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
