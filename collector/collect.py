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

Pacing: each store has its own check interval (a few hours for stores whose
rate moves, about a day for quiet ones), requests are spread over the run
window, and a refusal or Retry-After puts the whole site on hold before the
next attempt. A refusal never fails the job. collector/health.py reads
data/<site>/meta.json and raises one GitHub issue when a site has had no
good run for a day.

Exit codes: 0 for every collection outcome, including a refusal or a layout
change (both recorded in meta.json for health.py). 1 only for a crash.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parse_kiwiwallet  # noqa: E402
import parse_others  # noqa: E402
import robots  # noqa: E402
import parse_shopback  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NOT_STORE_AFTER = 3          # consecutive no-rate checks before a slug is parked
NOT_STORE_PARK_DAYS = 30
HOT_LIST_MAX = 10
BUSY_HOURS = 6               # check interval for stores whose rate has moved recently
QUIET_HOURS = 24             # check interval for stores with no recent change
BUSY_WINDOW_DAYS = 14        # a change within this window marks a store as busy
HOLD_FIRST_HOURS = 1         # hold after a refusal: 1h, then 2h, 4h ... up to HOLD_MAX_HOURS
HOLD_MAX_HOURS = 12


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
    def __init__(self, msg: str, retry_after: float | None = None):
        super().__init__(msg)
        self.retry_after = retry_after


def retry_after_seconds(value: str | None) -> float | None:
    """Retry-After is either a number of seconds or an HTTP date."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return max(0.0, (when - now()).total_seconds())


def check_interval(store: dict, t: dt.datetime) -> dt.timedelta:
    """How long to wait before checking a store again."""
    since = parse_iso(store.get("current_since"))
    moved_recently = store.get("changes", 0) >= 1 and since and (t - since).days < BUSY_WINDOW_DAYS
    override = os.environ.get("TRACKER_INTERVAL_HOURS_OVERRIDE")
    if override is not None:
        return dt.timedelta(hours=float(override))
    return dt.timedelta(hours=BUSY_HOURS if moved_recently else QUIET_HOURS)


def needs_details(store: dict) -> bool:
    """A store with offer conditions saved before rate breakdowns and whole conditions were read."""
    return bool(store.get("terms")) and not store.get("details_read")


def is_due(store: dict, t: dt.datetime) -> bool:
    parked = parse_iso(store.get("parked_until"))
    if parked and parked > t:
        return False
    last = parse_iso(store.get("last_checked"))
    if last and needs_details(store):
        return True
    return not last or t - last >= check_interval(store, t)


def hold_for(meta: dict, retry_after: float | None) -> dt.timedelta:
    """Exponential hold after consecutive refusals, never shorter than the site's Retry-After."""
    n = max(1, int(meta.get("refusals_in_a_row", 1)))
    hours = min(HOLD_MAX_HOURS, HOLD_FIRST_HOURS * 2 ** (n - 1))
    return max(dt.timedelta(hours=hours), dt.timedelta(seconds=retry_after or 0))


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
            if status in (429, 503):
                raise Blocked(f"{status} on {url}", retry_after_seconds(e.headers.get("Retry-After"))) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            status, body = 0, str(e)
        finally:
            self._last = time.monotonic()
        if status in (401, 403, 429, 503):
            raise Blocked(f"{status} on {url}")
        return status, body


def rate_key(rec: dict) -> tuple:
    """The rate a visitor sees. Standard and upsized figures, and the "Up to" wording, are details
    of the same rate: a change in them alone is not a rate change."""
    h = rec.get("headline") or {}
    return (h.get("value"), h.get("unit"))


DETAIL_KEYS = ("headline", "standard", "upsized", "was")


def same_rate(a: dict, b: dict) -> bool:
    return rate_key(a) == rate_key(b) and not (
        bool(a.get("tiers")) and bool(b.get("tiers")) and tier_key(a) != tier_key(b))


def merge_history(hist: list) -> list:
    """Join neighbouring entries that hold the same rate. Early readings kept standard and upsized
    figures (some taken from other stores' offers on the page) and counted them as changes."""
    out: list = []
    for h in hist:
        if out and same_rate(out[-1], h):
            last = out[-1]
            last["to"] = h.get("to") or last.get("to")
            for k in DETAIL_KEYS + ("tiers",):
                if h.get(k):
                    last[k] = h[k]
                elif k != "headline":
                    last.pop(k, None)
        else:
            out.append(dict(h))
    return out


HISTORY_VERSION = 2


