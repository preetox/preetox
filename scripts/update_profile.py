#!/usr/bin/env python3
"""Auto-updater for the PRE3TOX (preetox/preetox) GitHub profile.

Uses ONLY the Python standard library (zero pip installs).
Runs automatically on GitHub Actions via .github/workflows/update-profile.yml
or locally with --from-local <dir> using saved JSON snapshots.

When PROFILE_TOKEN (read:user + repo) is provided in GitHub Secrets, private
commits, private repo count, private stars, and private language bytes are
included in AGGREGATE totals only — private repository names and URLs are
never written to the public README.md. Without PROFILE_TOKEN, it falls back
seamlessly to GITHUB_TOKEN for all public data.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

USERNAME = os.environ.get("PROFILE_USERNAME", "preetox")
REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"
README_PATH = REPO_ROOT / "README.md"

# Curated repos whose language bytes are always highlighted alongside any public repos
FEATURED_LANG_REPOS = [
    "foxcode",
    "pxl3d",
    "fox-serve",
    "wiimi",
    "freeverse",
    "NETFOX",
    "unwrapd",
]

THEMES = {
    "dark": {
        "bg": "#0B0B0D",
        "bg_alt": "#0F0F13",
        "surface": "#131318",
        "surface_2": "#191920",
        "border": "#24242D",
        "border_soft": "#1C1C24",
        "text": "#F4F2ED",
        "text_2": "#B4B2BC",
        "muted": "#72707E",
        "faint": "#45434F",
        "accent": "#E07A3F",
        "accent_bright": "#F49A62",
        "accent_line": "rgba(224,122,63,0.38)",
        "violet": "#9B87F5",
        "emerald": "#3BB584",
        "cyan": "#38BDF8",
        "amber": "#E39B38",
        "crimson": "#D96659",
        "gold": "#D4AC4A",
        "grid_dot": "#262630",
        "heat_0": "#17171D",
        "heat_1": "#4E2B18",
        "heat_2": "#8A4620",
        "heat_3": "#C4632D",
        "heat_4": "#F08C4B",
        "fox_main": "#E07A3F",
        "fox_shade": "#B95823",
        "fox_light": "#F29D66",
        "fox_cream": "#F3ECE0",
        "fox_cream_shade": "#D9CFBE",
        "fox_nose": "#17161B",
        "fox_eye": "#17161B",
        "fox_ear_in": "#2B1E1A",
        "shadow_opacity": "0.45",
    },
    "light": {
        "bg": "#F7F5F0",
        "bg_alt": "#EFECE5",
        "surface": "#FFFFFF",
        "surface_2": "#F4F1EB",
        "border": "#DDD8CE",
        "border_soft": "#E8E4DC",
        "text": "#141417",
        "text_2": "#4B4A54",
        "muted": "#7A7784",
        "faint": "#B5B1BA",
        "accent": "#C95E22",
        "accent_bright": "#E07234",
        "accent_line": "rgba(201,94,34,0.34)",
        "violet": "#6D54D8",
        "emerald": "#1F8A61",
        "cyan": "#0284C7",
        "amber": "#C27512",
        "crimson": "#BA4539",
        "gold": "#A8811C",
        "grid_dot": "#D8D3C9",
        "heat_0": "#EAE6DE",
        "heat_1": "#F1CEB4",
        "heat_2": "#E5A173",
        "heat_3": "#D47439",
        "heat_4": "#A84915",
        "fox_main": "#D46627",
        "fox_shade": "#AB4B18",
        "fox_light": "#EA8A50",
        "fox_cream": "#FBF7F0",
        "fox_cream_shade": "#E5DDD0",
        "fox_nose": "#1C1A1F",
        "fox_eye": "#1C1A1F",
        "fox_ear_in": "#5A3324",
        "shadow_opacity": "0.10",
    },
}

FONT_SANS = "'Inter', 'SF Pro Display', 'Segoe UI', system-ui, -apple-system, sans-serif"
FONT_SERIF = "'Georgia', 'Iowan Old Style', 'Times New Roman', serif"
FONT_MONO = "'JetBrains Mono', 'SF Mono', 'Fira Code', 'Cascadia Code', Consolas, monospace"
SINE = "cubic-bezier(0.37, 0, 0.63, 1)"
EASE_OUT = "cubic-bezier(0.16, 1, 0.3, 1)"


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def write_svg(name: str, content: str) -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    (ASSETS_DIR / name).write_text(content.strip() + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# GitHub API helpers
# ---------------------------------------------------------------------------
def gh_request(url: str, token: str, payload: dict | None = None) -> dict | list:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-updater",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_live_data(token: str) -> dict:
    has_private_scope = False
    query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        followers { totalCount }
        following { totalCount }
        publicRepos: repositories(privacy: PUBLIC, isFork: false) { totalCount }
        contributionsCollection {
          totalCommitContributions
          totalIssueContributions
          totalPullRequestContributions
          totalPullRequestReviewContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays { date contributionCount color }
            }
          }
        }
      }
    }
    """
    gql = gh_request("https://api.github.com/graphql", token, {"query": query, "variables": {"login": USERNAME}})
    if "errors" in gql:
        raise RuntimeError(f"GraphQL error: {gql['errors']}")
    user = gql["data"]["user"]

    # Fetch repos visible to this token (authenticated /user/repos includes private if PAT has repo scope)
    repos: list[dict] = []
    try:
        raw_repos = gh_request(
            "https://api.github.com/user/repos?affiliation=owner&per_page=100&sort=pushed",
            token,
        )
        if isinstance(raw_repos, list) and raw_repos:
            repos = raw_repos
            has_private_scope = any(bool(r.get("private")) for r in repos)
    except urllib.error.HTTPError:
        raw_repos = gh_request(
            f"https://api.github.com/users/{USERNAME}/repos?type=owner&per_page=100&sort=pushed",
            token,
        )
        if isinstance(raw_repos, list):
            repos = raw_repos

    # Normalize repo records
    norm_repos = []
    for r in repos:
        if r.get("fork"):
            continue
        norm_repos.append({
            "name": r["name"],
            "description": (r.get("description") or "").strip(),
            "isPrivate": bool(r.get("private")),
            "url": r.get("html_url") or f"https://github.com/{USERNAME}/{r['name']}",
            "homepageUrl": (r.get("homepage") or "").strip(),
            "primaryLanguage": {"name": r["language"]} if r.get("language") else None,
            "stargazerCount": int(r.get("stargazers_count") or 0),
            "createdAt": r.get("created_at") or "",
            "pushedAt": r.get("pushed_at") or "",
            "license": (r.get("license") or {}).get("spdx_id") if isinstance(r.get("license"), dict) else None,
        })

    # Fetch languages for visible repos (excluding profile repo itself)
    langs: dict[str, dict[str, int]] = {}
    for r in norm_repos:
        if r["name"].lower() == USERNAME.lower():
            continue
        try:
            res = gh_request(f"https://api.github.com/repos/{USERNAME}/{r['name']}/languages", token)
            if isinstance(res, dict):
                langs[r["name"]] = {k: int(v) for k, v in res.items()}
        except urllib.error.HTTPError:
            pass

    return {
        "user": user,
        "repos": norm_repos,
        "langs": langs,
        "has_private_scope": has_private_scope,
        "snapshot_utc": datetime.now(timezone.utc),
    }


