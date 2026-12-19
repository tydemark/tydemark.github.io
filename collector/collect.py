"""Collect cashback rates for one site and store them as change history.

Run: python3 collector/collect.py --site shopback-nz [--batch 20]

Each run:
  1. reads robots.txt and honours its rules and crawl delay (never faster
     than min_delay_seconds from config.json)
  2. refreshes the store list from the sitemap once a week
  3. reads the all-stores page once and moves stores whose listed rate
     changed to the front of the queue
  4. checks the stores that were checked longest ago, one request at a time
  5. writes data/<site>/stores.json, data/<site>/history/<slug>.json and
     appends a line to data/<site>/runs.jsonl

Exit codes: 0 ok, 2 the site refused or rate limited us (run stopped early),
3 most pages fetched fine but no rates parsed (page layout probably changed).
GitHub emails the repo owner when a scheduled run fails, which is the alert.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parse_kiwiwallet  # noqa: E402
import robots  # noqa: E402
import parse_shopback  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NOT_STORE_AFTER = 3          # consecutive no-rate checks before a slug is parked
NOT_STORE_PARK_DAYS = 30
HOT_LIST_MAX = 10


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t: dt.datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def parse_iso(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


class Blocked(Exception):
    pass


class Fetcher:
    def __init__(self, user_agent: str, min_delay: float):
        self.ua = user_agent
        self.delay = min_delay
        self._last = 0.0
        self.requests = 0

    def get(self, url: str) -> tuple[int, str]:
        wait = self._last + self.delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={
            "User-Agent": self.ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-NZ,en;q=0.8",
        })
        self.requests += 1
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                body = resp.read().decode(resp.headers.get_content_charset() or "utf-8", "replace")
                status = resp.status
        except urllib.error.HTTPError as e:
            status, body = e.code, ""
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            status, body = 0, str(e)
        finally:
            self._last = time.monotonic()
        if status in (401, 403, 429, 503):
            raise Blocked(f"{status} on {url}")
        return status, body


def rate_key(rec: dict) -> tuple:
    h = rec.get("headline") or {}
    s = rec.get("standard") or {}
    u = rec.get("upsized") or {}
    return (h.get("value"), h.get("unit"), h.get("up_to"), s.get("value"), u.get("value"))


def record_observation(site_dir: Path, store: dict, slug: str, parsed: dict, t: dt.datetime) -> bool:
    """Append to the store's change history. Returns True if the rate changed."""
    hist_path = site_dir / "history" / f"{slug}.json"
    hist = load_json(hist_path, [])
    entry = {k: parsed[k] for k in ("headline", "standard", "upsized", "was") if parsed.get(k)}
    changed = not hist or rate_key(hist[-1]) != rate_key(entry)
    if changed:
        entry["from"] = iso(t)
        entry["to"] = iso(t)
        hist.append(entry)
    else:
        hist[-1]["to"] = iso(t)
    save_json(hist_path, hist)

    store["current"] = {k: v for k, v in entry.items() if k not in ("from", "to")}
    store["current_since"] = hist[-1]["from"]
    if parsed.get("category"):
        store["category"] = parsed["category"]
    if parsed.get("terms"):
        store["terms"] = parsed["terms"]
    else:
        store.pop("terms", None)
    best = store.get("best")
    h = entry["headline"]
    if not best or (h["unit"] == best["unit"] and h["value"] > best["value"]):
        store["best"] = dict(h, at=iso(t))
    store["changes"] = len(hist) - 1
    return changed


