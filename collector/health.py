"""Check whether every site has had a good collection run recently.

Run: python3 collector/health.py [--out alert.md] [--hours 24]

Writes the alert text to --out when one or more sites have had no good run
for --hours, and sets failing=true or failing=false in $GITHUB_OUTPUT. The
Collect rates workflow uses that to open one GitHub issue, keep it current
and close it once every site is collecting again.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    from zoneinfo import ZoneInfo
    NZ = ZoneInfo("Pacific/Auckland")
except Exception:  # no time zone data on this machine
    NZ = dt.timezone(dt.timedelta(hours=12))
OWNER_MENTION = "@tydemark"

REASONS = {
    "blocked": "the site refused requests",
    "layout": "pages loaded but no rates could be read, so the page layout has probably changed",
}


def parse_iso(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def nz_text(t: dt.datetime) -> str:
    local = t.astimezone(NZ)
    return f"{local.day} {local:%b %Y}, {local:%I:%M %p}".replace(" 0", " ").replace("AM", "am").replace("PM", "pm")


def site_problems(config: dict, data_dir: Path, now: dt.datetime, hours: float) -> list[dict]:
    problems = []
    for sid, cfg in config["sites"].items():
        if not cfg.get("enabled"):
            continue
        meta_path = data_dir / sid / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        last = meta.get("last_run") or {}
        last_ok = parse_iso(meta.get("last_ok"))
        if not last_ok and last.get("result") == "ok":
            last_ok = parse_iso(last.get("started"))
        since = last_ok or parse_iso(meta.get("collecting_since"))
        if not since or (now - since).total_seconds() < hours * 3600:
            continue
        reason = REASONS.get(last.get("result"), "no run has finished successfully")
        detail = last.get("detail")
        problems.append({
            "site": f'{cfg["portal"]} {cfg["country_name"]}',
            "since": since,
            "reason": f"{reason} ({detail})" if detail else reason,
            "hold_until": parse_iso(meta.get("hold_until")),
        })
    return problems


def alert_text(problems: list[dict]) -> str:
    lines = [f"{OWNER_MENTION} Tydemark has not collected rates from "
             f"{len(problems)} {'site' if len(problems) == 1 else 'sites'} for more than a day.", ""]
    for p in problems:
        line = f"- **{p['site']}:** no good run since {nz_text(p['since'])} NZ time. Last result: {p['reason']}."
        if p["hold_until"]:
            line += f" Next attempt after {nz_text(p['hold_until'])}."
        lines.append(line)
    lines += ["", "Collection keeps retrying on its own and this issue closes when every site is working again. "
              "Rates already recorded stay on the site."]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--out", default="alert.md")
    ap.add_argument("--hours", type=float, default=24)
    args = ap.parse_args()
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    now = dt.datetime.now(dt.timezone.utc)
    problems = site_problems(config, Path(args.data), now, args.hours)
    if problems:
        Path(args.out).write_text(alert_text(problems), encoding="utf-8")
        print(alert_text(problems))
    else:
        print("Every site has collected within the last day.")
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"failing={'true' if problems else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