def load_local_data(local_dir: Path) -> dict:
    contrib = json.loads((local_dir / "contrib.json").read_text(encoding="utf-8-sig"))
    user = contrib["data"]["user"]
    repos = json.loads((local_dir / "repos_now.json").read_text(encoding="utf-8-sig"))
    langs = json.loads((local_dir / "langs.json").read_text(encoding="utf-8-sig"))

    norm_repos = []
    for r in repos:
        if r.get("isFork"):
            continue
        norm_repos.append({
            "name": r["name"],
            "description": (r.get("description") or "").strip(),
            "isPrivate": bool(r.get("isPrivate")),
            "url": r.get("url") or f"https://github.com/{USERNAME}/{r['name']}",
            "homepageUrl": (r.get("homepageUrl") or "").strip(),
            "primaryLanguage": r.get("primaryLanguage"),
            "stargazerCount": int(r.get("stargazerCount") or 0),
            "createdAt": r.get("createdAt") or "",
            "pushedAt": r.get("pushedAt") or "",
            "license": "MIT" if r["name"].lower() in ("foxcode", "pxl3d", "freeverse") else None,
        })

    # Fill createdAt fallback for user
    if "createdAt" not in user:
        user["createdAt"] = "2026-01-09T16:26:51Z"

    return {
        "user": user,
        "repos": norm_repos,
        "langs": langs,
        "has_private_scope": any(r["isPrivate"] for r in norm_repos),
        "snapshot_utc": datetime.now(timezone.utc),
    }


def compute_metrics(data: dict) -> dict:
    user = data["user"]
    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    weeks = cal["weeks"]
    all_days = [d for w in weeks for d in w["contributionDays"]]
    peak = max(all_days, key=lambda d: d["contributionCount"]) if all_days else {"date": "—", "contributionCount": 0}

    cur = 0
    longest = 0
    for d in all_days:
        if d["contributionCount"] > 0:
            cur += 1
            longest = max(longest, cur)
        else:
            cur = 0

    idx = len(all_days) - 1
    current_streak = 0
    if idx >= 0 and all_days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and all_days[idx]["contributionCount"] > 0:
        current_streak += 1
        idx -= 1

    # Streak range label
    if current_streak > 0:
        end_d = datetime.strptime(all_days[idx + current_streak]["date"], "%Y-%m-%d")
        start_d = datetime.strptime(all_days[idx + 1]["date"], "%Y-%m-%d")
        streak_range = f"{start_d.strftime('%b %d')}–{end_d.strftime('%b %d')}"
    else:
        streak_range = "no active streak"

    active_days = sum(1 for d in all_days if d["contributionCount"] > 0)
    monthly: dict[str, int] = {}
    for d in all_days:
        if d["contributionCount"] > 0:
            mk = d["date"][:7]
            monthly[mk] = monthly.get(mk, 0) + d["contributionCount"]

    repos = data["repos"]
    public_repos = [r for r in repos if not r["isPrivate"]]
    private_repos = [r for r in repos if r["isPrivate"]]
    pub_stars = sum(r["stargazerCount"] for r in public_repos)
    total_stars = sum(r["stargazerCount"] for r in repos)

    # Language bytes: use featured repos if present, plus any public repos discovered later
    langs = data["langs"]
    lang_totals: dict[str, int] = {}
    seen_lang_repos = set()
    for rname in list(FEATURED_LANG_REPOS) + [r["name"] for r in public_repos]:
        if rname in seen_lang_repos or rname.lower() == USERNAME.lower():
            continue
        if rname in langs and isinstance(langs[rname], dict):
            seen_lang_repos.add(rname)
            for k, v in langs[rname].items():
                lang_totals[k] = lang_totals.get(k, 0) + int(v)

    total_bytes = sum(lang_totals.values()) or 1
    ordered_langs = sorted(lang_totals.items(), key=lambda kv: kv[1], reverse=True)
    shown_langs = [(k, v) for k, v in ordered_langs if (v / total_bytes) >= 0.01]
    other_bytes = sum(v for k, v in ordered_langs if (v / total_bytes) < 0.01)
    if other_bytes > 0:
        shown_langs.append(("Other", other_bytes))

    # Last active day
    last_active = max((d["date"] for d in all_days if d["contributionCount"] > 0), default="2026-12-31")
    snap_dt = data["snapshot_utc"]

    return {
        "cc": cc,
        "weeks": weeks,
        "total_contribs": int(cal["totalContributions"]),
        "public_commits": int(cc["totalCommitContributions"]),
        "prs": int(cc["totalPullRequestContributions"]),
        "private_contribs": int(cc["restrictedContributionsCount"]),
        "active_days": active_days,
        "monthly": monthly,
        "peak": peak,
        "current_streak": current_streak,
        "longest_streak": longest,
        "streak_range": streak_range,
        "followers": int(user["followers"]["totalCount"]) if isinstance(user.get("followers"), dict) else int(user.get("followers", 0)),
        "following": int(user["following"]["totalCount"]) if isinstance(user.get("following"), dict) else int(user.get("following", 0)),
        "public_repos": public_repos,
        "private_repos": private_repos,
        "total_repo_count": len(repos),
        "public_repo_count": len(public_repos),
        "private_repo_count": len(private_repos),
        "pub_stars": pub_stars,
        "total_stars": total_stars,
        "shown_langs": shown_langs,
        "total_bytes": total_bytes,
        "lang_repo_count": len(seen_lang_repos),
        "has_private_scope": data["has_private_scope"],
        "last_active": last_active,
        "snap_label": snap_dt.strftime("%b %d, %Y").upper(),
        "snap_month": snap_dt.strftime("%b %Y").upper(),
        "snap_iso": snap_dt.strftime("%Y-%m-%d %H:%M UTC"),
    }