def is_skipped(slug: str, cfg: dict) -> bool:
    if slug in cfg.get("skip_slugs", []):
        return True
    return any(re.search(p, slug) for p in cfg.get("skip_slug_patterns", []))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default="shopback-nz")
    ap.add_argument("--batch", type=int)
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--data", default=str(ROOT / "data"))
    args = ap.parse_args()

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    cfg = config["sites"][args.site]
    if not cfg.get("enabled"):
        print(f"{args.site} is disabled in config.json")
        return 0
    base = os.environ.get("TRACKER_BASE_URL_OVERRIDE") or cfg["base_url"]
    base = base.rstrip("/")
    ua = config["user_agent"].format(site_url=config["brand"]["site_url"].rstrip("/"))
    min_delay = float(os.environ.get("TRACKER_MIN_DELAY_OVERRIDE", cfg["min_delay_seconds"]))
    batch = args.batch or cfg.get("batch_size", 20)

    site_dir = Path(args.data) / args.site
    state_path = site_dir / "stores.json"
    meta_path = site_dir / "meta.json"
    stores: dict = load_json(state_path, {})
    meta: dict = load_json(meta_path, {})
    t0 = now()
    run = {"started": iso(t0), "checked": 0, "changed": 0, "no_rate": 0, "errors": 0, "new_stores": 0}

    # robots.txt
    fetch = Fetcher(ua, min_delay)
    try:
        status, robots_txt = fetch.get(base + "/robots.txt")
    except Blocked as e:
        print(f"Refused at robots.txt: {e}")
        run.update(result="blocked", detail=str(e))
        _finish(site_dir, run, meta, meta_path, stores, state_path)
        return 2
    rp = robots.Robots(robots_txt if status == 200 else "", ua)
    fetch.delay = max(min_delay, float(rp.crawl_delay or 0))
    allowed = rp.can_fetch
    print(f"Crawl delay {fetch.delay:.0f}s, batch {batch}")

    result = "ok"
    if cfg.get("kind") == "list_page":
        try:
            result = collect_list_page(cfg, base, fetch, allowed, stores, site_dir, run, t0)
        except Blocked as e:
            print(f"Stopped early, the site refused a request: {e}")
            run["detail"] = str(e)
            result = "blocked"
        return _end(site_dir, run, meta, meta_path, stores, state_path, fetch, result)
    try:
        # store list from the sitemap
        last_sm = parse_iso(meta.get("sitemap_fetched"))
        if not stores or not last_sm or (t0 - last_sm).days >= cfg["sitemap_refresh_days"]:
            sm_url = base + cfg["sitemap_path"]
            if allowed(sm_url):
                st, xml = fetch.get(sm_url)
                if st == 200:
                    for slug in parse_shopback.parse_sitemap(xml, base):
                        if not is_skipped(slug, cfg) and slug not in stores:
                            stores[slug] = {"first_seen": iso(t0)}
                            run["new_stores"] += 1
                    meta["sitemap_fetched"] = iso(t0)

        # hot list: stores whose listed rate differs from what we hold go first
        priority: list[str] = []
        hot_url = base + cfg.get("hot_list_path", "")
        if cfg.get("hot_list_path") and allowed(hot_url):
            st, page = fetch.get(hot_url)
            if st == 200:
                for slug, rate in parse_shopback.parse_hot_list(page, base).items():
                    if is_skipped(slug, cfg):
                        continue
                    if slug not in stores:
                        stores[slug] = {"first_seen": iso(t0)}
                        run["new_stores"] += 1
                    cur = (stores[slug].get("current") or {}).get("headline")
                    if cur != rate:
                        priority.append(slug)

        # queue: priority first, then never-checked, then oldest checked
        def due(slug):
            s = stores[slug]
            parked = parse_iso(s.get("parked_until"))
            return not parked or parked <= t0

        rest = sorted((s for s in stores if due(s) and s not in priority),
                      key=lambda s: stores[s].get("last_checked") or "")
        queue = [s for s in priority[:HOT_LIST_MAX] if due(s)] + rest
        queue = queue[:batch]

        for slug in queue:
            url = f"{base}/{slug}"
            store = stores[slug]
            if not allowed(url):
                store["parked_until"] = iso(t0 + dt.timedelta(days=NOT_STORE_PARK_DAYS))
                store["last_status"] = "disallowed"
                continue
            st, page = fetch.get(url)
            t = now()
            store["last_checked"] = iso(t)
            run["checked"] += 1
            if st == 404 or st == 410:
                store["last_status"] = "gone"
                store["parked_until"] = iso(t + dt.timedelta(days=NOT_STORE_PARK_DAYS))
                continue
            if st != 200:
                store["last_status"] = f"http_{st}"
                run["errors"] += 1
                continue
            parsed = parse_shopback.parse_store_page(page)
            if parsed.get("name"):
                store["name"] = parsed["name"]
            if parsed["status"] == "pay_only":
                store["last_status"] = "pay_only"
                store["parked_until"] = iso(t + dt.timedelta(days=NOT_STORE_PARK_DAYS))
                run["pay_only"] = run.get("pay_only", 0) + 1
                continue
            if parsed["status"] != "ok":
                store["last_status"] = "no_rate"
                store["no_rate_count"] = store.get("no_rate_count", 0) + 1
                run["no_rate"] += 1
                if store["no_rate_count"] >= NOT_STORE_AFTER:
                    store["parked_until"] = iso(t + dt.timedelta(days=NOT_STORE_PARK_DAYS))
                continue
            store["last_status"] = "ok"
            store["no_rate_count"] = 0
            store.pop("parked_until", None)
            if record_observation(site_dir, store, slug, parsed, t):
                run["changed"] += 1
    except Blocked as e:
        print(f"Stopped early, the site refused a request: {e}")
        run["detail"] = str(e)
        result = "blocked"

    return _end(site_dir, run, meta, meta_path, stores, state_path, fetch, result)


