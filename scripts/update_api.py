#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
定期从 wzxxcz/wzxxcz 的 py 目录拉取脚本，校验脚本里的 host，重建 接口.json。

规则：
- 接口.json 中 api 以 ./ 开头（或不是 http/https）的站点原样保留；
- 所有 http/https 站点删除后，用校验通过的上游脚本重新生成；
- host 返回 2xx/3xx/4xx 视为可达，5xx、DNS 失败、连接超时视为失效；
- 只接受定义了 Spider 类的脚本，错误页/命令行脚本会被跳过；
- 代码内容相同的脚本只保留一个；
- 只读取/解析上游脚本，不执行任何上游代码。
"""

from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import io
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
import tokenize
import urllib.error
import urllib.parse
import urllib.request
import warnings
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import resource_station  # noqa: E402  # 资源站（采集站）线路检测：基本是低质源
import parse_source  # noqa: E402  # 需第三方解析的平台线路检测：环境无解析器即不可播

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = ROOT / "scripts" / "config.json"


DEFAULT_CONFIG: dict[str, Any] = {
    "upstream": {
        "owner": "wzxxcz",
        "repo": "wzxxcz",
        "branch": "maing",
        "path": "py",
    },
    "output": "接口.json",
    # 被内容/质量规则过滤的源单独落一份，方便核对（不可达等基础设施无效源不列）。
    "filtered_output": "过滤源.json",
    "accelerator": "https://gh-proxy.com/",
    # 从 jsm.json 同步顶层字段。只同步用户明确要的 hosts/doh/rules/ads；
    # lives/wallpaper 是用户自定义（广东IPTV组播.txt、深色壁纸），保留 existing 原值，
    # 不从 jsm 覆盖。拉取失败时回退 existing，不中断。url 为空或 enabled=false 跳过。
    "jsm_sync": {
        "enabled": True,
        "url": "https://gh-proxy.com/https://raw.githubusercontent.com/qist/tvbox/master/jsm.json",
        "fields": ["hosts", "doh", "rules", "ads"],
    },
    "auto_key_prefix": "wzxxcz_",
    "preserve_api_prefixes": ["./"],
    "preserve_non_http": True,
    "exclude_scripts": [],
    "exclude_names": [],
    "filters": {
        "require_spider_class": True,
        "dedupe_identical_scripts": True,
        "exclude_adult": True,
        "adult_keywords": [],
        "adult_title_keywords": [],
        "adult_allow": [],
        # 已知广告/贴片域名片段（如 "adcdn"、"ads.example.com"）；命中即记广告分。
        "ad_hosts": [],
    },
    "functional": {
        "enabled": False,
        "report": "reports/functional-report.json",
        "keyword": "庆余年",
        "timeout": 30,
        "workers": 12,
        "stream_workers": 12,
    },
    "quality": {
        "max_lines": 4,
        # 线路级裁减：把脚本里不通的线路从播放列表里去掉。
        "line_prune": {
            "enabled": False,
            # HTTP 状态码 >= 此值算不可用（400 token 过期、404 失效等）。
            "dead_status_min": 400,
            # 手动指定要剔除的线路名，键是脚本文件名。
            "blacklist": {},
        },
        # 需第三方解析的平台线路（腾讯/爱奇艺等播放页）：环境无内置解析器 → 不可播。
        "parse_required": {
            "enabled": True,
            "drop_lines": True,
            "allow": [],
        },
    },
    "local_spider_dir": "",
    "safety": {
        "min_previous_ratio": 0.5,
        "max_download_failure_ratio": 0.2,
    },
    "request": {
        "timeout": 10,
        "retries": 1,
        "workers": 20,
        "download_workers": 12,
        "accept_4xx": True,
        "accept_5xx": False,
        "max_hosts_per_script": 8,
        "max_fallback_hosts": 3,
    },
    # 运行结果通知：webhook 是任意 POST 地址（如 Discord/企业微信机器人），
    # telegram 用 bot_token + chat_id 发 Bot API 消息。留空则只写日志，无行为变化。
    "notify": {
        "webhook": "",
        "telegram": {"bot_token": "", "chat_id": ""},
    },
}

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

URL_RE = re.compile(r"https?://[^\s\"'\)\]\},;<>\\]+")
DK8_RE = re.compile(r"_dk8\(\s*(['\"])(.*?)\1\s*\)")
ASSET_EXT_RE = re.compile(
    r"\.(?:png|jpe?g|gif|webp|svg|ico|bmp|css|js|woff2?|ttf|eot|"
    r"mp4|m3u8|ts|flv|mkv|avi|apk|zip|rar|7z)(?:$|[?#])",
    re.IGNORECASE,
)
AD_SUFFIX_RE = re.compile(r"🍀\s*TG\s*@\S+", re.IGNORECASE)
AD_SUFFIX_RE2 = re.compile(r"🍀\s*TG\S*", re.IGNORECASE)

# host 变量优先级：0 最高。只有最高非空层级会被用于校验，避免把第三方 API
# 误当成站点主域名。
HOST_TIERS: dict[str, int] = {
    "host": 0,
    "hosts": 0,
    "host_url": 0,
    "xurl": 0,
    "xurl1": 0,
    "site": 0,
    "site_url": 0,
    "siteurl": 0,
    "domain": 0,
    "root": 0,
    "root_url": 0,
    "base": 1,
    "base_url": 1,
    "baseurl": 1,
    "url_base": 1,
    "server": 1,
    "server_url": 1,
    "api_base": 1,
    "api": 2,
    "api_url": 2,
    "api_urls": 2,
    "apis": 2,
}

# 兜底选择 host 时降低这些静态资源/客服/对象存储域名的权重。
PENALIZED_DOMAINS = {
    "raw.githubusercontent.com",
    "github.com",
    "gitee.com",
    "aliyuncs.com",
    "myqcloud.com",
    "byteimg.com",
    "msstatic.com",
    "7moor-fs1.com",
    "wsrv.nl",
    "baidu.com",
}

PROBE_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "identity",
    "Connection": "close",
}

SSL_CONTEXT = ssl.create_default_context()
SSL_CONTEXT.check_hostname = False
SSL_CONTEXT.verify_mode = ssl.CERT_NONE

DOWNLOAD_OPENER = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=SSL_CONTEXT)
)


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """校验时只关心 host 是否响应，不跟随重定向（也避免被重定向到内网）。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


PROBE_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=SSL_CONTEXT),
    NoRedirectHandler(),
)

_DNS_CACHE: dict[tuple[str, int], bool] = {}


@dataclass
class ProbeResult:
    ok: bool
    status: int | None = None
    url: str | None = None
    error: str | None = None


@dataclass
class ScriptResult:
    filename: str
    name: str
    status: str  # pending / valid / invalid / no_host / skipped / download_failed / duplicate / excluded / excluded_adult / functional_fail / resource_station / parse_required
    hosts: list[str] = field(default_factory=list)
    tier: str = ""
    checked_host: str | None = None
    http_status: int | None = None
    error: str | None = None
    entry: dict[str, Any] | None = None
    fingerprint: str = ""
    quality: dict[str, Any] | None = None
    source: str = ""
    strike: int = 0
    pending: str = ""


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return DEFAULT_CONFIG
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"配置文件不是 JSON 对象: {path}")
    return deep_merge(DEFAULT_CONFIG, data)


