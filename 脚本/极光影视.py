# -*- coding: utf-8 -*-
"""
极光影视 - hellociqryx6e.com
Next.js SPA 站点，数据全部走异步 JSON 接口（非服务端渲染），需签名。

关键结论（已实测验证）：
1. 接口前缀 /api/mw-movie，业务接口在 /anonymous/** 下。
2. 请求签名（前端 webpack 模块 5055/49858 中提取）：
   sign = SHA1( MD5( 待签串 ) )
   - GET ：待签串 = 参数按 key 升序拼成 "k=v&k=v"（过滤空值）+ "&key={KEY}&t={ms}"
   - 无参数：待签串 = "key={KEY}&t={ms}"
   - 其中 KEY = cb808529bae6b6be45ecfab29a4889bc，t 为毫秒时间戳
   请求头需带：sign / t / deviceId / client-type
3. 核心接口：
   - 分类  /anonymous/get/filer/type            无参
   - 列表  /anonymous/video/list                 pageNum, pageSize, type1[, type2]
   - 搜索  /anonymous/video/searchByWord         pageNum, pageSize, keyword
   - 详情  /anonymous/video/detail               id                 -> episodeList[{nid,name,sort}]
   - 播放  /anonymous/v2/video/episode/url       id, nid            -> list[{resolution,url,...}]
   播放接口返回真实 m3u8 直链（带 auth_key，有时效，需实时取，不做长期缓存）。
"""
import re
import json
import time
import uuid
import hashlib
import requests

try:
    from base.spider import Spider
except ImportError:
    class Spider(object):
        def __init__(self):
            pass


