"""robots.txt rules with longest-match semantics (RFC 9309).

Python's urllib.robotparser applies the first rule that matches, so a leading
"Allow: /" can hide every later Disallow line on some Python versions. This
reader picks the most specific (longest) matching rule instead, with Allow
winning a tie, which is how Google and RFC 9309 read the file.
"""
from __future__ import annotations

import re
import urllib.parse


def _pattern(path: str) -> re.Pattern:
    anchored = path.endswith("$")
    if anchored:
        path = path[:-1]
    rx = "".join(".*" if ch == "*" else re.escape(ch) for ch in path)
    return re.compile(rx + ("$" if anchored else ""))


class Robots:
    def __init__(self, text: str, user_agent: str):
        self.rules: list[tuple[int, bool, re.Pattern]] = []
        self.crawl_delay: float | None = None
        token = user_agent.split("/")[0].strip().lower()
        groups: list[tuple[list[str], list[tuple[str, str]]]] = []
        agents: list[str] = []
        lines: list[tuple[str, str]] = []
        in_rules = False
        for raw in (text or "").splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (s.strip() for s in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if in_rules:
                    groups.append((agents, lines))
                    agents, lines, in_rules = [], [], False
                agents.append(value.lower())
            elif key in ("allow", "disallow", "crawl-delay"):
                in_rules = True
                lines.append((key, value))
        if agents:
            groups.append((agents, lines))

        chosen = [g for g in groups if any(a and a != "*" and a in token for a in g[0])]
        if not chosen:
            chosen = [g for g in groups if "*" in g[0]]
        for _, glines in chosen:
            for key, value in glines:
                if key == "crawl-delay":
                    try:
                        self.crawl_delay = max(self.crawl_delay or 0, float(value))
                    except ValueError:
                        pass
                elif value:
                    self.rules.append((len(value), key == "allow", _pattern(value)))
                elif key == "disallow":
                    # "Disallow:" with no path allows everything; nothing to add
                    pass

    def can_fetch(self, url: str) -> bool:
        parts = urllib.parse.urlsplit(url)
        path = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
        best = None
        for length, allow, rx in self.rules:
            if rx.match(path):
                if best is None or length > best[0] or (length == best[0] and allow):
                    best = (length, allow)
        return True if best is None else best[1]
