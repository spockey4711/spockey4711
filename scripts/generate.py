#!/usr/bin/env python3
"""Render the profile's status card as SVG, in a light and a dark variant.

Counts cover public and private repositories, but only as totals: no repo
names, messages or titles leave the API. Needs a token in GITHUB_TOKEN that can
read the user's private repositories (classic PAT with `repo`, or a
fine-grained token with read access to all repositories).

Usage: GITHUB_TOKEN=... python3 scripts/generate.py [--user spockey4711] [--out assets]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

API = "https://api.github.com"
# Markup and prose formats say little about what someone builds.
IGNORED_LANGUAGES = {"HTML", "CSS", "SCSS", "TeX", "MDX", "Jupyter Notebook", "Makefile", "Dockerfile", "Procfile"}

THEMES = {
    "light": {
        "bg": "#fbf7f1",
        "panel": "#ffffff",
        "border": "#ebe2d6",
        "bar": "#f4ede3",
        "text": "#1f1b18",
        "muted": "#8b8079",
        "accent": "#e2704a",
        "cells": ["#efe7dc", "#f7cdb5", "#f0a27c", "#e57a4f", "#c4532c"],
        "dots": ["#ec6a5e", "#f4bf4f", "#61c554"],
    },
    "dark": {
        "bg": "#161625",
        "panel": "#1e1e31",
        "border": "#2c2b44",
        "bar": "#1a1a2b",
        "text": "#eeebf5",
        "muted": "#9792ad",
        "accent": "#f08a5d",
        "cells": ["#26263b", "#5b3a3a", "#93503f", "#d06c4a", "#f6a079"],
        "dots": ["#ec6a5e", "#f4bf4f", "#61c554"],
    },
}


def request(path: str, token: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        path if path.startswith("http") else API + path,
        data=json.dumps(body).encode() if body else None,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "profile-status-card",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.load(res)
    if "errors" in data:
        raise RuntimeError(data["errors"])
    return data


def search_count(kind: str, query: str, token: str) -> int:
    qs = urllib.parse.urlencode({"q": query, "per_page": 1})
    return request(f"/search/{kind}?{qs}", token)["total_count"]


def graphql(query: str, token: str, **variables) -> dict:
    return request("/graphql", token, {"query": query, "variables": variables})["data"]


CALENDAR = """
query($login: String!) { user(login: $login) { contributionsCollection {
  contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
} } }"""

REPOS = """
query($cursor: String) { viewer { repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, isFork: false) {
  pageInfo { hasNextPage endCursor }
  nodes { pushedAt isArchived languages(first: 20) { edges { size node { name color } } } }
} } }"""


def collect(user: str, token: str) -> dict:
    today = dt.date.today()
    since = (today - dt.timedelta(days=365)).isoformat()

    cal = graphql(CALENDAR, token, login=user)["user"]["contributionsCollection"]["contributionCalendar"]
    days = [d for w in cal["weeks"] for d in w["contributionDays"]]

    current = 0
    for d in reversed(days):
        if d["contributionCount"]:
            current += 1
        elif d["date"] != today.isoformat():  # today may still be empty
            break
    longest = run = 0
    for d in days:
        run = run + 1 if d["contributionCount"] else 0
        longest = max(longest, run)

    languages: dict[str, dict] = {}
    active, cursor = 0, None
    month_ago = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30)
    while True:
        page = graphql(REPOS, token, cursor=cursor)["viewer"]["repositories"]
        for repo in page["nodes"]:
            if repo["pushedAt"] and dt.datetime.fromisoformat(repo["pushedAt"].replace("Z", "+00:00")) >= month_ago:
                active += 1
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                if name in IGNORED_LANGUAGES:
                    continue
                entry = languages.setdefault(name, {"size": 0, "color": edge["node"]["color"] or "#888888"})
                entry["size"] += edge["size"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]

    return {
        "commits": search_count("commits", f"author:{user} author-date:>={since}", token),
        "prs": search_count("issues", f"is:pr author:{user} is:merged merged:>={since}", token),
        "contributions": cal["totalContributions"],
        "current_streak": current,
        "active_days": sum(1 for d in days if d["contributionCount"]),
        "longest_streak": longest,
        "active_repos": active,
        "weeks": [[d["contributionCount"] for d in w["contributionDays"]] for w in cal["weeks"]],
        "languages": sorted(({"name": k, **v} for k, v in languages.items()), key=lambda x: -x["size"]),
        "updated": today.isoformat(),
    }


def level(count: int, thresholds: list[int]) -> int:
    if count == 0:
        return 0
    return 1 + sum(count > t for t in thresholds)


def render(stats: dict, theme: dict) -> str:
    W, pad = 860, 28
    sans = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
    mono = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"
    t = theme
    out: list[str] = []
    add = out.append

    # Window chrome
    add(f'<rect x="0.5" y="0.5" width="{W - 1}" height="H" rx="14" fill="{t["bg"]}" stroke="{t["border"]}"/>')
    add(f'<path d="M0.5 44 V14.5 a14 14 0 0 1 14 -14 H{W - 14.5} a14 14 0 0 1 14 14 V44 Z" fill="{t["bar"]}"/>')
    add(f'<line x1="0.5" y1="44" x2="{W - 0.5}" y2="44" stroke="{t["border"]}"/>')
    for i, c in enumerate(t["dots"]):
        add(f'<circle cx="{24 + i * 20}" cy="22" r="6" fill="{c}"/>')
    add(
        f'<text x="{W / 2}" y="27" text-anchor="middle" class="mono muted" font-size="12.5">ywOS · system monitor</text>'
    )
    add(
        f'<text x="{W - pad}" y="27" text-anchor="end" class="mono muted" font-size="11.5">updated {stats["updated"]}</text>'
    )

    # KPI tiles
    kpis = [
        (f"{stats['commits']:,}", "commits", "last 12 months"),
        (f"{stats['prs']:,}", "pull requests merged", "last 12 months"),
        (f"{stats['contributions']:,}", "contributions", "public + private"),
        (f"{stats['active_days']}", "active days", f"longest streak {stats['longest_streak']}d"),
    ]
    gap, y = 14, 64
    tw = (W - 2 * pad - 3 * gap) / 4
    for i, (value, label, hint) in enumerate(kpis):
        x = pad + i * (tw + gap)
        add(f'<g class="rise" style="animation-delay:{i * 90}ms">')
        add(f'<rect x="{x}" y="{y}" width="{tw}" height="92" rx="10" fill="{t["panel"]}" stroke="{t["border"]}"/>')
        add(
            f'<text x="{x + 16}" y="{y + 42}" class="sans strong" font-size="28" font-weight="700">{escape(value)}</text>'
        )
        add(f'<text x="{x + 16}" y="{y + 64}" class="sans" font-size="13">{escape(label)}</text>')
        add(f'<text x="{x + 16}" y="{y + 80}" class="mono muted" font-size="11">{escape(hint)}</text>')
        add("</g>")

    # Contribution heatmap, filled in week by week
    y = 186
    add(
        f'<text x="{pad}" y="{y}" class="mono muted" font-size="11.5">contributions · last 12 months · {stats["active_repos"]} repos active in the last 30 days</text>'
    )
    weeks = stats["weeks"]
    nonzero = sorted(c for w in weeks for c in w if c)
    thresholds = [nonzero[int(len(nonzero) * q)] for q in (0.25, 0.5, 0.75)] if nonzero else [1, 2, 3]
    cols = len(weeks)
    step = (W - 2 * pad) / cols
    size = step - 3
    top = y + 14
    for wi, week in enumerate(weeks):
        for di, count in enumerate(week):
            lv = level(count, thresholds)
            delay = 300 + wi * 22
            cls = "cell" if lv else "cell zero"
            add(
                f'<rect class="{cls}" style="animation-delay:{delay}ms" x="{pad + wi * step:.2f}" y="{top + di * step:.2f}" '
                f'width="{size:.2f}" height="{size:.2f}" rx="2.5" fill="{t["cells"][lv]}"/>'
            )
    hm_bottom = top + 7 * step

    # Language bar
    y = hm_bottom + 34
    add(
        f'<text x="{pad}" y="{y}" class="mono muted" font-size="11.5">languages · by code size across all own repositories</text>'
    )
    langs = stats["languages"][:6]
    rest = sum(l["size"] for l in stats["languages"][6:])
    total = sum(l["size"] for l in langs) + rest
    segments = langs + ([{"name": "Other", "size": rest, "color": t["muted"]}] if rest else [])
    x, by, bw = pad, y + 14, W - 2 * pad
    add(
        f'<clipPath id="bar"><rect x="{pad}" y="{by}" width="{bw}" height="10" rx="5"/></clipPath><g clip-path="url(#bar)">'
    )
    for seg in segments:
        w = bw * seg["size"] / total
        add(f'<rect class="grow" x="{x:.2f}" y="{by}" width="{w + 0.5:.2f}" height="10" fill="{seg["color"]}"/>')
        x += w
    add("</g>")
    lx, ly = pad, by + 34
    for seg in segments:
        label = f"{seg['name']} {100 * seg['size'] / total:.0f}%"
        add(f'<circle cx="{lx + 5}" cy="{ly - 4}" r="5" fill="{seg["color"]}"/>')
        add(f'<text x="{lx + 16}" y="{ly}" class="sans" font-size="12.5">{escape(label)}</text>')
        lx += 30 + len(label) * 7.1

    H = int(ly + 26)
    body = "\n".join(out).replace('height="H"', f'height="{H - 1}"')
    style = f"""
    .sans {{ font-family: {sans}; fill: {t["text"]}; }}
    .mono {{ font-family: {mono}; fill: {t["text"]}; }}
    .muted {{ fill: {t["muted"]}; }}
    .strong {{ fill: {t["text"]}; }}
    .rise {{ animation: rise 600ms cubic-bezier(.2,.7,.2,1) both; }}
    .cell {{ transform-box: fill-box; transform-origin: center; animation: pop 420ms cubic-bezier(.2,.7,.2,1) both; }}
    .grow {{ transform-box: view-box; transform-origin: {pad}px 0; animation: grow 1100ms 1500ms cubic-bezier(.2,.7,.2,1) both; }}
    @keyframes rise {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: none; }} }}
    @keyframes pop {{ from {{ opacity: 0; transform: scale(.3); }} to {{ opacity: 1; transform: none; }} }}
    @keyframes grow {{ from {{ transform: scaleX(0); }} }}
    @media (prefers-reduced-motion: reduce) {{ .rise, .cell, .grow {{ animation: none; opacity: 1; transform: none; }} }}
    """
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="GitHub activity: {stats["commits"]} commits and {stats["prs"]} merged pull requests in the last 12 months">\n'
        f"<style>{style}</style>\n{body}\n</svg>\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", default="spockey4711")
    parser.add_argument("--out", default="assets")
    parser.add_argument("--from-json", help="render from a saved stats file instead of the API")
    args = parser.parse_args()

    if args.from_json:
        stats = json.loads(Path(args.from_json).read_text())
    else:
        stats = collect(args.user, os.environ["GITHUB_TOKEN"])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, theme in THEMES.items():
        (out / f"status-{name}.svg").write_text(render(stats, theme))
    print(json.dumps({k: v for k, v in stats.items() if k not in ("weeks", "languages")}))
    print("languages:", ", ".join(f"{l['name']}" for l in stats["languages"][:8]))


if __name__ == "__main__":
    main()
