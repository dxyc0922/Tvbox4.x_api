# -*- coding: utf-8 -*-
# 本资源来源于互联网公开渠道，仅可用于个人学习爬虫技术。
# 严禁将其用于任何商业用途，下载后请于 24 小时内删除，搜索结果均来自源站，本人不承担任何责任。

from base.spider import Spider
from Crypto.PublicKey import RSA
import re,sys,time,random,base64,hashlib,urllib3
from Crypto.Util.number import bytes_to_long,long_to_bytes
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
sys.path.append('..')

class Spider(Spider):
    def __init__(self):
        super().__init__()
        self.host = 'https://aleig4ah.yiys05.com'
        self.token = ''
        self.app_id = ''
        self.headers = {
            'User-Agent': 'Android/OkHttp',
            'Connection': 'Keep-Alive',
            'Accept-Encoding': 'gzip'
        }

    def init(self, extend=''):
        if extend.startswith('http'):
            self.host = extend
        android_id_key = 'yiys_zNiOFyj0r4ux'
        self.app_id = self.getCache(android_id_key)
        if not self.app_id:
            self.app_id = ''.join(random.choice('0123456789abcdef') for _ in range(16))
            self.setCache(android_id_key, self.app_id)
        if not self.token:
            self.refresh_token()

    def refresh_token(self):
        ts = str(int(time.time()))
        payload = {'appID': self.app_id, 'timestamp': ts}
        headers = {**self.headers, 'APP-ID': self.app_id, 'X-Auth-Flow': '1'}
        try:
            res = self.post(f'{self.host}/vod-app/index/getGenerateKey', data=payload, headers=headers, verify=False).json()
            if 'data' in res:
                self.token = self.rsa_public_decrypt(res['data'])
                return True
        except:
            pass
        return False

    def get_signed_headers(self, params):
        h = {**self.headers, 'APP-ID': self.app_id, 'Authorization': ''}
        if params:
            sorted_keys = sorted(params.keys())
            query_str = "&".join([f"{k}={params[k]}" for k in sorted_keys])
            sign_str = f"{query_str}&token={self.token}"
            h['X-HASH-Data'] = hashlib.sha256(sign_str.encode('utf-8')).hexdigest()
        return h

    def smart_request(self, url, method='GET', data=None, params=None):
        sign_payload = data if method == 'POST' else params
        headers = self.get_signed_headers(sign_payload)
        if method == 'GET':
            res = self.fetch(url, params=params, headers=headers, verify=False)
        else:
            res = self.post(url, data=data, headers=headers, verify=False)
        if res.status_code == 400 or not res.text:
            if self.refresh_token():
                headers = self.get_signed_headers(sign_payload)
                if method == 'GET':
                    res = self.fetch(url, params=params, headers=headers, verify=False)
                else:
                    res = self.post(url, data=data, headers=headers, verify=False)
        return res.json()

    def homeContent(self, filter):
        ts = str(int(time.time()))
        params = {'timestamp': ts}
        res = self.smart_request(f'{self.host}/vod-app/type/list', params=params)
        classes, filters = [], {}
        def build_filter(key, name, values_str, is_sort=False):
            val_arr = []
            if not is_sort:
                val_arr.append({'n': '全部', 'v': ''})
            if values_str:
                splits = values_str.split(',')
                for s in splits:
                    item = s.strip()
                    if item:
                        val_arr.append({'n': item, 'v': item})
            elif is_sort:
                val_arr = [
                    {'n': '新上线', 'v': 'time'},
                    {'n': '热播榜', 'v': 'hits_day'},
                    {'n': '好评榜', 'v': 'score'}
                ]
            return {
                'key': key,
                'name': name,
                'value': val_arr,
                'init': 'time' if is_sort else ''
            }
        for i in res.get('data', []):
            tid = str(i['typeId'])
            classes.append({'type_id': tid, 'type_name': i['typeName']})
            if 'type_extend_obj' in i:
                ext = i['type_extend_obj']
                type_filters = []
                if ext.get('class'):
                    type_filters.append(build_filter('class', '类型', ext['class']))
                if ext.get('area'):
                    type_filters.append(build_filter('area', '地区', ext['area']))
                if ext.get('lang'):
                    type_filters.append(build_filter('lang', '语言', ext['lang']))
                if ext.get('year'):
                    type_filters.append(build_filter('year', '年份', ext['year']))
                type_filters.append(build_filter('sort', '排序', '', True))
                if type_filters:
                    filters[tid] = type_filters

        return {'class': classes, 'filters': filters}

    def homeVideoContent(self):
        ts = str(int(time.time()))
        params = {'timestamp': ts}
        res = self.smart_request(f'{self.host}/vod-app/rank/hotHits', params=params)
        videos = []
        for i in res.get('data', []):
            if 'vodBeans' in i:
                videos.extend(self.arr2vods(i['vodBeans']))
        return {'list': videos}

    def categoryContent(self, tid, pg, filter, extend):
        payload = {
            'tid': tid,
            'page': str(pg),
            'limit': '12',
            'timestamp': str(int(time.time())),
            'classType': extend.get('class', ''),
            'area': extend.get('area', ''),
            'lang': extend.get('lang', ''),
            'year': extend.get('year', ''),
            'by': extend.get('sort', 'time')
        }
        payload = {k: v for k, v in payload.items() if v}
        res = self.smart_request(f'{self.host}/vod-app/vod/list', method='POST', data=payload)
        data = res.get('data', {})
        return {
            'list': self.arr2vods(data.get('data', [])),
            'page': int(pg),
            'pagecount': data.get('totalPageCount', 1)
        }

    def detailContent(self, ids):
        payload = {
            'tid': '',
            'timestamp': str(int(time.time())),
            'vodId': str(ids[0])
        }
        res = self.smart_request(f'{self.host}/vod-app/vod/info', method='POST', data=payload)
        data = res.get('data', {})
        show, play_urls = [], []
        if 'vodSources' in data:
            data['vodSources'].sort(key=lambda x: x.get('sort', 0))
            for i in data['vodSources']:
                urls = []
                if 'vodPlayList' in i and 'urls' in i['vodPlayList']:
                    for j in i['vodPlayList']['urls']:
                        urls.append(f"{j['name']}${i['sourceCode']}@{j['url']}")
                play_urls.append('#'.join(urls))
                show.append(i['sourceName'])
        video = {
            'vod_id': data['vodId'],
            'vod_name': data['vodName'],
            'vod_pic': data['vodPic'],
            'vod_remarks': data.get('vodRemark', ''),
            'vod_year': data.get('vodYear', ''),
            'vod_area': data.get('vodArea', ''),
            'vod_actor': data.get('vodActor', ''),
            'vod_content': data.get('vodContent', ''),
            'vod_play_from': '$$$'.join(show),
            'vod_play_url': '$$$'.join(play_urls),
            'type_name': data.get('vodClass', '')
        }
        return {'list': [video]}

    def searchContent(self, key, quick, pg='1'):
        payload = {
            'key': key,
            'limit': '20',
            'page': str(pg),
            'timestamp': str(int(time.time()))
        }
        res = self.smart_request(f'{self.host}/vod-app/vod/segSearch', method='POST', data=payload)
        data = res.get('data', {})
        return {'list': self.arr2vods(data.get('data', [])), 'page': int(pg)}

    def playerContent(self, flag, vid, vip_flags):
        jx = 0
        source_code, raw_url = vid.split('@', 1)
        payload = {
            'sourceCode': source_code,
            'timestamp': str(int(time.time())),
            'urlEncode': raw_url
        }
        try:
            res = self.smart_request(f'{self.host}/vod-app/vod/playUrl', method='POST', data=payload)
            url = res.get('data', {}).get('url', raw_url)
        except Exception:
            url = None
        if not url:
            url = raw_url
            if re.search(r'(?:www\.iqiyi|v\.qq|v\.youku|www\.mgtv|www\.bilibili)\.com', url):
                jx = 1
        return {'jx': jx, 'parse': 0, 'url': url, 'header': {'User-Agent': self.headers['User-Agent']}}

    def rsa_public_decrypt(self, ciphertext_base64):
        pub_key_str = "-----BEGIN PUBLIC KEY-----\nMIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAw4qpeOgv+MeXi57MVPqZF7SRmHR3FUelCTfrvI6vZ8kgTPpe1gMyP/8ZTvedTYjTDMqZBmn8o8Ym98yTx3zHaskPpmDR80e+rcRciPoYZcWNpwpFkrHp1l6Pjs9xHLXzf3U+N3a8QneY+jSMvgMbr00DC4XfvamfrkPMXQ+x9t3gNcP5YtuRhGFREBKP2q20gP783MCOBFwyxhZTIAsFiXrLkgZ97uaUAtqW6wtKR4HWpeaN+RLLxhBdnVjuMc9jaBl6sHMdSvTJgAajBTAd6LLA9cDmbGTxH7RGp//iZU86kFhxGl5yssZvBcx/K95ADeTmLKCsabexZVZ0Fu3dDQIDAQAB\n-----END PUBLIC KEY-----"
        key = RSA.import_key(pub_key_str)
        ciphertext = base64.b64decode(ciphertext_base64)
        c = bytes_to_long(ciphertext)
        m = pow(c, key.e, key.n)
        m_bytes = long_to_bytes(m)
        m_bytes = m_bytes.rjust(256, b'\x00')
        try:
            sep_idx = m_bytes.index(b'\x00', 2)
            return m_bytes[sep_idx + 1:].decode('utf-8')
        except:
            return m_bytes.decode('utf-8', 'ignore').strip()

    def arr2vods(self, arr):
        return [{
            'vod_id': j['id'],
            'vod_name': j['name'],
            'vod_pic': j['vodPic'],
            'vod_remarks': j.get('vodRemarks', ''),
            'vod_year': j.get('vodYear', ''),
            'vod_content': j.get('vodBlurb', '')
        } for j in arr]


# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = []

_TVBOX_ZY_ENABLED = True
_TVBOX_ZY_CDN = ["ffzy", "feifei", "yzzy", "cdnlz", "lzzy", "lzcdn", "lz-cdn", "bfzy", "rrcdnbf", "fengbao", "ffvip", "7bbffvip", "modujx", "modudm", "mujizybf", "jisuzy", "jisuzyv", "zuidazy", "wsyzym3u8", "xluuss", "bfvvs", "dytt", "phimgood", "ryiplay", "ryplay", "ruyijx", "gsuus", "guangsuzy", "maowushi", "ukuzi", "niuniuzy", "rstu6", "mzm3u8", "ppqrrs", "qqqrst", "hhuus", "bdzybf", "bfikuncdn", "wlcdn88", "dious", "ly166", "xgplay13", "taopianplay", "kuktxu", "2767.org", "892539"]
_TVBOX_ZY_API = "/api\\.php/(provide|providedown)|/inc/api_mac|provide/vod|providedown/vod"
_TVBOX_ZY_CODES = ["BD", "BF", "FF", "HH", "HN", "IK", "IQY", "JS", "JY", "KC", "LZ", "MT", "MY", "MZ", "NN", "PL", "RY", "SD", "SN", "TK", "UK", "WJ", "WL", "XL", "YZ"]
_TVBOX_ZY_KW = ["量子", "非凡", "暴风", "魔都", "极速", "最大", "蜗牛", "影库", "红牛", "新浪", "光速", "如意", "卧龙", "无界", "人尽", "牛牛", "猫屋", "电影天堂", "天堂", "4K资源", "索尼", "无尽", "魔爪", "猫眼", "快车", "百度", "ikun", "速播", "站外", "西瓜", "淘宝片", "天空", "卧龙", "拍律", "xiguam3u8", "ikm3u8", "tpm3u8", "rym3u8", "taopian"]
_TVBOX_ZY_NEG = ["官方", "自营", "自有", "正版"]

def _tvbox_is_zy_url(url, flag=''):
    import re, urllib.parse
    u = str(url or '')
    f = str(flag or '').strip()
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
