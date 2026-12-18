#!/usr/bin/python
# -*- coding: utf-8 -*-
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote, unquote, urlencode, urlparse
import requests
from base.spider import Spider

class Spider(Spider):
    def getName(self):
        return "洛雪TV"

    def init(self, extend=""):
        self.name = "洛雪TV"
        self.host = "https://tv.lxyy.club"
        self.headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36", "Referer": self.host + "/", "Accept": "application/json, text/plain, */*"}
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        self.img = "https://image.tmdb.org/t/p/w400"
        self.parser = "https://svip.qlplayer.cyou/?url="
        self.line_api = {}
        mb = {"sort_by": "popularity.desc", "primary_release_date_lte": "today", "include_adult": "false", "include_video": "false"}
        sb = {"sort_by": "popularity.desc", "first_air_date_lte": "today", "include_null_first_air_dates": "false", "include_adult": "false"}
        ab = dict(sb, with_genres="16")
        self.cm = {
            "movie-all": ("movie", {}), "movie-popular": ("movie", {}), "movie-latest": ("movie", {"sort_by": "primary_release_date.desc"}), "movie-rated": ("movie", {"sort_by": "vote_average.desc", "vote_count_gte": "200"}), "cn-movie": ("movie", {"with_original_language": "zh", "with_origin_country": "CN"}), "movie-action": ("movie", {"with_genres": "28"}), "movie-comedy": ("movie", {"with_genres": "35"}), "movie-romance": ("movie", {"with_genres": "10749"}), "movie-mystery": ("movie", {"with_genres": "9648"}), "movie-scifi": ("movie", {"with_genres": "878"}),
            "series-all": ("tv", {}), "series-hot": ("tv", {}), "series-latest": ("tv", {"sort_by": "first_air_date.desc"}), "series-rated": ("tv", {"sort_by": "vote_average.desc", "vote_count_gte": "200"}), "cn-tv": ("tv", {"with_original_language": "zh", "with_origin_country": "CN", "without_genres": "16"}), "series-korea": ("tv", {"with_origin_country": "KR"}), "series-japan": ("tv", {"with_origin_country": "JP"}), "series-western": ("tv", {"with_original_language": "en"}),
            "anime-all": ("tv", {"with_genres": "16"}), "anime-cn": ("tv", {"with_genres": "16", "with_original_language": "zh", "with_origin_country": "CN"}), "anime-japan": ("tv", {"with_genres": "16", "with_origin_country": "JP"}), "anime-western": ("tv", {"with_genres": "16", "with_original_language": "en"}), "anime-latest": ("tv", {"with_genres": "16", "sort_by": "first_air_date.desc"})
        }
        self.cats = [
            ("movie", mb), ("series", sb), ("anime", ab)
        ]
        self.classes = []
        for g, base in self.cats:
            for tid, lbl in {
                "movie": [("movie-all", "全部"), ("movie-popular", "热门"), ("movie-latest", "最新"), ("movie-rated", "高分"), ("cn-movie", "国产"), ("movie-action", "动作"), ("movie-comedy", "喜剧"), ("movie-romance", "爱情"), ("movie-mystery", "悬疑"), ("movie-scifi", "科幻")],
                "series": [("series-all", "全部"), ("series-hot", "热播"), ("series-latest", "最新"), ("series-rated", "高分"), ("cn-tv", "国产"), ("series-korea", "韩剧"), ("series-japan", "日剧"), ("series-western", "欧美")],
                "anime": [("anime-all", "全部"), ("anime-cn", "国漫"), ("anime-japan", "日漫"), ("anime-western", "欧美"), ("anime-latest", "最新")]
            }.get(g, []):
                self.classes.append({"type_id": tid, "type_name": lbl})
        if extend:
            try:
                p = json.loads(extend).get("proxy") if isinstance(extend, str) else extend.get("proxy")
                if p:
                    self.session.proxies = {k: v for k, v in p.items()} if isinstance(p, dict) else {"http": p, "https": p}
            except Exception:
                pass

    def _get(self, url):
        try:
            r = self.session.get(url, headers=self.headers, timeout=20, verify=False, proxies=self.session.proxies or None)
            return r.json() if r.status_code == 200 else {}
        except Exception:
            return {}

    def _tmdb(self, media, params, page):
        q = dict(params)
        q.update({"page": page, "language": "zh-CN"})
        return self._get(self.host + "/api/tmdb.php?path=discover/" + media + "&" + urlencode(q))

    def _item(self, v):
        name = v.get("title") or v.get("name") or ""
        return {"vod_id": quote(name), "vod_name": name, "vod_pic": (self.img + v["poster_path"]) if v.get("poster_path") else "", "vod_remarks": (v.get("release_date") or v.get("first_air_date") or "")[:4]}

    def _rank(self):
        d = self._get(self.host + "/api/ranking.php")
        return [{"vod_id": quote(v.get("title") or ""), "vod_name": v.get("title") or "", "vod_pic": (self.img + v["posterPath"]) if v.get("posterPath") else "", "vod_remarks": v.get("mediaType") or ""} for v in (d.get("items") or []) if v.get("title")]

    def homeContent(self, filter):
        return {"class": self.classes, "list": self._rank()[:30], "filters": {}}

    def homeVideoContent(self):
        return {"list": self._rank()[:40]}

    def categoryContent(self, tid, pg, filter, extend):
        pg = int(pg) if str(pg).isdigit() else 1
        media, params = self.cm.get(tid, ("movie", {}))
        d = self._tmdb(media, params, pg)
        items = [self._item(v) for v in (d.get("results") or [])]
        return {"page": pg, "pagecount": int(d.get("total_pages") or 1), "limit": len(items) or 20, "total": int(d.get("total_results") or 0), "list": items}

    def _join(self, eps):
        return "#".join(f"{self._clean(e.get('name') or str(i + 1))}${e.get('url')}" for i, e in enumerate(eps) if e.get("url"))

    @staticmethod
    def _clean(name):
        """去掉线路名/集名中可能导致播放器解析失败的 emoji 与特殊字符"""
        return re.sub(r"[^\w\u4e00-\u9fff .\-()+——]", "", str(name)).strip() or "线路"

    def _extend_vod(self, vod, dl, r):
        if not vod.get("vod_pic"):
            vod["vod_pic"] = dl.get("pic") or r.get("pic") or ""
        for k, f in (("vod_content", "content"), ("vod_director", "director"), ("vod_actor", "actor"), ("vod_area", "area"), ("vod_year", "year"), ("vod_remarks", "remarks")):
            if not vod.get(k) and dl.get(f):
                vod[k] = dl.get(f)
        if not vod.get("vod_remarks"):
            vod["vod_remarks"] = " / ".join(x for x in (r.get("remarks"), r.get("type"), str(r.get("year") or "")) if x)

    @staticmethod
    def _to_direct(url):
        """将自营 jlplayer 页面(/s/<hash>)转换为同源的 smart.m3u8 直链，绕开 shield 解析器"""
        m = re.search(r"jimaoys95\.com/s/([0-9a-f]+)", url)
        if m:
            return "https://jimaoys94.com/public/playback/%s/smart.m3u8" % m.group(1)
        return url

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        raw = ids[0]
        name = unquote(raw.split(":", 3)[-1] if raw.startswith("tmdb:") else raw)
        d = self._get(self.host + "/api/proxy.php?action=search&wd=" + quote(name))
        rs = (d.get("results") or [])[:8]
        if not rs:
            return {"list": []}
        vod = {"vod_id": raw, "vod_name": name, "vod_pic": "", "vod_play_from": "", "vod_play_url": ""}
        fs, us = [], []

        def fetch(r):
            return r, self._get(self.host + "/api/proxy.php?action=detail&source=" + quote(str(r.get("source") or "")) + "&id=" + quote(str(r.get("id") or "")))

        done = {}
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(fetch, r): (r.get("source"), r.get("id")) for r in rs}
            for fut in as_completed(futs):
                r, dd = fut.result()
                done[(r.get("source"), r.get("id"))] = dd
        for r in rs:
            dd = done.get((r.get("source"), r.get("id"))) or {}
            dls = dd.get("details") or [] if isinstance(dd, dict) else []
            if not dls:
                continue
            dl = dls[0]
            self._extend_vod(vod, dl, r)
            api = dl.get("player_api") or ""
            src_name = self._clean(dl.get("source_name") or r.get("source_name") or str(r.get("source") or "线路"))
            groups = dl.get("episodes") or []
            if len(groups) <= 1:
                eps = groups[0].get("episodes") or [] if groups else []
                if not eps:
                    pu = dl.get("play_url") or ""
                    eps = [{"name": x.split("$")[0], "url": self._to_direct(x.split("$", 1)[1])} for x in pu.split("#") if "$" in x]
                else:
                    eps = [dict(e, url=self._to_direct(e.get("url") or "")) for e in eps]
                u = self._join(eps)
                if u:
                    fs.append(src_name)
                    us.append(u)
                    self.line_api[src_name] = api
            else:
                for g in groups:
                    eps = g.get("episodes") or []
                    eps = [dict(e, url=self._to_direct(e.get("url") or "")) for e in eps]
                    u = self._join(eps)
                    if u:
                        ln = self._clean(f"{src_name}-{g.get('group') or '线路'}")
                        fs.append(ln)
                        us.append(u)
                        self.line_api[ln] = api
        if not fs:
            return {"list": []}
        vod["vod_play_from"] = "$$$".join(fs)
        vod["vod_play_url"] = "$$$".join(us)
        return {"list": [vod]}

    def searchContent(self, key, quick, pg="1"):
        d = self._get(self.host + "/api/proxy.php?action=search&wd=" + quote(key) + "&page=" + str(pg))
        items = []
        for r in (d.get("results") or []):
            nm = r.get("name") or ""
            if not nm:
                continue
            rm = " / ".join(x for x in (r.get("remarks"), r.get("type"), str(r.get("year") or "")) if x)
            items.append({"vod_id": quote(nm), "vod_name": nm, "vod_pic": r.get("pic") or "", "vod_remarks": rm})
        return {"list": items, "page": int(pg) if str(pg).isdigit() else 1}

    def playerContent(self, flag, id, vipFlags):
        api = self.line_api.get(flag) or ""
        if re.search(r"\.(?:m3u8|mp4)(?:$|[?#])", urlparse(id).path, re.I):
            return {"parse": 0, "url": id, "header": json.dumps({})}
        if not api:
            api = self.parser
        return {"parse": 1, "url": api + quote(id, safe=""), "header": json.dumps({})}


# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["360资源", "4k60帧", "ikun", "电影天堂", "魔都"]

_TVBOX_ZY_ENABLED = True
_TVBOX_ZY_CDN = ["ffzy", "feifei", "yzzy", "cdnlz", "lzzy", "lzcdn", "lz-cdn", "bfzy", "rrcdnbf", "fengbao", "ffvip", "7bbffvip", "modujx", "modudm", "mujizybf", "jisuzy", "jisuzyv", "zuidazy", "wsyzym3u8", "xluuss", "bfvvs", "dytt", "phimgood", "ryiplay", "ryplay", "ruyijx", "gsuus", "guangsuzy", "maowushi", "ukuzi", "niuniuzy", "rstu6", "mzm3u8", "ppqrrs", "qqqrst", "hhuus", "bdzybf", "bfikuncdn", "wlcdn88", "dious", "ly166", "xgplay", "taopianplay", "kuktxu", "2767.org", "892539", "czzyplay", "yyzy", "bfllvip", "wgslsw"]
_TVBOX_ZY_API = "/api\\.php/(provide|providedown)|/inc/api_mac|provide/vod|providedown/vod"
_TVBOX_ZY_CODES = ["BD", "BF", "CZ", "FF", "GS", "HH", "HN", "IK", "IQY", "JS", "JY", "KC", "LZ", "MD", "MT", "MY", "MZ", "NN", "PL", "RY", "SD", "SN", "TK", "UK", "WJ", "WL", "XL", "YH", "YZ"]
_TVBOX_ZY_KW = ["量子", "非凡", "暴风", "魔都", "极速", "最大", "蜗牛", "影库", "红牛", "新浪", "光速", "如意", "卧龙", "无界", "人尽", "牛牛", "猫屋", "电影天堂", "天堂", "4K资源", "索尼", "无尽", "魔爪", "猫眼", "快车", "百度", "ikun", "速播", "站外", "西瓜", "淘宝片", "天空", "卧龙", "拍律", "xiguam3u8", "ikm3u8", "tpm3u8", "rym3u8", "taopian", "厂长", "优质", "天涯", "八戒", "闪电", "幼稚", "bfzym3u8", "ffzym3u8", "lzym3u8", "fym3u8"]
_TVBOX_ZY_NEG = ["官方", "自营", "自有", "正版"]

def _tvbox_is_zy_url(url, flag=''):
    import re, urllib.parse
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
_TVBOX_CAT_BLOCK = ["电影"]
_TVBOX_CAT_IDS = []

def _tvbox_cat_hit(value):
    text = str(value or "")
    for name in _TVBOX_CAT_BLOCK:
        if name and name in text:
            return True
    return False

def _tvbox_cat_text(item):
    if not isinstance(item, dict):
        return ""
    return " ".join(str(item.get(k) or "") for k in ("type_name", "vod_class", "class", "category"))

def _tvbox_cat_item_hit(item):
    if not isinstance(item, dict):
        return False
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

def _tvbox_install_cat_filter(cls):
    originals = {}
    for name in ("homeContent", "categoryContent", "homeVideoContent", "searchContent"):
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
            if str(tid) in blocked_ids(self):
                pg = kw.get("pg") or (a[0] if a else 1)
                try:
                    pg = int(pg)
                except Exception:
                    pg = 1
                return {"list": [], "page": pg, "pagecount": 1, "limit": 0, "total": 0}
            return _tvbox_cat_filter_payload(originals["categoryContent"](self, tid, *a, **kw))
        setattr(cls, "categoryContent", category)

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