class Spider(Spider):
    # ==================== 基础配置 ====================
    name = "极光影视"
    base_url = "https://hellociqryx6e.com"
    api_prefix = "/api/mw-movie"
    sign_key = "cb808529bae6b6be45ecfab29a4889bc"

    searchable = 1
    quickSearch = 1
    filterable = 1

    # 分类（typeId -> 名称），体育直播(ID=7)非点播，不纳入
    class_name = ["电影", "电视剧", "综艺", "动漫", "短剧"]
    class_url = ["1", "2", "3", "4", "88"]
    CATEGORY_NAMES = {
        "1": "电影", "2": "电视剧", "3": "综艺", "4": "动漫", "88": "短剧",
    }

    # 子类筛选（ti=电影/电视剧/综艺/动漫 的题材），来自 /anonymous/v1/get/filer/list
    FILTERS = {
        "1": [("22", "喜剧"), ("23", "动作"), ("30", "科幻"), ("26", "爱情"),
              ("27", "悬疑"), ("87", "奇幻"), ("37", "剧情"), ("28", "恐怖"),
              ("29", "战争"), ("31", "犯罪"), ("34", "动画"), ("35", "纪录片")],
        "2": [("48", "国产剧"), ("49", "香港剧"), ("50", "韩国剧"), ("51", "欧美剧"),
              ("52", "台湾剧"), ("53", "日本剧"), ("54", "海外剧"), ("55", "泰国剧")],
        "3": [("64", "国内综艺"), ("65", "国外综艺")],
        "4": [("69", "国产动漫"), ("70", "日韩动漫"), ("71", "欧美动漫"), ("72", "港台动漫")],
        "88": [("75", "短剧")],
    }

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "client-type": "2",
        "Referer": "https://hellociqryx6e.com/",
    }

    play_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Referer": "https://hellociqryx6e.com/",
        "Accept": "*/*",
    }

    def __init__(self):
        super().__init__()
        self._session = requests.Session()
        self._session.headers.update(self.headers)
        self._device_id = str(uuid.uuid4())
        self._play_cache = {}
        self._cache_ttl = 300          # 播放直链有时效，缓存 5 分钟
        self._last_req_time = 0
        self._min_req_interval = 0.6

    # ==================== 工具方法 ====================
    def _log(self, msg):
        print("[%s] %s" % (self.name, msg))

    def _clean_html(self, text):
        if not text:
            return ""
        text = re.sub(r'<[^>]+>', '', text)
        text = text.replace('&nbsp;', ' ').replace('&amp;', '&')
        return re.sub(r'\s+', ' ', text).strip()

    # ==================== 签名 ====================
    @staticmethod
    def _filter_empty(params):
        out = {}
        for k, v in (params or {}).items():
            if v is None or v == "" or v == "undefined" or v == "null":
                continue
            out[k] = v
        return out

    def _sign_headers(self, params, method="GET"):
        params = self._filter_empty(params)
        t = str(int(time.time() * 1000))
        if params:
            if method.upper() == "GET":
                param_str = "&".join("%s=%s" % (k, params[k]) for k in sorted(params))
            else:
                param_str = json.dumps(params, ensure_ascii=False, separators=(",", ":"))
            raw = "%s&key=%s&t=%s" % (param_str, self.sign_key, t)
        else:
            raw = "key=%s&t=%s" % (self.sign_key, t)
        md5_hex = hashlib.md5(raw.encode("utf-8")).hexdigest()
        sign = hashlib.sha1(md5_hex.encode("utf-8")).hexdigest()
        headers = {
            "sign": sign,
            "t": t,
            "deviceId": self._device_id,
            "client-type": "2",
        }
        return headers, params

    # ==================== 请求封装 ====================
    def _apply_req_delay(self):
        now = time.time()
        elapsed = now - self._last_req_time
        if 0 < elapsed < self._min_req_interval:
            time.sleep(self._min_req_interval - elapsed)
        self._last_req_time = time.time()

    def _get_json(self, path, params=None, max_retry=2, timeout=15):
        url = self.base_url + self.api_prefix + path
        for attempt in range(max_retry):
            try:
                self._apply_req_delay()
                headers, p = self._sign_headers(params or {}, "GET")
                headers.update(self.headers)
                resp = self._session.get(url, headers=headers, params=p, timeout=timeout)
                data = resp.json()
                if data.get("code") == 200:
                    return data.get("data")
                self._log("接口异常 %s: %s" % (path, data.get("msg")))
                return None
            except Exception as e:
                self._log("请求失败 %s (%s/%s): %s" % (path, attempt + 1, max_retry, e))
                if attempt < max_retry - 1:
                    time.sleep(0.8 + attempt)
        return None

    # ==================== 列表解析 ====================
    def _parse_item(self, it):
        vod_id = str(it.get("vodId"))
        name = it.get("vodName") or ""
        remarks = it.get("vodRemarks") or ""
        if not remarks:
            remarks = it.get("vodVersion") or ""
        if not remarks:
            remarks = it.get("vodSerial") or ""
        return {
            "vod_id": vod_id,
            "vod_name": name,
            "vod_pic": it.get("vodPic") or "",
            "vod_remarks": remarks,
        }

    # ==================== TVBox 核心方法 ====================
    def init(self, extend=''):
        self._log("初始化完成 signKey=%s" % self.sign_key)

    def homeContent(self, filter=False):
        result = {
            "class": [
                {"type_id": tid, "type_name": name}
                for tid, name in self.CATEGORY_NAMES.items()
            ]
        }
        if filter:
            filters = {}
            for tid, opts in self.FILTERS.items():
                filters[tid] = [{
                    "key": "type2",
                    "name": "类型",
                    "value": [{"n": n, "v": v} for v, n in opts],
                }]
            result["filters"] = filters
        return result

    def homeVideoContent(self):
        try:
            data = self._get_json("/anonymous/video/list", {"pageNum": 1, "pageSize": 30, "type1": 1})
            lst = (data or {}).get("list") or []
            return {"list": [self._parse_item(x) for x in lst]}
        except Exception as e:
            self._log("homeVideoContent异常: %s" % e)
            return {"list": []}

    def categoryContent(self, tid, pg, filter=False, content=None):
        try:
            pg = max(1, int(pg or 1))
            if str(tid) not in self.CATEGORY_NAMES:
                return {"list": [], "page": pg, "pagecount": 1, "limit": 24, "total": 0}
            params = {"pageNum": pg, "pageSize": 24, "type1": int(tid)}
            # 筛选子类
            if content and isinstance(content, dict) and content.get("type2"):
                params["type2"] = content["type2"]
            self._log("分类请求: type1=%s pg=%s" % (tid, pg))
            data = self._get_json("/anonymous/video/list", params)
            if not data:
                return {"list": [], "page": pg, "pagecount": 1, "limit": 24, "total": 0}
            videos = [self._parse_item(x) for x in (data.get("list") or [])]
            total_page = data.get("totalPage") or 1
            total = data.get("totalCount") or 0
            return {
                "list": videos,
                "page": pg,
                "pagecount": total_page,
                "limit": 24,
                "total": total,
            }
        except Exception as e:
            self._log("categoryContent异常: %s" % e)
            return {"list": [], "page": pg, "pagecount": 1, "limit": 24, "total": 0}

    def searchContent(self, key, quick=False, pg="1"):
        pg = max(1, int(pg or 1))
        keyword = str(key or "").strip()
        if not keyword:
            return {"page": pg, "pagecount": 1, "limit": 0, "total": 0, "list": []}
        try:
            params = {"pageNum": pg, "pageSize": 24, "keyword": keyword}
            self._log("搜索请求: %s pg=%s" % (keyword, pg))
            data = self._get_json("/anonymous/video/searchByWord", params)
            result = (data or {}).get("result") or {}
            lst = result.get("list") or []
            videos = [self._parse_item(x) for x in lst]
            if not quick:
                key_lower = keyword.lower()

                def _score(v):
                    name = (v.get("vod_name") or "").lower()
                    if name == key_lower:
                        return 0
                    if name.startswith(key_lower):
                        return 1
                    if key_lower in name:
                        return 2
                    return 3
                videos = sorted(videos, key=_score)
            return {
                "list": videos,
                "page": pg,
                "pagecount": result.get("totalPage") or 1,
                "limit": 24,
                "total": result.get("totalCount") or 0,
            }
        except Exception as e:
            self._log("searchContent异常: %s" % e)
            return {"list": [], "page": pg, "pagecount": 1, "limit": 24, "total": 0}

    def detailContent(self, ids):
        try:
            vod_id = ids[0] if isinstance(ids, list) else str(ids)
            vod_id = str(vod_id).split("-")[0]
            self._log("详情请求: %s" % vod_id)
            d = self._get_json("/anonymous/video/detail", {"id": vod_id})
            if not d:
                return {"list": []}

            vod_name = d.get("vodName") or "未知"
            eps = d.get("episodeList") or []
            if not eps:
                self._log("无播放源")
                return {"list": []}

            # 单线路：集数按 sort 排序，链接用 "vodId-nid"
            eps_sorted = sorted(eps, key=lambda x: x.get("sort") or 0)
            ep_items = []
            for ep in eps_sorted:
                ep_name = ep.get("name") or str(ep.get("sort") or "")
                link = "%s-%s" % (vod_id, ep.get("nid"))
                ep_items.append("%s$%s" % (ep_name, link))

            # 线路名：电影多为"蓝光"，剧集多为"线路1"
            is_movie = str(d.get("typeId1")) == "1" and len(eps_sorted) <= 1
            source_name = "蓝光" if is_movie else "线路1"

            vod_play_url = "#".join(ep_items)

            video = {
                "vod_id": vod_id,
                "vod_name": vod_name,
                "vod_pic": d.get("vodPic") or "",
                "vod_year": str(d.get("vodYear") or ""),
                "vod_area": d.get("vodArea") or "",
                "vod_actor": d.get("vodActor") or "",
                "vod_director": d.get("vodDirector") or "",
                "vod_content": self._clean_html(d.get("vodContent") or ""),
                "vod_remarks": d.get("vodRemarks") or d.get("vodVersion") or "",
                "vod_play_from": source_name,
                "vod_play_url": vod_play_url,
            }
            self._log("详情解析成功: %s 集数: %d" % (vod_name, len(ep_items)))
            return {"list": [video]}
        except Exception as e:
            self._log("detailContent异常: %s" % e)
            return {"list": []}

    def playerContent(self, flag, id, vipFlags=None):
        try:
            parts = str(id).split("-")
            if len(parts) != 2:
                return {"parse": 0, "url": "", "header": ""}
            vod_id, nid = parts
            cache_key = "%s-%s" % (vod_id, nid)
            now = time.time()
            if cache_key in self._play_cache:
                url, ts = self._play_cache[cache_key]
                if now - ts < self._cache_ttl:
                    return {"parse": 0, "url": url, "header": self.play_headers.copy()}

            data = self._get_json("/anonymous/v2/video/episode/url", {"id": vod_id, "nid": nid})
            play_url = ""
            if data:
                urls = data.get("list") or []
                # 优先取分辨率最高的一条
                urls = [u for u in urls if u.get("url")]
                urls.sort(key=lambda u: u.get("resolution") or 0, reverse=True)
                if urls:
                    play_url = urls[0]["url"]
            if not play_url:
                return {"parse": 0, "url": "", "header": ""}

            self._play_cache[cache_key] = (play_url, now)
            is_direct = bool(re.search(r'\.(m3u8|mp4|flv|ts|mkv)([?#&]|$)', play_url, re.I))
            self._log("播放URL: %s... parse=%d" % (play_url[:80], 0 if is_direct else 1))
            if is_direct:
                return {"parse": 0, "url": play_url, "header": self.play_headers.copy()}
            return {"parse": 1, "url": play_url, "header": ""}
        except Exception as e:
            self._log("playerContent异常: %s" % e)
            return {"parse": 0, "url": "", "header": ""}

    def getName(self):
        return self.name

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    def localProxy(self, param):
        pass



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
_TVBOX_CAT_VALUES = []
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