# ---------------------------------------------------------------------------
# SVG generators (Hero, Journey, Activity — synced with live metrics!)
# ---------------------------------------------------------------------------
def build_hero(mode: str, m: dict) -> str:
    c = THEMES[mode]
    is_dark = mode == "dark"
    glow_op = "0.26" if is_dark else "0.15"
    violet_op = "0.15" if is_dark else "0.09"
    ring_op = "0.28" if is_dark else "0.30"
    shimmer_op = "0.28" if is_dark else "0.42"
    shadow_low = f"{float(c['shadow_opacity']) * 0.72:.3f}"

    if m["has_private_scope"]:
        repo_meta = f"{m['total_repo_count']} repos ({m['public_repo_count']} public)"
    else:
        repo_meta = f"{m['public_repo_count']} public repos"
    meta_line = (
        f'<text x="58" y="328" fill="{c["text_2"]}">@{USERNAME}</text>'
        f'<text x="130" y="328" fill="{c["faint"]}">·</text>'
        f'<text x="148" y="328">{esc(repo_meta)}</text>'
        f'<text x="302" y="328" fill="{c["faint"]}">·</text>'
        f'<text x="320" y="328">{m["total_contribs"]} contributions (12m)</text>'
        f'<text x="514" y="328" fill="{c["faint"]}">·</text>'
        f'<text x="532" y="328">est. Jan 2026</text>'
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 390" width="1200" height="390" role="img" aria-label="PRE3TOX — Harshu, independent developer and builder">
  <defs>
    <radialGradient id="h-glow-o-{mode}" cx="78%" cy="48%" r="44%">
      <stop offset="0%" stop-color="{c['accent']}" stop-opacity="{glow_op}" />
      <stop offset="55%" stop-color="{c['accent']}" stop-opacity="0.04" />
      <stop offset="100%" stop-color="{c['accent']}" stop-opacity="0" />
    </radialGradient>
    <radialGradient id="h-glow-v-{mode}" cx="18%" cy="18%" r="42%">
      <stop offset="0%" stop-color="{c['violet']}" stop-opacity="{violet_op}" />
      <stop offset="100%" stop-color="{c['violet']}" stop-opacity="0" />
    </radialGradient>
    <radialGradient id="h-halo-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{c['accent_bright']}" stop-opacity="{'0.22' if is_dark else '0.14'}" />
      <stop offset="100%" stop-color="{c['accent_bright']}" stop-opacity="0" />
    </radialGradient>
    <linearGradient id="h-border-{mode}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{c['accent']}" stop-opacity="0.6" />
      <stop offset="35%" stop-color="{c['border']}" stop-opacity="1" />
      <stop offset="72%" stop-color="{c['border']}" stop-opacity="1" />
      <stop offset="100%" stop-color="{c['violet']}" stop-opacity="0.5" />
    </linearGradient>
    <linearGradient id="h-beam-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{c['accent']}" stop-opacity="0" />
      <stop offset="45%" stop-color="{c['accent_bright']}" stop-opacity="0.95" />
      <stop offset="75%" stop-color="{c['violet']}" stop-opacity="0.7" />
      <stop offset="100%" stop-color="{c['violet']}" stop-opacity="0" />
    </linearGradient>
    <linearGradient id="h-sheen-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0" />
      <stop offset="50%" stop-color="#FFFFFF" stop-opacity="{shimmer_op}" />
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0" />
    </linearGradient>
    <linearGradient id="h-fox-body-{mode}" x1="15%" y1="0%" x2="85%" y2="100%">
      <stop offset="0%" stop-color="{c['fox_light']}" />
      <stop offset="55%" stop-color="{c['fox_main']}" />
      <stop offset="100%" stop-color="{c['fox_shade']}" />
    </linearGradient>
    <linearGradient id="h-fox-tail-{mode}" x1="0%" y1="10%" x2="100%" y2="90%">
      <stop offset="0%" stop-color="{c['fox_main']}" />
      <stop offset="100%" stop-color="{c['fox_shade']}" />
    </linearGradient>
    <linearGradient id="h-word-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{c['text']}" />
      <stop offset="68%" stop-color="{c['text']}" />
      <stop offset="100%" stop-color="{c['accent_bright']}" />
    </linearGradient>
    <pattern id="h-dots-{mode}" width="24" height="24" patternUnits="userSpaceOnUse">
      <circle cx="1.5" cy="1.5" r="1" fill="{c['grid_dot']}" opacity="0.55" />
    </pattern>
    <clipPath id="h-clip-{mode}">
      <rect x="0" y="0" width="1200" height="390" rx="22" />
    </clipPath>
    <clipPath id="h-word-clip-{mode}">
      <text x="54" y="182" font-family="{FONT_SANS}" font-size="78" font-weight="800" letter-spacing="-2.6">Harshu.</text>
    </clipPath>
    <clipPath id="h-type-1-{mode}">
      <rect x="92" y="236" width="352" height="34">
        <animate attributeName="width" dur="13.5s" repeatCount="indefinite"
          calcMode="spline"
          values="0;352;352;0;0;0;0;0;0;0;0;0"
          keyTimes="0;0.13;0.27;0.32;0.34;0.47;0.61;0.66;0.68;0.80;0.94;1"
          keySplines="0.22 1 0.36 1; 0 0 1 1; 0.65 0 0.35 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1" />
      </rect>
    </clipPath>
    <clipPath id="h-type-2-{mode}">
      <rect x="92" y="236" width="0" height="34">
        <animate attributeName="width" dur="13.5s" repeatCount="indefinite"
          calcMode="spline"
          values="0;0;0;0;0;336;336;0;0;0;0;0"
          keyTimes="0;0.13;0.27;0.32;0.34;0.47;0.61;0.66;0.68;0.80;0.94;1"
          keySplines="0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0.22 1 0.36 1; 0 0 1 1; 0.65 0 0.35 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1" />
      </rect>
    </clipPath>
    <clipPath id="h-type-3-{mode}">
      <rect x="92" y="236" width="0" height="34">
        <animate attributeName="width" dur="13.5s" repeatCount="indefinite"
          calcMode="spline"
          values="0;0;0;0;0;0;0;0;0;344;344;0"
          keyTimes="0;0.13;0.27;0.32;0.34;0.47;0.61;0.66;0.68;0.80;0.94;1"
          keySplines="0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0 0 1 1; 0.22 1 0.36 1; 0 0 1 1; 0.65 0 0.35 1" />
      </rect>
    </clipPath>
  </defs>

  <style>
    .dot-sonar {{ animation: hSonar 2.6s {EASE_OUT} infinite; transform-box: fill-box; transform-origin: center; }}
    .halo-pulse {{ animation: hHalo 5.2s {SINE} infinite; transform-origin: 942px 212px; }}
    .fox-breathe {{ animation: hBreathe 4.8s {SINE} infinite; transform-origin: 942px 282px; }}
    .fox-shadow {{ animation: hShadow 4.8s {SINE} infinite; transform-origin: 944px 285px; }}
    .fox-head {{ animation: hHeadTilt 8.4s {SINE} infinite; transform-origin: 930px 210px; }}
    .fox-tail {{ animation: hTail 4.4s {SINE} infinite; transform-origin: 990px 266px; }}
    .fox-ear-l {{ animation: hEarL 7.6s {SINE} infinite; transform-origin: 902px 156px; }}
    .fox-ear-r {{ animation: hEarR 8.2s {SINE} infinite; transform-origin: 952px 156px; }}
    .fox-blink {{ animation: hBlink 6.2s {SINE} infinite; transform-box: fill-box; transform-origin: center; }}
    .fox-glance {{ animation: hGlance 9.5s {SINE} infinite; }}
    .orbit-cw {{ animation: hSpinCW 32s linear infinite; transform-origin: 942px 212px; }}
    .orbit-ccw {{ animation: hSpinCCW 46s linear infinite; transform-origin: 942px 212px; }}
    .gem-drift {{ animation: hGemDrift 5.4s {SINE} infinite; }}
    .spark-twinkle {{ animation: hSpark 3.8s {SINE} infinite; transform-box: fill-box; transform-origin: center; }}
    .mote-1 {{ animation: hMote 7.2s {SINE} infinite; }}
    .mote-2 {{ animation: hMote 8.8s {SINE} 2.1s infinite; }}
    .mote-3 {{ animation: hMote 6.5s {SINE} 3.8s infinite; }}
    .mote-4 {{ animation: hMote 9.4s {SINE} 1.2s infinite; }}
    .caret-smooth {{ animation: hCaret 1.15s {SINE} infinite; }}
    .word-sheen {{ animation: hSheen 8.5s {SINE} infinite; }}
    .beam-move {{ animation: hBeam 7.5s {SINE} infinite; }}
    .scroll-bob {{ animation: hScroll 2.6s {SINE} infinite; }}
    .term-glow {{ animation: hTermGlow 6s {SINE} infinite; }}
    @keyframes hSonar {{ 0% {{ transform: scale(1); opacity: 0.65; }} 80%, 100% {{ transform: scale(2.8); opacity: 0; }} }}
    @keyframes hHalo {{ 0%, 100% {{ transform: scale(0.96); opacity: 0.65; }} 50% {{ transform: scale(1.08); opacity: 1; }} }}
    @keyframes hBreathe {{ 0%, 100% {{ transform: translateY(0px) scaleY(1); }} 50% {{ transform: translateY(-4.5px) scaleY(1.012); }} }}
    @keyframes hShadow {{ 0%, 100% {{ transform: scaleX(1); opacity: {c['shadow_opacity']}; }} 50% {{ transform: scaleX(0.91); opacity: {shadow_low}; }} }}
    @keyframes hHeadTilt {{ 0%, 35%, 100% {{ transform: rotate(0deg); }} 46%, 58% {{ transform: rotate(-2.2deg); }} 72%, 82% {{ transform: rotate(1.4deg); }} }}
    @keyframes hTail {{ 0%, 100% {{ transform: rotate(0deg); }} 50% {{ transform: rotate(6.5deg); }} }}
    @keyframes hEarL {{ 0%, 78%, 100% {{ transform: rotate(0deg); }} 82% {{ transform: rotate(-8deg); }} 86% {{ transform: rotate(2.5deg); }} 90% {{ transform: rotate(0deg); }} }}
    @keyframes hEarR {{ 0%, 66%, 100% {{ transform: rotate(0deg); }} 70% {{ transform: rotate(7deg); }} 74% {{ transform: rotate(-1.5deg); }} 78% {{ transform: rotate(0deg); }} }}
    @keyframes hBlink {{ 0%, 40%, 44%, 47%, 50%, 88%, 92%, 100% {{ transform: scaleY(1); }} 42%, 48.5%, 90% {{ transform: scaleY(0.08); }} }}
    @keyframes hGlance {{ 0%, 28%, 68%, 100% {{ transform: translateX(0px); }} 36%, 52% {{ transform: translateX(-1.8px); }} 76%, 88% {{ transform: translateX(1.1px); }} }}
    @keyframes hSpinCW {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(360deg); }} }}
    @keyframes hSpinCCW {{ from {{ transform: rotate(360deg); }} to {{ transform: rotate(0deg); }} }}
    @keyframes hGemDrift {{ 0%, 100% {{ transform: translate(0px, 0px) rotate(0deg); }} 25% {{ transform: translate(4px, -7px) rotate(3deg); }} 50% {{ transform: translate(0px, -11px) rotate(0deg); }} 75% {{ transform: translate(-4px, -5px) rotate(-3deg); }} }}
    @keyframes hSpark {{ 0%, 100% {{ transform: scale(0.75) rotate(0deg); opacity: 0.45; }} 50% {{ transform: scale(1.18) rotate(18deg); opacity: 1; }} }}
    @keyframes hMote {{ 0% {{ transform: translateY(12px) translateX(0px); opacity: 0; }} 20% {{ opacity: 0.72; }} 55% {{ transform: translateY(-22px) translateX(5px); opacity: 0.55; }} 100% {{ transform: translateY(-56px) translateX(-3px); opacity: 0; }} }}
    @keyframes hCaret {{ 0%, 100% {{ opacity: 0.95; }} 50% {{ opacity: 0.18; }} }}
    @keyframes hSheen {{ 0%, 42% {{ transform: translateX(-160px) skewX(-20deg); opacity: 0; }} 52% {{ opacity: 1; }} 72% {{ transform: translateX(420px) skewX(-20deg); opacity: 0; }} 100% {{ transform: translateX(420px) skewX(-20deg); opacity: 0; }} }}
    @keyframes hBeam {{ 0% {{ transform: translateX(-320px); opacity: 0; }} 14% {{ opacity: 1; }} 86% {{ opacity: 1; }} 100% {{ transform: translateX(1260px); opacity: 0; }} }}
    @keyframes hScroll {{ 0%, 100% {{ transform: translateY(0px); opacity: 0.78; }} 50% {{ transform: translateY(2.5px); opacity: 1; }} }}
    @keyframes hTermGlow {{ 0%, 100% {{ stroke: {c['border']}; }} 50% {{ stroke: {c['accent_line']}; }} }}
    @media (prefers-reduced-motion: reduce) {{
      .dot-sonar, .halo-pulse, .fox-breathe, .fox-shadow, .fox-head, .fox-tail,
      .fox-ear-l, .fox-ear-r, .fox-blink, .fox-glance, .orbit-cw, .orbit-ccw,
      .gem-drift, .spark-twinkle, .mote-1, .mote-2, .mote-3, .mote-4,
      .caret-smooth, .word-sheen, .beam-move, .scroll-bob, .term-glow {{ animation: none !important; }}
    }}
  </style>

  <g clip-path="url(#h-clip-{mode})">
    <rect width="1200" height="390" fill="{c['bg']}" />
    <rect width="1200" height="390" fill="url(#h-dots-{mode})" opacity="0.65" />
    <rect width="1200" height="390" fill="url(#h-glow-o-{mode})" />
    <rect width="1200" height="390" fill="url(#h-glow-v-{mode})" />

    <line x1="0" y1="62" x2="1200" y2="62" stroke="{c['border_soft']}" stroke-width="1" />
    <g font-family="{FONT_MONO}" font-size="12" letter-spacing="2.2">
      <polygon points="56,37 62,22 69,31 76,22 82,37 69,43" fill="{c['accent']}" />
      <polygon points="64,36 69,43 74,36 69,39" fill="{c['fox_cream']}" />
      <text x="96" y="36" fill="{c['text']}" font-weight="700">PRE3TOX</text>
      <text x="190" y="36" fill="{c['faint']}">/</text>
      <text x="208" y="36" fill="{c['muted']}" font-size="11">INDEPENDENT DEVELOPER · INDIA</text>
    </g>

    <g transform="translate(962, 19)">
      <rect width="182" height="26" rx="13" fill="{c['surface']}" stroke="{c['border']}" stroke-width="1" />
      <circle class="dot-sonar" cx="16" cy="13" r="4" fill="{c['accent']}" />
      <circle cx="16" cy="13" r="3.6" fill="{c['accent']}" />
      <text x="31" y="17" font-family="{FONT_MONO}" font-size="10.5" letter-spacing="1.2" fill="{c['text_2']}">ACTIVE · {esc(m['snap_month'])}</text>
    </g>

    <text x="58" y="114" font-family="{FONT_MONO}" font-size="11" letter-spacing="2.8" fill="{c['accent']}">00  //  HELLO, INTERNET</text>
    <text x="54" y="182" font-family="{FONT_SANS}" font-size="78" font-weight="800" letter-spacing="-2.6" fill="url(#h-word-{mode})">Harshu.</text>
    <g clip-path="url(#h-word-clip-{mode})">
      <rect class="word-sheen" x="50" y="112" width="110" height="90" fill="url(#h-sheen-{mode})" />
    </g>
    <text x="58" y="216" font-family="{FONT_SERIF}" font-style="italic" font-size="22" fill="{c['text_2']}">&#8220;breaking things until they work.&#8221;</text>

    <g>
      <rect class="term-glow" x="58" y="236" width="528" height="36" rx="8" fill="{c['surface']}" stroke="{c['border']}" stroke-width="1" />
      <text x="74" y="259" font-family="{FONT_MONO}" font-size="13.5" font-weight="700" fill="{c['accent']}">&#62;</text>
      <g clip-path="url(#h-type-1-{mode})"><text x="94" y="259" font-family="{FONT_MONO}" font-size="13.5" fill="{c['text']}">shipping local-first tools &amp; full-stack apps</text></g>
      <g clip-path="url(#h-type-2-{mode})"><text x="94" y="259" font-family="{FONT_MONO}" font-size="13.5" fill="{c['text']}">experimenting with 3d web &amp; edge workers</text></g>
      <g clip-path="url(#h-type-3-{mode})"><text x="94" y="259" font-family="{FONT_MONO}" font-size="13.5" fill="{c['text']}">disappearing into projects until they work</text></g>
      <rect class="caret-smooth" x="94" y="246.5" width="7.5" height="16" rx="2" fill="{c['accent']}">
        <animate attributeName="x" dur="13.5s" repeatCount="indefinite"
          calcMode="spline"
          values="94;446;446;94;94;430;430;94;94;438;438;94"
          keyTimes="0;0.13;0.27;0.32;0.34;0.47;0.61;0.66;0.68;0.80;0.94;1"
          keySplines="0.22 1 0.36 1; 0 0 1 1; 0.65 0 0.35 1; 0 0 1 1; 0.22 1 0.36 1; 0 0 1 1; 0.65 0 0.35 1; 0 0 1 1; 0.22 1 0.36 1; 0 0 1 1; 0.65 0 0.35 1" />
      </rect>
    </g>

    <g font-family="{FONT_MONO}" font-size="11.5" fill="{c['muted']}">
      {meta_line}
    </g>

    <g>
      <circle class="halo-pulse" cx="942" cy="212" r="142" fill="url(#h-halo-{mode})" />
      <g class="orbit-ccw"><circle cx="942" cy="212" r="130" fill="none" stroke="{c['border']}" stroke-width="1" stroke-dasharray="3 8" opacity="0.72" /></g>
      <g class="orbit-cw">
        <circle cx="942" cy="212" r="108" fill="none" stroke="{c['accent']}" stroke-width="1.2" opacity="{ring_op}" stroke-dasharray="34 185 14 130" stroke-linecap="round" />
        <circle cx="1050" cy="212" r="4" fill="{c['accent_bright']}" />
        <circle cx="834" cy="212" r="2.8" fill="{c['violet']}" opacity="0.9" />
      </g>
      <circle cx="942" cy="212" r="88" fill="{c['surface']}" stroke="{c['border']}" stroke-width="1" opacity="0.94" />
      <circle class="mote-1" cx="852" cy="252" r="2.1" fill="{c['accent_bright']}" />
      <circle class="mote-2" cx="1032" cy="240" r="1.8" fill="{c['violet']}" />
      <circle class="mote-3" cx="878" cy="176" r="1.5" fill="{c['gold']}" />
      <circle class="mote-4" cx="1018" cy="182" r="1.9" fill="{c['accent']}" />
      <ellipse class="fox-shadow" cx="944" cy="285" rx="64" ry="7.5" fill="#000000" />
      <g transform="translate(812, 118)">
        <g class="gem-drift">
          <polygon points="18,0 34,18 18,36 2,18" fill="{c['surface_2']}" stroke="{c['violet']}" stroke-width="1.3" />
          <path d="M13 13 L8 18 L13 23 M23 13 L28 18 L23 23" fill="none" stroke="{c['violet']}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
        </g>
      </g>
      <g transform="translate(1062, 128)">
        <g class="spark-twinkle"><path d="M8,0 L10,6 L16,8 L10,10 L8,16 L6,10 L0,8 L6,6 Z" fill="{c['accent_bright']}" /></g>
      </g>
      <g class="fox-breathe">
        <g class="fox-tail">
          <path d="M982,272 C1022,274 1054,244 1044,205 C1038,184 1020,174 1004,174 C1018,194 1018,224 996,248 Z" fill="url(#h-fox-tail-{mode})" />
          <path d="M1044,205 C1038,184 1020,174 1004,174 C1010,183 1014,193 1014,204 C1024,208 1036,208 1044,205 Z" fill="{c['fox_cream']}" />
          <path d="M1004,174 C1012,184 1014,194 1014,204 L1026,196 Z" fill="{c['fox_cream_shade']}" opacity="0.55" />
        </g>
        <polygon points="894,284 912,208 968,208 988,284" fill="url(#h-fox-body-{mode})" />
        <polygon points="940,208 968,208 988,284 950,284" fill="{c['fox_shade']}" opacity="0.45" />
        <polygon points="914,212 940,212 954,258 940,278 920,256" fill="{c['fox_cream']}" />
        <polygon points="940,212 954,258 940,278" fill="{c['fox_cream_shade']}" opacity="0.5" />
        <rect x="908" y="276" width="22" height="10" rx="5" fill="{c['fox_ear_in']}" />
        <rect x="938" y="276" width="22" height="10" rx="5" fill="{c['fox_ear_in']}" />
        <g transform="translate(0, 2)">
          <g class="fox-head">
            <g class="fox-ear-l">
              <polygon points="884,170 874,114 916,150" fill="{c['fox_main']}" />
              <polygon points="886,162 880,127 906,150" fill="{c['fox_ear_in']}" />
            </g>
            <g class="fox-ear-r">
              <polygon points="944,150 976,112 978,170" fill="{c['fox_shade']}" />
              <polygon points="952,150 972,126 973,162" fill="{c['fox_ear_in']}" />
            </g>
            <polygon points="878,166 930,142 982,166 976,204 930,224 884,204" fill="url(#h-fox-body-{mode})" />
            <polygon points="878,166 930,142 982,166 930,174" fill="{c['fox_light']}" opacity="0.35" />
            <polygon points="878,186 912,188 930,224 888,206" fill="{c['fox_cream']}" />
            <polygon points="982,186 948,188 930,224 972,206" fill="{c['fox_cream_shade']}" />
            <polygon points="914,186 946,186 930,224" fill="{c['fox_cream']}" />
            <polygon points="922,208 938,208 930,219" fill="{c['fox_nose']}" />
            <circle cx="927" cy="211" r="1.5" fill="#FFFFFF" opacity="0.55" />
            <g class="fox-glance">
              <g class="fox-blink"><ellipse cx="908" cy="180" rx="4.2" ry="5.2" fill="{c['fox_eye']}" /><circle cx="909.5" cy="178" r="1.6" fill="#FFFFFF" opacity="0.92" /></g>
              <g class="fox-blink"><ellipse cx="950" cy="180" rx="4.2" ry="5.2" fill="{c['fox_eye']}" /><circle cx="951.5" cy="178" r="1.6" fill="#FFFFFF" opacity="0.92" /></g>
            </g>
          </g>
        </g>
      </g>
      <text x="942" y="328" text-anchor="middle" font-family="{FONT_MONO}" font-size="10.5" letter-spacing="1.8" fill="{c['muted']}">FIG. 01 — FOX.IDLE()</text>
    </g>

    <line x1="0" y1="364" x2="1200" y2="364" stroke="{c['border_soft']}" stroke-width="1" />
    <rect class="beam-move" x="0" y="362.5" width="280" height="2.5" fill="url(#h-beam-{mode})" />
    <rect x="0" y="364" width="1200" height="26" fill="{c['bg_alt']}" opacity="0.55" />
    <text x="58" y="381" font-family="{FONT_MONO}" font-size="10" letter-spacing="1.5" fill="{c['muted']}">INDEX: 01 ABOUT  ·  02 WORK  ·  03 BUILDING  ·  04 STACK  ·  05 JOURNEY  ·  06 ACTIVITY  ·  07 CONNECT</text>
    <g class="scroll-bob"><text x="1142" y="381" text-anchor="end" font-family="{FONT_MONO}" font-size="10" letter-spacing="1.5" fill="{c['accent']}">SCROLL &#8595;</text></g>
  </g>
  <rect x="0.75" y="0.75" width="1198.5" height="388.5" rx="21.5" fill="none" stroke="url(#h-border-{mode})" stroke-width="1.5" />
