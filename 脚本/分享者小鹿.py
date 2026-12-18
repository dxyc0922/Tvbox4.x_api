#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
小鹿快看 xlkk.tv · 视频源（Python 版）
（2026-12-14 逆向官方 Android/TV 包实测，照多多影视源的格式写）

站点形态：xlkk.tv 只是官方下载页，没有网页版。播放源在 App 后端，
TV 版包内 native 库解密得到，游客态全通，不用账号：
  - 配置：GET https://jar.td866181.com:5010/client-software-configure/json
    返回 base_url 等；备用域名 jar.td866182.com:5020，主域名挂了自动切。
  - 热榜：GET {base}/tb-search-rank-model/select?page={页}
    每页 10 条，共约 20 页 200 条，type_id 20 电视剧 / 21 动漫 /
    22 电影 / 23 综艺。没有分类列表接口，分类就是热榜全量拉回来
    按 type_id 过滤分页；推荐是热榜全量。
  - 搜索：GET {base}/vod/search?wd={关键词}
    返回 data 数组（最多 40 条，page 参数无效，始终第一页）。
  - 详情：GET {base}/vod/play?id={vod_id}
    返回 list[0]：vod_play_from / vod_play_url（$$$ 分线路，# 分集，
    集名$token）+ play_from_parsers（每条线路对应的解析接口，
    url 里的 {url} 占位符填集 token，返回 JSON 的 url 字段即直链）。
  - 搜索/详情的 data/list 有时是 AES-256-CBC 加密的 base64 字符串
    （官方规则包里就是这么解的），本文件含纯 Python AES 解密兜底
    （装了 pycryptodome 时优先用它），明文数组时直接用。

播放：集 token 送线路自己的解析接口现取直链（多为 m3u8，带时效），
playerContent 重新拉详情取新鲜 token。解析接口有 https 也有 http
裸 IP 的，https 解析的线路排前面；某条线播不了就换线。直链要带
okhttp UA（浏览器 UA+Referer 反而 403）。只做免费线路，App 内的
VIP/积分/广告门不绕。

部署：把本文件放到 /sdcard/py/xlkk_spider.py，TVBox 配置：
  {"key":"xlkk","name":"小鹿快看","type":3,"api":"py/xlkk_spider.py",
   "searchable":1,"quickSearch":1,"filterable":0,"ext":{}}

