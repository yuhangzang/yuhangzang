#!/usr/bin/env python3
"""Refresh live metric badges directly inside README.md (between METRICS:START/END).

Zero third-party dependencies. Syncs repository and Hugging Face asset lists
from yuhangzang.github.io/data/profile.json so badges work immediately in
local previews without relying on raw.githubusercontent.com JSON endpoints.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
LOCAL_PROFILE = ROOT.parent / "yuhangzang.github.io" / "data" / "profile.json"
REMOTE_PROFILE_URL = (
    "https://raw.githubusercontent.com/yuhangzang/yuhangzang.github.io/main/data/profile.json"
)
SCHOLAR_DATA_URL = (
    "https://raw.githubusercontent.com/yuhangzang/asset/refs/heads/google-scholar/gs_data.json"
)
OPENALEX_URL = "https://api.openalex.org/authors/A5005200501"

LABEL_COLOR = "24292f"
BADGE_COLOR = "336791"


def fetch_json(url: str, headers: dict[str, str] | None = None, timeout: int = 12) -> dict:
    req_headers = {"User-Agent": "yuhangzang-profile-metrics/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def format_count(n: int, plus: bool = False) -> str:
    suffix = "+" if plus else ""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M{suffix}"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k{suffix}"
    return f"{n}{suffix}"


def shields_encode(text: str) -> str:
    escaped = text.replace("-", "--").replace("_", "__")
    return urllib.parse.quote(escaped, safe="")


def make_badge(href: str, label: str, message: str, logo: str, alt: str) -> str:
    lbl = shields_encode(label)
    msg = shields_encode(message)
    src = (
        f"https://img.shields.io/badge/{lbl}-{msg}-{BADGE_COLOR}"
        f"?style=flat-square&logo={logo}&logoColor=white&labelColor={LABEL_COLOR}"
    )
    return f'  <a href="{href}"><img src="{src}" alt="{alt}"></a>'


def load_portfolio() -> tuple[list[str], list[tuple[str, str]]]:
    if LOCAL_PROFILE.is_file():
        data = json.loads(LOCAL_PROFILE.read_text(encoding="utf-8"))
    else:
        data = fetch_json(REMOTE_PROFILE_URL)

    oss = data.get("openSource", {})
    repos = list(dict.fromkeys(r["repo"] for r in oss.get("code", {}).get("repos", [])))

    seen_hf: set[tuple[str, str]] = set()
    hf_assets: list[tuple[str, str]] = []
    for section in ("models", "datasets", "benchmarks"):
        for item in oss.get(section, {}).get("assets", []):
            key = (item["hfType"], item["hfId"])
            if key not in seen_hf:
                seen_hf.add(key)
                hf_assets.append(key)
    return repos, hf_assets


def fetch_repo_stars(repo: str, gh_token: str | None) -> int:
    if gh_token:
        try:
            data = fetch_json(
                f"https://api.github.com/repos/{repo}",
                headers={
                    "Authorization": f"Bearer {gh_token}",
                    "Accept": "application/vnd.github+json",
                },
            )
            if isinstance(data.get("stargazers_count"), int):
                return data["stargazers_count"]
        except Exception:
            pass

    try:
        data = fetch_json(f"https://img.shields.io/github/stars/{repo}.json")
        raw = str(data.get("value", "")).strip().replace(",", "")
        m = re.match(r"^([\d.]+)\s*([km]?)$", raw, re.IGNORECASE)
        if m:
            mult = {"k": 1_000, "m": 1_000_000}.get(m.group(2).lower(), 1)
            return int(round(float(m.group(1)) * mult))
    except Exception:
        pass
    return 0


def fetch_hf_downloads(asset: tuple[str, str]) -> int:
    hf_type, hf_id = asset
    endpoint = "datasets" if hf_type == "dataset" else "models"
    url = (
        f"https://huggingface.co/api/{endpoint}/{hf_id}"
        "?expand[]=downloads&expand[]=downloadsAllTime"
    )
    try:
        data = fetch_json(url)
        val = data.get("downloadsAllTime")
        if not isinstance(val, int):
            val = data.get("downloads", 0)
        return int(val or 0)
    except Exception:
        return 0


def fetch_scholar() -> tuple[int, int | None]:
    try:
        data = fetch_json(SCHOLAR_DATA_URL)
        total = int(data.get("total_citations") or 0)
        if total <= 0 and isinstance(data.get("publications"), list):
            total = sum(int(p.get("citations") or 0) for p in data["publications"])
        h_idx = int(data["h_index"]) if data.get("h_index") is not None else None
        if total > 0:
            return total, h_idx
    except Exception:
        pass

    data = fetch_json(OPENALEX_URL)
    total = int(data.get("cited_by_count") or 0)
    h_idx = data.get("summary_stats", {}).get("h_index")
    return total, (int(h_idx) if h_idx is not None else None)


def main() -> None:
    gh_token = os.environ.get("GITHUB_TOKEN") or None

    citations, h_index = fetch_scholar()
    repos, hf_assets = load_portfolio()
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        star_counts = list(pool.map(lambda r: fetch_repo_stars(r, gh_token), repos))
        hf_counts = list(pool.map(fetch_hf_downloads, hf_assets))

    total_stars = sum(star_counts)
    total_downloads = sum(hf_counts)

    if citations <= 0 or total_stars < 1_000 or total_downloads < 10_000:
        raise RuntimeError(
            f"Refusing update with incomplete metrics: citations={citations}, "
            f"stars={total_stars}, downloads={total_downloads}"
        )

    cit_msg = (
        f"{format_count(citations)} · h-index {h_index}"
        if h_index
        else format_count(citations, plus=True)
    )
    stars_msg = format_count(total_stars, plus=True)
    hf_msg = format_count(total_downloads, plus=True)

    block = "\n".join(
        [
            "  <!-- METRICS:START -->",
            make_badge(
                "https://scholar.google.com/citations?user=hW23VKIAAAAJ",
                "Citations",
                cit_msg,
                "googlescholar",
                "Citations",
            ),
            make_badge(
                "https://yuhangzang.github.io/open-source/",
                "OSS Stars",
                stars_msg,
                "github",
                "OSS Stars",
            ),
            make_badge(
                "https://yuhangzang.github.io/open-source/#models",
                "HF Downloads",
                hf_msg,
                "huggingface",
                "HF Downloads",
            ),
            "  <!-- METRICS:END -->",
        ]
    )

    readme = README_PATH.read_text(encoding="utf-8")
    updated, count = re.subn(
        r"  <!-- METRICS:START -->.*?  <!-- METRICS:END -->",
        block,
        readme,
        flags=re.DOTALL,
    )
    if count != 1:
        raise RuntimeError("Could not locate METRICS:START / METRICS:END markers in README.md")
    README_PATH.write_text(updated, encoding="utf-8")
    print(f"Updated README badges: Citations={cit_msg} | OSS Stars={stars_msg} | HF={hf_msg}")


if __name__ == "__main__":
    main()
