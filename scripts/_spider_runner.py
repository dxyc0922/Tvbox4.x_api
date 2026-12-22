#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""子进程入口：加载单个上游脚本，依次调用 homeContent / searchContent / detailContent。

只由 functional_check.py 调用，不单独使用。结果分阶段写入 result 文件，
父进程超时被杀时仍能拿到已完成阶段的数据。
"""

from __future__ import annotations

import importlib.util
import inspect
import ipaddress
import json
import os
import re
import socket
import sys
import time
import traceback
from typing import Any


def guard_network() -> None:
    """禁止访问内网/回环/链路本地地址，防止脚本探测 CI 内网或云元数据。"""
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def check(address: Any) -> None:
        if not isinstance(address, tuple) or not address:
            return
        host = address[0]
        try:
            ip = ipaddress.ip_address(str(host))
        except ValueError:
            return
        if not ip.is_global:
            raise OSError(f"blocked non-public address: {host}")

    def connect(self: socket.socket, address: Any) -> Any:
        check(address)
        return original_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        try:
            check(address)
        except OSError:
            return 1
        return original_connect_ex(self, address)

    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]


def load_module(path: str):
    spec = importlib.util.spec_from_file_location("spider_under_test", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["spider_under_test"] = module
    spec.loader.exec_module(module)
    return module


def positional_limit(fn: Any) -> int | None:
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return None
    count = 0
    for param in signature.parameters.values():
        if param.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            count += 1
        elif param.kind is inspect.Parameter.VAR_POSITIONAL:
            return None
    return count


def call(fn: Any, args: list[Any]) -> Any:
    limit = positional_limit(fn)
    if limit is not None:
        args = args[:limit]
    return fn(*args)


def video_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        for key in ("list", "data", "videos", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


# 原始列表接口里抓到的条目，用于识别「首页没暴露但确实存在」的隐藏成人类型 id。
RAW_TYPE_ITEMS: list[dict[str, Any]] = []
ADULT_TITLE_RE = re.compile(
    # 与 update_api.PORN_TITLE_RE 保持同口径：番号 / 中文直白成人词 / 英文老片词。
    r"[A-Z]{2,6}-\d{3,5}"
    r"|FC2|(?<![A-Za-z])xxx(?![A-Za-z])"
    r"|乱伦|强奸|迷奸|巨乳|巨根|口交|内射|中出|调教|偷拍|探花|人妻|萝莉|性爱|做爱|做愛|性交"
    r"|颜射|群交|自慰|福利姬|痴女|淫|屌|操逼|无码|無碼|伦理片|成人动漫|成人视频|成人用品"
    r"|裸体|裸照|裸舞|肉棒|鸡巴|鸡吧|阴茎|阴户|陰戶|小穴|骚穴|骚逼|骚货|约炮|炮友|口爆|射精"
    r"|下海|嫖|娼|情色|色情|18\+|熟女|性高潮|性欲|高潮吧|性鬼|高潮按摩|陪浴|嫂子的高潮"
    r"|弄到高潮|多次高潮|欲求不满|换妻|大胸|女优|嫩妹|潮吹|喷水|无套|少妇|荡妇|骚女"
    r"|淫妻|淫母|淫乱|淫荡|舔穴|肮脏的妻子|性生活|打桩机|骑乘位|口穴|肉穴|骚婊|母狗|母娘"
    r"|淫穴|淫水|嫩逼|操她|干她|三级片|三级版|三级魔情女|绝种贱男|素女真经"
    r"|情爱第三级|三级七日情|三级捣蛋少女"
    r"|amateur|porn|porno|hardcore|milf"
    r"|blowjob|cumshot|pussy|cock|nude|naked|erotic|orgy|creampie|gangbang",
    re.I,
)


def is_adult_title(name: str, known_titles: list[str] | None = None) -> bool:
    text = str(name or "").strip()
    if not text:
        return False
    for title in known_titles or []:
        if title and title.lower() in text.lower():
            return True
    return bool(ADULT_TITLE_RE.search(text))


def home_categories(payload: Any) -> list[dict[str, str]]:
    """从 homeContent 的 class 里取 (type_id, type_name) 列表，供分类扫描用。"""
    out: list[dict[str, str]] = []
    if not isinstance(payload, dict):
        return out
    classes = payload.get("class") or payload.get("classes") or []
    if isinstance(classes, list):
        for item in classes:
            if not isinstance(item, dict):
                continue
            tid = item.get("type_id") or item.get("id") or item.get("tid")
            name = item.get("type_name") or item.get("name")
            if tid in (None, "") or not str(tid).strip():
                continue
            out.append({"tid": str(tid).strip(), "name": str(name or tid).strip()})
    return out


def scan_adult_categories(
    spider: Any,
    home_payload: Any,
    porn_titles: list[str],
    deadline: float,
) -> list[dict[str, Any]]:
    """按首页分类逐个调 categoryContent，找出色情片落在哪些分类里。

    返回 [{"tid","name","total","porn","samples"}]，只含命中色情片的分类。
    受 deadline 保护，避免拖到子进程超时。
    """
    cats = home_categories(home_payload)
    category = getattr(spider, "categoryContent", None)
    if not cats or not callable(category):
        return []
    hits: list[dict[str, Any]] = []
    for cat in cats[:16]:
        if time.time() > deadline:
            break
        try:
            payload = call(category, [cat["tid"], "1", False, {}])
        except Exception:  # noqa: BLE001
            continue
        items = video_list(payload)
        if not items:
            continue
        samples: list[str] = []
        porn_count = 0
        for item in items[:60]:
            nm = str((item or {}).get("vod_name") or (item or {}).get("name") or "").strip()
            if nm and is_adult_title(nm, porn_titles):
                porn_count += 1
                if len(samples) < 3:
                    samples.append(nm[:80])
        if porn_count:
            hits.append({
                "tid": cat["tid"],
                "name": cat["name"],
                "total": len(items),
                "porn": porn_count,
                "samples": samples,
            })
    return hits


def category_ids(payload: Any) -> list[str]:
    """从 homeContent 的 class 里取已暴露的类型 id。"""
    ids: list[str] = []
    if not isinstance(payload, dict):
        return ids
    classes = payload.get("class") or payload.get("classes") or []
    if isinstance(classes, list):
        for item in classes:
            if isinstance(item, dict):
                value = item.get("type_id") or item.get("id") or item.get("tid")
                if value not in (None, ""):
                    ids.append(str(value))
    return ids


def install_raw_capture(spider: Any) -> None:
    """包一层原始 API 方法，记录列表条目里的类型 id 和片名。"""
    for name in dir(spider):
        if not (name.endswith("_api") or name in ("fetch", "get_data", "request", "api")):
            continue
        try:
            fn = getattr(spider, name)
        except Exception:  # noqa: BLE001
            continue
        if not callable(fn):
            continue

        def make(fn: Any) -> Any:
            def wrapped(*args: Any, **kwargs: Any) -> Any:
                res = fn(*args, **kwargs)
                if isinstance(res, dict):
                    arr = res.get("list") or res.get("vod") or []
                    if isinstance(arr, list):
                        for item in arr[:60]:
                            if isinstance(item, dict):
                                RAW_TYPE_ITEMS.append(dict(item))
                return res
            return wrapped

        try:
            setattr(spider, name, make(fn))
        except Exception:  # noqa: BLE001
            pass


def analyze_hidden_types(home_payload: Any) -> list[str]:
    """找出首页没暴露、但内容明显色情的隐藏类型 id（如瓜子APP 的 75）。"""
    exposed = set(category_ids(home_payload))
    buckets: dict[str, list[str]] = {}
    for item in RAW_TYPE_ITEMS[:500]:
        ids = set()
        for key in ("t_id", "d_type", "type_id", "tid"):
            value = item.get(key)
            if value not in (None, ""):
                ids.add(str(value))
        title = str(item.get("vod_name") or item.get("name") or "")
        for cid in ids:
            if cid in exposed:
                continue
            buckets.setdefault(cid, []).append(title)
    adult_ids: list[str] = []
    for cid, titles in buckets.items():
        if len(titles) < 3:
            continue
        bad = sum(1 for t in titles if ADULT_TITLE_RE.search(t))
        if bad / len(titles) >= 0.6:
            adult_ids.append(cid)
    return adult_ids[:12]


def category_names(payload: Any) -> list[str]:
    """从 homeContent 的 class / filters 里取出分类名，用于识别成人站点。"""
    names: list[str] = []
    if not isinstance(payload, dict):
        return names
    classes = payload.get("class") or payload.get("classes") or []
    if isinstance(classes, list):
        for item in classes:
            if isinstance(item, dict):
                value = item.get("type_name") or item.get("name")
                if value:
                    names.append(str(value))
            elif isinstance(item, str):
                names.append(item)
    filters = payload.get("filters")
    if isinstance(filters, dict):
        for entries in filters.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                if str(entry.get("key") or "") != "分类":
                    continue
                for value in entry.get("value") or []:
                    if isinstance(value, dict) and value.get("n"):
                        names.append(str(value["n"]))
    return names


# 纯色情源分类名特征（明确色情分类，命中即判成人源，跳过后续分析省时间）。
# 与 update_api 的 ADULT_CATEGORY_EXACT 同口径，只读分类名不猜片名。
PURE_ADULT_CATEGORIES = (
    "无码", "有码", "里番", "三级", "成人", "伦理片", "情色", "色情",
    "国产传媒", "麻豆传媒", "蜜桃传媒", "天美传媒", "精东传媒", "91制片",
    "步兵", "骑兵", "巨乳", "熟女", "少妇", "内射", "口交", "偷拍自拍",
    "家庭伦理", "伦理现实",
    # 抠爆B处（kbbshape.buzz）分类名
    "番号资源", "百万资源", "大地资源", "森林资源", "杏吧资源",
    "奶香香资源", "奥斯卡资源", "黄色仓库", "麻豆资源",
)


# 正常影视分类：和成人分类并存时是混合源，不能早判成纯色情源，
# 否则会跳过后续分析，update_api 也没法做「只屏蔽固定成人分类」的判定。
def is_pure_adult(classes: list[str]) -> bool:
    """第一道门槛：命中 2 个及以上成人分类才是纯色情源。

    只命中 1 个 → 混合源，继续跑色情关键词搜索等后续门槛；
    甜圈短剧（只有一个「家庭伦理」）就走这条路径，不会在这里被剔。
    """
    texts = [str(c) for c in classes or []]
    matched = sum(
        1
        for text in texts
        if any(kw.lower() in text.lower() for kw in PURE_ADULT_CATEGORIES)
    )
    return matched >= 2


def item_labels(item: dict[str, Any]) -> list[str]:
    labels = []
    for key in ("vod_class", "type_name", "class", "vod_tag", "vod_name", "name"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            labels.append(value.strip())
    return labels


def pick_id(item: dict[str, Any]) -> str | None:
    for key in ("vod_id", "id", "vodId", "ids"):
        value = item.get(key)
        if value:
            return str(value)
    return None


def play_stats(vod: dict[str, Any]) -> tuple[int, int, str, str]:
    """返回 (线路数, 集数, 第一个播放地址, 第一条线路的 flag)。"""
    raw = vod.get("vod_play_url") or ""
    froms = vod.get("vod_play_from") or ""
    if not isinstance(raw, str) or not raw.strip():
        return 0, 0, "", ""
    lines = [part for part in raw.split("$$$") if part.strip()]
    flags = [part for part in str(froms).split("$$$")] if froms else []
    episodes = 0
    first = ""
    first_flag = flags[0] if flags else ""
    for line in lines:
        for item in line.split("#"):
            if "$" in item:
                episodes += 1
                if not first:
                    first = item.split("$", 1)[1]
    return len(lines), episodes, first, first_flag


def line_samples(vod: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    """每条线路取播放地址样本，最多取 limit 条。

    每条线路收集**最后**两个不同集的播放地址：`url` 是**最新一集**、
    `alt_url` 是倒数第二集。用户标准：测**最新集**（周更年番周日 20 点更新、
    周一 2 点跑），验证源是否更到最新，而不是只测旧集（第 1 集放了几个月，
    任何源都有）。alt_url 用于「异常线路二次确认」——单集 token 过期导致的 4xx
    可用倒数第二集复核。

    vod_play_url 用 `$$$` 分隔线路、`#` 分隔集数、`$` 分隔名称和地址，
    vod_play_from 用 `$$$` 分隔线路名，两者顺序一一对应。
    """
    raw = vod.get("vod_play_url") or ""
    froms = vod.get("vod_play_from") or ""
    if not isinstance(raw, str) or not raw.strip():
        return []
    lines = [part for part in raw.split("$$$") if part.strip()]
    flags = [part for part in str(froms).split("$$$")] if froms else []
    samples: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        urls: list[str] = []
        # 反转剧集列表：最新集在前，保证 url=最新、alt_url=倒数第二。
        episodes = [
            item.split("$", 1)[1]
            for item in line.split("#")
            if "$" in item and item.split("$", 1)[1]
        ]
        for value in reversed(episodes):
            if value and value not in urls:
                urls.append(value)
            if len(urls) >= 2:
                break
        if not urls:
            continue
        sample: dict[str, Any] = {
            "flag": flags[index] if index < len(flags) else "",
            "url": urls[0],
            "index": index,
        }
        if len(urls) >= 2:
            sample["alt_url"] = urls[1]
        samples.append(sample)
        if len(samples) >= max(limit, 1):
            break
    return samples


class Reporter:
    def __init__(self, path: str, name: str) -> None:
        self.path = path
        self.data: dict[str, Any] = {
            "file": name,
            "import_ok": False,
            "init_ok": False,
            "home_ok": False,
            "search_ok": False,
            "detail_ok": False,
            "home_items": 0,
            "search_items": 0,
            "play_from": 0,
            "play_episodes": 0,
            "sample_play_url": "",
            "play_flag": "",
            "play_ok": False,
            "stream_url": "",
            "stream_parse": -1,
            "stream_header": {},
            "lines": [],
            "declared_flags": [],
            "classes": [],
            "probe_hits": 0,
            "probe_labels": [],
            "adult_category_hits": [],
            "score": 0,
            "stage": "start",
            "elapsed": 0.0,
            "error": None,
            "traceback": None,
        }
        self.started = time.time()
        self.flush()

    def set(self, **kwargs: Any) -> None:
        self.data.update(kwargs)

    def flush(self) -> None:
        self.data["elapsed"] = round(time.time() - self.started, 2)
        # 三方法硬门槛：searchContent + detailContent + playerContent 任一失败 = 源废。
        # 功能不能作为评分，只是「能否用」的门槛；homeContent/分类不重要（豆瓣提供）。
        # score 仅保留作诊断（1-3），真正判定用 functional_ok。
        search_ok = bool(self.data.get("search_ok"))
        detail_ok = bool(self.data.get("detail_ok"))
        play_ok = bool(self.data.get("play_ok"))
        self.data["functional_ok"] = search_ok and detail_ok and play_ok
        self.data["score"] = sum(1 for v in (search_ok, detail_ok, play_ok) if v)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, ensure_ascii=False)
        os.replace(temporary, self.path)


def apply_limits(limits: Any) -> None:
    if os.name != "posix" or not isinstance(limits, dict):
        return
    try:
        import resource

        cpu = int(limits.get("cpu") or 0)
        memory = int(limits.get("memory") or 0)
        fsize = int(limits.get("fsize") or 0)
        nofile = int(limits.get("nofile") or 0)
        if cpu > 0:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        if memory > 0:
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        if fsize > 0:
            resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
        if nofile > 0:
            resource.setrlimit(resource.RLIMIT_NOFILE, (nofile, nofile))
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    with open(sys.argv[1], encoding="utf-8") as handle:
        job = json.load(handle)

    apply_limits(job.get("limits"))
    guard_network()
    sys.path.insert(0, job["shim"])

    reporter = Reporter(job["result"], job["name"])
    try:
        reporter.set(stage="import")
        module = load_module(job["script"])
        reporter.set(import_ok=True)
        reporter.flush()

        spider_class = getattr(module, "Spider", None)
        if spider_class is None:
            raise RuntimeError("没有 class Spider")

        reporter.set(stage="init")
        spider = spider_class()
        init = getattr(spider, "init", None)
        if callable(init):
            try:
                call(init, [""])
            except Exception as exc:  # noqa: BLE001
                reporter.set(error=f"init: {type(exc).__name__}: {exc}")
        reporter.set(init_ok=True)
        reporter.flush()
        install_raw_capture(spider)

        home_items: list[dict[str, Any]] = []
        home_payload: Any = None
        reporter.set(stage="home")
        try:
            home = getattr(spider, "homeContent", None)
            if callable(home):
                payload = call(home, [False])
                home_payload = payload
                home_items = video_list(payload)
                classes = category_names(payload)
                if classes:
                    reporter.set(classes=classes[:80])
            reporter.set(home_items=len(home_items), home_ok=bool(home_items))
            # 纯色情源：分类名命中明确色情词 → 直接标记并跳过后续耗时分析
            # （搜索/探针/详情/播放都省掉），既省时间又避免误判。
            if classes and is_pure_adult(classes):
                reporter.set(adult_by_category=True, stage="done")
                reporter.flush()
                return 0
        except Exception as exc:  # noqa: BLE001
            reporter.set(error=f"home: {type(exc).__name__}: {exc}")
        reporter.flush()

        search_items: list[dict[str, Any]] = []
        reporter.set(stage="search")
        try:
            search = getattr(spider, "searchContent", None)
            if callable(search):
                # 降级搜索链：从豆瓣动态获取的最新作品名，每个作品名带降级链
                # （如 ["沧元图第3季", "沧元图"]）。原词搜不到则降级回退基础名，
                # 避免同一作品不同源名称差异导致漏判。任一链的任一命中即通过。
                chains = job.get("keyword_chains")
                if not chains:
                    # 兼容旧 keywords / keyword（单层列表）
                    kw_list = job.get("keywords") or [job.get("keyword")]
                    chains = [[str(k)] for k in kw_list if str(k).strip()]
                search_hits: dict[str, int] = {}
                for chain in chains:
                    for kw in chain:
                        try:
                            items = video_list(call(search, [kw, False, "1"]))
                        except Exception:  # noqa: BLE001
                            items = []
                        if items:
                            search_items = items  # 用命中的结果挑 vod_id
                            search_hits[kw] = len(items)
                            break  # 该作品命中，不再降级
                    if search_items:
                        break  # 任一作品命中即通过（省时间）
                reporter.set(
                    search_items=len(search_items),
                    search_ok=bool(search_items),
                    search_keywords=search_hits,
                    # 搜索结果片名：用于识别「搜什么关键词都返回同一批成人片」的源。
                    # 这类源分类名干净、探针不命中，但片名含成人词。
                    search_titles=[
                        str((it or {}).get("vod_name") or (it or {}).get("name") or "")[:80]
                        for it in search_items[:30]
                    ],
                )
            else:
                reporter.set(search_items=0, search_ok=False, search_keywords={})
        except Exception as exc:  # noqa: BLE001
            current = reporter.data.get("error")
            reporter.set(error=f"{current}; search: {type(exc).__name__}: {exc}" if current else f"search: {type(exc).__name__}: {exc}")
        reporter.flush()

        # 成人内容探针：原来依赖 home_ok（首页有视频列表）才跑，但很多源首页只有
        # 分类没视频（1234影视 home_items=0），导致探针没跑、成人源漏网。
        # 改为只要有 searchContent 就跑（成人过滤是硬要求，值得这点耗时）。
        probes = [str(k) for k in (job.get("adult_probe") or []) if str(k).strip()]
        probe_porn_titles: list[str] = []
        if probes:
            budget = float(job.get("timeout") or 0)
            reporter.set(stage="adult_probe")
            labels: list[str] = []
            probe_items: list[dict[str, Any]] = []
            probe_porn_ids: list[str] = []
            hits = 0
            try:
                def collect_probes(search_fn: Any) -> None:
                    nonlocal hits
                    for idx, probe in enumerate(probes[:6]):
                        if budget and float(reporter.data.get("elapsed") or 0) > budget * 0.6:
                            break
                        if idx:
                            # 给搜索接口留一点间隔，避免连续请求被站点限流返回空
                            time.sleep(0.3)
                        try:
                            items = video_list(call(search_fn, [probe, False, "1"]))
                        except Exception:  # noqa: BLE001
                            # 单个探针关键词异常不能中断后续探针（如某站搜「女教师」超时）
                            continue
                        if not items:
                            continue
                        hits += len(items)
                        for item in items[:20]:
                            labels.extend(item_labels(item))
                            # 片名也纳入探针标签：很多源成人内容只在片名里（如
                            # 「每晚与隔壁男人怀孕性爱」），分类/标签是干净的。
                            nm = str((item or {}).get("vod_name") or (item or {}).get("name") or "").strip()
                            if nm:
                                labels.append(nm)
                            row = {"name": nm[:80], "probe": probe}
                            porn_id = pick_id(item)
                            if nm and ADULT_TITLE_RE.search(nm) and nm not in probe_porn_titles:
                                probe_porn_titles.append(nm)
                            if porn_id:
                                row["vod_id"] = str(porn_id)
                                if ADULT_TITLE_RE.search(nm):
                                    probe_porn_ids.append(str(porn_id))
                            for key in ("t_id", "d_type", "type_id", "tid", "vod_class", "type_name", "class"):
                                value = (item or {}).get(key)
                                if value not in (None, ""):
                                    row[key] = str(value)[:60]
                            probe_items.append(row)

                search = getattr(spider, "searchContent", None)
                if callable(search):
                    collect_probes(search)
                # 部分站点（如奇优影院）同一实例第二次搜索会返回空，探针阶段换新实例重试。
                if not probe_items:
                    try:
                        # 首次探针全空时可能被站点限流，稍等后用新实例重试一次。
                        time.sleep(1.0)
                        probe_spider = spider_class()
                        init2 = getattr(probe_spider, "init", None)
                        if callable(init2):
                            try:
                                call(init2, [""])
                            except Exception:  # noqa: BLE001
                                pass
                        search2 = getattr(probe_spider, "searchContent", None)
                        if callable(search2):
                            collect_probes(search2)
                    except Exception:  # noqa: BLE001
                        pass
            except Exception:  # noqa: BLE001
                pass
            if labels:
                unique: list[str] = []
                for value in labels:
                    if value not in unique:
                        unique.append(value)
                reporter.set(probe_hits=hits, probe_labels=unique[:40])
            if probe_items:
                reporter.set(probe_items=probe_items[:120])
            if probe_porn_ids:
                reporter.set(probe_porn_ids=probe_porn_ids[:10])
            reporter.flush()

        # 隐藏成人类型：首页没列出、但搜索/列表里带类型 id 且片名明显色情的类型。
        # 供 update_api 决定「只屏蔽该类型、保留源」而不是整源剔除。
        try:
            hidden_adult = analyze_hidden_types(home_payload)
            if hidden_adult:
                reporter.set(adult_type_ids=hidden_adult)
        except Exception:  # noqa: BLE001
            pass
        reporter.flush()

        # 有候选色情片时优先看它的详情，才能定出色情内容来自哪个分类类型。
        vod_id = probe_porn_ids[0] if probe_porn_ids else None
        if not vod_id:
            for item in home_items + search_items:
                vod_id = pick_id(item)
                if vod_id:
                    break

        reporter.set(stage="detail")
        vod: dict[str, Any] | None = None
        try:
            detail = getattr(spider, "detailContent", None)
            if callable(detail) and vod_id:
                payload = call(detail, [[vod_id]])
                videos = video_list(payload)
                if videos:
                    vod = videos[0]
                    detail_types: dict[str, str] = {}
                    for key in ("t_id", "d_type", "type_id", "tid", "vod_class", "type_name", "class"):
                        value = vod.get(key)
                        if value not in (None, ""):
                            detail_types[key] = str(value)[:60]
                    if detail_types:
                        reporter.set(detail_types=detail_types)
                    froms, episodes, sample, flag = play_stats(vod)
                    # declared_flags = **全部**声明线路名（vod_play_from 按 $$$ 拆开）。
                    # 采样（lines/line_streams）只取前 max_lines 条，但「纯资源站源」
                    # 的整源剔除判定必须看全部声明线路——漏看的线路里若有官方/自营线，
                    # 会把混合源误判成纯资源站整源剔掉。故把完整名字落盘。
                    declared = [
                        part.strip()
                        for part in str(vod.get("vod_play_from") or "").split("$$$")
                        if part.strip()
                    ]
                    reporter.set(
                        play_from=froms,
                        play_episodes=episodes,
                        sample_play_url=sample[:200],
                        play_flag=str(flag)[:40],
                        declared_flags=[str(x)[:40] for x in declared[:64]],
                        detail_ok=episodes > 0,
                    )
                else:
                    current = reporter.data.get("error")
                    message = "detail 返回空列表"
                    reporter.set(error=f"{current}; {message}" if current else message)
            elif not vod_id:
                current = reporter.data.get("error")
                message = "home/search 都没有可用的 vod_id"
                reporter.set(error=f"{current}; {message}" if current else message)
        except Exception as exc:  # noqa: BLE001
            current = reporter.data.get("error")
            message = f"detail: {type(exc).__name__}: {exc}"
            reporter.set(error=f"{current}; {message}" if current else message)
        reporter.flush()

        # 逐线路取第一集调 playerContent，拿到每条线路的真实播放地址。
        # 只测前 max_lines 条，并用剩余时间预算保护，避免把整个脚本跑超时。
        if vod is not None:
            samples = line_samples(vod, int(job.get("max_lines") or 4))
            if samples:
                reporter.set(stage="player")
                budget = float(job.get("timeout") or 0)
                player = getattr(spider, "playerContent", None)
                rows: list[dict[str, Any]] = []
                for sample in samples:
                    if budget and float(reporter.data.get("elapsed") or 0) > budget * 0.85:
                        break
                    row: dict[str, Any] = {
                        "flag": str(sample["flag"])[:40],
                        "url": sample["url"][:600],
                        "parse": -1,
                    }
                    if callable(player):
                        try:
                            resolved = call(player, [sample["flag"], sample["url"], []])
                            if isinstance(resolved, dict):
                                # 脚本返回字段不统一：有的用 url，有的用 playUrl。
                                # 都要读，否则拿不到真实播放地址，域名层过滤失效。
                                resolved_url = (
                                    resolved.get("url") or resolved.get("playUrl") or ""
                                )
                                if not resolved_url:
                                    # playerContent 返回空 url = 解析失败（如解析接口挂了）。
                                    # 回退原始地址只用于资源站域名判定，但不能算「播放成功」。
                                    row["resolve_failed"] = True
                                    resolved_url = sample["url"]
                                row["url"] = str(resolved_url)[:600]
                                try:
                                    row["parse"] = int(resolved.get("parse", 0) or 0)
                                except (TypeError, ValueError):
                                    row["parse"] = -1
                                header = resolved.get("header") or {}
                                if isinstance(header, dict) and header:
                                    row["header"] = {
                                        str(key): str(value) for key, value in header.items()
                                    }
                        except Exception as exc:  # noqa: BLE001
                            row["error"] = f"{type(exc).__name__}: {exc}"[:200]
                    else:
                        row["error"] = "没有 playerContent"
                    # 第 2 集样本也解析成真实播放地址，供临界线路二次确认。
                    if sample.get("alt_url"):
                        alt_url = sample["alt_url"]
                        if callable(player) and not row.get("error"):
                            try:
                                alt = call(player, [sample["flag"], alt_url, []])
                                if isinstance(alt, dict) and alt.get("url"):
                                    alt_url = str(alt["url"])
                            except Exception:  # noqa: BLE001
                                pass
                        row["alt_url"] = alt_url[:600]
                    rows.append(row)
                    if row.get("url") and row.get("parse") == 0 and not reporter.data.get("stream_url"):
                        reporter.set(
                            stream_url=row["url"],
                            stream_parse=0,
                            stream_header=row.get("header") or {},
                        )
                if rows:
                    reporter.set(lines=rows)
                # play_ok：playerContent 是否成功解析出可播地址（用户核心标准）。
                # 无 playerContent 的直链源：detail 返回的播放 URL 直接可用。
                if samples:
                    if callable(player):
                        play_ok = any(
                            r.get("url") and not r.get("error")
                            and not r.get("resolve_failed")  # 解析失败(空url)不算播放成功
                            for r in rows
                        )
                    else:
                        play_ok = bool(reporter.data.get("sample_play_url"))
                    reporter.set(play_ok=play_ok)
                reporter.flush()

        # 分类定位：功能可用的源 + 探针发现色情片时，扫描首页分类看色情片集中在哪。
        # 放在最后用剩余时间，避免影响 detail/player 硬门槛。
        if reporter.data.get("functional_ok") and probe_porn_titles:
            reporter.set(stage="adult_category_scan")
            try:
                timeout_budget = float(job.get("timeout") or 0)
                deadline = (
                    reporter.started + timeout_budget * 0.85
                    if timeout_budget
                    else time.time() + 8
                )
                if time.time() < deadline:
                    scan_hits = scan_adult_categories(
                        spider, home_payload, probe_porn_titles, deadline
                    )
                    reporter.set(adult_category_hits=scan_hits)
            except Exception:  # noqa: BLE001
                reporter.set(adult_category_hits=[])
            reporter.flush()

        reporter.set(stage="done")
        reporter.flush()
        return 0
    except Exception as exc:  # noqa: BLE001
        current = reporter.data.get("error")
        message = f"{type(exc).__name__}: {exc}"
        reporter.set(
            error=f"{current}; {message}" if current else message,
            traceback=traceback.format_exc()[-2000:],
            stage="aborted",
        )
        reporter.flush()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
