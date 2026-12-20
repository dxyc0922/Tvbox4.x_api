# -*- coding: utf-8 -*-
# by @嗷呜
"""闪爪影视（FongMi/CatVod Python）Spider。"""

import base64
import json
import random
import re
import sys

sys.path.append("..")
from base.spider import Spider as BaseSpider


class Spider(BaseSpider):
    """闪爪影视 API 源。"""

    name = "闪爪影视"
    domain_url = "http://osstexll.oss-rg-china-mainland.aliyuncs.com/domainPath.json"
    fallback_host = "http://82.156.118.137:88/"
    page_size = 40
    request_timeout = 12

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.host = self.fallback_host.rstrip("/")
        self.headers = {
            "User-Agent": "okhttp/4.12.0",
            "client": "app",
            "deviceType": "Android",
            "Content-Type": "application/json;charset=UTF-8",
            "deviceId": "",
            "token": "",
        }
        self.user_id = ""

    def init(self, extend=""):
        """初始化当前域名和游客身份。extend 可指定备用域名。"""
        self.extend = extend or ""
        self.headers["deviceId"] = self.getdid()
        self.host = self._resolve_host(self.extend) or self.host
        self._init_visitor()
        return None

    def getName(self):
        return self.name

    def getDependence(self):
        return []

    def setExtendInfo(self, extend):
        self.extend = extend or ""
        return None

    def isVideoFormat(self, url):
        return bool(re.search(r"\.(?:m3u8|mp4|flv|ts)(?:\?|$)", str(url or ""), re.I))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        return None

    def homeContent(self, filter):
        data = self._post("/api/v1/app/screen/screenType")
        classes = []
        filters = {}
        for item in self._as_list(data.get("data")):
            type_id = str(item.get("id") or "")
            if not type_id:
                continue
            classes.append({"type_name": item.get("name") or type_id, "type_id": type_id})
            filters[type_id] = self._parse_filters(item)
        result = {"class": classes}
        if filter:
            result["filters"] = filters
        return result

    def homeVideoContent(self):
        groups = self._post("/api/v1/app/recommend/recommendList")
        videos = []
        seen = set()
        for group in self._as_list(groups.get("data")):
            group_id = group.get("id")
            if group_id is None:
                continue
            data = self._post(
                "/api/v1/app/recommend/recommendSubList",
                {"condition": group_id, "pageNum": 1, "pageSize": self.page_size},
            )
            for item in self._as_list((data.get("data") or {}).get("records")):
                video = self._parse_vod(item)
                if video and video["vod_id"] not in seen:
                    seen.add(video["vod_id"])
                    videos.append(video)
        return {"list": videos}

    def categoryContent(self, tid, pg, filter, extend):
        page = self._page_number(pg)
        condition = {
            "classify": "",
            "region": "",
            "sreecnTypeEnum": "NEWEST",
            "typeId": str(tid or ""),
            "year": "",
            "area": "",
            "type": "",
        }
        for key, value in (extend or {}).items():
            if key == "sort":
                condition["sreecnTypeEnum"] = value or "NEWEST"
            elif key in ("area", "year", "type"):
                if key == "area":
                    condition["region"] = value or ""
                elif key == "type":
                    condition["classify"] = value or ""
                else:
                    condition["year"] = value or ""
            elif key == "region":
                condition["region"] = value or ""
            elif key == "classify":
                condition["classify"] = value or ""
        data = self._post(
            "/api/v1/app/screen/screenMovie",
            {"condition": condition, "pageNum": page, "pageSize": self.page_size},
        )
        page_data = data.get("data") or {}
        return {
            "list": self._parse_list(page_data.get("records")),
            "page": page,
            "pagecount": self._as_int(page_data.get("pages"), 1),
            "limit": self._as_int(page_data.get("size"), self.page_size),
            "total": self._as_int(page_data.get("total"), 0),
        }

    def searchContent(self, key, quick, pg="1"):
        page = self._page_number(pg)
        data = self._post(
            "/api/v1/app/search/searchMovie",
            {"condition": {"value": str(key or "")}, "pageNum": page, "pageSize": self.page_size},
        )
        page_data = data.get("data") or {}
        return {
            "list": self._parse_list(page_data.get("records")),
            "page": page,
            "pagecount": self._as_int(page_data.get("pages"), 1),
            "limit": self._as_int(page_data.get("size"), self.page_size),
            "total": self._as_int(page_data.get("total"), 0),
        }

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        raw_id = str(ids[0])
        parts = raw_id.split("@@")
        video_id = parts[0]
        type_id = parts[-1] if len(parts) > 1 else ""
        payload = {"id": video_id, "source": 0, "typeId": type_id}

        desc_data = self._post("/api/v1/app/play/movieDesc", payload)
        details = self._post("/api/v1/app/play/movieDetails", payload)
        data = details.get("data") or {}
        desc = desc_data.get("data") or {}
        players = [p for p in self._as_list(data.get("moviePlayerList")) if p.get("id") is not None]

        play_from = []
        play_url = []
        for player in players:
            player_id = player.get("id")
            player_data = self._post_with_retry(
                "/api/v1/app/play/movieDetails",
                {**payload, "playerId": player_id},
            )
            episode_data = player_data.get("data") or {}
            episodes = self._as_list(episode_data.get("episodeList"))
            if not episodes:
                continue
            names = []
            for index, episode in enumerate(episodes):
                episode_id = episode.get("id")
                if episode_id is None:
                    continue
                name = str(episode.get("episode") or "第%s集" % (index + 1)).replace("$", "").replace("#", "")
                play_payload = {
                    "id": video_id,
                    "source": 0,
                    "typeId": type_id,
                    "playerId": player_id,
                    "episodeId": episode_id,
                }
                names.append("%s$%s" % (name, self._encode_play_id(play_payload)))
            if not names:
                continue
            play_from.append(str(player.get("moviePlayerName") or "线路%s" % player_id).replace("$", "").replace("#", ""))
            play_url.append("#".join(names))
            # 线路名与剧集组必须一一对应；不使用类属性保存临时状态，避免多实例污染。
            # 每个值均编码了影片、线路和剧集 ID，可直接交给 playerContent。
            if len(names) != len(episodes):
                self.log({"action": "episode_count_mismatch", "player_id": player_id, "episodes": len(episodes), "encoded": len(names)})

        vod = {
            "vod_id": raw_id,
            "vod_name": desc.get("name") or data.get("name") or "",
            "vod_pic": desc.get("cover") or data.get("cover") or "",
            "vod_content": desc.get("introduce") or data.get("introduce") or "",
            "vod_year": desc.get("year") or data.get("year") or "",
            "vod_area": desc.get("area") or data.get("area") or "",
            "vod_actor": desc.get("star") or data.get("star") or "",
            "vod_director": desc.get("director") or data.get("director") or "",
            "vod_score": desc.get("score") or data.get("score") or "",
            "type_name": desc.get("classify") or data.get("classify") or type_id,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [vod]}

    def playerContent(self, flag, id, vipFlags):
        payload = self._decode_play_id(id)
        if not payload:
            return {"parse": 0, "url": ""}
        details = self._post_with_retry("/api/v1/app/play/movieDetails", payload)
        data = details.get("data") or {}
        player_url = data.get("url") or ""
        if not player_url:
            return {"parse": 0, "url": ""}
        analysis = self._get(
            "/api/v1/app/play/analysisMovieUrl",
            {"playerUrl": player_url, "playerId": payload.get("playerId")},
        )
        media_url = analysis.get("data") or ""
        if not media_url:
            return {"parse": 0, "url": ""}
        if self.isVideoFormat(media_url):
            return {
                "parse": 0,
                "url": media_url,
                "header": {"User-Agent": self.headers["User-Agent"]},
            }
        if str(media_url).startswith(("http://", "https://")):
            # 少数线路只返回分享页（例如优酷），交由 App WebView 嗅探。
            return {
                "parse": 1,
                "url": media_url,
                "header": {"User-Agent": self.headers["User-Agent"]},
            }
        # 某些线路返回不透明播放令牌，analysisMovieUrl 仍原样返回令牌；
        # 这不是可播放网址，不能伪装成成功直链。
        self.log({"action": "player_url_unresolved", "flag": flag, "value_prefix": str(media_url)[:24]})
        return {"parse": 0, "url": ""}

    def localProxy(self, param):
        return [404, "text/plain", b""]

    def liveContent(self, url):
        return ""

    def action(self, action):
        return {}

    def _resolve_host(self, extend):
        candidates = []
        if extend:
            candidates.append(str(extend).strip())
        try:
            response = self.fetch(self.domain_url, headers=self.headers, timeout=self.request_timeout)
            data = response.json()
            candidates.extend(self._as_list(data.get("url")))
        except Exception as exc:
            self.log({"action": "domain_config_failed", "error": str(exc)})
        for candidate in candidates:
            host = str(candidate or "").strip().rstrip("/")
            if host.startswith(("http://", "https://")):
                return host
        return None

    def _init_visitor(self):
        try:
            data = self._get("/api/v1/app/user/visitorInfo")
            visitor = data.get("data") or {}
            self.user_id = str(visitor.get("id") or "")
            self.headers["token"] = visitor.get("token") or ""
            self.headers["deviceId"] = visitor.get("deviceid") or self.headers["deviceId"]
            return True
        except Exception as exc:
            self.log({"action": "visitor_init_failed", "error": str(exc)})
            return False

    def _post(self, path, payload=None):
        response = self.post(
            self.host + path,
            json=payload,
            headers=self.headers,
            timeout=self.request_timeout,
        )
        data = response.json()
        self._raise_api_error(data, path)
        return data

    def _get(self, path, params=None):
        response = self.fetch(
            self.host + path,
            params=params,
            headers=self.headers,
            timeout=self.request_timeout,
        )
        data = response.json()
        self._raise_api_error(data, path)
        return data

    def _post_with_retry(self, path, payload=None, attempts=2):
        last_error = None
        for attempt in range(attempts):
            try:
                return self._post(path, payload)
            except Exception as exc:
                last_error = exc
                if attempt + 1 < attempts:
                    self.log({"action": "api_retry", "path": path, "attempt": attempt + 1, "error": str(exc)})
        raise last_error

    def _raise_api_error(self, data, path):
        if not isinstance(data, dict):
            raise ValueError("invalid response: %s" % path)
        code = self._as_int(data.get("code"), 200)
        if code != 200:
            raise ValueError("api %s failed: %s" % (code, data.get("msg") or "unknown error"))

    def _parse_filters(self, item):
        key_map = {"地区": "area", "类型": "type", "年份": "year"}
        filters = []
        for group in self._as_list(item.get("children")):
            key = key_map.get(group.get("name"))
            if not key:
                continue
            values = [{"n": "全部", "v": ""}]
            for value in self._as_list(group.get("children")):
                values.append({"n": value.get("name") or "", "v": value.get("name") or ""})
            filters.append({"key": key, "name": group.get("name"), "value": values})
        filters.append(
            {
                "key": "sort",
                "name": "排序",
                "value": [
                    {"n": "最新", "v": "NEWEST"},
                    {"n": "热门", "v": "HOT"},
                    {"n": "收藏", "v": "COLLECT"},
                ],
            }
        )
        return filters

    def _parse_list(self, records):
        videos = []
        seen = set()
        for item in self._as_list(records):
            video = self._parse_vod(item)
            if video and video["vod_id"] not in seen:
                seen.add(video["vod_id"])
                videos.append(video)
        return videos

    def _parse_vod(self, item):
        if not isinstance(item, dict):
            return None
        video_id = item.get("id")
        name = item.get("name")
        if video_id is None or not name:
            return None
        type_id = item.get("typeId") or ""
        remarks = item.get("totalEpisode")
        return {
            "vod_id": "%s@@%s" % (video_id, type_id),
            "vod_name": name,
            "vod_pic": item.get("cover") or "",
            "vod_year": item.get("year") or "",
            "vod_area": item.get("area") or "",
            "vod_remarks": "" if remarks is None else str(remarks),
        }

    def _encode_play_id(self, payload):
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")

    def _decode_play_id(self, value):
        try:
            raw = str(value or "")
            raw += "=" * ((4 - len(raw) % 4) % 4)
            decoded = base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8")
            data = json.loads(decoded)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _page_number(self, page):
        try:
            return max(1, int(page or 1))
        except (TypeError, ValueError):
            return 1

    def _as_list(self, value):
        return value if isinstance(value, list) else []

    def _as_int(self, value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def getdid(self):
        did = self.getCache("ldid")
        if not did:
            did = "".join(random.choice("0123456789abcdef") for _ in range(16))
            self.setCache("ldid", did)
        return did



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["腾讯", "高清BF", "高清tt"]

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
