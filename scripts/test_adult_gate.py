# -*- coding: utf-8 -*-
"""adult_gate 单测（离线，不联网）。

运行：python scripts/test_adult_gate.py
覆盖：
- 纯色情源：分类命中 >=2
- 纯色情源：分类名干净但探针色情片占比 >=60%（owoav 这类）
- 纯色情源：探针占比一般，但普通搜索直接出色情片（xhamster / 1234影视）
- 正常源：探针里只有零星一部色情片（共享片名）不误杀
- 固定分类混合源：详情类型「理论片」→ 保留源并过滤该类型
- 隐藏类型混合源：adult_type_ids 固定一个类型 → 过滤该类型
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import update_api as ua  # noqa: E402

ADULT_TERMS = tuple(
    line.strip()
    for line in (ROOT / "scripts" / "adult_categories.txt")
    .read_text(encoding="utf-8")
    .splitlines()
    if line.strip() and not line.startswith("#")
)
PORN_TITLES = tuple(
    line.strip()
    for line in (ROOT / "scripts" / "porn_titles.txt")
    .read_text(encoding="utf-8")
    .splitlines()
    if line.strip() and not line.startswith("#")
)

fails: list[str] = []


def check(name: str, cond: bool) -> None:
    print(("  PASS " if cond else "  FAIL ") + name)
    if not cond:
        fails.append(name)


def gate(quality: dict) -> tuple[str, list[str]]:
    return ua.adult_gate(quality, ADULT_TERMS, PORN_TITLES)


def probe(names: list[str]) -> list[dict]:
    return [{"name": n, "vod_id": f"id{i}"} for i, n in enumerate(names)]


print("=== 纯色情源：分类命中 >=2 ===")
verdict, types = gate({
    "classes": ["伦理", "无码", "电影"],
    "probe_items": [],
})
check("分类 >=2 → pure", verdict == "pure")

print("=== 纯色情源：软色情写真分类（momo图鉴）===")
momo = {
    "classes": ["写真集", "白丝", "黑丝", "蠢沫沫", "奈汐酱"],
    "probe_items": probe([f"黑丝诱惑 女教师 {i}" for i in range(4, 0, -1)]),
}
verdict, _ = gate(momo)
check("写真集/白丝/黑丝 >=2 → pure", verdict == "pure")

print("=== 纯色情源：分类干净，探针色情片占比高（owoav）===")
owoav = {
    "classes": ["视频", "女优", "分类", "频道", "标签"],
    "probe_items": probe([f"SSNI-{700+i} 无码女教师 第{i}集" for i in range(20)]),
    "probe_labels": [f"SSNI-{700+i} 无码女教师 第{i}集" for i in range(20)],
    "detail_types": {"type_name": "AV解说 / 女教师 无码"},
}
verdict, _ = gate(owoav)
check("探针 20/20 → pure", verdict == "pure")

print("=== 纯色情源：探针比例一般，普通搜索直出色情片 ===")
xhamster = {
    "classes": ["4K", "国产", "最新", "最佳"],
    "probe_items": probe([
        "熟女老师 Sara Jay 操学生",
        "饥渴的中国老师在教室里和学生做爱",
        "金发女孩被大鸡巴插入阴户",
    ] + [""] * 11),
    "search_titles": ["打手枪射精合集 Vol 7", "仙逆-李慕婉-AI生成"],
}
verdict, _ = gate(xhamster)
check("普通搜索出色情片 → mixed_spread", verdict == "mixed_spread")

print("=== 混合色情源：正常搜索返回色情片（1234影视）===")
mixed = {
    "classes": ["连续剧", "电影", "动漫", "综艺"],
    "probe_items": probe(["嫁金钗", "仙逆", "每晚与隔壁男人怀孕性爱"] + [f"剧{i}" for i in range(17)]),
    "search_titles": ["嫁金钗", "每晚与隔壁男人怀孕性爱", "仙逆"],
}
verdict, _ = gate(mixed)
check("搜索出色情片 → mixed_spread", verdict == "mixed_spread")

print("=== 正常源：探针只有 1/20 色情片，不误杀 ===")
normal = {
    "classes": ["电影", "电视剧", "动漫", "综艺"],
    "probe_items": probe(["仙逆", "凡人修仙传", "女教师"] + [f"正常剧{i}" for i in range(17)]),
    "search_titles": ["仙逆", "凡人修仙传"],
}
verdict, _ = gate(normal)
check("1/20 零星命中 → clean", verdict == "clean")

print("=== 固定分类混合源：详情类型「理论片」→ 过滤该类型 ===")
fixed = {
    "classes": ["短剧", "电影", "电视剧"],
    "probe_items": probe(["理论片A", "理论片B"] + [f"短剧{i}" for i in range(18)]),
    "detail_types": {"type_name": "理论片"},
}
verdict, types = gate(fixed)
check("理论片 → mixed_fixed", verdict == "mixed_fixed" and types == ["理论片"])

print("=== 隐藏类型混合源：固定 adult_type_ids → 过滤该类型 ===")
hidden = {
    "classes": ["电影", "电视剧"],
    "probe_items": probe(["正常电影"] + [f"剧{i}" for i in range(19)]),
    "adult_type_ids": ["75"],
}
verdict, types = gate(hidden)
check("隐藏类型 75 → mixed_fixed", verdict == "mixed_fixed" and types == ["75"])

print("=== 隐藏类型回退：色情片条目没带类型，仍按 75 过滤（瓜子APP）===")
hidden_porn = {
    "classes": ["电影", "电视剧", "动漫"],
    "probe_items": probe(
        ["无码女教师 1", "巨乳女教师 2", "熟女自拍 3"]
        + [f"正常剧{i}" for i in range(17)]
    ),
    "adult_type_ids": ["75"],
}
verdict, types = gate(hidden_porn)
check(
    "porn 无类型 + 隐藏类型 75 → mixed_fixed",
    verdict == "mixed_fixed" and types == ["75"],
)

print("=== 分类扫描：色情片只落在一个首页分类 → 过滤该分类 ===")
scan_single = {
    "classes": ["电影", "电视剧"],
    "probe_items": probe(
        ["无码女教师 1", "无码女教师 2"] + [f"正常剧{i}" for i in range(18)]
    ),
    "adult_category_hits": [
        {"tid": "1", "name": "电影", "porn": 2, "total": 20}
    ],
}
verdict, types = gate(scan_single)
check(
    "扫描单分类 → mixed_fixed(电影)",
    verdict == "mixed_fixed" and types == ["电影"],
)

print("=== 分类扫描：色情片落在多个首页分类 → 整源剔除 ===")
scan_multi = {
    "classes": ["电影", "电视剧"],
    "probe_items": probe(
        ["无码女教师 1", "无码女教师 2"] + [f"正常剧{i}" for i in range(18)]
    ),
    "adult_category_hits": [
        {"tid": "1", "name": "电影", "porn": 2, "total": 20},
        {"tid": "2", "name": "电视剧", "porn": 1, "total": 20},
    ],
}
verdict, _ = gate(scan_multi)
check("扫描多分类 → mixed_spread", verdict == "mixed_spread")

print()
if fails:
    print(f"FAILED {len(fails)}: " + "、".join(fails))
    sys.exit(1)
print("ALL PASS")