def fetch_bytes(
    url: str,
    timeout: float,
    retries: int = 1,
    headers: dict[str, str] | None = None,
) -> bytes:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            request = urllib.request.Request(url, headers=headers or {})
            with DOWNLOAD_OPENER.open(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            last_error = exc
            try:
                exc.close()
            except Exception:
                pass
        except Exception as exc:  # noqa: BLE001 - 网络错误类型很多
            last_error = exc
        if attempt < retries:
            time.sleep(1 + attempt)
    assert last_error is not None
    raise last_error


def fetch_json(
    url: str,
    timeout: float,
    retries: int = 1,
    headers: dict[str, str] | None = None,
) -> Any:
    raw = fetch_bytes(url, timeout=timeout, retries=retries, headers=headers)
    return json.loads(raw.decode("utf-8-sig"))


def decode_python(data: bytes) -> str:
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    except Exception:
        encoding = "utf-8"
    try:
        return data.decode(encoding, errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def upstream_list(config: dict[str, Any]) -> list[dict[str, Any]]:
    """返回上游配置列表（兼容单个 dict 或 list）。"""
    up = config.get("upstream")
    if isinstance(up, list):
        return [u for u in up if isinstance(u, dict)]
    if isinstance(up, dict):
        return [up]
    return []


def upstream_raw_url(config: dict[str, Any], filename: str, src: int = 0) -> str:
    ups = upstream_list(config)
    if not ups:
        raise RuntimeError("upstream 配置为空")
    up = ups[src] if src < len(ups) else ups[0]
    quoted = urllib.parse.quote(filename, safe="/")
    return (
        f"https://raw.githubusercontent.com/{up['owner']}/{up['repo']}/"
        f"{up['branch']}/{up['path']}/{quoted}"
    )


def accelerator_list(config: dict[str, Any]) -> list[str]:
    """返回国内 GitHub 加速镜像列表（多个，按优先级）。

    用户反馈：不要只依赖单一加速（gh-proxy.com 挂掉就完了），有很多国内
    镜像可用。config.accelerators 是列表（优先）；config.accelerator 旧单值
    只在 accelerators 为空时兜底。每个都归一化成以 / 结尾，去重。
    """
    accels: list[str] = []
    raw_accels = config.get("accelerators") or []
    if isinstance(raw_accels, str):
        raw_accels = [raw_accels]
    for a in raw_accels:
        a = str(a).strip().rstrip("/")
        if a and a + "/" not in accels:
            accels.append(a + "/")
    if not accels:
        old = str(config.get("accelerator") or "").strip().rstrip("/")
        if old and old + "/" not in accels:
            accels.append(old + "/")
    return accels


def upstream_api_url(config: dict[str, Any], filename: str, src: int = 0) -> str:
    accels = accelerator_list(config)
    raw = upstream_raw_url(config, filename, src)
    if not accels:
        return raw
    return accels[0] + raw


def get_github_token() -> str:
    """优先读环境变量，其次从本机 git credential helper 读取已登录的 GitHub Token。"""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if token:
        return token
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            text=True,
            capture_output=True,
            timeout=15,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if line.startswith("password="):
                    return line.split("=", 1)[1].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def github_headers(token: str | None) -> dict[str, str]:
    headers = {
        "User-Agent": "Tvbox4.x_api-sync/1.0",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def upstream_files_from_github_tree(
    config: dict[str, Any], token: str | None, up: dict[str, Any]
) -> list[str]:
    url = (
        f"https://api.github.com/repos/{up['owner']}/{up['repo']}/"
        f"git/trees/{up['branch']}?recursive=1"
    )
    data = fetch_json(url, timeout=20, retries=1, headers=github_headers(token))
    if data.get("truncated"):
        raise RuntimeError("GitHub tree 结果被截断")
    prefix = str(up["path"]).strip("/") + "/"
    files = [
        item["path"][len(prefix) :]
        for item in data.get("tree", [])
        if item.get("type") == "blob"
        and item.get("path", "").startswith(prefix)
        and item.get("path", "").endswith(".py")
    ]
    return sorted(files)


def upstream_files_from_github_contents(
    config: dict[str, Any], token: str | None, up: dict[str, Any]
) -> list[str]:
    url = (
        f"https://api.github.com/repos/{up['owner']}/{up['repo']}/"
        f"contents/{up['path']}?ref={up['branch']}"
    )
    data = fetch_json(url, timeout=20, retries=1, headers=github_headers(token))
    if not isinstance(data, list):
        raise RuntimeError("GitHub contents 返回格式异常")
    return sorted(
        item["name"]
        for item in data
        if item.get("type") == "file" and item.get("name", "").endswith(".py")
    )


def upstream_files_from_jsdelivr(
    config: dict[str, Any], up: dict[str, Any]
) -> list[str]:
    url = (
        f"https://data.jsdelivr.com/v1/packages/gh/{up['owner']}/{up['repo']}"
        f"@{up['branch']}?structure=flat"
    )
    data = fetch_json(url, timeout=20, retries=1)
    prefix = "/" + str(up["path"]).strip("/") + "/"
    files = []
    for item in data.get("files", []):
        name = item.get("name", "")
        if name.startswith(prefix) and name.endswith(".py"):
            files.append(name[len(prefix) :])
    return sorted(files)


def get_upstream_filenames(
    config: dict[str, Any], source_dir: Path | None, token: str | None
) -> dict[str, int]:
    """返回 {上游脚本相对路径: 来源序号}，多上游按文件名去重（保留首个来源）。

    返回 dict 以记录每个文件来自哪个上游（download_script 用它拼对 URL）。
    """
    if source_dir is not None:
        if not source_dir.is_dir():
            raise RuntimeError(f"本地 py 目录不存在: {source_dir}")
        files = sorted(
            path.relative_to(source_dir).as_posix()
            for path in source_dir.rglob("*.py")
        )
        # 若 functional_check 写过 sources.json，恢复来源映射（拼正确的上游下载链接）。
        src_map: dict[str, int] = {}
        src_file = source_dir / "sources.json"
        if src_file.is_file():
            try:
                data = json.loads(src_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    src_map = {str(k): int(v) for k, v in data.items()}
            except (OSError, ValueError):
                src_map = {}
        if src_map:
            return {f: src_map.get(f, 0) for f in files}
        return {f: 0 for f in files}

    ups = upstream_list(config)
    if not ups:
        raise RuntimeError("upstream 配置为空")

    errors: list[str] = []
    failed: list[str] = []
    seen: dict[str, tuple[str, int]] = {}
    for src, up in enumerate(ups):
        got = False
        label_ok = ""
        for label, loader in (
            ("GitHub tree", lambda: upstream_files_from_github_tree(config, token, up)),
            ("GitHub contents", lambda: upstream_files_from_github_contents(config, token, up)),
            ("jsDelivr", lambda: upstream_files_from_jsdelivr(config, up)),
        ):
            try:
                files = loader()
                if files:
                    print(
                        f"上游[{src}] {up['owner']}/{up['repo']}@{up['branch']}: "
                        f"{label} ({len(files)} 个 .py)"
                    )
                    got = True
                    label_ok = label
                    break
                errors.append(f"上游[{src}] {up['owner']}/{up['repo']} {label}: 没有找到 .py")
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    f"上游[{src}] {up['owner']}/{up['repo']} {label}: {type(exc).__name__}: {exc}"
                )
        if not got:
            print(
                f"警告: 上游[{src}] {up['owner']}/{up['repo']} 获取文件列表失败，跳过",
                file=sys.stderr,
            )
            failed.append(f"{up['owner']}/{up['repo']}@{up['branch']}")
            continue
        for f in files:
            base = f.rsplit("/", 1)[-1]
            if base not in seen:
                seen[base] = (f, src)
    if not seen:
        raise RuntimeError("无法获取上游 py 文件列表:\n  " + "\n  ".join(errors))
    if failed:
        raise RuntimeError(
            "部分上游获取文件列表失败，为避免生成残缺接口已中止: "
            + ", ".join(failed)
        )
    return {f: src for f, src in seen.values()}


def download_script(
    config: dict[str, Any], filename: str, source_dir: Path | None, src: int = 0
) -> tuple[str, str]:
    if source_dir is not None:
        path = source_dir / filename
        return decode_python(path.read_bytes()), str(path)

    ups = upstream_list(config)
    up = ups[src] if src < len(ups) else ups[0]
    quoted = urllib.parse.quote(filename, safe="/")
    raw = (
        f"https://raw.githubusercontent.com/{up['owner']}/{up['repo']}/"
        f"{up['branch']}/{up['path']}/{quoted}"
    )
    jsdelivr = (
        f"https://cdn.jsdelivr.net/gh/{up['owner']}/{up['repo']}@"
        f"{up['branch']}/{up['path']}/{quoted}"
    )
    # 国内加速优先（用户反馈：国内直连 raw.githubusercontent 慢/不通，先试加速）。
    # 多个镜像按优先级降级（gh-proxy.com 挂了换 ghfast.top 等），全失败才 jsdelivr/raw。
    accels = accelerator_list(config)
    urls = [a + raw for a in accels] + [jsdelivr, raw]

    timeout = float(config["request"]["timeout"])
    errors: list[str] = []
    for url in urls:
        try:
            data = fetch_bytes(
                url, timeout=timeout, retries=1, headers={"User-Agent": UA}
            )
            if data:
                return decode_python(data), url
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{type(exc).__name__}")
    raise RuntimeError("下载失败: " + ", ".join(errors))


def decode_dk8(source: str) -> str:
    """解码上游脚本里常见的 _dk8(base64 + XOR 35) 混淆字符串。"""
    count = 0

    def repl(match: re.Match[str]) -> str:
        nonlocal count
        if count >= 1000:
            return match.group(0)
        try:
            raw = base64.b64decode(match.group(2))
            decoded = bytes(byte ^ 35 for byte in raw).decode("utf-8")
            if not decoded:
                return match.group(0)
            printable = sum(ch.isprintable() for ch in decoded)
            if printable < len(decoded) * 0.8:
                return match.group(0)
            count += 1
            return repr(decoded)
        except Exception:
            return match.group(0)

    return DK8_RE.sub(repl, source)


def iter_literals(node: ast.AST | None) -> Iterable[str]:
    if node is None:
        return
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            yield node.value
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for element in node.elts:
            yield from iter_literals(element)
    elif isinstance(node, ast.Dict):
        for key, value in zip(node.keys, node.values):
            if key is not None:
                yield from iter_literals(key)
            yield from iter_literals(value)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        yield from iter_literals(node.left)
        yield from iter_literals(node.right)
    elif isinstance(node, ast.IfExp):
        yield from iter_literals(node.body)
        yield from iter_literals(node.orelse)
    elif isinstance(node, ast.BoolOp):
        for value in node.values:
            yield from iter_literals(value)
    elif isinstance(node, ast.JoinedStr):
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                yield value.value


def target_name(target: ast.AST) -> str | None:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def is_asset_url(url: str) -> bool:
    try:
        path = urllib.parse.urlsplit(url).path
    except ValueError:
        return True
    return bool(ASSET_EXT_RE.search(path))


def origin_of(url: str) -> str | None:
    """把 URL 归一化成 scheme://host[:port]，过滤明显无效/内网的地址。"""
    text = url.strip().strip("'\"")
    if not text or len(text) > 2048:
        return None
    if not re.match(r"^https?://", text, re.IGNORECASE):
        return None
    if any(ch in text for ch in "{}\\<>") or any(ch.isspace() for ch in text):
        return None
    # 允许 %E4 这类百分号编码，拒绝 %s / %d / %(name)s 这类格式化占位符。
    if re.search(r"%(?![0-9A-Fa-f]{2})", text):
        return None

    try:
        parsed = urllib.parse.urlsplit(text)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        return None

    if not host or parsed.username or parsed.password:
        return None
    if host in {
        "localhost",
        "domain.com",
        "example.com",
        "xxx",
        "127.0.0.1",
        "0.0.0.0",
    }:
        return None
    if host.endswith((".local", ".internal", ".lan", ".home")):
        return None
    if "_" in host or ".." in host:
        return None
    if host.startswith("m.") and host.count(".") == 1:
        return None

    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            return None
    except ValueError:
        if "." not in host:
            return None
        if not re.match(r"^[a-z0-9.-]+$", host):
            return None
        if not re.search(r"\.[a-z]{2,}$", host):
            return None

    if port is not None and not (1 <= port <= 65535):
        return None

    netloc = f"[{host}]" if ":" in host else host
    if port:
        netloc += f":{port}"
    return f"{parsed.scheme.lower()}://{netloc}"


def is_penalized_domain(origin: str) -> bool:
    host = urllib.parse.urlsplit(origin).hostname or ""
    return any(host == domain or host.endswith("." + domain) for domain in PENALIZED_DOMAINS)


def fallback_hosts(source: str, limit: int) -> list[str]:
    matches: list[tuple[str, str, int]] = []
    for match in URL_RE.finditer(source):
        url = match.group(0).rstrip(".,;")
        origin = origin_of(url)
        if not origin or is_asset_url(url):
            continue
        matches.append((url, origin, match.start()))
    if not matches:
        return []

    counts = Counter(origin for _, origin, _ in matches)
    scored: list[tuple[int, int, str]] = []
    for url, origin, position in matches:
        path = urllib.parse.urlsplit(url).path or "/"
        score = counts[origin] * 10
        if path in ("", "/"):
            score += 5
        if position < 5000:
            score += 2
        if is_penalized_domain(origin):
            score -= 100
        lowered = url.lower()
        if "kefu" in lowered or "7moor" in lowered:
            score -= 50
        scored.append((score, -position, origin))

    scored.sort(reverse=True)
    result: list[str] = []
    for _, _, origin in scored:
        if origin not in result:
            result.append(origin)
        if len(result) >= limit:
            break
    return result


def extract_hosts(
    source: str, max_hosts: int, max_fallback: int
) -> tuple[list[str], str]:
    decoded_source = decode_dk8(source)

    tree: ast.AST | None = None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            tree = ast.parse(decoded_source)
        except Exception:
            tree = None

    tier_values: dict[int, list[tuple[int, str]]] = {0: [], 1: [], 2: []}
    if tree is not None:
        for node in ast.walk(tree):
            candidates: list[tuple[int, ast.AST | None, int]] = []
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    name = target_name(target)
                    if name and name.lower() in HOST_TIERS:
                        candidates.append(
                            (HOST_TIERS[name.lower()], node.value, node.lineno)
                        )
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                name = target_name(node.target)
                if name and name.lower() in HOST_TIERS:
                    candidates.append(
                        (HOST_TIERS[name.lower()], node.value, node.lineno)
                    )
            elif isinstance(node, ast.keyword) and node.arg:
                if node.arg.lower() in HOST_TIERS:
                    candidates.append(
                        (
                            HOST_TIERS[node.arg.lower()],
                            node.value,
                            getattr(node.value, "lineno", 0),
                        )
                    )

            for tier, value, line in candidates:
                for literal in iter_literals(value):
                    origin = origin_of(literal)
                    if origin and not is_asset_url(literal):
                        tier_values[tier].append((line, origin))

    for tier in (0, 1, 2):
        values = tier_values[tier]
        if not values:
            continue
        values.sort(key=lambda item: item[0])
        result: list[str] = []
        for _, origin in values:
            if origin not in result:
                result.append(origin)
        return result[:max_hosts], f"tier{tier}"

    return fallback_hosts(decoded_source, max_fallback), "fallback"


def is_error_page(source: str) -> bool:
    head = source[:3000].lower()
    if "devsidecar error" in head:
        return True
    # 上游偶尔会把代理报错页当成 .py 文件提交。
    if head.lstrip().startswith("<") and ("<style" in head or "<html" in head or "<p>" in head):
        return True
    return False


def has_spider_class(source: str) -> bool:
    """TVBox/影视仓 的 py 源必须定义 class Spider，否则加载即失败。"""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return bool(re.search(r"^\s*class\s+Spider\b", source, re.M))
    return any(
        isinstance(node, ast.ClassDef) and node.name == "Spider"
        for node in ast.walk(tree)
    )


def source_fingerprint(source: str) -> str:
    """代码指纹：忽略注释/空白/中文文案，保留 URL，用于识别改名副本。"""
    try:
        parts: list[str] = []
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type in (
                tokenize.COMMENT,
                tokenize.NL,
                tokenize.NEWLINE,
                tokenize.INDENT,
                tokenize.DEDENT,
                tokenize.ENCODING,
            ):
                continue
            parts.append(token.string)
        normalized = "\x00".join(parts)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        normalized = re.sub(r"#[^\n]*", "", source)
        normalized = re.sub(r"\s+", "", normalized)
    normalized = re.sub(r"[\u4e00-\u9fff]+", "CN", normalized)
    return hashlib.md5(normalized.encode("utf-8")).hexdigest()


def sanitize_name(filename: str) -> str:
    name = Path(filename).stem
    name = AD_SUFFIX_RE.sub("", name)
    name = AD_SUFFIX_RE2.sub("", name)
    name = re.sub(r"\s+", " ", name).strip(" ._-")
    return name or "未命名"


def build_entry(config: dict[str, Any], filename: str, src: int = 0) -> dict[str, Any]:
    prefix = str(config.get("auto_key_prefix") or "")
    digest = hashlib.sha1(filename.encode("utf-8")).hexdigest()[:12]
    local_dir = str(config.get("local_spider_dir") or "").strip().strip("/")
    if local_dir:
        # 同步到本地脚本目录，接口指向本地文件；不依赖 gh-proxy 存活。
        api = f"./{local_dir}/{filename}"
    else:
        api = upstream_api_url(config, filename, src)
    return {
        "key": f"{prefix}{digest}",
        "name": sanitize_name(filename),
        "type": 3,
        "api": api,
    }


def resolve_public(host: str, port: int) -> bool:
    key = (host, port)
    if key in _DNS_CACHE:
        return _DNS_CACHE[key]
    if host == "metadata.google.internal":
        _DNS_CACHE[key] = False
        return False
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except Exception:
        _DNS_CACHE[key] = False
        return False

    seen_global = False
    for info in infos:
        address = str(info[4][0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if not ip.is_global:
            _DNS_CACHE[key] = False
            return False
        seen_global = True
    _DNS_CACHE[key] = seen_global
    return seen_global


def build_probe_variants(origin: str) -> list[str]:
    parsed = urllib.parse.urlsplit(origin)
    variants = [origin]

    alternate_scheme = "http" if parsed.scheme == "https" else "https"
    variants.append(
        urllib.parse.urlunsplit((alternate_scheme, parsed.netloc, "", "", ""))
    )

    host = parsed.hostname or ""
    alternate_host: str | None = None
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = False
    if is_ip:
        alternate_host = None
    elif host.startswith("www."):
        alternate_host = host[4:]
    elif host.count(".") >= 1 and not host.startswith(
        ("api.", "m.", "cdn.", "img.", "static.", "live.", "app.", "v.")
    ):
        alternate_host = "www." + host
    if alternate_host:
        netloc = alternate_host
        if parsed.port:
            netloc += f":{parsed.port}"
        variants.append(
            urllib.parse.urlunsplit((parsed.scheme, netloc, "", "", ""))
        )

    result: list[str] = []
    for variant in variants:
        if variant not in result:
            result.append(variant)
    return result


def status_accepted(status: int | None, config: dict[str, Any]) -> bool:
    if status is None:
        return False
    if 200 <= status < 400:
        return True
    if config["request"].get("accept_4xx", True) and 400 <= status < 500:
        return True
    if config["request"].get("accept_5xx", False) and 500 <= status < 600:
        return True
    return False


def probe_host(origin: str, config: dict[str, Any]) -> ProbeResult:
    timeout = float(config["request"]["timeout"])
    retries = int(config["request"]["retries"])
    last_error = ""
    primary_error = ""

    for index, variant in enumerate(build_probe_variants(origin)):
        parsed = urllib.parse.urlsplit(variant)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not host or not resolve_public(host, port):
            last_error = "DNS 解析失败或解析到内网地址"
            if index == 0 and not primary_error:
                primary_error = last_error
            continue

        for attempt in range(retries + 1):
            try:
                request = urllib.request.Request(variant, headers=PROBE_HEADERS)
                with PROBE_OPENER.open(request, timeout=timeout) as response:
                    status = getattr(response, "status", None) or response.getcode()
                    response.close()
                    if status_accepted(status, config):
                        return ProbeResult(True, status, variant)
                    last_error = f"HTTP {status}"
                    break
            except urllib.error.HTTPError as exc:
                status = exc.code
                try:
                    exc.close()
                except Exception:
                    pass
                if status_accepted(status, config):
                    return ProbeResult(True, status, variant)
                last_error = f"HTTP {status}"
                break
            except Exception as exc:  # noqa: BLE001
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < retries:
                    time.sleep(0.5 + attempt)

        if index == 0 and not primary_error:
            primary_error = last_error

    return ProbeResult(False, None, None, primary_error or last_error or "不可达")


def validate_hosts(
    hosts: Iterable[str], config: dict[str, Any]
) -> dict[str, ProbeResult]:
    unique_hosts = sorted(set(hosts))
    if not unique_hosts:
        return {}
    results: dict[str, ProbeResult] = {}
    workers = int(config["request"]["workers"])
    started = time.time()
    print(f"开始校验 {len(unique_hosts)} 个唯一 host（并发 {workers}）...")
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(probe_host, host, config): host for host in unique_hosts
        }
        for index, future in enumerate(as_completed(futures), 1):
            host = futures[future]
            try:
                results[host] = future.result()
            except Exception as exc:  # noqa: BLE001
                results[host] = ProbeResult(False, None, None, repr(exc))
            if index % 25 == 0 or index == len(futures):
                print(
                    f"  已校验 {index}/{len(futures)}，"
                    f"耗时 {time.time() - started:.1f}s"
                )
    return results


def split_sites(
    sites: list[Any], config: dict[str, Any]
) -> tuple[list[Any], list[Any]]:
    prefixes = tuple(str(p) for p in config.get("preserve_api_prefixes", ["./"]))
    preserve_non_http = bool(config.get("preserve_non_http", True))
    preserved: list[Any] = []
    removed: list[Any] = []
    for site in sites:
        if not isinstance(site, dict):
            preserved.append(site)
            continue
        api = str(site.get("api") or "").strip()
        if not api:
            preserved.append(site)
        elif prefixes and api.startswith(prefixes):
            preserved.append(site)
        elif not api.lower().startswith(("http://", "https://")):
            if preserve_non_http:
                preserved.append(site)
            else:
                removed.append(site)
        else:
            removed.append(site)
    return preserved, removed


def load_existing(path: Path) -> tuple[dict[str, Any], str]:
    if not path.exists():
        return {"sites": []}, "\n"
    raw = path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} 不是 JSON 对象")
    return data, newline


def load_functional_report(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    rows = data.get("scripts") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return {}
    quality: dict[str, dict[str, Any]] = {}
    for row in rows:
        if isinstance(row, dict) and row.get("file"):
            quality[str(row["file"])] = row
    return quality


def sync_jsm_fields(
    config: dict[str, Any],
    output: dict[str, Any],
    existing: dict[str, Any],
) -> dict[str, Any]:
    """把 jsm.json（qist/tvbox）的顶层字段同步进输出数据。

    同步 `hosts`/`doh`/`rules`/`ads`/`wallpaper`/`lives` 等字段，让它们始终跟上游
    jsm.json 保持一致，而不是只靠 `existing`（上一次接口）原样保留。拉取失败、字段
    缺失或非法时回退到 `existing` 里的原值，不中断生成。

    返回更新后的 output（原地修改并返回）。
    """
    cfg = config.get("jsm_sync") or {}
    if not cfg.get("enabled"):
        return output
    url_tpl = str(cfg.get("url") or "").strip()
    if not url_tpl:
        return output
    fields = [str(f) for f in (cfg.get("fields") or []) if str(f).strip()]

    # jsm_sync.url 支持 {accelerator} 模板（多镜像降级）：每个加速镜像各试一次，
    # 成功即用；兼容旧完整 url（含 gh-proxy 前缀，无模板时直接用）。
    urls: list[str] = []
    if "{accelerator}" in url_tpl:
        urls = [url_tpl.format(accelerator=a) for a in accelerator_list(config)]
    else:
        urls = [url_tpl]
    data: dict[str, Any] | None = None
    for url in urls:
        try:
            raw = fetch_bytes(url, timeout=float(config.get("request", {}).get("timeout") or 15), retries=1)
            data = json.loads(raw.decode("utf-8-sig"))
            if isinstance(data, dict):
                break
            data = None
        except Exception as exc:  # noqa: BLE001 - 网络/解析失败换下一个镜像
            print(f"  jsm_sync: 拉取 {url} 失败: {type(exc).__name__}: {exc}")
    if data is None:
        print(f"  jsm_sync: 全部镜像拉取失败（回退 existing 保留）: {url_tpl}")
        return output

    got = 0
    for field in fields:
        if field in data:
            output[field] = data[field]
            got += 1
        elif field in existing:
            # jsm 这次没有这个字段，但上次接口里有——保留原值，别丢掉。
            output[field] = existing[field]
    if got:
        print(f"  jsm_sync: 同步 {got} 个字段（{', '.join(f for f in fields if f in data)}）")
    else:
        print("  jsm_sync: jsm.json 没有可同步的字段，保持 existing")
    return output


# 分类名精确匹配：这些词单独出现就是成人分类。
ADULT_CATEGORY_EXACT = frozenset(
    {"伦理", "理论", "福利", "里番", "无码", "三级", "成人", "情色", "色情", "三级片", "成人片"}
)

# 分类名包含匹配：必须足够明确，避免「家庭伦理」「伦理现实」这类正常短剧分类被误杀。
ADULT_CATEGORY_KEYWORDS = (
    "伦理片",
    "理论片",
    "福利片",
    "成人",
    "三级",
    "无码",  # 成人分类前缀词（中字无码/步兵无码，花都影视实测）
    "写真集", "大尺度", "私拍", "白丝", "黑丝",  # 软色情写真分类（momo图鉴实测）
    "AV片",
    "麻豆",
    "蜜桃",
    "天美",
    "星空传媒",
    "果冻传媒",
    "精东",
    "91传媒",
    "女优",
    "素人",
    "自拍",
    "偷拍",
    "乱伦",
    "迷奸",
    "强奸",
    "反差婊",
    "禁忌",
    "车震",
    "换妻",
    "性爱",
    "换脸",
    "少妇",
    "人妻",
    "调教",
    "18禁",
    "R18",
)

# 标题只认工作室品牌和明确成人词；「调教」「人妻」这类词在正常短剧标题里也会出现。
# 明确成人短语：标题含这些几乎必是成人内容（新闻标题不会用）。用于标题子串匹配。
# 新逻辑：只用「女教师」关键词搜出的色情片名后缀模式。
# 旧逻辑（porn/探花/打桩机/无码片名猜词等）已移除——识别率低、误伤高。
# 分类名识别（无码/伦理/三级等）由 ADULT_CATEGORY_EXACT/KEYWORDS 负责，保留。
ADULT_TITLE_STRICT = (
    # 已AI确认的完整色情片名/稳定唯一片段（从 scripts/porn_titles.txt 加载）。
    # 用完整片名匹配而非宽泛子串——色情片名同质化、多源共享，精确匹配零误伤。
    # 见 detect_adult 里的 porn_titles 加载。
)
# 成人品牌词：新闻/评论标题常提及（如「麻豆传媒落网」），只用于分类名精确匹配，
# 不用于标题子串匹配，避免把新闻源误判成成人源。
ADULT_TITLE_KEYWORDS = (
    "麻豆传媒", "星空传媒", "果冻传媒", "精东传媒", "天美传媒", "蜜桃传媒",
    "91制片厂", "女优",
) + ADULT_TITLE_STRICT


def detect_adult(
    quality: dict[str, Any] | None,
    category_keywords: tuple[str, ...] | list[str],
    title_keywords: tuple[str, ...] | list[str],
    probe_phrases: tuple[str, ...] | list[str] = (),
    strict_keywords: tuple[str, ...] | list[str] = (),
) -> list[str]:
    """从首页分类名和探针搜索结果的分类/标题里识别成人内容。

    分类名用宽一点的词表；标题只用工作室品牌、明确成人词，以及探针关键词原文
    （站点能搜出「被家长调教的女教师」这种完整片名，说明它确实收录了成人片）。
    """
    if not quality:
        return []
    hits: list[str] = []
    # 功能校验阶段已按分类名判定的纯色情源（runner 提前跳过分析省的标记）。
    if quality.get("adult_by_category"):
        return ["纯色情源(分类名)"]

    # 完整色情片名清单（精确匹配，多源同质化片名）——运行时从文件加载。
    porn_titles: tuple[str, ...] = ()
    pt_path = Path(__file__).resolve().parent / "porn_titles.txt"
    if pt_path.exists():
        porn_titles = tuple(
            line.strip() for line in pt_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        )

    def add(value: str) -> None:
        if value not in hits:
            hits.append(value)

    for label in quality.get("classes") or []:
        text = str(label).strip()
        if text in ADULT_CATEGORY_EXACT:
            add(text)
        for keyword in category_keywords:
            if keyword and keyword.lower() in text.lower():
                add(keyword)

    phrases = [str(p) for p in probe_phrases if str(p).strip()]
    strict = [str(k) for k in strict_keywords] or list(ADULT_TITLE_STRICT)
    # 片名检测：先用完整色情片名清单精确匹配（同质化片名，多源共享），
    # 再用严格短语。完整片名匹配最可靠，零误伤。
    all_title_fields = list(quality.get("probe_labels") or []) + list(quality.get("search_titles") or [])
    for label in all_title_fields:
        text = str(label)
        for title in porn_titles:
            if title.lower() in text.lower():
                add(title)
        for keyword in strict:
            if keyword and keyword.lower() in text.lower():
                add(keyword)

    return hits


PORN_TITLE_RE = re.compile(
    # 番号 / 中文直白成人词 / 英文老片常用词（四级老片、VFsijilaopian 这类源
    # 整站都是英文 "Vintage Porn Movie"，旧正则一个都认不出来）。
    r"[A-Z]{2,6}-\d{3,5}"
    r"|FC2|(?<![A-Za-z])xxx(?![A-Za-z])"
    r"|乱伦|强奸|迷奸|巨乳|巨根|口交|内射|中出|调教|偷拍|探花|人妻|萝莉|性爱|做爱|做愛|性交"
    r"|颜射|群交|自慰|福利姬|痴女|淫|屌|操逼|无码|無碼|伦理片|成人动漫|成人视频|成人用品"
    r"|裸体|裸照|裸舞|肉棒|鸡巴|鸡吧|阴茎|阴户|陰戶|小穴|骚穴|骚逼|骚货|约炮|炮友|口爆|射精"
    r"|下海|嫖|娼|情色|色情|18\+|熟女|性高潮|性欲|性伴侣|性瘾|性治疗|性课程|性史|性梦"
    r"|性感尤物|兽性|性/生活|性／生活|高潮吧|性鬼|高潮按摩|陪浴|嫂子的高潮"
    r"|弄到高潮|多次高潮|欲求不满|换妻|大胸|女优|嫩妹|潮吹|喷水|无套|少妇|荡妇|骚女"
    r"|淫妻|淫母|淫乱|淫荡|舔穴|肮脏的妻子|性生活|打桩机|骑乘位|口穴|肉穴|骚婊|母狗|母娘"
    r"|淫穴|淫水|嫩逼|操她|干她|三级片|三级版|三级魔情女|绝种贱男|素女真经"
    r"|情爱第三级|三级七日情|三级捣蛋少女"
    r"|amateur|porn|porno|hardcore|milf"
    r"|blowjob|cumshot|pussy|cock|nude|naked|erotic|orgy|creampie|gangbang",
    re.I,
)


NON_PORN_TITLE_RE = re.compile(
    # 科普/影评/纪录片/新闻标题里出现成人词但本身不是色情片，避免误杀。
    r"OneTaste|性高潮高公司|以高潮之名|女性高潮的秘密|如何只享受|潮喷的原理"
    r"|医师教你|第\d+期|带你看|影评|解说|科普|健康|养生|每天.*高潮|24小时不间断"
    r"|公共场合|女教师信息泄露|女教师出轨|女教师被曝|屌丝",
    re.I,
)


HARDCORE_TITLE_RE = re.compile(
    r"性爱娃娃|性爱录像带|性瘾者|性治疗师|公共性爱|性史|发狂黄片"
    r"|女性瘾者|无码|無碼|中出|内射|口交|自慰|肉棒|鸡巴|骚逼|小穴"
    r"|探花|调教|强奸|乱伦|人妻|巨乳|FC2|[A-Z]{2,6}-\d{3,5}",
    re.I,
)


ADULT_EXACT_TITLE_RE = re.compile(
    r"^(?:金瓶梅2?|新金瓶梅第[一二三四五六七八九十]+卷)$"
)
AUDIO_SOURCE_KEYWORDS = (
    "听书", "有声", "音乐", "电台", "播客", "评书", "广播", "听音", "fm",
    "歌手", "专辑", "mv", "相声", "戏曲",
)


def is_audio_source(quality: dict[str, Any] | None) -> bool:
    classes = [str(c).strip().lower() for c in ((quality or {}).get("classes") or [])]
    return any(
        any(keyword in cls for keyword in AUDIO_SOURCE_KEYWORDS)
        for cls in classes
    )


def is_porn_title(name: str, porn_titles: tuple[str, ...]) -> bool:
    text = str(name or "")
    if NON_PORN_TITLE_RE.search(text):
        return False
    if any(t and t.lower() in text.lower() for t in porn_titles):
        return True
    return bool(PORN_TITLE_RE.search(text))


def type_key(row: dict[str, Any]) -> str:
    """从条目/详情里取分类类型：优先数字 id，其次分类名。"""
    for key in ("t_id", "d_type", "type_id", "tid", "class_id"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip()
    for key in ("vod_class", "type_name", "class"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def is_adult_type(text: str, adult_terms: tuple[str, ...] | list[str]) -> bool:
    """分类名/详情类型是否明确属于成人内容（供第二道门槛用）。"""
    value = str(text or "").strip()
    if not value:
        return False
    if value in ADULT_CATEGORY_EXACT:
        return True
    return any(term and term in value for term in (*adult_terms, *ADULT_CATEGORY_KEYWORDS))


# 探针色情片占比门槛：样本太少、或者只命中 1 条的正常源不误杀。
# 实测：owoav 20/20、四级老片 18/20、VFsijilaopian 17/20、汤头条 15/20；
# 正常混合源最高 5/20（99短剧网），分界明显。
ADULT_PROBE_MIN = 6
ADULT_PROBE_PURE_RATIO = 0.6


ADULT_FILTER_NAME_RE = re.compile(
    r"伦理|情色|色情|理论片|理论|三级|无码|無碼|成人|福利|里番|写真|自拍|偷拍"
    r"|乱伦|人妻|少妇|调教|探花|女优|素人|换妻|迷奸|强奸|BDSM|中出|口交|巨乳"
)
FILTER_OPTION_RE = re.compile(
    r"""['"](?:n|name)['"]\s*:\s*['"]([^'"]{1,30})['"]\s*,\s*"""
    r"""['"](?:v|value)['"]\s*:\s*['"]([^'"]*)['"]"""
)


def source_adult_filter_options(source: str) -> list[tuple[str, str]]:
    """检测脚本首页筛选配置里暴露的成人分类（如 伦理 /type/83）。"""
    text = str(source or "").split(LINE_FILTER_MARKER)[0]
    out: list[tuple[str, str]] = []
    for match in FILTER_OPTION_RE.finditer(text):
        name, value = match.group(1), match.group(2)
        if not ADULT_FILTER_NAME_RE.search(name):
            continue
        pair = (name, value)
        if pair not in out:
            out.append(pair)
    return out


def source_adult_filter_hits(source: str) -> list[str]:
    return [f"{name}({value})" if value else name for name, value in source_adult_filter_options(source)]


def adult_gate(
    quality: dict[str, Any] | None,
    adult_terms: tuple[str, ...],
    porn_titles: tuple[str, ...],
) -> tuple[str, list[str]]:
    """多道门槛判定成人源。返回 (verdict, blocked_types)。

    verdict:
      clean        - 没有成人信号（或混合源但第二道门槛没搜到色情片）
      pure         - 纯色情源：>=2 个成人分类，或探针色情片占比 >=60%
      mixed_fixed  - 色情片来自同一个固定分类类型 → 保留源，过滤该类型
      mixed_spread - 色情片来自不同分类类型，或普通搜索直接出色情片 → 剔脚本
    """
    if not quality:
        return "clean", []
    classes = [
        str(c).strip() for c in (quality.get("classes") or []) if str(c).strip()
    ]
    adult_classes = [
        c
        for c in classes
        if is_adult_type(c, adult_terms)
    ]
    hidden = [str(x) for x in (quality.get("adult_type_ids") or [])]

    # 空标题不算样本（xhamster 的探针结果一半是空 name，旧算法把比例稀释到 5%）。
    probe_rows = [
        row for row in (quality.get("probe_items") or []) if isinstance(row, dict)
    ]
    named_rows = [row for row in probe_rows if str(row.get("name") or "").strip()]
    porn_rows = [
        row for row in named_rows if is_porn_title(row.get("name"), porn_titles)
    ]
    labels = [
        str(x).strip() for x in (quality.get("probe_labels") or []) if str(x).strip()
    ]
    porn_labels = [x for x in labels if is_porn_title(x, porn_titles)]
    search_titles = [
        str(x).strip() for x in (quality.get("search_titles") or []) if str(x).strip()
    ]
    porn_search = [x for x in search_titles if is_porn_title(x, porn_titles)]
    detail = quality.get("detail_types") or {}
    detail_values = (
        list(
            dict.fromkeys(
                str(v).strip() for v in detail.values() if str(v).strip()
            )
        )
        if isinstance(detail, dict)
        else []
    )
    adult_detail = [v for v in detail_values if is_adult_type(v, adult_terms)]
    scan_hits = [
        hit for hit in (quality.get("adult_category_hits") or []) if isinstance(hit, dict)
    ]
    scan_types: list[str] = []
    for hit in scan_hits:
        key = str(hit.get("name") or hit.get("tid") or "").strip()
        if key and key not in scan_types:
            scan_types.append(key)

    quality["adult_evidence"] = {
        "adult_classes": adult_classes[:8],
        "hidden_types": hidden[:5],
        "adult_filter_hits": quality.get("adult_filter_hits") or [],
        "probe_porn": len(porn_rows),
        "probe_named": len(named_rows),
        "probe_label_porn": len(porn_labels),
        "probe_labels": len(labels),
        "search_porn": porn_search[:5],
        "adult_detail_types": adult_detail[:5],
        "adult_category_hits": [
            {
                "tid": str(hit.get("tid") or ""),
                "name": str(hit.get("name") or ""),
                "porn": int(hit.get("porn") or 0),
                "total": int(hit.get("total") or 0),
            }
            for hit in scan_hits[:8]
        ],
    }

    # 第一道门槛：命中 2 个及以上分类 → 纯色情源。
    if len(adult_classes) >= 2:
        return "pure", []

    # 金瓶梅等明确伦理片名出现在探针结果中 → 保留源，按片名过滤（不动整源）。
    jin_rows = [
        row for row in named_rows if str(row.get("probe") or "") == "金瓶梅"
    ]
    jin_adult_hit = (
        not is_audio_source(quality)
        and any(
            ADULT_EXACT_TITLE_RE.search(str(row.get("name") or ""))
            for row in jin_rows
        )
    )
    if jin_adult_hit:
        quality["category_filter_title_keywords"] = ["金瓶梅"]

    # 脚本筛选配置里暴露单一成人分类（如 伦理 /type/83）→ 保留源，只过滤该分类。
    if quality.get("adult_filter_hits"):
        names = [str(x).split("(")[0] for x in quality["adult_filter_hits"]]
        titles = list(quality.get("category_filter_title_keywords") or [])
        if "金瓶梅" not in titles:
            titles.append("金瓶梅")
        quality["category_filter_title_keywords"] = titles
        return "mixed_fixed", names

    # 第二道门槛：探针搜出来的几乎全是色情片 → 纯色情源（即使有 1 个成人分类
    # 或隐藏类型也按纯色情源处理）。很多纯色情站的分类名故意写得很正常
    # （owoav 只有「女优」，xhamster 是「4K/国产/最新」），只靠分类名必然漏判；
    # 瓜子APP/GZYS 这类隐藏类型 75 的源，探针占比也很高，不能再只屏蔽单类型。
    if (
        len(named_rows) >= ADULT_PROBE_MIN
        and len(porn_rows) / len(named_rows) >= ADULT_PROBE_PURE_RATIO
    ):
        return "pure", []
    if (
        len(labels) >= ADULT_PROBE_MIN
        and len(porn_labels) / len(labels) >= ADULT_PROBE_PURE_RATIO
    ):
        return "pure", []

    # 单一成人详情类型/单一成人分类（如 理论片 / 伦理片）→ 保留源并只过滤该类型。
    single_adult_types = list(adult_detail)
    if not single_adult_types and len(adult_classes) == 1:
        single_adult_types = list(adult_classes)
    if (
        not hidden
        and len(adult_classes) <= 1
        and len(single_adult_types) == 1
    ):
        titles = [
            str(row.get("name") or "").strip()
            for row in probe_rows
            if str(row.get("name") or "").strip()
        ]
        unique_titles: list[str] = []
        for title in titles:
            if title not in unique_titles:
                unique_titles.append(title)
        if unique_titles:
            quality["category_filter_title_keywords"] = unique_titles[:60]
        return "mixed_fixed", single_adult_types

    # 成人内容仅集中在短剧/漫剧等短剧类型分类 → 保留源，只过滤这些分类，不整源剔除。
    short_drama_hints = ("短剧", "漫剧", "美女", "魔改")
    if scan_types and all(
        any(hint in category for hint in short_drama_hints)
        for category in scan_types
    ):
        # 全站分类都是短剧/漫剧/美女/魔改等短剧类型 → 整源就是色情短剧站，剔除。
        if classes and all(
            any(hint in category for hint in short_drama_hints)
            for category in classes
        ):
            return "pure", []
        return "mixed_fixed", scan_types

    # 探针搜索结果里出现明确成人片名（即使分类名干净、占比不高）→
    # 搜索入口已经漏出成人内容，无法靠单一分类屏蔽，整源剔除。
    # 「性」是宽泛关键词，正常源也可能搜出性教育/主流影视，单独按占比阈值判定。
    non_xing_porn = [
        row for row in porn_rows if str(row.get("probe") or "") != "性"
    ]
    if not is_audio_source(quality) and len(non_xing_porn) >= 1:
        return "mixed_spread", []
    # 「性」是宽泛关键词，不按占比剔整源；只有命中明确硬色情/伦理片名才剔除。
    xing_rows = [
        row for row in named_rows if str(row.get("probe") or "") == "性"
    ]
    if not is_audio_source(quality) and any(
        HARDCORE_TITLE_RE.search(str(row.get("name") or "")) for row in xing_rows
    ):
        return "mixed_spread", []

    # 探针结果条目的类型字段直接标为 伦理/情色/理论等成人分类 → 只过滤该分类。
    probe_adult_types: list[str] = []
    for row in probe_rows:
        for key in ("type_name", "vod_class", "class", "category", "d_name"):
            value = str(row.get(key) or "")
            match = ADULT_FILTER_NAME_RE.search(value)
            if match and match.group(0) not in probe_adult_types:
                probe_adult_types.append(match.group(0))
    if probe_adult_types:
        return "mixed_fixed", probe_adult_types

    # 探针搜出「金瓶梅」等明确伦理片名（即使列表不带类型）→ 保留源，按片名过滤。
    if jin_adult_hit:
        quality.setdefault("category_filter_title_keywords", ["金瓶梅"])
        return "mixed_fixed", ["伦理"]

    # 分类/详情没有成人信号，普通搜索也没出色情片：探针里零星命中几部色情片
    # （正常源和聚合库共享片名）不算混合源，避免误杀。实测 EcoHub/FoFo/OK看剧
    # 等正常源都只有 1/20 探针命中。
    if (
        not (adult_classes or hidden or adult_detail or scan_types)
        and not porn_search
    ):
        return "clean", []

    # 正常关键词搜索直接返回色情片：这类内容无法靠单一分类挡住（搜索入口漏出），
    # 不作为 mixed_fixed 保留。例：1234影视 搜「仙逆」返回「每晚与隔壁男人怀孕性爱」。
    if porn_search:
        return "mixed_spread", []

    # 有成人信号但没搜到色情片（甜圈短剧这类）→ 只命中 1 个分类时按固定类型过滤。
    if not porn_rows:
        if hidden:
            return "mixed_fixed", hidden[:1]
        if adult_detail:
            return "mixed_fixed", adult_detail[:1]
        return "clean", []

    keys = {k for k in (type_key(row) for row in porn_rows) if k}
    if not keys:
        # 色情片条目没带类型、详情也没类型时，回退到已探测到的固定隐藏类型
        # （瓜子APP 的隐藏类型 75）：能靠单一类型挡住，就保留源 + 过滤该类型。
        if len(hidden) == 1:
            return "mixed_fixed", hidden[:1]
        # 分类扫描显示色情片只落在一个首页分类 → 保留源 + 过滤该分类。
        if len(scan_types) == 1:
            return "mixed_fixed", scan_types[:1]
        # 列表没带分类时，用色情片详情里的分类。
        keys = set(adult_detail)
        if not keys:
            key = type_key(detail)
            if key:
                keys = {key}
    if len(keys) != 1:
        return "mixed_spread", []
    return "mixed_fixed", [next(iter(keys))]


# ---------------------------------------------------------------------------
# 线路级裁减：把脚本里「不通 / 明显低于质量线」的线路从播放列表里去掉。
# 采用运行时注入：在脚本末尾包一层 detailContent，按线路名过滤。
# ---------------------------------------------------------------------------

# 标记注入代码块，用于识别「本仓库生成过、可安全清理」的本地脚本。
LINE_FILTER_MARKER = "# ---- TVBox 本地线路过滤（自动生成，勿改） ----"

# 成人分类过滤：色情内容集中在单一分类（如「伦理片」）的混合源，
# 只屏蔽该分类，不整源剔除。注入后在三个入口生效：
# ① homeContent 去掉该分类；② categoryContent 拒绝该 tid；
# ③ homeVideoContent / searchContent 过滤该分类的资源。
CATEGORY_FILTER_MARKER = "# ---- TVBox 成人分类过滤（自动生成，勿改） ----"

# 两振出局：源要连续两轮被判「要剔除」才真剔除；第一轮保留（strike1）。
# 源级剔除状态：命中即剔除（立即生效，不走两振）。
# 资源站（resource_station）是结构性属性——线路的 CDN/名字固定，不像速度会抖动，
# 一轮就能确定，且项目定位是「剔除低质源」，严格过滤立即剔。
HISTORY_REMOVE_STATUSES = {"resource_station", "parse_required"}
HISTORY_MAX_ROUNDS = 8


def load_history(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"rounds": [], "streaks": {}, "line_low": {}, "line_dead": {}}
    if not isinstance(data, dict):
        return {"rounds": [], "streaks": {}, "line_low": {}, "line_dead": {}}
    data.setdefault("rounds", [])
    data.setdefault("streaks", {})
    data.setdefault("line_low", {})
    data.setdefault("line_dead", {})
    return data


def save_history(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, data, "\n")


def apply_two_strike(
    results: list[ScriptResult], history: dict[str, Any]
) -> tuple[dict[str, str], dict[str, str]]:
    """源级剔除：成人源、纯资源站源、功能校验失败源立即生效（不走两振）。

    两振历史仅记录连续剔除轮数（供统计/将来恢复判断），不影响本轮结果。
    返回 (本轮最终 streaks, 本轮最终 statuses)。
    """
    streaks = {str(k): int(v) for k, v in (history.get("streaks") or {}).items()}
    new_streaks: dict[str, str] = {}
    statuses: dict[str, str] = {}
    for result in results:
        name = result.filename
        if result.status in HISTORY_REMOVE_STATUSES:
            # 立即剔除：保持剔除状态（status 不回退 valid），只累积 streak 历史。
            streak = streaks.get(name, 0) + 1
            result.strike = streak
            result.pending = result.status
            new_streaks[name] = str(streak)
        else:
            new_streaks[name] = "0"
        statuses[name] = result.status
    return new_streaks, statuses


def line_prune_drops(
    quality: dict[str, Any] | None,
    line_prune_cfg: dict[str, Any] | None,
    source: str = "",
    prev_dead: set[str] | None = None,
) -> tuple[dict[str, str], set[str], set[str]]:
    """计算线路裁减，返回 (要剔除的 {线路名: 原因}, 空集合, 本轮疑似不通集合)。

    只处理不可用线路：HTTP >= 400 且上一轮同样是 4xx/5xx 才剔除；
    单集 token 过期是 403/404 误报，一振不删。手动黑名单在调用方直接加入。
    """
    drops: dict[str, str] = {}
    current_low: set[str] = set()
    current_dead: set[str] = set()
    prev_dead = prev_dead or set()
    if not quality:
        return drops, current_low, current_dead

    dead_min = int((line_prune_cfg or {}).get("dead_status_min") or 0)
    entries = list(quality.get("line_streams") or [])

    def key(flag: str) -> str:
        return f"{source}::{flag}"

    # 1) 不可用线路：>=400 一振记录；连续两轮（上一轮也在 dead 集合）才剔除。
    playable: set[str] = set()
    for entry in entries:
        stream = entry.get("stream") or {}
        flag = str(entry.get("flag") or "").strip()
        if not flag:
            continue
        status = int(stream.get("status") or 0)
        if not (dead_min and status >= dead_min):
            playable.add(flag)
    for entry in entries:
        stream = entry.get("stream") or {}
        flag = str(entry.get("flag") or "").strip()
        if not flag:
            continue
        status = int(stream.get("status") or 0)
        if status >= 400:
            current_dead.add(flag)
            # 立即剔除：dead_status_min>0 且整源还有可玩线路；或连续两轮 4xx。
            immediate = bool(dead_min and status >= dead_min and playable)
            if (immediate or key(flag) in prev_dead) and flag not in drops:
                drops[flag] = f"HTTP {status}" + ("" if immediate else "（连续两轮）")

    # 不剔空源：若全部线路都被剔，保留一条，避免源无可播线路。
    if drops and entries:
        flags = [
            str(e.get("flag") or "").strip()
            for e in entries
            if str(e.get("flag") or "").strip()
        ]
        if flags and all(f in drops for f in flags):
            alive = [
                e
                for e in entries
                if int((e.get("stream") or {}).get("status") or 0) < 400
                and str(e.get("flag") or "").strip() in drops
            ]
            pool = alive or [
                e for e in entries if str(e.get("flag") or "").strip() in drops
            ]
            if pool:
                best = max(
                    pool,
                    key=lambda e: int((e.get("stream") or {}).get("bitrate_kbps") or 0),
                )
                best_flag = str(best.get("flag") or "").strip()
                if best_flag in drops:
                    drops.pop(best_flag)
                    current_low.discard(best_flag)
    return drops, current_low, current_dead


def inject_line_filter(
    source: str,
    drop_flags: list[str],
    zy_sigs: dict[str, Any] | None = None,
    parse_sigs: dict[str, Any] | None = None,
) -> str:
    """在脚本末尾注入线路过滤代码。

    不带 drop 时只打标记（方便后续清理）。zy_sigs / parse_sigs 非空时，
    额外内联资源站 CDN 签名与平台播放页签名，运行时按 URL/线路名实时判定。
    """
    marker = LINE_FILTER_MARKER
    if marker in source:
        source = source.split(marker)[0].rstrip("\n")
    header = f"\n\n{marker}\n"
    if not drop_flags and not zy_sigs and not parse_sigs:
        return source + header
    lines: list[str] = [
        header.rstrip("\n"),
        f"_TVBOX_DROP_LINES = {json.dumps(sorted(drop_flags), ensure_ascii=False)}",
        "",
    ]
    if zy_sigs:
        # 内联资源站签名：CDN host 关键词 + 采集 API 正则 + lzv 数字规则。
        # 只按 URL 判定，不按名字（名字动态变化）；音频源走本地代理/音乐 CDN，
        # 不会命中资源站签名，天然豁免。
        lines.extend([
            "_TVBOX_ZY_ENABLED = True",
            "_TVBOX_ZY_CDN = " + json.dumps(zy_sigs.get("cdn") or [], ensure_ascii=False),
            "_TVBOX_ZY_API = " + json.dumps(zy_sigs.get("api") or "", ensure_ascii=False),
            "_TVBOX_ZY_CODES = " + json.dumps(zy_sigs.get("exact_codes") or [], ensure_ascii=False),
            "_TVBOX_ZY_KW = " + json.dumps(zy_sigs.get("keywords") or [], ensure_ascii=False),
            "_TVBOX_ZY_NEG = " + json.dumps(zy_sigs.get("negatives") or [], ensure_ascii=False),
            "",
            "def _tvbox_is_zy_url(url, flag=''):",
            "    import re, urllib.parse, base64",
            "    u = str(url or '')",
            "    f = str(flag or '').strip()",
            "    low_u = u.lower()",
            "    for kw in _TVBOX_ZY_KW:",
            "        if kw.lower().endswith('m3u8') and kw.lower() in low_u:",
            "            return True",
            "    if re.search(_TVBOX_ZY_API, u, re.I):",
            "        return True",
            "    # 播放地址可能是多集拼接串：'第01集$https://a.com/x.m3u8#第02集$https://b.com/y.m3u8'",
            "    # 必须逐段提取 URL 再取 host，不能对整个串 urlparse（取不到 host）。",
            "    hosts = set()",
            "    for seg in re.split(r'[#$]', u):",
            "        seg = seg.strip()",
            "        if seg.startswith('http://') or seg.startswith('https://'):",
            "            try:",
            "                parsed = urllib.parse.urlparse(seg)",
            "                h = (parsed.hostname or '').lower()",
            "            except Exception:",
            "                h = ''; parsed = None",
            "            # 本地代理型脚本（如 APP影院1）：真实地址藏在 url= 参数里，",
            "            # 需解码后再提取 host，否则只会拿到 127.0.0.1 而漏判。",
            "            if parsed and h in ('127.0.0.1', 'localhost', '::1'):",
            "                qs = urllib.parse.parse_qs(parsed.query)",
            "                real = (qs.get('url') or [''])[0]",
            "                if real.startswith('//'): real = 'https:' + real",
            "                if real.startswith('http://') or real.startswith('https://'):",
            "                    try:",
            "                        rh = (urllib.parse.urlparse(real).hostname or '').lower()",
            "                    except Exception:",
            "                        rh = ''",
            "                    if rh: hosts.add(rh)",
            "            if h:",
            "                hosts.add(h)",
            "            # 中转缓存型：真实 URL 拼在路径里（/cache/https://cdn/...），",
            "            # 取内层 host（如 47电影天堂 dl.gybkw.com/cache/https://c1.7bbffvip.com）。",
            "            im = re.search(r'/(https?://[^/?#]+)', seg)",
            "            if im:",
            "                ih = re.match(r'https?://([^/?]+)', im.group(1))",
            "                if ih:",
            "                    hosts.add(ih.group(1).split(':')[0].lower())",
            "            # Base64 跳转参数（如 haopianwang u=aHR0...）：解码后再取真实 host。",
            "            for bm in re.finditer(r'[?&](?:u|url|v|link)=([A-Za-z0-9_-]{16,}={0,2})', seg):",
            "                try:",
            "                    raw = base64.urlsafe_b64decode(bm.group(1) + '=' * (-len(bm.group(1)) % 4)).decode('utf-8', 'ignore').strip()",
            "                    if raw.startswith('http'):",
            "                        rh = (urllib.parse.urlparse(raw).hostname or '').lower()",
            "                        if rh: hosts.add(rh)",
            "                except Exception:",
            "                    pass",
            "    for h in hosts:",
            "        for p in _TVBOX_ZY_CDN:",
            "            if re.search(r'(^|[.\\-_])' + re.escape(p), h, re.I):",
            "                return True",
            "        if re.search(r'(^|[.\\-_])lzv\\d+', h, re.I):",
            "            return True",
            "    if hosts:",
            "        return False  # 有真实 host 但没命中 CDN → 自有线路，不靠名字",
            "    # 无 host（占位符型脚本，detail 给相对路径/id）：回退到线路名判定。",
            "    # 官方/自营字样优先豁免，避免误伤。",
            "    if any(neg in f for neg in _TVBOX_ZY_NEG):",
            "        return False",
            "    if f.upper() in _TVBOX_ZY_CODES:",
            "        return True",
            "    if any(kw in f for kw in _TVBOX_ZY_KW):",
            "        return True",
            "    if re.search(r'(?i)\\b(LZ|FF|BF|HF|HN|YZ|DY|MY|JS|IK|WL|TK|IQY|XL|WJ|BD|DB|SB|SN|MZ|PL)(?:线路|线)', f):",
            "        return True",
            "    if re.search(r'(?i)\\b[A-Z]{1,5}yun\\b', f):",
            "        return True",
            "    return False",
            "",
        ])
    else:
        lines.extend(["_TVBOX_ZY_ENABLED = False", ""])
    if parse_sigs:
        lines.extend([
            "_TVBOX_PARSE_ENABLED = True",
            "_TVBOX_PARSE_NAMES = " + json.dumps(parse_sigs.get("names") or [], ensure_ascii=False),
            "_TVBOX_PARSE_HOSTS = " + json.dumps(parse_sigs.get("hosts") or [], ensure_ascii=False),
            "",
            "def _tvbox_is_parse_url(url, flag=''):",
            "    import re",
            "    u = str(url or '')",
            "    f = str(flag or '')",
            "    m = re.match(r'https?://([^/?]+)', u)",
            "    if m:",
            "        h = m.group(1).split(':')[0].lower()",
            "        for p in _TVBOX_PARSE_HOSTS:",
            "            if h == p or h.endswith('.' + p):",
            "                return True",
            "    for n in _TVBOX_PARSE_NAMES:",
            "        if n.lower() in f.lower():",
            "            return True",
            "    return False",
            "",
        ])
    else:
        lines.extend([
            "_TVBOX_PARSE_ENABLED = False",
            "def _tvbox_is_parse_url(url, flag=''):",
            "    return False",
            "",
        ])
    lines.extend([
        "def _tvbox_filter_lines(result, drop):",
        "    if not isinstance(result, dict):",
        "        return result",
        "    items = result.get('list')",
        "    if isinstance(items, list):",
        "        for item in items:",
        "            _tvbox_filter_item(item, drop)",
        "    else:",
        "        _tvbox_filter_item(result, drop)",
        "    return result",
        "",
        "def _tvbox_filter_item(item, drop):",
        "    froms = item.get('vod_play_from') or ''",
        "    urls = item.get('vod_play_url') or ''",
        "    if not isinstance(froms, str) or not isinstance(urls, str):",
        "        return",
        "    if '$$$' not in froms:",
        "        return",
        "    parts_from = [f.strip() for f in froms.split('$$$')]",
        "    parts_url = urls.split('$$$')",
        "    if len(parts_from) != len(parts_url):",
        "        return",
        "    if _TVBOX_ZY_ENABLED or _TVBOX_PARSE_ENABLED:",
        "        keep = [(f, u) for f, u in zip(parts_from, parts_url)",
        "                if f not in drop",
        "                and not (_TVBOX_ZY_ENABLED and _tvbox_is_zy_url(u, f))",
        "                and not (_TVBOX_PARSE_ENABLED and _tvbox_is_parse_url(u, f))]",
        "    else:",
        "        keep = [(f, u) for f, u in zip(parts_from, parts_url) if f not in drop]",
        "    if not keep:",
        "        # 全部线路均不可播：严格过滤不保留资源站/需解析线路，置空播放列表。",
        "        item['vod_play_from'] = ''",
        "        item['vod_play_url'] = ''",
        "        return",
        "    if len(keep) == len(parts_from):",
        "        return",
        "    item['vod_play_from'] = '$$$'.join(f for f, _ in keep)",
        "    item['vod_play_url'] = '$$$'.join(u for _, u in keep)",
        "",
        "def _tvbox_apply(cls):",
        "    fn = getattr(cls, 'detailContent', None)",
        "    if fn is None:",
        "        return",
        "    def wrapper(self, *a, _fn=fn, **k):",
        "        return _tvbox_filter_lines(_fn(self, *a, **k), _TVBOX_DROP_LINES)",
        "    setattr(cls, 'detailContent', wrapper)",
        "",
        "_tvbox_apply(Spider)",
        "",
    ])
    return source + "\n" + "\n".join(lines)


def inject_category_filter(
    source: str,
    categories: list[str],
    type_ids: list[str] | None = None,
    filter_values: list[str] | None = None,
    title_keywords: list[str] | None = None,
) -> str:
    """给混合源注入三点成人分类过滤。

    只用于色情内容集中在单一分类的源：
    ① homeContent 去掉该分类；② categoryContent 拒绝该 tid；
    ③ homeVideoContent / searchContent 过滤该分类的资源。
    支持按分类名（如「伦理片」）或隐藏类型 id（如瓜子APP 的 75）。
    """
    marker = CATEGORY_FILTER_MARKER
    if marker in source:
        source = source.split(marker)[0].rstrip("\n")
    block_json = json.dumps(
        [str(c) for c in categories if str(c).strip()], ensure_ascii=False
    )
    id_json = json.dumps(
        [str(x) for x in (type_ids or []) if str(x).strip()], ensure_ascii=False
    )
    value_json = json.dumps(
        [str(x) for x in (filter_values or []) if str(x).strip()], ensure_ascii=False
    )
    title_json = json.dumps(
        [str(x) for x in (title_keywords or []) if str(x).strip()], ensure_ascii=False
    )
    code = """

""" + marker + """
_TVBOX_CAT_BLOCK = """ + block_json + """
_TVBOX_CAT_IDS = """ + id_json + """
_TVBOX_CAT_VALUES = """ + value_json + """
_TVBOX_CAT_TITLES = """ + title_json + """

def _tvbox_cat_hit(value):
    text = str(value or "")
    for name in _TVBOX_CAT_BLOCK:
        if name and name in text:
            return True
    return False

def _tvbox_cat_value_hit(value):
    text = str(value or "")
    return any(v and v in text for v in _TVBOX_CAT_VALUES)

def _tvbox_cat_extend_hit(args, kwargs):
    for value in list(args) + list(kwargs.values()):
        if isinstance(value, dict):
            for item in value.values():
                if _tvbox_cat_value_hit(item):
                    return True
    return False

def _tvbox_cat_text(item):
    if not isinstance(item, dict):
        return ""
    return " ".join(str(item.get(k) or "") for k in ("type_name", "vod_class", "class", "category"))

def _tvbox_cat_title_hit(item):
    if not isinstance(item, dict):
        return False
    text = str(item.get("vod_name") or item.get("name") or "")
    for title in _TVBOX_CAT_TITLES:
        if title and title in text:
            return True
    return False

def _tvbox_cat_item_hit(item):
    if not isinstance(item, dict):
        return False
    if _tvbox_cat_title_hit(item):
        return True
    if _tvbox_cat_hit(_tvbox_cat_text(item)):
        return True
    for key in ("t_id", "d_type", "type_id", "tid"):
        if str(item.get(key) or "") in _TVBOX_CAT_IDS:
            return True
    return False

def _tvbox_cat_filter_raw(result):
    if isinstance(result, dict):
        for key in ("list", "vod"):
            arr = result.get(key)
            if isinstance(arr, list):
                result[key] = [it for it in arr if not _tvbox_cat_item_hit(it)]
    return result

def _tvbox_cat_filter_payload(payload):
    if isinstance(payload, dict) and isinstance(payload.get("list"), list):
        payload["list"] = [it for it in payload["list"] if not _tvbox_cat_item_hit(it)]
    return payload

def _tvbox_cat_strip_filters(obj):
    if isinstance(obj, dict):
        name = obj.get("n") or obj.get("name")
        value = obj.get("v") or obj.get("value")
        if (name and _tvbox_cat_hit(name)) or (value and _tvbox_cat_value_hit(value)):
            return None
        for key in list(obj):
            cleaned = _tvbox_cat_strip_filters(obj[key])
            if cleaned is None:
                obj.pop(key, None)
            else:
                obj[key] = cleaned
    elif isinstance(obj, list):
        obj[:] = [x for x in (_tvbox_cat_strip_filters(i) for i in obj) if x is not None]
    return obj

def _tvbox_install_cat_filter(cls):
    originals = {}
    for name in ("homeContent", "categoryContent", "detailContent", "homeVideoContent", "searchContent"):
        fn = cls.__dict__.get(name)
        if callable(fn):
            originals[name] = fn

    def blocked_ids(spider):
        ids = getattr(spider, "_tvbox_blocked_ids", None)
        if ids is not None:
            return ids
        ids = set(_TVBOX_CAT_IDS)
        fn = originals.get("homeContent")
        if fn:
            try:
                payload = fn(spider, False)
                for c in (payload or {}).get("class") or []:
                    if _tvbox_cat_item_hit(c):
                        ids.add(str((c or {}).get("type_id")))
            except Exception:
                pass
        spider._tvbox_blocked_ids = ids
        return ids

    if "homeContent" in originals:
        def home(self, *a, **kw):
            payload = _tvbox_cat_filter_payload(originals["homeContent"](self, *a, **kw))
            payload = _tvbox_cat_strip_filters(payload)
            if isinstance(payload, dict):
                classes = payload.get("class")
                if isinstance(classes, list):
                    removed = {str((c or {}).get("type_id")) for c in classes if _tvbox_cat_item_hit(c)}
                    payload["class"] = [c for c in classes if not _tvbox_cat_item_hit(c)]
                    filters = payload.get("filters")
                    if isinstance(filters, dict):
                        for tid in removed:
                            filters.pop(tid, None)
            return payload
        setattr(cls, "homeContent", home)

    if "categoryContent" in originals:
        def category(self, tid, *a, **kw):
            if str(tid) in blocked_ids(self) or _tvbox_cat_extend_hit(a, kw):
                pg = kw.get("pg") or (a[0] if a else 1)
                try:
                    pg = int(pg)
                except Exception:
                    pg = 1
                return {"list": [], "page": pg, "pagecount": 1, "limit": 0, "total": 0}
            return _tvbox_cat_filter_payload(originals["categoryContent"](self, tid, *a, **kw))
        setattr(cls, "categoryContent", category)

    if "detailContent" in originals:
        def detail(self, *a, **kw):
            return _tvbox_cat_filter_payload(originals["detailContent"](self, *a, **kw))
        setattr(cls, "detailContent", detail)

    for name in ("homeVideoContent", "searchContent"):
        if name in originals:
            def make(fn):
                def wrapped(self, *a, **kw):
                    return _tvbox_cat_filter_payload(fn(self, *a, **kw))
                return wrapped
            setattr(cls, name, make(originals[name]))

    # MacCMS _api / fetch 返回的原始 list 带分类字段，先过滤再归一化。
    for name in tuple(dir(cls)):
        if not (
            name.endswith("_api")
            or name in ("fetch", "get_data", "request", "api")
        ):
            continue
        fn = cls.__dict__.get(name)
        if not callable(fn):
            continue
        def make_api(fn):
            def wrapped(self, *a, **kw):
                return _tvbox_cat_filter_raw(fn(self, *a, **kw))
            return wrapped
        setattr(cls, name, make_api(fn))

_tvbox_install_cat_filter(Spider)
"""
    return source.rstrip("\n") + code


def write_local_spiders(
    kept: list[ScriptResult],
    config: dict[str, Any],
    quality_map: dict[str, dict[str, Any]],
    script_out: Path,
    write: bool = True,
    prev_low: set[str] | None = None,
    prev_dead: set[str] | None = None,
    managed_scripts: set[str] | None = None,
    protect_scripts: set[str] | None = None,
) -> tuple[dict[str, dict[str, str]], set[str], set[str]]:
    """把保留的源脚本写入本地目录并注入线路过滤。

    返回 (每个源的 {flag: reason}, 本轮低质量 `source::flag` 集合, 本轮疑似不通集合)。
    write=False 时只计算不落盘（dry-run），也不清理旧文件。
    """
    script_out.mkdir(parents=True, exist_ok=True)
    quality_cfg = config.get("quality") or {}
    line_prune_cfg = quality_cfg.get("line_prune") or {}
    enabled = bool(line_prune_cfg.get("enabled"))
    blacklist = {
        str(k): {str(v).strip() for v in (val or [])}
        for k, val in (line_prune_cfg.get("blacklist") or {}).items()
    }
    zs_cfg = quality_cfg.get("resource_station") or {}
    zs_drop_lines = bool(zs_cfg.get("enabled")) and bool(zs_cfg.get("drop_lines"))
    zs_allow = {str(name) for name in (zs_cfg.get("allow") or [])}
    parse_cfg = quality_cfg.get("parse_required") or {}
    parse_drop_lines = bool(parse_cfg.get("enabled")) and bool(parse_cfg.get("drop_lines"))
    parse_allow = {str(name) for name in (parse_cfg.get("allow") or [])}
    prev_low = prev_low or set()
    prev_dead = prev_dead or set()

    kept_files: set[str] = set()
    pruned: dict[str, dict[str, str]] = {}
    new_low: set[str] = set()
    new_dead: set[str] = set()
    for result in kept:
        if not result.source:
            continue
        filename = result.filename
        kept_files.add(filename)
        _q = quality_map.get(filename) or {}
        drops: dict[str, str] = {}
        if enabled:
            auto, _low_flags, dead_flags = line_prune_drops(
                quality_map.get(filename),
                line_prune_cfg,
                source=filename,
                prev_dead=prev_dead,
            )
            new_dead |= {f"{filename}::{f}" for f in dead_flags}
            for flag, reason in auto.items():
                drops.setdefault(flag, reason)
            # 资源站（采集站）线路剔除：混合源剔掉资源站线路、留自有线路。
            # 纯资源站源已在源级被剔（status=resource_station），不会走到这里；
            # 这里再加一道护栏：剔完不能把所有视频线路都删空（保留最优一条）。
            if zs_drop_lines and filename not in zs_allow:
                zs_cls = resource_station.classify_source(
                    _q.get("line_streams") or [],
                    declared_flags=_q.get("declared_flags"),
                    declared_total=int(_q.get("play_from") or 0),
                )
                declared = [
                    str(f).strip()
                    for f in (_q.get("declared_flags") or [])
                    if str(f).strip()
                ]
                # 资源站线路 = 采样识别（CDN/URL 证据）+ 声明线路名识别。
                # 猎手.py 采样 4 条全是资源站，但完整 17 条声明里还有官方线——
                # 只按采样算「剩余」会以为剔完没线路可留，从而放过天堂线路。
                zs_flags = {f for f in zs_cls["z_flags"] if f}
                # 声明名单里按名字识别出的资源站线路（如「站外-量子」「1080资源」）
                # 也要剔除——不管采样有没有采到它们。占位符型脚本（如 dd）采样时
                # 拿不到真实 CDN，但线路名已明确是资源站。名字信号本身即证据，
                # 音频线路名（无损/音质）不会匹配，天然安全。
                zs_flags |= {
                    f for f in declared
                    if resource_station.match_resource_station("", f)
                }
                video_flags = set(declared) or {f for f in zs_cls["video_flags"] if f}
                remaining = video_flags - zs_flags
                if zs_flags and remaining:
                    for flag in sorted(zs_flags):
                        drops.setdefault(flag, "资源站线路")
            # 需解析平台线路剔除（与资源站同一规则）：平台播放页无内置解析器即不可播。
            if parse_drop_lines and filename not in parse_allow:
                pr_entries = _q.get("lines") or _q.get("line_streams") or []
                pr_cls = parse_source.classify_source(
                    pr_entries,
                    declared_flags=_q.get("declared_flags"),
                    declared_total=int(_q.get("play_from") or 0),
                )
                for flag in sorted(set(pr_cls["flags"]) | set(pr_cls["declared_flags"])):
                    drops.setdefault(flag, "需第三方解析")
            # 黑名单剔除：放在资源站之后执行（用户要求的过滤顺序）。
            for flag in blacklist.get(filename, ()):
                drops.setdefault(flag, "手动配置")
            # 不剔空源（通用护栏）：上面三套检查（码率/速度/资源站）各自为政，
            # 可能把同源线路全删空（如猎手.py：暴风/魔都/索尼被码率剔、天堂线路被
            # 资源站剔，4 条全没了）。删空源等于给 TVBox 一个打不开的空源，比留一条
            # 低质线路更差。故全部命中时优先保留最优**自有线路**（严格过滤：资源站
            # 线路是低质源，不该被优先留）；确实只剩资源站线路时兜底保留最优一条。
            # 「所有线路都是资源站」的纯聚合源已在源级被剔（status=resource_station），
            # 不会走到这里。
            entries_all = (quality_map.get(filename) or {}).get("line_streams") or []
            declared_all = [
                str(f).strip()
                for f in ((quality_map.get(filename) or {}).get("declared_flags") or [])
                if str(f).strip()
            ]
            # 用完整声明线路名判断「是否全被剔」：猎手采样 4 条全被剔，但完整
            # 17 条里还有官方线，不该触发兜底保留资源站线路。
            all_flags = set(declared_all) or {
                str(e.get("flag") or "").strip()
                for e in entries_all
                if str(e.get("flag") or "").strip()
            }
            if all_flags and all(f in drops for f in all_flags):
                zs_flags_now = {
                    str(e.get("flag") or "").strip()
                    for e in entries_all
                    if str(e.get("flag") or "").strip()
                    and resource_station.match_resource_station(
                        str(e.get("url") or ""), str(e.get("flag") or "")
                    )
                }

                def _best(pool: list[dict[str, Any]]) -> str:
                    if not pool:
                        return ""
                    return str(
                        max(
                            pool,
                            key=lambda e: (
                                int(
                                    (e.get("stream") or {}).get("status") or 0
                                ) < 400,
                                int(
                                    (e.get("stream") or {}).get("bitrate_kbps") or 0
                                ),
                            ),
                        ).get("flag")
                        or ""
                    ).strip()

                own_pool = [
                    e for e in entries_all
                    if str(e.get("flag") or "").strip() not in zs_flags_now
                ]
                zs_pool = [
                    e for e in entries_all if str(e.get("flag") or "").strip() in zs_flags_now
                ]
                best_flag = _best(own_pool) or _best(zs_pool)
                if best_flag in drops:
                    reason = drops.pop(best_flag)
                    new_low.discard(f"{filename}::{best_flag}")
                    origin = "自有线路" if own_pool else "资源站线路（兜底）"
                    print(
                        f"    {filename}: 线路全被剔（{reason}），"
                        f"保留最优{origin} {best_flag}（不剔空源）"
                    )
        pruned[filename] = drops
        # 检测到 4xx/5xx 但未自动剔除的线路（单集 token 可能过期，不代表整条线路死），
        # 列出来提示用户确认；确认死了再加进 line_prune.blacklist。
        dead_candidates: list[str] = []
        for entry in (quality_map.get(filename) or {}).get("line_streams") or []:
            stream = entry.get("stream") or {}
            flag = str(entry.get("flag") or "").strip()
            status = int(stream.get("status") or 0)
            if flag and status >= 400 and flag not in drops:
                dead_candidates.append(f"{flag}(HTTP {status})")
        if dead_candidates:
            print(
                f"    {filename}: 疑似不通线路（未自动剔除）: "
                + "、".join(dead_candidates)
            )
        if write:
            # 运行时签名一律内联：采样只测前 4 条且可能挑到不同影片（如成人探针片
            # 只有 1 条线路），静态名单挡不住上游动态返回的线路名。资源站 CDN host
            # 与平台播放页域名固定，按 URL/线路名实时判定可覆盖未采样到的线路。
            # 音频/自有线路不会命中这些签名，天然豁免。
            text = inject_line_filter(
                result.source,
                sorted(drops),
                zy_sigs=resource_station.runtime_url_signatures(),
                parse_sigs=parse_source.runtime_signatures(),
            )
            # 成人分类过滤：只给上一步判定为「固定分类混合源」且保留下来的源注入。
            q = quality_map.get(result.filename) or quality_map.get(Path(result.filename).name) or {}
            if q.get("category_filter"):
                cat_blocks = [
                    str(x) for x in (q.get("category_filter_names") or []) if str(x).strip()
                ]
                if cat_blocks:
                    type_ids = [str(x) for x in (q.get("category_filter_ids") or [])]
                    filter_values = [
                        str(x) for x in (q.get("category_filter_values") or []) if str(x).strip()
                    ]
                    title_keywords = [
                        str(x) for x in (q.get("category_filter_title_keywords") or []) if str(x).strip()
                    ]
                    text = inject_category_filter(text, cat_blocks, type_ids, filter_values, title_keywords)
                    label = "、".join(filter_values or type_ids or cat_blocks)
                    if title_keywords:
                        label += " / 片名: " + "、".join(title_keywords)
                    print(f"    {filename}: 注入成人分类过滤（{label}）")
            # 冒烟检查：注入后必须是合法 Python（两种注入都是运行时包装，不应破坏语法）。
            try:
                compile(text, filename, "exec")
            except SyntaxError as exc:  # noqa: PERF203
                print(
                    f"    !! {filename}: 注入线路过滤后语法错误（脚本已写入，请人工检查）: {exc}",
                    file=sys.stderr,
                )
            (script_out / filename).parent.mkdir(parents=True, exist_ok=True)
            (script_out / filename).write_text(text, encoding="utf-8", newline="")

    if not write:
        return pruned, new_low, new_dead

    # 清理上一轮生成、这轮已不再保留的本地脚本。删两类：
    # ① 上游脚本（managed_scripts，无论是否带标记——被质量剔的源要清掉）
    # ② 带托管标记的旧文件（上游已下线但本地遗留、带标记的）
    preserve_names = {str(x) for x in (config.get("preserve_sites") or [])}
    for old in script_out.rglob("*.py"):
        rel = old.relative_to(script_out).as_posix()
        # 手动保留的自定义站点和基础模块即使本轮没被验证也不能删。
        if rel in kept_files or rel in (protect_scripts or set()) or Path(rel).name in preserve_names:
            continue
        try:
            content = old.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if rel in (managed_scripts or set()) or LINE_FILTER_MARKER in content:
            try:
                old.unlink()
            except OSError:
                pass
    return pruned, new_low, new_dead


def write_json(path: Path, data: Any, newline: str = "\n") -> None:
    text = json.dumps(data, ensure_ascii=False, indent=4) + "\n"
    if newline == "\r\n":
        text = text.replace("\n", "\r\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="")
    os.replace(temporary, path)


SITE_NAME_STRIP_TOKENS = (
    "分享者", "分享", "官方", "快看", "app", "tv", "影视", "影院",
    "视频", "短剧", "剧场", "看看", "播放", "在线", "4k", "高清",
)
GENERIC_SITE_NAMES = frozenset(
    {"", "首页", "分类", "电影", "电视剧", "综艺", "动漫", "短剧",
     "全部", "最新", "推荐", "搜索", "m3u8", ".m3u8"}
)
IGNORE_DEDUPE_HOSTS = frozenset(
    {"bilibili.com", "cctv.com", "cntv.cn", "7bbffvip.com", "baidu.com",
     "qq.com", "weibo.com", "github.com", "raw.githubusercontent.com",
     "127.0.0.1", "localhost"}
)
STORAGE_HOST_SUFFIXES = (
    "myqcloud.com", "aliyuncs.com", "githubusercontent.com",
    "jsdelivr.net", "cloudfront.net",
)


def normalize_site_name(name: str) -> str:
    """归一化站点名：去通用前缀/后缀/标点/尾部数字，折叠重复片段。"""
    s = str(name or "").strip().lower()
    s = re.sub(r"[\s\(\)（）\[\]【】·\-_.,，。!！?？:：]+", "", s)
    for token in SITE_NAME_STRIP_TOKENS:
        s = s.replace(token, "")
    s = re.sub(r"\d+$", "", s)
    for _ in range(3):
        n = len(s)
        if n >= 4 and n % 2 == 0 and s[: n // 2] * 2 == s:
            s = s[: n // 2]
        elif n >= 6 and n % 3 == 0 and s[: n // 3] * 3 == s:
            s = s[: n // 3]
        else:
            break
    return s


def names_equivalent(a: str, b: str) -> bool:
    """两个归一化名称是否等价（相同，或仅差一个常见前后缀字）。"""
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    return len(shorter) >= 2 and shorter in longer and len(longer) - len(shorter) <= 1


def declared_site_names(source: str) -> list[str]:
    """从脚本源码提取 getName()/self.name 声明的站点名，过滤泛化词/域名。"""
    text = str(source or "").split(LINE_FILTER_MARKER)[0]
    names: list[str] = []
    for match in re.finditer(r"def\s+getName\s*\([^)]*\)\s*:(.{0,400})", text, re.S):
        names += re.findall(r"return\s*[\"']([^\"']{1,40})[\"']", match.group(1))
    names += re.findall(
        r"self\.(?:name|siteName|site_name)\s*=\s*[\"']([^\"']{1,40})[\"']",
        text,
    )
    out: list[str] = []
    for name in names:
        value = name.strip()
        low = value.lower()
        if low in GENERIC_SITE_NAMES or value.startswith(".") or low.endswith(".m3u8"):
            continue
        if re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$", low):
            continue
        if value not in out:
            out.append(value)
    return out


def site_identity_names(entry_name: str, source: str) -> list[str]:
    out: list[str] = []
    for value in [entry_name, *declared_site_names(source)]:
        norm = normalize_site_name(value)
        if norm and norm not in out:
            out.append(norm)
    return out


def site_primary_host_key(hosts: list[str]) -> str:
    """单主域站点用主域去重；多主域聚合源跳过，避免误伤聚合源。"""
    if len(hosts) != 1:
        return ""
    try:
        hostname = (urllib.parse.urlsplit(hosts[0]).hostname or "").lower().strip(".")
    except ValueError:
        return ""
    if not hostname:
        return ""
    if hostname.endswith(STORAGE_HOST_SUFFIXES):
        return hostname
    parts = hostname.split(".")
    key = ".".join(parts[-2:]) if len(parts) >= 2 else hostname
    return "" if key in IGNORE_DEDUPE_HOSTS else key


def dedupe_entries(
    results: list[ScriptResult],
    preserved_names: set[str],
    config: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[ScriptResult]]:
    excluded_scripts = set(config.get("exclude_scripts") or [])
    excluded_names = set(config.get("exclude_names") or [])
    candidates = [
        result
        for result in results
        if result.status == "valid" and result.entry is not None
    ]

    def preference(result: ScriptResult) -> tuple[Any, ...]:
        stem_norm = normalize_site_name(Path(result.filename).stem)
        declared = [
            normalize_site_name(n)
            for n in declared_site_names(result.source)
            if normalize_site_name(n)
        ]
        # 声明名与文件名一致/近似时优先保留（避免保留改名的残次副本）。
        consistent = 0 if (
            not declared or any(names_equivalent(n, stem_norm) for n in declared)
        ) else 1
        # 同一站点有多个版本时，明显更完整的实现优先（如 dd.py vs 精简版多多影视.py）。
        size = len(result.source or "")
        size_tier = 0 if size >= 30000 else 1 if size >= 20000 else 2 if size >= 12000 else 3
        return (
            "🍀" in result.filename,
            size_tier,
            consistent,
            len(result.filename),
            result.filename,
        )

    # 同名脚本优先保留不带广告后缀、文件名更短的那个。
    candidates.sort(key=preference)

    seen_names = set(preserved_names)
    # 已按成人内容剔除的源，其同源/近重复站点也按成人源剔除，避免换个名字又回到接口。
    blocked_identity: list[tuple[str, str]] = []
    blocked_hosts: dict[str, str] = {}
    for result in results:
        if result.status != "excluded_adult":
            continue
        for norm in site_identity_names(result.name, result.source):
            blocked_identity.append((norm, result.name))
        host_key = site_primary_host_key(result.hosts)
        if host_key and host_key not in blocked_hosts:
            blocked_hosts[host_key] = result.name
    seen_identity: list[tuple[str, str]] = [
        (normalize_site_name(name), name)
        for name in preserved_names
        if normalize_site_name(name)
    ]
    seen_hosts: dict[str, str] = {}
    seen_fingerprints: dict[str, str] = {}
    entries: list[dict[str, Any]] = []
    skipped: list[ScriptResult] = []
    for result in candidates:
        assert result.entry is not None
        name = result.entry["name"]
        if result.filename in excluded_scripts or name in excluded_names:
            result.status = "excluded"
            result.error = "配置排除"
            skipped.append(result)
            continue
        if name in seen_names:
            result.status = "duplicate"
            result.error = "同名站点已存在"
            skipped.append(result)
            continue
        identity = site_identity_names(name, result.source)
        host_key = site_primary_host_key(result.hosts)
        blocked_by = ""
        for norm in identity:
            for blocked_norm, blocked_label in blocked_identity:
                if names_equivalent(norm, blocked_norm):
                    blocked_by = blocked_label
                    break
            if blocked_by:
                break
        if not blocked_by and host_key and host_key in blocked_hosts:
            blocked_by = blocked_hosts[host_key]
        if blocked_by:
            result.status = "excluded_adult"
            result.error = f"成人内容: 同源站点 {blocked_by} 已剔除"
            skipped.append(result)
            continue
        dup_of = ""
        for norm in identity:
            for seen_norm, seen_label in seen_identity:
                if names_equivalent(norm, seen_norm):
                    dup_of = seen_label
                    break
            if dup_of:
                break
        host_key = site_primary_host_key(result.hosts)
        if not dup_of and host_key and host_key in seen_hosts:
            dup_of = seen_hosts[host_key]
        if dup_of:
            result.status = "duplicate"
            result.error = f"与 {dup_of} 站点重复（名称/主域相同）"
            skipped.append(result)
            continue
        if result.fingerprint:
            twin = seen_fingerprints.get(result.fingerprint)
            if twin:
                result.status = "duplicate"
                result.error = f"与 {twin} 代码内容相同"
                skipped.append(result)
                continue
            seen_fingerprints[result.fingerprint] = result.filename
        seen_names.add(name)
        for norm in identity:
            if norm and not any(norm == s for s, _ in seen_identity):
                seen_identity.append((norm, name))
        if host_key and host_key not in seen_hosts:
            seen_hosts[host_key] = name
        entries.append(result.entry)

    entries.sort(key=lambda entry: entry["name"])
    return entries, skipped


# 过滤源.json：把本轮所有没进入 接口.json 的源单独记一份，成人源排最前。
FILTER_CATEGORIES: dict[str, str] = {
    "excluded_adult": "成人内容",
    "functional_fail": "功能校验失败",
    "resource_station": "资源站聚合",
    "parse_required": "需解析/无可用线路",
    "excluded": "配置排除",
    "duplicate": "重复脚本",
    "invalid": "站点不可达",
    "no_host": "未找到 host",
    "skipped": "非 TVBox 脚本",
    "download_failed": "下载失败",
}
FILTER_CATEGORY_ORDER = [
    "成人内容", "功能校验失败", "资源站聚合", "需解析/无可用线路",
    "配置排除", "重复脚本", "站点不可达", "未找到 host",
    "非 TVBox 脚本", "下载失败",
]
# 所有没进入 接口.json 的源都写入 过滤源.json（含不可达/无 host/跳过等）。
FILTER_LISTED_STATUSES = {
    "excluded_adult", "functional_fail", "resource_station",
    "parse_required", "excluded", "duplicate",
    "invalid", "no_host", "skipped", "download_failed",
}


def build_filtered_sources(
    config: dict[str, Any],
    filenames: dict[str, int],
    base: dict[str, Any],
    results: list[ScriptResult],
) -> dict[str, Any]:
    """生成符合 TVBox 配置规范的过滤源清单。

    顶层字段（wallpaper/lives/doh/rules/ads/hosts/ijk 等）照抄接口配置，
    sites 里放本轮所有没进入接口的源（含不可达/无 host/跳过等）；站点条目只保留
    TVBox 标准字段 key/name/type/api，并按 key/name/api/脚本内容指纹去重，
    同时排除已在接口.json 中出现的站点。成人源排最前。
    """
    base_sites = [
        site for site in (base.get("sites") or []) if isinstance(site, dict)
    ]
    seen_keys = {
        str(site["key"]) for site in base_sites if site.get("key") not in (None, "")
    }
    seen_names = {
        re.sub(r"\s+", "", str(site["name"])).casefold()
        for site in base_sites
        if site.get("name") not in (None, "")
    }
    seen_apis = {
        str(site["api"]).casefold()
        for site in base_sites
        if site.get("api") not in (None, "")
    }
    seen_fingerprints: set[str] = set()

    priority = {
        name: index for index, name in enumerate(FILTER_CATEGORY_ORDER)
    }
    candidates: list[tuple[dict[str, Any], ScriptResult, str]] = []
    for result in results:
        if result.status not in FILTER_LISTED_STATUSES:
            continue
        category = FILTER_CATEGORIES.get(result.status, result.status)
        site = build_entry(config, result.filename, filenames.get(result.filename, 0))
        candidates.append((site, result, category))
    candidates.sort(
        key=lambda item: (
            priority.get(item[2], len(priority)),
            str(item[0]["name"]),
            str(item[0]["key"]),
        )
    )

    sites: list[dict[str, Any]] = []
    for site, result, _category in candidates:
        key = str(site.get("key") or "")
        norm_name = re.sub(r"\s+", "", str(site.get("name") or "")).casefold()
        api = str(site.get("api") or "").casefold()
        fingerprint = result.fingerprint or ""
        if key in seen_keys or norm_name in seen_names or api in seen_apis:
            continue
        if fingerprint and fingerprint in seen_fingerprints:
            continue
        seen_keys.add(key)
        seen_names.add(norm_name)
        seen_apis.add(api)
        if fingerprint:
            seen_fingerprints.add(fingerprint)
        sites.append(site)
    # 保持与接口.json 相同的顶层字段和顺序，只替换 sites。
    data: dict[str, Any] = {}
    for key, value in base.items():
        data["sites" if key == "sites" else key] = sites if key == "sites" else value
    data.setdefault("sites", sites)
    return data


def build_report(
    config: dict[str, Any],
    filenames: list[str],
    results: list[ScriptResult],
    checks: dict[str, ProbeResult],
    preserved: list[Any],
    removed: list[Any],
    entries: list[dict[str, Any]],
    output: Path,
) -> dict[str, Any]:
    counts = Counter(result.status for result in results)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "upstream": upstream_list(config),
        "output": str(output),
        "summary": {
            "upstream_scripts": len(filenames),
            "preserved_sites": len(preserved),
            "removed_http_sites": len(removed),
            "generated_sites": len(entries),
            "valid": counts.get("valid", 0),
            "invalid": counts.get("invalid", 0),
            "no_host": counts.get("no_host", 0),
            "download_failed": counts.get("download_failed", 0),
            "skipped": counts.get("skipped", 0),
            "duplicate": counts.get("duplicate", 0),
            "excluded": counts.get("excluded", 0),
            "excluded_adult": counts.get("excluded_adult", 0),
            "functional_fail": counts.get("functional_fail", 0),
            "resource_station": counts.get("resource_station", 0),
            "parse_required": counts.get("parse_required", 0),
            "with_quality": sum(1 for result in results if result.quality),
        },
        "host_checks": {
            origin: {
                "ok": check.ok,
                "status": check.status,
                "url": check.url,
                "error": check.error,
            }
            for origin, check in sorted(checks.items())
        },
        "scripts": [
            {
                "file": result.filename,
                "name": result.name,
                "status": result.status,
                "tier": result.tier,
                "hosts": result.hosts,
                "checked_host": result.checked_host,
                "http_status": result.http_status,
                "error": result.error,
                "api": result.entry["api"] if result.entry else None,
                "quality": result.quality,
            }
            for result in sorted(results, key=lambda item: item.filename)
        ],
    }


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="同步上游 py 脚本并生成 接口.json")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="配置文件")
    parser.add_argument(
        "--source-dir", help="使用本地 py 目录（不下载），便于调试"
    )
    parser.add_argument("--output", help="输出 JSON 路径")
    parser.add_argument("--report", help="校验报告路径")
    parser.add_argument("--history", help="两振出局历史文件路径（默认 reports/history.json）")
    parser.add_argument("--dry-run", action="store_true", help="只校验，不写 接口.json")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 个脚本")
    parser.add_argument("--no-report", action="store_true", help="不写校验报告")
    parser.add_argument("--force", action="store_true", help="跳过可用站点骤降保护")
    parser.add_argument(
        "--functional-report",
        help="functional_check.py 生成的报告，用于给站点打功能评分",
    )
    parser.add_argument("--verbose", action="store_true", help="输出更多日志")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    args = parse_args(argv)
    config = load_config(Path(args.config))
    source_dir = Path(args.source_dir).resolve() if args.source_dir else None
    output = (
        Path(args.output).resolve()
        if args.output
        else (ROOT / str(config["output"])).resolve()
    )
    report_path = (
        Path(args.report).resolve()
        if args.report
        else (ROOT / "reports" / "validation-report.json").resolve()
    )
    history_path = (
        Path(args.history).resolve()
        if args.history
        else (ROOT / "reports" / "history.json").resolve()
    )
    history = load_history(history_path)
    history_streaks: dict[str, str] = {}
    history_statuses: dict[str, str] = {}
    prev_line_low = set(str(k) for k, v in (history.get("line_low") or {}).items() if v)
    prev_line_dead = set(str(k) for k, v in (history.get("line_dead") or {}).items() if v)

    existing, newline = load_existing(output)
    sites = existing.get("sites")
    if not isinstance(sites, list):
        sites = []
    preserved, removed = split_sites(sites, config)
    preserved_names = {
        str(site.get("name"))
        for site in preserved
        if isinstance(site, dict) and site.get("name")
    }

    print("=" * 60)
    print(f"输出文件: {output}")
    print(f"保留站点: {len(preserved)}，待替换 http 站点: {len(removed)}")

    token = get_github_token()
    try:
        filenames = get_upstream_filenames(config, source_dir, token)
    except Exception as exc:  # noqa: BLE001
        print(f"获取上游文件列表失败: {exc}", file=sys.stderr)
        return 1
    if args.limit > 0:
        filenames = dict(list(filenames.items())[: args.limit])
    if not filenames:
        print("上游没有找到 .py 文件，保留原 接口.json", file=sys.stderr)
        return 1
    print(f"上游脚本: {len(filenames)}")

    results: list[ScriptResult] = []
    download_workers = int(config["request"]["download_workers"])
    max_hosts = int(config["request"]["max_hosts_per_script"])
    max_fallback = int(config["request"]["max_fallback_hosts"])
    filters = config.get("filters") or {}
    require_spider = bool(filters.get("require_spider_class", True))
    dedupe_by_content = bool(filters.get("dedupe_identical_scripts", True))

    def process(filename: str) -> ScriptResult:
        name = sanitize_name(filename)
        src = filenames.get(filename, 0)
        try:
            source, source_url = download_script(config, filename, source_dir, src)
        except Exception as exc:  # noqa: BLE001
            return ScriptResult(
                filename, name, "download_failed", error=f"{type(exc).__name__}: {exc}"
            )
        if is_error_page(source):
            return ScriptResult(
                filename, name, "skipped", error=f"错误页/HTML: {source_url}"
            )
        if require_spider and not has_spider_class(source):
            return ScriptResult(
                filename, name, "skipped", error="缺少 class Spider，不是 TVBox py 源"
            )
        fingerprint = source_fingerprint(source) if dedupe_by_content else ""
        hosts, tier = extract_hosts(source, max_hosts, max_fallback)
        if not hosts:
            return ScriptResult(
                filename, name, "no_host", tier=tier, fingerprint=fingerprint
            )
        return ScriptResult(
            filename,
            name,
            "pending",
            hosts=hosts,
            tier=tier,
            fingerprint=fingerprint,
            source=source,
        )

    action = "读取" if args.source_dir else "下载"
    print(f"开始{action}并解析脚本（并发 {download_workers}）...")
    with ThreadPoolExecutor(max_workers=download_workers) as executor:
        futures = {executor.submit(process, filename): filename for filename in filenames}
        for index, future in enumerate(as_completed(futures), 1):
            filename = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:  # noqa: BLE001
                results.append(
                    ScriptResult(
                        filename,
                        sanitize_name(filename),
                        "download_failed",
                        error=repr(exc),
                    )
                )
            if index % 25 == 0 or index == len(futures):
                print(f"  已处理 {index}/{len(futures)}")

    # 功能报告：现在既用于质量门槛，也用于替代 host 校验——功能三方法全通
    # 必然 host 可达，无需再探测一遍（用户要求：只留功能门槛+资源站+成人）。
    quality_map: dict[str, dict[str, Any]] = {}
    functional_cfg = config.get("functional") or {}
    quality_path: Path | None = None
    if args.functional_report:
        quality_path = Path(args.functional_report).resolve()
    elif functional_cfg.get("enabled"):
        quality_path = (
            ROOT / str(functional_cfg.get("report") or "reports/functional-report.json")
        ).resolve()
    if quality_path is not None and quality_path.exists():
        quality_map = load_functional_report(quality_path)
        print(f"功能校验报告: {quality_path}（{len(quality_map)} 条）")

    def _quality_for(name: str) -> dict[str, Any] | None:
        return quality_map.get(name) or quality_map.get(Path(name).name)

    # 跳过 host 探测：功能报告存在时，functional_ok=True 的源直接判 valid；
    # 报告里没有的源（未测功能）才退回 host 校验兜底，避免误剔。
    skip_host = bool(quality_map) and bool(
        (config.get("verification") or {}).get("skip_host_when_functional", True)
    )
    checks: dict[str, ProbeResult] = {}
    if not skip_host:
        all_hosts = [host for result in results for host in result.hosts]
        checks = validate_hosts(all_hosts, config)

    for result in results:
        if result.status != "pending":
            continue
        q = _quality_for(result.filename)
        if skip_host and q is not None and q.get("functional_ok") is True:
            # 功能三方法全通 = host 可达，无需重复探测。
            result.status = "valid"
            result.checked_host = (q.get("lines") or [{}])[0].get("url", "")[:200]
            result.http_status = 200
            result.entry = build_entry(config, result.filename, filenames.get(result.filename, 0))
            continue
        hits = [
            (host, checks[host])
            for host in result.hosts
            if host in checks and checks[host].ok
        ]
        if hits:
            result.status = "valid"
            result.checked_host, result.http_status = hits[0][0], hits[0][1].status
            result.entry = build_entry(config, result.filename, filenames.get(result.filename, 0))
        else:
            result.status = "invalid"
            reasons = []
            for host in result.hosts:
                check = checks.get(host)
                if check is None:
                    reasons.append(f"{host} -> 未校验")
                elif check.status is not None:
                    reasons.append(f"{host} -> HTTP {check.status}")
                else:
                    reasons.append(f"{host} -> {check.error}")
            result.error = "; ".join(reasons)
    if quality_map:
        quality_cfg = config.get("quality") or {}
        filter_cfg = config.get("filters") or {}
        exclude_adult = bool(filter_cfg.get("exclude_adult", True))
        # 色情分类词表：优先用 AI 从全量脚本分类名提取的外部词表文件，
        # config.filters.adult_keywords 可覆盖（为空则用词表）。
        adult_terms_path = ROOT / "scripts" / "adult_categories.txt"
        ai_adult_terms: tuple[str, ...] = ()
        if adult_terms_path.exists():
            ai_adult_terms = tuple(
                line.strip()
                for line in adult_terms_path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")
            )
        adult_keywords = tuple(filter_cfg.get("adult_keywords") or ai_adult_terms)
        porn_titles_path = ROOT / "scripts" / "porn_titles.txt"
        porn_titles: tuple[str, ...] = ()
        if porn_titles_path.exists():
            porn_titles = tuple(
                line.strip()
                for line in porn_titles_path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")
            )
        adult_title_keywords = tuple(
            filter_cfg.get("adult_title_keywords") or ADULT_TITLE_KEYWORDS
        )
        adult_probes = tuple(
            str(k) for k in (functional_cfg.get("adult_probe_keywords") or []) if str(k).strip()
        )
        adult_allow = {str(name) for name in (filter_cfg.get("adult_allow") or [])}
        adult_sources = {
            str(name).lower() for name in (filter_cfg.get("adult_sources") or [])
        }
        # 资源站（采集站）线路过滤：资源站线路基本是低质源，严格过滤剔除。
        zs_cfg = quality_cfg.get("resource_station") or {}
        zs_enabled = bool(zs_cfg.get("enabled"))
        zs_drop_pure = bool(zs_cfg.get("drop_pure_source"))
        zs_drop_lines = bool(zs_cfg.get("drop_lines"))
        zs_allow = {str(name) for name in (zs_cfg.get("allow") or [])}
        # 需解析平台线路：平台播放页需第三方解析器，无解析器即不可播。
        parse_cfg = quality_cfg.get("parse_required") or {}
        parse_enabled = bool(parse_cfg.get("enabled"))
        parse_allow = {str(name) for name in (parse_cfg.get("allow") or [])}
        line_blacklist = {
            str(k): {str(v).strip() for v in (val or [])}
            for k, val in ((quality_cfg.get("line_prune") or {}).get("blacklist") or {}).items()
        }
        adult_hits: list[tuple[str, list[str]]] = []
        for result in results:
            quality = quality_map.get(result.filename)
            if quality is None:
                # functional_report 的 file 是 basename（script.name），子目录源
                # （如 app/xxx.py）用完整路径匹配不到，按 basename 兜底。
                quality = quality_map.get(Path(result.filename).name)
            if quality is None:
                continue
            result.quality = quality
            hits = detect_adult(
                quality, adult_keywords, adult_title_keywords, adult_probes
            )
            if hits:
                quality["adult_hits"] = hits
                adult_hits.append((result.filename, hits))
            if result.status != "valid":
                continue
            # 三方法硬门槛：searchContent+detailContent+playerContent 任一失败 = 源废。
            # functional_ok 由 _spider_runner 写入（True=三方法全通）。旧报告无该字段
            # 视为通过（None 不误剔）；新报告有则必须为 True，否则剔除。
            if quality.get("functional_ok") is False:
                result.status = "functional_fail"
                result.error = (
                    f"功能门槛未过: search={quality.get('search_ok')} "
                    f"detail={quality.get('detail_ok')} play={quality.get('play_ok')}"
                )
                continue
            # 内置解析线路剔除：parse=1 的线路依赖 TVBox 内置解析器（腾讯/芒果/
            # 优酷等官方平台给的是网页 URL）。用户的 TVBox 未配置内置解析，这类
            # 线路完全无法播放。若一个源所有线路都是 parse=1 → 整源剔除。
            parsed_lines = quality.get("lines") or []
            if parsed_lines and all(
                int(l.get("parse") or 0) == 1 for l in parsed_lines
            ):
                result.status = "parse_required"
                result.error = (
                    f"所有线路需内置解析({len(parsed_lines)}条)，环境无内置解析器无法播放"
                )
                continue
            # 资源站（采集站）线路过滤：项目定位是「剔除低质源」，资源站线路
            # 内容来自第三方采集站聚合，质量不可控（转码/压缩/失效），基本是低质源。
            # 纯资源站源（所有视频线路都是资源站）→ 整源剔除；混合源 → 只剔资源站线路。
            if zs_enabled and result.status == "valid" and result.filename not in zs_allow:
                zs_cls = resource_station.classify_source(
                    quality.get("line_streams") or [],
                    declared_flags=quality.get("declared_flags"),
                    declared_total=int(quality.get("play_from") or 0),
                )
                quality["resource_station"] = zs_cls
                if zs_drop_pure and zs_cls["pure"]:
                    result.status = "resource_station"
                    if zs_cls["n_declared"]:
                        # 有声明线路名单时按「全部声明线路」口径说明原因。
                        shown = (
                            f"{zs_cls['n_declared_z']}/{zs_cls['n_declared']} 条声明线路"
                        )
                    else:
                        shown = (
                            f"{zs_cls['n_z']}/{zs_cls['n_video']} 条采样线路"
                        )
                    result.error = (
                        f"资源站聚合源（{shown}全是资源站："
                        f"{'、'.join(zs_cls['z_flags'][:6])}）"
                    )
            # 需解析平台线路（与资源站同一规则）。
            pr_cls = None
            if parse_enabled and result.status == "valid" and result.filename not in parse_allow:
                pr_entries = quality.get("lines") or quality.get("line_streams") or []
                pr_cls = parse_source.classify_source(
                    pr_entries,
                    declared_flags=quality.get("declared_flags"),
                    declared_total=int(quality.get("play_from") or 0),
                )
                quality["parse_required_lines"] = pr_cls
            # 剔空检测：资源站 + 需解析 + 手动黑名单覆盖全部线路 → 整源无可用线路，
            # 做成源级规则（和纯资源站/纯需解析一样），避免留下一个空白源。
            if result.status == "valid":
                declared_all = [
                    str(f).strip()
                    for f in (quality.get("declared_flags") or [])
                    if str(f).strip()
                ]
                sampled_all = [
                    str(e.get("flag") or "").strip()
                    for e in (quality.get("lines") or quality.get("line_streams") or [])
                    if str(e.get("flag") or "").strip()
                ]
                all_flags = declared_all or sampled_all
                unplayable: set[str] = set()
                zs_now = quality.get("resource_station") or {}
                unplayable |= {str(f).strip() for f in (zs_now.get("z_flags") or [])}
                unplayable |= {
                    f for f in declared_all if resource_station.match_resource_station("", f)
                }
                if pr_cls:
                    unplayable |= set(pr_cls["flags"]) | set(pr_cls["declared_flags"])
                unplayable |= line_blacklist.get(result.filename, set())
                if all_flags and unplayable.issuperset(set(all_flags)):
                    result.status = "parse_required"
                    result.error = (
                        "所有线路均不可播（资源站/需第三方解析/黑名单）: "
                        + "、".join(sorted(all_flags)[:6])
                    )
                    print(f"    {result.filename}: {result.error}")
            # 成人过滤：放在功能→资源站之后执行（用户要求的过滤顺序）。
            # 多道门槛：分类命中 >=2 → 纯色情源剔脚本；只命中 1 → 混合源进第二道；
            # 色情关键词搜不到色情片 → 通过；色情片来自同一分类 → 保留源并过滤该分类；
            # 来自不同分类 → 剔脚本。
            if not quality.get("adult_filter_hits"):
                filter_hits = source_adult_filter_hits(result.source)
                if filter_hits:
                    quality["adult_filter_hits"] = filter_hits
                    options = source_adult_filter_options(result.source)
                    quality["adult_filter_values"] = [v for _, v in options if v]
                    quality["adult_filter_names"] = [n for n, _ in options]
            cat_cfg = filters.get("category_filter") or {}
            if cat_cfg.get("enabled", True):
                gate, gate_types = adult_gate(quality, adult_keywords, porn_titles)
            else:
                gate, gate_types = ("clean", [])
            blacklist_hit = Path(result.filename).name.lower() in adult_sources
            if (
                (gate in ("pure", "mixed_spread") or blacklist_hit)
                and exclude_adult
                and result.status == "valid"
                and result.filename not in adult_allow
            ):
                result.status = "excluded_adult"
                gate_reason = {
                    "pure": "纯色情源（成人分类/探针色情片占比高）",
                    "mixed_spread": "混合色情源（色情片跨分类/普通搜索直出色情片）",
                }.get(gate, "成人源黑名单")
                filter_hits = [
                    str(x) for x in (quality.get("adult_filter_hits") or []) if str(x).strip()
                ]
                if gate_reason == "混合色情源（色情片跨分类/普通搜索直出色情片）" and filter_hits:
                    gate_reason = "含成人筛选分类: " + "、".join(filter_hits[:5])
                reason = "、".join(hits[:5]) if hits else gate_reason
                result.error = "成人内容: " + reason
                if not hits:
                    adult_hits.append((result.filename, [gate_reason]))
                quality["adult_verdict"] = gate if gate != "clean" else "blacklist"
            elif gate == "mixed_fixed" and result.status == "valid":
                quality["adult_verdict"] = gate
                quality["category_filter"] = True
                quality["category_filter_names"] = gate_types
                quality["category_filter_ids"] = [
                    t for t in gate_types if t.isdigit()
                ]
                quality["category_filter_values"] = [
                    str(x) for x in (quality.get("adult_filter_values") or []) if str(x).strip()
                ]
                quality["category_filter_title_keywords"] = [
                    str(x) for x in (quality.get("category_filter_title_keywords") or []) if str(x).strip()
                ]
        scores = Counter(
            int(result.quality.get("score") or 0)
            for result in results
            if result.quality and result.status == "valid"
        )
        print(
            "功能评分（有效站点）: "
            f"3分 {scores.get(3, 0)}，2分 {scores.get(2, 0)}，"
            f"1分 {scores.get(1, 0)}，0分 {scores.get(0, 0)}"
        )
        if adult_hits:
            print(
                f"成人内容: 命中 {len(adult_hits)} 个"
                + ("（已剔除）" if exclude_adult else "（仅标记，未剔除）")
            )
            for filename, hits in adult_hits[:10]:
                print(f"  - {filename}: {'、'.join(hits[:5])}")
        if zs_enabled:
            zs_dropped = [
                result for result in results if result.status == "resource_station"
            ]
            if zs_dropped:
                print(
                    f"资源站过滤: 剔除 {len(zs_dropped)} 个"
                    "（所有视频线路都是资源站/采集站聚合线路，基本是低质源）"
                )
                for result in zs_dropped[:20]:
                    print(f"  - {result.filename}: {result.error}")

    # 源级剔除立即生效，不留两振缓冲。
    if not args.dry_run:
        history_streaks, history_statuses = apply_two_strike(results, history)
        removed = [result for result in results if getattr(result, "strike", 0)]
        if removed:
            print(
                "源级剔除（立即生效）: "
                + "、".join(
                    f"{result.filename}({result.pending})" for result in removed
                )
            )

    # 本地托管脚本由本流程重新生成，不能当作「保留的本地站点」，否则会和生成结果同名冲突。
    # 判断依据：api 落在 local_spider_dir 下，且文件名是本轮生成的脚本，或文件带托管标记
    # （上一轮生成、这轮掉出名单的也要清掉）。
    local_spider_dir = str(config.get("local_spider_dir") or "").strip().strip("/")
    if local_spider_dir:
        managed_files = {result.filename for result in results if result.status == "valid"}
        managed_scripts = set(filenames)  # 所有上游脚本（含被剔的），都是本流程托管
        # 手动保留的自定义站点（豆瓣/哔哩等）永远不算托管，不能被重新生成或删除。
        preserve_sites = {
            str(x) for x in (config.get("preserve_sites") or [])
        }

        def _is_managed(site: Any) -> bool:
            if not isinstance(site, dict):
                return False
            api = str(site.get("api") or "")
            if not api.startswith("./"):
                return False
            parts = api[2:].strip("/").split("/")
            if len(parts) < 2 or parts[0] != local_spider_dir:
                return False
            rel = "/".join(parts[1:])  # 完整相对路径（含子目录，如 综/1905.py）
            if Path(rel).name in preserve_sites:
                return False
            if rel in managed_files or rel in managed_scripts:
                return True
            path = output.parent / local_spider_dir / rel
            try:
                return LINE_FILTER_MARKER in path.read_text(
                    encoding="utf-8", errors="replace"
                )
            except OSError:
                return False

        preserved = [site for site in preserved if not _is_managed(site)]
        preserved_names = {
            str(site.get("name"))
            for site in preserved
            if isinstance(site, dict) and site.get("name")
        }

    entries, skipped = dedupe_entries(results, preserved_names, config)
    counts = Counter(result.status for result in results)

    # 质量优先排序：打开接口第一个就是最好的源（只排自动生成部分，保留站点仍在前）。
    result_by_entry = {
        id(result.entry): result
        for result in results
        if result.entry is not None and result.status == "valid"
    }

    # 不排序：保持上游/去重后的原始顺序（用户要求）。
    print("-" * 60)
    print(
        "校验结果: "
        f"可用 {counts.get('valid', 0)}，"
        f"不可用 {counts.get('invalid', 0)}，"
        f"无 host {counts.get('no_host', 0)}，"
        f"下载失败 {counts.get('download_failed', 0)}，"
        f"跳过 {counts.get('skipped', 0)}，"
        f"成人剔除 {counts.get('excluded_adult', 0)}，"
        f"功能门槛未过 {counts.get('functional_fail', 0)}，"
        f"资源站剔除 {counts.get('resource_station', 0)}"
    )
    print(
        f"生成站点: {len(entries)}（同名/排除跳过 {len(skipped)}），"
        f"保留本地站点: {len(preserved)}"
    )

    if args.verbose:
        for result in sorted(results, key=lambda item: item.filename):
            if result.status == "valid":
                print(f"  ✓ {result.filename} -> {result.checked_host} [{result.http_status}]")
            elif result.status == "invalid":
                print(f"  ✗ {result.filename} -> {result.error}")
            elif result.status == "no_host":
                print(f"  - {result.filename} -> 未找到 host")
            elif result.status in ("skipped", "download_failed"):
                print(f"  ! {result.filename} -> {result.error}")

    if not args.no_report:
        report = build_report(
            config,
            filenames,
            results,
            checks,
            preserved,
            removed,
            entries,
            output,
        )
        write_json(report_path, report, "\n")
        print(f"校验报告: {report_path}")

    # 同步脚本到本地目录并注入线路过滤（接口指向本地文件）。
    local_spider_dir = str(config.get("local_spider_dir") or "").strip().strip("/")
    pruned: dict[str, dict[str, str]] = {}
    new_line_low: set[str] = set()
    new_line_dead: set[str] = set()
    if local_spider_dir:
        entry_ids = {id(entry) for entry in entries}
        kept = [
            result
            for result in results
            if result.status == "valid"
            and result.entry is not None
            and id(result.entry) in entry_ids
        ]
        script_out = output.parent / local_spider_dir
        # 保留站点指向的本地脚本不参与清理（--source-dir 本地调试时尤其重要）。
        local_prefix = f"./{local_spider_dir}/"
        protected_scripts = {
            str(site.get("api"))[len(local_prefix):]
            for site in preserved
            if isinstance(site, dict) and str(site.get("api") or "").startswith(local_prefix)
        }
        pruned, new_line_low, new_line_dead = write_local_spiders(
            kept,
            config,
            quality_map,
            script_out,
            write=not args.dry_run,
            prev_low=prev_line_low,
            prev_dead=prev_line_dead,
            managed_scripts=set(filenames),
            protect_scripts=protected_scripts,
        )
        pruned_flags = {f for drops in pruned.values() for f in drops}
        print(f"本地脚本: {len(kept)} 个 -> {script_out}，线路裁减 {len(pruned_flags)} 条")
        for filename, drops in sorted(pruned.items()):
            if drops:
                detail = "、".join(f"{flag}({reason})" for flag, reason in drops.items())
                print(f"  - {filename}: {detail}")

    new_data = dict(existing)
    new_data["sites"] = preserved + entries
    # 从 jsm.json 同步 hosts/doh/rules/ads/wallpaper/lives 等顶层字段。
    sync_jsm_fields(config, new_data, existing)

    filtered_path = (
        output.parent / str(config.get("filtered_output") or "过滤源.json")
    ).resolve()
    filtered_data = build_filtered_sources(config, filenames, new_data, results)
    if args.dry_run:
        print(
            f"dry-run: 未写入 {filtered_path.name}"
            f"（候选 {len(filtered_data['sites'])} 个）"
        )
    else:
        write_json(filtered_path, filtered_data, newline)
        print(f"过滤源清单: {filtered_path}（{len(filtered_data['sites'])} 个）")

    if not entries:
        print(
            "没有任何可用脚本，为避免清空 接口.json，本次不写入。",
            file=sys.stderr,
        )
        return 1

    if args.dry_run:
        print("dry-run: 未写入 接口.json")
    else:
        write_json(output, new_data, newline)
        print(f"已写入: {output}")

        # 两振出局历史：追加本轮状态，保留最近 N 轮；连击/线路集合只存最后一轮。
        history["rounds"].append(history_statuses)
        history["rounds"] = history["rounds"][-HISTORY_MAX_ROUNDS:]
        history["streaks"] = history_streaks
        history["line_low"] = {k: True for k in new_line_low}
        history["line_dead"] = {k: True for k in new_line_dead}
        save_history(history_path, history)
        print(f"已写入: {history_path}")

    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
