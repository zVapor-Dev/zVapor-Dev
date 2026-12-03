"""Generate self-contained profile cards from public GitHub data."""

import json
import os
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
THEMES = {
    "light": {
        "background": "#ffffff", "border": "#e2e8f0", "text": "#0f172a",
        "muted": "#475569", "accent": "#7c3aed", "track": "#f1f5f9",
    },
    "dark": {
        "background": "#0d1117", "border": "#30363d", "text": "#f0f6fc",
        "muted": "#9da7b3", "accent": "#c4b5fd", "track": "#21262d",
    },
}
LANGUAGE_COLORS = {
    "JavaScript": "#f1e05a", "TypeScript": "#3178c6", "Python": "#3572a5",
    "HTML": "#e34c26", "CSS": "#663399", "C#": "#178600", "Java": "#b07219",
    "Shell": "#89e051", "Other": "#8b949e",
}


def github_json(path: str):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "profile-readme-stats",
    }
    token = os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(f"https://api.github.com{path}", headers=headers)
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def public_repositories(username: str) -> list[dict]:
    repositories = []
    page = 1
    while True:
        batch = github_json(
            f"/users/{quote(username, safe='')}/repos?type=owner&per_page=100&page={page}"
        )
        repositories.extend(repo for repo in batch if not repo["private"])
        if len(batch) < 100:
            return repositories
        page += 1


def contribution_count(username: str, kind: str) -> int:
    query = urlencode({"q": f"is:{kind} is:public author:{username}", "per_page": 1})
    result = github_json(f"/search/issues?{query}")
    if result["incomplete_results"]:
        raise RuntimeError(f"GitHub returned incomplete {kind} search results; refusing to publish.")
    return result["total_count"]


def collect_stats(username: str) -> tuple[list[tuple[str, int]], Counter]:
    user = github_json(f"/users/{quote(username, safe='')}")
    repositories = public_repositories(username)
    originals = [repo for repo in repositories if not repo["fork"]]
    languages = Counter()
    for repo in originals:
        name = quote(repo["full_name"], safe="/")
        languages.update(github_json(f"/repos/{name}/languages"))
    metrics = [
        ("Public repositories", len(repositories)),
        ("Stars earned", sum(repo["stargazers_count"] for repo in originals)),
        ("Followers", user["followers"]),
        ("Public pull requests", contribution_count(username, "pr")),
        ("Public issues", contribution_count(username, "issue")),
        ("Forks received", sum(repo["forks_count"] for repo in originals)),
    ]
    return metrics, languages


def language_shares(languages: Counter) -> list[tuple[str, float]]:
    ranked = sorted(
        ((name, size) for name, size in languages.items() if size > 0),
        key=lambda item: (-item[1], item[0]),
    )
    total = sum(size for _, size in ranked)
    if not total:
        return []
    visible = ranked[:5]
    if len(ranked) > 5:
        visible.append(("Other", sum(size for _, size in ranked[5:])))
    return [(name, size / total * 100) for name, size in visible]


def text(x: int, y: int, value: str, color: str, size: int = 13, anchor: str = "start") -> str:
    return (
        f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
        f'text-anchor="{anchor}">{escape(value)}</text>'
    )


def card(title: str, subtitle: str, body: str, theme: dict, updated: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="440" height="330" '
        'viewBox="0 0 440 330" role="img" aria-labelledby="title description">\n'
        f'<title id="title">{escape(title)}</title>\n'
        f'<desc id="description">{escape(subtitle)}. Updated {escape(updated)} UTC.</desc>\n'
        '<style>text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", '
        'Arial, sans-serif; }</style>\n'
        f'<rect x="0.5" y="0.5" width="439" height="329" rx="16" '
        f'fill="{theme["background"]}" stroke="{theme["border"]}"/>\n'
        + text(24, 35, title, theme["text"], 21) + "\n"
        + text(24, 57, subtitle, theme["muted"], 12) + "\n"
        + body + "\n"
        + text(24, 310, f"Updated {updated} UTC / Public data only", theme["muted"], 10)
        + "\n</svg>\n"
    )


def stats_card(metrics: list[tuple[str, int]], theme: dict, updated: str) -> str:
    rows = []
    for index, (label, value) in enumerate(metrics):
        x = 24 + (index % 2) * 208
        y = 110 + (index // 2) * 75
        rows.append(text(x, y, f"{value:,}", theme["accent"], 30))
        rows.append(text(x, y + 22, label, theme["muted"]))
    return card("GitHub activity", "Public profile / All-time totals", "\n".join(rows), theme, updated)


def languages_card(languages: Counter, theme: dict, updated: str) -> str:
    rows = []
    shares = language_shares(languages)
    for index, (name, percentage) in enumerate(shares):
        y = 89 + index * 34
        color = LANGUAGE_COLORS.get(name, theme["accent"])
        rows.append(text(24, y, name, theme["text"]))
        rows.append(text(416, y, f"{percentage:.1f}%", theme["muted"], anchor="end"))
        rows.append(
            f'<rect x="24" y="{y + 8}" width="392" height="6" rx="3" fill="{theme["track"]}"/>'
        )
        rows.append(
            f'<rect x="24" y="{y + 8}" width="{392 * percentage / 100:.2f}" '
            f'height="6" rx="3" fill="{color}"/>'
        )
    if not shares:
        rows.append(text(24, 150, "No public language data yet.", theme["muted"]))
    return card("Most-used languages", "Original public repositories / Code bytes", "\n".join(rows), theme, updated)


def main() -> None:
    username = os.environ["PROFILE_USER"]
    metrics, languages = collect_stats(username)
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    for name, theme in THEMES.items():
        (assets / f"stats-{name}.svg").write_text(stats_card(metrics, theme, updated), encoding="utf-8")
        (assets / f"languages-{name}.svg").write_text(languages_card(languages, theme, updated), encoding="utf-8")
    print(f"Generated light and dark profile cards for {username}.")


if __name__ == "__main__":
    main()
