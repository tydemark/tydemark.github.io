"""One-off check: what ShopBack's listing pages show, read the same polite way as the collector.

Run: python3 collector/probe_lists.py
For each ShopBack site it reads robots.txt, then /upsizes-today and /all-stores where allowed,
waiting the crawl delay between requests, and prints what the pages hold. Nothing is saved.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect  # noqa: E402
import parse_shopback  # noqa: E402
import robots  # noqa: E402

PATHS = ["/upsizes-today", "/all-stores"]


def main() -> int:
    config = json.loads((HERE.parent / "config.json").read_text(encoding="utf-8"))
    ua = config["user_agent"].format(site_url=config["brand"]["site_url"].rstrip("/"))
    for sid, cfg in config["sites"].items():
        if cfg.get("kind") != "store_pages" or not cfg.get("enabled"):
            continue
        base = cfg["base_url"].rstrip("/")
        stores = json.loads((HERE.parent / "data" / sid / "stores.json").read_text(encoding="utf-8"))
        fetch = collect.Fetcher(ua, float(cfg["min_delay_seconds"]))
        print(f"\n== {sid} ({base})")
        try:
            st, txt = fetch.get(base + "/robots.txt")
            rp = robots.Robots(txt if st == 200 else "", ua)
            fetch.delay = max(fetch.delay, float(rp.crawl_delay or 0))
            print(f"robots.txt {st}, crawl delay {fetch.delay:.0f}s")
            for path in PATHS:
                url = base + path
                if not rp.can_fetch(url):
                    print(f"{path}: disallowed by robots.txt, not read")
                    continue
                st, page = fetch.get(url)
                cards = parse_shopback.parse_store_cards(page, base)
                old = parse_shopback.parse_hot_list(page, base)
                ups = {k: v for k, v in cards.items() if v["upsized"]}
                print(f"{path}: status {st}, {len(page):,} bytes, next-data {'__NEXT_DATA__' in page}, "
                      f"store tiles with a rate {len(cards)} (old reader {len(old)}), marked upsized {len(ups)}")
                differ = []
                for slug, c in cards.items():
                    cur = (stores.get(slug, {}).get("current") or {}).get("headline")
                    if not cur or (cur["value"], cur["unit"]) != (c["rate"]["value"], c["rate"]["unit"]):
                        differ.append(f"{slug} listed {c['rate']['value']:g}{c['rate']['unit']}"
                                      f" held {cur['value']:g}{cur['unit']}" if cur else f"{slug} listed, not held")
                print(f"  differ from our data: {len(differ)}")
                for line in differ[:25]:
                    print("   ", line)
                for slug in list(cards)[:5]:
                    print("   sample", slug, cards[slug])
        except collect.Blocked as e:
            print(f"refused: {e}, stopping this site")
        print(f"requests: {fetch.requests}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
