# -*- coding: utf-8 -*-

import re
import json
from urllib.parse import urlencode

# ---- TVBox 内置基类（部署环境必有）；本地测试时降级为 requests fallback ----
try:
    from base.spider import Spider as _BaseSpider
except ImportError:
    _BaseSpider = None

if _BaseSpider is None:
    import requests

    class _FallbackSpider(object):
        def fetch(self, url, headers=None, **kwargs):
            return requests.get(url, headers=headers, timeout=30)

        def post(self, url, headers=None, data=None, **kwargs):
            return requests.post(url, headers=headers, data=data, timeout=30)

        def log(self, msg):
            print(msg)

    _BaseSpider = _FallbackSpider


class Spider(_BaseSpider):
    # ===== 站点配置（改这里即可换站 / 换源）=====
    HOST = "https://eco.fe-spark.cn"
    API = "/api/provide/vod"          # MacCMS V10 兼容 JSON 接口
    UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

    # ===== 框架必须：返回源名称 =====
    def getName(self):
        return "🌟 EcoHub 影视"

    # ===== 初始化（extend 可传 JSON 覆盖 host / source）=====
    def init(self, extend=""):
        self.host = self.HOST
        self.source = ""              # 可选：限定某个采集源，如 "2470287370"
        self.headers = {
            "User-Agent": self.UA,
            "Referer": self.host + "/",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        # extend 示例：{"host":"https://你的域名","source":"2470287370"}
        if extend:
            try:
                cfg = json.loads(extend)
                if cfg.get("host"):
                    self.host = str(cfg["host"]).rstrip("/")
                if cfg.get("source"):
                    self.source = str(cfg["source"])
            except Exception:
                pass

    # ===================== 工具方法 =====================
    def _api(self, params):
        """拼接接口地址并用基类 fetch 请求，返回 dict（带 2 次重试）"""
        params = {k: v for k, v in params.items() if v not in (None, "")}
        if self.source:
            params.setdefault("source", self.source)
        url = self.host + self.API + "?" + urlencode(params)
        last = {}
        for _ in range(3):
            try:
                resp = self.fetch(url, headers=self.headers)
            except Exception:
                resp = None
            if resp is None:
                continue
            text = resp.text if hasattr(resp, "text") else resp
            try:
                last = json.loads(text)
                if last.get("code") == 1 or "list" in last or "class" in last:
                    return last
            except Exception:
                last = {}
        return last

    @staticmethod
    def _to_int(v, default=0):
        try:
            return int(v)
        except Exception:
            return default

    def _norm_list(self, data):
        """把接口 list 归一化为 TVBox 卡片字段"""
        items = data.get("list") or data.get("vod") or []
        out = []
        for it in items:
            out.append({
                "vod_id": str(it.get("vod_id")),
                "vod_name": it.get("vod_name", ""),
                "vod_pic": it.get("vod_pic", ""),
                "vod_remarks": it.get("vod_remarks", ""),
            })
        return out

    # ===================== 五大接口 =====================
    def homeContent(self, filter):
        """首页分类 + 筛选条件（filter=True 才返回 filters）"""
        data = self._api({"ac": "class"})
        classes = []
        for c in data.get("class") or []:
            classes.append({
                "type_id": str(c.get("type_id")),
                "type_name": c.get("type_name", ""),
            })
        result = {"class": classes}
        if filter:
            filters = {}
            for tid, flist in (data.get("filters") or {}).items():
                fout = []
                for f in flist:
                    vals = [{"n": v.get("n", ""), "v": v.get("v", "")}
                            for v in f.get("value", [])]
                    fout.append({
                        "key": f.get("key", ""),
                        "name": f.get("name", ""),
                        "value": vals,
                    })
                filters[str(tid)] = fout
            result["filters"] = filters
        return result

    def homeVideoContent(self):
        """首页推荐：取 电影/连续剧/动漫 各若干拼成（首页不走分类）"""
        items = []
        for tid in ("8", "26", "1"):
            data = self._api({"ac": "list", "t": tid, "pg": "1"})
            items.extend(self._norm_list(data)[:8])
            if len(items) >= 24:
                break
        return {"list": items[:24]}

    def categoryContent(self, tid, pg, filter, extend):
        """分类列表：t=分类id，extend 里的筛选项直接转发为查询参数"""
        params = {"ac": "list", "t": str(tid),
                  "pg": str(max(1, self._to_int(pg, 1)))}
        extend = extend or {}
        for k, v in extend.items():
            # 跳过空值与 MacCMS 的「其他」占位 __others__
            if v not in (None, "", "__others__"):
                params[str(k)] = str(v)
        data = self._api(params)
        items = self._norm_list(data)
        return {
            "list": items,
            "page": self._to_int(data.get("page"), 1),
            "pagecount": self._to_int(data.get("pagecount"), 1),
            "limit": self._to_int(data.get("limit"), len(items)),
            "total": self._to_int(data.get("total") or data.get("recordcount"), 0),
        }

    def detailContent(self, ids):
        """详情：取播放线路与剧集（vod_play_url 已是直接 m3u8 直链）"""
        vid = str(ids[0])
        data = self._api({"ac": "detail", "ids": vid})
        items = data.get("list") or data.get("vod") or []
        if not items:
            return {"list": []}
        it = items[0]
        return {"list": [{
            "vod_id": str(it.get("vod_id", vid)),
            "vod_name": it.get("vod_name", ""),
            "vod_pic": it.get("vod_pic", ""),
            "vod_play_from": it.get("vod_play_from", ""),
            "vod_play_url": it.get("vod_play_url", ""),
            "vod_remarks": it.get("vod_remarks", ""),
            "vod_year": it.get("vod_year", ""),
        }]}

    def searchContent(self, key, quick, pg="1"):
        """搜索：wd=关键词"""
        data = self._api({"ac": "search", "wd": str(key),
                          "pg": str(max(1, self._to_int(pg, 1)))})
        items = self._norm_list(data)
        return {
            "list": items,
            "page": self._to_int(data.get("page"), 1),
            "pagecount": self._to_int(data.get("pagecount"), 1),
        }

    def playerContent(self, flag, id, vipFlags):
        """播放：id 已是直链（详情接口给的 m3u8/mp4），直接返回 parse=0"""
        url = (id or "").strip()
        if re.match(r"^https?://", url, re.I) and re.search(
                r"\.(m3u8|mp4|flv|mkv|ts|mpd)([?#]|$)", url, re.I):
            return {"parse": 0, "url": url, "header": self.headers}
        # 兜底：从可能带参数的串里正则提取直链
        m = re.search(r"https?://[^\s\"'<>]+?\.(?:m3u8|mp4)[^\s\"'<>]*", url)
        if m:
            return {"parse": 0, "url": m.group(0), "header": self.headers}
        return {"parse": 1, "url": url, "header": self.headers}

    # ===================== 框架辅助方法 =====================
    def isVideoFormat(self, url):
        return bool(re.search(r"\.(m3u8|mp4|flv|mkv|ts|mpd)([?#]|$)",
                              str(url or ""), re.I))

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        return [404, "text/plain", "", ""]

    def destroy(self):
        pass


# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["光速(GS)-gsm3u8", "光速(GS)-gsyun", "巨量-jlplayer", "红牛(HN)-hnm3u8", "红牛(HN)-hnyun", "速博(SUBO)-subyun"]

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
_TVBOX_CAT_BLOCK = ["伦理片"]
_TVBOX_CAT_IDS = []
_TVBOX_CAT_VALUES = []
_TVBOX_CAT_TITLES = ["女教师", "女教师2", "女教师1", "女教师肮脏的放学后", "女教师日记 被禁止的性", "女教师日记3隐藏的性", "女教师日记3：隐藏的性", "Dカップ女教師", "麻辣女教师", "乡村女教师", "杀手女教师", "消失的女教师", "我的野蛮女教师2", "女体育教师", "金瓶梅禁传", "金瓶梅(杨思敏版)", "金瓶梅之鸳鸯戏床", "金瓶梅II爱的奴隶", "地狱自拍", "高潮", "高潮艺术", "高潮医生", "高潮冲锋队", "高潮吧！性鬼人间", "神鬼也高潮", "性高潮讲座2", "死亡高潮2：末日", "唱歌也可以高潮", "性欲女神：高潮迭起", "性高潮高公司：美国邪教组织OneTaste的故事", "性贼", "性奴", "性兽", "性徒", "性罪", "性晶", "性侵者", "性变态", "性妲己", "性展览", "性昏迷", "性觉醒", "性本恶", "性赞助", "性游戏", "性喜剧", "性星系", "性冷淡", "性瘾者", "性猜谜", "三级七日情", "三级薔薇之恋", "情爱第三级", "港台三级魔情女", "绝种贱男之爱在三级的日子"]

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
