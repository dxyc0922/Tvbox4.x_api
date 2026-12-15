# coding: utf-8
"""
影视大全 iysdq2 —— 影视壳（TVBox / drpy / MisaTV）Python 爬虫

站点是 MacCMS10 + shoutu45 模板，纯 HTML 输出，不依赖第三方库：
  首页      /                                  （推荐、最新电影/剧/综艺/动漫/短剧）
  分类      /vodtype/{tid}-{pg}.html
  筛选分类  /vodshow/{tid}---{class}--------{pg}---.html
  排行榜    /label/rank.html
  详情      /voddetail/{vid}.html              （多线路 A线/B线…）
  播放      /vodplay/{vid}-{sid}-{nid}.html    （player_aaaa 里是 m3u8 直链）
  搜索      /vodsearch/{kw}----------{pg}---.html

实现要点：
  1. 全部正则解析，无 bs4 依赖，体积小、起播快。
  2. 详情页按 /vodplay/{vid}-{sid}-{nid}.html 的 sid 分组生成线路，线路名取
     页面标签（A线/B线…），按需在 playerContent 里解析播放页，避免详情页发
     几十个请求。
  3. 播放页 player_aaaa.url 实测六条线路都是可直接播放的 m3u8（无需 Referer），
     因此返回 parse=0 直链；解析失败时回退站点播放页交给壳解析。
"""

import sys
import re
import json
import time
import base64
from urllib.parse import quote

try:
    import requests
    try:
        from urllib3.exceptions import InsecureRequestWarning
        requests.packages.urllib3.disable_warnings(InsecureRequestWarning)
    except Exception:
        pass
except Exception:
    requests = None

sys.path.append("..")
try:
    from base.spider import Spider
except Exception:
    class Spider(object):
        def __init__(self, *a, **kw):
            pass


