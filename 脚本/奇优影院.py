# -*- coding: utf-8 -*-
# 奇优影院 https://www.qivod.com/  TVBox 蜘蛛
# 架构: MacCMS + stui 模板, 伪静态 URL
# 分类 /vod-type-id-{id}-pg-{pg}.html
# 筛选 /vod-list-id-{id}-pg-{pg}-order--by--class--year-{year}-letter--area-{area}-lang-.html
# 详情 /vod-detail-id-{id}.html
# 播放 /vod-play-id-{id}-src-{src}-num-{num}.html
#   播放数据在 <script>var mac_flag='play',...mac_url<随机>=unescape('%uXXXX...') 中
#   $$$ 分播放源, # 分集, $ 分集名与地址, 与 mac_from 顺序一一对应
# 搜索 GET /index.php?m=vod-search&wd=关键词, 翻页 /vod-search-pg-{pg}-wd-{关键词}.html
import re
import urllib.parse
import requests

try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider:
        pass


class Spider(BaseSpider):
    def __init__(self):
        self.host = "https://www.qivod.com"
        self.name = "奇优影院"
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": "https://www.qivod.com/",
        }
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        self._seen = set()

    def init(self, extend=""):
        if extend and isinstance(extend, str) and extend.startswith("{"):
            try:
                import json
                cfg = json.loads(extend)
                self.host = (cfg.get("site") or cfg.get("url") or self.host).rstrip("/")
            except Exception:
                pass

    def getName(self):
        return self.name

    def _get(self, url, **kw):
        r = self.session.get(url, timeout=20, **kw)
        r.raise_for_status()
        r.encoding = "utf-8"
        return r.text

    def _abs(self, u):
        if not u:
            return ""
        if u.startswith("http"):
            return u
        return self.host + (u if u.startswith("/") else "/" + u)

    def _reset_seen(self):
        self._seen = set()

    def _dedup(self, items):
        out = []
        for v in items:
            vid = (v or {}).get("vod_id") or ""
            if not vid or vid in self._seen:
                continue
            self._seen.add(vid)
            out.append(v)
        return out

    def _parse_list(self, html):
        items = []
        for m in re.finditer(r'href="(/vod-detail-id-(\d+)\.html)"[^>]*?title="([^"]+)"[^>]*?data-original="([^"]+)"', html):
            href, vid, title, pic = m.group(1), m.group(2), m.group(3), m.group(4)
            tail = html[m.end():m.end() + 500]
            rm = re.search(r'<span class="pic-text[^"]*">([^<]*)</span>', tail)
            remark = rm.group(1).strip() if rm else ""
            items.append({
                "vod_id": vid,
                "vod_name": title.strip(),
                "vod_pic": pic.strip(),
                "vod_remarks": remark,
            })
        return self._dedup(items)

    def _pagecount(self, html, pg, per_page=48):
        m = re.search(r'href="[^"]*?-pg-(\d+)[^"]*?"[^>]*>(尾页|末页)</a>', html)
        if m:
            try:
                return int(m.group(1))
            except Exception:
                pass
        n = len(re.findall(r'/vod-detail-id-\d+\.html', html)) // 2
        if n < per_page:
            return pg
        return 9999

    def _filter_options(self, html, label):
        opts = [{"n": "全部", "v": ""}]
        seen = {""}
        for bm in re.finditer(r'class="stui-screen__list[^"]*"', html):
            seg = html[bm.start():bm.start() + 4000]
            lm = re.search(r'<span class="text-muted">([^<]*)</span>', seg)
            if not lm or label not in lm.group(1):
                continue
            for am in re.finditer(r"<a href='[^']*'[^>]*>([^<]{1,14})</a>", seg):
                name = am.group(1).strip()
                if name and name not in seen:
                    seen.add(name)
                    opts.append({"n": name, "v": name})
            break
        return opts

    def homeContent(self, filter):
        self._reset_seen()
        try:
            html = self._get(self.host + "/")
        except Exception:
            html = ""
        classes = []
        seen_c = set()
        want = ["电影", "连续剧", "综艺", "动漫"]
        for m in re.finditer(r'<a[^>]*href="(/vod-type-id-(\d+)-pg-1\.html)"[^>]*>([^<]+)</a>', html):
            tid, name = m.group(2), m.group(3).strip()
            if tid in seen_c or name not in want:
                continue
            seen_c.add(tid)
            classes.append({"type_id": tid, "type_name": name})
        classes.sort(key=lambda c: want.index(c["type_name"]))
        result = {"class": classes}
        if filter:
            try:
                fhtml = self._get(self.host + "/vod-type-id-1-pg-1.html")
            except Exception:
                fhtml = ""
            result["filters"] = {
                "1": [
                    {"key": "area", "name": "地区", "value": self._filter_options(fhtml, "按地区")},
                    {"key": "year", "name": "年份", "value": self._filter_options(fhtml, "按年份")},
                ]
            }
            for c in classes:
                if c["type_id"] != "1":
                    result["filters"][c["type_id"]] = result["filters"]["1"]
        return result

    def homeVideoContent(self):
        self._reset_seen()
        try:
            html = self._get(self.host + "/")
        except Exception:
            return {"list": []}
        return {"list": self._parse_list(html)}

    def _extend_dict(self, extend):
        if isinstance(extend, dict):
            return extend
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                import json
                d = json.loads(extend)
                return d if isinstance(d, dict) else {}
            except Exception:
                return {}
        return {}

    def categoryContent(self, tid, pg, filter, extend):
        self._reset_seen()
        pg = int(pg) if str(pg).isdigit() else 1
        ext = self._extend_dict(extend)
        area = (ext.get("area") or "").strip()
        year = (ext.get("year") or "").strip()
        if area or year:
            url = "%s/vod-list-id-%s-pg-%d-order--by--class--year-%s-letter--area-%s-lang-.html" % (
                self.host, tid, pg,
                urllib.parse.quote(year), urllib.parse.quote(area))
        else:
            url = "%s/vod-type-id-%s-pg-%d.html" % (self.host, tid, pg)
        try:
            html = self._get(url)
        except Exception:
            return {"list": [], "page": pg, "pagecount": pg, "limit": 48, "total": 0}
        items = self._parse_list(html)
        return {"list": items, "page": pg, "pagecount": self._pagecount(html, pg), "limit": 48, "total": 99999}

    def detailContent(self, ids):
        vid = str(ids[0])
        try:
            html = self._get(self.host + "/vod-detail-id-%s.html" % vid)
        except Exception:
            return {"list": []}
        vod = {"vod_id": vid}
        m = re.search(r'<h3 class="title">([^<]+)</h3>', html)
        vod["vod_name"] = m.group(1).strip() if m else ""
        m = re.search(r'<a class="stui-vodlist__thumb[^"]*"[^>]*data-original="([^"]+)"', html)
        vod["vod_pic"] = m.group(1).strip() if m else ""
        m = re.search(r'主演：</span>(.*?)</p>', html, re.S)
        if m:
            vod["vod_actor"] = ", ".join(re.findall(r'>([^<>]+)</a>', m.group(1))).strip(", ")
        m = re.search(r'导演：</span>(.*?)</p>', html, re.S)
        if m:
            vod["vod_director"] = ", ".join(re.findall(r'>([^<>]+)</a>', m.group(1))).strip(", ")
        m = re.search(r'类型：</span><a[^>]*>([^<]+)</a>', html)
        vod["vod_type"] = m.group(1).strip() if m else ""
        m = re.search(r'地区：</span><a[^>]*>([^<]+)</a>', html)
        vod["vod_area"] = m.group(1).strip() if m else ""
        m = re.search(r'年份：</span>([^<&\s]+)', html)
        vod["vod_year"] = m.group(1).strip() if m else ""
        m = re.search(r'<span class="detail-content"[^>]*>(.*?)</span>', html, re.S)
        if m:
            desc = re.sub(r'<[^>]+>', "", m.group(1))
            vod["vod_content"] = re.sub(r'\s+', " ", desc).strip()
        else:
            m = re.search(r'<span class="detail-sketch">([^<]*)</span>', html)
            vod["vod_content"] = m.group(1).strip() if m else ""
        m = re.search(r'<span class="pic-text[^"]*">([^<]*)</span>', html[:html.find("stui-content__detail") if "stui-content__detail" in html else 4000])
        vod["vod_remarks"] = m.group(1).strip() if m else ""
        play_from, play_url = [], []
        for pm in re.finditer(r'<h3 class="title"><img src="/statics/icon/icon_\d+\.png"/>([^<]+)</h3>.*?<ul class="stui-content__playlist[^"]*">(.*?)</ul>', html, re.S):
            sname, ul = pm.group(1).strip(), pm.group(2)
            if sname in ("猜你喜欢",):
                continue
            eps = []
            for em in re.finditer(r"title='([^']+)'\s+href='(/vod-play-id-\d+-src-\d+-num-\d+\.html)'", ul):
                eps.append("%s$%s" % (em.group(1).strip(), em.group(2)))
            if eps:
                play_from.append(sname)
                play_url.append("#".join(eps))
        vod["vod_play_from"] = "$$$".join(play_from)
        vod["vod_play_url"] = "$$$".join(play_url)
        return {"list": [vod]}

    def _unescape_mac(self, s):
        def rep(x):
            if x.group(1):
                return chr(int(x.group(1), 16))
            return chr(int(x.group(2), 16))
        return re.sub(r'%u([0-9a-fA-F]{4})|%([0-9a-fA-F]{2})', rep, s)

    def playerContent(self, flag, id, vipFlags):
        m = re.search(r'vod-play-id-(\d+)-src-(\d+)-num-(\d+)', str(id))
        if not m:
            return {"parse": 0, "playUrl": "", "url": str(id)}
        vid, src, num = m.group(1), int(m.group(2)), int(m.group(3))
        try:
            html = self._get("%s/vod-play-id-%s-src-%d-num-%d.html" % (self.host, vid, src, num))
        except Exception:
            return {"parse": 0, "playUrl": "", "url": str(id)}
        fm = re.search(r"mac_flag='play'", html)
        dm = re.search(r"mac_url\w*\s*=\s*unescape\((['\"])(.*?)\1\)", html, re.S)
        if not fm or not dm:
            return {"parse": 0, "playUrl": "", "url": str(id)}
        data = self._unescape_mac(dm.group(2))
        groups = data.split("$$$")
        url = ""
        try:
            grp = groups[src - 1] if 0 <= src - 1 < len(groups) else ""
            eps = [e for e in grp.split("#") if e]
            if 0 <= num - 1 < len(eps):
                url = eps[num - 1].split("$", 1)[-1].strip()
            elif eps:
                url = eps[0].split("$", 1)[-1].strip()
        except Exception:
            url = ""
        if not url:
            return {"parse": 0, "playUrl": "", "url": str(id)}
        return {
            "parse": 0,
            "playUrl": "",
            "url": url,
            "header": {
                "User-Agent": self.headers["User-Agent"],
                "Referer": self.host + "/",
            },
        }

    def searchContent(self, key, quick, pg="1"):
        self._reset_seen()
        pg = int(pg) if str(pg).isdigit() else 1
        qk = urllib.parse.quote(key)
        if pg == 1:
            url = "%s/index.php?m=vod-search&wd=%s" % (self.host, qk)
        else:
            url = "%s/vod-search-pg-%d-wd-%s.html" % (self.host, pg, qk)
        try:
            html = self._get(url)
        except Exception:
            return {"list": []}
        items = self._parse_list(html)
        return {"list": items, "page": pg, "pagecount": self._pagecount(html, pg), "limit": 48, "total": 99999}

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        return [200, "video/mpeg", None, ""]



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["八戒", "无尽", "红牛", "闪电"]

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
