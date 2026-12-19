# -*- coding: utf-8 -*-
# ============================================================
#  遮天九秘 · TVBox爬虫脚本（自动生成）
#  目标站: 布布追剧 API（原站已迁移，接入多多追剧线路合集，见 SITE_HOSTS）
#  注入九秘: 临, 兵, 斗, 者, 皆, 阵, 前
#  解码: 纯Python重建WASM签名（SHA-256 of finger/.../v=1）
# ============================================================
import sys, re, json, base64, html as html_module, os, threading, time, hashlib
from urllib.parse import quote, unquote, urljoin, urlparse
try:
    from base.spider import Spider as BaseSpider
except ImportError:
    class BaseSpider: pass
try:
    import requests
except ImportError:
    requests = None

# ============================================================
#  WASM解码参数（逆向所得常量）
# ============================================================
DECODE_FINGER = "WF-2c064bc5b3400788f31b848849bc3a60f835423ba2dfe69d7ea93974c216e4f2"
DECODE_ID = "com.web.player"
DECODE_SK = "WEB-50a8e9c84a1dc05669a692ded99a2dac46527229e607a7be15db88dbc59059d1"
API_HEADERS = {
    "Accept": "application/json",
    "X-Client": "8f3d2a1c7b6e5d4c9a0b1f2e3d4c5b6a",
    "web-sign": "ddtvf65f3a83d6d9ad6f",
}
SITE_HOSTS = [
    "https://323433ssdfd.top",
    "https://duoduosdf12223234334.top",
    "https://xds2435u23422342342u.top",
    "https://dduotv01.top",
]
FALLBACK_CLASSES = [
    {"type_id": "1", "type_name": "电影"},
    {"type_id": "2", "type_name": "剧集"},
    {"type_id": "3", "type_name": "动漫"},
    {"type_id": "4", "type_name": "综艺"},
]
CATE_NAME = {"1": "电影", "2": "剧集", "3": "动漫", "4": "综艺"}


