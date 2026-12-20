#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""千千音乐 TVBox Python 单源（music.91q.com Web API 版）。"""

import base64
import gzip
import hashlib
import json
import time
import urllib.parse
import urllib.request

try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        pass


class Spider(BaseSpider):
    BASE = "https://music.91q.com"
    APPID = "16073360"
    SECRET = "0b50b02fd0d73a9c4c8c3a781c30845f"
    UA = ("Mozilla/5.0 (Linux; Android 10; TVBox) "
          "AppleWebKit/537.36 Chrome/124 Safari/537.36")

    # 首页分类，每项 (显示名, 搜索关键词)。
    CATEGORIES = [
        ("新歌推荐", "新歌"),
        ("经典金曲", "经典"),
        ("怀旧老歌", "老歌"),
        ("英文歌曲", "英文"),
        ("说唱",     "说唱"),
        ("古风",     "古风"),
        ("民谣",     "民谣"),
        ("摇滚",     "摇滚"),
        ("电子音乐", "电子"),
        ("影视原声", "影视"),
        ("轻音乐",   "轻音乐"),
        ("热门歌手", "歌手"),
    ]

    # 音质档位，按码率从高到低，(rate_key, 显示名)。
    RATES = [
        ("3000", "无损FLAC"),
        ("320",  "极高320K"),
        ("128",  "标准128K"),
        ("64",   "省流64K"),
    ]

    # 搜索每页请求量，过滤 VIP 后取前 PAGE_SIZE 条。
    SEARCH_PAGE_SIZE = 50
    PAGE_SIZE = 20

    def __init__(self):
        try:
            super(Spider, self).__init__()
        except Exception:
            pass
        self.timeout = 18
        self.headers = {
            "User-Agent": self.UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Encoding": "gzip, deflate",
            "Referer": "https://music.91q.com/",
            "from": "web",
        }

    def getName(self):
        return "千千音乐"

    def init(self, extend=""):
        try:
            cfg = json.loads(extend) if isinstance(extend, str) and extend.strip() else extend
            if isinstance(cfg, dict):
                self.timeout = max(5, min(60, int(cfg.get("timeout", self.timeout))))
                if cfg.get("user_agent"):
                    self.headers["User-Agent"] = str(cfg["user_agent"])
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    #  签名 & 请求
    # ------------------------------------------------------------------ #

    def _sign(self, params):
        """对请求参数做 MD5 签名，返回含 sign / timestamp / appid 的完整字典。"""
        params = dict(params)
        params["appid"] = self.APPID
        params["timestamp"] = str(int(time.time()))
        keys = sorted(params.keys())
        raw = "&".join("{}={}".format(k, params[k]) for k in keys)
        params["sign"] = hashlib.md5(
            (raw + self.SECRET).encode("utf-8")).hexdigest()
        return params

    def _api(self, path, params=None):
        """发送 GET 请求并返回 JSON。"""
        params = self._sign(params or {})
        url = self.BASE + path + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers=self.headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as res:
            raw = res.read()
            if res.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            return json.loads(raw.decode("utf-8", "replace"))

    def _fetch_text(self, url):
        """直接获取纯文本内容（如歌词文件）。"""
        req = urllib.request.Request(url, headers={"User-Agent": self.UA})
        with urllib.request.urlopen(req, timeout=self.timeout) as res:
            raw = res.read()
            if res.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            return raw.decode("utf-8", "replace")

    # ------------------------------------------------------------------ #
    #  辅助方法
    # ------------------------------------------------------------------ #

    @staticmethod
    def _pack(kind, value):
        raw = json.dumps(value, ensure_ascii=False,
                         separators=(",", ":")).encode()
        return kind + ":" + base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @staticmethod
    def _unpack(value, kind):
        text, prefix = str(value or ""), kind + ":"
        if not text.startswith(prefix):
            return None
        raw = text[len(prefix):]
        return json.loads(base64.urlsafe_b64decode(
            (raw + "=" * (-len(raw) % 4)).encode()).decode())

    @staticmethod
    def _result(items, page=1, more=False, size=20):
        page = max(1, int(page))
        return {"list": items, "page": page,
                "pagecount": page + 1 if more else page,
                "limit": size,
                "total": (page - 1) * size + len(items) + (size if more else 0),
                "parse": 0, "jx": 0}

    @staticmethod
    def _safe_name(name):
        return str(name or "播放").replace("$", " ").replace("#", " ")

    def _artists(self, track):
        return " / ".join(
            str(a.get("name") or "")
            for a in track.get("artist") or [] if isinstance(a, dict) and a.get("name"))

    def _track_card(self, track, prefix=""):
        """将 API 返回的单曲对象转为 TVBox 卡片。"""
        if not isinstance(track, dict) or not track.get("TSID"):
            return None
        tsid = str(track["TSID"])
        name = str(track.get("title") or "未知歌曲")
        artists = self._artists(track)
        album = str(track.get("albumTitle") or "")
        remark = prefix + ((" · " + artists) if prefix and artists else artists or album)
        return {
            "vod_id": self._pack("song", {"tsid": tsid, "name": name}),
            "vod_name": name,
            "vod_pic": str(track.get("pic") or ""),
            "vod_remarks": remark,
        }

    def _available_rates(self, track):
        """返回曲目可用码率列表，按从高到低排列。"""
        all_rate = track.get("allRate") or []
        if not isinstance(all_rate, list):
            all_rate = []
        rate_strs = [str(r) for r in all_rate]
        return [(k, label) for k, label in self.RATES if k in rate_strs] or self.RATES

    # ------------------------------------------------------------------ #
    #  搜索（过滤 VIP 歌曲）
    # ------------------------------------------------------------------ #

    def _search_tracks(self, keyword, page=1, size=None):
        """搜索并过滤 VIP 歌曲，返回 (原始响应, 免费曲目列表, 是否还有更多)。"""
        size = size or self.SEARCH_PAGE_SIZE
        payload = {"word": keyword, "type": 1,
                   "pageNo": page, "pageSize": size}
        data = self._api("/v1/search", payload)
        raw_tracks = (data.get("data") or {}).get("typeTrack") or []
        api_more = bool(int((data.get("data") or {}).get("haveMore") or 0))
        # 过滤 VIP 歌曲（isVip=1），只保留免费可播的。
        free_tracks = [t for t in raw_tracks
                       if isinstance(t, dict) and int(t.get("isVip") or 0) == 0]
        return data, free_tracks, api_more

    # ------------------------------------------------------------------ #
    #  TVBox 接口
    # ------------------------------------------------------------------ #

    def homeContent(self, filter):
        classes = [{"type_id": "search_" + kw, "type_name": name}
                   for name, kw in self.CATEGORIES]
        return {"class": classes, "filters": {}}

    def homeVideoContent(self):
        try:
            _, tracks, _ = self._search_tracks("新歌", 1)
            cards = [c for c in (self._track_card(t, "新歌") for t in tracks[:self.PAGE_SIZE]) if c]
            return self._result(cards, 1, False, max(1, len(cards)))
        except Exception:
            return self._result([], 1)

    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = max(1, int(pg or 1))
            keyword = str(tid).replace("search_", "", 1) if str(tid).startswith("search_") else str(tid)
            _, tracks, api_more = self._search_tracks(keyword, page)
            page_tracks = tracks[:self.PAGE_SIZE]
            cards = [c for c in (self._track_card(t, keyword) for t in page_tracks) if c]
            # 如果过滤后不足一页但 API 说还有更多，则允许翻页。
            have_more = api_more and len(tracks) >= len(page_tracks)
            return self._result(cards, page, have_more, self.PAGE_SIZE)
        except Exception:
            return self._result([], int(pg or 1))

    def searchContent(self, key, quick, pg="1"):
        return self.searchContentPage(key, quick, pg)

    def searchContentPage(self, key, quick, pg="1"):
        try:
            page, keyword = max(1, int(pg or 1)), str(key or "").strip()
            if not keyword:
                return self._result([], 1)
            _, tracks, api_more = self._search_tracks(keyword, page)
            page_tracks = tracks[:self.PAGE_SIZE]
            cards = [c for c in (self._track_card(t) for t in page_tracks) if c]
            have_more = api_more and len(tracks) >= len(page_tracks)
            return self._result(cards, page, have_more, self.PAGE_SIZE)
        except Exception:
            return self._result([], 1)

    # ------------------------------------------------------------------ #
    #  详情 & 播放
    # ------------------------------------------------------------------ #

    def _tracklink(self, tsid, rate=None):
        params = {"TSID": str(tsid)}
        if rate:
            params["rate"] = str(rate)
        return (self._api("/v1/song/tracklink", params) or {}).get("data") or {}

    def _song_detail(self, packed):
        info = self._unpack(packed, "song") or {}
        tsid = info.get("tsid") or packed
        name = info.get("name") or "千千音乐"

        # 调 tracklink 获取曲目完整信息。
        track = self._tracklink(tsid)
        if not track:
            track = {"TSID": tsid, "title": name}

        title = str(track.get("title") or name)
        artists = self._artists(track)
        album = str(track.get("albumTitle") or "未知专辑")
        pic = str(track.get("pic") or "")
        duration = int(track.get("duration") or 0)
        is_vip = int(track.get("isVip") or 0)

        # 获取可用码率。
        rates = self._available_rates(track)

        # 尝试获取歌词。
        lyric_text = ""
        lyric_url = str(track.get("lyric") or "")
        if lyric_url:
            try:
                lyric_text = self._fetch_text(lyric_url)
            except Exception:
                pass

        # 生成多音质播放线路。
        sources, urls = [], []
        if is_vip:
            # VIP 歌曲无法播放，提示用户。
            content_prefix = "[VIP歌曲，暂不支持播放]\n"
        else:
            content_prefix = ""
        for rate_key, rate_label in rates:
            sources.append(rate_label)
            urls.append(
                self._safe_name(title) + "$a:" + tsid + ":" + rate_key)

        vod = {
            "vod_id": packed,
            "vod_name": title + (" [VIP]" if is_vip else ""),
            "vod_pic": pic,
            "type_name": "音乐",
            "vod_actor": artists,
            "vod_remarks": "%02d:%02d" % (duration // 60, duration % 60) if duration else "",
            "vod_content": content_prefix + "专辑：" + album + "\n" + lyric_text,
            "vod_play_from": "$$$".join(sources) if sources else "千千音乐",
            "vod_play_url": "$$$".join(urls) if urls else
                            self._safe_name(title) + "$a:" + tsid + ":128",
        }
        return vod

    def detailContent(self, array):
        value = str(array[0] if isinstance(array, (list, tuple)) else array)
        try:
            return {"list": [self._song_detail(value)], "parse": 0, "jx": 0}
        except Exception:
            tsid = value.split(":")[-1] if ":" in value else value
            return {"list": [{
                "vod_id": value, "vod_name": "千千音乐",
                "vod_play_from": "千千音乐",
                "vod_play_url": "播放$a:" + tsid + ":128",
            }], "parse": 0, "jx": 0}

    def playerContent(self, flag, pid, vipFlags):
        value = str(pid or "")
        try:
            if value.startswith("a:"):
                _, tsid, rate = value.split(":", 2)
            else:
                tsid, rate = value, "128"

            # 1. 先尝试用户选择的码率。
            data = self._tracklink(tsid, rate)
            url = str(data.get("path") or "")

            # 2. 指定码率失败，逐个尝试所有可用码率。
            if not url:
                all_rate = data.get("allRate") or []
                for try_rate in all_rate:
                    if str(try_rate) == str(rate):
                        continue
                    try_data = self._tracklink(tsid, try_rate)
                    try_url = str(try_data.get("path") or "")
                    if try_url:
                        url = try_url
                        break

            # 3. 仍无 URL，尝试不带 rate 参数的默认调用。
            if not url:
                data = self._tracklink(tsid)
                url = str(data.get("path") or "")

            if not url:
                return {"parse": 1, "jx": 0, "url": value, "header": {}}

            return {
                "parse": 0, "jx": 0, "url": url, "music_player": 1,
                "header": {
                    "User-Agent": self.headers["User-Agent"],
                    "Referer": "https://music.91q.com/",
                },
            }
        except Exception:
            return {"parse": 1, "jx": 0, "url": value, "header": {}}

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def localProxy(self, params):
        return [404, "text/plain", b""]


if __name__ == "__main__":
    s = Spider()
    print(json.dumps(s.homeContent(True), ensure_ascii=False, indent=2))
    print("---")
    print(json.dumps(s.homeVideoContent(), ensure_ascii=False, indent=2)[:800])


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