def _end(site_dir, run, meta, meta_path, stores, state_path, fetch, result):
    run["requests"] = fetch.requests
    run["result"] = result
    _finish(site_dir, run, meta, meta_path, stores, state_path)
    print(json.dumps(run))
    if result == "blocked":
        return 2
    if result == "layout":
        print("The list page had too few readable rates. The page layout has probably changed.")
        return 3
    fetched_ok = run["checked"] - run["errors"] - run.get("pay_only", 0)
    if fetched_ok >= 5 and run["no_rate"] / fetched_ok > 0.6:
        print("Most pages had no readable rate. The page layout has probably changed.")
        return 3
    return 0


def collect_list_page(cfg, base, fetch, allowed, stores, site_dir, run, t0):
    """Sites that list every store and rate on one page (Kiwiwallet)."""
    last = parse_iso(max((s.get("last_checked") or "" for s in stores.values()), default="") or None)
    every = float(cfg.get("min_hours_between_checks", 20))
    if last and (t0 - last).total_seconds() < every * 3600:
        print(f"Checked less than {every:g} hours ago, nothing to do")
        return "ok"
    url = base + cfg["list_path"]
    if not allowed(url):
        print("robots.txt does not allow the list page")
        return "ok"
    st, page = fetch.get(url)
    if st != 200:
        run["errors"] += 1
        return "ok"
    found = parse_kiwiwallet.parse_all_retailers(page, base)
    if len(found) < cfg.get("min_expected_stores", 50):
        return "layout"
    t = now()
    for slug, item in found.items():
        store = stores.setdefault(slug, {"first_seen": iso(t0)})
        if "last_checked" not in store:
            run["new_stores"] += 1
        store.update(name=item["name"], path=item["path"], last_checked=iso(t), last_status="ok")
        run["checked"] += 1
        if record_observation(site_dir, store, slug, {"headline": item["headline"]}, t):
            run["changed"] += 1
    for slug, store in stores.items():
        if slug not in found and store.get("last_status") == "ok":
            store["last_status"] = "not_listed"
    return "ok"


def _finish(site_dir, run, meta, meta_path, stores, state_path):
    run["finished"] = iso(now())
    meta.setdefault("collecting_since", run["started"])
    meta["last_run"] = run
    save_json(state_path, stores)
    save_json(meta_path, meta)
    with open(site_dir / "runs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(run, sort_keys=True) + "\n")


if __name__ == "__main__":
    sys.exit(main())
