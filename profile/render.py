#!/usr/bin/env python3
"""Render GitHub profile README cards as self-contained SVG images.

The SVG files contain no JavaScript and no remote image/font references. The
renderer embeds per-card font subsets, avatar pixels, and Simple Icons paths.
Set STATIC=1 to create a motion-free preview / final-state render.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
import json
import math
import os
import random
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
PROFILE_DIR = ROOT / "profile"
CARDS_DIR = PROFILE_DIR / "cards"
CONFIG_PATH = PROFILE_DIR / "config.json"
ICONS_PATH = PROFILE_DIR / "icons.json"
STATIC = os.getenv("STATIC", "0").strip().lower() in {"1", "true", "yes"}
OFFLINE = os.getenv("OFFLINE", "0").strip().lower() in {"1", "true", "yes"}
TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

BG = "#0F1012"
BORDER = "#26292E"
TEXT = "#F3EEE6"
MUTED = "#A29C94"
TANGERINE = "#FF8A3D"
BUTTER = "#FFD45C"
SAGE = "#8FD694"
BLUSH = "#FF9EB1"
HEAT = ["#1C1E22", "#2E4429", "#4C7A38", "#8FD694", "#FFD45C", "#FF8A3D"]

# Simple Icons paths are hydrated into profile/icons.json by the renderer. The
# workflow has network access; a local/offline render gracefully uses monograms.
TECHS = [
    ("HTML5", "html5"), ("CSS", "css"), ("JavaScript", "javascript"),
    ("TypeScript", "typescript"), ("React", "react"), ("Vite", "vite"),
    ("Tailwind", "tailwindcss"), ("Bootstrap", "bootstrap"),
    ("Redux", "redux"), ("Next.js", "nextdotjs"), ("Expo", "expo"),
    ("Node.js", "nodedotjs"), ("Express", "express"), ("PHP", "php"),
    ("Laravel", "laravel"), ("MongoDB", "mongodb"), ("MySQL", "mysql"),
    ("PostgreSQL", "postgresql"), ("Firebase", "firebase"), ("Git", "git"),
    ("GitHub", "github"), ("Postman", "postman"), ("Docker", "docker"),
    ("Linux", "linux"), ("Python", "python"), ("FastAPI", "fastapi"),
    ("Flask", "flask"), ("Socket.IO", "socketdotio"), ("Redis", "redis"),
    ("NGINX", "nginx"), ("Figma", "figma"), ("Android", "android"),
    ("npm", "npm"), ("Vercel", "vercel"), ("GitHub Actions", "githubactions"),
    ("Webpack", "webpack"),
]

# Muted brand tints are intentional: official neon cyan/purple hues are softened
# to respect the charcoal / warm-neutral visual system.
LOGO_COLORS = {
    "html5": "#C85B36", "css": "#397A9D", "javascript": "#BDA02E",
    "typescript": "#4E789A", "react": "#668F8F", "vite": "#B0804D",
    "tailwindcss": "#5D8980", "bootstrap": "#8E7967", "redux": "#806D5F",
    "nextdotjs": "#2B2C2F", "expo": "#4A4B4D", "nodedotjs": "#6C9E65",
    "express": "#B7B0A5", "php": "#7C8996", "laravel": "#C75C48",
    "mongodb": "#6F9F58", "mysql": "#5F829A", "postgresql": "#5D7F9D",
    "firebase": "#D5A044", "git": "#D56D48", "github": "#E6E0D7",
    "postman": "#E97843", "docker": "#5E8791", "linux": "#C4A951",
    "python": "#5D8D8C", "fastapi": "#559783", "flask": "#D5D0C7",
    "socketdotio": "#BDB6AA", "redis": "#C96258", "nginx": "#659B76",
    "figma": "#D87559", "android": "#78A77A", "npm": "#C85B57",
    "vercel": "#ECE8E0", "githubactions": "#8397A0", "webpack": "#6B8F94",
    "leetcode": "#D99A47", "codechef": "#C9A07C", "geeksforgeeks": "#6D9B76",
    "hackerrank": "#75A77E", "linkedin": "#7296A8",
}

PLATFORM_META = {
    "leetcode": {"label": "LeetCode", "slug": "leetcode", "color": TANGERINE,
                 "home": "https://leetcode.com/"},
    "codechef": {"label": "CodeChef", "slug": "codechef", "color": BLUSH,
                 "home": "https://www.codechef.com/"},
    "geeksforgeeks": {"label": "GeeksforGeeks", "slug": "geeksforgeeks", "color": SAGE,
                      "home": "https://www.geeksforgeeks.org/"},
    "hackerrank": {"label": "HackerRank", "slug": "hackerrank", "color": BUTTER,
                   "home": "https://www.hackerrank.com/"},
}


def esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def fmt_num(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "—"


def safe_text(value: Any, limit: int = 140) -> str:
    value = re.sub(r"\s+", " ", str(value or "")).strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def http_get(url: str, *, headers: dict[str, str] | None = None, timeout: int = 12) -> bytes:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "profile-card-renderer/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class FontManager:
    """Fetch, subset, measure and embed local font data using fontTools."""

    def __init__(self) -> None:
        self.sources: dict[str, bytes] = {}
        self.fonts: dict[str, Any] = {}
        self.metric_fonts: dict[tuple[str, int], Any] = {}
        self.variable_display = False
        self.fallback = False
        self._load_sources()

    def _read_url(self, urls: list[str]) -> bytes | None:
        if OFFLINE:
            return None
        for url in urls:
            try:
                data = http_get(url, timeout=10)
                if data[:4] in {b"wOFF", b"wOF2", b"\x00\x01\x00\x00", b"OTTO"}:
                    return data
            except Exception:
                continue
        return None

    def _load_sources(self) -> None:
        from fontTools.ttLib import TTFont
        static_base = "https://cdn.jsdelivr.net/npm/@fontsource/bricolage-grotesque@5.3.0/files/"
        variable_base = "https://cdn.jsdelivr.net/npm/@fontsource-variable/bricolage-grotesque@5.3.0/files/"
        for weight in ("500", "700", "800"):
            data = self._read_url([
                f"{static_base}bricolage-grotesque-latin-{weight}-normal.woff",
                f"{static_base}bricolage-grotesque-latin-{weight}-normal.woff2",
            ])
            if data:
                self.sources[f"display_{weight}"] = data
        if len([k for k in self.sources if k.startswith("display_")]) != 3:
            var = self._read_url([
                f"{variable_base}bricolage-grotesque-latin-wght-normal.woff2",
            ])
            if var:
                for weight in ("500", "700", "800"):
                    self.sources[f"display_{weight}"] = var
        mono_base = "https://cdn.jsdelivr.net/npm/@fontsource/fragment-mono@5.3.0/files/"
        mono = self._read_url([
            f"{mono_base}fragment-mono-latin-400-normal.woff",
            f"{mono_base}fragment-mono-latin-400-normal.woff2",
        ])
        if mono:
            self.sources["mono_400"] = mono

        # An offline render is still useful for review. CI replaces these with
        # the Fontsource package files before the profile cards are committed.
        fallbacks = {
            "display_500": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "display_700": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "display_800": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "mono_400": "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        }
        for key, path in fallbacks.items():
            if key not in self.sources and Path(path).exists():
                self.sources[key] = Path(path).read_bytes()
                self.fallback = True
        try:
            for key, data in self.sources.items():
                self.fonts[key] = TTFont(__import__("io").BytesIO(data))
            display_fonts = [self.fonts.get(f"display_{weight}") for weight in (500, 700, 800)]
            display_sources = [self.sources.get(f"display_{weight}") for weight in (500, 700, 800)]
            self.variable_display = bool(
                display_fonts[0] and "fvar" in display_fonts[0]
                and display_sources[0] and all(data == display_sources[0] for data in display_sources)
            )
        except Exception:
            self.fonts = {}
            self.fallback = True

    def width(self, text: str, size: float, family: str = "display", weight: int = 700) -> float:
        key = f"{family}_{weight}" if family == "display" else "mono_400"
        font = self.fonts.get(key)
        if not font:
            factor = 0.61 if family == "display" else 0.62
            return len(text) * size * factor
        if family == "display" and "fvar" in font:
            cache_key = (family, weight)
            if cache_key not in self.metric_fonts:
                try:
                    from fontTools.varLib.instancer import instantiateVariableFont
                    self.metric_fonts[cache_key] = instantiateVariableFont(font, {"wght": float(weight)}, inplace=False)
                except Exception:
                    self.metric_fonts[cache_key] = font
            font = self.metric_fonts[cache_key]
        cmap = {}
        for table in font["cmap"].tables:
            cmap.update(table.cmap)
        metrics = font["hmtx"].metrics
        units = font["head"].unitsPerEm
        total = 0
        for char in text:
            glyph = cmap.get(ord(char), ".notdef")
            total += metrics.get(glyph, metrics.get(".notdef", (units * 0.6, 0)))[0]
        return total / units * size

    def subset_uri(self, key: str, text: str) -> str | None:
        font = self.fonts.get(key)
        if not font:
            return None
        try:
            from fontTools import subset
            clone = __import__("copy").deepcopy(font)
            if "FFTM" in clone:
                del clone["FFTM"]
            options = subset.Options()
            options.layout_features = ["kern", "liga"]
            options.name_IDs = [1, 2, 4, 6]
            options.name_legacy = True
            options.name_languages = [0x409]
            subsetter = subset.Subsetter(options=options)
            subsetter.populate(text="".join(sorted(set(text))) or " ")
            subsetter.subset(clone)
            clone.flavor = "woff"
            buf = __import__("io").BytesIO()
            clone.save(buf)
            return "data:font/woff;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception as exc:
            print(f"font subset skipped for {key}: {exc}", file=sys.stderr)
            return None

    def css(self, text: str) -> str:
        parts = []
        if self.variable_display:
            uri = self.subset_uri("display_500", text)
            if uri:
                parts.append(
                    f"@font-face{{font-family:'Bricolage Grotesque';font-style:normal;"
                    f"font-weight:200 800;src:url('{uri}') format('woff');}}"
                )
        else:
            for weight in (500, 700, 800):
                uri = self.subset_uri(f"display_{weight}", text)
                if uri:
                    parts.append(
                        f"@font-face{{font-family:'Bricolage Grotesque';font-style:normal;"
                        f"font-weight:{weight};src:url('{uri}') format('woff');}}"
                    )
        uri = self.subset_uri("mono_400", text)
        if uri:
            parts.append(
                f"@font-face{{font-family:'Fragment Mono';font-style:normal;"
                f"font-weight:400;src:url('{uri}') format('woff');}}"
            )
        return "\n".join(parts)


FONT = FontManager()


def load_config() -> dict[str, Any]:
    config = load_json(CONFIG_PATH, {})
    defaults = {
        "name": "Herambavignesh",
        "username": "Heramba-vigneshkumar",
        "role": "MERN Stack + PHP Developer",
        "roles": ["Full-Stack Developer", "MERN Stack Developer", "PHP Backend Developer", "React Native Developer"],
        "location": "India",
        "college": "B.Sc. Computer Science · Dr. Zakir Husain College · Alagappa University",
        "college_years": "",
        "learning": ["React Native", "Cloud Deployment", "DevOps"],
        "skills": ["React", "Node.js", "Express", "PHP", "MongoDB", "MySQL"],
        "email": "herambaofficial@gmail.com",
        "linkedin": "https://linkedin.com/in/heramba",
        "avatar_url": "https://avatars.githubusercontent.com/u/189696259?v=4",
        "platforms": {},
        "projects": [],
    }
    for key, value in defaults.items():
        config.setdefault(key, value)
    return config


def download_simple_icons() -> dict[str, dict[str, str]]:
    cache = load_json(ICONS_PATH, {"source": "Simple Icons", "icons": {}})
    icons = cache.setdefault("icons", {})
    changed = False
    icon_catalog = TECHS + [("LeetCode", "leetcode"), ("CodeChef", "codechef"), ("GeeksforGeeks", "geeksforgeeks"), ("HackerRank", "hackerrank"), ("LinkedIn", "linkedin")]
    for label, slug in icon_catalog:
        if OFFLINE:
            continue
        existing = icons.get(slug, {})
        if existing.get("path"):
            continue
        candidates = [
            f"https://cdn.jsdelivr.net/npm/simple-icons@latest/icons/{slug}.svg",
            f"https://raw.githubusercontent.com/simple-icons/simple-icons/develop/icons/{slug}.svg",
        ]
        for url in candidates:
            try:
                svg = http_get(url, timeout=8).decode("utf-8", "replace")
                path_match = re.search(r"<path[^>]*\bd=['\"]([^'\"]+)['\"]", svg)
                if path_match:
                    icons[slug] = {"title": label, "color": LOGO_COLORS.get(slug, TEXT), "path": path_match.group(1)}
                    changed = True
                    break
            except Exception:
                continue
    if changed or not ICONS_PATH.exists():
        cache["source"] = "Simple Icons · https://simpleicons.org/"
        save_json(ICONS_PATH, cache)
    return icons


ICONS = download_simple_icons()


def icon_path(slug: str) -> str:
    return str(ICONS.get(slug, {}).get("path", ""))


def icon_svg(slug: str, x: float, y: float, size: float, color: str | None = None) -> str:
    path = icon_path(slug)
    tint = color or LOGO_COLORS.get(slug, TEXT)
    if not path:
        label = next((name[:2].upper() for name, code in TECHS if code == slug), slug[:2].upper())
        return (f'<text x="{x + size/2:.1f}" y="{y + size*.69:.1f}" text-anchor="middle" '
                f'font-size="{size*.42:.1f}" font-weight="800" fill="{esc(tint)}">{esc(label)}</text>')
    # Simple Icons use a 24 x 24 viewBox.
    return (f'<g transform="translate({x:.1f} {y:.1f}) scale({size/24:.4f})" fill="{esc(tint)}">'
            f'<path d="{path}"/></g>')


def sample_days(end: dt.date) -> list[dict[str, Any]]:
    # Keep a complete 53 × 7 calendar so the sample fallback has the same
    # geometry as GitHub's contributionCalendar weeks. Future dates in the
    # current week remain empty rather than acquiring synthetic activity.
    monday = end - dt.timedelta(days=end.weekday())
    start = monday - dt.timedelta(days=52 * 7)
    days = []
    for i in range(53 * 7):
        date = start + dt.timedelta(days=i)
        digest = hashlib.sha256(f"heramba-profile-{date.isoformat()}".encode()).digest()
        raw = digest[0] % 10
        count = 0 if date > end or raw < 4 else (1 + digest[1] % 3 if raw < 8 else 4 + digest[2] % 9)
        days.append({"date": date.isoformat(), "count": count, "weekday": date.weekday(), "color": None})
    return days


def graphql_data(config: dict[str, Any]) -> dict[str, Any] | None:
    if not TOKEN:
        return None
    username = config["username"]
    today = dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=364)
    from_iso = f"{start.isoformat()}T00:00:00Z"
    to_iso = f"{today.isoformat()}T23:59:59Z"
    query = r"""
    query ProfileCards($login: String!, $from: DateTime!, $to: DateTime!, $prs: String!, $issues: String!) {
      user(login: $login) {
        name
        avatarUrl(size: 512)
        location
        createdAt
        followers { totalCount }
        repositories(first: 100, ownerAffiliations: OWNER, orderBy: {field: PUSHED_AT, direction: DESC}) {
          totalCount
          nodes {
            name
            url
            description
            isFork
            isPrivate
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges { size node { name color } }
            }
          }
        }
        repositoriesContributedTo(first: 100) { totalCount }
        contributionsCollection(from: $from, to: $to) {
          totalCommitContributions
          totalIssueContributions
          totalPullRequestContributions
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays { date contributionCount weekday color contributionLevel }
            }
          }
        }
        pinnedItems(first: 6) {
          nodes {
            ... on Repository { name url description isPrivate stargazerCount }
          }
        }
      }
      pullRequests: search(query: $prs, type: ISSUE, first: 1) { issueCount }
      issues: search(query: $issues, type: ISSUE, first: 1) { issueCount }
    }
    """
    payload = {
        "query": query,
        "variables": {
            "login": username,
            "from": from_iso,
            "to": to_iso,
            "prs": f"author:{username} type:pr",
            "issues": f"author:{username} type:issue",
        },
    }
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "User-Agent": "heramba-profile-cards/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            result = json.loads(response.read().decode("utf-8"))
        if result.get("errors") or not result.get("data", {}).get("user"):
            print("GitHub GraphQL returned errors; using labelled sample data.", file=sys.stderr)
            return None
        user = result["data"]["user"]
        repos = user.get("repositories", {}).get("nodes", [])
        collection = user.get("contributionsCollection", {})
        calendar = collection.get("contributionCalendar", {})
        days = []
        for week in calendar.get("weeks", []):
            for day in week.get("contributionDays", []):
                days.append({
                    "date": day.get("date"),
                    "count": int(day.get("contributionCount", 0)),
                    "weekday": int(day.get("weekday", 0)),
                    "color": day.get("color"),
                    "level": day.get("contributionLevel", "NONE"),
                })
        lang_totals: dict[str, int] = {}
        stars = 0
        for repo in repos:
            if not repo.get("isFork"):
                stars += int(repo.get("stargazerCount", 0))
            for edge in repo.get("languages", {}).get("edges", []):
                lang = edge.get("node", {}).get("name")
                if lang:
                    lang_totals[lang] = lang_totals.get(lang, 0) + int(edge.get("size", 0))
        contributed = user.get("repositoriesContributedTo", {}).get("totalCount", 0)
        created = user.get("createdAt", "")
        try:
            created_date = dt.datetime.fromisoformat(created.replace("Z", "+00:00")).date()
            years = max(0, (today - created_date).days // 365)
            account_date = created_date.isoformat()
        except Exception:
            years, account_date = 0, ""
        return {
            "sample": False,
            "name": user.get("name") or config["name"],
            "avatar_url": user.get("avatarUrl") or f"https://avatars.githubusercontent.com/{username}",
            "location": user.get("location") or config["location"],
            "created_at": account_date,
            "account_years": years,
            "followers": int(user.get("followers", {}).get("totalCount", 0)),
            "repos": int(user.get("repositories", {}).get("totalCount", 0)),
            "stars": stars,
            "commits": int(collection.get("totalCommitContributions", 0)),
            "prs": int(result["data"].get("pullRequests", {}).get("issueCount", 0)),
            "issues": int(result["data"].get("issues", {}).get("issueCount", 0)),
            "contributed_to": int(contributed),
            "contributions": int(calendar.get("totalContributions", 0)),
            "days": sorted(days, key=lambda d: d.get("date") or ""),
            "languages": lang_totals,
        }
    except Exception as exc:
        print(f"GitHub API unavailable ({exc}); using labelled sample data.", file=sys.stderr)
        return None


def build_data(config: dict[str, Any]) -> dict[str, Any]:
    end = dt.datetime.now(dt.timezone.utc).date()
    live = graphql_data(config)
    if live:
        days = live.get("days", [])
        if len(days) < 300:
            # Preserve the exact contribution calendar returned by GitHub where
            # possible; only pad missing dates with zeroes if the API is partial.
            by_date = {d.get("date"): d for d in days}
            full = sample_days(end)
            days = [by_date.get(d["date"], {**d, "count": 0}) for d in full]
        live["days"] = days[-(53 * 7):]
        live["calendar_end"] = end.isoformat()
        live["avatar_png"] = get_avatar_png(live.get("avatar_url"))
        live["achievements"] = scrape_achievements(config["username"])
        return live

    rng = random.Random(189696259)
    days = sample_days(end)
    sample = {
        "sample": True,
        "name": config["name"],
        "location": config["location"],
        "created_at": "",
        "account_years": None,
        "followers": 12,
        "repos": 8,
        "stars": 24,
        "commits": sum(d["count"] for d in days),
        "prs": 14,
        "issues": 9,
        "contributed_to": 6,
        "contributions": sum(d["count"] for d in days),
        "days": days,
        "languages": {"JavaScript": 58000, "PHP": 27000, "HTML": 16000, "CSS": 13000, "Python": 6000},
        "calendar_end": end.isoformat(),
        "avatar_url": config.get("avatar_url"),
        "achievements": [],
    }
    sample["avatar_png"] = get_avatar_png(sample["avatar_url"])
    return sample


def get_avatar_png(url: str | None) -> bytes:
    if url and not OFFLINE:
        try:
            raw = http_get(url, timeout=10)
            image = Image.open(__import__("io").BytesIO(raw)).convert("RGB")
            image.thumbnail((256, 256))
            canvas = Image.new("RGB", (256, 256), "#25282B")
            canvas.paste(image, ((256 - image.width) // 2, (256 - image.height) // 2))
            output = __import__("io").BytesIO()
            canvas.save(output, format="PNG", optimize=True)
            return output.getvalue()
        except Exception:
            pass
    # Clearly labelled local-only fallback; CI normally downloads the real avatar.
    image = Image.new("RGB", (256, 256), "#23262A")
    draw = ImageDraw.Draw(image)
    for y in range(256):
        color = (30 + y // 28, 32 + y // 20, 35 + y // 16)
        draw.line((0, y, 256, y), fill=color)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 82)
    except OSError:
        font = ImageFont.load_default()
    label = "HV"
    box = draw.textbbox((0, 0), label, font=font)
    draw.text(((256 - (box[2] - box[0])) / 2, (256 - (box[3] - box[1])) / 2 - box[1]), label, font=font, fill="#F3EEE6")
    output = __import__("io").BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def scrape_achievements(username: str) -> list[dict[str, str]]:
    url = f"https://github.com/{username}?tab=achievements"
    try:
        raw = http_get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; ProfileCardRenderer/1.0)"}, timeout=12)
        page = raw.decode("utf-8", "replace")
        # GitHub adds achievement names to image alt/title and badge descriptions.
        candidates: list[str] = []
        for match in re.finditer(r"(?:alt|title|aria-label)=\"([^\"]{2,100})\"", page, re.I):
            value = html.unescape(match.group(1)).strip()
            if any(term in value.lower() for term in ("pull shark", "quickdraw", "starstruck", "galaxy brain", "pair extraordinaire", "yolo", "public sponsor")):
                candidates.append(value)
        unique = []
        seen = set()
        for label in candidates:
            key = label.lower()
            if key not in seen:
                seen.add(key)
                tier = "x3" if re.search(r"\b(3|three)\b", label.lower()) else "x2" if re.search(r"\b(2|two)\b", label.lower()) else ""
                clean = re.sub(r"\s*[-–—:]?\s*(x[23]|tier\s*[123])\s*$", "", label, flags=re.I)
                unique.append({"name": clean[:36], "tier": tier})
        return unique[:12]
    except Exception:
        return []


def contribution_streaks(days: list[dict[str, Any]], today: str) -> dict[str, Any]:
    ordered = sorted(days, key=lambda d: d.get("date") or "")
    active = [d for d in ordered if int(d.get("count", 0)) > 0]
    longest = 0
    longest_start = longest_end = ""
    run = 0
    run_start = ""
    previous = None
    for day in ordered:
        date = dt.date.fromisoformat(day["date"])
        if int(day.get("count", 0)) > 0:
            if previous and date == previous + dt.timedelta(days=1):
                run += 1
            else:
                run = 1
                run_start = day["date"]
            if run > longest:
                longest = run
                longest_start = run_start
                longest_end = day["date"]
            previous = date
        else:
            run = 0
            previous = date
    by_date = {d.get("date"): int(d.get("count", 0)) for d in ordered}
    cursor = dt.date.fromisoformat(today)
    if by_date.get(cursor.isoformat(), 0) == 0:
        cursor -= dt.timedelta(days=1)
    current = 0
    current_end = cursor.isoformat()
    while by_date.get(cursor.isoformat(), 0) > 0:
        current += 1
        current_start = cursor.isoformat()
        cursor -= dt.timedelta(days=1)
    if current:
        current_start = current_start
    else:
        current_start = ""
        current_end = ""
    return {
        "active_days": len(active),
        "current": current,
        "current_start": current_start,
        "current_end": current_end,
        "longest": longest,
        "longest_start": longest_start,
        "longest_end": longest_end,
    }


class Card:
    def __init__(self, width: int, height: int, title: str, *, sample: bool = False) -> None:
        self.width = width
        self.height = height
        self.title = title
        self.sample = sample
        self.body: list[str] = []
        self.used_text: list[str] = []

    def add(self, value: str) -> None:
        self.body.append(value)

    def t(self, value: Any, x: float, y: float, size: float = 16, *, color: str = TEXT,
          weight: int = 500, family: str = "display", anchor: str = "start",
          opacity: float = 1, letter: float | None = None, cls: str = "") -> str:
        value = str(value)
        self.used_text.append(value)
        fam = "Fragment Mono" if family == "mono" else "Bricolage Grotesque"
        classes = " ".join(x for x in (("mono" if family == "mono" else ""), cls) if x)
        cls_attr = f' class="{esc(classes)}"' if classes else ""
        letter_attr = f' letter-spacing="{letter}"' if letter is not None else ""
        return (f'<text x="{x:.2f}" y="{y:.2f}" font-family="{fam}" font-size="{size}" '
                f'font-weight="{weight}" fill="{esc(color)}" text-anchor="{anchor}" opacity="{opacity}"'
                f'{letter_attr}{cls_attr}>{esc(value)}</text>')

    def measure(self, value: str, size: float, *, family: str = "display", weight: int = 700) -> float:
        return FONT.width(value, size, family, weight)

    def base_css(self, extra: str = "") -> str:
        motion = "" if STATIC else r"""
        @keyframes ringTurn{to{transform:rotate(360deg)}}
        @keyframes blink{0%,45%{opacity:1}50%,100%{opacity:.1}}
        @keyframes tileBuild{0%{opacity:0;transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(.78)}10%{opacity:1}22%{opacity:1;transform:translate(0,0) rotate(0) scale(1)}30%,70%{opacity:0;transform:translate(0,0) scale(.92)}82%{opacity:1;transform:translate(0,0) rotate(0) scale(1)}93%{opacity:1;transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(.78)}100%{opacity:0}}
        @keyframes photoReveal{0%,20%{opacity:0}29%,78%{opacity:1}88%,100%{opacity:0}}
        @keyframes scanSweep{0%,28%{transform:translateX(-190px);opacity:0}38%{opacity:.4}52%{transform:translateX(190px);opacity:0}100%{transform:translateX(190px);opacity:0}}
        @keyframes orbitPulse{0%,100%{opacity:.62}50%{opacity:1}}
        @keyframes cursor{0%,48%{opacity:1}49%,100%{opacity:0}}
        @keyframes chatIn{0%,7%{opacity:0;transform:translateY(11px)}12%,88%{opacity:1;transform:translateY(0)}100%{opacity:0;transform:translateY(-3px)}}
        @keyframes typing{0%,4%{opacity:0}5%,10%{opacity:1}12%,100%{opacity:0}}
        @keyframes dotBounce{0%,65%,100%{transform:translateY(0)}30%{transform:translateY(-4px)}}
        @keyframes gentleFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}
        @keyframes barGrow{0%{transform:scaleY(.08)}65%{transform:scaleY(1)}100%{transform:scaleY(1)}}
        @keyframes popValue{0%,35%{opacity:0;transform:translateY(9px)}60%,100%{opacity:1;transform:translateY(0)}}
        @keyframes flip{0%,42%{transform:rotateY(0)}50%,92%{transform:rotateY(180deg)}100%{transform:rotateY(360deg)}}
        @keyframes dropCell{0%{opacity:0;transform:translateY(-42px) scale(.9)}22%{opacity:1;transform:translateY(5px) scale(1.04)}32%,71%{opacity:1;transform:translateY(0) scale(1)}88%,100%{opacity:0;transform:translateY(0) scale(1.18)}}
        @keyframes craneTravel{0%{transform:translateX(0)}64%{transform:translateX(690px)}100%{transform:translateX(0)}}
        @keyframes shine{0%{transform:translateX(-150px);opacity:0}20%{opacity:.28}55%,100%{transform:translateX(460px);opacity:0}}
        @keyframes ridgeRise{0%{opacity:.1;transform:translateY(54px)}50%,100%{opacity:1;transform:translateY(0)}}
        @keyframes flame{0%,100%{transform:translateY(0) scale(1)}50%{transform:translateY(-5px) scale(1.08)}}
        @keyframes trophyTurn{0%,100%{transform:rotateY(-8deg)}50%{transform:rotateY(8deg)}}
        @keyframes badgeSpin{0%{transform:rotateY(-95deg) scale(.7);opacity:0}18%,80%{transform:rotateY(0) scale(1);opacity:1}100%{transform:rotateY(95deg) scale(.7);opacity:0}}
        @keyframes typeLine{0%,4%{opacity:0;clip-path:inset(0 100% 0 0)}18%,66%{opacity:1;clip-path:inset(0 0 0 0)}78%,100%{opacity:0;clip-path:inset(0 0 0 100%)}}
        @keyframes roleType{0%,7%{opacity:0;clip-path:inset(0 100% 0 0)}10%,21%{opacity:1;clip-path:inset(0 0 0 0)}24%,100%{opacity:0;clip-path:inset(0 0 0 100%)}}
        @keyframes todayPulse{0%,100%{stroke:#A29C94;stroke-width:.7}50%{stroke:#FFD45C;stroke-width:2}}
        @keyframes calendarSweep{0%{transform:translateX(-100px);opacity:0}18%{opacity:.35}68%,100%{transform:translateX(850px);opacity:0}}
        @keyframes underlineGlow{0%,100%{opacity:.4;transform:scaleX(.6)}50%{opacity:1;transform:scaleX(1)}}
        .motion{transform-box:fill-box;transform-origin:center;}
        .tile{animation:tileBuild 14s cubic-bezier(.2,.7,.2,1) infinite;}
        .avatar-real{animation:photoReveal 14s ease-in-out infinite;}
        .scan{animation:scanSweep 14s linear infinite;}
        .ring-spin{transform-box:fill-box;transform-origin:center;animation:ringTurn 22s linear infinite;}
        .blink{animation:blink 1s steps(1,end) infinite;}
        .chat-message{animation:chatIn 22s ease-in-out infinite both;}
        .type-role{clip-path:inset(0 100% 0 0);animation:roleType 8s steps(24,end) infinite both;}
        .role-1{animation-delay:0s}.role-2{animation-delay:2s}.role-3{animation-delay:4s}.role-4{animation-delay:6s}
        .crane{animation:craneTravel 16s linear infinite;}
        .drop-cell{animation:dropCell 16s cubic-bezier(.2,.7,.2,1) infinite both;}
        .today{animation:todayPulse 2s ease-in-out infinite;}
        .calendar-shine{animation:calendarSweep 8s ease-in-out infinite;}
        .stat-bar{transform-box:fill-box;transform-origin:bottom;animation:barGrow 1.8s cubic-bezier(.2,.8,.2,1) both;}
        .pop-value{animation:popValue 1.6s ease-out both;}
        .rank-coin{transform-box:fill-box;transform-origin:center;animation:flip 6s ease-in-out infinite;}
        .flame{transform-box:fill-box;transform-origin:center;animation:flame 1.4s ease-in-out infinite;}
        .achievement{transform-box:fill-box;transform-origin:center;animation:badgeSpin 8s ease-in-out infinite both;}
        .underline{transform-box:fill-box;transform-origin:left;animation:underlineGlow 2.4s ease-in-out infinite;}
        .ribbon-rise{animation:ridgeRise 2s ease-out both;}
        .footer-line{clip-path:inset(0 100% 0 0);animation:typeLine 6s steps(56,end) .4s both;}
        .orbit-icons{transform-box:fill-box;transform-origin:center;animation:ringTurn 36s linear infinite;}
        .float{animation:gentleFloat 5s ease-in-out infinite;}
        .shine{animation:shine 5.8s ease-in-out infinite;}
        .trophy{animation:trophyTurn 7s ease-in-out infinite;transform-style:preserve-3d;}
        .cursor{animation:cursor 1s steps(1,end) infinite;}
        """
        if STATIC:
            motion = ".tile{opacity:0!important}.avatar-real{opacity:1!important}.scan{display:none!important}"
            reduce = ""
        else:
            reduce = "@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;scroll-behavior:auto!important}.smil{display:none!important}}"
        return f"""
        {FONT.css("".join(self.used_text))}
        <style>
          text{{font-family:'Bricolage Grotesque','DejaVu Sans',sans-serif;}}
          .mono{{font-family:'Fragment Mono','DejaVu Sans Mono',monospace;}}
          .muted{{fill:{MUTED}}}.strong{{fill:{TEXT};font-weight:800}}
          .kicker{{font-family:'Fragment Mono',monospace;font-size:12px;letter-spacing:1.2px;fill:{MUTED}}}
          .sample-stamp{{font-family:'Fragment Mono',monospace;font-size:10px;letter-spacing:1px;fill:{BUTTER}}}
          {motion}
          {reduce}
          {extra}
        </style>
        """

    def svg(self, defs: str = "", extra_css: str = "", *, accessible_label: str | None = None) -> str:
        if self.sample:
            self.used_text.append("SAMPLE DATA")
        bg = f'<rect x="1" y="1" width="{self.width-2}" height="{self.height-2}" rx="18" fill="{BG}" stroke="{BORDER}" stroke-width="2"/>'
        sample = ""
        if self.sample:
            sample = (f'<g opacity=".9"><rect x="{self.width-138}" y="18" width="116" height="23" rx="11" '
                      f'fill="#26231E" stroke="#7C603E"/><text x="{self.width-80}" y="33" text-anchor="middle" '
                      f'class="sample-stamp">SAMPLE DATA</text></g>')
        title = esc(accessible_label or self.title)
        content = "\n".join(self.body)
        # Some small labels are authored as literal SVG for compactness. Include
        # those glyphs too, so each embedded WOFF subset is complete for its card.
        for raw_text in re.findall(r'<text\b[^>]*>(.*?)</text>', content, flags=re.S):
            visible = re.sub(r'<[^>]+>', '', raw_text)
            self.used_text.append(html.unescape(visible))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                f'width="{self.width}" height="{self.height}" viewBox="0 0 {self.width} {self.height}" '
                f'role="img" aria-label="{title}">'
                f'<defs>{defs}</defs>{self.base_css(extra_css)}{bg}{sample}{content}</svg>')


def svg_header(c: Card, title: str, subtitle: str = "") -> None:
    c.add(c.t(title.upper(), 44, 48, 13, color=TANGERINE, weight=700, family="mono", letter=1.5))
    if subtitle:
        c.add(c.t(subtitle, 44, 72, 13, color=MUTED, family="mono"))


def logo_ball(c: Card, x: float, y: float, slug: str, size: float = 42, *, label: bool = False) -> str:
    grad = f"ball-{slug.replace('.', '-')}-{int(x)}-{int(y)}"
    defs = (f'<radialGradient id="{grad}" cx="30%" cy="22%" r="82%">'
            '<stop offset="0" stop-color="#FFFFFF"/><stop offset=".43" stop-color="#E9E2D7"/>'
            '<stop offset=".78" stop-color="#C9C0B2"/><stop offset="1" stop-color="#837A70"/></radialGradient>')
    c.body.append(f'<defs>{defs}</defs>')
    c.add(f'<circle cx="{x}" cy="{y}" r="{size/2:.1f}" fill="url(#{grad})" stroke="#FFF8EC" stroke-opacity=".55" stroke-width="1.1" filter="url(#softShadow)"/>')
    c.add(f'<ellipse cx="{x-size*.12:.1f}" cy="{y-size*.22:.1f}" rx="{size*.19:.1f}" ry="{size*.08:.1f}" fill="#FFFFFF" opacity=".78"/>')
    c.add(icon_svg(slug, x-size*.23, y-size*.23, size*.46))
    if label:
        name = next((name for name, code in TECHS if code == slug), slug)
        c.add(c.t(name, x, y + size*.77, 10, color=MUTED, anchor="middle", family="mono"))
    return ""


def text_lines(c: Card, value: str, x: float, y: float, width: float, size: int = 14,
               color: str = TEXT, weight: int = 500, family: str = "display", max_lines: int = 2) -> list[str]:
    words = value.split()
    lines: list[str] = []
    line = ""
    for word in words:
        test = (line + " " + word).strip()
        if c.measure(test, size, family=family, weight=weight) <= width or not line:
            line = test
        else:
            lines.append(line)
            line = word
            if len(lines) >= max_lines:
                break
    if line and len(lines) < max_lines:
        lines.append(line)
    if len(lines) == max_lines and words:
        joined = " ".join(lines)
        if len(joined) < len(value):
            last = lines[-1]
            while last and c.measure(last + "…", size, family=family, weight=weight) > width:
                last = last[:-1]
            lines[-1] = last.rstrip() + "…"
    return lines


def write_svg(name: str, svg: str) -> None:
    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    (CARDS_DIR / name).write_text(svg, encoding="utf-8")



def defs_common() -> str:
    return r"""
    <filter id="softShadow" x="-30%" y="-30%" width="160%" height="170%">
      <feGaussianBlur in="SourceAlpha" stdDeviation="4" result="blur"/>
      <feOffset dy="4" result="offset"/><feComponentTransfer><feFuncA type="linear" slope=".32"/></feComponentTransfer>
      <feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <linearGradient id="warmRing" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#FF8A3D"/><stop offset=".48" stop-color="#FFD45C"/><stop offset="1" stop-color="#8FD694"/>
    </linearGradient>
    <linearGradient id="ribbonFace" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#A95830"/><stop offset=".5" stop-color="#FF8A3D"/><stop offset="1" stop-color="#FFD45C"/>
    </linearGradient>
    <linearGradient id="pedestal" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#484A4B"/><stop offset="1" stop-color="#25272A"/>
    </linearGradient>
    <linearGradient id="metalGold" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#FFF0A3"/><stop offset=".25" stop-color="#D5A83A"/><stop offset=".55" stop-color="#8B6425"/><stop offset=".8" stop-color="#F4D879"/><stop offset="1" stop-color="#7C5A25"/>
    </linearGradient>
    <linearGradient id="metalSilver" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#FFFFFF"/><stop offset=".35" stop-color="#9BA1A4"/><stop offset=".62" stop-color="#5D6367"/><stop offset="1" stop-color="#D9D5CC"/>
    </linearGradient>
    <linearGradient id="metalBronze" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#F6C29C"/><stop offset=".4" stop-color="#A76642"/><stop offset="1" stop-color="#573727"/>
    </linearGradient>
    <radialGradient id="spotlight"><stop offset="0" stop-color="#FFF0C6" stop-opacity=".38"/><stop offset="1" stop-color="#FFF0C6" stop-opacity="0"/></radialGradient>
    <clipPath id="avatarClip"><circle cx="205" cy="208" r="93"/></clipPath>
    <mask id="gridMask"><rect width="100%" height="100%" fill="white"/></mask>
    <clipPath id="gridClip"><rect x="284" y="147" width="689" height="91"/></clipPath>
    <linearGradient id="calendarGlow" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#FFFFFF" stop-opacity="0"/><stop offset=".5" stop-color="#FFFFFF" stop-opacity=".7"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></linearGradient>
    """


def small_icon(slug: str, x: float, y: float, size: float = 18, color: str = MUTED) -> str:
    return icon_svg(slug, x, y, size, color)


def rounded_label(c: Card, x: float, y: float, label: str, fill: str, color: str, width: float | None = None) -> None:
    width = width or c.measure(label, 10, family="mono", weight=400) + 18
    c.add(f'<rect x="{x}" y="{y-14}" width="{width}" height="22" rx="11" fill="{fill}" stroke="{color}" stroke-opacity=".36"/>')
    c.add(c.t(label, x + width/2, y + 1, 10, color=color, family="mono", anchor="middle"))


def render_header(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(1280, 438, "Identity · whoami", sample=data["sample"])
    c.add(c.t("~/github $ whoami", 54, 46, 13, color=SAGE, family="mono"))
    name_size = min(70, max(46, 780 * 70 / max(1, c.measure(config["name"], 70, weight=800))))
    c.add(c.t(config["name"], 430, 142, name_size, color=TEXT, weight=800))
    c.add(c.t("FULL-STACK ENGINEERING  /  WEB + MOBILE", 434, 177, 12, color=MUTED, family="mono", letter=1.0))

    roles = config.get("roles") or [config.get("role", "Developer")]
    if STATIC:
        c.add(c.t(roles[0], 434, 218, 22, color=TANGERINE, weight=700))
    else:
        for i, role in enumerate(roles[:4]):
            c.add(c.t(role, 434, 218, 22, color=TANGERINE, weight=700, cls=f"type-role role-{i+1}",
                      opacity=0 if i else 1))
    c.add(c.t("▊", 434 + c.measure(roles[0], 22, weight=700) + 5, 218, 20, color=TANGERINE, cls="cursor"))

    # The 52 radial bars form a compact weekly rhythm halo.
    all_days = sorted(data.get("days", []), key=lambda d: d.get("date") or "")
    weekly = [sum(int(d.get("count", 0)) for d in all_days[max(0, len(all_days)-364+i*7):max(0, len(all_days)-364+(i+1)*7)]) for i in range(52)]
    for i in range(52):
        angle = (i / 52) * math.tau - math.pi/2
        count = weekly[i] if i < len(weekly) else 0
        level = 0 if count == 0 else 1 if count <= 2 else 2 if count <= 5 else 3 if count <= 9 else 4
        inner, outer = 137, 151 + min(count, 8) * .4
        x1, y1 = 205 + math.cos(angle)*inner, 208 + math.sin(angle)*inner
        x2, y2 = 205 + math.cos(angle)*outer, 208 + math.sin(angle)*outer
        c.add(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{HEAT[level]}" stroke-width="4" stroke-linecap="round"/>')

    # Warm segmented ring and a slow sweep, kept behind the portrait.
    c.add('<circle cx="205" cy="208" r="119" fill="none" stroke="#2A2C2F" stroke-width="9"/>')
    c.add('<circle cx="205" cy="208" r="119" fill="none" stroke="url(#warmRing)" stroke-width="5" stroke-linecap="round" stroke-dasharray="170 38 125 55 210 150" class="ring-spin"/>')
    c.add('<circle cx="205" cy="208" r="103" fill="#17191C" stroke="#47413A" stroke-width="1.4"/>')

    avatar_png = base64.b64encode(data.get("avatar_png", b"")).decode("ascii")
    avatar_data = f"data:image/png;base64,{avatar_png}"
    c.add(f'<image x="112" y="115" width="186" height="186" href="{avatar_data}" xlink:href="{avatar_data}" clip-path="url(#avatarClip)" class="avatar-real"/>')
    # 21 × 21 image-sampled tiles: they assemble, resolve into the portrait,
    # fade, and disperse back to their own deterministic offsets.
    try:
        image = Image.open(__import__("io").BytesIO(data["avatar_png"])).convert("RGB").resize((21, 21))
        pixels = image.load()
    except Exception:
        image = Image.new("RGB", (21, 21), (65, 68, 70)); pixels = image.load()
    rng = random.Random(189696259)
    tile = 186 / 21
    for row in range(21):
        for col in range(21):
            red, green, blue = pixels[col, row]
            fill = f"#{red:02X}{green:02X}{blue:02X}"
            x, y = 112 + col*tile, 115 + row*tile
            dx, dy, rot = rng.randint(-230, 230), rng.randint(-210, 210), rng.randint(-130, 130)
            delay = (row*21 + col) * .0023
            c.add(f'<rect class="tile" x="{x:.2f}" y="{y:.2f}" width="{tile+0.35:.2f}" height="{tile+0.35:.2f}" fill="{fill}" style="--dx:{dx}px;--dy:{dy}px;--r:{rot}deg;animation-delay:{delay:.3f}s"/>')
    c.add('<circle cx="205" cy="208" r="93" fill="none" stroke="#F3EEE6" stroke-opacity=".35" stroke-width="1.2"/>')
    c.add('<rect x="104" y="110" width="202" height="196" fill="url(#warmRing)" opacity=".16" clip-path="url(#avatarClip)" class="scan"/>')

    # Dashed orbit with 8 independently positioned technology marks.
    c.add('<circle cx="205" cy="208" r="166" fill="none" stroke="#77716A" stroke-opacity=".55" stroke-width="1" stroke-dasharray="3 7"/>')
    c.add('<g class="orbit-icons">')
    orbit = ["react", "nodedotjs", "php", "mongodb", "mysql", "javascript", "expo", "git"]
    for i, slug in enumerate(orbit):
        angle = math.tau*i/len(orbit) - math.pi/2
        ox, oy = 205 + math.cos(angle)*166, 208 + math.sin(angle)*166
        c.add(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="13.5" fill="#222529" stroke="#5B554D"/>')
        c.add(icon_svg(slug, ox-7, oy-7, 14, LOGO_COLORS.get(slug, TEXT)))
    c.add('</g>')
    c.add('<circle cx="285" cy="288" r="9" fill="#17191B" stroke="#8FD694" stroke-width="2"/>')
    c.add('<circle cx="285" cy="288" r="3.5" fill="#8FD694"/>')
    c.add(c.t("BUILDING", 299, 292, 9, color=SAGE, family="mono"))

    # Profile facts use verified public profile details / the maintained config.
    college_line = config.get("college", "College not set")
    college_years = str(config.get("college_years") or "").strip()
    if college_years:
        college_line = f"{college_line}  ·  {college_years}"
    facts = [
        (data.get("location") or config.get("location", "Location not set"), "pin"),
        (college_line, "college"),
        ("Learning: " + ", ".join(config.get("learning", [])), "learning"),
    ]
    for i, (value, kind) in enumerate(facts):
        y = 258 + i*31
        tint = [TANGERINE, SAGE, BUTTER][i]
        if kind == "pin":
            c.add(f'<path d="M445 {y-18} C435 {y-18} 433 {y-8} 445 {y+1} C457 {y-8} 455 {y-18} 445 {y-18}Z" fill="none" stroke="{tint}" stroke-width="1.8"/><circle cx="445" cy="{y-12}" r="2.4" fill="{tint}"/>')
        elif kind == "college":
            c.add(f'<path d="M434 {y-16} l11 -5 11 5 -11 5Z M437 {y-13} v10 q8 5 16 0 v-10 M455 {y-15} v9" fill="none" stroke="{tint}" stroke-width="1.6" stroke-linejoin="round"/>')
        else:
            c.add(f'<path d="M445 {y-21} l3.2 7.8 7.8 3.2 -7.8 3.2 -3.2 7.8 -3.2 -7.8 -7.8 -3.2 7.8 -3.2Z" fill="none" stroke="{tint}" stroke-width="1.4"/>')
        c.add(c.t(safe_text(value, 104), 465, y, 13, color=TEXT if i < 2 else MUTED))

    stats = [
        ("FOLLOWERS", fmt_num(data.get("followers"))),
        ("STARS", fmt_num(data.get("stars"))),
        ("REPOSITORIES", fmt_num(data.get("repos"))),
        ("YEAR CONTRIBUTIONS", fmt_num(data.get("contributions"))),
    ]
    for i, (label, value) in enumerate(stats):
        x = 434 + i*195
        c.add(f'<rect x="{x}" y="354" width="178" height="56" rx="9" fill="#17191B" stroke="#33363A"/>')
        c.add(c.t(label, x+14, 376, 9, color=MUTED, family="mono"))
        c.add(c.t(value, x+14, 399, 18, color=[TANGERINE, BUTTER, SAGE, BLUSH][i], weight=700))
    return c.svg(defs_common(), accessible_label="Heramba Vignesh Kumar · GitHub profile header")


def render_about(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(1280, 392, "About · conversation", sample=data["sample"])
    svg_header(c, "A little about me", "A short conversation, minus the pitch deck")
    c.add('<circle cx="84" cy="111" r="19" fill="#2C302D" stroke="#8FD694" stroke-width="1.5"/>')
    c.add(c.t("HV", 84, 116, 11, color=TEXT, weight=800, anchor="middle"))
    c.add('<circle cx="100" cy="125" r="4.5" fill="#8FD694" stroke="#0F1012" stroke-width="2"/>')
    c.add(c.t("online · usually replies in a commit", 116, 115, 13, color=MUTED, family="mono"))
    messages = [
        ("left", "What do you work on?", 0),
        ("right", "Web and mobile products with useful interfaces and dependable backends.", 1),
        ("left", "Your everyday stack?", 2),
        ("right", "React, Node.js, Express, PHP, MongoDB and MySQL.", 3),
        ("left", "Do you build for mobile too?", 4),
        ("right", "Yes — React Native and Expo, connected to REST APIs.", 5),
        ("left", "What are you learning now?", 6),
        ("right", "Cloud deployment, DevOps and better mobile architecture.", 7),
    ]
    for side, message, i in messages:
        right = side == "right"
        x = 430 if right else 76
        max_width = 720
        lines = text_lines(c, message, x+20, 157, max_width-40, 14, color=BG if right else TEXT, weight=500, max_lines=2)
        width = min(max_width, max(250, max(c.measure(line, 14, weight=500) for line in lines)+40))
        x = 1200-width if right else 76
        y = 144 + i*27
        if not STATIC:
            typing_x = x + (width-39 if right else 17)
            c.add(f'<g opacity="0" style="animation:typing 22s ease-in-out infinite;animation-delay:{i*2.5:.1f}s"><rect x="{typing_x}" y="{y}" width="38" height="22" rx="11" fill="#34373B"/>')
            for dot in range(3):
                c.add(f'<circle cx="{typing_x+11+dot*8}" cy="{y+11}" r="2" fill="#A29C94" style="animation:dotBounce .9s {dot*.12:.2f}s infinite"/>')
            c.add('</g>')
        fill = TANGERINE if right else "#292C30"
        if STATIC:
            c.add(f'<g><rect x="{x}" y="{y}" width="{width}" height="23" rx="11" fill="{fill}" stroke="{BORDER if right else "#3A3D40"}"/>')
        else:
            c.add(f'<g class="chat-message" style="animation-delay:{i*2.5:.1f}s"><rect x="{x}" y="{y}" width="{width}" height="23" rx="11" fill="{fill}" stroke="{BORDER if right else "#3A3D40"}"/>')
        c.add(c.t(lines[0], x+18, y+16, 12, color=BG if right else TEXT, weight=500))
        c.add('</g>')
    c.add(c.t("ASK GOOD QUESTIONS. SHIP SMALL. KEEP THE SYSTEM BORING.", 640, 377, 10, color=MUTED, family="mono", anchor="middle", letter=1.2))
    return c.svg(defs_common(), accessible_label="About Heramba as a chat conversation")


def render_stack(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(1280, 500, "Technology · orbit", sample=data["sample"])
    svg_header(c, "Tools I reach for", "36 technologies · three orbit paths · no dependency confetti")
    ring_specs = [(485, 145, 12, TANGERINE, 0), (350, 106, 12, SAGE, 1), (208, 66, 12, BUTTER, 2)]
    cx, cy = 640, 286
    tools = TECHS[:36]
    # Back halves render first so near-side balls layer over the orbit rails.
    for ring_index, (rx, ry, count, tint, direction) in enumerate(ring_specs):
        ring_seconds = 30 + ring_index*7
        rail = (f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="none" stroke="{tint}" '
                f'stroke-opacity=".4" stroke-width="1.3" stroke-dasharray="5 8" transform="rotate(-11 {cx} {cy})">')
        if not STATIC:
            finish_angle = 349 if ring_index % 2 == 0 else -371
            rail += (f'<animateTransform class="smil" attributeName="transform" type="rotate" '
                     f'values="-11 {cx} {cy};{finish_angle} {cx} {cy}" dur="{ring_seconds}s" repeatCount="indefinite"/>')
        c.add(rail + '</ellipse>')
        ring_label_y = [116, 138, 160][ring_index]
        c.add(c.t(["OUTER RING / INTERFACE", "MIDDLE RING / APPLICATION", "INNER RING / DELIVERY"][ring_index], 52, ring_label_y, 10, color=tint, family="mono"))
        start = ring_index*12
        batch = tools[start:start+count]
        for half in ("back", "front"):
            for j, (label, slug) in enumerate(batch):
                angle = math.tau*j/count + (math.pi/count if ring_index % 2 else 0)
                front = math.sin(angle) >= 0
                if (half == "front") != front:
                    continue
                x = cx + math.cos(angle)*rx
                y = cy + math.sin(angle)*ry
                size = 45 if ring_index == 0 else 41 if ring_index == 1 else 36
                if not front:
                    size *= .78
                group_transform = f'translate({x:.2f} {y:.2f})'
                direction_end = -360 if ring_index % 2 else 360
                # Stagger the depth pulse so a logo reaches its largest, brightest
                # state as its orbit carries it through the front of the ellipse.
                front_angle = ((math.pi/2 - angle) if ring_index % 2 == 0 else (angle - math.pi/2)) % math.tau
                front_time = front_angle / math.tau * ring_seconds
                pulse_begin = front_time - ring_seconds/2
                c.add(f'<g class="ring-orbit" transform="rotate(0 {cx} {cy})"><g transform="{group_transform}" opacity="{0.55 if not front else 1}"><g class="ring-item"><g class="ring-scale">')
                logo_ball(c, 0, 0, slug, size, label=False)
                if not STATIC:
                    c.add(f'<animateTransform class="smil" attributeName="transform" type="scale" values=".80;.1.08;.80" dur="{ring_seconds}s" begin="{pulse_begin:.3f}s" repeatCount="indefinite"/>')
                    c.add(f'<animate class="smil" attributeName="opacity" values=".76;1;.76" dur="{ring_seconds}s" begin="{pulse_begin:.3f}s" repeatCount="indefinite"/>')
                c.add('</g>')
                if not STATIC:
                    c.add(f'<animateTransform class="smil" attributeName="transform" type="translate" values="0 3;0 -3;0 3" dur="{4+ring_index}s" repeatCount="indefinite" additive="sum"/>')
                    c.add(f'<animate attributeName="opacity" values=".68;1;.68" dur="{4+ring_index}s" repeatCount="indefinite" class="smil"/>')
                c.add('</g></g>')
                if not STATIC:
                    c.add(f'<animateTransform class="smil" attributeName="transform" type="rotate" values="0 {cx} {cy};{direction_end} {cx} {cy}" dur="{ring_seconds}s" repeatCount="indefinite"/>')
                c.add('</g>')
                c.add(f'<title>{esc(label)}</title>')
    c.add(c.t("A practical mix across UI, backend, data, tooling and delivery", 640, 472, 12, color=MUTED, anchor="middle"))
    return c.svg(defs_common(), accessible_label="Technology stack arranged on three orbit rings")


def render_stats(config: dict[str, Any], data: dict[str, Any], rank: str) -> str:
    c = Card(630, 294, "GitHub statistics", sample=data["sample"])
    svg_header(c, "GitHub stats", "A few useful signals")
    metrics = [
        ("Commits", int(data.get("commits", 0)), TANGERINE),
        ("Pull requests", int(data.get("prs", 0)), BUTTER),
        ("Issues", int(data.get("issues", 0)), SAGE),
        ("Stars", int(data.get("stars", 0)), BLUSH),
        ("Repositories", int(data.get("repos", 0)), TANGERINE),
        ("Contributed", int(data.get("contributed_to", 0)), SAGE),
    ]
    chart_x, floor_y = 48, 238
    bar_w, gap = 36, 25
    max_value = max([v for _, v, _ in metrics] + [1])
    for i, (label, value, color) in enumerate(metrics):
        x = chart_x + i*(bar_w+gap)
        h = 18 + (math.log1p(value)/math.log1p(max_value))*105
        top = floor_y-h
        c.add(f'<path d="M{x} {floor_y} l12 7 h{bar_w} l-12 -7Z" fill="#24272B"/>')
        c.add(f'<path d="M{x+bar_w} {top} l12 7 v{h} l-12 -7Z" fill="#6B4937" opacity=".9"/>')
        c.add(f'<rect x="{x}" y="{top}" width="{bar_w}" height="{h}" rx="2" fill="{color}" class="stat-bar"/>')
        c.add(f'<path d="M{x} {top} l12 -7 h{bar_w} l-12 7Z" fill="#FFE3A0" opacity=".66"/>')
        c.add(c.t(fmt_num(value), x+bar_w/2, top-10, 11, color=TEXT, weight=700, anchor="middle", family="mono", cls="pop-value"))
        c.add(c.t(label, x+bar_w/2, 263, 8.5, color=MUTED, anchor="middle", family="mono"))

    # Rank coin; thresholds are explicit and deliberately conservative.
    total = int(data.get("commits", 0)) + int(data.get("prs", 0))*4 + int(data.get("issues", 0))*2 + int(data.get("stars", 0))*8
    thresholds = [(1800,"S"),(1200,"A+"),(750,"A"),(400,"A-"),(180,"B+"),(0,"B")]
    computed = next(label for threshold, label in thresholds if total >= threshold)
    c.add('<g transform="translate(525 146)"><g class="rank-coin">')
    c.add('<ellipse cx="0" cy="0" rx="45" ry="45" fill="url(#metalGold)" stroke="#FFEAA3" stroke-width="2"/>')
    c.add('<ellipse cx="0" cy="0" rx="37" ry="37" fill="none" stroke="#775923" stroke-width="1.8"/>')
    c.add(c.t("RANK", 0, -8, 9, color="#42331C", family="mono", anchor="middle"))
    c.add(c.t(computed, 0, 19, 29, color="#2D2418", weight=800, anchor="middle"))
    if not STATIC:
        c.add('<animateTransform class="smil" attributeName="transform" type="rotate" values="0 0 0;180 0 0;360 0 0" dur="6s" repeatCount="indefinite" additive="sum"/>')
    c.add('</g></g>')
    c.add(c.t("activity index", 525, 205, 9, color=MUTED, family="mono", anchor="middle"))
    return c.svg(defs_common(), accessible_label="GitHub statistics and activity rank")


def arc_path(cx: float, cy: float, radius: float, start: float, end: float) -> str:
    x1, y1 = cx + radius*math.cos(start), cy + radius*math.sin(start)
    x2, y2 = cx + radius*math.cos(end), cy + radius*math.sin(end)
    large = 1 if end-start > math.pi else 0
    return f"M{x1:.2f} {y1:.2f} A{radius} {radius} 0 {large} 1 {x2:.2f} {y2:.2f}"


def render_languages(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(630, 294, "Most used languages", sample=data["sample"])
    svg_header(c, "Most used languages", "Measured from repository language bytes")
    langs = sorted(data.get("languages", {}).items(), key=lambda p:p[1], reverse=True)[:6]
    total = sum(max(0, int(v)) for _, v in langs)
    if not langs or total == 0:
        langs = [("Not available", 1)]; total = 1
    palette = [TANGERINE, BUTTER, SAGE, BLUSH, "#C4B8A6", "#8A928B"]
    cx, cy, r_outer, r_inner = 178, 170, 86, 54
    angle = -math.pi/2
    # Compress the top surface vertically and offset it down to read as a tilted
    # 3D donut. The dark wall below each segment supplies the extrusion.
    c.add(f'<ellipse cx="{cx}" cy="{cy+30}" rx="{r_outer-1}" ry="{r_outer*.50:.1f}" fill="#101214" stroke="#25292C" stroke-width="2"/>')
    c.add('<g transform="translate(0 48) scale(1 .72)">')
    for i, (name, value) in enumerate(langs):
        share = max(0, int(value))/total
        end = angle + max(.025, share*math.tau)
        c.add('<g class="language-slice">')
        if not STATIC:
            c.add(f'<animateTransform class="smil" attributeName="transform" type="translate" values="0 -18;0 2;0 0" dur="1.05s" begin="{i*.13:.2f}s" fill="freeze"/>')
            if i == 0:
                c.add('<animateTransform class="smil" attributeName="transform" type="translate" values="0 0;0 -6;0 0" dur="4s" begin="1.8s" repeatCount="indefinite" additive="sum"/>')
            c.add(f'<path d="{arc_path(cx,cy,r_outer,angle,end)}" fill="none" stroke="{palette[i%len(palette)]}" stroke-width="32" stroke-linecap="butt" stroke-dasharray="0 540" stroke-dashoffset="0"><animate class="smil" attributeName="stroke-dasharray" values="0 540;{share*math.tau*r_outer:.1f} 540" dur="1.3s" begin="{i*.13:.2f}s" fill="freeze"/></path>')
        else:
            c.add(f'<path d="{arc_path(cx,cy,r_outer,angle,end)}" fill="none" stroke="{palette[i%len(palette)]}" stroke-width="32"/>')
        # Front-wall extrusion gives the donut a modest physical edge.
        c.add(f'<path d="{arc_path(cx,cy,r_outer+8,angle,end)}" fill="none" stroke="#151719" stroke-width="6" opacity=".82" transform="translate(0 11)"/>')
        c.add('</g>')
        angle = end + .018
    c.add(f'<ellipse cx="{cx}" cy="{cy}" rx="{r_inner}" ry="{r_inner}" fill="{BG}" stroke="#33373A" stroke-width="1"/>')
    c.add('</g>')
    c.add(c.t("BYTE SHARE", cx, cy-4, 9, color=MUTED, family="mono", anchor="middle"))
    c.add(c.t(f"{len(langs)} langs", cx, cy+17, 17, color=TEXT, weight=700, anchor="middle"))
    for i, (name, value) in enumerate(langs):
        y = 111 + i*28
        color = palette[i%len(palette)]
        c.add(f'<circle cx="335" cy="{y-4}" r="4.5" fill="{color}"/>')
        c.add(c.t(name, 350, y, 12, color=TEXT))
        c.add(c.t(f"{(int(value)/total*100):.1f}%", 571, y, 12, color=color, anchor="end", family="mono"))
        c.add(f'<rect x="350" y="{y+7}" width="220" height="3" rx="1.5" fill="#2C2F32"/>')
        c.add(f'<rect x="350" y="{y+7}" width="{220*int(value)/total:.1f}" height="3" rx="1.5" fill="{color}"/>')
    return c.svg(defs_common(), accessible_label="Most used programming languages by repository bytes")


def render_streak(config: dict[str, Any], data: dict[str, Any], streak: dict[str, Any]) -> str:
    c = Card(1280, 236, "Contribution streak", sample=data["sample"])
    svg_header(c, "Consistency over time", "A contribution is a commit, pull request, issue or review")
    groups = [
        ("TOTAL CONTRIBUTIONS", data.get("contributions", 0), "Last 12 months", TANGERINE),
        ("CURRENT STREAK", streak.get("current", 0), f'{streak.get("current_start") or "—"} → {streak.get("current_end") or "—"}', SAGE),
        ("LONGEST STREAK", streak.get("longest", 0), f'{streak.get("longest_start") or "—"} → {streak.get("longest_end") or "—"}', BUTTER),
    ]
    for i, (label, value, date_range, color) in enumerate(groups):
        x = 68 + i*400
        c.add(f'<rect x="{x}" y="102" width="352" height="108" rx="13" fill="#17191B" stroke="#34373A"/>')
        c.add(c.t(label, x+22, 130, 10, color=MUTED, family="mono", letter=1))
        c.add(c.t(fmt_num(value), x+22, 178, 37, color=color, weight=800))
        c.add(c.t(date_range, x+22, 197, 10, color=MUTED, family="mono"))
        if i == 1:
            cx, cy = x+303, 156
            c.add(f'<circle cx="{cx}" cy="{cy}" r="25" fill="none" stroke="#323639" stroke-width="5"/>')
            progress = min(1, int(value)/30)
            c.add(f'<circle cx="{cx}" cy="{cy}" r="25" fill="none" stroke="{color}" stroke-width="5" stroke-linecap="round" stroke-dasharray="{progress*157:.1f} 157" transform="rotate(-90 {cx} {cy})"/>')
            c.add(f'<path d="M{cx} {cy+12} C{cx-17} {cy+1} {cx-4} {cy-14} {cx+1} {cy-21} C{cx+2} {cy-9} {cx+17} {cy-9} {cx+12} {cy+5} C{cx+9} {cy+17} {cx-4} {cy+19} {cx} {cy+12}Z" fill="{TANGERINE}" class="flame"/>')
    return c.svg(defs_common(), accessible_label="Contribution totals and streak dates")


def render_tetris(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(1280, 354, "Contribution tetris", sample=data["sample"])
    svg_header(c, "Contribution Tetris", "53 weeks · every square has a date")
    ordered = sorted(data.get("days", []), key=lambda d:d.get("date") or "")
    if not ordered:
        ordered = sample_days(dt.datetime.now(dt.timezone.utc).date())
    day_map = {d["date"]: int(d.get("count", 0)) for d in ordered if d.get("date")}
    first = dt.date.fromisoformat(ordered[0]["date"])
    monday = first - dt.timedelta(days=first.weekday())
    grid_x, grid_y, cell, step = 284, 147, 10, 13
    c.add('<path d="M270 111 H1000" stroke="#686056" stroke-width="2" stroke-linecap="round"/>')
    c.add('<rect x="286" y="104" width="28" height="13" rx="3" fill="#D9A543"/><circle cx="300" cy="110" r="4" fill="#FFF1C2"/>')
    c.add('<path d="M299 117 V132" stroke="#D9A543" stroke-width="2"/>')
    c.add('<path d="M292 132 h16 l-2 7 h-12z" fill="#C48A31" stroke="#FFD45C"/>')
    c.add('<rect x="274" y="101" width="724" height="22" rx="6" fill="none" stroke="#5C5446" stroke-opacity=".45"/>')
    if not STATIC:
        c.add('<g transform="translate(274 0)"><g class="crane"><rect x="0" y="101" width="28" height="16" rx="4" fill="#D5A33C" stroke="#FFE5A0"/><circle cx="7" cy="100" r="4" fill="#242629"/><circle cx="21" cy="100" r="4" fill="#242629"/><path d="M14 117 V133" stroke="#D5A33C" stroke-width="2"/><path d="M9 133 h10 l-1 6 h-8z" fill="#C78A2D"/></g></g>')
    else:
        c.add('<g transform="translate(964 0)"><rect x="0" y="101" width="28" height="16" rx="4" fill="#D5A33C" stroke="#FFE5A0"/><path d="M14 117 V133" stroke="#D5A33C" stroke-width="2"/><path d="M9 133 h10 l-1 6 h-8z" fill="#C78A2D"/></g>')

    # Real calendar geometry: align to Monday and retain all returned daily values.
    weekday_labels = [("Mon",0),("Wed",2),("Fri",4)]
    for label, row in weekday_labels:
        c.add(c.t(label, 245, grid_y+row*step+9, 9, color=MUTED, anchor="end", family="mono"))
    month_seen: set[tuple[int,int]] = set()
    for col in range(53):
        date_at = monday + dt.timedelta(days=col*7)
        month_key = (date_at.year, date_at.month)
        if month_key not in month_seen:
            month_seen.add(month_key)
            c.add(c.t(date_at.strftime("%b").upper(), grid_x+col*step, 137, 8, color=MUTED, family="mono"))
        for row in range(7):
            date = monday + dt.timedelta(days=col*7+row)
            count = day_map.get(date.isoformat(), 0)
            level = 0 if count == 0 else 1 if count <= 2 else 2 if count <= 5 else 3 if count <= 9 else 4
            fill = HEAT[level]
            opacity = 0.35 if date < first or date.isoformat() not in day_map else 1
            delay = col*.18 + row*.006
            extra_class = "today" if date == dt.datetime.now(dt.timezone.utc).date() else ""
            tooltip = f'{date.isoformat()} · {count} contributions'
            c.add(f'<rect x="{grid_x+col*step}" y="{grid_y+row*step}" width="{cell}" height="{cell}" rx="2.3" fill="{fill}" stroke="#3A3D3F" stroke-opacity=".7" opacity="{opacity}" class="drop-cell {extra_class}" style="animation-delay:{delay:.3f}s"><title>{esc(tooltip)}</title></rect>')
    c.add(f'<rect x="{grid_x}" y="{grid_y}" width="{53*step}" height="{7*step}" fill="url(#calendarGlow)" opacity=".45" clip-path="url(#gridClip)" class="calendar-shine"/>')
    # Busiest day tooltip tag.
    busiest = max(ordered, key=lambda d:int(d.get("count",0)))
    c.add(f'<rect x="1012" y="155" width="208" height="43" rx="9" fill="#24272A" stroke="#514A3E"/>')
    c.add(c.t("MOST ACTIVE DAY", 1026, 172, 9, color=BUTTER, family="mono"))
    c.add(c.t(f'{busiest.get("date", "—")}  ·  {int(busiest.get("count",0))} edits', 1026, 189, 11, color=TEXT))
    c.add(c.t("LESS", 1020, 266, 9, color=MUTED, family="mono"))
    for i, color in enumerate(HEAT):
        c.add(f'<rect x="{1057+i*15}" y="254" width="13" height="13" rx="2.5" fill="{color}" stroke="#3A3D3F"/>')
    c.add(c.t("MORE", 1145, 266, 9, color=MUTED, family="mono"))
    c.add(c.t("The crane moves across the year; cells reset and rebuild on the next pass.", 640, 321, 10, color=MUTED, family="mono", anchor="middle"))
    return c.svg(defs_common(), accessible_label="GitHub contribution calendar, 53 weeks by 7 days")


def render_activity(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(1280, 330, "Contribution activity", sample=data["sample"])
    svg_header(c, "Contribution activity", "Last 60 days · daily totals on an extruded ribbon")
    days = data.get("days", [])[-60:]
    if not days:
        days = sample_days(dt.datetime.now(dt.timezone.utc).date())[-60:]
    counts = [int(d.get("count",0)) for d in days]
    max_count = max(counts+[1])
    x0, y_floor, dx = 112, 256, 17.7
    points = []
    for i, count in enumerate(counts):
        height = 18 + math.log1p(count)/math.log1p(max_count)*92
        points.append((x0+i*dx, y_floor-height))
    ridge = "M" + " L".join(f"{x:.1f} {y:.1f}" for x,y in points)
    front = f"{ridge} L{points[-1][0]:.1f} {y_floor+20} L{points[0][0]:.1f} {y_floor+20}Z"
    c.add('<path d="M84 277 H1190 M84 237 H1190 M84 197 H1190 M84 157 H1190" stroke="#303337" stroke-width="1" stroke-dasharray="3 7"/>')
    c.add(f'<path d="{front}" fill="url(#ribbonFace)" opacity=".85" class="ribbon-rise"/>')
    # Isometric roof quads, colored by local contribution volume.
    for i in range(len(points)-1):
        x1,y1=points[i]; x2,y2=points[i+1]
        h = counts[i]
        color = BUTTER if h >= max_count*.72 else TANGERINE if h >= max_count*.35 else "#C46A39"
        c.add(f'<path d="M{x1:.1f} {y1:.1f} L{x2:.1f} {y2:.1f} L{x2+8:.1f} {y2-6:.1f} L{x1+8:.1f} {y1-6:.1f}Z" fill="{color}" stroke="#201D1A" stroke-width=".7"/>')
    c.add(f'<path d="{ridge}" fill="none" stroke="#FFE2A0" stroke-width="2.2" stroke-linejoin="round"/>')
    peak_index = max(range(len(counts)), key=lambda i:counts[i])
    px, py = points[peak_index]
    c.add(f'<path d="M{px:.1f} {py-8:.1f} V{py-36:.1f}" stroke="{BUTTER}" stroke-width="1.2" stroke-dasharray="3 3"/>')
    c.add(f'<rect x="{max(75,min(1090,px-48)):.1f}" y="{max(92,py-61):.1f}" width="96" height="24" rx="12" fill="#3B3022" stroke="{BUTTER}"/>')
    c.add(c.t(f'PEAK  {counts[peak_index]}', max(75,min(1090,px-48))+48, max(92,py-45), 10, color=BUTTER, family="mono", anchor="middle"))
    if not STATIC:
        path_d = ridge
        c.add(f'<circle r="5" fill="#FFF0C6" stroke="{TANGERINE}" stroke-width="2"><animateMotion class="smil" dur="10s" repeatCount="indefinite" path="{path_d}"/></circle>')
    c.add(c.t(days[0].get("date", ""), x0, 298, 9, color=MUTED, family="mono"))
    c.add(c.t(days[-1].get("date", ""), x0+59*dx, 298, 9, color=MUTED, family="mono", anchor="end"))
    return c.svg(defs_common(), accessible_label="Contribution activity over the last 60 days")


def trophy_grade(value: int, thresholds: tuple[int, int, int]) -> tuple[str, str, float]:
    gold, silver, bronze = thresholds
    if value >= gold:
        return "GOLD", "url(#metalGold)", 1.0
    if value >= silver:
        return "SILVER", "url(#metalSilver)", max(.58, value/max(gold,1))
    if value >= bronze:
        return "BRONZE", "url(#metalBronze)", max(.32, value/max(gold,1))
    return "IN PROGRESS", "url(#pedestal)", max(.08, value/max(gold,1))


def render_trophies(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(1280, 326, "Trophy cabinet", sample=data["sample"])
    svg_header(c, "Trophy cabinet", "Seven measures · medals earned from actual profile values")
    metrics = [
        ("COMMITS", int(data.get("commits",0)), (1500,500,100)),
        ("STARS", int(data.get("stars",0)), (100,35,8)),
        ("PULL REQUESTS", int(data.get("prs",0)), (150,50,10)),
        ("REPOSITORIES", int(data.get("repos",0)), (40,15,5)),
        ("FOLLOWERS", int(data.get("followers",0)), (500,150,40)),
        ("ISSUES", int(data.get("issues",0)), (80,25,6)),
        ("YEARS ON GITHUB", int(data.get("account_years") or 0), (8,5,2)),
    ]
    for i, (label, value, limits) in enumerate(metrics):
        x = 106 + i*178
        grade, metal, progress = trophy_grade(value, limits)
        rank_mark = "S" if grade == "GOLD" else "A+" if grade == "SILVER" else "B+" if grade == "BRONZE" else "—"
        base_y = 251
        c.add(f'<ellipse cx="{x}" cy="155" rx="54" ry="76" fill="url(#spotlight)" opacity=".48"/>')
        c.add(f'<g class="trophy" style="animation-delay:{i*.22:.2f}s">')
        # Handles + bowl + stem: custom geometry, not emoji art.
        c.add(f'<path d="M{x-19} 114 h-13 v18 q2 17 21 17 M{x+19} 114 h13 v18 q-2 17 -21 17" fill="none" stroke="{metal}" stroke-width="7"/>')
        c.add(f'<path d="M{x-25} 105 h50 v17 q0 26 -25 34 q-25 -8 -25 -34Z" fill="{metal}" stroke="#FFF4D2" stroke-opacity=".5"/>')
        c.add(f'<path d="M{x-10} 157 h20 v38 h-20z" fill="{metal}"/>')
        c.add(f'<path d="M{x-29} 194 h58 v12 h-58z" fill="{metal}"/>')
        c.add(f'<path d="M{x-40} 207 h80 l8 20 h-96z" fill="url(#pedestal)" stroke="#575A5B"/>')
        c.add('</g>')
        c.add(c.t(grade, x, 93, 9, color=BUTTER if grade=="GOLD" else SAGE if grade=="SILVER" else BLUSH if grade=="BRONZE" else MUTED, family="mono", anchor="middle"))
        c.add(c.t(rank_mark, x, 137, 18, color="#32271A", weight=800, anchor="middle"))
        c.add(c.t(fmt_num(value), x, 246, 10, color=TEXT, family="mono", anchor="middle"))
        c.add(c.t(label, x, 275, 9, color=TEXT, family="mono", anchor="middle"))
        c.add(f'<rect x="{x-42}" y="286" width="84" height="4" rx="2" fill="#292C2F"/>')
        c.add(f'<rect x="{x-42}" y="286" width="{84*progress:.1f}" height="4" rx="2" fill="{SAGE if grade in ("GOLD","SILVER") else TANGERINE}"/>')
    return c.svg(defs_common(), accessible_label="Seven profile trophies ranked using live GitHub values")


def hex_points(cx: float, cy: float, radius: float) -> str:
    return " ".join(f"{cx+radius*math.cos(math.pi/3*i-math.pi/6):.1f},{cy+radius*math.sin(math.pi/3*i-math.pi/6):.1f}" for i in range(6))


def achievement_glyph(c: Card, name: str, x: float, y: float, tint: str) -> None:
    n = name.lower()
    if "shark" in n or "pull" in n:
        c.add(f'<path d="M{x-18} {y+8} Q{x-8} {y-15} {x+5} {y-7} L{x+17} {y-15} L{x+14} {y+2} Q{x+5} {y+17} {x-18} {y+8}Z" fill="{tint}"/><circle cx="{x+8}" cy="{y-4}" r="2" fill="{BG}"/>')
    elif "quick" in n:
        c.add(f'<path d="M{x+3} {y-20} L{x-12} {y+1} H{x-1} L{x-6} {y+20} L{x+14} {y-6} H{x+3}Z" fill="{tint}"/>')
    elif "star" in n:
        c.add(f'<path d="M{x} {y-20} L{x+5} {y-6} L{x+20} {y-5} L{x+9} {y+4} L{x+13} {y+19} L{x} {y+10} L{x-13} {y+19} L{x-9} {y+4} L{x-20} {y-5} L{x-5} {y-6}Z" fill="{tint}"/>')
    elif "brain" in n:
        c.add(f'<path d="M{x} {y-15} C{x-18} {y-25} {x-23} {y-5} {x-12} {y} C{x-22} {y+13} {x-5} {y+20} {x} {y+12} C{x+5} {y+20} {x+22} {y+13} {x+12} {y} C{x+23} {y-5} {x+18} {y-25} {x} {y-15}Z" fill="none" stroke="{tint}" stroke-width="4"/>')
    else:
        c.add(f'<path d="M{x} {y-19} L{x+17} {y-10} V{y+10} L{x} {y+19} L{x-17} {y+10} V{y-10}Z" fill="none" stroke="{tint}" stroke-width="3"/><path d="M{x-8} {y} l6 7 12 -15" fill="none" stroke="{tint}" stroke-width="3"/>')


def render_achievements(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(1280, 292, "GitHub achievements", sample=data["sample"])
    svg_header(c, "GitHub achievements", "Recognitions currently visible on the profile")
    achievements = data.get("achievements", [])[:7]
    if not achievements:
        c.add('<rect x="82" y="118" width="1116" height="105" rx="14" fill="#17191B" stroke="#33363A" stroke-dasharray="4 6"/>')
        c.add(c.t("No public achievement badges were detected.", 640, 164, 20, color=TEXT, weight=700, anchor="middle"))
        c.add(c.t("This card updates automatically when GitHub exposes achievement metadata.", 640, 190, 11, color=MUTED, family="mono", anchor="middle"))
    else:
        for i, badge in enumerate(achievements):
            x = 111 + i*176
            tint = [TANGERINE,BUTTER,SAGE,BLUSH][i%4]
            c.add(f'<g class="achievement" style="animation-delay:{i*.18:.2f}s">')
            c.add(f'<polygon points="{hex_points(x,158,55)}" fill="#23262A" stroke="{tint}" stroke-width="2"/>')
            c.add(f'<polygon points="{hex_points(x,158,45)}" fill="none" stroke="#5A554D" stroke-width="1"/>')
            achievement_glyph(c, badge.get("name","Achievement"), x, 158, tint)
            c.add('</g>')
            lines = text_lines(c, badge.get("name", "Achievement"), x-67, 235, 134, 11, color=TEXT, weight=700, max_lines=2)
            for j,line in enumerate(lines):
                c.add(c.t(line, x, 235+j*13, 10, color=TEXT, weight=700, anchor="middle"))
            if badge.get("tier"):
                c.add(f'<g class="achievement" style="animation-delay:{i*.18+0.7:.2f}s">')
                rounded_label(c, x-16, 276, badge["tier"], "#2D322B", SAGE, width=32)
                c.add('</g>')
    return c.svg(defs_common(), accessible_label="GitHub achievement badges")


def platform_url(config: dict[str, Any], key: str) -> str:
    item = config.get("platforms", {}).get(key, {}) or {}
    url = str(item.get("url") or "").strip()
    if url.startswith(("https://", "http://")):
        return url
    handle = str(item.get("handle") or "").strip().lstrip("@")
    if not handle:
        return ""
    if handle.startswith(("https://", "http://")):
        return handle
    profile_paths = {
        "leetcode": f"https://leetcode.com/u/{handle}/",
        "codechef": f"https://www.codechef.com/users/{handle}",
        "geeksforgeeks": f"https://www.geeksforgeeks.org/user/{handle}/",
        "hackerrank": f"https://www.hackerrank.com/profile/{handle}",
    }
    return profile_paths.get(key, "")


def render_coding(config: dict[str, Any], data: dict[str, Any]) -> str:
    c = Card(1280, 284, "Competitive programming", sample=False)
    svg_header(c, "Problem solving", "External profile links · counts stay blank until verified")
    for i, (key, meta) in enumerate(PLATFORM_META.items()):
        x = 62 + i*296
        fill = [TANGERINE, BLUSH, SAGE, BUTTER][i]
        item = config.get("platforms", {}).get(key, {}) or {}
        handle = item.get("handle", "")
        solved = item.get("solved")
        rating = item.get("rating")
        href = platform_url(config, key)
        if href:
            c.add(f'<a href="{esc(href)}" target="_blank">')
        c.add(f'<g class="float" style="animation-delay:{i*.35:.2f}s">')
        c.add(f'<rect x="{x}" y="112" width="268" height="132" rx="13" fill="{fill}" stroke="#FFFFFF" stroke-opacity=".28"/>')
        c.add(f'<path d="M{x+8} 112 H{x+260} L{x+145} 244 H{x+8}Z" fill="#FFFFFF" opacity=".10"/>')
        c.add(icon_svg(key, x+18, 130, 43, "#29231D"))
        c.add(f'<g opacity=".12">{icon_svg(key, x+153, 145, 100, "#29231D")}</g>')
        c.add(f'<rect x="{x+8}" y="112" width="252" height="132" rx="12" fill="url(#calendarGlow)" class="shine" opacity=".18"/>')
        c.add(c.t(meta["label"], x+76, 151, 19, color="#29231D", weight=800))
        c.add(c.t("PROFILE LINKED" if handle or item.get("url") else "PROFILE NOT LINKED", x+76, 170, 9, color="#4B3A2A", family="mono"))
        c.add(c.t(f'SOLVED  {fmt_num(solved)}', x+20, 205, 12, color="#29231D", family="mono", weight=700))
        c.add(c.t(f'RATING  {fmt_num(rating)}', x+145, 205, 12, color="#29231D", family="mono", weight=700))
        progress_width = max(0, min(228, (float(solved or 0) / 1000) * 228))
        c.add(f'<rect x="{x+20}" y="220" width="228" height="4" rx="2" fill="#312B26" opacity=".25"/><rect x="{x+20}" y="220" width="{progress_width:.1f}" height="4" rx="2" fill="#29231D" opacity=".72"/>')
        c.add('</g>')
        if href:
            c.add('</a>')
    c.add(c.t("Add platform handles and current public counts in profile/config.json.", 640, 270, 10, color=MUTED, family="mono", anchor="middle"))
    return c.svg(defs_common(), accessible_label="Competitive programming platform cards")


def render_project(config: dict[str, Any], project: dict[str, Any], index: int) -> str:
    fills = [TANGERINE, BLUSH, SAGE, BUTTER]
    fill = fills[index%4]
    c = Card(630, 204, f'Project · {project.get("name","Project")}', sample=False)
    # Full-colour pinned project surface; dark ink keeps every label readable.
    c.add(f'<a href="{esc(project.get("url", "https://github.com/"+config["username"]))}" target="_blank">')
    c.add(f'<rect x="1" y="1" width="628" height="202" rx="17" fill="{fill}" stroke="#FFFFFF" stroke-opacity=".35"/>')
    c.add('<path d="M18 18 H612" stroke="#302920" stroke-opacity=".16"/>')
    name = safe_text(project.get("name", "Project"), 36)
    c.add(c.t(name, 28, 49, 24, color="#25221E", weight=800))
    status = safe_text(project.get("status", "PROJECT"), 24)
    status_w = c.measure(status, 9, family="mono", weight=400)+18
    rounded_label(c, 604-status_w, 43, status, "#29251F", fill, width=status_w)
    description = safe_text(project.get("description", ""), 130)
    lines = text_lines(c, description, 28, 81, 565, 12, color="#352E28", weight=500, max_lines=2)
    for i, line in enumerate(lines):
        c.add(c.t(line, 28, 81+i*17, 12, color="#352E28"))
    language = safe_text(project.get("language", "Code"), 20)
    language_width = c.measure(language, 8, family="mono", weight=400) + 18
    c.add(f'<rect x="28" y="130" width="{language_width:.1f}" height="19" rx="9.5" fill="#29251F"/>')
    c.add(c.t(language, 28+language_width/2, 143, 8, color=fill, family="mono", anchor="middle"))
    c.add(c.t(project.get("repo", "repository"), 28+language_width+10, 144, 9, color="#4C4034", family="mono"))
    cursor = 28
    for slug in project.get("stack", [])[:4]:
        key = slug.lower().replace(".js", "dotjs").replace(" ", "")
        if key == "html5": key = "html5"
        c.add(f'<circle cx="{cursor+9}" cy="174" r="9" fill="#292720" opacity=".9"/>')
        c.add(icon_svg(key, cursor+3, 168, 12, fill))
        label_w = c.measure(slug, 9, family="mono", weight=400)+12
        c.add(c.t(slug, cursor+23, 178, 9, color="#352E28", family="mono"))
        cursor += 23+label_w+12
    c.add(c.t("OPEN PROJECT ↗", 598, 184, 9, color="#30271F", family="mono", anchor="end"))
    c.add('</a>')
    return c.svg(defs_common(), accessible_label=f'Project card: {name}')


def render_links(config: dict[str, Any]) -> str:
    c = Card(1280, 154, "Links · connect", sample=False)
    svg_header(c, "Find me around the web", "One click to a profile or a message")
    links: list[tuple[str,str,str]] = [
        ("GitHub",f'https://github.com/{config["username"]}',"github"),
        ("LinkedIn",config.get("linkedin", "https://linkedin.com/"),"linkedin"),
        ("Email",f'mailto:{config.get("email", "")}',"email"),
        ("LeetCode",platform_url(config,"leetcode"),"leetcode"),
        ("CodeChef",platform_url(config,"codechef"),"codechef"),
        ("GeeksforGeeks",platform_url(config,"geeksforgeeks"),"geeksforgeeks"),
        ("HackerRank",platform_url(config,"hackerrank"),"hackerrank"),
    ]
    x0, gap, w = 42, 8, 164
    for i, (label, url, slug) in enumerate(links):
        x = x0+i*(w+gap)
        c.add(f'<a href="{esc(url)}" target="_blank"><g>')
        c.add(f'<rect x="{x}" y="88" width="{w}" height="46" rx="10" fill="#191B1E" stroke="#36393C"/>')
        if slug == "email":
            c.add(f'<rect x="{x+15}" y="101" width="22" height="16" rx="2" fill="none" stroke="{TANGERINE}" stroke-width="1.8"/><path d="M{x+15} 102 l11 8 11 -8" fill="none" stroke="{TANGERINE}" stroke-width="1.8"/>')
        else:
            c.add(icon_svg(slug, x+15, 100, 22, LOGO_COLORS.get(slug, TANGERINE)))
        c.add(c.t(label, x+47, 116, 11, color=TEXT, weight=700))
        c.add(f'<rect x="{x+12}" y="130" width="{w-24}" height="2" rx="1" fill="{TANGERINE}" class="underline"/>')
        c.add('</g></a>')
    return c.svg(defs_common(), accessible_label="Contact and social profile links")


def render_footer() -> str:
    c = Card(1280, 112, "Footer · thanks", sample=False)
    c.add(c.t("~/github $ printf", 56, 48, 12, color=SAGE, family="mono"))
    message = "Thanks for stopping by — let's build something that scales."
    if STATIC:
        c.add(c.t(message, 56, 79, 18, color=TEXT, weight=700))
    else:
        c.add(c.t(message, 56, 79, 18, color=TEXT, weight=700, cls="footer-line"))
    c.add(c.t("© HERAMBA VIGNESH KUMAR  /  SHIP WITH INTENT", 1220, 79, 9, color=MUTED, family="mono", anchor="end"))
    return c.svg(defs_common(), accessible_label="Profile footer")


def render_links_heading() -> str:
    c = Card(1280, 82, "Links · connect", sample=False)
    c.add(c.t("SAY HELLO / FOLLOW THE WORK", 52, 39, 13, color=TANGERINE, family="mono", letter=1.4))
    c.add(c.t("Seven paths out from this README", 52, 61, 11, color=MUTED))
    return c.svg(defs_common(), accessible_label="Connect and profile links")


def render_link_button(label: str, url: str, slug: str) -> str:
    c = Card(164, 68, f"Link · {label}", sample=False)
    if url:
        c.add(f'<a href="{esc(url)}" target="_blank">')
    c.add('<rect x="1" y="1" width="162" height="66" rx="12" fill="#191B1E" stroke="#36393C"/>')
    c.add('<rect x="12" y="55" width="140" height="2" rx="1" fill="#514235"/>')
    c.add(f'<rect x="12" y="55" width="140" height="2" rx="1" fill="{TANGERINE if url else "#6D6257"}" class="underline"/>')
    if slug == "email":
        c.add('<rect x="18" y="19" width="26" height="19" rx="3" fill="none" stroke="#FF8A3D" stroke-width="2"/><path d="M19 21 l12 9 12 -9" fill="none" stroke="#FF8A3D" stroke-width="2"/>')
    else:
        c.add(icon_svg(slug, 18, 18, 25, LOGO_COLORS.get(slug, TEXT)))
    c.add(c.t(label, 54, 34, 12, color=TEXT, weight=700))
    if not url:
        c.add(c.t("NOT LINKED", 54, 48, 7.5, color=MUTED, family="mono"))
    if url:
        c.add('</a>')
    return c.svg(defs_common(), accessible_label=f"{'Open' if url else 'Unlinked'} {label}")


def build_readme(config: dict[str, Any]) -> str:
    username = config["username"]
    lines = [
        "<!-- Generated by profile/render.py. Edit profile/config.json; do not hand-edit card SVGs. -->",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/header.svg\" width=\"100%\" alt=\"Profile header\" />",
        "</p>",
        "<p align=\"center\">",
        f"  <img src=\"https://komarev.com/ghpvc/?username={username}&amp;label=PROFILE%20VIEWS&amp;color=FF8A3D&amp;style=flat\" alt=\"Profile views\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/about.svg\" width=\"100%\" alt=\"About me\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/stack.svg\" width=\"100%\" alt=\"Technology stack\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/stats.svg\" width=\"49%\" alt=\"GitHub statistics\" />",
        "  <img src=\"profile/cards/languages.svg\" width=\"49%\" alt=\"Most used languages\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/streak.svg\" width=\"100%\" alt=\"Contribution streak\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/tetris.svg\" width=\"100%\" alt=\"Contribution calendar\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/activity.svg\" width=\"100%\" alt=\"Recent contribution activity\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/trophies.svg\" width=\"100%\" alt=\"GitHub trophies\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/achievements.svg\" width=\"100%\" alt=\"GitHub achievements\" />",
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/coding.svg\" width=\"100%\" alt=\"Competitive programming profiles\" />",
        "</p>",
        "<p align=\"center\">",
    ]
    projects = config.get("projects", [])[:4]
    for i, project in enumerate(projects):
        if i % 2 == 0 and i:
            lines.append("</p>")
            lines.append("<p align=\"center\">")
        lines.append(f'  <a href="{esc(project.get("url", "#"))}"><img src="profile/cards/project-{i+1}.svg" width="49%" alt="{esc(project.get("name", "Project"))}" /></a>')
    lines.extend(["</p>", "<p align=\"center\">", "  <img src=\"profile/cards/links-heading.svg\" width=\"100%\" alt=\"Connect\" />", "</p>", "<p align=\"center\">"])
    labels = ["GitHub", "LinkedIn", "Email", "LeetCode", "CodeChef", "GeeksforGeeks", "HackerRank"]
    link_urls = [
        f'https://github.com/{username}', config.get("linkedin", "https://linkedin.com/"),
        f'mailto:{config.get("email", "")}', platform_url(config, "leetcode"),
        platform_url(config, "codechef"), platform_url(config, "geeksforgeeks"),
        platform_url(config, "hackerrank"),
    ]
    link_images = [
        (f'<a href="{esc(link_urls[i])}"><img src="profile/cards/link-{i+1}.svg" width="13.4%" alt="{label}" /></a>'
         if link_urls[i] else
         f'<img src="profile/cards/link-{i+1}.svg" width="13.4%" alt="{label} profile not linked" />')
        for i, label in enumerate(labels)
    ]
    lines.append("  " + " ".join(link_images))
    lines.extend([
        "</p>",
        "<p align=\"center\">",
        "  <img src=\"profile/cards/footer.svg\" width=\"100%\" alt=\"Thanks for stopping by\" />",
        "</p>",
        "",
        "<!--\nProfile data is fetched from GitHub GraphQL during the scheduled workflow.\nIf the API is unavailable, sample metrics are marked SAMPLE DATA; the avatar is fetched independently.\nSet your coding-platform handles/counts and edit project details in profile/config.json.\nTo preview the final, motion-free SVG frames locally: STATIC=1 python profile/render.py\nFor an offline placeholder preview: OFFLINE=1 STATIC=1 python profile/render.py\n-->",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    config = load_config()
    # ICONS is hydrated once at import; a populated icons.json makes repeat runs offline-safe.
    data = build_data(config)
    streak = contribution_streaks(data.get("days", []), data.get("calendar_end", dt.datetime.now(dt.timezone.utc).date().isoformat()))
    total_for_rank = int(data.get("commits", 0)) + int(data.get("prs", 0))*4 + int(data.get("issues", 0))*2 + int(data.get("stars", 0))*8
    rank = next(label for threshold,label in [(1800,"S"),(1200,"A+"),(750,"A"),(400,"A-"),(180,"B+"),(0,"B")] if total_for_rank >= threshold)

    outputs: dict[str, str] = {
        "header.svg": render_header(config, data),
        "about.svg": render_about(config, data),
        "stack.svg": render_stack(config, data),
        "stats.svg": render_stats(config, data, rank),
        "languages.svg": render_languages(config, data),
        "streak.svg": render_streak(config, data, streak),
        "tetris.svg": render_tetris(config, data),
        "activity.svg": render_activity(config, data),
        "trophies.svg": render_trophies(config, data),
        "achievements.svg": render_achievements(config, data),
        "coding.svg": render_coding(config, data),
        "links-heading.svg": render_links_heading(),
        "footer.svg": render_footer(),
    }
    for i, project in enumerate(config.get("projects", [])[:4]):
        outputs[f"project-{i+1}.svg"] = render_project(config, project, i)

    link_specs = [
        ("GitHub", f'https://github.com/{config["username"]}', "github"),
        ("LinkedIn", config.get("linkedin", "https://linkedin.com/"), "linkedin"),
        ("Email", f'mailto:{config.get("email", "")}', "email"),
        ("LeetCode", platform_url(config, "leetcode"), "leetcode"),
        ("CodeChef", platform_url(config, "codechef"), "codechef"),
        ("GeeksforGeeks", platform_url(config, "geeksforgeeks"), "geeksforgeeks"),
        ("HackerRank", platform_url(config, "hackerrank"), "hackerrank"),
    ]
    for i, (label, url, slug) in enumerate(link_specs):
        outputs[f"link-{i+1}.svg"] = render_link_button(label, url, slug)

    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    for filename, svg in outputs.items():
        write_svg(filename, svg)
    readme = build_readme(config)
    (ROOT / "README.md").write_text(readme, encoding="utf-8")
    print(f"Rendered {len(outputs)} SVG cards into {CARDS_DIR.relative_to(ROOT)}")
    print(f"README updated: {ROOT / 'README.md'}")
    print(f"Data mode: {'SAMPLE (clearly labelled)' if data['sample'] else 'LIVE GitHub GraphQL'}")
    if FONT.fallback:
        print("Font fallback active (CI should fetch Fontsource WOFF files when network is available).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
