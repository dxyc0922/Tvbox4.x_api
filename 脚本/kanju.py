# coding=utf-8
# !/usr/bin/python
"""看剧AI (kanju72.com) spider.

站點已由蘋果 CMS 改為 SPA；所有資料來自 /v1 API，請求需要 HMAC 簽名。
"""
import hashlib
import hmac
import json
import requests
import secrets
import time
import urllib.parse

from base.spider import Spider


class Spider(Spider):
    API_KEY = "557d0e4ae929f438da6bd84412374e6086b8af09b3fed54bf22601d5bf8c54a0"

    def getName(self):
        return "看剧AI"

    def init(self, extend=""):
        # 主站使用 www.kanju.ai；kanju72.com 保留为同源备用站。
        # 两个域名使用同一套网站 API，但偶尔会出现单站点 CDN/缓存无结果。
        self.host = "https://www.kanju.ai"
        self._api_hosts = [
            "https://www.kanju.ai",
            "https://kanju.ai",
            "https://kanju72.com",
        ]
        self._home_sections = {}
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": self.host + "/",
        }
        self.log("看剧AI API 爬虫初始化完成")

    def isVideoFormat(self, url):
        return any(x in (url or "").lower() for x in (".m3u8", ".mp4", ".flv"))

    def manualVideoCheck(self):
        return False

    def _api_get(self, path):
        """调用主站签名 GET API；主站空结果或失败时自动切备用站。"""
        last = {}
        for host in self._api_hosts:
            try:
                data = self._api_request("GET", path, host=host)
                last = data if isinstance(data, dict) else {}
                # 搜索和首页若返回空数据，继续访问备用域名；详情等接口
                # 只要返回了对象就视为成功，避免把合法的电影空剧集误判。
                is_empty_listing = (
                    (path.startswith("/v1/browse/catalog") and not data.get("cards")) or
                    (path == "/v1/feed/home" and not data.get("sections"))
                )
                if not data.get("error") and not is_empty_listing:
                    return data
            except Exception as e:
                self.log("API站点 {} 请求失败: {}".format(host, e))
        return last

    def _api_request(self, method, path, body=None, host=None):
        """调用网站签名 API；播放线路需要 POST resolve-line 二次换取媒体地址。"""
        ts = str(int(time.time() * 1000))
        nonce = secrets.token_hex(16)
        raw = "{}\n{}\n{}\n{}".format(method, path, ts, nonce)
        signature = hmac.new(self.API_KEY.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()
        host = host or self.host
        headers = self.headers.copy()
        headers["Referer"] = host + "/"
        headers.update({
            "X-AI-Movie-Site-Host": urllib.parse.urlparse(host).netloc,
            "x-ai-movie-timestamp": ts,
            "x-ai-movie-nonce": nonce,
            "x-ai-movie-signature": signature,
            "Content-Type": "application/json",
        })
        if method == "POST":
            # 部分 ok影视 版本的 Spider.fetch 只封裝 GET，因此 POST 使用 requests，
            # 避免把 postData 當成未知參數而直接失敗。
            rsp = requests.post(host + path, headers=headers,
                                data=json.dumps(body or {}, ensure_ascii=False), timeout=15)
        else:
            # GET 也使用 requests 并设定超时；部分 Spider.fetch 实现没有
            # 超时参数，主站故障时会把一次搜索卡死而不是进入备用站。
            rsp = requests.get(host + path, headers=headers, timeout=15)
        text = getattr(rsp, "text", "")
        if not text and getattr(rsp, "content", None):
            text = rsp.content.decode("utf-8", errors="ignore")
        try:
            return json.loads(text or "{}")
        except Exception:
            raise RuntimeError("{} 返回非JSON (HTTP {})".format(host, getattr(rsp, "status_code", "?")))

    def homeContent(self, filter):
        # 不在 Spider 内预写分类；栏目 ID 和名称必须来自网站首页 feed。
        result = {"class": [], "filters": {}}
        try:
            data = self._api_get("/v1/feed/home")
            cards = []
            self._home_sections = {}
            for section in data.get("sections", []):
                # 网站首页的排列顺序就是 sections 的顺序；保留栏目标题，
                # 供后续字段映射使用，但不伪造网站不存在的内容。
                section_id = section.get("id") or section.get("title")
                section_title = section.get("title") or section_id or ""
                section_cards = []
                for card in section.get("cards", []):
                    item = dict(card)
                    item["_section_title"] = section.get("title") or ""
                    item["_section_subtitle"] = section.get("subtitle") or ""
                    cards.append(item)
                    section_cards.append(item)
                if section_id and section_title:
                    self._home_sections[str(section_id)] = section_cards
                    result["class"].append({
                        "type_id": str(section_id),
                        "type_name": str(section_title),
                    })
            result["list"] = self._cards_to_videos(cards)
        except Exception as e:
            self.log("首页获取出错: {}".format(e))
            result["list"] = []
        return result

    def homeVideoContent(self):
        return self.homeContent(False)

    def categoryContent(self, tid, pg, filter, extend):
        try:
            # 首页栏目分类直接使用网站 feed 返回的真实 section，不转换成
            # 自定义的 series/anime/movie 等分类。
            section_cards = self._home_sections.get(str(tid))
            if section_cards is not None:
                page = int(pg or 1)
                limit = 20
                start = (page - 1) * limit
                videos = self._cards_to_videos(section_cards[start:start + limit])
                return {
                    "list": videos,
                    "page": page,
                    "pagecount": max(1, (len(section_cards) + limit - 1) // limit),
                    "limit": limit,
                    "total": len(section_cards),
                }
            params = {"kind": str(tid), "page": str(pg), "limit": "20"}
            if isinstance(extend, dict):
                params.update({k: v for k, v in extend.items() if v})
            path = "/v1/browse/catalog?" + urllib.parse.urlencode(params)
            data = self._api_get(path)
            videos = self._cards_to_videos(data.get("cards", []))
            pagination = data.get("pagination", {})
            return {"list": videos, "page": int(pg),
                    "pagecount": int(pagination.get("total_pages", 999) or 999),
                    "limit": 20, "total": int(pagination.get("total", 0) or 0)}
        except Exception as e:
            self.log("分类内容获取出错: {}".format(e))
            return {"list": [], "page": int(pg), "pagecount": 0, "limit": 20, "total": 0}

    def searchContent(self, key, quick, pg="1"):
        """现行搜索接口：/v1/browse/catalog?q=...&intent=catalog_search。"""
        try:
            key = (key or "").strip()
            if not key:
                return {"list": []}
            query = urllib.parse.urlencode({"q": key, "page": str(pg), "limit": "20", "intent": "catalog_search"})
            path = "/v1/browse/catalog?" + query
            self.log("搜索API: {}".format(self.host + path))
            data = self._api_get(path)
            return {"list": self._cards_to_videos(data.get("cards", []))}
        except Exception as e:
            self.log("搜索出错: {}".format(e))
            return {"list": []}

    def detailContent(self, ids):
        try:
            vid = ids[0]
            path = "/v1/catalog/{}?episodes=window&episode_limit=200".format(urllib.parse.quote(vid, safe=""))
            data = self._api_get(path)
            return {"list": [self._catalog_to_detail(data, vid)]}
        except Exception as e:
            self.log("详情获取出错: {}".format(e))
            return {"list": []}

    def playerContent(self, flag, id, vipFlags):
        """按網站播放來源選擇 line option，再返回該來源的 resolve ticket。"""
        try:
            token = str(id or "").split("$", 1)[-1]
            data = self._api_get("/v1/playback/resolve/{}?view=compact".format(urllib.parse.quote(token, safe="")))
            options = data.get("line_options", [])
            # flag 就是詳情頁輸出的 provider_name，例如「1080P-官方S」。
            # 不再按固定下標或自訂名稱猜測解析站點。
            wanted = str(flag or "").strip()
            preferred = next((x for x in options
                              if str(x.get("provider_name") or x.get("label") or "").strip() == wanted), None)
            default = next((x for x in options if x.get("selected")), None)
            # 保留用户选中的来源优先级；该来源失效时，按网站线路顺序自动尝试其他来源。
            candidates = []
            for item in [preferred, default] + options:
                if item and item not in candidates:
                    candidates.append(item)
            for selected in candidates:
                url = selected.get("url", "")
                if not url.startswith("resolve://"):
                    if url.startswith(("http://", "https://")):
                        return {"parse": 0, "playUrl": "", "url": url}
                    continue
                ticket = url[len("resolve://"):]
                resolved = self._api_request(
                    "POST", "/v1/playback/resolve-line?view=compact", {"ticket": ticket})
                real_url = (resolved.get("line") or {}).get("url") or ""
                if real_url.startswith(("http://", "https://")):
                    return {"parse": 0, "playUrl": "", "url": real_url}
            return {"parse": 1, "playUrl": "", "url": ""}
        except Exception as e:
            self.log("播放链接获取出错: {}".format(e))
            return {"parse": 1, "playUrl": "", "url": ""}

    def _cards_to_videos(self, cards):
        result, seen = [], set()
        for card in cards or []:
            vid = card.get("selected_variant_id") or card.get("id") or card.get("default_variant_id")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            kind_names = {
                "series": "电视剧",
                "anime": "动漫",
                "variety": "综艺",
                "movie": "电影",
                "short_drama": "短剧",
            }
            actors = card.get("actors") or []
            directors = card.get("directors") or []
            genres = card.get("genres") or []
            result.append({
                "vod_id": vid,
                # title 是网站卡片实际显示名称（包含“第X季”时不能改成 normalized_title）。
                "vod_name": card.get("title") or card.get("normalized_title") or "",
                "vod_pic": card.get("poster_url") or card.get("carousel_url") or "",
                "vod_remarks": card.get("remarks") or "",
                "vod_year": str(card.get("year") or ""),
                "type_name": kind_names.get(card.get("content_kind"), card.get("content_kind") or ""),
                "vod_area": card.get("area") or "",
                "vod_lang": card.get("language") or "",
                "vod_actor": ",".join(str(x) for x in actors if x),
                "vod_director": ",".join(str(x) for x in directors if x),
                "vod_class": ",".join(str(x) for x in genres if x),
                "vod_score": str(card.get("heat_value") or ""),
                "vod_content": card.get("description") or card.get("_section_subtitle") or "",
            })
        return result

    def _catalog_to_detail(self, data, vid):
        episodes = data.get("episodes") or []
        # 详情接口本身只返回 episodes；网站播放页的真实线路在 resolve API 中。
        # 用首集查询 provider_name，完全按网站当前返回的线路名称输出。
        source_names = []
        first_token = next((ep.get("token") or ep.get("id") for ep in episodes), "")
        if first_token:
            try:
                resolved = self._api_get("/v1/playback/resolve/{}".format(
                    urllib.parse.quote(first_token, safe="")))
                for option in resolved.get("line_options", []):
                    name = option.get("provider_name") or option.get("label")
                    if name and name not in source_names:
                        source_names.append(name)
            except Exception as e:
                self.log("读取播放来源失败: {}".format(e))
        if not source_names:
            source_names = ["自动优选"]

        groups = {name: [] for name in source_names}
        for ep in episodes:
            token = ep.get("token") or ep.get("id")
            title = ep.get("title") or ep.get("display_name") or ("第{}集".format(ep.get("number")))
            if token:
                for name in source_names:
                    groups[name].append("{}${}".format(title, token))
        return {
            "vod_id": vid,
            "vod_name": data.get("title") or data.get("normalized_title") or "",
            "vod_pic": data.get("poster_url") or data.get("carousel_url") or "",
            "type_name": data.get("content_kind") or "",
            "vod_year": str(data.get("year") or ""),
            "vod_area": data.get("area") or "",
            "vod_remarks": data.get("remarks") or "",
            "vod_actor": ",".join(data.get("actors") or []),
            "vod_director": ",".join(data.get("directors") or []),
            "vod_content": data.get("description") or "",
            "vod_play_from": "$$$".join(groups.keys()),
            "vod_play_url": "$$$".join("#".join(v) for v in groups.values()),
        }



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["1080P-官方S", "1080P-官方V", "1080P-官方Z", "1080zyk", "360资源", "ikun资源", "iqiyi资源", "新浪资源", "无尽资源", "无水印资源", "暴风资源", "最大资源", "极速资源", "牛牛资源", "猫眼资源", "电影天堂资源", "索尼资源", "红牛资源", "西瓜资源", "豪华资源", "速播资源", "量子资源", "金鹰资源", "高清-官方B", "魔都资源"]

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