</svg>"""


def build_journey(mode: str, m: dict) -> str:
    c = THEMES[mode]
    # Curated key milestones + automatically appends latest new public repo if newer than PXL3D!
    milestones = [
        ("JAN 09", "Account born", "joined @preetox", c["muted"]),
        ("NOV 23", "NETFOX", "streaming discovery", c["crimson"]),
        ("DEC 03", "WIIMI", "social deduction", c["violet"]),
        ("DEC 18", "FoxServe", "restaurant SaaS", c["amber"]),
        ("DEC 22", "Unwrapd", "3D gifting village", c["gold"]),
        ("DEC 25", "Open Source", "FOXCODE & FREEVERSE", c["accent"]),
        ("DEC 31", "PXL3D", "3D particle engine", c["cyan"]),
    ]

    # Check for any newer public repo created after 2026-12-31
    newer_pub = sorted(
        [
            r for r in m["public_repos"]
            if r["name"].lower() != USERNAME.lower()
            and r["createdAt"][:10] > "2026-12-31"
        ],
        key=lambda r: r["createdAt"],
    )
    if newer_pub:
        latest = newer_pub[-1]
        dt = datetime.strptime(latest["createdAt"][:10], "%Y-%m-%d")
        milestones = milestones[1:] + [(
            dt.strftime("%b %d").upper(),
            latest["name"][:14],
            (latest["description"][:22] if latest["description"] else "new public repo"),
            c["emerald"],
        )]

    xs = [90, 250, 410, 570, 730, 890, 1050]
    nodes = []
    for i, ((date, title, sub, col), x) in enumerate(zip(milestones, xs)):
        above = (i % 2 == 0)
        stem_y2 = 100 if above else 160
        ty_date, ty_title, ty_sub = (56, 75, 91) if above else (179, 198, 214)
        delay = f"{(i / (len(xs) - 1)) * 4.4:.2f}s"
        nodes.append(f"""
    <g>
      <line x1="{x}" y1="130" x2="{x}" y2="{stem_y2}" stroke="{c['border']}" stroke-width="1.2" />
      <circle cx="{x}" cy="130" r="10" fill="{col}" opacity="0" class="j-ring" style="animation-delay:{delay}" />
      <circle cx="{x}" cy="130" r="5.8" fill="{c['surface']}" stroke="{col}" stroke-width="2.2" class="j-node" style="animation-delay:{delay}" />
      <text x="{x}" y="{ty_date}" text-anchor="middle" font-family="{FONT_MONO}" font-size="10.2" letter-spacing="1.1" fill="{col}">{esc(date)}</text>
      <text x="{x}" y="{ty_title}" text-anchor="middle" font-family="{FONT_SANS}" font-size="14" font-weight="700" fill="{c['text']}">{esc(title)}</text>
      <text x="{x}" y="{ty_sub}" text-anchor="middle" font-family="{FONT_SANS}" font-size="11" fill="{c['muted']}">{esc(sub)}</text>
    </g>""")

    count_lbl = f"{m['total_repo_count']} REPOS TOTAL" if m["has_private_scope"] else f"{m['public_repo_count']} PUBLIC REPOS"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 258" width="1200" height="258" role="img" aria-label="Build Timeline for @preetox">
  <defs>
    <linearGradient id="j-line-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{c['muted']}" stop-opacity="0.5" />
      <stop offset="22%" stop-color="{c['crimson']}" />
      <stop offset="40%" stop-color="{c['violet']}" />
      <stop offset="58%" stop-color="{c['amber']}" />
      <stop offset="80%" stop-color="{c['accent_bright']}" />
      <stop offset="100%" stop-color="{c['cyan']}" />
    </linearGradient>
    <linearGradient id="j-pulse-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{c['accent']}" stop-opacity="0" />
      <stop offset="55%" stop-color="{c['accent_bright']}" stop-opacity="1" />
      <stop offset="100%" stop-color="{c['cyan']}" stop-opacity="0" />
    </linearGradient>
    <clipPath id="j-clip-{mode}"><rect x="0" y="0" width="1200" height="258" rx="16" /></clipPath>
  </defs>
  <style>
    .j-ring {{ animation: jRing 6.8s {EASE_OUT} infinite; transform-box: fill-box; transform-origin: center; }}
    .j-node {{ animation: jNode 6.8s {SINE} infinite; transform-box: fill-box; transform-origin: center; }}
    .j-travel {{ animation: jTravel 6.8s {SINE} infinite; }}
    .j-next {{ animation: jNext 2.6s {SINE} infinite; transform-box: fill-box; transform-origin: center; }}
    @keyframes jRing {{ 0% {{ transform: scale(0.7); opacity: 0.65; }} 24%, 100% {{ transform: scale(2.4); opacity: 0; }} }}
    @keyframes jNode {{ 0%, 100% {{ transform: scale(1); }} 8% {{ transform: scale(1.28); }} 20% {{ transform: scale(1); }} }}
    @keyframes jTravel {{ 0% {{ transform: translateX(-20px); opacity: 0; }} 8% {{ opacity: 1; }} 72% {{ transform: translateX(940px); opacity: 1; }} 86%, 100% {{ transform: translateX(1010px); opacity: 0; }} }}
    @keyframes jNext {{ 0%, 100% {{ transform: scale(1); opacity: 0.5; }} 50% {{ transform: scale(1.6); opacity: 1; }} }}
    @media (prefers-reduced-motion: reduce) {{ .j-ring, .j-node, .j-travel, .j-next {{ animation: none !important; }} }}
  </style>
  <g clip-path="url(#j-clip-{mode})">
    <rect width="1200" height="258" fill="{c['surface']}" />
    <text x="36" y="32" font-family="{FONT_MONO}" font-size="10.5" letter-spacing="1.8" fill="{c['muted']}">BUILD TIMELINE · AUTO-SYNCED REPO MILESTONES</text>
    <text x="1164" y="32" text-anchor="end" font-family="{FONT_MONO}" font-size="10.5" letter-spacing="1.2" fill="{c['cyan']}">{esc(count_lbl)}</text>
    <line x1="90" y1="130" x2="1104" y2="130" stroke="{c['border']}" stroke-width="2" />
    <line x1="90" y1="130" x2="1050" y2="130" stroke="url(#j-line-{mode})" stroke-width="2.4" />
    <rect class="j-travel" x="0" y="128.2" width="140" height="3.6" rx="1.8" fill="url(#j-pulse-{mode})" />
    {''.join(nodes)}
    <circle class="j-next" cx="1096" cy="130" r="3" fill="{c['cyan']}" />
    <text x="1128" y="133.5" font-family="{FONT_MONO}" font-size="10" fill="{c['cyan']}">NEXT?</text>
  </g>
  <rect x="0.75" y="0.75" width="1198.5" height="256.5" rx="15.5" fill="none" stroke="{c['border']}" stroke-width="1.2" />
</svg>"""