vod_id 编码：列表/搜索 id 是 vod_id 数字串。
选集 id：“{vod_id}@{线路序号}@{集序号}”，线路序号是详情原始顺序，
详情里展示顺序把 https 解析的线排前面，但 id 里的序号不变。
"""

import base64
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.append('..')
try:
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def init(self, extend=""):
            pass

UA = "okhttp/4.12.0"
BASES = ["https://jar.td866181.com:5010", "https://jar.td866182.com:5020"]
PAGE_SIZE = 24
# 官方规则包里写死的 AES 参数（data/list 加密时用）
_AES_KEY = b"AD42F8897B035B7580E4FEF999857481"
_AES_IV = b"8866668865741258"

CLASSES = [
    ("rec", "推荐"),
    ("20", "电视剧"),
    ("22", "电影"),
    ("21", "动漫"),
    ("23", "综艺"),
]

_TAG_RE = re.compile(r'<[^>]+>')
_WS_RE = re.compile(r'\s+')


def _strip_html(text):
    if not text:
        return ""
    return _WS_RE.sub(' ', _TAG_RE.sub(' ', str(text))).strip()


# ============================================================
# AES-256-CBC 解密兜底：优先 pycryptodome，没有就纯 Python 实现
# （data/list 偶尔是加密的 base64 字符串，明文时用不到）
# ============================================================
def _aes_cbc_decrypt(ct):
    try:
        from Crypto.Cipher import AES
        return AES.new(_AES_KEY, AES.MODE_CBC, _AES_IV).decrypt(ct)
    except Exception:
        pass
    return _aes_cbc_decrypt_pure(ct)


_SBOX = None
_INV_SBOX = None


def _aes_init_sbox():
    global _SBOX, _INV_SBOX
    if _SBOX is not None:
        return
    p = q = 1
    sbox = [0] * 256
    inv = [0] * 256
    while True:
        p = p ^ ((p << 1) & 0xff) ^ (0x1b if p & 0x80 else 0)
        q ^= (q << 1) & 0xff
        q ^= (q << 2) & 0xff
        q ^= (q << 4) & 0xff
        q &= 0xff
        if q & 0x80:
            q ^= 0x09
        q &= 0xff
        x = s = q
        for _ in range(4):
            x = ((x << 1) | (x >> 7)) & 0xff
            s ^= x
        s = (s ^ 0x63) & 0xff
        sbox[p] = s
        inv[s] = p
        if p == 1:
            break
    sbox[0] = 0x63
    inv[0x63] = 0
    _SBOX, _INV_SBOX = sbox, inv


def _gf_mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = ((a << 1) ^ (0x1b if a & 0x80 else 0)) & 0xff
        b >>= 1
    return r


def _aes_key_expand(key):
    _aes_init_sbox()
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = [_SBOX[t[1]] ^ rcon, _SBOX[t[2]], _SBOX[t[3]], _SBOX[t[0]]]
            rcon = ((rcon << 1) ^ (0x1b if rcon & 0x80 else 0)) & 0xff
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return w, nr


def _aes_decrypt_block(block, w, nr):
    s = list(block)

    def add_round(rnd):
        for c in range(4):
            for r in range(4):
                s[r + 4 * c] ^= w[rnd * 4 + c][r]

    def inv_shift_sub():
        t = list(s)
        for r in range(4):
            for c in range(4):
                t[r + 4 * c] = s[r + 4 * ((c - r) % 4)]
        return [_INV_SBOX[b] for b in t]

    add_round(nr)
    for rnd in range(nr - 1, 0, -1):
        s[:] = inv_shift_sub()
        add_round(rnd)
        for c in range(4):
            a0, a1, a2, a3 = s[4 * c:4 * c + 4]
            s[4 * c] = _gf_mul(a0, 14) ^ _gf_mul(a1, 11) ^ _gf_mul(a2, 13) ^ _gf_mul(a3, 9)
            s[4 * c + 1] = _gf_mul(a0, 9) ^ _gf_mul(a1, 14) ^ _gf_mul(a2, 11) ^ _gf_mul(a3, 13)
            s[4 * c + 2] = _gf_mul(a0, 13) ^ _gf_mul(a1, 9) ^ _gf_mul(a2, 14) ^ _gf_mul(a3, 11)
            s[4 * c + 3] = _gf_mul(a0, 11) ^ _gf_mul(a1, 13) ^ _gf_mul(a2, 9) ^ _gf_mul(a3, 14)
    s[:] = inv_shift_sub()
    add_round(0)
    return s


def _aes_cbc_decrypt_pure(ct):
    w, nr = _aes_key_expand(_AES_KEY)
    plain = bytearray()
    prev = list(_AES_IV)
    for off in range(0, len(ct), 16):
        block = list(ct[off:off + 16])
        dec = _aes_decrypt_block(block, w, nr)
        plain.extend(dec[i] ^ prev[i] for i in range(16))
        prev = block
    return bytes(plain)


def _unpack_array(root, field):
    """取响应里的数组字段：明文数组直接用，加密字符串先 AES 解。"""
    if not isinstance(root, dict):
        return []
    raw = root.get(field)
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            ct = base64.b64decode(re.sub(r'\s+', '', raw.strip()))
            if not ct or len(ct) % 16:
                return []
            plain = _aes_cbc_decrypt(ct)
            pad = plain[-1]
            if 0 < pad <= 16:
                plain = plain[:-pad]
            arr = json.loads(plain.decode('utf-8', 'replace'))
            if isinstance(arr, list):
                return arr
            if isinstance(arr, dict):
                # 解密后也可能是 {code, data:[...]} 这种包一层的形态
                for k in (field, 'data', 'list'):
                    if isinstance(arr.get(k), list):
                        return arr[k]
        except Exception:
            return []
    return []


def createSpider():
    return Spider()


class Spider(_BaseSpider):
    def __init__(self):
        self._base = None
        self._base_exp = 0
        self._rank_items = None
        self._rank_exp = 0

    # ---------- 基础 ----------

    def init(self, extend=""):
        self._base = None
        self._base_exp = 0
        self._rank_items = None
        self._rank_exp = 0

    def getName(self):
        return "小鹿快看"

    def _http_get_json(self, url, timeout=15):
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8', 'replace'))
        except Exception:
            return None

    def _get_base(self):
        """当前可用后端地址（主域名挂了自动切备用，缓存 30 分钟）。"""
        now = time.time()
        if self._base and self._base_exp > now:
            return self._base
        for base in BASES:
            cfg = self._http_get_json(
                base + "/client-software-configure/json", timeout=8)
            got = ""
            if isinstance(cfg, dict):
                got = str((cfg.get('data') or {}).get('base_url') or '')
                got = got.rstrip('/')
            if got:
                self._base = got
                self._base_exp = now + 1800
                return got
        self._base = BASES[0]
        self._base_exp = now + 300
        return BASES[0]

    def _api_get(self, path, timeout=15):
        base = self._get_base()
        data = self._http_get_json(base + path, timeout=timeout)
        if data is not None:
            return data
        # 主域名失败时换备用域名再试一次
        for alt in BASES:
            if alt == base:
                continue
            data = self._http_get_json(alt + path, timeout=timeout)
            if data is not None:
                self._base = alt
                self._base_exp = time.time() + 1800
                return data
        return None

    def _rank_all(self):
        """热榜全量缓存（分类过滤用），20 页并行拉，缓存 30 分钟。"""
        now = time.time()
        if self._rank_items and self._rank_exp > now:
            return self._rank_items
        paths = ["/tb-search-rank-model/select?page=%d" % pg
                 for pg in range(1, 21)]
        try:
            with ThreadPoolExecutor(max_workers=10) as ex:
                pages = list(ex.map(lambda p: self._api_get(p), paths))
        except Exception:
            pages = [self._api_get(p) for p in paths]
        items, seen = [], set()
        for data in pages:
            for it in _unpack_array(data, "data"):
                vid = str(it.get('vod_id') or '')
                if not vid or vid in seen:
                    continue
                seen.add(vid)
                items.append(it)
        if items:
            self._rank_items = items
            self._rank_exp = now + 1800
        return items

    def _vod_item(self, it):
        remarks = []
        for k in ('vod_remarks', 'type_name', 'vod_year'):
            if it.get(k):
                remarks.append(str(it[k]))
        return {
            'vod_id': str(it.get('vod_id') or ''),
            'vod_name': str(it.get('vod_name') or ''),
            'vod_pic': str(it.get('vod_pic') or ''),
            'vod_remarks': ' · '.join(remarks),
        }

    def _page(self, items, pg):
        pg = max(1, int(pg or 1))
        total = len(items)
        pagecount = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        start = (pg - 1) * PAGE_SIZE
        vods = [self._vod_item(it)
                for it in items[start:start + PAGE_SIZE]
                if it.get('vod_id') and it.get('vod_name')]
        return {'list': vods, 'page': pg, 'pagecount': pagecount,
                'limit': PAGE_SIZE, 'total': total}

    # ---------- 接口 ----------

    def homeContent(self, filter=False):
        classes = [{'type_id': tid, 'type_name': name}
                   for tid, name in CLASSES]
        return {'class': classes, 'filters': {}}

    def homeVideoContent(self):
        try:
            items = self._rank_all()
        except Exception:
            items = []
        vods = [self._vod_item(it) for it in items[:PAGE_SIZE]
                if it.get('vod_id') and it.get('vod_name')]
        return {'list': vods}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            items = self._rank_all()
            if str(tid) != 'rec':
                items = [it for it in items
                         if str(it.get('type_id')) == str(tid)]
        except Exception:
            items = []
        return self._page(items, pg)

    def searchContent(self, key, quick, pg="1"):
        pg = max(1, int(pg or 1))
        if pg > 1:
            # 后端搜索不分页，始终返回前 40 条
            return {'list': [], 'page': pg, 'pagecount': 1,
                    'limit': 40, 'total': 0}
        data = self._api_get(
            "/vod/search?wd=" + urllib.parse.quote(str(key or '')),
            timeout=20)
        vods = [self._vod_item(it) for it in _unpack_array(data, "data")
                if it.get('vod_id') and it.get('vod_name')]
        return {'list': vods, 'page': pg, 'pagecount': 1,
                'limit': 40, 'total': len(vods)}

    def _fetch_detail(self, vod_id):
        data = self._api_get(
            "/vod/play?id=" + urllib.parse.quote(str(vod_id)), timeout=20)
        rows = _unpack_array(data, "list")
        return rows[0] if rows else None

    @staticmethod
    def _line_score(parsers):
        """线路排序分：有 https 解析接口的排前面。"""
        if not parsers:
            return 2
        for p in parsers:
            if p and str(p.get('url') or '').lower().startswith('https:'):
                return 0
        return 1

    def detailContent(self, ids):
        vod_id = str(ids[0]) if ids else ''
        try:
            info = self._fetch_detail(vod_id)
        except Exception:
            info = None
        if not info:
            return {'list': []}
        from_list = str(info.get('vod_play_from') or '').split('$$$')
        url_list = str(info.get('vod_play_url') or '').split('$$$')
        parser_groups = info.get('play_from_parsers')
        if not isinstance(parser_groups, list):
            parser_groups = []
        lines = []
        for i, name in enumerate(from_list):
            eps_raw = [e for e in str(
                url_list[i] if i < len(url_list) else '').split('#') if e]
            if not eps_raw:
                continue
            parsers = parser_groups[i] if i < len(parser_groups) else []
            eps = []
            for ei, part in enumerate(eps_raw):
                ep_name = part.split('$', 1)[0] if '$' in part \
                    else '第%d集' % (ei + 1)
                eps.append('%s$%s@%d@%d' % (ep_name, vod_id, i, ei))
            lines.append((self._line_score(parsers), i,
                          name or '线路%d' % (i + 1), '#'.join(eps)))
        lines.sort(key=lambda x: (x[0], x[1]))
        vod = {
            'vod_id': str(info.get('vod_id') or vod_id),
            'vod_name': str(info.get('vod_name') or ''),
            'vod_pic': str(info.get('vod_pic') or ''),
            'vod_remarks': str(info.get('vod_remarks') or ''),
            'vod_year': str(info.get('vod_year') or ''),
            'vod_area': str(info.get('vod_area') or ''),
            'vod_actor': str(info.get('vod_actor') or ''),
            'vod_director': str(info.get('vod_director') or ''),
            'type_name': str(info.get('type_name') or
                             info.get('vod_class') or ''),
            'vod_content': _strip_html(info.get('vod_content')),
            'vod_play_from': '$$$'.join(x[2] for x in lines),
            'vod_play_url': '$$$'.join(x[3] for x in lines),
        }
        return {'list': [vod]}

    def playerContent(self, flag, id, vipFlags):
        try:
            return self._play(flag, id)
        except Exception:
            return {'parse': 0, 'msg': '播放解析异常，请重试或换线路'}

    def _play(self, flag, pid):
        parts = str(pid or '').split('@')
        if len(parts) < 3:
            return {'parse': 0, 'msg': '集数地址无效，请换线路'}
        vod_id = parts[0]
        try:
            line_idx = int(parts[1])
            ep_idx = int(parts[2])
        except Exception:
            return {'parse': 0, 'msg': '集数地址无效，请换线路'}
        # 重新拉详情取新鲜 token（token 带时效）
        info = self._fetch_detail(vod_id)
        if not info:
            return {'parse': 0, 'msg': '详情加载失败，请重试'}
        url_list = str(info.get('vod_play_url') or '').split('$$$')
        eps_raw = [e for e in str(
            url_list[line_idx] if line_idx < len(url_list) else ''
        ).split('#') if e]
        part = eps_raw[ep_idx] if ep_idx < len(eps_raw) else ''
        token = part.split('$', 1)[1] if '$' in part else part
        if not token:
            return {'parse': 0, 'msg': '集数地址为空，请换线路'}
        # token 本身就是直链时直接返回
        if re.match(r'https?://', token, re.I) and \
                re.search(r'\.(m3u8|mp4)(\?|$)', token, re.I):
            return {'parse': 0, 'url': token,
                    'header': {'User-Agent': UA}}
        parser_groups = info.get('play_from_parsers')
        if not isinstance(parser_groups, list):
            parser_groups = []
        parsers = list(parser_groups[line_idx]
                       if line_idx < len(parser_groups) else [])
        # https 解析接口优先
        parsers.sort(key=lambda p: 0 if str(
            (p or {}).get('url') or '').lower().startswith('https:') else 1)
        for p in parsers:
            if not p or not p.get('url'):
                continue
            api = str(p['url']).replace(
                '{url}', urllib.parse.quote(token, safe=''))
            data = self._http_get_json(api, timeout=20)
            if not isinstance(data, dict):
                continue
            field = p.get('jsonPlayUrl') or 'url'
            direct = data.get(field) or data.get('url') or \
                (data.get('data') or {}).get('url') or ''
            if direct and re.match(r'https?://', str(direct), re.I):
                return {'parse': 0, 'url': str(direct),
                        'header': {'User-Agent': UA}}
        # 解析全失败时，若 token 是 http 地址就交给 App 网页解析兜底
        if re.match(r'https?://', token, re.I):
            return {'parse': 1, 'url': token,
                    'header': {'User-Agent': UA}}
        return {'parse': 0, 'msg': '这条线路解析失败，请换线路'}

    def isVideoFormat(self, url):
        if not url:
            return False
        u = str(url).lower()
        return '.m3u8' in u or '.mp4' in u or '.flv' in u or '.ts' in u

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        return []

    def action(self, action, value):
        return ""

    def destroy(self):
        pass



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["暴风", "量子"]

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
