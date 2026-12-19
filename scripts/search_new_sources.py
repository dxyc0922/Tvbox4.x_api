# -*- coding: utf-8 -*-
"""按代码内容搜索 GitHub 上的 TVBox py 爬虫源仓库。

不再依赖 tvbox/接口 等仓库名关键词，而是通过 GitHub Code Search API 搜索
TVBox Python Spider 的代码特征（`base.spider import Spider`、`class Spider(Spider)`、
`homeContent`/`searchContent`/`playerContent`、`vod_play_from`/`vod_play_url` 等），
从命中的代码文件反查所属仓库，再探测仓库中的 py 目录。

需要认证：优先读取环境变量 `GITHUB_TOKEN` / `GH_TOKEN`，未设置时自动从
本机 `git credential fill` 读取已登录的 GitHub Token。

用法：
    python scripts/search_new_sources.py            # 搜索 + 写建议报告
    python scripts/search_new_sources.py --dry-run  # 只打印不写报告
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_api  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "scripts" / "config.json"
OUTPUT = ROOT / "reports" / "new-source-candidates.json"

# 按代码内容搜索 TVBox Python Spider 的典型特征。
CODE_SEARCH_QUERIES = [
    '"base.spider import Spider" language:python',
    '"class Spider(Spider)" language:python',
    '"def homeContent" "def searchContent" "def playerContent" language:python',
    '"def searchContent" "vod_play_url" language:python',
    '"def detailContent" "def playerContent" "vod_play_from" language:python',
    '"vod_play_from" "vod_play_url" "def categoryContent" language:python',
]

# 只保留最近活跃的仓库（天）。
MAX_AGE_DAYS = 60
# 最多探测多少个候选仓库。
MAX_PROBE = 20
# 每次代码搜索返回的最大结果数（GitHub API 上限 100）。
PER_PAGE = 100
# 代码搜索 API 认证后限速约 10 次/分钟，查询之间留足间隔。
QUERY_SLEEP = 6.0


def get_github_token() -> str:
    """优先读环境变量，其次从本机 git credential helper 读取已登录的 GitHub Token。"""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if token:
        return token
    try:
        p = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            text=True,
            capture_output=True,
            timeout=15,
        )
        if p.returncode == 0:
            for line in p.stdout.splitlines():
                if line.startswith("password="):
                    return line.split("=", 1)[1].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def github_headers(token: str | None) -> dict[str, str]:
    headers = {
        "User-Agent": "Tvbox4.x_api-search/1.0",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _gh_get(
    url: str,
    token: str | None,
    accelerators: list[str] | str = "",
    timeout: float = 15,
) -> requests.Response | None:
    """GitHub API GET：直连优先，失败/限流时走加速镜像降级。"""
    if isinstance(accelerators, str):
        accel_list = [accelerators] if accelerators else []
    else:
        accel_list = [a for a in (accelerators or []) if str(a).strip()]
    hdrs = github_headers(token)
    last_err = ""
    for base in [None, *accel_list]:
        u = str(base).rstrip("/") + "/" + url if base else url
        try:
            r = requests.get(u, headers=hdrs, timeout=timeout)
            if r.status_code == 403:
                last_err = f"403 rate limit（{url.split('/')[3] if '/' in url else '?'}）"
                continue
            return r
        except requests.RequestException as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            continue
    if last_err:
        print(f"  !! GitHub API 失败: {last_err}", file=sys.stderr)
    return None


def search_code(
    query: str,
    token: str,
    accelerators: list[str] | str = "",
    per_page: int = PER_PAGE,
) -> list[tuple[str, dict[str, Any], str]]:
    """调用 GitHub Code Search API，返回 [(full_name, repository, path), ...]。"""
    q = urllib.parse.quote(query)
    url = f"https://api.github.com/search/code?q={q}&per_page={per_page}"
    r = _gh_get(url, token, accelerators)
    if r is None:
        return []
    if r.status_code == 401:
        print(
            "  !! GitHub 代码搜索 API 需要认证，请设置 GITHUB_TOKEN 后重试",
            file=sys.stderr,
        )
        return []
    if r.status_code == 403:
        print(
            f"  !! 代码搜索限流（{query}）: 剩余 {r.headers.get('X-RateLimit-Remaining')}",
            file=sys.stderr,
        )
        return []
    if r.status_code != 200:
        print(f"  !! 搜索失败（{query}）: HTTP {r.status_code}", file=sys.stderr)
        return []
    try:
        items = list((r.json() or {}).get("items") or [])
    except ValueError as exc:
        print(f"  !! 搜索响应解析失败（{query}）: {exc}", file=sys.stderr)
        return []
    out: list[tuple[str, dict[str, Any], str]] = []
    for item in items:
        repo = item.get("repository") or {}
        full = str(repo.get("full_name") or "")
        if "/" not in full:
            continue
        out.append((full, repo, str(item.get("path") or "")))
    return out


def probe_py_dir(
    owner: str,
    repo: str,
    branch: str,
    token: str | None,
    accelerators: list[str] | str = "",
) -> tuple[str | None, int]:
    """探测仓库 git/trees，返回 .py 文件最多的目录及数量。"""
    url = f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
    r = _gh_get(url, token, accelerators)
    if r is None or r.status_code != 200:
        return None, 0
    try:
        tree = (r.json() or {}).get("tree") or []
    except ValueError:
        return None, 0
    py_by_dir: dict[str, int] = {}
    for item in tree:
        path = str(item.get("path") or "")
        if path.lower().endswith(".py"):
            dirname = path.rsplit("/", 1)[0] if "/" in path else ""
            py_by_dir[dirname] = py_by_dir.get(dirname, 0) + 1
    if not py_by_dir:
        return None, 0
    best_dir, best_count = max(py_by_dir.items(), key=lambda kv: kv[1])
    return (best_dir or None, best_count)


def _timestamp(value: str) -> float:
    try:
        return time.mktime(time.strptime(value[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, TypeError):
        return 0.0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="按代码内容搜索 GitHub 上的 TVBox py 爬虫源仓库"
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--output", default=str(OUTPUT))
    parser.add_argument("--max-probe", type=int, default=MAX_PROBE)
    parser.add_argument("--max-age-days", type=int, default=MAX_AGE_DAYS)
    parser.add_argument("--per-page", type=int, default=PER_PAGE)
    parser.add_argument("--dry-run", action="store_true", help="只打印不写报告")
    args = parser.parse_args(argv)

    token = get_github_token()
    if not token:
        print(
            "GitHub 代码搜索 API 需要认证，请设置 GITHUB_TOKEN/GH_TOKEN，"
            "或先用 git credential 登录 github.com",
            file=sys.stderr,
        )
        return 1

    config = update_api.load_config(Path(args.config))
    accels = update_api.accelerator_list(config)
    existing = {
        f"{u['owner']}/{u['repo']}".lower()
        for u in (config.get("upstream") or [])
        if isinstance(u, dict)
    }
    print(f"现有上游: {len(existing)} 个（加速镜像: {len(accels)} 个）")
    for u in sorted(existing):
        print(f"  - {u}")

    # 1) 按代码内容搜索，汇总命中仓库
    repo_hits: dict[str, dict[str, Any]] = {}
    for query in CODE_SEARCH_QUERIES:
        print(f"\n代码搜索: {query}")
        hits = search_code(query, token, accels, args.per_page)
        new_repos: set[str] = set()
        for full, repo, path in hits:
            key = full.lower()
            if key in existing:
                continue
            entry = repo_hits.get(key)
            if entry is None:
                entry = {"repo": repo, "queries": [], "files": []}
                repo_hits[key] = entry
            if query not in entry["queries"]:
                entry["queries"].append(query)
            if path and path not in entry["files"] and len(entry["files"]) < 5:
                entry["files"].append(path)
            new_repos.add(key)
        print(f"  命中 {len(hits)} 个文件，涉及 {len(new_repos)} 个新仓库")
        time.sleep(QUERY_SLEEP)

    print(f"\n累计去重候选仓库: {len(repo_hits)} 个")

    # 2) 补全仓库元数据并筛选最近活跃仓库
    cutoff = time.time() - args.max_age_days * 86400
    active: list[tuple[str, dict[str, Any]]] = []
    for key, info in repo_hits.items():
        repo = info["repo"]
        if (
            not repo.get("pushed_at")
            or repo.get("stargazers_count") is None
            or not repo.get("default_branch")
        ):
            owner, name = key.split("/", 1)
            r = _gh_get(
                f"https://api.github.com/repos/{owner}/{name}", token, accels
            )
            if r is not None and r.status_code == 200:
                try:
                    repo = r.json()
                    info["repo"] = repo
                except ValueError:
                    pass
        if _timestamp(str(repo.get("pushed_at") or "")) >= cutoff:
            active.append((key, info))
    active.sort(
        key=lambda item: int(item[1]["repo"].get("stargazers_count") or 0),
        reverse=True,
    )
    print(f"最近 {args.max_age_days} 天活跃候选: {len(active)} 个")

    # 3) 探测候选仓库的 py 目录
    suggestions: list[dict[str, Any]] = []
    NOT_SOURCE_RE = [
        "播放器", "不带任何内容源", "客户端", "播放器壳", "声明式源配置",
        "安卓播放器", "不带源", "不包含任何", "纯播放器",
        "爬虫框架", "开发指南", "教程", "示例", "模板", "脚手架",
    ]
    for key, info in active[: args.max_probe]:
        repo = info["repo"]
        owner, name = key.split("/", 1)
        desc = str(repo.get("description") or "")
        if any(k in desc for k in NOT_SOURCE_RE):
            print(f"  （跳过非源仓库）: {key} — {desc[:50]}")
            continue
        default_branch = repo.get("default_branch") or "main"
        print(
            f"  探测 {key}（star {repo.get('stargazers_count') or 0}，"
            f"命中文件 {len(info['files'])}）..."
        )
        py_dir, py_count = probe_py_dir(owner, name, default_branch, token, accels)
        if py_count >= 3:
            suggestions.append({
                "owner": owner,
                "repo": name,
                "branch": default_branch,
                "path": py_dir or "",
                "py_count": py_count,
                "stars": repo.get("stargazers_count") or 0,
                "fork": bool(repo.get("fork")),
                "pushed_at": repo.get("pushed_at"),
                "description": desc[:120],
                "matched_queries": info["queries"],
                "sample_files": info["files"],
            })
            print(f"    -> {py_count} 个 py，path={py_dir or '.'}")
        else:
            print(f"    -> py 太少（{py_count} 个），跳过")
        time.sleep(1)

    # 4) 输出建议
    print(f"\n=== 建议加入的新上游（{len(suggestions)} 个）===")
    for s in suggestions:
        print(
            f"  {s['owner']}/{s['repo']}  branch={s['branch']}  "
            f"path={s['path'] or '.'}  py={s['py_count']}  star={s['stars']}"
        )
        print(f"    {s['description']}")

    if not args.dry_run:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(
            json.dumps(
                {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "method": "github-code-search",
                    "queries": CODE_SEARCH_QUERIES,
                    "suggestions": suggestions,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\n建议写入: {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
