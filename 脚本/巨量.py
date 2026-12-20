# -*- coding: utf-8 -*-
"""
巨量资源 - https://juliang.app (资源站 2.0, AppleCMS V10 JSON 采集接口)
接口: https://api.juliang.live/api/provide/vod/  (ac=detail/ac=list, t=分类, wd=搜索, pg=页码, h=最近小时)

结构参照用户的 秘书ai短剧.py (base.spider 基类 + 生命周期方法 + 模块级入口函数)。

相对原插件的修复:
  1. 去掉 Cookie 获取/维护逻辑 (JSON 采集接口无需 Cookie);
  2. 去掉请求限速 (接口为采集 API, 放宽为不限速, 仅保留重试退避);
  3. 搜索缓存加 TTL (120s) + 数量上限 (30 条, 淘汰最旧), 不再无限增长;
  4. 全部用 JSON 解析, 不再依赖脆弱的 HTML 正则;
  5. 翻页使用接口返回的真实 page/pagecount/total, 不再用假分页值;
  6. 域名/接口可通过 extend 的 host 字段覆盖, 方便换备用接口。

实测 (2026-10-24, 沙箱验证):
  分类: ?ac=list 返回全量 class (顶级 1-7 + 全部子分类);
  列表: ?ac=detail&t=5&pg=1 → 20 条/页, 真实 pagecount/total;
  详情: ?ac=detail&ids={id} → 含 vod_play_from/vod_play_url (名称$链接 多线路多集);
  搜索: ?wd=关键词 → 正常返回;
  播放: jlm3u8 线路为直链 smart.m3u8 (parse=0 直放), jlplayer 线路为网页链接 (parse=1 兜底)。
"""
import json
import time
from urllib.parse import quote
import requests
from base.spider import Spider