class Spider(BaseSpider):
    def __init__(self):
        super().__init__()
        self.host = SITE_HOSTS[0]
        self.hosts = list(SITE_HOSTS)
        self.headers = dict(API_HEADERS)
        self.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
        self.session = None
        if requests is not None and hasattr(requests, "Session"):
            self.session = requests.Session()
            self.session.headers.update(self.headers)
        self.cache = {}

    # ---------- 基础 ----------
    def init(self, extend):
        pass

    def getName(self):
        return "BuBuZhuiJu"

    def isVideoFormat(self, url):
        return ".m3u8" in url or ".mp4" in url

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def localProxy(self, param):
        return None

    # ---------- 请求辅助 ----------
    def _get_json(self, path, params=None):
        last = None
        for h in self.hosts:
            try:
                if self.session is not None:
                    r = self.session.get(h + path, params=params, timeout=15)
                elif requests is not None and hasattr(requests, "get"):
                    r = requests.get(h + path, params=params,
                                     headers=self.headers, timeout=15)
                else:
                    raise RuntimeError("requests 库不可用，无法请求")
                if r.status_code != 200:
                    raise RuntimeError("http-status-%d" % r.status_code)
                d = r.json()
                if not isinstance(d, dict):
                    raise RuntimeError("bad-json")
                self.host = h
                return d
            except Exception as e:
                last = e
        raise last if last else RuntimeError("no-host")

    def _clean_title(self, raw):
        if not raw:
            return "未知标题"
        text = re.sub(r"<[^>]+>", "", raw)
        text = html_module.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()
        return text or "未知标题"

    def _fix_pic(self, url):
        if not url:
            return ""
        if url.startswith("//"):
            url = "https:" + url
        elif url.startswith("/"):
            url = self.host + url
        return url

    # ---------- 解码 ----------
    def _ref_host(self, url):
        """从播放链接中提取 scheme://host 作为 Referer（播放器原始 host）"""
        try:
            if url:
                pr = urlparse(url)
                if pr.scheme and pr.netloc:
                    return f"{pr.scheme}://{pr.netloc}"
        except Exception:
            pass
        return self.host

    @staticmethod
    def _varint(n):
        out = bytearray()
        while True:
            b = n & 0x7f
            n >>= 7
            if n:
                out.append(b | 0x80)
            else:
                out.append(b)
                return bytes(out)

    @staticmethod
    def _bytes_field(num, data):
        return bytes([num << 3 | 2]) + Spider._varint(len(data)) + data

    @staticmethod
    def _varint_field(num, val):
        return bytes([num << 3 | 0]) + Spider._varint(val)

    def _build_decode_request(self, url, flag, now=None, nonce_hex=None):
        if now is None:
            now = int(time.time() * 1000)  # 与站点签名校验一致：毫秒时间戳
        if nonce_hex is None:
            nonce_hex = os.urandom(16).hex()
        sign_src = ("finger=%s&id=%s&nonce=%s&sk=%s&time=%d&v=1"
                    % (DECODE_FINGER, DECODE_ID, nonce_hex, DECODE_SK, now))
        sign = hashlib.sha256(sign_src.encode("utf-8")).hexdigest().upper()
        buf = bytearray()
        buf += self._bytes_field(1, url.encode("utf-8"))
        buf += self._bytes_field(2, flag.encode("utf-8"))
        buf += self._varint_field(3, now)
        buf += self._bytes_field(4, nonce_hex.encode("utf-8"))
        buf += self._bytes_field(5, sign.encode("utf-8"))
        buf += self._bytes_field(6, DECODE_ID.encode("utf-8"))
        buf += self._varint_field(7, 1)
        return bytes(buf)

    def _parse_proto(self, data):
        i = 0
        fields = {}
        while i < len(data):
            tag = data[i]
            i += 1
            wt = tag & 7
            fno = tag >> 3
            if wt == 2:
                ln = 0
                sh = 0
                while True:
                    x = data[i]
                    i += 1
                    ln |= (x & 0x7f) << sh
                    if not x & 0x80:
                        break
                    sh += 7
                fields[fno] = data[i:i + ln]
                i += ln
            elif wt == 0:
                v = 0
                sh = 0
                while True:
                    x = data[i]
                    i += 1
                    v |= (x & 0x7f) << sh
                    if not x & 0x80:
                        break
                    sh += 7
                fields[fno] = v
            else:
                break
        return fields

    def decode_url(self, code, flag):
        key = (code, flag)
        if key in self.cache:
            return self.cache[key]
        body = self._build_decode_request(code, flag)
        msg = None
        for h in self.hosts:
            try:
                if self.session is not None:
                    r = self.session.post(h + "/api.php/web/decode/url",
                                          data=body,
                                          headers={"Content-Type": "application/x-protobuf"},
                                          timeout=20)
                elif requests is not None and hasattr(requests, "post"):
                    headers = dict(self.headers)
                    headers["Content-Type"] = "application/x-protobuf"
                    r = requests.post(h + "/api.php/web/decode/url",
                                      data=body, headers=headers, timeout=20)
                else:
                    return ""
                if r.status_code != 200:
                    raise RuntimeError("http-status-%d" % r.status_code)
                fields = self._parse_proto(r.content)
                got = False
                for k, v in fields.items():
                    if isinstance(v, bytes) and b"http" in v:
                        idx = v.index(b"http")
                        m3u8 = v[idx:].decode("utf-8", "replace").rstrip("\x00")
                        self.host = h
                        self.cache[key] = m3u8
                        return m3u8
                got = True
                m = fields.get(2) if isinstance(fields.get(2), bytes) else None
                if not m:
                    m = fields.get(3) if isinstance(fields.get(3), bytes) else None
                if m:
                    msg = m.decode("utf-8", "replace")
                if got:
                    break
            except Exception as e:
                msg = str(e)
        if msg:
            print(f"[解码失败] {msg}")
        return ""

    # ---------- 首页 ----------
    def homeContent(self, filter):
        try:
            return self._homeContent_inner(filter)
        except Exception as e:
            print(f"[临字秘] homeContent治愈: {e}")
            return {"class": FALLBACK_CLASSES, "list": [], "filters": {}, "page": 1}

    def _homeContent_inner(self, filter):
        d = self._get_json("/api.php/web/index/home")
        data = d.get("data") or {}
        cats = []
        for c in data.get("categories") or []:
            cats.append({"type_id": str(c.get("type_id")), "type_name": c.get("type_name")})
        if not cats:
            cats = FALLBACK_CLASSES
        # 从首页分类与推荐位收集视频（TVBox homeContent 规范字段）
        videos = []
        seen = set()
        for c in data.get("categories") or []:
            for it in c.get("videos") or []:
                vid = str(it.get("vod_id"))
                if vid in ("None", "") or vid in seen:
                    continue
                seen.add(vid)
                videos.append({
                    "vod_id": vid,
                    "vod_name": it.get("vod_name") or "",
                    "vod_pic": self._fix_pic(it.get("vod_pic")),
                    "vod_remarks": it.get("vod_remarks") or "",
                })
        for it in data.get("recommend") or []:
            vid = str(it.get("vod_id"))
            if vid in ("None", "") or vid in seen:
                continue
            seen.add(vid)
            videos.append({
                "vod_id": vid,
                "vod_name": it.get("vod_name") or "",
                "vod_pic": self._fix_pic(it.get("vod_pic")),
                "vod_remarks": it.get("vod_remarks") or "",
            })
        return {"class": cats, "list": videos, "filters": {}, "page": 1}

    # ---------- 分类 ----------
    def categoryContent(self, tid, pg, filter, extend):
        try:
            return self._categoryContent_inner(tid, pg, filter, extend)
        except Exception as e:
            print(f"[者字秘] categoryContent治愈: {e}")
            return {"list": [], "page": int(pg) if pg else 1, "pagecount": 1, "limit": 0, "total": 0}

    def _categoryContent_inner(self, tid, pg, filter, extend):
        params = {"page": int(pg or 1), "sort": "hits"}
        tname = CATE_NAME.get(str(tid))
        if tname:
            params["type_name"] = tname
        d = self._get_json("/api.php/web/filter/vod", params=params)
        items = d.get("data") or []
        videos = []
        for it in items:
            videos.append({
                "vod_id": str(it.get("vod_id")),
                "vod_name": it.get("vod_name"),
                "vod_pic": self._fix_pic(it.get("vod_pic")),
                "vod_remarks": it.get("vod_remarks") or "",
            })
        page = int(pg or 1)
        has_more = len(items) >= 18
        return {"list": videos, "page": page, "pagecount": page + 1 if has_more else page, "limit": 24, "total": page * 24 if has_more else (page - 1) * 24 + len(items)}

    # ---------- 详情 ----------
    def detailContent(self, ids):
        try:
            return self._detailContent_inner(ids)
        except Exception as e:
            print(f"[兵字秘] detailContent治愈: {e}")
            return {"list": []}

    def _detailContent_inner(self, ids):
        vod_id = ids[0] if ids and ids[0] else "1"
        vod_id = str(vod_id)
        if vod_id.startswith("http"):
            m = re.search(r"/(\d+)\.html", vod_id)
            vod_id = m.group(1) if m else vod_id
        d = self._get_json("/api.php/web/vod/get_detail", params={"vod_id": vod_id})
        items = d.get("data") or []
        detail = {}
        if items:
            detail = self._parse_detail(items[0])
        return {"list": [detail] if detail else []}

    def _parse_detail(self, item):
        vod_id = item.get("vod_id")
        play_from = item.get("vod_play_from") or ""
        play_url = item.get("vod_play_url") or ""
        return {
            "vod_id": str(vod_id),
            "vod_name": item.get("vod_name") or "",
            "vod_pic": self._fix_pic(item.get("vod_pic")),
            "vod_remarks": item.get("vod_remarks") or "",
            "vod_content": self._clean_title(item.get("vod_content") or ""),
            "vod_year": item.get("vod_year") or "",
            "vod_actor": item.get("vod_actor") or "",
            "vod_director": item.get("vod_director") or "",
            "vod_area": item.get("vod_area") or "",
            "vod_play_from": play_from,
            "vod_play_url": play_url,
        }

    # ---------- 播放 ----------
    def playerContent(self, flag, id, vipFlags=None):
        try:
            if not id:
                return {"parse": 0, "url": "", "header": {}}
            m3u8 = self.decode_url(id, flag)
            if not m3u8:
                return {"parse": 0, "url": id, "header": {}}
            hdrs = {"User-Agent": self.headers["User-Agent"]}
            if m3u8.startswith("http"):
                hdrs["Referer"] = self._ref_host(m3u8)
            return {"parse": 0, "url": m3u8, "header": hdrs}
        except Exception as e:
            print(f"[斗字秘] playerContent治愈: {e}")
            return {"parse": 0, "url": id, "header": {}}

    # ---------- 搜索 ----------
    def _searchContent_raw(self, key, quick, pg="1"):
        try:
            d = self._get_json("/api.php/web/search/index", params={"wd": key})
            items = d.get("data") or []
            videos = []
            for it in items:
                videos.append({
                    "vod_id": str(it.get("vod_id")),
                    "vod_name": it.get("vod_name") or "",
                    "vod_pic": self._fix_pic(it.get("vod_pic")),
                    "vod_remarks": it.get("vod_remarks") or "",
                })
            return {"list": videos, "page": int(pg) if str(pg).isdigit() else 1, "pagecount": 1}
        except Exception as e:
            print(f"[皆字秘] searchContent治愈: {e}")
            return {"list": [], "page": 1}

    # ---------- 其它 ----------
    def homeVideoContent(self):
        try:
            d = self._get_json("/api.php/web/index/home")
            data = d.get("data") or {}
            seen, videos = set(), []
            for c in data.get("categories") or []:
                for it in c.get("videos") or []:
                    vid = it.get("vod_id")
                    if vid in seen:
                        continue
                    seen.add(vid)
                    videos.append({
                        "vod_id": vid,
                        "vod_name": it.get("vod_name") or "",
                        "vod_pic": self._fix_pic(it.get("vod_pic")),
                        "vod_remarks": it.get("vod_remarks") or "",
                    })
            for it in data.get("recommend") or []:
                vid = it.get("vod_id")
                if vid in seen:
                    continue
                seen.add(vid)
                videos.append({
                    "vod_id": vid,
                    "vod_name": it.get("vod_name") or "",
                    "vod_pic": self._fix_pic(it.get("vod_pic")),
                    "vod_remarks": it.get("vod_remarks") or "",
                })
            return {"list": videos, "page": 1}
        except Exception as e:
            print(f"[前字秘] homeVideoContent治愈: {e}")
            return {"list": []}

    def searchContent(self, key, quick, pg="1"):
        data = self._searchContent_raw(key, quick, pg)
        return self._normalize_page(data, pg)

    def _normalize_page(self, data, pg):
        if not isinstance(data, dict):
            data = {"list": data if isinstance(data, list) else []}
        if not isinstance(data.get("list"), list):
            data["list"] = []
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        if not data.get("page"):
            data["page"] = page
        if not data.get("limit"):
            data["limit"] = len(data["list"])
        if not data.get("pagecount"):
            data["pagecount"] = page + 1 if data["list"] else page
        return data



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = []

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
