# -*- coding: utf-8 -*-
import json
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from base64 import b64encode, b64decode
from urllib.parse import quote

from base.spider import Spider


class Spider(Spider):

    def init(self, extend=""):
        # 抓包固定参数（com.dongyu.movies 1.0.0）
        self.device_id = "5218a2f5f561aaad"
        self.app_id = "10003"
        self.app_version = "1.0.0"
        self.app_key = "00823f50736454de37cfef8b260c9e35"
        self.app_secret = "aca767d257733a3d97fe125bb9150feb"
        # apiVersion 头 = 服务端唯一硬门禁（缺头即报"只接收POST请求"）
        self.api_version = "w2yj3m9b"
        self.headers = {
            'User-Agent': 'okhttp/4.9.0',
            'apiVersion': self.api_version,
            # 以下为贴近真机的无害静态头（实测均可删，防服务端加严）
            'appId': self.app_id,
            'version': self.app_version,
            'package': 'com.dongyu.movies',
            'deviceId': self.device_id,
            'AppKey': self.app_key,
            'AppSecret': self.app_secret,
            'appName': 'lanlan',
        }
        # 灰度下发的业务域名（抓包实测）
        self.hosts = ['http://134.175.188.60:2025', 'https://ngsp2.10000.im']
        self.host = self.hosts[0]
        self.M = 'Tcgomtsdwz'

    def getName(self):
        return "南瓜影视"

    def isVideoFormat(self, url):
        return bool(re.search(r'\.(m3u8|mp4|flv|mkv|ts)', url or '', re.I))

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    # ---------------- 首页 ----------------
    def homeContent(self, filter):
        hdata = self.getdata('/api.php/%s/gmsugsctlmjfdjeo' % self.M, {'tid': '0'})
        d = hdata['data'] or {}
        vlist = d.get('tj', []) or []
        sub_data = d.get('sub_data', []) or []
        classes = []
        filters = {}
        for i in sub_data:
            classes.append({'type_id': str(i.get('type_id')), 'type_name': i.get('type_name')})
            dl = i.get('data') or []
            for it in dl:
                it['type_id'] = i.get('type_id')
            vlist.extend(dl)
        if classes:
            with ThreadPoolExecutor(max_workers=min(len(classes), 8)) as executor:
                for cid, ft in executor.map(self.getf, classes):
                    if len(ft):
                        filters[cid] = ft
        return {'class': classes, 'filters': filters, 'list': vlist}

    def homeVideoContent(self):
        try:
            data = self.getdata('/api.php/%s/hntyjobzaoyrfynh' % self.M, {'tid': '0', 'pg': '1'})
            return {'list': data.get('data') or []}
        except Exception:
            return {'list': []}

    # ---------------- 分类 ----------------
    def categoryContent(self, tid, pg, filter, extend):
        body = {"tid": tid, "pg": pg}
        if extend:
            for k in ('area', 'lang', 'year', 'type', 'orderBy'):
                v = extend.get(k)
                if v:
                    body[k] = v
        data = self.getdata('/api.php/%s/gbuvymmzcnpozcnj' % self.M, body)
        dd = (data.get('data') or {})
        lst = dd.get('data') or []
        limit = len(lst) or 50
        pagecount = int(pg or 1) + 1 if lst else int(pg or 1)
        return {'list': lst, 'page': int(pg or 1), 'pagecount': pagecount,
                'limit': limit, 'total': pagecount * limit}

    def getf(self, mp):
        ft, cid = [], str(mp['type_id'])
        try:
            fdata = self.getdata('/api.php/%s/gbuvymmzcnpozcnj' % self.M, {'tid': cid, 'pg': '1'})
            dy = ['area', 'year', 'lang', 'type']
            fd = (fdata.get('data') or {}).get('type_extend', {}) or {}
            for dkey in fd:
                if dkey in dy and fd[dkey]:
                    values = [v.strip() for v in str(fd[dkey]).split(",") if v.strip()]
                    if values:
                        ft.append({"key": dkey, "name": dkey,
                                   "value": [{"n": v, "v": v} for v in values]})
            return (cid, ft)
        except Exception:
            return (cid, ft)

    # ---------------- 详情 ----------------
    def detailContent(self, ids):
        try:
            data = self.getdata('/api.php/%s/yfpnncbqeejpzcbr' % self.M, {'ids': ids[0]})
        except Exception:
            return {'list': []}
        vod = data.get('data') or {}
        if not isinstance(vod, dict) or not vod.get('vod_name'):
            return {'list': []}
        plist = []
        names = []
        play_urls = vod.get('vod_play_url') or []
        if isinstance(play_urls, dict):
            play_urls = [play_urls]
        if not isinstance(play_urls, list):
            play_urls = []
        for i in play_urls:
            if not isinstance(i, dict):
                continue
            ulist = []
            name = (i.get('name') or i.get('id') or '').split(' ')[0]
            if not name:
                name = i.get('id') or '线路'
            names.append(name)
            jdata = {'parse': ''}
            p = i.get('parse')
            if isinstance(p, list) and len(p):
                jdata['parse'] = self.e64(json.dumps(p, ensure_ascii=False))
            elif isinstance(p, str) and p:
                jdata['parse'] = self.e64(json.dumps([p], ensure_ascii=False))
            for j in (i.get('data') or []):
                u = j.get('url') or j.get('translation_url') or ''
                u = re.sub(r'^3abfc0://', '', u)
                if not u:
                    continue
                jdata['url'] = u
                ulist.append(f'{j.get("name") or ""}${self.e64(json.dumps(jdata, ensure_ascii=False))}')
            if ulist:
                plist.append('#'.join(ulist))
        vod['vod_play_from'] = '$$$'.join(names)
        vod['vod_play_url'] = '$$$'.join(plist)
        vod.pop('cover_list', None)
        return {'list': [vod]}

    # ---------------- 搜索 ----------------
    def searchContent(self, key, quick, pg="1"):
        body = {"wd": key, "tid": "0", "pg": pg}
        data = self.getdata('/api.php/%s/fbyvgecswvxykjzy' % self.M, body)
        dl = data.get('data') or []
        if isinstance(dl, dict):
            dl = dl.get('list') or dl.get('data') or []
        vlist = []
        for i in dl:
            if isinstance(i, dict):
                i.pop('vod_play_from', None)
                vlist.append(i)
        return {'list': vlist, 'page': int(pg or 1),
                'pagecount': int(pg or 1) + 1 if vlist else int(pg or 1)}

    # ---------------- 播放 ----------------
    def playerContent(self, flag, id, vipFlags):
        if id and '$' in id:
            id = id.split('$')[-1]
        try:
            data = json.loads(self.d64(id))
        except Exception:
            data = {'url': id}
        parse = data.get('parse')
        url = data.get('url', '')
        if parse:
            try:
                parse = json.loads(self.d64(parse))
            except Exception:
                parse = None
        is_direct = bool(url) and self.isVideoFormat(url)
        p, head = (0 if is_direct else 1), ''
        if url and not is_direct and parse:
            for pj in parse:
                if not pj or not pj.startswith('http'):
                    continue
                try:
                    resp = self.fetch(f'{pj}{url}&version={self.app_version}&user_name=游客_3abfc0',
                                      self.headers)
                    jd = resp.json()
                    d2 = jd.get('data') or {}
                    nu = d2.get('url') or jd.get('url')
                    if nu and 'AdvertisementVideo' in nu:
                        continue
                    if nu:
                        url = nu
                        head = d2.get('header') or jd.get('header') or {'User-Agent': 'okhttp/4.9.0'}
                        p = 0
                        break
                except Exception:
                    continue
        if url and 'AdvertisementVideo' in url:
            return {'parse': 1, 'url': '', 'header': {'User-Agent': 'okhttp/4.9.0'}}
        return {'parse': p, 'url': url, 'header': head}

    def localProxy(self, param):
        pass

    # ---------------- 网络层 ----------------
    def getdata(self, path, params=None, host=None):
        body = {'appVersion': self.app_version, 'appKey': self.app_key, 'appSecret': self.app_secret}
        if params:
            body.update({k: v for k, v in params.items() if v not in (None, '')})
        q = '&'.join(f'{k}={quote(str(v), safe="")}' for k, v in body.items())
        headers = self.headers.copy()
        headers['requestId'] = str(uuid.uuid4())
        headers['timestamp'] = str(int(time.time() * 1000))
        hosts = [host] if host else self.hosts
        last_err = None
        for h in hosts:
            try:
                response = self.get(f'{h}{path}?{q}', headers=headers)
                rdata = response.text
                if not rdata:
                    raise ValueError('empty response')
                return json.loads(rdata)
            except Exception as ex:
                last_err = ex
                continue
        raise last_err

    def get(self, url, headers=None):
        import requests
        return requests.get(url, headers=headers or self.headers, timeout=(10, 25))

    def post(self, url, headers=None, data=None):
        import requests
        return requests.post(url, headers=headers or self.headers, data=data, timeout=(10, 25))

    def fetch(self, url, headers=None):
        import requests
        return requests.get(url, headers=headers or self.headers, timeout=(10, 25))

    # ---------------- 工具 ----------------
    def e64(self, text):
        try:
            return b64encode(text.encode('utf-8')).decode('utf-8')
        except Exception:
            return ""

    def d64(self, encoded_text):
        try:
            return b64decode(encoded_text.encode('utf-8')).decode('utf-8')
        except Exception:
            return ""



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["天堂线路", "腾讯线路", "高清线路"]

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
