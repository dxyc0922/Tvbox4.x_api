# -*- coding: utf-8 -*-
# 本资源来源于互联网公开渠道，仅可用于个人学习爬虫技术。
# 严禁将其用于任何商业用途，下载后请于 24 小时内删除，搜索结果均来自源站，本人不承担任何责任。

from base.spider import Spider
from Crypto.Cipher import ARC4,AES
from urllib.parse import quote_plus
from Crypto.Util.Padding import unpad
import re,sys,time,uuid,json,base64,urllib3,hashlib,secrets,binascii
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
sys.path.append('..')

class Spider(Spider):
    headers = {
        'User-Agent': "Dalvik/2.1.0",
        'Connection': "Keep-Alive",
        'Accept-Encoding': "gzip"
    }
    headers2 = {**headers}
    client_mode,max_client,app_id,pg_url,yry_url,client,base_path,pg_key,yry_key,token,user,pwd,markcode,login_mode,app_name,model,cache_key = 0,2,'','','','','','','','','','','','','','',''

    def init(self, extend=''):
        try:
            ext = json.loads(extend)
        except Exception:
            ext = {}
        self.user = ext.get('username')
        self.pwd = ext.get('password')
        self.markcode = ext.get('markcode')
        self.app_name = ext.get('app_name', 'xiaomi')
        self.model = ext.get('model', 'xiaomi')
        cos_url = ext.get('CosUrl', 'http://2025-1329689796.cos.ap-guangzhou.myqcloud.com/kanke/app1.json')
        self.cache_key = hashlib.md5(cos_url.encode('utf-8')).hexdigest()
        try:
            number1 = 'No00000'
            number = self.md5(number1)
            number_key = self.md5(f'{number1}SmtEk1')
            payload = {'t': str(int(time.time())), 'key': self.rc4_encrypt(number, number_key)}
            self.app_id = '10000'
            res = self.fetch(cos_url, headers=self.headers, verify=False).json()
            notice = res['msg']['notice']
            main_host = self.decode(notice['content'])
            self.headers2['Authorization'] = self.decode(notice['type'])
            response = self.post(f'{main_host}?app={self.app_id}', data=payload, headers=self.headers2, verify=False).json()
            data = response['data']
            maink = self.rc4_decrypt(data['Maink'], number_key)
            self.pg_key = self.rc4_decrypt(data['pg'], maink)
            self.yry_key = self.rc4_decrypt(data['yry'], maink)
            key_time = self.rc4_decrypt(data['MT'], maink)
            pg_raw_url = data['pgUrl']
            yry_raw_url = data['yryUrl']
            aes_key = self.base64_encode(f"{key_time}{pg_raw_url[:14]}")
            aes_iv = self.base64_encode(f'{key_time}{yry_raw_url[:2]}').ljust(16)
            pg_url = self.aes_decrypt(self.base64_decode(pg_raw_url[32:]), aes_key, aes_iv)
            yry_url = self.aes_decrypt(self.base64_decode(yry_raw_url[16:]), aes_key, aes_iv)
            self.base_path = self.rc4_decrypt(data['HOST'])
            self.client = self.rc4_decrypt(data['newClient'])
            self.login_mode = data.get('Login',4)
            self.pg_url = pg_url
            self.yry_url = yry_url
        except Exception:
            self.pg_url = ''

    def homeContent(self, filter):
        if not self.pg_url: return None
        response = self.fetch(f'{self.pg_url}/api.php/{self.base_path}/Category?{self.sign()}', headers=self.headers2, verify=False).text
        try:
            data = self.rc4_decrypt(response)
            data2 = json.loads(data)
        except Exception:
            data2 = json.loads(response)
        classes = []
        for i in data2:
            if isinstance(i,dict) and i['type_status'] == 1:
                classes.append({'type_id': i['type_en'], 'type_name': i['type_name']})
        return {'class': classes}

    def homeVideoContent(self):
        if not self.pg_url: return None
        response = self.fetch(f'{self.pg_url}/api.php/{self.base_path}/top?{self.sign()}', headers=self.headers2, verify=False).json()
        videos = self.arr2vods(response['data'])
        return {'list': videos}

    def categoryContent(self, tid, pg, filter, extend):
        if not self.pg_url: return None
        response = self.fetch(f'{self.pg_url}/api.php/{self.base_path}/vod/?ac=list&class={tid}&page={pg}&{self.sign()}', headers=self.headers2, verify=False).text
        try:
            data = self.rc4_decrypt(response)
            data2 = json.loads(data)
        except Exception:
            data2 = json.loads(response)
        videos = self.arr2vods(data2['data'])
        return {'list': videos,'pagecount':data2['totalpage'], 'page': pg}

    def searchContent(self, key, quick, pg='1'):
        if not self.pg_url: return None
        response = self.fetch(f'{self.pg_url}/api.php/{self.base_path}/So/?ac=list&zm={key}&page={pg}&{self.sign()}', headers=self.headers2, verify=False).text
        try:
            data = self.rc4_decrypt(response)
            data2 = json.loads(data)
        except Exception:
            data2 = json.loads(response)
        videos = self.arr2vods(data2['data'])
        return {'list': videos, 'page': pg}

    def detailContent(self, ids):
        if not self.pg_url: return None
        self.client_mode = 0
        if not self.token: self.auto_logon()
        req_data = f'token={self.token}&t={int(time.time())}'
        payload = {'data': self.rc4_encrypt(req_data),'sign': self.md5(f'{req_data}&{self.pg_key}')}
        res = self.post(f'{self.yry_url}/api.php?app={self.app_id}&act=motion',data=payload, headers=self.headers2, verify=False).json()
        self.client_mode = int(res['msg']['Clientmode'])
        if self.client_mode == 0 and res['msg']['Try'] != 1: return None
        response = self.fetch(f'{self.pg_url}/api.php/{self.base_path}/vod/{ids[0]}&{self.sign()}', headers=self.headers2, verify=False).text
        try:
            data2 = json.loads(response)
        except Exception:
            data = self.rc4_decrypt(response)
            data2 = json.loads(data)
        try:
            player_ = self.rc4_decrypt(data2['player'])
            player = json.loads(player_)
        except Exception:
            player = json.loads(response['player'])
        vod_name = data2['title']
        shows, play_urls = [], []
        for show, raw_urls in data2['videolist'].items():
            name = None
            for i in player:
                if i['from'] == show and i['from'] != i['show']:
                    name = i['show']
                    break
            urls = []
            for j in raw_urls:
                title = j['title']
                series = quote_plus(f"{vod_name}-{title}")
                urls.append(f"{title}${series}@{j['url']}")
            play_urls.append('#'.join(urls))
            if name:
                shows.append(f'{name}\u2005({show})')
            else:
                shows.append(show)
        video = {
            'vod_id': ids[0],
            'vod_name': vod_name,
            'vod_pic': data2['img_url'],
            'vod_remarks': data2['trunk'],
            'vod_year': data2['pubtime'],
            'vod_area': ','.join(data2['area']),
            'vod_actor': ','.join(data2['actor']),
            'vod_director': ','.join(data2['director']),
            'vod_content': data2['intro'],
            'vod_play_from': '$$$'.join(shows),
            'vod_play_url': '$$$'.join(play_urls),
            'type_name': ','.join(data2['type'])
        }
        return {'list': [video]}

    def playerContent(self, flag, vid, vip_flags):
        jx,url = 0,''
        series, raw_url = vid.split('@',1)
        self.client_mode = 1
        base_path = f'&account={self.user}&password={self.pwd}&series={series}&edition=1.0'
        cont = 0
        for i in range(1,4):
            if cont > self.max_client:
                break
            try:
                if self.client.startswith('http'):
                    if i == 1:
                        path = f'{self.client}/?url={raw_url}'
                    else:
                        path = f'{self.client}{i}/?url={raw_url}'
                    if self.client_mode == 1:
                        payload = {'app': self.app_id,'key': self.rc4_encrypt(base_path),'':''}
                        response = self.post(path, data=payload, headers=self.headers2, verify=False).text
                    else:
                        response = self.post(f'{path}&app={self.app_id}{base_path}', headers=self.headers2, verify=False).text
                    try:
                        data = self.rc4_decrypt(response)
                        data2 = json.loads(data)
                    except Exception:
                        data2 = json.loads(response)
                    self.max_client = int(data2.get('maxClient'))
                    play_url = data2['url']
                    if play_url.startswith('http'):
                        url = play_url
                        break
                cont += 1
            except Exception:
                url = ''
                cont += 1
                continue
        if not url:
            try:
                play_url = self.rc4_decrypt(raw_url)
                if re.search(r'(?:www\.iqiyi|v\.qq|v\.youku|www\.mgtv|www\.bilibili)\.com', play_url):
                    jx, url = 1, play_url
            except Exception:
                pass
        return { 'jx': jx, 'parse': 0, 'url': url, 'header': {'User-Agent':'Windows'}}

    def auto_logon(self):
        if not self.pg_url: return
        if self.user and self.pwd and self.markcode:
            user, pwd, markcode = self.user, self.pwd, self.markcode
        else:
            account_cache_key = f'smtv_account_{self.cache_key}_V73xfmWkXa'
            try:
                account = self.getCache(account_cache_key)
                user, pwd, markcode = account['username'], account['password'], account['markcode']
            except Exception:
                user, pwd, markcode = None, None, None
            if not (user and pwd and markcode):
                if self.login_mode == 2:
                    random_account = self.android_id()
                    user, pwd, markcode = random_account, random_account, random_account
                elif self.login_mode == 3:
                    random_account = self.mac()
                    user, pwd, markcode = random_account, random_account, random_account
                else:
                    random_account = self.uuid_number()
                    user, pwd, markcode = random_account, random_account, random_account
                self.register(user, pwd, markcode)
                self.setCache(account_cache_key, {'username': user, 'password': pwd, 'markcode': markcode})
        self.login(user, pwd, markcode)

    def login(self, user,pwd,markcode):
        if not self.pg_url: return
        req_data = f'account={user}&password={pwd}&markcode={markcode}&t={int(time.time())}'
        payload = {'data': self.rc4_encrypt(req_data),'sign': self.md5(f'{req_data}&{self.pg_key}')}
        response = self.post(f'{self.yry_url}/api.php?app={self.app_id}&act=user_logon', data=payload, headers=self.headers2, verify=False).json()
        msg = response['msg']
        try:
            data = self.rc4_decrypt(msg, self.yry_key)
            data2 = json.loads(data)
        except Exception:
            data2 = json.loads(msg)
        self.token = data2['token']
        self.user = user
        self.pwd = pwd

    def register(self, user,pwd,markcode):
        if not self.pg_url: return
        user_host = self.fetch(f'{self.yry_url}/ip.json', headers=self.headers).text
        req_data = f'user={user}&password={pwd}&markcode={markcode}&t={int(time.time())}&name={self.app_name}&phone={self.model}'
        payload = {'data': self.rc4_encrypt(req_data),'sign': self.md5(f'{req_data}&{self.pg_key}')}
        self.post(f'http://{user_host}/api.php?app={self.app_id}&act=user_reg', data=payload, headers=self.headers2, verify=False)

    def arr2vods(self, arr):
        videos = []
        if isinstance(arr,list):
            for i in arr:
                videos.append({
                    'vod_id': i.get('tjurl', i.get('nextlink')),
                    'vod_name': i.get('tjinfo', i.get('title')),
                    'vod_pic': i.get('tjpicurl', i.get('pic')),
                    'vod_remarks': i.get('state'),
                    'vod_year': None
                })
        return videos

    def rc4_encrypt(self, plaintext, key=None):
        if not key: key = self.yry_key
        key_bytes = key.encode('utf-8')
        plaintext_bytes = plaintext.encode('utf-8')
        cipher = ARC4.new(key_bytes)
        ciphertext = cipher.encrypt(plaintext_bytes)
        return binascii.hexlify(ciphertext).decode('utf-8')

    def rc4_decrypt(self,ciphertext_hex, key=None):
        if not key: key = self.pg_key
        key_bytes = key.encode('utf-8')
        ciphertext_bytes = binascii.unhexlify(ciphertext_hex)
        cipher = ARC4.new(key_bytes)
        plaintext_bytes = cipher.decrypt(ciphertext_bytes)
        return plaintext_bytes.decode('utf-8')

    def aes_decrypt(self, data, key, iv):
        try:
            encrypted_data = base64.b64decode(data)
            cipher = AES.new(key.encode('utf-8'), AES.MODE_CBC, iv.encode('utf-8'))
            decrypted_padded = cipher.decrypt(encrypted_data)
            decrypted_data = unpad(decrypted_padded, AES.block_size)
            return decrypted_data.decode('utf-8')
        except Exception:
            raise ValueError

    def uuid_number(self):
        uuid_bytes = uuid.uuid4().bytes
        result = []
        for i in range(9):
            value = uuid_bytes[i] % 10
            result.append(str(value))
        return ''.join(result)

    def mac(self):
        mac_bytes = [secrets.randbits(8) for _ in range(6)]
        return ''.join(f"{byte:02X}" for byte in mac_bytes)

    def android_id(self):
        return ''.join(secrets.choice('0123456789abcdef') for _ in range(16))

    def sign(self):
        timestamp = str(int(time.time()))
        return f'key={self.rc4_encrypt(timestamp, timestamp)}&tt={timestamp}'

    def base64_encode(self, data):
        return base64.b64encode(data.encode('utf-8')).decode('utf-8')

    def base64_decode(self, data):
        return base64.b64decode(data.encode('utf-8')).decode('utf-8')

    def decode(self, data):
        return self.base64_decode(self.base64_decode(data[16:]))

    def md5(self, data):
        return hashlib.md5(data.encode('utf-8')).hexdigest()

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