class Spider(Spider):
    name = "巨量资源"
    API_URL = "https://api.juliang.live/api/provide/vod/"
    SITE_URL = "https://juliang.app/"

    searchable = 1
    quickSearch = 1
    filterable = 1
    changeable = 1

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://juliang.app/",
    }

    play_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "*/*",
    }

    # 接口不可用时的兜底分类 (顶级)
    FALLBACK_CLASSES = [
        {"type_id": 1, "type_name": "电影"},
        {"type_id": 2, "type_name": "电视剧"},
        {"type_id": 3, "type_name": "动漫"},
        {"type_id": 4, "type_name": "综艺"},
        {"type_id": 5, "type_name": "短剧"},
        {"type_id": 6, "type_name": "体育赛事"},
        {"type_id": 7, "type_name": "AI制作"},
    ]

    FILTERS = {}

    # 搜索缓存: TTL 120s, 最多保留 30 个关键词, 超出淘汰最旧
    _SEARCH_CACHE = {}
    _SEARCH_CACHE_TTL = 120
    _SEARCH_CACHE_MAX = 30

    def __init__(self):
        super().__init__()
        self._session = requests.Session()
        self._session.headers.update(self.headers)

    def _log(self, msg):
        print(f"[{self.name}] {msg}")

    @staticmethod
    def _clean(x):
        if not x:
            return ""
        try:
            import re as _re
            x = _re.sub(r"<[^>]+>", "", str(x))
        except Exception:
            x = str(x)
        return x.replace("&nbsp;", " ").strip()

    def _get_json(self, params, max_retry=3, timeout=15):
        """请求采集接口并返回解析后的 dict, 失败返回 {}"""
        for attempt in range(max_retry):
            try:
                resp = self._session.get(self.API_URL, params=params,
                                         timeout=timeout)
                if resp.status_code == 200 and resp.text:
                    data = resp.json()
                    if isinstance(data, dict):
                        return data
                    self._log(f"接口返回异常类型: {type(data)}")
                else:
                    self._log(f"接口异常状态 {resp.status_code}")
            except Exception as e:
                self._log(f"接口请求失败({attempt + 1}/{max_retry}): {e}")
            if attempt < max_retry - 1:
                time.sleep(0.5 * (attempt + 1))
        return {}

    @staticmethod
    def _pick_vod_card(v):
        """从接口 vod 记录中提取列表页所需字段"""
        return {
            "vod_id": str(v.get("vod_id", "")),
            "vod_name": str(v.get("vod_name", "")).strip(),
            "vod_pic": str(v.get("vod_pic", "") or ""),
            "vod_remarks": str(v.get("vod_remarks", "") or "").strip(),
        }

    @classmethod
    def _class_list_from_api(cls, data):
        """从接口 class 字段构建 TVBox 分类列表 (顶级 + 子分类)"""
        classes = data.get("class") or []
        out = []
        seen = set()
        top = [c for c in classes if not c.get("type_pid")]
        subs = [c for c in classes if c.get("type_pid")]
        for c in top + subs:
            tid = str(c.get("type_id", ""))
            if not tid or tid in seen:
                continue
            seen.add(tid)
            out.append({"type_id": tid, "type_name": str(c.get("type_name", tid))})
        return out

    def init(self, extend=""):
        try:
            if extend:
                ext = json.loads(extend) if isinstance(extend, str) else extend
                if isinstance(ext, dict):
                    host = ext.get("host")
                    if host:
                        # host 可为完整接口地址或站点根地址
                        host = str(host).rstrip("/")
                        if host.endswith("/api/provide/vod"):
                            self.API_URL = host + "/"
                        elif host.endswith("/api/provide/vod/"):
                            self.API_URL = host
                        else:
                            self.API_URL = host + "/api/provide/vod/"
                        self._session.headers["Referer"] = host + "/"
        except Exception as e:
            self._log(f"解析 extend 失败: {e}")
        self._log("初始化完成")

    def getName(self):
        return self.name

    def homeContent(self, filter=False):
        data = self._get_json({"ac": "list"})
        classes = self._class_list_from_api(data)
        if not classes:
            classes = [dict(c) for c in self.FALLBACK_CLASSES]
        result = {"class": classes}
        if filter:
            result["filters"] = self.FILTERS
            result["filter"] = self.FILTERS
        return result

    def homeVideoContent(self):
        # h=24: 最近 24 小时更新的内容
        data = self._get_json({"ac": "detail", "h": 24})
        items = [self._pick_vod_card(v) for v in (data.get("list") or []) if v.get("vod_id")]
        return {"list": items[:36]}

    def categoryContent(self, tid, pg, filter=False, content=None):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        if pg < 1:
            pg = 1
        data = self._get_json({"ac": "detail", "t": str(tid), "pg": pg})
        items = [self._pick_vod_card(v) for v in (data.get("list") or []) if v.get("vod_id")]
        try:
            pagecount = int(data.get("pagecount") or 1)
            total = int(data.get("total") or len(items))
            limit = int(data.get("limit") or 20)
        except Exception:
            pagecount, total, limit = 1, len(items), 20
        return {"list": items, "page": pg, "pagecount": pagecount,
                "limit": limit, "total": total}

    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, (list, tuple)) else ids
        data = self._get_json({"ac": "detail", "ids": str(vid)})
        raw = None
        for v in (data.get("list") or []):
            if str(v.get("vod_id")) == str(vid):
                raw = v
                break
        if not raw:
            return {"list": []}
        # vod_play_from / vod_play_url: 多线路用 $$$ 分隔, 集数用 # 分隔, 名称$链接
        froms = str(raw.get("vod_play_from", "") or "").split("$$$")
        urls = str(raw.get("vod_play_url", "") or "").split("$$$")
        pairs = [(f.strip(), u.strip()) for f, u in zip(froms, urls)
                if f.strip() and u.strip()]
        play_from = "$$$".join(f for f, _ in pairs)
        play_url = "$$$".join(u for _, u in pairs)
        vod = {
            "vod_id": str(vid),
            "vod_name": self._clean(raw.get("vod_name")),
            "vod_pic": str(raw.get("vod_pic", "") or ""),
            "type_name": str(raw.get("type_name", "") or ""),
            "vod_year": str(raw.get("vod_year", "") or ""),
            "vod_area": str(raw.get("vod_area", "") or ""),
            "vod_remarks": str(raw.get("vod_remarks", "") or ""),
            "vod_actor": self._clean(raw.get("vod_actor")),
            "vod_director": self._clean(raw.get("vod_director")),
            "vod_content": self._clean(raw.get("vod_content") or raw.get("vod_blurb")),
            "vod_play_from": play_from,
            "vod_play_url": play_url,
        }
        return {"list": [vod]}

    def playerContent(self, flag, id, vipFlags=None):
        url = str(id) if str(id).startswith("http") else self.base_site() + str(id)
        header = dict(self.play_headers)
        # m3u8 直链直接播放; 其余 (如 jlplayer 网页线路) 交由嗅探/网页解析
        if ".m3u8" in url or ".mp4" in url:
            return {"parse": 0, "playUrl": "", "url": url, "header": header}
        return {"parse": 1, "playUrl": "", "url": url, "header": header}

    def base_site(self):
        return self.SITE_URL

    def searchContent(self, key, quick=False, pg="1"):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        if pg < 1:
            pg = 1
        ckey = (str(key), pg)
        now = time.time()
        # 清理过期与超量缓存
        hit = self._SEARCH_CACHE.get(ckey)
        if hit and now - hit[0] < self._SEARCH_CACHE_TTL:
            return hit[1]
        self._gc_search_cache(now)
        data = self._get_json({"ac": "detail", "wd": str(key), "pg": pg})
        items = [self._pick_vod_card(v) for v in (data.get("list") or []) if v.get("vod_id")]
        try:
            pagecount = int(data.get("pagecount") or 1)
            total = int(data.get("total") or len(items))
        except Exception:
            pagecount, total = 1, len(items)
        result = {"list": items, "page": pg, "pagecount": pagecount,
                  "limit": 20, "total": total}
        # 数量上限: 超出淘汰最旧
        while len(self._SEARCH_CACHE) >= self._SEARCH_CACHE_MAX:
            oldest = min(self._SEARCH_CACHE, key=lambda k: self._SEARCH_CACHE[k][0])
            self._SEARCH_CACHE.pop(oldest, None)
        self._SEARCH_CACHE[ckey] = (now, result)
        return result

    def _gc_search_cache(self, now):
        for k in [k for k, v in self._SEARCH_CACHE.items()
                  if now - v[0] >= self._SEARCH_CACHE_TTL]:
            self._SEARCH_CACHE.pop(k, None)

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        try:
            self._session.close()
        except Exception:
            pass

    def localProxy(self, param):
        return None


