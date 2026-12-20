#!/usr/bin/python
# -*- coding: utf-8 -*-
import re, json, requests, urllib.parse, base64, hashlib
from base.spider import Spider

class Spider(Spider):
    def getName(self): return "耐看点播"
    def init(self, extend=""):
        self.name = "耐看点播"; self.host = "https://nkdvd.cc"; self.limit = 40
        self.headers = {"User-Agent":"Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36","Referer":self.host+"/","Accept":"text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8","Accept-Language":"zh-CN,zh;q=0.9"}
        self.classes = [{"type_id":"20","type_name":"电影"},{"type_id":"21","type_name":"剧集"},{"type_id":"22","type_name":"动漫"},{"type_id":"23","type_name":"综艺"},{"type_id":"24","type_name":"纪录片"},{"type_id":"25","type_name":"爽剧"}]
        self.filters = {c["type_id"]:[{"key":"area","name":"地区","value":[{"n":"全部","v":""},{"n":"大陆","v":"大陆"},{"n":"香港","v":"香港"},{"n":"台湾","v":"台湾"},{"n":"美国","v":"美国"},{"n":"韩国","v":"韩国"},{"n":"日本","v":"日本"},{"n":"泰国","v":"泰国"},{"n":"英国","v":"英国"}]},{"key":"year","name":"年份","value":[{"n":"全部","v":""},{"n":"2026","v":"2026"},{"n":"2025","v":"2025"},{"n":"2024","v":"2024"},{"n":"2023","v":"2023"},{"n":"2022","v":"2022"},{"n":"2021","v":"2021"},{"n":"2020","v":"2020"},{"n":"2019","v":"2019"},{"n":"2018","v":"2018"},{"n":"2017","v":"2017"}]},{"key":"order","name":"排序","value":[{"n":"最新","v":"time"},{"n":"最热","v":"hits"},{"n":"评分","v":"score"}]}] for c in self.classes}
    def _get(self, url, referer=None):
        try:
            h = dict(self.headers); h["Referer"] = referer or self.host + "/"
            r = requests.get(url, headers=h, timeout=15, verify=False); r.encoding = r.apparent_encoding or "utf-8"; return r.text
        except Exception as e: print(f"[{self.name}] 错误: 请求失败 - {e}"); return ""
    def _fix(self, u): return "https:" + u if u and u.startswith("//") else self.host + u if u and u.startswith("/") else u or ""
    def _clean(self, t): return re.sub(r"<[^>]+>|\s+", " ", t or "").strip()
    def _attr(self, html, key):
        m = re.search(key + r'=["\']([^"\']+)', html or "", re.I); return m.group(1) if m else ""
    def _parse_list(self, html):
        videos, seen = [], set()
        if not html: return videos
        blocks = re.findall(r'<a[^>]+href=["\']/video/\d+\.html["\'][\s\S]*?</a>', html, re.I) or re.findall(r'<div[^>]+class=["\'][^"\']*module-card-item[\s\S]*?</div>\s*</div>\s*</div>', html, re.I)
        if not blocks: blocks = re.findall(r'<a[^>]+href=["\'][^"\']*/video/\d+\.html["\'][\s\S]*?<img[\s\S]*?</a>', html, re.I)
        print(f"[{self.name}] 分类列表匹配到 {len(blocks)} 个视频")
        for b in blocks:
            try:
                m = re.search(r'/video/(\d+)\.html', b)
                if not m or m.group(1) in seen: continue
                seen.add(m.group(1)); img = re.search(r'<img[\s\S]*?>', b, re.I); img = img.group(0) if img else ""
                name = self._attr(b, "title") or self._attr(img, "alt") or self._clean("".join(re.findall(r'<div[^>]+class=["\'][^"\']*title[^"\']*["\'][^>]*>([\s\S]*?)</div>', b, re.I)))
                pic = self._fix(self._attr(img, "data-original") or self._attr(img, "data-src") or self._attr(img, "src"))
                remark = self._clean("".join(re.findall(r'<div[^>]+class=["\'][^"\']*note[^"\']*["\'][^>]*>([\s\S]*?)</div>', b, re.I)))
                if name: videos.append({"vod_id":m.group(1),"vod_name":name,"vod_pic":pic,"vod_remarks":remark})
            except Exception: continue
        return videos
    def homeContent(self, filter):
        try: return {"class":self.classes,"list":self._parse_list(self._get(self.host+"/")),"filters":self.filters}
        except Exception as e: print(f"[{self.name}] 错误: 首页获取失败 - {e}"); return {"class":self.classes,"list":[],"filters":self.filters}
    def categoryContent(self, tid, pg, filter, extend):
        try:
            pg = int(pg or 1); area = (extend or {}).get("area", ""); year = (extend or {}).get("year", ""); order = (extend or {}).get("order", "")
            if area or year or order:
                parts = [f"id/{tid}"]
                if area: parts.append("area/" + urllib.parse.quote(area))
                if year: parts.append("year/" + urllib.parse.quote(year))
                if order: parts.append("by/" + urllib.parse.quote(order))
                if pg > 1: parts.append("page/" + str(pg))
                url = self.host + "/vodshow/" + "/".join(parts) + ".html"
            else: url = f"{self.host}/type/{tid}.html" if pg == 1 else f"{self.host}/vodshow/id/{tid}/page/{pg}.html"
            print(f"[{self.name}] 分类爬取: {url}")
            return {"list":self._parse_list(self._get(url)),"page":pg,"pagecount":999,"limit":self.limit,"total":999}
        except Exception as e: print(f"[{self.name}] 错误: 分类爬取失败 - {e}"); return {"list":[],"page":1,"pagecount":1,"limit":self.limit,"total":0}
    def detailContent(self, ids):
        res = {"list":[]}
        for vid in ids:
            try:
                html = self._get(f"{self.host}/video/{vid}.html")
                name = self._clean((re.search(r'<h1[^>]*>([\s\S]*?)</h1>', html, re.I) or re.search(r'<title>([\s\S]*?)(?:详情介绍|在线观看|-)', html, re.I) or ["",""])[1])
                poster = re.search(r'<div[^>]+class=["\'][^"\']*module-info-poster[\s\S]*?<img[\s\S]*?>', html, re.I); poster = poster.group(0) if poster else ""
                pic = self._fix(self._attr(poster, "data-original") or self._attr(poster, "data-src") or self._attr(poster, "src"))
                content = self._clean((re.search(r'<div[^>]+class=["\'][^"\']*module-info-introduction-content[\s\S]*?>([\s\S]*?)</div>', html, re.I) or re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)', html, re.I) or ["",""])[1])
                sources = [self._clean(x) for x in re.findall(r'<[^>]+class=["\'][^"\']*module-tab-item[^"\']*["\'][^>]*>([\s\S]*?)</[^>]+>', html, re.I)]
                eps = re.findall(r'<a[^>]+href=["\']([^"\']*/player/[^"\']+)["\'][^>]*>([\s\S]*?)</a>', html, re.I)
                groups, play_from, play_url = {}, [], []
                for u, t in eps:
                    m = re.search(r'/player/\d+-(\d+)-\d+\.html', u); sid = m.group(1) if m else "1"
                    groups.setdefault(sid, []).append(f"{self._clean(t)}${self._fix(u)}")
                for sid in sorted(groups.keys(), key=lambda x:int(x) if x.isdigit() else 0):
                    idx = int(sid) - 1 if sid.isdigit() else len(play_from)
                    play_from.append(sources[idx] if idx < len(sources) and sources[idx] else f"线路{sid}"); play_url.append("#".join(groups[sid]))
                print(f"[{self.name}] 详情页提取到 {len(play_from)} 个播放源")
                res["list"].append({"vod_id":vid,"vod_name":name,"vod_pic":pic,"vod_content":content,"vod_play_from":"$$$".join(play_from),"vod_play_url":"$$$".join(play_url)})
            except Exception as e: print(f"[{self.name}] 错误: 详情解析失败 - {e}"); continue
        return res
    def searchContent(self, key, quick, pg="1"):
        try:
            pg = int(pg or 1); q = urllib.parse.quote(key); url = f"{self.host}/vodsearch/{q}-------------.html" if pg == 1 else f"{self.host}/vodsearch/{q}----------{pg}---.html"; print(f"[{self.name}] 搜索爬取: {url}")
            return {"list":self._parse_list(self._get(url)),"page":pg,"pagecount":99}
        except Exception as e: print(f"[{self.name}] 错误: 搜索失败 - {e}"); return {"list":[],"page":1,"pagecount":1}

    def _decode_api_url(self, s):
        try:
            key = hashlib.md5(b"test").hexdigest(); raw = base64.b64decode(s); code = "".join(chr(b ^ ord(key[i % len(key)])) for i, b in enumerate(raw)); parts = base64.b64decode(code).decode("utf-8").split("/")
            a = json.loads(base64.b64decode(parts[0]).decode("utf-8")); b = json.loads(base64.b64decode(parts[1]).decode("utf-8")); mid = ""
            for i, x in enumerate(parts):
                if i not in (0, 1): mid += x + ("" if i + 1 == len(parts) else "/")
            dec = base64.b64decode(mid + "===").decode("utf-8"); return "".join(a[b.index(ch)] if ch in b else ch for ch in dec)
        except Exception as e: print(f"[{self.name}] 错误: 直链解码失败 - {e}"); return ""
    def playerContent(self, flag, id, vipFlags):
        try:
            url = self._fix(id)
            if "/player/" in url:
                html = self._get(url, self.host + "/"); m = re.search(r'player_aaaa\s*=\s*(\{[\s\S]*?\})\s*</script>', html)
                if m:
                    data = json.loads(m.group(1)); vid = data.get("url", "")
                    if data.get("encrypt") == "1": vid = urllib.parse.unquote(vid)
                    elif data.get("encrypt") == "2": vid = urllib.parse.unquote(base64.b64decode(vid).decode("utf-8"))
                    h = dict(self.headers); h.update({"Referer": self.host + "/player/?vid=" + urllib.parse.quote(vid, safe=""), "Origin": self.host, "X-Requested-With": "XMLHttpRequest"})
                    r = requests.post(self.host + "/player/api.php", headers=h, data={"vid": vid}, timeout=15, verify=False); j = r.json(); enc = ((j.get("data") or {}).get("url") or ""); real = self._decode_api_url(enc) if enc else ""
                    if real: url = real
            print(f"[{self.name}] 播放解析: {flag} -> {url[:80]}...")
            return {"parse":0,"playUrl":"","url":url,"header":{"User-Agent":self.headers["User-Agent"],"Referer":self.host+"/"}}
        except Exception as e: print(f"[{self.name}] 错误: 播放解析失败 - {e}"); return {"parse":1,"playUrl":"","url":self._fix(id),"header":self.headers}



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["BB蓝光", "BF", "FF", "YZ"]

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