class Spider(Spider):

    # ------------------------------ 配置区 ------------------------------
    SITE = "https://www.iysdq2.com"
    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
    TIMEOUT = 12
    # 是否沿用系统代理环境变量（TVBox 正常环境一般没有，保持 False 直连）
    TRUST_ENV = False
    # 分类列表固定 5 个主类 + 排行榜
    CLASSES = [
        ("电影", "1"), ("电视剧", "2"), ("综艺", "3"),
        ("动漫", "4"), ("短剧", "5"), ("排行榜", "rank"),
    ]
    FILTER_TTL = 12 * 3600

    def __init__(self):
        try:
            super(Spider, self).__init__()
        except Exception:
            pass
        self._setup()

    def _setup(self):
        if getattr(self, "_ready", False):
            return
        self._cache = {}
        self.host = self.SITE
        self._sess = None
        self._ready = True

    def init(self, extend=""):
        self._setup()

    def _cacheGet(self, key):
        try:
            value = self.getCache(key)
            if value:
                return value
        except Exception:
            pass
        return getattr(self, "_cache", {}).get(key)

    def _cacheSet(self, key, value):
        try:
            self.setCache(key, value)
        except Exception:
            pass
        if not hasattr(self, "_cache"):
            self._cache = {}
        self._cache[key] = value

    # ------------------------------ 基类契约方法 ------------------------------
    def getName(self):
        return "影视大全"

    def isVideoFormat(self, url):
        return bool(url and any(e in str(url).lower() for e in ('.m3u8', '.mp4', '.flv', '.ts')))

    def manualVideoCheck(self):
        return False

    def action(self, action):
        pass

    def destroy(self):
        try:
            if self._sess is not None:
                self._sess.close()
        except Exception:
            pass

    # ------------------------------ 首页 ------------------------------
    def homeVideoContent(self):
        self._setup()
        vods = self.parseList(self.getHtml("/"))
        return {"list": vods[:20]}

    def homeContent(self, filter):
        self._setup()
        html = self.getHtml("/")
        classes = [{"type_name": name, "type_id": tid} for name, tid in self.CLASSES]
        filters = self.buildFilters() if filter else {}
        vods = []
        seen = set()
        for vod in self.parseList(html):
            if vod["vod_id"] in seen:
                continue
            seen.add(vod["vod_id"])
            vods.append(vod)
        return {"class": classes, "filters": filters, "list": vods}

    def buildFilters(self):
        """从各分类页抓“剧情”筛选（站点模板只有剧情筛选），并发取，缓存 12h"""
        cached = self._cacheGet("iy_filters")
        if isinstance(cached, dict) and cached.get("t", 0) + self.FILTER_TTL > time.time():
            return cached.get("v") or {}

        def fetch(tid):
            html = self.getHtml("/vodtype/%s.html" % tid)
            opts = [{"n": "全部", "v": ""}]
            seen = set()
            for m in re.finditer(
                    r'href="/vodshow/%s---([^"]*?)--------\.html"[^>]*>([^<]{1,12})</a>'
                    % tid, html):
                name = self.clean(m.group(2))
                if not name or name in seen:
                    continue
                seen.add(name)
                opts.append({"n": name, "v": name})
            return tid, opts

        filters = {}
        try:
            from concurrent.futures import ThreadPoolExecutor
            tids = [tid for _, tid in self.CLASSES if tid != "rank"]
            with ThreadPoolExecutor(max_workers=5) as pool:
                for tid, opts in pool.map(fetch, tids):
                    if len(opts) > 1:
                        filters[tid] = [{"key": "class", "name": "剧情", "value": opts}]
        except Exception as e:
            print("[影视大全] 筛选构建失败：", e)
        if filters:
            self._cacheSet("iy_filters", {"t": time.time(), "v": filters})
        return filters

    # ------------------------------ 分类 ------------------------------
    def categoryContent(self, tid, pg, filter, extend):
        self._setup()
        tid = str(tid or "")
        try:
            pg = int(pg or 1)
        except Exception:
            pg = 1
        extend = extend or {}

        if tid == "rank":
            html = self.getHtml("/label/rank.html")
            vods = self.parseRank(html)
            return {"list": vods, "page": 1, "pagecount": 1,
                    "limit": len(vods) or 1, "total": len(vods)}

        cls = str(extend.get("class") or "")
        if cls:
            seg = [tid, "", "", quote(cls), "", "", "", "",
                   "" if pg == 1 else str(pg), "", "", ""]
            path = "/vodshow/" + "-".join(seg) + ".html"
        elif pg > 1:
            path = "/vodtype/%s-%s.html" % (tid, pg)
        else:
            path = "/vodtype/%s.html" % tid

        html = self.getHtml(path)
        vods = self.parseList(html)
        return {
            "list": vods,
            "page": pg,
            "pagecount": self.parsePageCount(html, pg),
            "limit": len(vods) or 40,
            "total": 999999,
        }

    # ------------------------------ 详情 ------------------------------
    def detailContent(self, ids):
        self._setup()
        vid = str(ids[0]).split("-")[0] if ids else ""
        if not vid:
            return {"list": []}
        html = self.getHtml("/voddetail/%s.html" % vid)
        if not html:
            return {"list": []}

        # 详情块（避开顶部轮播里同名的 this-desc-title）
        start = html.find('ds-vod-detail')
        block = html[start:start + 4000] if start >= 0 else html

        name = self.pick(r'<div class="this-desc-title">(.*?)</div>', block)
        if not name:
            m = re.search(r'<title>\s*《([^》]+)》', html)
            name = m.group(1) if m else ""

        pic = self.pick(r"this-pic-bj\" style=\"background-image: url\('([^']+)'", block)
        if not pic:
            pic = self.pick(r'<img[^>]+data-src="(https?://[^"]+)"', html)

        score = self.pick(r'this-desc-score cor6"><i[^>]*></i>([\d.]+)', block)

        meta = self.parseMeta(html)
        content = meta.pop("content", "")
        remarks = meta.get("status", "")
        year = meta.get("year", "")
        year = year if re.match(r"^\d{4}$", year) else ""
        area = meta.get("area", "")
        if area == "内详":
            area = ""

        names, plays = self.parsePlay(html)

        vod = {
            "vod_id": vid,
            "vod_name": self.clean(name),
            "vod_pic": pic,
            "vod_remarks": self.clean(remarks),
            "vod_year": year,
            "vod_area": area,
            "vod_actor": meta.get("actor", ""),
            "vod_director": meta.get("director", ""),
            "vod_score": score,
            "vod_content": content,
            "vod_play_from": "$$$".join(names),
            "vod_play_url": "$$$".join(plays),
        }
        return {"list": [vod]}

    def parseMeta(self, html):
        """详情页“影片参数”列表 -> 字段字典"""
        meta = {}
        start = html.find("info-parameter")
        block = html[start:start + 6000] if start >= 0 else html
        for m in re.finditer(r'<li[^>]*>\s*<em class="cor4">([^<：:]*)：?</em>(.*?)</li>',
                             block, re.S):
            key = self.clean(m.group(1))
            val = m.group(2)
            if key == "简介":
                meta["content"] = self.clean(val)
                continue
            text = self.clean(val)
            mapping = {"片名": "title", "状态": "status", "主演": "actor",
                       "导演": "director", "年份": "year", "地区": "area",
                       "类型": "type", "上映": "year", "更新": "update"}
            field = mapping.get(key)
            if field and field not in meta:
                meta[field] = text
        return meta

    def parsePlay(self, html):
        """按 sid 分组生成线路；线路名取 anthology-tab 的标签（A线/B线…）"""
        names = []
        tab = self.sliceBlock(html, 'class="anthology-tab', "</div>")
        if tab:
            for m in re.finditer(r'</i>\s*&nbsp;([^<]+)', tab):
                label = self.clean(m.group(1))
                if label:
                    names.append(label)

        vid = vid_of(html)
        groups = []
        index = {}
        for m in re.finditer(
                r'href="/vodplay/\d+-(\d+)-(\d+)\.html"[^>]*>([^<]*)</a>', html):
            sid, nid, label = m.group(1), int(m.group(2)), self.clean(m.group(3))
            if sid not in index:
                index[sid] = len(groups)
                groups.append((sid, []))
            groups[index[sid]][1].append(
                (nid, label, "/vodplay/%s-%s-%s.html" % (vid, sid, nid)))

        play_names, play_urls = [], []
        for i, (sid, eps) in enumerate(groups):
            eps.sort(key=lambda x: x[0])
            label = names[i] if i < len(names) else ("线路%s" % (i + 1))
            items = []
            for nid, ep_name, path in eps:
                items.append("%s$%s" % (ep_name or ("第%s集" % nid), self.e64(path)))
            play_names.append(label)
            play_urls.append("#".join(items))
        return play_names, play_urls

    # ------------------------------ 搜索 ------------------------------
    def searchContent(self, key, quick, pg="1"):
        self._setup()
        try:
            page = int(pg or 1)
        except Exception:
            page = 1
        seg = "" if page <= 1 else str(page)
        path = "/vodsearch/%s----------%s---.html" % (quote(key), seg)
        html = self.getHtml(path)
        vods = self.parseList(html)
        return {"list": vods, "page": page,
                "pagecount": self.parsePageCount(html, page),
                "limit": len(vods) or 24, "total": 999999}

    # ------------------------------ 播放 ------------------------------
    def playerContent(self, flag, id, vipFlags):
        self._setup()
        path = id
        if not path.startswith("/"):
            path = self.d64(id) or id
        if not path.startswith("/"):
            path = "/" + path.lstrip("/")

        play_url = ""
        try:
            # 播放页短缓存：连点/重进同一集不重复请求；带 TTL，避免签名直链过期后还用旧链
            cache_key = "playpage:" + path
            cached = self._cacheGet(cache_key)
            html = cached.get("h") if isinstance(cached, dict) else ""
            if not html or time.time() - cached.get("t", 0) > 30:
                html = self.getHtml(path, referer=self.host + "/")
                if html:
                    self._cacheSet(cache_key, {"t": time.time(), "h": html})

            # 主路径：括号配平提取 player_aaaa（容忍各种格式）
            blob = extract_player_json(html)
            if blob:
                try:
                    data = json.loads(blob)
                    url = data.get("url") or data.get("playUrl") or ""
                    if url.startswith("//"):
                        url = "https:" + url
                    if url.startswith("http"):
                        play_url = url
                except Exception:
                    pass

            # 兜底1：直接扫脚本里的 m3u8/mp4
            if not play_url:
                found = re.findall(
                    r"https?://[^\s\"'<>]{10,300}?\.(?:m3u8|mp4)[^\s\"'<>]{0,200}", html or "")
                if found:
                    play_url = found[0]

            # 兜底2：MacCMS 其它常见变量（player_aaaa 改名后仍能解）
            if not play_url:
                for var in ("player_aaaa", "player", "mac_player"):
                    blob2 = extract_player_json(html, var)
                    if not blob2:
                        continue
                    try:
                        u = (json.loads(blob2).get("url") or "").strip()
                    except Exception:
                        continue
                    if u.startswith("//"):
                        u = "https:" + u
                    if u.startswith("http"):
                        play_url = u
                        break
        except Exception as e:
            print("[影视大全] 播放页解析失败：", e)

        headers = {"User-Agent": self.UA, "Referer": self.host + "/"}
        if play_url:
            return {"parse": 0, "url": play_url, "header": headers}
        # 兜底：把播放页交给壳自己嗅探
        return {"parse": 1, "url": self.host + path, "header": headers}

    # ------------------------------ 解析 ------------------------------
    def parseList(self, html):
        vods = []
        seen = set()
        if not html:
            return vods
        for part in html.split('<div class="public-list-box')[1:]:
            part = part[:1500]
            m = re.search(r'href="(/voddetail/(\d+)\.html)"[^>]*title="([^"]*)"', part)
            if not m:
                continue
            vid = m.group(2)
            if vid in seen:
                continue
            seen.add(vid)
            pic = self.pick(r'data-src="([^"]+)"', part) or \
                self.pick(r'<img[^>]+src="([^"]+)"', part)
            remarks = self.pick(r'class="public-list-prb[^"]*">([^<]*)<', part)
            vtype = self.pick(r'class="public-list-prt[^"]*">([^<]*)<', part)
            vods.append({
                "vod_id": vid,
                "vod_name": self.clean(m.group(3)),
                "vod_pic": pic,
                "vod_remarks": self.clean(remarks),
                "vod_type": self.clean(vtype),
            })
        return vods

    def parseRank(self, html):
        vods = []
        seen = set()
        for part in html.split('<a target="_self" class="vod-rank-vod')[1:]:
            part = part[:1200]
            m = re.search(r'href="/voddetail/(\d+)\.html"[^>]*title="([^"]*)"', part)
            if not m:
                continue
            vid = m.group(1)
            if vid in seen:
                continue
            seen.add(vid)
            vods.append({
                "vod_id": vid,
                "vod_name": self.clean(m.group(2)),
                "vod_pic": self.pick(r'data-src="([^"]+)"', part),
                "vod_remarks": self.clean(
                    self.pick(r'class="vod-rank-state[^"]*">([^<]*)<', part)),
            })
        return vods

    def parsePageCount(self, html, pg):
        pages = [int(p) for p in re.findall(r'title="第(\d+)页"', html)]
        if pages:
            return max(pages)
        nxt = 'title="下一页"' in html
        return pg + 1 if nxt else pg

    def sliceBlock(self, html, start_kw, end_kw):
        i = html.find(start_kw)
        if i < 0:
            return ""
        j = html.find(end_kw, i)
        return html[i:j if j > 0 else i + 2000]

    def pick(self, pattern, text, group=1):
        m = re.search(pattern, text or "", re.S)
        return m.group(group).strip() if m else ""

    def clean(self, text):
        if not text:
            return ""
        text = re.sub(r"<[^>]+>", " ", str(text))
        text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&quot;", '"').replace("&#39;", "'")
                .replace("&lt;", "<").replace("&gt;", ">"))
        return re.sub(r"\s+", " ", text).strip()

    # ------------------------------ 网络 ------------------------------
    def _session(self):
        if self._sess is None and requests is not None:
            self._sess = requests.Session()
            try:
                self._sess.trust_env = self.TRUST_ENV
            except Exception:
                pass
        return self._sess

    def getHtml(self, path, referer=None, _retry=1):
        url = path if path.startswith("http") else self.host + path
        headers = {
            "User-Agent": self.UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            # identity 避免 gzip/br 导致的正则失配/花屏，成功路径零额外开销
            "Accept-Encoding": "identity",
            "Referer": referer or (self.host + "/"),
        }
        sess = self._session()
        last_err = None
        for attempt in range(_retry + 1):
            if sess is not None:
                try:
                    r = sess.get(url, headers=headers, timeout=self.TIMEOUT, verify=False)
                    r.encoding = r.apparent_encoding or "utf-8"
                    return r.text or ""
                except Exception as e:
                    last_err = e
            else:
                try:
                    from urllib.request import Request, urlopen
                    req = Request(url, headers=headers)
                    raw = urlopen(req, timeout=self.TIMEOUT).read()
                    return raw.decode("utf-8", "ignore")
                except Exception as e:
                    last_err = e
            if attempt < _retry:
                time.sleep(0.25)  # 失败才重试，成功零开销；短退避防风控
        print("[影视大全] 请求失败：", url, last_err)
        return ""

    def e64(self, text):
        try:
            return base64.b64encode(str(text).encode("utf-8")).decode("utf-8")
        except Exception:
            return text

    def d64(self, encoded):
        try:
            raw = str(encoded)
            raw += "=" * (-len(raw) % 4)
            return base64.b64decode(raw).decode("utf-8")
        except Exception:
            return ""


def extract_player_json(html, var="player_aaaa"):
    """从播放页提取播放器变量的完整 JSON 对象（括号配平）。

    比老正则 r'var player_aaaa=(\\{.*?\\})\\s*</script>' 更稳：
    容忍赋值两侧空格/换行、JSON 内含 '}' 的字符串、结尾分号及后续脚本。
    真机实测站点 player_aaaa.url 就是可直播 m3u8，这里保证任何格式都能取到。
    """
    if not html:
        return ""
    m = re.search(r"(?:var\s+)?%s\s*=\s*(\{)" % re.escape(var), html, re.S)
    if not m:
        return ""
    start = m.start(1)
    depth, in_str, esc = 0, False, False
    for i in range(start, len(html)):
        ch = html[i]
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return html[start:i + 1]
    return ""


def vid_of(html):
    """从详情页里取一次 vid，供构造播放地址"""
    m = re.search(r'href="/vodplay/(\d+)-\d+-\d+\.html"', html or "")
    return m.group(1) if m else ""



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["A线", "B线", "C线", "D线"]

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