def build_activity(mode: str, m: dict) -> str:
    c = THEMES[mode]
    weeks = m["weeks"]
    lang_palette = {
        "TypeScript": c["accent"],
        "PLpgSQL": c["violet"],
        "JavaScript": c["amber"],
        "HTML": c["crimson"],
        "CSS": c["emerald"],
        "Python": "#5B9BD5",
        "Shell": c["muted"],
        "Java": c["gold"],
    }

    if m["has_private_scope"]:
        contrib_sub = f"{m['public_commits']} pub · {m['prs']} PR · {m['private_contribs']} priv"
        repo_val = str(m["total_repo_count"])
        repo_sub = f"{m['public_repo_count']} pub · {m['private_repo_count']} priv · {m['total_stars']} ★"
    else:
        contrib_sub = f"{m['public_commits']} commits · {m['prs']} PR"
        repo_val = str(m["public_repo_count"])
        repo_sub = f"public repos · {m['pub_stars']} ★"

    stats = [
        ("TOTAL CONTRIBUTIONS", f"{m['total_contribs']}", contrib_sub, c["accent"]),
        ("ACTIVE STREAK", f"{m['current_streak']}d", f"longest {m['longest_streak']}d · {m['streak_range']}", c["emerald"]),
        ("PEAK DAY", f"{m['peak']['contributionCount']}", f"{m['peak']['date']}", c["violet"]),
        ("REPOSITORIES", repo_val, repo_sub, c["amber"]),
    ]
    stat_nodes = []
    for i, (lbl, val, sub, col) in enumerate(stats):
        sx = 36 + i * 286
        delay = f"{i * 0.55:.2f}s"
        stat_nodes.append(f"""
    <g transform="translate({sx}, 52)">
      <rect width="270" height="76" rx="11" fill="{c['bg_alt']}" stroke="{c['border']}" stroke-width="1" />
      <rect class="st-bar" x="0" y="14" width="3.5" height="48" rx="1.75" fill="{col}" style="animation-delay:{delay}" />
      <text x="18" y="25" font-family="{FONT_MONO}" font-size="9.5" letter-spacing="1.4" fill="{c['muted']}">{esc(lbl)}</text>
      <text x="18" y="54" font-family="{FONT_SANS}" font-size="28" font-weight="800" fill="{c['text']}">{esc(val)}</text>
      <text x="254" y="54" text-anchor="end" font-family="{FONT_MONO}" font-size="9.2" fill="{c['muted']}">{esc(sub)}</text>
    </g>""")

    cell = 15.5
    gap = 4.6
    step = cell + gap
    n_weeks = len(weeks)
    grid_w = n_weeks * step - gap
    grid_x = 80
    grid_y = 178

    def heat_color(cnt: int) -> str:
        if cnt == 0:
            return c["heat_0"]
        if cnt <= 3:
            return c["heat_1"]
        if cnt <= 8:
            return c["heat_2"]
        if cnt <= 16:
            return c["heat_3"]
        return c["heat_4"]

    cells = []
    month_labels = []
    seen_months = set()
    last_label_wi = -4
    for wi, w in enumerate(weeks):
        wx = grid_x + wi * step
        first_day = w["contributionDays"][0]["date"]
        m_key = first_day[:7]
        if m_key not in seen_months:
            seen_months.add(m_key)
            if wi - last_label_wi >= 3 and not (wi == 0 and first_day[5:7] == "12"):
                last_label_wi = wi
                m_name = datetime.strptime(first_day, "%Y-%m-%d").strftime("%b").upper()
                month_labels.append(
                    f'<text x="{wx:.1f}" y="{grid_y - 10}" font-family="{FONT_MONO}" font-size="9.5" letter-spacing="1" fill="{c["muted"]}">{m_name}</text>'
                )
        for di, d in enumerate(w["contributionDays"]):
            dy = grid_y + di * step
            cnt = int(d["contributionCount"])
            col = heat_color(cnt)
            cls = ""
            extra = ""
            if cnt >= 1:
                delay = (wi * 0.14 + di * 0.18) % 3.6
                cls = ' class="hm-pop"' if cnt >= 9 else ' class="hm-glow"'
                extra = f' style="animation-delay:{delay:.2f}s"'
            cells.append(
                f'<rect x="{wx:.1f}" y="{dy:.1f}" width="{cell}" height="{cell}" rx="3.5" fill="{col}"{cls}{extra}>'
                f'<title>{d["date"]}: {cnt} contribution{"s" if cnt != 1 else ""}</title></rect>'
            )

    wd_xml = "".join(
        f'<text x="{grid_x - 12}" y="{grid_y + idx*step + 11.5:.1f}" text-anchor="end" font-family="{FONT_MONO}" font-size="9" fill="{c["faint"]}">{lbl}</text>'
        for idx, lbl in [(1, "MON"), (3, "WED"), (5, "FRI")]
    )

    bar_x, bar_y, bar_w, bar_h = 36, 344, 1128, 12
    bar_segments = []
    cur_x = bar_x
    legend_nodes = []
    lx = 36
    for i, (name, b) in enumerate(m["shown_langs"]):
        pct = b / m["total_bytes"]
        seg_w = max(4.0, pct * bar_w)
        if i == len(m["shown_langs"]) - 1:
            seg_w = (bar_x + bar_w) - cur_x
        col = lang_palette.get(name, c["muted"])
        bar_segments.append(f'<rect x="{cur_x:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="{bar_h}" fill="{col}" />')
        cur_x += seg_w
        pct_txt = f"{pct*100:.1f}%"
        legend_nodes.append(
            f'<circle cx="{lx + 4}" cy="375" r="4" fill="{col}" />'
            f'<text x="{lx + 14}" y="378.5" font-family="{FONT_MONO}" font-size="10.5" fill="{c["text_2"]}">{esc(name)} <tspan fill="{c["muted"]}">{pct_txt}</tspan></text>'
        )
        lx += int((len(name) + len(pct_txt) + 1) * 7.2 + 34)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 412" width="1200" height="412" role="img" aria-label="Genuine GitHub Activity and Language Breakdown for {USERNAME}">
  <defs>
    <clipPath id="a-clip-{mode}"><rect x="0" y="0" width="1200" height="412" rx="16" /></clipPath>
    <clipPath id="a-bar-{mode}"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6" /></clipPath>
    <linearGradient id="a-sheen-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0" />
      <stop offset="50%" stop-color="#FFFFFF" stop-opacity="{'0.34' if mode == 'dark' else '0.5'}" />
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0" />
    </linearGradient>
  </defs>
  <style>
    .st-bar {{ animation: stBar 4.2s {SINE} infinite; }}
    .hm-pop {{ animation: hmPop 3.8s {SINE} infinite; transform-box: fill-box; transform-origin: center; }}
    .hm-glow {{ animation: hmGlow 4.4s {SINE} infinite; }}
    .bar-sheen {{ animation: barSheen 6.5s {SINE} infinite; }}
    @keyframes stBar {{ 0%, 100% {{ opacity: 0.72; }} 50% {{ opacity: 1; }} }}
    @keyframes hmPop {{ 0%, 100% {{ opacity: 0.88; transform: scale(1); }} 50% {{ opacity: 1; transform: scale(1.1); }} }}
    @keyframes hmGlow {{ 0%, 100% {{ opacity: 0.78; }} 50% {{ opacity: 1; }} }}
    @keyframes barSheen {{ 0% {{ transform: translateX(-240px); opacity: 0; }} 14% {{ opacity: 1; }} 82% {{ opacity: 1; }} 100% {{ transform: translateX(1240px); opacity: 0; }} }}
    @media (prefers-reduced-motion: reduce) {{ .st-bar, .hm-pop, .hm-glow, .bar-sheen {{ animation: none !important; }} }}
  </style>
  <g clip-path="url(#a-clip-{mode})">
    <rect width="1200" height="412" fill="{c['surface']}" />
    <text x="36" y="33" font-family="{FONT_MONO}" font-size="10.5" letter-spacing="1.8" fill="{c['muted']}">GITHUB TELEMETRY · @{USERNAME.upper()} (AUTO-SYNCED API SNAPSHOT)</text>
    <text x="1164" y="33" text-anchor="end" font-family="{FONT_MONO}" font-size="10.5" letter-spacing="1" fill="{c['accent']}">UPDATED {esc(m['snap_label'])}</text>
    {''.join(stat_nodes)}
    <text x="36" y="152" font-family="{FONT_MONO}" font-size="10" letter-spacing="1.5" fill="{c['muted']}">CONTRIBUTION HEATMAP (TRAILING 53 WEEKS)</text>
    <g transform="translate({int(grid_x + grid_w - 134)}, 142)">
      <text x="0" y="9" font-family="{FONT_MONO}" font-size="9" fill="{c['faint']}">LESS</text>
      <rect x="30" y="0" width="10" height="10" rx="2" fill="{c['heat_0']}" />
      <rect x="44" y="0" width="10" height="10" rx="2" fill="{c['heat_1']}" />
      <rect x="58" y="0" width="10" height="10" rx="2" fill="{c['heat_2']}" />
      <rect x="72" y="0" width="10" height="10" rx="2" fill="{c['heat_3']}" />
      <rect x="86" y="0" width="10" height="10" rx="2" fill="{c['heat_4']}" />
      <text x="103" y="9" font-family="{FONT_MONO}" font-size="9" fill="{c['faint']}">MORE</text>
    </g>
    {''.join(month_labels)}
    {wd_xml}
    {''.join(cells)}
    <text x="36" y="333" font-family="{FONT_MONO}" font-size="10" letter-spacing="1.5" fill="{c['muted']}">LANGUAGE SHARE ACROSS {m['lang_repo_count']} REPOSITORIES ({m['total_bytes'] / (1024*1024):.1f} MB SOURCE)</text>
    <g clip-path="url(#a-bar-{mode})">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" fill="{c['heat_0']}" />
      {''.join(bar_segments)}
      <rect class="bar-sheen" x="0" y="{bar_y}" width="200" height="{bar_h}" fill="url(#a-sheen-{mode})" />
    </g>
    {''.join(legend_nodes)}
    <text x="1164" y="396" text-anchor="end" font-family="{FONT_MONO}" font-size="9.2" fill="{c['faint']}">Auto-updated via GitHub Actions · Zero fabricated metrics</text>
  </g>
  <rect x="0.75" y="0.75" width="1198.5" height="410.5" rx="15.5" fill="none" stroke="{c['border']}" stroke-width="1.2" />
