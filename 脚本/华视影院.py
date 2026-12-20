# -*- coding: utf-8 -*-
# 华视影院

import hashlib
import json
import re
import time
from urllib.parse import quote

import requests
from base.spider import Spider as BaseSpider

DEFAULT_HOST = "https://www.lwdys.com"
SITE_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
SIGN_KEY = "cb808529bae6b6be45ecfab29a4889bc"
BRAND = "分享者影视"
LINE_NAME = "分享者专线"
POSTER_RATIO = 0.67
PAGE_SIZE = 48
SEARCH_PAGE_SIZE = 12
TIMEOUT = 8
DETAIL_FAIL_TEXT = "未找到该影片"
NO_SOURCE_TEXT = "未找到可播放片源"
FILTER_ORDER = ["type", "class", "area", "year", "lang", "by"]

CATEGORIES_DATA = [{'type_id': '1', 'type_name': '电影', 'filters': [{'key': 'type', 'name': '类型', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '喜剧', 'v': '/type/22'}, {'n': '动作', 'v': '/type/23'}, {'n': '科幻', 'v': '/type/30'}, {'n': '爱情', 'v': '/type/26'}, {'n': '悬疑', 'v': '/type/27'}, {'n': '奇幻', 'v': '/type/87'}, {'n': '剧情', 'v': '/type/37'}, {'n': '恐怖', 'v': '/type/36'}, {'n': '犯罪', 'v': '/type/35'}, {'n': '动画', 'v': '/type/33'}, {'n': '惊悚', 'v': '/type/34'}, {'n': '战争', 'v': '/type/25'}, {'n': '冒险', 'v': '/type/31'}, {'n': '灾难', 'v': '/type/81'}, {'n': '伦理', 'v': '/type/83'}, {'n': '其他', 'v': '/type/43'}]}, {'key': 'area', 'name': '地区', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '中国大陆', 'v': '/area/中国大陆'}, {'n': '中国香港', 'v': '/area/中国香港'}, {'n': '中国台湾', 'v': '/area/中国台湾'}, {'n': '美国', 'v': '/area/美国'}, {'n': '日本', 'v': '/area/日本'}, {'n': '韩国', 'v': '/area/韩国'}, {'n': '印度', 'v': '/area/印度'}, {'n': '泰国', 'v': '/area/泰国'}, {'n': '其他', 'v': '/area/其他'}]}, {'key': 'year', 'name': '年份', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '2026', 'v': '/year/2026'}, {'n': '2025', 'v': '/year/2025'}, {'n': '2024', 'v': '/year/2024'}, {'n': '2023', 'v': '/year/2023'}, {'n': '2022', 'v': '/year/2022'}, {'n': '2021', 'v': '/year/2021'}, {'n': '2020', 'v': '/year/2020'}, {'n': '2019', 'v': '/year/2019'}, {'n': '2018', 'v': '/year/2018'}, {'n': '2017', 'v': '/year/2017'}, {'n': '2016', 'v': '/year/2016'}, {'n': '2015', 'v': '/year/2015'}, {'n': '2014', 'v': '/year/2014'}, {'n': '2013', 'v': '/year/2013'}, {'n': '2012', 'v': '/year/2012'}, {'n': '2011', 'v': '/year/2011'}, {'n': '2010', 'v': '/year/2010'}, {'n': '2009~2000', 'v': '/year/2009~2000'}]}, {'key': 'lang', 'name': '语言', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '国语', 'v': '/lang/国语'}, {'n': '英语', 'v': '/lang/英语'}, {'n': '粤语', 'v': '/lang/粤语'}, {'n': '韩语', 'v': '/lang/韩语'}, {'n': '日语', 'v': '/lang/日语'}, {'n': '其他', 'v': '/lang/其他'}]}, {'key': 'by', 'name': '排序', 'init': '/sortType/1/sortOrder/0', 'value': [{'n': '上映时间', 'v': '/sortType/1/sortOrder/0'}, {'n': '人气高低', 'v': '/sortType/3/sortOrder/0'}, {'n': '评分高低', 'v': '/sortType/4/sortOrder/0'}]}]}, {'type_id': '2', 'type_name': '电视剧', 'filters': [{'key': 'type', 'name': '类型', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '国产剧', 'v': '/type/14'}, {'n': '欧美剧', 'v': '/type/15'}, {'n': '港台剧', 'v': '/type/16'}, {'n': '日韩剧', 'v': '/type/62'}, {'n': '其他剧', 'v': '/type/68'}]}, {'key': 'class', 'name': '剧情', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '古装', 'v': '/class/古装'}, {'n': '战争', 'v': '/class/战争'}, {'n': '喜剧', 'v': '/class/喜剧'}, {'n': '家庭', 'v': '/class/家庭'}, {'n': '犯罪', 'v': '/class/犯罪'}, {'n': '动作', 'v': '/class/动作'}, {'n': '奇幻', 'v': '/class/奇幻'}, {'n': '剧情', 'v': '/class/剧情'}, {'n': '历史', 'v': '/class/历史'}, {'n': '短片', 'v': '/class/短片'}]}, {'key': 'area', 'name': '地区', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '中国大陆', 'v': '/area/中国大陆'}, {'n': '中国香港', 'v': '/area/中国香港'}, {'n': '中国台湾', 'v': '/area/中国台湾'}, {'n': '日本', 'v': '/area/日本'}, {'n': '韩国', 'v': '/area/韩国'}, {'n': '美国', 'v': '/area/美国'}, {'n': '泰国', 'v': '/area/泰国'}, {'n': '其他', 'v': '/area/其他'}]}, {'key': 'year', 'name': '时间', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '2026', 'v': '/year/2026'}, {'n': '2025', 'v': '/year/2025'}, {'n': '2024', 'v': '/year/2024'}, {'n': '2023', 'v': '/year/2023'}, {'n': '2022', 'v': '/year/2022'}, {'n': '2021', 'v': '/year/2021'}, {'n': '2020', 'v': '/year/2020'}, {'n': '2019', 'v': '/year/2019'}, {'n': '2018', 'v': '/year/2018'}, {'n': '2017', 'v': '/year/2017'}, {'n': '2016', 'v': '/year/2016'}, {'n': '2015', 'v': '/year/2015'}, {'n': '2014', 'v': '/year/2014'}, {'n': '2013', 'v': '/year/2013'}, {'n': '2012', 'v': '/year/2012'}, {'n': '2011', 'v': '/year/2011'}, {'n': '2010', 'v': '/year/2010'}]}, {'key': 'lang', 'name': '语言', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '普通话', 'v': '/lang/普通话'}, {'n': '英语', 'v': '/lang/英语'}, {'n': '粤语', 'v': '/lang/粤语'}, {'n': '韩语', 'v': '/lang/韩语'}, {'n': '日语', 'v': '/lang/日语'}, {'n': '泰语', 'v': '/lang/泰语'}, {'n': '其他', 'v': '/lang/其他'}]}, {'key': 'by', 'name': '排序', 'init': '/sortType/1/sortOrder/0', 'value': [{'n': '最近更新', 'v': '/sortType/1/sortOrder/0'}, {'n': '添加时间', 'v': '/sortType/2/sortOrder/0'}, {'n': '人气高低', 'v': '/sortType/3/sortOrder/0'}, {'n': '评分高低', 'v': '/sortType/4/sortOrder/0'}]}]}, {'type_id': '3', 'type_name': '综艺', 'filters': [{'key': 'type', 'name': '类型', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '国产综艺', 'v': '/type/69'}, {'n': '港台综艺', 'v': '/type/70'}, {'n': '日韩综艺', 'v': '/type/72'}, {'n': '欧美综艺', 'v': '/type/73'}]}, {'key': 'class', 'name': '剧情', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '真人秀', 'v': '/class/真人秀'}, {'n': '音乐', 'v': '/class/音乐'}, {'n': '脱口秀', 'v': '/class/脱口秀'}]}, {'key': 'area', 'name': '地区', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '中国大陆', 'v': '/area/中国大陆'}, {'n': '中国香港', 'v': '/area/中国香港'}, {'n': '中国台湾', 'v': '/area/中国台湾'}, {'n': '日本', 'v': '/area/日本'}, {'n': '韩国', 'v': '/area/韩国'}, {'n': '美国', 'v': '/area/美国'}, {'n': '其他', 'v': '/area/其他'}]}, {'key': 'year', 'name': '时间', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '2026', 'v': '/year/2026'}, {'n': '2025', 'v': '/year/2025'}, {'n': '2024', 'v': '/year/2024'}, {'n': '2023', 'v': '/year/2023'}, {'n': '2022', 'v': '/year/2022'}, {'n': '2021', 'v': '/year/2021'}, {'n': '2020', 'v': '/year/2020'}]}, {'key': 'lang', 'name': '语言', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '国语', 'v': '/lang/国语'}, {'n': '英语', 'v': '/lang/英语'}, {'n': '粤语', 'v': '/lang/粤语'}, {'n': '韩语', 'v': '/lang/韩语'}, {'n': '日语', 'v': '/lang/日语'}, {'n': '其他', 'v': '/lang/其他'}]}, {'key': 'by', 'name': '排序', 'init': '/sortType/1/sortOrder/0', 'value': [{'n': '最近更新', 'v': '/sortType/1/sortOrder/0'}, {'n': '添加时间', 'v': '/sortType/2/sortOrder/0'}, {'n': '人气高低', 'v': '/sortType/3/sortOrder/0'}, {'n': '评分高低', 'v': '/sortType/4/sortOrder/0'}]}]}, {'type_id': '4', 'type_name': '动漫', 'filters': [{'key': 'type', 'name': '类型', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '国产动漫', 'v': '/type/75'}, {'n': '日韩动漫', 'v': '/type/76'}, {'n': '欧美动漫', 'v': '/type/77'}]}, {'key': 'class', 'name': '剧情', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '喜剧', 'v': '/class/喜剧'}, {'n': '科幻', 'v': '/class/科幻'}, {'n': '热血', 'v': '/class/热血'}, {'n': '冒险', 'v': '/class/冒险'}, {'n': '动作', 'v': '/class/动作'}, {'n': '运动', 'v': '/class/运动'}, {'n': '战争', 'v': '/class/战争'}, {'n': '儿童', 'v': '/class/儿童'}]}, {'key': 'area', 'name': '地区', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '中国大陆', 'v': '/area/中国大陆'}, {'n': '日本', 'v': '/area/日本'}, {'n': '美国', 'v': '/area/美国'}, {'n': '其他', 'v': '/area/其他'}]}, {'key': 'year', 'name': '时间', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '2026', 'v': '/year/2026'}, {'n': '2025', 'v': '/year/2025'}, {'n': '2024', 'v': '/year/2024'}, {'n': '2023', 'v': '/year/2023'}, {'n': '2022', 'v': '/year/2022'}, {'n': '2021', 'v': '/year/2021'}, {'n': '2020', 'v': '/year/2020'}, {'n': '2019', 'v': '/year/2019'}, {'n': '2018', 'v': '/year/2018'}, {'n': '2017', 'v': '/year/2017'}, {'n': '2016', 'v': '/year/2016'}, {'n': '2015', 'v': '/year/2015'}, {'n': '2014', 'v': '/year/2014'}, {'n': '2013', 'v': '/year/2013'}, {'n': '2012', 'v': '/year/2012'}, {'n': '2011', 'v': '/year/2011'}, {'n': '2010', 'v': '/year/2010'}]}, {'key': 'lang', 'name': '语言', 'init': '', 'value': [{'n': '全部', 'v': ''}, {'n': '国语', 'v': '/lang/国语'}, {'n': '英语', 'v': '/lang/英语'}, {'n': '日语', 'v': '/lang/日语'}, {'n': '其他', 'v': '/lang/其他'}]}, {'key': 'by', 'name': '排序', 'init': '/sortType/1/sortOrder/0', 'value': [{'n': '最近更新', 'v': '/sortType/1/sortOrder/0'}, {'n': '添加时间', 'v': '/sortType/2/sortOrder/0'}, {'n': '人气高低', 'v': '/sortType/3/sortOrder/0'}, {'n': '评分高低', 'v': '/sortType/4/sortOrder/0'}]}]}]