_spider = None


def _get_spider():
    global _spider
    if _spider is None:
        _spider = Spider()
    return _spider


def init(extend=""):
    return _get_spider().init(extend)


def homeContent(filter=False):
    return _get_spider().homeContent(filter)


def homeVideoContent():
    return _get_spider().homeVideoContent()


def categoryContent(tid, pg, filter=False, extend=None):
    return _get_spider().categoryContent(tid, pg, filter, extend)


def detailContent(ids):
    return _get_spider().detailContent(ids)


def playerContent(flag, id, vipFlags=None):
    return _get_spider().playerContent(flag, id, vipFlags)


def searchContent(key, quick=False, pg="1"):
    return _get_spider().searchContent(key, quick, pg)


def isVideoFormat(url):
    return _get_spider().isVideoFormat(url)


def manualVideoCheck():
    return _get_spider().manualVideoCheck()


def localProxy(param):
    return _get_spider().localProxy(param)



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["jlplayer"]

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
_TVBOX_CAT_TITLES = ["麻辣女教师", "団鬼六女教师", "新任女教师：美术室的情事", "女教师[电影解说]", "Miss女教师", "新任女教师：喜欢还是爱", "女教师日记3", "女教师的性爱玩具", "霸道总裁与乡村女教师", "女教师日记 被禁止的性", "女教师：肮脏的放学后", "暗黑女教师", "消失的女教师", "杀手女教师", "女教师", "共和国女教师", "淫乱巨乳女教师", "女教师破坏", "被变态跟踪的新人女教师", "金瓶梅(杨思敏版)", "新金瓶梅剧集", "金瓶梅II爱的奴隶", "金瓶梅禁传", "千禧金瓶梅", "金瓶梅之鸳鸯戏床", "金瓶梅2：爱的奴隶", "聊斋金瓶梅", "金瓶梅", "新金瓶梅", "金瓶梅2爱的奴隶", "拿坡里少年自拍日记", "地狱自拍[电影解说]", "自拍复印机", "自拍", "地狱自拍", "自拍英雄传", "自拍照 69", "自拍照2", "性爱自拍", "情色自拍", "自拍复印机[电影解说]", "高潮吧！性鬼人间", "高潮医生", "妻子的性高潮生活", "死亡高潮2：末日", "要命高潮：双腿间的秘密", "以高潮之名：OneTaste的故事", "死亡高潮", "神鬼也高潮", "高潮", "性高潮高公司：美国邪教组织OneTaste的故事", "性高潮讲座", "性欲女神：高潮迭起", "高潮西餐厅", "高潮点", "蓝色高潮", "信号：最后的高潮", "新春的高潮", "在出差地被上司多次弄到高潮的女职员", "高潮冲锋队"]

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