</svg>"""


# ---------------------------------------------------------------------------
# README.md marker updates
# ---------------------------------------------------------------------------
def replace_marker(text: str, name: str, body: str) -> str:
    pattern = re.compile(rf"(<!-- {re.escape(name)}:START -->).*?(<!-- {re.escape(name)}:END -->)", re.DOTALL)
    if not pattern.search(text):
        return text
    return pattern.sub(rf"\1\n{body}\n\2", text)


def build_auto_stats_html(m: dict) -> str:
    months_str = " &middot; ".join(
        f"{datetime.strptime(k, '%Y-%m').strftime('%b')}: {v}"
        for k, v in sorted(m["monthly"].items())[-4:]
    )
    if m["has_private_scope"]:
        contrib_ctx = f"{m['public_commits']} public commits &middot; {m['prs']} PR &middot; {m['private_contribs']} private contributions"
        repos_val = f"<strong>{m['total_repo_count']}</strong>"
        repos_ctx = f"{m['public_repo_count']} public &middot; {m['private_repo_count']} private (incl. profile repo)"
        stars_val = f"<strong>{m['total_stars']}</strong>"
        stars_ctx = f"{m['pub_stars']} on public repos &middot; {m['total_stars'] - m['pub_stars']} on private repos"
    else:
        contrib_ctx = f"{m['public_commits']} public commits &middot; {m['prs']} PR (add <code>PROFILE_TOKEN</code> secret for private totals)"
        repos_val = f"<strong>{m['public_repo_count']}</strong>"
        repos_ctx = "public repositories (incl. profile repo)"
        stars_val = f"<strong>{m['pub_stars']}</strong>"
        stars_ctx = "across public repositories"

    return f"""<br />