def tidy_histories(site_dir: Path, stores: dict, meta: dict) -> int:
    """Once per site: merge history entries saved before rate_key ignored details."""
    if meta.get("history_version") == HISTORY_VERSION:
        return 0
    fixed = 0
    for slug, store in stores.items():
        p = site_dir / "history" / f"{slug}.json"
        if not p.exists():
            continue
        hist = load_json(p, [])
        merged = merge_history(hist)
        if len(merged) != len(hist):
            save_json(p, merged)
            fixed += 1
        if merged:
            store["changes"] = len(merged) - 1
            store["current_since"] = merged[-1]["from"]
    meta["history_version"] = HISTORY_VERSION
    return fixed


def tier_key(rec: dict) -> tuple:
    return tuple((t.get("label"), t["rate"]["value"], t["rate"]["unit"], t.get("cap_amount"))
                 for t in rec.get("tiers") or [])


def record_observation(site_dir: Path, store: dict, slug: str, parsed: dict, t: dt.datetime) -> bool:
    """Append to the store's change history. Returns True if the rate changed."""
    hist_path = site_dir / "history" / f"{slug}.json"
    hist = load_json(hist_path, [])
    entry = {k: parsed[k] for k in ("headline", "standard", "upsized", "was", "tiers") if parsed.get(k)}
    # A change in one customer group's rate or cap counts as a change. Older entries recorded
    # before tiers were read have none, so the first tiered reading is not a change by itself.
    changed = not hist or not same_rate(hist[-1], entry)
    if changed:
        entry["from"] = iso(t)
        entry["to"] = iso(t)
        hist.append(entry)
    else:
        hist[-1]["to"] = iso(t)
        for k in DETAIL_KEYS + ("tiers",):
            if entry.get(k):
                hist[-1][k] = entry[k]
            elif k != "headline":
                hist[-1].pop(k, None)
    save_json(hist_path, hist)

    store["current"] = {k: v for k, v in entry.items() if k not in ("from", "to")}
    store["details_read"] = True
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
    ap.add_argument("--jitter", type=float, default=0, help="random start delay, up to this many seconds")
    ap.add_argument("--spread", type=float, default=0,
                    help="spread the batch's requests over about this many seconds")
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--data", default=str(ROOT / "data"))
    args = ap.parse_args()

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    cfg = config["sites"][args.site]
    if not cfg.get("enabled"):
        print(f"{args.site} is disabled in config.json")
        return 0
    if args.jitter > 0:
        pause = random.uniform(0, args.jitter)
        print(f"Starting in {pause:.0f}s so sites are not all checked at the same minute")
        time.sleep(pause)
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

    hold = parse_iso(meta.get("hold_until"))
    if hold and hold > t0:
        print(f"On hold after a refusal until {iso(hold)}, nothing to do")
        return 0

    tidied = tidy_histories(site_dir, stores, meta)
    if tidied:
        print(f"Merged repeated entries in {tidied} store histories")

    # robots.txt
    fetch = Fetcher(ua, min_delay)
    try:
        status, robots_txt = fetch.get(base + "/robots.txt")
    except Blocked as e:
        print(f"Refused at robots.txt: {e}")
        run["detail"] = str(e)
        _hold(meta, e)
        return _end(site_dir, run, meta, meta_path, stores, state_path, fetch, "blocked")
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
            _hold(meta, e)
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
                    if cfg.get("page_parser") == "sunshine":
                        found = parse_others.sunshine_store_paths(xml)
                    else:
                        found = {slug: None for slug in parse_shopback.parse_sitemap(xml, base)}
                    for slug, path in found.items():
                        if not is_skipped(slug, cfg) and slug not in stores:
                            stores[slug] = {"first_seen": iso(t0)}
                            if path:
                                stores[slug]["path"] = path
                            run["new_stores"] += 1
                    meta["sitemap_fetched"] = iso(t0)

        # listing pages: stores whose listed rate differs from what we hold go first
        priority = read_listings(cfg, base, fetch, allowed, stores, run, t0)

        # queue: stores whose listed rate moved first, then never-checked, then the most overdue
        def not_parked(slug):
            parked = parse_iso(stores[slug].get("parked_until"))
            return not parked or parked <= t0

        page_parser = (parse_others.parse_sunshine_page if cfg.get("page_parser") == "sunshine"
                       else parse_shopback.parse_store_page)
        rest = sorted((s for s in stores if s not in priority and is_due(stores[s], t0)),
                      key=lambda s: (not needs_details(stores[s]), stores[s].get("last_checked") or ""))
        cap = max(HOT_LIST_MAX, batch * 3 // 4)
        queue = [s for s in priority if not_parked(s)][:cap] + rest
        queue = queue[:batch]
        if args.spread > 0 and queue:
            fetch.delay = max(fetch.delay, min(args.spread / len(queue), 300.0))
        print(f"{len(queue)} stores due, {fetch.delay:.0f}s between requests")

        for slug in queue:
            store = stores[slug]
            url = base + (store.get("path") or f"/{slug}")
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
            parsed = page_parser(page)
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
        _hold(meta, e)
        result = "blocked"

    return _end(site_dir, run, meta, meta_path, stores, state_path, fetch, result)



def listing_paths(cfg: dict) -> list[str]:
    """Listing pages to read each run: the upsize page, the home page carousel, the store list."""
    paths = list(cfg.get("listing_paths") or [])
    if not paths and cfg.get("hot_list_path"):
        paths = [cfg["hot_list_path"]]
    return paths


def read_listings(cfg, base, fetch, allowed, stores, run, t0) -> list[str]:
    """Read each listing page once and return the stores whose listed rate differs from ours,
    upsized ones first. One request per page. A listed rate is only a hint: the store page
    is still read before anything is recorded."""
    upsized: list[str] = []
    other: list[str] = []
    listed = 0
    for path in listing_paths(cfg):
        url = base + path
        if not allowed(url):
            continue
        st, page = fetch.get(url)
        if st != 200:
            continue
        cards = parse_shopback.parse_store_cards(page, base)
        if not cards:
            cards = {k: {"rate": v, "upsized": False, "was": None}
                     for k, v in parse_shopback.parse_hot_list(page, base).items()}
        listed += len(cards)
        for slug, card in cards.items():
            if is_skipped(slug, cfg):
                continue
            if slug not in stores:
                stores[slug] = {"first_seen": iso(t0)}
                run["new_stores"] += 1
            cur = (stores[slug].get("current") or {}).get("headline") or {}
            rate = card["rate"]
            if (cur.get("value"), cur.get("unit")) == (rate.get("value"), rate.get("unit")):
                continue
            target = upsized if card.get("upsized") or card.get("was") else other
            if slug not in upsized and slug not in other:
                target.append(slug)
    run["listed"] = listed
    run["listed_moved"] = len(upsized) + len(other)
    return upsized + other

def _hold(meta: dict, e: Blocked) -> None:
    meta["refusals_in_a_row"] = int(meta.get("refusals_in_a_row", 0)) + 1
    until = now() + hold_for(meta, e.retry_after)
    meta["hold_until"] = iso(until)
    print(f"Holding this site until {iso(until)}")


def _end(site_dir, run, meta, meta_path, stores, state_path, fetch, result):
    run["requests"] = fetch.requests
    fetched_ok = run["checked"] - run["errors"] - run.get("pay_only", 0)
    if result == "ok" and fetched_ok >= 5 and run["no_rate"] / fetched_ok > 0.6:
        print("Most pages had no readable rate. The page layout has probably changed.")
        result = "layout"
    run["result"] = result
    if result == "ok":
        meta["last_ok"] = run["started"]
        meta["refusals_in_a_row"] = 0
        meta.pop("hold_until", None)
    _finish(site_dir, run, meta, meta_path, stores, state_path)
    print(json.dumps(run))
    if result == "layout":
        print("The list page had too few readable rates. The page layout has probably changed.")
    return 0


def collect_list_page(cfg, base, fetch, allowed, stores, site_dir, run, t0):
    """Sites that list every store and rate on list pages: Kiwiwallet and Refunder on one page,
    Mr. Rebates on one page per letter."""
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
    which = cfg.get("list_parser", "kiwiwallet")
    complete = True
    if which == "refunder":
        found = parse_others.parse_refunder_list(page, base)
    elif which == "mrrebates":
        found = parse_others.parse_mrrebates_list(page, base)
        pages = [p for p in parse_others.mrrebates_letter_paths(page) if p.split("=")[-1] != "a"]
        for path in pages:
            if not allowed(base + path):
                complete = False
                continue
            st, more = fetch.get(base + path)
            if st != 200:
                run["errors"] += 1
                complete = False
                continue
            for slug, item in parse_others.parse_mrrebates_list(more, base).items():
                if slug in found and found[slug]["path"] != item["path"]:
                    slug = f"{slug}-{item['path'].rsplit('=', 1)[-1]}"
                found.setdefault(slug, item)
        run["list_pages"] = 1 + len(pages)
    else:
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
        if complete and slug not in found and store.get("last_status") == "ok":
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