def _md5_hex(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _sha1_hex(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _clean_text(raw):
    if raw is None:
        return ""
    return re.sub(r"[\r\n\t]+", " ", str(raw)).strip()


def _split_tags(raw):
    if raw is None:
        return []
    s = str(raw)
    for ch in ("，", "、", ";", "；"):
        s = s.replace(ch, ",")
    out = []
    for part in s.split(","):
        p = part.strip()
        if p:
            out.append(p)
    return out


def _format_status(meta):
    clean = _clean_text(meta)
    if clean:
        return BRAND + " | " + clean
    return BRAND


def _status_raw(row):
    try:
        is_movie = int(row.get("typeId1")) == 1
    except Exception:
        is_movie = False
    if is_movie:
        return row.get("vodVersion")
    return row.get("vodRemarks")


def _quote_path(value):
    parts = str(value).split("/")
    return "/".join(quote(part, safe="!*'()") for part in parts)


def _extract_rsc_list(html_text):
    if not html_text:
        return []
    for marker in ('\\"list\\":[', '"list":['):
        start = 0
        while True:
            idx = html_text.find(marker, start)
            if idx == -1:
                break
            bracket_pos = idx + len(marker) - 1
            depth = 0
            end_pos = -1
            limit = min(len(html_text), bracket_pos + 150000)
            for i in range(bracket_pos, limit):
                c = html_text[i]
                if c == "[":
                    depth += 1
                elif c == "]":
                    depth -= 1
                    if depth == 0:
                        end_pos = i + 1
                        break
            if end_pos != -1:
                chunk = html_text[bracket_pos:end_pos]
                if "vodId" in chunk:
                    clean = chunk.replace('\\"', '"').replace('\\\\', '\\')
                    try:
                        data = json.loads(clean)
                    except Exception:
                        data = None
                    if isinstance(data, list) and data and isinstance(data[0], dict) and "vodId" in data[0]:
                        return data
            start = idx + len(marker)
    return []


def _episode_name(name):
    return str(name or "").replace("$", "_").replace("#", "_")


class Spider(BaseSpider):
    def __init__(self):
        self.host = DEFAULT_HOST

    def init(self, extend=""):
        cfg = {}
        if isinstance(extend, dict):
            cfg = extend
        elif isinstance(extend, str) and extend:
            try:
                cfg = json.loads(extend)
            except Exception:
                cfg = {}
        custom = ""
        if isinstance(cfg, dict):
            custom = str(cfg.get("host", "") or "").strip()
        if custom and custom.startswith("http"):
            self.host = custom.rstrip("/")
        else:
            self.host = DEFAULT_HOST
        return True

    def getName(self):
        return "华视影院"

    def isVideoFormat(self, url):
        low = str(url or "").lower()
        return (".m3u8" in low) or (".mp4" in low) or (".flv" in low) or (".mpd" in low)

    def manualVideoCheck(self):
        return False

    def _base_headers(self):
        return {
            "User-Agent": SITE_UA,
            "Referer": self.host + "/",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

    def _sign(self, params_str):
        t = str(int(time.time() * 1000))
        if params_str:
            data = params_str + "&key=" + SIGN_KEY + "&t=" + t
        else:
            data = "key=" + SIGN_KEY + "&t=" + t
        return t, _sha1_hex(_md5_hex(data))

    def _fetch_json(self, path, params_str):
        headers = self._base_headers()
        t, sign = self._sign(params_str)
        headers["t"] = t
        headers["sign"] = sign
        try:
            resp = requests.get(self.host + path, headers=headers, timeout=TIMEOUT)
            if resp.status_code < 200 or resp.status_code >= 300:
                return None
            return resp.json()
        except Exception:
            return None

    def _fetch_text(self, url):
        try:
            resp = requests.get(url, headers=self._base_headers(), timeout=TIMEOUT)
            if resp.status_code < 200 or resp.status_code >= 300:
                return ""
            return resp.text or ""
        except Exception:
            return ""

    def _to_page(self, pg):
        try:
            page = int(pg)
        except Exception:
            page = 1
        if page < 1:
            page = 1
        return page

    def _card(self, row):
        card = {
            "vod_id": str(row.get("vodId")),
            "vod_name": str(row.get("vodName") or ""),
            "vod_pic": str(row.get("vodPic") or ""),
            "vod_remarks": _format_status(_status_raw(row)),
            "style": {"type": "rect", "ratio": POSTER_RATIO},
        }
        genres = _split_tags(row.get("vodClass"))
        if genres:
            card["vod_class"] = ",".join(genres)
        return card

    def _rows_to_cards(self, rows):
        cards = []
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and row.get("vodId") is not None and str(row.get("vodId")) != "":
                    cards.append(self._card(row))
        return cards

    def _page_form(self, page, cards, limit):
        if cards:
            return {"page": page, "pagecount": page + 1, "limit": limit, "total": (page + 1) * limit, "list": cards}
        return {"page": page, "pagecount": page, "limit": 1, "total": 0, "list": []}

    def homeContent(self, filter):
        classes = [{"type_id": c["type_id"], "type_name": c["type_name"]} for c in CATEGORIES_DATA]
        result = {"class": classes}
        if filter:
            filters = {}
            for c in CATEGORIES_DATA:
                rows = []
                for row in c["filters"]:
                    rows.append({
                        "key": row["key"],
                        "name": row["name"],
                        "init": row["init"],
                        "value": [dict(o) for o in row["value"]],
                    })
                filters[c["type_id"]] = rows
            result["filters"] = filters
        return result

    def homeVideoContent(self):
        data = self._fetch_json("/api/mw-movie/anonymous/home/hotSearch", "")
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return {"list": []}
        return {"list": self._rows_to_cards(rows)}

    def categoryContent(self, tid, pg, filter, extend):
        page = self._to_page(pg)
        category_id = str(tid or "").strip() or "1"
        ext = extend if isinstance(extend, dict) else {}
        sub = ""
        for key in FILTER_ORDER:
            val = ext.get(key)
            if val:
                sub += str(val)
        url = self.host + "/vod/show/id/" + category_id + _quote_path(sub) + "/page/" + str(page)
        html = self._fetch_text(url)
        rows = _extract_rsc_list(html)
        return self._page_form(page, self._rows_to_cards(rows), PAGE_SIZE)

    def searchContent(self, key, quick, pg="1"):
        page = self._to_page(pg)
        keyword = str(key or "")
        params_str = "keyword=" + keyword + "&pageNum=" + str(page) + "&pageSize=" + str(SEARCH_PAGE_SIZE)
        path = "/api/mw-movie/anonymous/video/searchByWord?keyword=" + quote(keyword, safe="!*'()") + "&pageNum=" + str(page) + "&pageSize=" + str(SEARCH_PAGE_SIZE)
        data = self._fetch_json(path, params_str)
        rows = None
        if isinstance(data, dict):
            inner = data.get("data")
            if isinstance(inner, dict):
                result = inner.get("result")
                if isinstance(result, dict):
                    rows = result.get("list")
        if not isinstance(rows, list):
            return self._page_form(page, [], SEARCH_PAGE_SIZE)
        return self._page_form(page, self._rows_to_cards(rows), SEARCH_PAGE_SIZE)

    def _brand_block(self):
        lines = [
            "分享者在线",
            "导演：分享者",
            "当前主站：" + self.host,
            "━" * 28,
            "━" * 7,
        ]
        return "\n".join(lines)

    def _summary(self, data, genres, item_id):
        lines = [self._brand_block()]
        content = data.get("vodContent")
        content = "" if content is None else str(content).strip()
        if content:
            lines.append(content)
        else:
            lines.append("标题：" + str(data.get("vodName") or ""))
            cat_text = "、".join(genres) if genres else str(data.get("typeName") or "")
            lines.append("分类：" + cat_text)
            lines.append("片源：华视影院")
            lines.append("编号：" + item_id)
        return "\n".join(lines)

    def detailContent(self, ids):
        raw = ""
        if isinstance(ids, (list, tuple)) and ids:
            raw = str(ids[0])
        elif ids:
            raw = str(ids)
        if not raw:
            return {"list": [], "msg": DETAIL_FAIL_TEXT}
        data = self._fetch_json("/api/mw-movie/anonymous/video/detail?id=" + raw, "id=" + raw)
        inner = data.get("data") if isinstance(data, dict) else None
        if not isinstance(inner, dict):
            return {"list": [], "msg": DETAIL_FAIL_TEXT}
        item_id = raw
        genres = _split_tags(inner.get("vodClass"))
        actors = _split_tags(inner.get("vodActor"))
        if not actors:
            actors = ["分享者在线"]
        pic = str(inner.get("vodPic") or "")
        episodes = []
        play_list = inner.get("episodeList")
        if not isinstance(play_list, list):
            play_list = []
        for i, ep in enumerate(play_list):
            if not isinstance(ep, dict) or ep.get("nid") is None:
                continue
            nm = ep.get("name")
            nm = "" if nm is None else str(nm)
            nm = _episode_name(nm)
            if not nm:
                sort_val = ep.get("sort")
                nm = str(sort_val) if sort_val is not None else str(i + 1)
            env = {"vodId": item_id, "nid": str(ep.get("nid"))}
            episodes.append(nm + "$" + json.dumps(env, ensure_ascii=False))
        content = self._summary(inner, genres, item_id)
        remarks = _format_status(_status_raw(inner))
        if episodes:
            play_url = "#".join(episodes)
        else:
            content = content + "\n" + NO_SOURCE_TEXT
            play_url = "暂无播放源$" + json.dumps({"notice": NO_SOURCE_TEXT}, ensure_ascii=False)
            remarks = NO_SOURCE_TEXT
        year = inner.get("vodYear")
        year_text = "" if year is None else str(year)
        vod = {
            "vod_id": raw,
            "vod_name": str(inner.get("vodName") or ""),
            "vod_pic": pic,
            "vod_bg": pic,
            "vod_background": pic,
            "vod_banner": pic,
            "vod_year": year_text if (year_text and year_text != "0") else "",
            "vod_remarks": remarks,
            "vod_actor": ",".join(actors),
            "vod_director": "分享者影视",
            "vod_content": content,
            "vod_play_from": LINE_NAME,
            "vod_play_url": play_url,
        }
        if genres:
            vod["vod_class"] = ",".join(genres)
        return {"list": [vod]}

    def playerContent(self, flag, id, vipFlags):
        raw = str(id or "").strip()
        env = None
        if raw.startswith("{"):
            try:
                obj = json.loads(raw)
            except Exception:
                obj = None
            if isinstance(obj, dict):
                if obj.get("notice"):
                    return {"parse": 0, "msg": str(obj["notice"])}
                env = obj
        if env is None:
            return {"parse": 0, "jx": 0, "url": "", "msg": "缺少播放标识"}
        vod_id = str(env.get("vodId") or "")
        nid = str(env.get("nid") or "")
        if not vod_id or not nid:
            return {"parse": 0, "jx": 0, "url": "", "msg": "缺少播放标识"}
        params_str = "id=" + vod_id + "&nid=" + nid
        data = self._fetch_json("/api/mw-movie/anonymous/v2/video/episode/url?id=" + vod_id + "&nid=" + nid, params_str)
        play_url = ""
        if isinstance(data, dict):
            inner = data.get("data")
            if isinstance(inner, dict):
                lst = inner.get("list")
                if isinstance(lst, list) and lst and isinstance(lst[0], dict) and lst[0].get("url"):
                    play_url = str(lst[0]["url"])
        if not play_url:
            return {"parse": 0, "jx": 0, "url": "", "msg": "未能提取到播放地址"}
        headers = {"User-Agent": SITE_UA, "Referer": self.host + "/"}
        return {"parse": 0, "jx": 0, "url": play_url, "header": headers}

    def liveContent(self, url):
        return ""

# --- System Signature ---
#‍​​‌‌​‌​‌​​‌‌​‌‌​​​‌‌​​‌​​​‌‌​​‌‌​​‌‌​‌‌​​​‌‌​‌​‌​​‌‌‌​​‌​​‌‌​​​‌​​‌‌​​‌​​​‌‌​​‌​‍



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = []

_TVBOX_ZY_ENABLED = True
_TVBOX_ZY_CDN = ["ffzy", "feifei", "yzzy", "cdnlz", "lzzy", "lzcdn", "lz-cdn", "bfzy", "rrcdnbf", "fengbao", "ffvip", "7bbffvip", "modujx", "modudm", "mujizybf", "jisuzy", "jisuzyv", "zuidazy", "wsyzym3u8", "xluuss", "bfvvs", "dytt", "phimgood", "ryiplay", "ryplay", "ruyijx", "gsuus", "guangsuzy", "maowushi", "ukuzi", "niuniuzy", "rstu6", "mzm3u8", "ppqrrs", "qqqrst", "hhuus", "bdzybf", "bfikuncdn", "wlcdn88", "dious", "ly166", "xgplay", "taopianplay", "kuktxu", "2767.org", "892539", "czzyplay", "yyzy", "bfllvip", "wgslsw", "exoz"]
_TVBOX_ZY_API = "/api\\.php/(provide|providedown)|/inc/api_mac|provide/vod|providedown/vod"
_TVBOX_ZY_CODES = ["BD", "BF", "CZ", "FF", "GS", "HH", "HN", "IK", "IQY", "JS", "JY", "KC", "LZ", "MD", "MT", "MY", "MZ", "NN", "PL", "RY", "SD", "SN", "TK", "UK", "WJ", "WL", "XL", "YH", "YZ"]
_TVBOX_ZY_KW = ["量子", "非凡", "暴风", "魔都", "极速", "最大", "蜗牛", "影库", "红牛", "新浪", "光速", "如意", "卧龙", "无界", "人尽", "牛牛", "猫屋", "电影天堂", "天堂", "4K资源", "索尼", "无尽", "魔爪", "猫眼", "快车", "百度", "ikun", "速播", "站外", "西瓜", "淘宝片", "天空", "卧龙", "拍律", "xiguam3u8", "ikm3u8", "tpm3u8", "rym3u8", "taopian", "厂长", "优质", "天涯", "八戒", "闪电", "幼稚", "bfzym3u8", "ffzym3u8", "lzym3u8", "fym3u8", "jsm3u8"]
_TVBOX_ZY_NEG = ["官方", "自营", "自有", "正版"]

def _tvbox_is_zy_url(url, flag=''):
    import re, urllib.parse, base64
    u = str(url or '')
    f = str(flag or '').strip()
    low_u = u.lower()
    for kw in _TVBOX_ZY_KW:
        if kw.lower().endswith('m3u8') and kw.lower() in low_u:
            return True
    if re.search(_TVBOX_ZY_API, u, re.I):
        return True
    # 播放地址可能是多集拼接串：'第01集$https://a.com/x.m3u8#第02集$https://b.com/y.m3u8'
    # 必须逐段提取 URL 再取 host，不能对整个串 urlparse（取不到 host）。
    hosts = set()
    for seg in re.split(r'[#$]', u):
        seg = seg.strip()
        if seg.startswith('http://') or seg.startswith('https://'):
            try:
                parsed = urllib.parse.urlparse(seg)
                h = (parsed.hostname or '').lower()
            except Exception:
                h = ''; parsed = None
            # 本地代理型脚本（如 APP影院1）：真实地址藏在 url= 参数里，
            # 需解码后再提取 host，否则只会拿到 127.0.0.1 而漏判。
            if parsed and h in ('127.0.0.1', 'localhost', '::1'):
                qs = urllib.parse.parse_qs(parsed.query)
                real = (qs.get('url') or [''])[0]
                if real.startswith('//'): real = 'https:' + real
                if real.startswith('http://') or real.startswith('https://'):
                    try:
                        rh = (urllib.parse.urlparse(real).hostname or '').lower()
                    except Exception:
                        rh = ''
                    if rh: hosts.add(rh)
            if h:
                hosts.add(h)
            # 中转缓存型：真实 URL 拼在路径里（/cache/https://cdn/...），
            # 取内层 host（如 47电影天堂 dl.gybkw.com/cache/https://c1.7bbffvip.com）。
            im = re.search(r'/(https?://[^/?#]+)', seg)
            if im:
                ih = re.match(r'https?://([^/?]+)', im.group(1))
                if ih:
                    hosts.add(ih.group(1).split(':')[0].lower())
            # Base64 跳转参数（如 haopianwang u=aHR0...）：解码后再取真实 host。
            for bm in re.finditer(r'[?&](?:u|url|v|link)=([A-Za-z0-9_-]{16,}={0,2})', seg):
                try:
                    raw = base64.urlsafe_b64decode(bm.group(1) + '=' * (-len(bm.group(1)) % 4)).decode('utf-8', 'ignore').strip()
                    if raw.startswith('http'):
                        rh = (urllib.parse.urlparse(raw).hostname or '').lower()
                        if rh: hosts.add(rh)
                except Exception:
                    pass
    for h in hosts:
        for p in _TVBOX_ZY_CDN:
            if re.search(r'(^|[.\-_])' + re.escape(p), h, re.I):
                return True
        if re.search(r'(^|[.\-_])lzv\d+', h, re.I):
            return True
    if hosts:
        return False  # 有真实 host 但没命中 CDN → 自有线路，不靠名字
    # 无 host（占位符型脚本，detail 给相对路径/id）：回退到线路名判定。
    # 官方/自营字样优先豁免，避免误伤。
    if any(neg in f for neg in _TVBOX_ZY_NEG):
        return False
    if f.upper() in _TVBOX_ZY_CODES:
        return True
    if any(kw in f for kw in _TVBOX_ZY_KW):
        return True
    if re.search(r'(?i)\b(LZ|FF|BF|HF|HN|YZ|DY|MY|JS|IK|WL|TK|IQY|XL|WJ|BD|DB|SB|SN|MZ|PL)(?:线路|线)', f):
        return True
    if re.search(r'(?i)\b[A-Z]{1,5}yun\b', f):
        return True
    return False

_TVBOX_PARSE_ENABLED = True
_TVBOX_PARSE_NAMES = ["腾讯", "腾讯视频", "qq", "爱奇艺", "爱奇艺视频", "iqiyi", "qiyi", "优酷", "优酷视频", "youku", "芒果TV", "芒果", "mgtv", "哔哩哔哩", "B站", "bilibili", "搜狐视频", "乐视视频", "PPTV", "咪咕视频", "央视频", "华数"]
_TVBOX_PARSE_HOSTS = ["v.qq.com", "film.qq.com", "iqiyi.com", "qiyipic.com", "youku.com", "mgtv.com", "bilibili.com", "b23.tv", "sohu.com", "le.com", "pptv.com", "miguvideo.com", "cntv.cn", "wasu.com"]

def _tvbox_is_parse_url(url, flag=''):
    import re
    u = str(url or '')
    f = str(flag or '')
    m = re.match(r'https?://([^/?]+)', u)
    if m:
        h = m.group(1).split(':')[0].lower()
        for p in _TVBOX_PARSE_HOSTS:
            if h == p or h.endswith('.' + p):
                return True
    for n in _TVBOX_PARSE_NAMES:
        if n.lower() in f.lower():
            return True
    return False

def _tvbox_filter_lines(result, drop):
    if not isinstance(result, dict):
        return result
    items = result.get('list')
    if isinstance(items, list):
        for item in items:
            _tvbox_filter_item(item, drop)
    else:
        _tvbox_filter_item(result, drop)
    return result

def _tvbox_filter_item(item, drop):
    froms = item.get('vod_play_from') or ''
    urls = item.get('vod_play_url') or ''
    if not isinstance(froms, str) or not isinstance(urls, str):
        return
    if '$$$' not in froms:
        return
    parts_from = [f.strip() for f in froms.split('$$$')]
    parts_url = urls.split('$$$')
    if len(parts_from) != len(parts_url):
        return
    if _TVBOX_ZY_ENABLED or _TVBOX_PARSE_ENABLED:
        keep = [(f, u) for f, u in zip(parts_from, parts_url)
                if f not in drop
                and not (_TVBOX_ZY_ENABLED and _tvbox_is_zy_url(u, f))
                and not (_TVBOX_PARSE_ENABLED and _tvbox_is_parse_url(u, f))]
    else:
        keep = [(f, u) for f, u in zip(parts_from, parts_url) if f not in drop]
    if not keep:
        # 全部线路均不可播：严格过滤不保留资源站/需解析线路，置空播放列表。
        item['vod_play_from'] = ''
        item['vod_play_url'] = ''
        return
    if len(keep) == len(parts_from):
        return
    item['vod_play_from'] = '$$$'.join(f for f, _ in keep)
    item['vod_play_url'] = '$$$'.join(u for _, u in keep)

def _tvbox_apply(cls):
    fn = getattr(cls, 'detailContent', None)
    if fn is None:
        return
    def wrapper(self, *a, _fn=fn, **k):
        return _tvbox_filter_lines(_fn(self, *a, **k), _TVBOX_DROP_LINES)
    setattr(cls, 'detailContent', wrapper)

_tvbox_apply(Spider)

# ---- TVBox 成人分类过滤（自动生成，勿改） ----
_TVBOX_CAT_BLOCK = ["伦理"]
_TVBOX_CAT_IDS = []
_TVBOX_CAT_VALUES = ["/type/83"]
_TVBOX_CAT_TITLES = ["金瓶梅"]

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