<table>
  <thead>
    <tr>
      <th align="left">Metric</th>
      <th align="right">Value</th>
      <th align="left">Context</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>Account created</td>
      <td align="right"><code>2026-01-09</code></td>
      <td><code>@{USERNAME}</code> (display name: <code>PRE3TOX</code>)</td>
    </tr>
    <tr>
      <td>Total contributions (12m)</td>
      <td align="right"><strong>{m['total_contribs']}</strong></td>
      <td>{contrib_ctx}</td>
    </tr>
    <tr>
      <td>Active days</td>
      <td align="right"><strong>{m['active_days']}</strong></td>
      <td>{months_str}</td>
    </tr>
    <tr>
      <td>Current / longest streak</td>
      <td align="right"><strong>{m['current_streak']}d / {m['longest_streak']}d</strong></td>
      <td>{esc(m['streak_range'])}</td>
    </tr>
    <tr>
      <td>Peak single day</td>
      <td align="right"><strong>{m['peak']['contributionCount']}</strong></td>
      <td><code>{esc(m['peak']['date'])}</code></td>
    </tr>
    <tr>
      <td>Repositories</td>
      <td align="right">{repos_val}</td>
      <td>{repos_ctx}</td>
    </tr>
    <tr>
      <td>Stars received</td>
      <td align="right">{stars_val}</td>
      <td>{stars_ctx}</td>
    </tr>
    <tr>
      <td>Followers / Following</td>
      <td align="right"><strong>{m['followers']} / {m['following']}</strong></td>
      <td>Auto-synced <code>{esc(m['snap_iso'])}</code></td>
    </tr>
  </tbody>
