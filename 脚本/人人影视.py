# -*- coding: utf-8 -*-
# 人人视频 / RRSP 可用源（基于 mh.yichengwlkj.com / api.rrmj.plus）
# 修复：过滤非剧集卡片、统一封面/标题字段
import base64
import hashlib
import hmac
import json
import time
import urllib.parse
import urllib.request
import uuid

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

try:
    from base.spider import Spider as _Base
except Exception:
    class _Base:
        pass


class Spider(_Base):
    def getName(self):
        return '人人视频'

    def init(self, extend=''):
        self.host = 'api.rrmj.plus'
        self.ss = b'ES513W0B1CsdUrR13Qk5EgDAKPeeKZY'
        self.dk = b'3b744389882a4067'
        self.iv = b'b1da7878016e4e2b'
        self.ref = 'https://mh.yichengwlkj.com/'
        self.ua = ('Mozilla/5.0 (Linux; Android 16; PJX110) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36')
        # 分类：id -> (显示名, position)
        self.cate_map = {
            '36': ('精选', 'CHANNEL_INDEX'),
            '257': ('电影', 'CHANNEL_MOVIE'),
            '260': ('美剧', 'CHANNEL_USK'),
            '263': ('韩剧', 'CHANNEL_KR'),
            '655': ('动漫', 'CHANNEL_CHN'),
            '266': ('日剧', 'CHANNEL_JP'),
            '272': ('英剧', 'CHANNEL_UK'),
        }
        # 这些 sectionType 不是剧集列表，直接跳过
        self.skip_types = {
            'MAGIC_CUBE', 'TOP', 'BANNER', 'AD', 'INFO_FLOW',
            'NAVIGATION', 'ICON', 'CHANNEL'
        }

    def _rr(self, path, params=None):
        if params is None:
            params = {}
        ts = int(time.time() * 1000)
        dev = uuid.uuid4().hex
        qs_parts = []
        for k in sorted(params):
            qs_parts.append('%s=%s' % (k, urllib.parse.quote(str(params[k]), safe='')))
        qs = '&'.join(qs_parts)
        sign_str = 'GET\naliId:%s\nct:web_applet\ncv:1.0.0\nt:%s\n%s?%s' % (
            dev, ts, path, qs)
        sg = base64.b64encode(
            hmac.new(self.ss, sign_str.encode(), hashlib.sha256).digest()
        ).decode()
        url = 'https://%s%s' % (self.host, path)
        if qs:
            url += '?' + qs
        req = urllib.request.Request(url, headers={
            'x-ca-sign': sg,
            't': str(ts),
            'aliId': dev,
            'umid': dev,
            'deviceId': dev,
            'clientVersion': '1.0.0',
            'cv': '1.0.0',
            'clientType': 'web_applet',
            'ct': 'web_applet',
            'uet': '9',
            'User-Agent': self.ua,
            'Origin': self.ref[:-1],
            'Referer': self.ref,
        })
        body = urllib.request.urlopen(req, timeout=15).read()
        try:
            dec = unpad(
                AES.new(self.dk, AES.MODE_ECB).decrypt(base64.b64decode(body)), 16
            ).decode()
            return json.loads(dec)
        except Exception:
            try:
                return json.loads(body.decode('utf-8', 'replace'))
            except Exception:
                return {}

    def _proxy_pic(self, pic):
        """把防盗链图片转成走本地代理，壳子才能显示"""
        if not pic:
            return ''
        if pic.startswith('http://'):
            pic = 'https://' + pic[7:]
        # FongMi / OK影视 常用写法
        try:
            base = self.getProxyUrl()
        except Exception:
            base = ''
        if base:
            sep = '&' if '?' in base else '?'
            return f"{base}{sep}do=img&url={urllib.parse.quote(pic)}"
        # 兜底 proxy:// 协议
        return f"proxy://do=img&url={urllib.parse.quote(pic)}"

    def _pick_item(self, item):
        """从不同区块结构中统一取出剧集信息，非剧集返回 None"""
        # 必须有 dramaId
        did = item.get('dramaId')
        if did is None or did == '':
            # 搜索结果常用 id
            did = item.get('id')
        if did is None or did == '':
            return None
        did = str(did)

        # 标题：兼容多种字段
        title = (
            item.get('title')
            or item.get('dramaTitle')
            or item.get('name')
            or item.get('subTitle')
            or ''
        )
        title = str(title).strip()
        # 过滤明显不是剧名的短词
        if not title or title in ('全部', '全部分类', '排行榜', '电影', '更多'):
            return None
        if len(title) <= 1:
            return None

        # 封面：兼容多种字段
        pic = (
            item.get('cover')
            or item.get('verticalCover')
            or item.get('coverUrl')
            or item.get('cover3Url')
            or item.get('cover3')
            or item.get('imgUrl')
            or item.get('mobileImgUrl')
            or ''
        )
        if isinstance(pic, dict):
            pic = pic.get('url') or ''
        pic = str(pic).strip()
        pic = self._proxy_pic(pic)

        remarks = (
            item.get('recommendInfo')
            or item.get('cornerMark')
            or item.get('score')
            or item.get('year')
            or item.get('playStatus')
            or ''
        )
        remarks = str(remarks).strip()

        return {
            'vod_id': did,
            'vod_name': title,
            'vod_pic': pic,
            'vod_remarks': remarks,
        }

    def _extract_list(self, data):
        """从 page 接口结果中提取剧集列表"""
        videos = []
        seen = set()
        sections = (data.get('data') or {}).get('sections') or []
        for sec in sections:
            stype = (sec.get('sectionType') or '').upper()
            if stype in self.skip_types:
                continue
            for item in sec.get('sectionContents') or []:
                card = self._pick_item(item)
                if not card:
                    continue
                if card['vod_id'] in seen:
                    continue
                seen.add(card['vod_id'])
                videos.append(card)
        return videos

    def homeContent(self, filter):
        classes = [
            {'type_id': k, 'type_name': v[0]}
            for k, v in self.cate_map.items()
        ]
        return {'class': classes, 'filters': {}}

    def homeVideoContent(self):
        data = self._rr('/m-station/app/page', {
            'position': 'CHANNEL_INDEX',
            'pageNum': 1,
            'personalRecommend': 0,
        })
        return {'list': self._extract_list(data)}

    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg) if str(pg).isdigit() else 1
        pos = self.cate_map.get(str(tid), ('精选', 'CHANNEL_INDEX'))[1]
        data = self._rr('/m-station/app/page', {
            'position': pos,
            'pageNum': page,
            'personalRecommend': 0,
        })
        videos = self._extract_list(data)
        return {
            'list': videos,
            'page': page,
            'pagecount': 9999 if videos else page,
            'limit': 20,
            'total': 999999,
        }

    def searchContent(self, key, quick, pg='1'):
        page = int(pg) if str(pg).isdigit() else 1
        data = self._rr('/m-station/search/drama', {
            'keywords': key,
            'pageNum': page,
            'pageSize': 20,
        })
        videos = []
        for item in (data.get('data') or {}).get('searchDramaList') or []:
            card = self._pick_item(item)
            if card:
                # 搜索结果里 id 字段是剧集 id
                if not card['vod_id'] or card['vod_id'] == 'None':
                    card['vod_id'] = str(item.get('id') or '')
                if card['vod_id']:
                    videos.append(card)
        return {
            'list': videos,
            'page': page,
            'pagecount': 9999 if videos else page,
            'limit': 20,
            'total': 999999,
        }

    def detailContent(self, ids):
        did = str(ids[0])
        data = self._rr('/m-station/drama/page', {
            'hsdrOpen': 0,
            'isAgeLimit': 0,
            'dramaId': did,
            'pageNum': 1,
            'pageSize': 300,
        })
        d = data.get('data') or {}
        info = d.get('dramaInfo') or {}
        if not info:
            return {'list': []}

        eps = d.get('episodeList') or []
        play_list = []
        for e in eps:
            no = e.get('episodeNo') or (len(play_list) + 1)
            sid = e.get('sid') or ''
            if not sid:
                continue
            token = base64.b64encode(
                json.dumps({'d': did, 's': sid}, separators=(',', ':')).encode()
            ).decode()
            play_list.append('%s$%s' % (no, token))

        if not play_list:
            return {'list': []}

        title = info.get('title') or info.get('name') or ''
        pic = info.get('cover') or info.get('cover3Url') or info.get('coverUrl') or ''
        pic = self._proxy_pic(pic)
        return {
            'list': [{
                'vod_id': did,
                'vod_name': title,
                'vod_pic': pic,
                'vod_year': str(info.get('year') or ''),
                'vod_area': info.get('area') or '',
                'vod_remarks': info.get('playStatus') or info.get('serialStatus') or '',
                'vod_actor': info.get('actor') or '',
                'vod_director': info.get('director') or '',
                'vod_content': info.get('plotType') or info.get('subtitle') or info.get('shortDesc') or '',
                'vod_play_from': '人人视频',
                'vod_play_url': '#'.join(play_list),
            }]
        }

    def playerContent(self, flag, id, vipFlags):
        try:
            j = json.loads(base64.b64decode(id + '=' * (-len(id) % 4)).decode())
            did, sid = j.get('d', ''), j.get('s', '')
            if not did or not sid:
                return {'parse': 0, 'url': '', 'header': {}}

            last = ''
            for q in ('HD', 'SD'):
                pl = self._rr('/m-station/drama/play', {
                    'hsdrOpen': 0,
                    'dramaId': did,
                    'episodeSid': sid,
                    'quality': q,
                    'hevcOpen': 0,
                    'tria4k': 0,
                })
                pd = pl.get('data') or {}
                m3 = pd.get('m3u8') or {}
                ns = pd.get('newSign') or ''
                if not m3.get('url') or len(ns) < 20:
                    continue
                try:
                    u = unpad(
                        AES.new(ns[4:20].encode(), AES.MODE_CBC, self.iv).decrypt(
                            base64.b64decode(m3['url'])
                        ), 16
                    ).decode()
                    if u.startswith('http'):
                        return {
                            'parse': 0,
                            'url': u,
                            'header': {
                                'User-Agent': self.ua,
                                'Referer': self.ref,
                            }
                        }
                    last = u
                except Exception:
                    continue
            if last:
                return {
                    'parse': 0,
                    'url': last,
                    'header': {'User-Agent': self.ua, 'Referer': self.ref}
                }
        except Exception:
            pass
        return {'parse': 0, 'url': '', 'header': {}}

    def isVideoFormat(self, url):
        u = url or ''
        return bool('.m3u8' in u or '.mp4' in u or 'auth_key=' in u)

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        # 代理防盗链封面图
        if str(param.get('do') or '') == 'img':
            url = param.get('url') or ''
            if not url:
                return [404, 'text/plain', b'']
            try:
                req = urllib.request.Request(url, headers={
                    'User-Agent': self.ua,
                    'Referer': self.ref,
                })
                with urllib.request.urlopen(req, timeout=12) as r:
                    data = r.read()
                    ctype = r.headers.get('Content-Type') or 'image/jpeg'
                return [200, ctype, data]
            except Exception:
                return [404, 'text/plain', b'']
        return [200, 'text/plain', b'']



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
