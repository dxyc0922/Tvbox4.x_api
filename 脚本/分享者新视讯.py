# -*- coding: utf-8 -*-
# 新视讯影视：由 分享者新视讯.js 移植的 TVBox / 鱼壳 webhtv Python 插件。
# 用法：本文件放到手机 /sdcard/py/分享者新视讯.py，站点配置 api 填 file:///sdcard/py/分享者新视讯.py
# 对接站点：m.sunnafh.com（/api/mw-movie/anonymous/* 接口），只做接口读取与解析，不存任何片源。
#
# 移植说明：
#   原版是 TVBox 的 JS 爬虫（var rule = {...} + js: 代码块），这里改成标准 Python Spider，
#   列表 / 搜索 / 详情 / 播放四条链路的参数、签名、字段映射与原版一一对应。
#   签名算法：sign = SHA1( MD5( "参数串&key=xxx&t=毫秒时间戳" ).hexdigest() )，与原版一致。
import gzip
import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request

try:
    from base.spider import Spider
except ImportError:
    sys.path.append('..')
    from base.spider import Spider

# ---------------------------------------------------------------- 基础配置
BASE = 'https://m.sunnafh.com'
SIGN_KEY = 'cb808529bae6b6be45ecfab29a4889bc'
DEVICE_ID = '63ffad23-a598-4f96-85d7-7bf5f3e4a0a2'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')

LIST_API = '/api/mw-movie/anonymous/video/list'
SEARCH_API = '/api/mw-movie/anonymous/video/searchByWordPageable'
DETAIL_API = '/api/mw-movie/anonymous/video/detail'
PLAY_API = '/api/mw-movie/anonymous/v2/video/episode/url'

PAGE_SIZE = 30
SEARCH_SIZE = 12
TIMEOUT = 15
RETRY = 3
RETRY_BACKOFF = 0.4

HOME_TTL = 300
CATEGORY_TTL = 60
SEARCH_TTL = 120
DETAIL_TTL = 300
PLAY_TTL = 20          # 播放地址带时效签名，只缓存极短时间

CLASSES = [
    {'type_id': '1', 'type_name': '电影'},
    {'type_id': '2', 'type_name': '电视剧'},
    {'type_id': '3', 'type_name': '综艺'},
    {'type_id': '4', 'type_name': '动漫'},
]

SORT_OPTS = [
    {'n': '最新', 'v': '1'},
    {'n': '最热', 'v': '2'},
    {'n': '好评', 'v': '3'},
]

# 直链正则：能直接丢给播放器的地址
VIDEO_RE = re.compile(r'\.(m3u8|mp4|flv|mkv|ts|mov)(\?|$)', re.I)
M3U8_RE = re.compile(r'\.m3u8(\?|$)', re.I)

_cache = {}


# ---------------------------------------------------------------- 小工具
def text(value):
    return '' if value is None else str(value).strip()


def page_of(value):
    m = re.match(r'\s*[+-]?\d+', text(value))
    return max(1, int(m.group(0))) if m else 1


