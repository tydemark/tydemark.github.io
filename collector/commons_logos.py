#!/usr/bin/env python3
"""Logos from Wikimedia Commons, for stores whose own site gave no usable logo.

Run by hand, not each hour: the files it finds are saved with the site in
data/logos/commons/ and listed in data/logos/commons.json, so the site never
loads anything from Wikimedia.

For each store with no logo (or one too small to show), the store's name is
looked up on Wikidata. An item counts only when it has a logo image and either
its official website matches the store's name, or its label is the store's name
and its description says it is a company, brand or similar. Only public domain
files are kept (most simple wordmarks on Commons are public domain because they
are too simple for copyright; they are still trademarks, which the site's footer
covers). The file is saved as a 250 pixel wide PNG made by Commons.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import logos  # noqa: E402

UA = "TydemarkLogoLookup/1.0 (https://tydemark.github.io; https://github.com/tydemark/tydemark.github.io/issues)"
WD = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
KINDS = re.compile(r"compan|brand|retail|store|shop|chain|airline|hotel|resort|manufactur|website|online|service|"
                   r"software|platform|marketplace|travel|corporation|business|label|maker|insurer|operator|"
                   r"supermarket|pharmac|e-commerce|subsidiary|enterprise|conglomerate|firm|app\b", re.I)
SKIP = re.compile(r"shopback|cashback|promo code|^(groceries|beauty|marketplace|home & living|everything new zealand)$", re.I)
PD = ("pd", "cc0", "public domain")
THUMB = 250  # Wikimedia serves thumbnails only at its standard widths (120, 250, 330, 500 and up)

_last = 0.0


def get_json(url: str, params: dict) -> dict:
    global _last
    wait = _last + 1.0 - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read(2_000_000).decode("utf-8"))
    except Exception:  # noqa: BLE001  (a failed lookup means no logo, not a failed run)
        return {}
    finally:
        _last = time.monotonic()


def get_bytes(url: str) -> bytes:
    global _last
    wait = _last + 1.0 - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read(logos.MAX_ICON_BYTES + 1)
    except Exception:  # noqa: BLE001
        return b""
    finally:
        _last = time.monotonic()


WIKIMEDIA_IMAGE_HOSTS = ("upload.wikimedia.org", "thumb.wikimedia.org")


def thumb_url(url: str) -> str:
    """The thumbnail address Commons gave, kept only if it is on a Wikimedia image host, without its query."""
    u = urllib.parse.urlsplit(url or "")
    if u.scheme != "https" or u.hostname not in WIKIMEDIA_IMAGE_HOSTS or u.port is not None or "@" in u.netloc:
        return ""
    return urllib.parse.urlunsplit(("https", u.hostname, u.path, "", ""))


def search_terms(name: str) -> list[str]:
    s = re.split(r"\s[\u2013\u2014|-]\s|:|\sby\s", name or "")[0]
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(logos.DROP_WORDS, " ", s, flags=re.I)
    s = " ".join(s.split())
    out = [s] if s else []
    words = s.split()
    if len(words) > 1 and len("".join(words[:-1])) >= 5:
        out.append(" ".join(words[:-1]))
    return out


def host_label(url: str) -> str:
    host = urllib.parse.urlsplit(url).netloc.lower()
    host = re.sub(r"^(www\d?|m|shop|store)\.", "", host)
    return re.sub(r"[^a-z0-9]", "", host.split(".")[0])


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower().replace("&", "and"))


def claim_values(entity: dict, prop: str) -> list[str]:
    out = []
    for c in entity.get("claims", {}).get(prop, []):
        v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(v, str):
            out.append(v)
    return out


def accepts(entity: dict, name: str, labels: set[str]) -> str | None:
    """Why an item is the store ('website' or 'name'), or None."""
    if not claim_values(entity, "P154"):
        return None
    sites = claim_values(entity, "P856")
    if any(host_label(u) in labels for u in sites):
        return "website"
    label = (entity.get("labels", {}).get("en") or {}).get("value", "")
    desc = (entity.get("descriptions", {}).get("en") or {}).get("value", "")
    if norm(label) == norm(name) or norm(label) in labels:
        if KINDS.search(desc):
            return "name"
    return None


def find(name: str, labels: set[str]) -> dict | None:
    for term in search_terms(name):
        hits = get_json(WD, {"action": "wbsearchentities", "search": term, "language": "en",
                             "type": "item", "limit": 5, "format": "json"}).get("search", [])
        ids = [h["id"] for h in hits if h.get("id")]
        if not ids:
            continue
        ents = get_json(WD, {"action": "wbgetentities", "ids": "|".join(ids), "props": "claims|labels|descriptions",
                             "languages": "en", "format": "json"}).get("entities", {})
        for qid in ids:
            e = ents.get(qid) or {}
            why = accepts(e, name, labels)
            if why:
                return {"qid": qid, "file": claim_values(e, "P154")[0], "match": why}
    return None


def file_info(title: str) -> dict:
    pages = get_json(COMMONS, {"action": "query", "titles": f"File:{title}", "prop": "imageinfo",
                               "iiprop": "url|size|extmetadata", "iiurlwidth": THUMB, "format": "json"})
    for p in (pages.get("query", {}).get("pages", {}) or {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata", {})
        return {"thumb": ii.get("thumburl", ""), "page": ii.get("descriptionurl", ""),
                "width": ii.get("thumbwidth"), "height": ii.get("thumbheight"),
                "license": (meta.get("License", {}) or {}).get("value", ""),
                "license_name": (meta.get("LicenseShortName", {}) or {}).get("value", "")}
    return {}


def public_domain(info: dict) -> bool:
    lic = (info.get("license") or "").lower()
    short = (info.get("license_name") or "").lower()
    return lic.startswith(PD) or short.startswith(PD)


def wanted(index: dict, commons: dict, stores: dict) -> list[str]:
    out = []
    for k, (name, _country, _n) in stores.items():
        if k in commons or SKIP.search(name or ""):
            continue
        rec = index.get(k, {})
        if rec.get("status") == "removed":
            continue
        if rec.get("file") and (rec.get("px") is None or rec["px"] >= logos.MIN_PX):
            continue
        out.append(k)
    def rank(k):
        rec = index.get(k, {})
        if rec.get("status") == "none":
            return 0  # the store's own site gave nothing
        if rec.get("file"):
            return 1  # a logo too small to show
        return 2  # not looked up on its own site yet
    return sorted(out, key=lambda k: (rank(k), -stores[k][2], k))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--max-seconds", type=int, default=1500)
    a = ap.parse_args()
    data_dir = Path(a.data)
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    logo_dir = data_dir / "logos"
    out_dir = logo_dir / "commons"
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path, commons_path = logo_dir / "index.json", logo_dir / "commons.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    commons = json.loads(commons_path.read_text(encoding="utf-8")) if commons_path.exists() else {}
    known = logos.load_domains()
    stores = logos.store_names(data_dir, config)
    queue = wanted(index, commons, stores)
    start = time.monotonic()
    tried = found = 0
    skipped: dict[str, int] = {}
    for k in queue:
        if time.monotonic() - start > a.max_seconds:
            break
        name = stores[k][0]
        tried += 1
        labels = {logos.name_label(name)} | {re.sub(r"[^a-z0-9]", "", d.split(".")[0]) for d in logos.candidates(name, "NZ")}
        labels |= {host_label("https://" + h) for h in known.get(k, [])}
        labels.discard("")
        hit = find(name, labels)
        if not hit:
            skipped["no Wikidata item with a logo"] = skipped.get("no Wikidata item with a logo", 0) + 1
            continue
        info = file_info(hit["file"])
        if not public_domain(info):
            skipped["logo not public domain"] = skipped.get("logo not public domain", 0) + 1
            continue
        url = thumb_url(info.get("thumb", ""))
        data = get_bytes(url) if url else b""
        if logos.image_ext(data) != "png" or len(data) > logos.MAX_ICON_BYTES:
            skipped["download failed"] = skipped.get("download failed", 0) + 1
            if skipped["download failed"] <= 3:
                print(f"download failed for {name}: {info.get('thumb', '')[:160]} ({len(data)} bytes)")
            continue
        (out_dir / f"{k}.png").write_bytes(data)
        commons[k] = {"name": name, "file": f"{k}.png", "commons_file": hit["file"], "wikidata": hit["qid"],
                      "match": hit["match"], "license": info["license_name"] or info["license"],
                      "page": info["page"], "width": info["width"], "height": info["height"]}
        found += 1
        commons_path.write_text(json.dumps(commons, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Looked up {tried} of {len(queue)} stores on Wikidata, saved {found} public domain logos; "
          f"not saved: {json.dumps(skipped)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