</table>"""


def build_auto_repos_md(m: dict) -> str:
    # List ALL public repositories (excluding the profile repo itself), newest push first.
    # Every newly created public repo shows up here automatically!
    pubs = sorted(
        [r for r in m["public_repos"] if r["name"].lower() != USERNAME.lower()],
        key=lambda r: r.get("pushedAt") or "",
        reverse=True,
    )
    if not pubs:
        return "_No public repositories found yet._"

    lines = [
        "| Repository | Description | Language | Stars | Updated |",
        "| :--- | :--- | :--- | ---: | :--- |",
    ]
    for r in pubs:
        name = r["name"]
        url = r["url"]
        desc = r["description"] or "No description yet"
        if len(desc) > 96:
            desc = desc[:93].rstrip() + "…"
        lang = (r.get("primaryLanguage") or {}).get("name") or "—"
        stars = r["stargazerCount"]
        pushed = (r.get("pushedAt") or "")[:10] or "—"
        lines.append(f"| [**`{name}`**]({url}) | {desc} | `{lang}` | {stars} | `{pushed}` |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-local", type=Path, help="Load contrib.json, repos_now.json, langs.json from dir")
    args = ap.parse_args()

    if args.from_local:
        data = load_local_data(args.from_local)
    else:
        token = os.environ.get("PROFILE_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
        if not token:
            raise SystemExit("Missing PROFILE_TOKEN or GITHUB_TOKEN")
        data = fetch_live_data(token)

    m = compute_metrics(data)
    for mode in ("dark", "light"):
        write_svg(f"hero-{mode}.svg", build_hero(mode, m))
        write_svg(f"journey-{mode}.svg", build_journey(mode, m))
        write_svg(f"activity-{mode}.svg", build_activity(mode, m))

    if README_PATH.exists():
        readme = README_PATH.read_text(encoding="utf-8")
        readme = replace_marker(readme, "AUTO-STATS", build_auto_stats_html(m))
        readme = replace_marker(readme, "AUTO-REPOS", build_auto_repos_md(m))
        readme = replace_marker(readme, "AUTO-STAMP", f"<sub>Auto-synced from GitHub API &middot; last updated <code>{m['snap_iso']}</code></sub>")
        README_PATH.write_text(readme, encoding="utf-8")

    print(
        f"Updated profile for @{USERNAME}: "
        f"{m['total_contribs']} contribs, {m['current_streak']}d streak, "
        f"{m['public_repo_count']} public / {m['total_repo_count']} total repos, "
        f"private_scope={m['has_private_scope']}"
    )


if __name__ == "__main__":
    main()
