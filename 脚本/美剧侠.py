# -*- coding: utf-8 -*-
# 本资源来源于互联网公开渠道，仅可用于个人学习爬虫技术。
# 严禁将其用于任何商业用途，下载后请于 24 小时内删除，搜索结果均来自源站，本人不承担任何责任。

from Crypto.Cipher import AES
from base.spider import Spider
from Crypto.Util.Padding import unpad
import re,sys,time,json,urllib3,hashlib,binascii
from concurrent.futures import ThreadPoolExecutor, as_completed
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
sys.path.append('..')

class Spider(Spider):
    headers,host,versionCode = {
        'User-Agent': "okhttp/3.14.9",
        'Connection': "Keep-Alive",
        'Accept-Encoding': "gzip"
    }, 'http://122.114.11.127:8808','1030'

    def homeContent(self, filter):
        if not self.host: return None
        payload = self.payload('App.Vod.Main_type')
        try:
            response = self.post(self.host, data=payload, headers=self.headers, verify=False).json()
            classes = []
            for i in response.get('data', []):
                if isinstance(i, dict):
                    classes.append({'type_id': i['list_id'], 'type_name': i['list_name']})
        except Exception:
            classes = []
        filters = {}
        def fetch_filter(tid):
            try:
                f_payload = self.payload({
                    'service': "App.Vod.Videos",
                    'list_id': tid,
                    'type': "全部",
                    'year': "全部",
                    'area': "全部",
                    'language': "全部",
                    'order': "time",
                    'page': "1",
                    'perpage': "24",
                })
                res = self.post(self.host, data=f_payload, headers=self.headers, verify=False).json()
                decrypted_data = self.decrypt(res['data'])
                data_items = json.loads(decrypted_data)
                type_filters = []
                if isinstance(data_items, list):
                    for item in data_items:
                        if isinstance(item, dict) and item.get('type') == 'filter':
                            name = ''
                            tf = item.get('type_filter')
                            if tf == 'type_expansion':
                                key, name = 'type', '类型'
                            elif tf == 'class':
                                key, name = 'type', '类型'
                            elif tf == 'area':
                                key, name = 'area', '地区'
                            elif tf == 'year':
                                key, name = 'year', '年份'
                            elif tf == 'language':
                                key, name = 'language', '语言'
                            elif tf == 'letter':
                                key, name = 'letter', '字母'
                            elif tf == 'order':
                                key, name = 'order', '排序'
                            elif tf == 'type':
                                key = ''
                            else:
                                key, name = tf, tf
                            if key and item.get('filters'):
                                values = []
                                for opt in item['filters']:
                                    v = opt.get('order') if key == 'order' and 'order' in opt else opt.get('title')
                                    n = opt.get('title')
                                    values.append({'n': n, 'v': v})
                                init_value = values[0]['v'] if values else ''
                                type_filters.append({'key': key, 'name': name, 'value': values, 'init': init_value})
                return str(tid), type_filters
            except Exception:
                return str(tid), []
        if classes:
            with ThreadPoolExecutor(max_workers=5) as executor:
                futures = {executor.submit(fetch_filter, cls['type_id']): cls for cls in classes}
                for future in as_completed(futures):
                    try:
                        tid_str, t_filters = future.result()
                        if t_filters:
                            filters[tid_str] = t_filters
                    except Exception:
                        pass
        return {'class': classes, 'filters': filters}

    def homeVideoContent(self):
        payload = self.payload('App.Vod.HomeVideos')
        response = self.post(self.host, data=payload, headers=self.headers, verify=False).json()
        data = self.decrypt(response['data'])
        videos = self.videos(data)
        return {'list': videos}

    def categoryContent(self, tid, pg, filter, extend):
        params = {
            'service': 'App.Vod.Videos',
            'list_id': tid,
            'type': '全部',
            'year': '全部',
            'area': '全部',
            'language': '全部',
            'order': 'time',
            'page': str(pg),
            'perpage': '24',
        }
        if extend:
            params.update(extend)
        payload = self.payload(params)
        response = self.post(self.host, data=payload, headers=self.headers, verify=False).json()
        data = self.decrypt(response['data'])
        videos = self.videos(data)
        return {'list': videos, 'page': pg}

    def searchContent(self, key, quick, pg='1'):
        payload = self.payload({
            'service': "App.Vod.Search",
            'search': key,
            'page': pg,
            'perpage': "24"
        })
        response = self.post(self.host, data=payload, headers=self.headers, verify=False).json()
        data = self.decrypt(response['data'])
        videos = self.videos(data)
        return {'list': videos, 'page': pg}

    def detailContent(self, ids):
        payload = self.payload({
            'service': "App.Vod.Video",
            'id': ids[0]
        })
        response = self.post(self.host, data=payload, headers=self.headers, verify=False).json()
        player_vod = {}
        for i in response['data']:
            if isinstance(i, dict) and i['type'] == 'player':
                player_vod = i['player_vod']
        if not player_vod: return None
        play_from, play_urls = [], []
        for j in player_vod['vod_play']:
            play_from.append(j['title'])
            play_url = []
            for k in j.get('players', []):
                play_url.append(f"{k['title']}${k['url']}")
            play_url.reverse()
            play_urls.append('#'.join(play_url))
        video = {
            'vod_id': player_vod['vod_id'],
            'vod_name': player_vod['vod_name'],
            'vod_pic': player_vod['vod_pic'],
            'vod_remarks': player_vod['vod_title'],
            'vod_actor': player_vod['vod_actor'],
            'vod_content': player_vod['vod_content'],
            'vod_play_from': '$$$'.join(play_from),
            'vod_play_url': '$$$'.join(play_urls)
        }
        return {'list': [video]}

    def playerContent(self, flag, id, vipflags):
        jx, parse, noparse, ua, url = 0, 0, 0, 'com.jubaotaige.jubaotaigeapp/2.3.2 (Linux;Android 12) ExoPlayerLib/2.14.2', ''
        if 'nkvod.com' in id:
            noparse = 1
        elif 'url=' in id:
            try:
                response = self.fetch(id, headers=self.headers, verify=False).json()
                url = response.get('url', '')
                if not url.startswith('http'):
                    noparse = 1
            except Exception as e:
                print(f"请求异常: {e}")
                noparse = 1
        else:
            url = id
        if noparse == 1:
            ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36'
            if 'url=' in id:
                url = id.split('url=', 1)[1]
            else:
                url = id
            if re.match(r'https?:\/\/.*\.(iqiyi|youku|v.qq|mgtv)\.com', url):
                jx = 1
            elif 'nkvod.com' in url:
                parse = 1
        return {'jx': jx, 'parse': parse, 'url': url, 'header': {'User-Agent': ua}}

    def payload(self, data):
        timestamp = int(time.time() * 1000)
        md5 = self.md5(str(8 * timestamp - 12))
        if isinstance(data, dict):
            sign_data = self.md5(f"Api_FeiFeiCms{data['service']}{self.versionCode}{timestamp}{md5}")
            data.update({
                'versionCode': self.versionCode,
                'time': timestamp,
                'md5': md5,
                'sign': sign_data
            })
            payload = data
        else:
            sign_data = self.md5(f'Api_FeiFeiCms{data}{self.versionCode}{timestamp}{md5}')
            payload = {
                'service': data,
                'versionCode': self.versionCode,
                'time': timestamp,
                'md5': md5,
                'sign': sign_data
            }
        return payload

    def videos(self,data):
        try:
            data = json.loads(data)
            videos = []
            for i in data:
                if isinstance(i, dict):
                    for j in i.get('videos', []):
                        videos.append({
                            'vod_id': j['vod_id'],
                            'vod_name': j['vod_name'],
                            'vod_pic': j['vod_pic'],
                            'vod_remarks': j['vod_title']
                        })
        except Exception:
            videos = []
        return videos

    def decrypt(self,data, key='', iv=''):
        try:
            if not(key and iv):
                key, iv = '58ae78ab03bfeefb', '68e3d872b480c14f'
            encrypted_data = binascii.unhexlify(data)
            cipher = AES.new(key.encode('utf-8'), AES.MODE_CBC, iv.encode('utf-8'))
            decrypted_data = unpad(cipher.decrypt(encrypted_data), AES.block_size)
            return decrypted_data.decode('utf-8')
        except Exception:
            return None

    def md5(self, data):
        md5_hash = hashlib.md5()
        md5_hash.update(data.encode('utf-8'))
        return md5_hash.hexdigest()

    def init(self, extend=''):
        pass

    def getName(self):
        pass

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    def localProxy(self, param):
        pass


# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["超清y"]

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
