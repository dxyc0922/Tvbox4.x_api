# -*- coding: utf-8 -*-
import sys
import json
import time
import random
import hashlib
import hmac
import urllib.request
import urllib.parse
import ssl
import gzip
import zlib

try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        pass

class Spider(BaseSpider):
    def __init__(self):
        super(Spider, self).__init__()
        self.site_url = "https://honeypeach.cc"
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": "https://honeypeach.cc/",
            "Connection": "close"
        }
        self.ssl_ctx = ssl.create_default_context()
        self.ssl_ctx.check_hostname = False
        self.ssl_ctx.verify_mode = ssl.CERT_NONE
        self.dev_id = "%x%x" % (random.randint(10000000, 99999999), int(time.time() * 1000))
        self.sid = ""
        self.skey = ""
        self.sk_exp = 0

    def _hp_hash(self, s):
        h = 0x811C9DC5
        for ch in s:
            h ^= ord(ch)
            h = (h * 0x01000193) & 0xFFFFFFFF
        return h

    def _hp_pow(self, chal, nonce):
        h = self._hp_hash("%s:%s" % (chal, nonce))
        for _ in range(4):
            hex_str = ("%08x" % h)[-8:]
            h = self._hp_hash(hex_str + chal)
        return ("%08x" % h)[-8:]

    def _hp_solve(self, chal, bits=16):
        want = "0" * (bits >> 2)
        n = 0
        while n < 20000000:
            nx = hex(n)[2:]
            hx = self._hp_pow(chal, nx)
            if hx.startswith(want):
                return "%s.%s" % (chal, nx)
            n += 1
        return ""

    def _raw_fetch(self, url, method="GET", headers=None, body_bytes=None, timeout=8):
        req_headers = dict(self.headers)
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, context=self.ssl_ctx, timeout=timeout) as resp:
                code = resp.getcode()
                raw_bytes = resp.read()
                encoding = resp.headers.get("Content-Encoding", "").lower()
                if "gzip" in encoding:
                    try:
                        raw_bytes = gzip.decompress(raw_bytes)
                    except Exception:
                        pass
                elif "deflate" in encoding:
                    try:
                        raw_bytes = zlib.decompress(raw_bytes)
                    except Exception:
                        pass
                text = raw_bytes.decode("utf-8", errors="ignore")
                return {"status": code, "content": text, "error": ""}
        except urllib.error.HTTPError as e:
            return {"status": e.code, "content": e.read().decode("utf-8", errors="ignore"), "error": str(e)}
        except Exception as e:
            return {"status": 0, "content": "", "error": str(e)}

    def _ensure_handshake(self):
        now = int(time.time())
        if self.sid and self.skey and now < (self.sk_exp - 60):
            return True

        hs_url = urllib.parse.urljoin(self.site_url, "/api/handshake?dev=" + urllib.parse.quote(self.dev_id))
        res = self._raw_fetch(hs_url, method="GET", timeout=6)
        if res["status"] != 200 or not res["content"]:
            return False

        try:
            d = json.loads(res["content"])
        except Exception:
            return False

        if d.get("need_chal"):
            chal = d["need_chal"]
            bits = int(d.get("bits", 16))
            tok = self._hp_solve(chal, bits)
            if not tok:
                return False
            chal_url = hs_url + "&c=" + urllib.parse.quote(tok)
            res = self._raw_fetch(chal_url, method="GET", timeout=6)
            if res["status"] != 200 or not res["content"]:
                return False
            try:
                d = json.loads(res["content"])
            except Exception:
                return False

        if d.get("sid") and d.get("skey"):
            self.sid = d["sid"]
            self.skey = d["skey"]
            self.sk_exp = int(d.get("exp", 0))
            return True
        return False

    def _signed_fetch(self, path, method="GET", params=None, body=None, timeout=8):
        if not self._ensure_handshake():
            url = urllib.parse.urljoin(self.site_url, path)
            if params:
                url += ("?" + urllib.parse.urlencode(params))
            return self._raw_fetch(url, method=method, timeout=timeout)

        query_str = urllib.parse.urlencode(params) if params else ""
        body_str = json.dumps(body) if body is not None else ""
        body_bytes = body_str.encode("utf-8") if body_str else None

        body_hash = hashlib.sha256(body_str.encode("utf-8") if body_str else b"").hexdigest()
        ts = "%d" % int(time.time())
        nonce = "%x%x" % (random.randint(100000, 999999), int(time.time() * 1000))

        canon = "%s\n%s\n%s\n%s\n%s\n%s\n%s" % (
            method.upper(),
            path,
            query_str,
            body_hash,
            ts,
            nonce,
            self.sid
        )

        try:
            key_bytes = bytes.fromhex(self.skey)
            sig = hmac.new(key_bytes, canon.encode("utf-8"), hashlib.sha256).hexdigest()
        except Exception:
            sig = ""

        req_headers = {
            "X-Hp-Sid": self.sid,
            "X-Hp-Ts": ts,
            "X-Hp-Nonce": nonce,
            "X-Hp-Sign": sig
        }
        if body_bytes:
            req_headers["Content-Type"] = "application/json"

        full_url = urllib.parse.urljoin(self.site_url, path)
        if query_str:
            full_url += ("?" + query_str)

        res = self._raw_fetch(full_url, method=method, headers=req_headers, body_bytes=body_bytes, timeout=timeout)
        if res["status"] == 401:
            self.sid = ""
            self.skey = ""
            if self._ensure_handshake():
                return self._signed_fetch(path, method=method, params=params, body=body, timeout=timeout)
        return res

    def _format_cover(self, mod, url):
        if not url:
            return ""
        if mod == "live" or url.startswith("/") or "://" not in url:
            if url.startswith("/"):
                return urllib.parse.urljoin(self.site_url, url)
            return url
        return urllib.parse.urljoin(self.site_url, "/cover/%s?u=%s" % (mod, urllib.parse.quote(url)))

    def init(self, extend=""):
        pass

    def homeContent(self, filter):
        classes = [
            {"type_id": "video", "type_name": "蜜桃视频"},
            {"type_id": "duanju", "type_name": "蜜桃短剧"},
            {"type_id": "caibian", "type_name": "擦边短剧"},
            {"type_id": "shortv", "type_name": "蜜桃动漫"},
            {"type_id": "guochan", "type_name": "国产精品"},
            {"type_id": "heiliao", "type_name": "黑料吃瓜"},
            {"type_id": "live", "type_name": "蜜桃直播"}
        ]

        filters = {
            "video": [
                {
                    "key": "cat",
                    "name": "分类",
                    "value": [
                        {"n": "最近更新", "v": "new"},
                        {"n": "新作上市", "v": "release"},
                        {"n": "中文字幕", "v": "chinese-subtitle"},
                        {"n": "麻豆传媒", "v": "madou"},
                        {"n": "无码流出", "v": "uncensored-leak"},
                        {"n": "FC2", "v": "fc2"},
                        {"n": "热门", "v": "monthly-hot"},
                        {"n": "VR", "v": "genres/VR"},
                        {"n": "HEYZO", "v": "heyzo"},
                        {"n": "东京热", "v": "tokyohot"},
                        {"n": "一本道", "v": "1pondo"},
                        {"n": "Caribbeancom", "v": "caribbeancom"},
                        {"n": "Caribbeancompr", "v": "caribbeancompr"},
                        {"n": "SIRO", "v": "siro"},
                        {"n": "LUXU", "v": "luxu"},
                        {"n": "TWAV", "v": "twav"},
                        {"n": "Furuke", "v": "furuke"},
                        {"n": "今日热门", "v": "today-hot"},
                        {"n": "本週热门", "v": "weekly-hot"}
                    ]
                }
            ],
            "duanju": [
                {
                    "key": "cat",
                    "name": "板块",
                    "value": [
                        {"n": "精选", "v": "all"},
                        {"n": "赤果短剧", "v": "chiguo"},
                        {"n": "魔改短剧", "v": "mod"},
                        {"n": "黄豆原创", "v": "yuandou"},
                        {"n": "真人短剧", "v": "zhenren"},
                        {"n": "动漫", "v": "erciyuan"},
                        {"n": "影院", "v": "aiman"},
                        {"n": "推荐", "v": "tuijian"},
                        {"n": "AI成人短剧", "v": "duanju"},
                        {"n": "AI成人漫剧", "v": "manju"},
                        {"n": "AI换脸", "v": "huanlian"},
                        {"n": "AI魔改", "v": "mogai"},
                        {"n": "排行榜", "v": "rank"},
                        {"n": "怦然心动", "v": "pengran"}
                    ]
                }
            ],
            "caibian": [
                {
                    "key": "cat",
                    "name": "排序",
                    "value": [
                        {"n": "最新", "v": "0"},
                        {"n": "推荐", "v": "1"},
                        {"n": "全部", "v": "2"}
                    ]
                }
            ],
            "shortv": [
                {
                    "key": "cat",
                    "name": "源频道",
                    "value": [
                        {"n": "全部", "v": "all"},
                        {"n": "Hanime", "v": "Hanime"},
                        {"n": "NaughtyMachinima", "v": "NaughtyMachinima"},
                        {"n": "HS日本4K动漫", "v": "HS日本4K动漫"}
                    ]
                }
            ],
            "heiliao": [
                {
                    "key": "cat",
                    "name": "频道",
                    "value": [
                        {"n": "最新", "v": "0"},
                        {"n": "推荐", "v": "1"}
                    ]
                }
            ],
            "live": [
                {
                    "key": "cat",
                    "name": "分类与地区",
                    "value": [
                        {"n": "女主播", "v": "girls"},
                        {"n": "情侣", "v": "couples"},
                        {"n": "男主播", "v": "men"},
                        {"n": "跨性别", "v": "trans"},
                        {"n": "中国", "v": "cn"},
                        {"n": "日本", "v": "jp"},
                        {"n": "韩国", "v": "kr"},
                        {"n": "美国", "v": "us"},
                        {"n": "泰国", "v": "th"},
                        {"n": "越南", "v": "vn"},
                        {"n": "俄罗斯", "v": "ru"}
                    ]
                }
            ]
        }

        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        return {"list": []}

    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg) if pg else 1
        cat = extend.get("cat", "")
        
        src_map = {
            "video": "missav",
            "shortv": "dongman",
            "chiguo": "chiguo",
            "pengran": "pengran",
            "tuijian": "huangguo",
            "duanju": "huangguo",
            "manju": "huangguo",
            "huanlian": "huangguo",
            "mogai": "huangguo",
            "rank": "huangguo"
        }
        
        src = src_map.get(cat, src_map.get(tid, "huangdou"))
        if tid == "guochan":
            src = "guochan"

        params = {
            "key": tid,
            "page": page
        }
        if cat:
            params["cat"] = cat
        if src:
            params["src"] = src
        if extend.get("sub"):
            params["sub"] = extend.get("sub")
        if extend.get("nav"):
            params["nav"] = extend.get("nav")

        res = self._signed_fetch("/api/module", params=params, timeout=10)
        
        cards = []
        has_more = False
        pagecount = page
        
        try:
            data = json.loads(res["content"])
            raw_list = data.get("list", [])
            has_more = bool(data.get("has_more", False))
            if has_more:
                pagecount = page + 1
            
            cover_mod = src if tid == "duanju" else tid
            for item in raw_list:
                item_id = str(item.get("id") or item.get("code") or "")
                if not item_id:
                    continue
                
                title = str(item.get("title") or item_id).strip()
                cover_url = item.get("cover_n") or item.get("cover") or ""
                pic = self._format_cover(cover_mod, cover_url)
                
                raw_remark = item.get("remark") or item.get("desc") or ""
                if raw_remark:
                    remarks = "蝴蝶影视 | %s" % raw_remark.strip()
                else:
                    remarks = "蝴蝶影视"
                
                card = {
                    "vod_id": "%s@@%s@@%s" % (tid, item_id, src),
                    "vod_name": title,
                    "vod_pic": pic,
                    "vod_remarks": remarks
                }
                cards.append(card)
        except Exception:
            pass

        return {
            "list": cards,
            "page": page,
            "pagecount": pagecount,
            "limit": len(cards),
            "total": 9999 if has_more else (page * len(cards))
        }

    def detailContent(self, ids):
        vod_id = ids[0] if isinstance(ids, list) else ids
        parts = vod_id.split("@@")
        
        mod = parts[0]
        real_id = parts[1] if len(parts) > 1 else vod_id
        src = parts[2] if len(parts) > 2 else ""

        detail_path = "/api/detail/%s/%s" % (mod, urllib.parse.quote(real_id))
        params = {}
        if src:
            params["src"] = src

        res = self._signed_fetch(detail_path, params=params, timeout=10)
        
        vod = {
            "vod_id": vod_id,
            "vod_name": real_id,
            "vod_pic": "",
            "vod_bg": "",
            "vod_background": "",
            "vod_banner": "",
            "vod_year": "",
            "vod_area": "蜜桃",
            "vod_remarks": "蝴蝶影视",
            "vod_actor": "🦋 TG群: @tvshare23",
            "vod_director": "🦋 蝴蝶影视",
            "vod_content": "🦋 蝴蝶影视提醒：本影片仅供测试交流，请勿用于非法用途！",
            "vod_play_from": "蜜桃专线",
            "vod_play_url": ""
        }

        play_urls = []
        try:
            data = json.loads(res["content"])
            det = data.get("detail", {})
            if det:
                title = det.get("title") or real_id
                vod["vod_name"] = str(title).strip()
                
                cover_mod = src if mod == "duanju" else mod
                cover_raw = det.get("cover") or ""
                pic_url = self._format_cover(cover_mod, cover_raw)
                vod["vod_pic"] = pic_url
                vod["vod_bg"] = pic_url
                vod["vod_background"] = pic_url
                vod["vod_banner"] = pic_url
                
                if det.get("date"):
                    vod["vod_year"] = str(det["date"])
                
                raw_desc = det.get("desc") or ""
                vod["vod_content"] = "🦋 蝴蝶影视官方交流群: @tvshare23\n\n%s" % raw_desc
                
                episodes = det.get("episodes", [])
                if episodes:
                    for ep_item in episodes:
                        ep_no = str(ep_item.get("ep", "1"))
                        raw_name = str(ep_item.get("name") or ("第%s集" % ep_no))
                        if raw_name.isdigit():
                            raw_name = "第%s集" % raw_name
                        
                        is_lock = ep_item.get("lock")
                        if is_lock:
                            ep_display = "%s[预告10s]" % raw_name
                        else:
                            ep_display = raw_name
                        
                        play_token = "%s@@%s@@%s@@%s" % (mod, real_id, ep_no, src)
                        play_urls.append("%s$%s" % (ep_display, play_token))
                else:
                    play_token = "%s@@%s@@1@@%s" % (mod, real_id, src)
                    play_urls.append("正片$%s" % play_token)
        except Exception:
            play_token = "%s@@%s@@1@@%s" % (mod, real_id, src)
            play_urls.append("正片$%s" % play_token)

        vod["vod_play_url"] = "#".join(play_urls)
        return {"list": [vod]}

    def playerContent(self, flag, id, vipFlags):
        parts = id.split("@@")
        mod = parts[0]
        real_id = parts[1] if len(parts) > 1 else id
        ep = parts[2] if len(parts) > 2 else "1"
        src = parts[3] if len(parts) > 3 else ""

        play_path = "/api/play/%s/%s/%s" % (mod, urllib.parse.quote(real_id), ep)
        params = {}
        if src:
            params["src"] = src

        res = self._signed_fetch(play_path, params=params, timeout=10)
        
        final_url = ""
        try:
            data = json.loads(res["content"])
            pl = data.get("play", {})
            raw_src = pl.get("src") or ""
            raw_proxy = pl.get("src_proxy") or ""
            
            if "preview-r10" in raw_src and raw_proxy:
                chosen = raw_proxy
            else:
                chosen = raw_src or raw_proxy
            
            if chosen:
                if chosen.startswith("/"):
                    final_url = urllib.parse.urljoin(self.site_url, chosen)
                else:
                    final_url = chosen
        except Exception:
            pass

        if final_url:
            lower_url = final_url.lower()
            if ".m3u8" not in lower_url and ".mp4" not in lower_url and ".mpd" not in lower_url:
                sep = "&" if "?" in final_url else "?"
                final_url = final_url + sep + "format=.m3u8"

        headers = {
            "User-Agent": self.headers["User-Agent"],
            "Referer": "https://honeypeach.cc/"
        }
        
        if "hembed.com" in final_url or "hanime" in final_url:
            headers["Referer"] = "https://hanime1.me/"

        return {
            "parse": 0,
            "url": final_url,
            "header": headers
        }

    def searchContent(self, key, quick, pg="1"):
        page = int(pg) if pg else 1
        search_mods = ["video", "duanju", "shortv", "guochan", "caibian"]
        
        cards = []
        for mod in search_mods:
            params = {
                "key": mod,
                "kw": key,
                "page": page
            }
            res = self._signed_fetch("/api/search", params=params, timeout=8)
            try:
                data = json.loads(res["content"])
                raw_list = data.get("list", [])
                for item in raw_list:
                    item_id = str(item.get("id") or item.get("code") or "")
                    if not item_id:
                        continue
                    
                    item_src = str(item.get("src") or mod)
                    title = str(item.get("title") or item_id).strip()
                    cover_url = item.get("cover_n") or item.get("cover") or ""
                    pic = self._format_cover(item_src if mod == "duanju" else mod, cover_url)
                    
                    raw_remark = item.get("remark") or item.get("desc") or ""
                    if raw_remark:
                        remarks = "蝴蝶影视 | %s" % raw_remark.strip()
                    else:
                        remarks = "蝴蝶影视"
                    
                    card = {
                        "vod_id": "%s@@%s@@%s" % (mod, item_id, item_src),
                        "vod_name": title,
                        "vod_pic": pic,
                        "vod_remarks": remarks
                    }
                    cards.append(card)
            except Exception:
                continue

        return {
            "list": cards,
            "page": page,
            "pagecount": page + 1 if len(cards) >= 10 else page,
            "limit": len(cards),
            "total": len(cards)
        }

    def action(self, action):
        return None

    def liveContent(self):
        return {}

    def localProxy(self, params):
        return [200, "text/plain", ""]

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        return False

    def destroy(self):
        pass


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
