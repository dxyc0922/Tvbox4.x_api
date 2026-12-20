# -*- coding: utf-8 -*-
# by @Qist
"""
iKanPP (ikanpp.com) - 海外华人影视聚合 内容均从互联网收集而来 仅供交流学习使用 严禁用于商业用途
"""
import re
import json
import time
import html as html_lib
import requests
from base.spider import Spider


class Spider(Spider):
    def getName(self):
        return 'iKanPP'

    def __init__(self):
        self.host = 'https://www.ikanpp.com'
        self.header = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': '*/*',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Origin': self.host,
            'Referer': self.host + '/',
            'Sec-Fetch-Dest': 'empty',
            'Sec-Fetch-Mode': 'cors',
            'Sec-Fetch-Site': 'same-origin',
            'sec-ch-ua': '"Chromium";v="120", "Not A(Brand";v="24"',
            'sec-ch-ua-mobile': '?0',
            'sec-ch-ua-platform': '"Windows"',
        }
        self.timeout = 20
        self.session = requests.Session()
        self.session.headers.update(self.header)
        self.classes = [
            ('电影', 'movie'),
            ('电视剧', 'tv'),
            ('动漫', 'anime'),
            ('综艺', 'variety'),
            ('纪录片', 'documentary'),
        ]

    def init(self, extend=""):
        ext = (extend or '').strip().rstrip('/')
        if ext.startswith('http'):
            self.host = ext
            self.header['Origin'] = self.host
            self.header['Referer'] = self.host + '/'
            self.session.headers.update(self.header)

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    def _get(self, path, params=None, headers=None):
        h = dict(self.header)
        if headers:
            h.update(headers)
        for _ in range(3):
            try:
                r = self.session.get(self.host + path, params=params, headers=h, timeout=self.timeout)
                if r is not None and r.status_code < 500:
                    return r
            except Exception:
                pass
            time.sleep(0.4)
        return None

    def _get_json(self, path, params=None, headers=None):
        for _ in range(2):
            r = self._get(path, params=params, headers=headers)
            if r is not None and r.status_code == 200:
                try:
                    return r.json()
                except Exception:
                    pass
            time.sleep(0.3)
        return None

    def _make_vod(self, item):
        vid = item.get('id') or ''
        name = item.get('title') or item.get('name') or ''
        if not vid or not name:
            return None
        pic = item.get('cover') or item.get('poster') or ''
        remarks = item.get('remarks') or item.get('status') or ''
        if not remarks:
            rate = item.get('rate') or item.get('score') or ''
            if rate:
                remarks = f'评分 {rate}'
        return {
            'vod_id': str(vid),
            'vod_name': name,
            'vod_pic': pic,
            'vod_remarks': remarks,
        }

    def _browse(self, type_id, pg):
        data = self._get_json(
            '/api/library/browse',
            {'type': type_id, 'page': pg, 'limit': 24, 'sort': 'time_added'},
        )
        lst = []
        if data:
            for item in data.get('list') or []:
                vod = self._make_vod(item)
                if vod:
                    lst.append(vod)
        pagecount = int(data.get('pagecount') or pg) if data else pg
        total = int(data.get('total') or len(lst)) if data else len(lst)
        limit = int(data.get('limit') or 24) if data else 24
        return {
            'list': lst,
            'page': pg,
            'pagecount': max(pg, pagecount),
            'limit': limit,
            'total': total,
        }

    def homeContent(self, filter):
        result = {'class': [{'type_name': n, 'type_id': i} for n, i in self.classes], 'list': []}
        data = self._browse('movie', 1)
        result['list'] = data['list']
        return result

    def homeVideoContent(self):
        return {}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        return self._browse(tid, pg)

    def searchContent(self, key, quick, pg="1"):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        lst = []
        if pg <= 1:
            data = self._get_json('/api/suggest', {'q': key, 'limit': 30})
            for item in (data or {}).get('items') or []:
                href = str(item.get('href') or '')
                if not href.startswith('/title/'):
                    continue
                vod = self._make_vod(item)
                if vod:
                    year = item.get('year') or ''
                    type_label = item.get('typeLabel') or item.get('type') or ''
                    if not vod['vod_remarks']:
                        vod['vod_remarks'] = ' '.join([x for x in [type_label, str(year)] if x])
                    lst.append(vod)
        return {'list': lst, 'page': pg, 'pagecount': pg if lst or pg <= 1 else 1, 'limit': len(lst), 'total': len(lst)}

    def _rsc_text(self, page_html):
        segs = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', page_html, re.S)
        out = []
        for s in segs:
            try:
                out.append(json.loads('"' + s + '"'))
            except Exception:
                pass
        return ''.join(out)

    @staticmethod
    def _strip(text):
        text = re.sub(r'<[^>]+>', ' ', text or '')
        text = html_lib.unescape(text)
        return re.sub(r'\s+', ' ', text).strip()

    @staticmethod
    def _json_str(raw):
        try:
            return json.loads('"' + raw + '"')
        except Exception:
            return raw.replace('\\"', '"').replace('\\n', '\n').replace('\\\\', '\\')

    def _parse_detail(self, page_html):
        info = {
            'name': '',
            'pic': '',
            'year': '',
            'type_name': '',
            'area': '',
            'content': '',
            'actor': '',
            'director': '',
        }
        m = re.search(r'<h1[^>]*>(.*?)</h1>', page_html, re.S)
        if m:
            info['name'] = self._strip(m.group(1))
        title_m = re.search(r'<title>([^<]*)</title>', page_html, re.S)
        if not info['name'] and title_m:
            info['name'] = self._strip(re.split(r'[（(]\d{4}[）)]', title_m.group(1))[0])
        year_m = re.search(r'[（(](\d{4})[）)]', title_m.group(1) if title_m else '')
        if year_m:
            info['year'] = year_m.group(1)

        rsc = self._rsc_text(page_html)
        m = re.search(r'"poster":"([^"]+)"', rsc) or re.search(r'<meta property="og:image" content="([^"]+)"', page_html)
        if m:
            info['pic'] = m.group(1)

        m = re.search(r'"overview":"((?:[^"\\]|\\.)*)"', rsc)
        if m:
            info['content'] = self._json_str(m.group(1))
        if not info['content']:
            m = re.search(r'<p class="text-white/85[^"]*">([\s\S]*?)</p>', page_html)
            if m:
                info['content'] = self._strip(m.group(1))

        m = re.search(r'"credits":(\[[^\]]*\])', rsc)
        if m:
            try:
                credits = json.loads(m.group(1))
                for c in credits:
                    label = c.get('label') or ''
                    value = c.get('value') or ''
                    if label == '导演':
                        info['director'] = value
                    elif label == '主演':
                        info['actor'] = value
            except Exception:
                pass
        if not info['actor']:
            m = re.search(r'<span class="text-faint">主演[^<]*</span><span[^>]*>([\s\S]*?)</span>', page_html)
            if m:
                info['actor'] = self._strip(m.group(1))
        if not info['director']:
            m = re.search(r'<span class="text-faint">导演[^<]*</span><span[^>]*>([\s\S]*?)</span>', page_html)
            if m:
                info['director'] = self._strip(m.group(1))

        m = re.search(r'"meta":\[((?:[^\[\]])*)\],', rsc)
        if m:
            try:
                meta = json.loads('[' + m.group(1) + ']')
                if len(meta) >= 1:
                    info['type_name'] = str(meta[0] or '')
                if len(meta) >= 2 and meta[1]:
                    info['year'] = str(meta[1])
            except Exception:
                pass
        return info

    def detailContent(self, ids):
        if not ids or not ids[0]:
            return {'list': []}
        raw = str(ids[0]).strip()
        title_id = raw
        if raw.startswith('/title/'):
            title_id = raw.split('/title/', 1)[1].split('-')[0]
        elif '/title/' in raw:
            title_id = raw.split('/title/', 1)[1].split('-')[0].split('/')[0].split('?')[0]
        page_url = f'{self.host}/title/{title_id}'
        resp = self._get(f'/title/{title_id}', headers={'Referer': self.host + '/', 'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8', 'Sec-Fetch-Dest': 'document', 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Site': 'same-origin'})
        page_html = resp.text if resp is not None and resp.status_code == 200 else ''
        info = self._parse_detail(page_html)
        if not info['name']:
            info['name'] = raw

        lines_data = self._get_json('/api/lines', {'title': title_id}, headers={'Referer': page_url})
        seasons = (lines_data or {}).get('seasons') or []
        season_nums = [s.get('number') for s in seasons if isinstance(s, dict) and s.get('number')]
        if len(season_nums) > 1:
            calls = []
            for s in season_nums:
                d = self._get_json('/api/lines', {'title': title_id, 's': str(s)}, headers={'Referer': page_url})
                calls.append((s, d or {}))
        else:
            calls = [('', lines_data or {})]

        froms = []
        play_groups = []
        used_names = set()
        for season_num, data in calls:
            for line in data.get('lines') or []:
                eps = line.get('episodes') or []
                if not eps:
                    continue
                sid = str(line.get('sourceId') or '')
                sname = str(line.get('sourceName') or sid or '线路')
                if season_num:
                    sname = f'第{season_num}季·{sname}'
                base = sname
                idx_name = 2
                while sname in used_names:
                    sname = f'{base}({idx_name})'
                    idx_name += 1
                used_names.add(sname)
                eps_list = []
                for idx, ep in enumerate(eps, start=1):
                    ename = str(ep.get('name') or f'第{idx}集')
                    u = str(ep.get('url') or '')
                    if not u:
                        continue
                    if u.startswith('http'):
                        pid = u
                    elif u.startswith('/api/play'):
                        m = re.search(r'[?&]ep=(\d+)', u)
                        epno = m.group(1) if m else str(idx)
                        pid = f'line|{title_id}|{sid}|{epno}|{season_num or ""}'
                    else:
                        continue
                    eps_list.append(f'{ename}${pid}')
                if eps_list:
                    froms.append(sname)
                    play_groups.append('#'.join(eps_list))

        vod = {
            'vod_id': raw,
            'vod_name': info['name'],
            'vod_pic': info['pic'],
            'type_name': info['type_name'],
            'vod_year': info['year'],
            'vod_area': info['area'],
            'vod_actor': info['actor'],
            'vod_director': info['director'],
            'vod_content': info['content'],
            'vod_remarks': '',
            'vod_play_from': '$$$'.join(froms),
            'vod_play_url': '$$$'.join(play_groups),
        }
        return {'list': [vod]}

    def playerContent(self, flag, id, vipFlags):
        raw = str(id or '').strip()
        headers = {'User-Agent': self.header['User-Agent'], 'Referer': self.host + '/'}
        if raw.startswith('http'):
            return {'parse': 0, 'url': raw, 'header': headers, 'playUrl': ''}
        if raw.startswith('line|'):
            parts = raw.split('|')
            if len(parts) >= 4:
                title_id = parts[1]
                sid = parts[2]
                epno = parts[3]
                season = parts[4] if len(parts) > 4 else ''
                params = {'title': title_id, 'play': 1, 'wline': sid, 'wep': epno}
                if season:
                    params['ws'] = season
                data = self._get_json('/api/lines', params, headers={'Referer': f'{self.host}/title/{title_id}'})
                url = ''
                if data:
                    url = str((data.get('stream') or {}).get('url') or '')
                if url:
                    return {'parse': 0, 'url': url, 'header': headers, 'playUrl': ''}
        return {'parse': 0, 'url': '', 'header': headers, 'playUrl': ''}

    def fetch(self, url):
        try:
            resp = self.session.get(url, headers=self.header, timeout=self.timeout)
            resp.encoding = 'utf-8'
            if resp.status_code == 200:
                return resp.text
            return None
        except Exception:
            return None

    def localProxy(self, param):
        return None



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["1080", "360", "4K极速", "如意", "新浪", "无尽", "暴风", "最大", "索尼", "红牛", "量子", "非凡", "高清专线", "魔都"]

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