def to_int(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def as_list(value):
    return value if isinstance(value, list) else []


def clean_html(value):
    s = text(value)
    s = re.sub(r'<[^>]+>', ' ', s)
    s = s.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&quot;', '"')
    return re.sub(r'\s+', ' ', s).strip()


def cached(key, ttl, loader):
    """带 TTL 的轻量缓存，避免边翻页边搜把接口打爆。"""
    now = time.time()
    item = _cache.get(key)
    if item and item[0] > now:
        return item[1]
    value = loader()
    if len(_cache) > 300:
        _cache.clear()
    _cache[key] = (now + ttl, value)
    return value


def sign_of(pairs, ts):
    """与原版一致：SHA1( MD5(参数串 + key + t) 的十六进制字符串 )"""
    raw = '&'.join('%s=%s' % (k, v) for k, v in pairs) + '&key=' + SIGN_KEY + '&t=' + ts
    return hashlib.sha1(hashlib.md5(raw.encode('utf-8')).hexdigest().encode('utf-8')).hexdigest()


def http_json(path, pairs, retry=RETRY, timeout=TIMEOUT):
    """带签名的匿名接口请求，网络抖动时退避重试。"""
    last = None
    for i in range(max(1, retry)):
        try:
            ts = str(int(time.time() * 1000))
            query = urllib.parse.urlencode(pairs, quote_via=urllib.parse.quote)
            headers = {
                'User-Agent': UA,
                'Accept': 'application/json, text/plain, */*',
                'deviceId': DEVICE_ID,
                'sign': sign_of(pairs, ts),
                't': ts,
            }
            req = urllib.request.Request(BASE + path + '?' + query, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                if resp.headers.get('Content-Encoding') == 'gzip':
                    body = gzip.decompress(body)
            data = json.loads(body.decode('utf-8', 'replace'))
            code = data.get('code')
            if code not in (0, 200):
                raise RuntimeError('接口返回 code=%s msg=%s' % (code, data.get('msg')))
            return data
        except Exception as exc:                     # 网络/解析/接口抖动统一重试
            last = exc
            if i + 1 < retry:
                time.sleep(RETRY_BACKOFF * (i + 1))
    raise last


def img_of(url):
    """源站海报是 webp，部分 TVBox 版本认不出；走它的图片处理参数转成 jpg。"""
    url = text(url)
    if not url:
        return ''
    if '.webp' in url.lower() and 'x-oss-process' not in url:
        url += ('&' if '?' in url else '?') + 'x-oss-process=image/format,jpg'
    return url


def year_of(row):
    year = text(row.get('vodYear'))
    if year:
        return year
    m = re.match(r'(\d{4})', text(row.get('vodPubdate')))
    return m.group(1) if m else ''


def vod_item(row):
    """列表 / 搜索共用的条目映射（字段来自原版一级与搜索代码块）。"""
    return {
        'vod_id': text(row.get('vodId')),
        'vod_name': text(row.get('vodName')),
        'vod_pic': img_of(row.get('vodPic')),
        'vod_remarks': text(row.get('vodRemarks')) or text(row.get('vodVersion')),
        'vod_year': year_of(row),
    }


def rank_by_keyword(rows, kw):
    """站方搜索是分词模糊匹配，把片名真正含关键词的排前面（不删结果，避免误杀）。"""
    key = text(kw).lower()
    if not key:
        return rows
    hit = [x for x in rows if key in text(x.get('vodName')).lower()]
    if not hit:
        return rows
    rest = [x for x in rows if key not in text(x.get('vodName')).lower()]
    return hit + rest


def split_play_id(value):
    """播放 id 兼容三种写法：'剧id|集id'、新视讯原始播放页 URL、'剧id_集id'。"""
    s = text(value)
    m = re.search(r'/sid/(\d+)', s)
    if m:
        nid = m.group(1)
        m2 = re.search(r'/play/(\d+)', s)
        return (m2.group(1) if m2 else ''), nid
    if '|' in s:
        parts = s.split('|')
        if len(parts) >= 2:
            return parts[0].strip(), parts[-1].strip()
    if '_' in s:
        parts = s.split('_')
        if len(parts) >= 2 and parts[0].isdigit() and parts[-1].isdigit():
            return parts[0], parts[-1]
    return '', ''


def pick_play_url(items):
    """一条剧集通常返回多档清晰度，优先挑能直接播的 m3u8，其次分辨率最高的。"""
    best, best_score = '', -1
    for it in items:
        url = text(it.get('url'))
        if not url or not VIDEO_RE.search(url):
            continue
        res = to_int(it.get('resolution'), 0)
        score = res + (1000 if M3U8_RE.search(url) else 0)
        if score > best_score:
            best, best_score = url, score
    if not best:
        for it in items:
            url = text(it.get('url'))
            if url:
                return url
    return best


# ---------------------------------------------------------------- 插件主体
class Spider(Spider):

    def getName(self):
        return '新视讯影视'

    def init(self, extend=''):
        # 站点换域名时，可在配置里传 {"host": "https://新域名"}，不用改文件
        global BASE
        cfg = text(extend)
        if cfg.startswith('{'):
            try:
                data = json.loads(cfg)
                host = text(data.get('host') or data.get('site') or data.get('base'))
                if host:
                    BASE = host.rstrip('/')
            except Exception:
                pass
        return

    def isVideoFormat(self, url):
        return bool(VIDEO_RE.search(text(url)))

    def manualVideoCheck(self):
        return False

    def homeContent(self, filter):
        result = {'class': CLASSES}
        if filter:
            result['filters'] = {
                c['type_id']: [{'key': 'sort', 'name': '排序', 'value': SORT_OPTS}]
                for c in CLASSES
            }
        return result

    def homeVideoContent(self):
        try:
            return {'list': self.categoryContent('1', 1, False, {}).get('list', [])}
        except Exception:
            return {'list': []}

    def categoryContent(self, tid, pg, filter, extend):
        tid = text(tid) or '1'
        pg = page_of(pg)
        sort = '1'
        if isinstance(extend, dict) and text(extend.get('sort')):
            sort = text(extend.get('sort'))
        pairs = [
            ('pageNum', pg),
            ('pageSize', PAGE_SIZE),
            ('sort', sort),
            ('sortBy', '1'),
            ('type1', tid),
        ]
        try:
            data = cached('cat:%s:%s:%s' % (tid, sort, pg), CATEGORY_TTL,
                          lambda: http_json(LIST_API, pairs))
        except Exception:
            return {'list': [], 'page': pg, 'pagecount': pg, 'limit': PAGE_SIZE, 'total': 0}
        body = data.get('data') or {}
        rows = as_list(body.get('list'))
        return {
            'list': [vod_item(x) for x in rows],
            'page': pg,
            'pagecount': to_int(body.get('totalPage'), pg) or pg,
            'limit': PAGE_SIZE,
            'total': to_int(body.get('totalCount'), len(rows)),
        }

    def detailContent(self, ids):
        tid = text(ids[0] if ids else '')
        tid = tid.split('|')[0].strip()
        if not tid:
            return {'list': []}
        try:
            data = cached('detail:' + tid, DETAIL_TTL,
                          lambda: http_json(DETAIL_API, [('id', tid)]))
        except Exception:
            return {'list': []}
        info = data.get('data') or {}

        plays = []
        for idx, ep in enumerate(as_list(info.get('episodeList'))):
            nid = text(ep.get('nid'))
            if not nid:
                continue
            name = text(ep.get('name')).replace('$', ' ').replace('#', ' ')
            if not name:
                name = '第%d集' % (idx + 1)
            plays.append('%s$%s|%s' % (name, tid, nid))

        vod = {
            'vod_id': tid,
            'vod_name': text(info.get('vodName')),
            'vod_pic': img_of(info.get('vodPic')),
            'type_name': text(info.get('vodClass')),
            'vod_year': text(info.get('vodYear')),
            'vod_area': text(info.get('vodArea')),
            'vod_lang': text(info.get('vodLang')),
            'vod_remarks': text(info.get('vodRemarks')),
            'vod_actor': text(info.get('vodActor')),
            'vod_director': text(info.get('vodDirector')),
            'vod_content': clean_html(info.get('vodContent')),
            'vod_play_from': '分享者在线',
            'vod_play_url': '#'.join(plays),
        }
        return {'list': [vod]}

    def searchContent(self, key, quick, pg='1'):
        kw = text(key)
        page = page_of(pg)
        if not kw:
            return {'list': [], 'page': page, 'pagecount': 0, 'limit': SEARCH_SIZE, 'total': 0}
        pairs = [
            ('keyword', kw),
            ('pageNum', page),
            ('pageSize', SEARCH_SIZE),
            ('type', 'false'),
        ]
        try:
            data = cached('search:%s:%s' % (kw, page), SEARCH_TTL,
                          lambda: http_json(SEARCH_API, pairs))
        except Exception:
            return {'list': [], 'page': page, 'pagecount': page, 'limit': SEARCH_SIZE, 'total': 0}
        body = data.get('data') or {}
        rows = rank_by_keyword(as_list(body.get('list')), kw)
        return {
            'list': [vod_item(x) for x in rows],
            'page': page,
            'pagecount': to_int(body.get('totalPage'), page) or page,
            'limit': SEARCH_SIZE,
            'total': to_int(body.get('totalCount'), len(rows)),
        }

    def playerContent(self, flag, id, vipFlags=None):
        pid, nid = split_play_id(id)
        url = ''
        if pid and nid:
            pairs = [('clientType', '1'), ('id', pid), ('nid', nid)]
            try:
                data = cached('play:%s:%s' % (pid, nid), PLAY_TTL,
                              lambda: http_json(PLAY_API, pairs, retry=2))
                items = as_list((data.get('data') or {}).get('list'))
                url = pick_play_url(items)
            except Exception:
                url = ''

        header = {'User-Agent': UA}
        if url:
            if VIDEO_RE.search(url):
                return {'parse': 0, 'playUrl': '', 'url': url, 'header': header}
            # 不是直链，交给客户端嗅探 / 解析
            return {'parse': 1, 'playUrl': '', 'url': url, 'header': header}

        # 接口没给地址时，退回原版播放页，让客户端自己去探
        fallback = '%s/vod/play/%s/sid/%s' % (BASE, pid, nid) if pid and nid else text(id)
        return {'parse': 1, 'playUrl': '', 'url': fallback, 'header': header}

    def localProxy(self, param):
        return None

    def destroy(self):
        _cache.clear()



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
