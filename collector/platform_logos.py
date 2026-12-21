"""Save each tracked cashback site's own site icon, once, for the small label beside its name.

Run by hand, not by the hourly job. The icon is read from the cashback site's own home page,
the same way store icons are (robots.txt checked, one request a second). It is shown only at
label size beside the site's name, never as a heading, with the footer line saying Tydemark is
not affiliated with these sites and that their names and logos belong to them."""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import logos  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def portal_key(portal: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (portal or "").lower())


def main() -> int:
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    ua = config["user_agent"].format(site_url=config["brand"]["site_url"].rstrip("/"))
    web = logos.Web(ua)
    out_dir = ROOT / "data" / "logos" / "platforms"
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir.parent / "platforms.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    homes: dict[str, list[str]] = {}
    for s in config["sites"].values():
        if s.get("enabled"):
            homes.setdefault(portal_key(s["portal"]), []).append(s["base_url"].rstrip("/") + "/")
    for key, urls in homes.items():
        res = {"status": "none", "why": "no home page answered"}
        for home in urls:
            if not web.allowed(home):
                res = {"status": "none", "why": "closed to robots"}
                continue
            st, final, body, _ = web.get(home, logos.MAX_PAGE_BYTES)
            if st != 200 or not body:
                res = {"status": "none", "why": f"home page answered {st}"}
                continue
            head = logos.read_head(body[: logos.MAX_PAGE_BYTES].decode("utf-8", "replace"))
            res = logos._icon_from(web, head, final, urllib.parse.urlsplit(final).netloc.lower())
            if res.get("status") == "ok":
                break
        if res.get("status") == "ok":
            f = f"{key}.{res['ext']}"
            (out_dir / f).write_bytes(res["data"])
            index[key] = {"file": f, "domain": res["domain"], "px": res.get("px"), "saved": logos.iso(logos.now())}
            print(f"{key}: saved {f} from {res['domain']} ({res.get('px')} px)")
        else:
            print(f"{key}: no icon ({res.get('why')})")
    index_path.write_text(json.dumps(index, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
