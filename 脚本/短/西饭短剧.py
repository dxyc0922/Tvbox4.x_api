import requests
import json
import re
import time
import datetime
from urllib.parse import quote, unquote
from base.spider import Spider

class Spider(Spider):
    name = "西饭短剧"
    host = "https://xifan-api-cn.youlishipin.com"
    
    def __init__(self):
        super().__init__()
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Linux; Android 8.0; DUK-AL20 Build/HUAWEIDUK-AL20; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/57.0.2987.132 MQQBrowser/6.2 TBS/044353 Mobile Safari/537.36 MicroMessenger/6.7.3.1360(0x26070333) NetType/WIFI Language/zh_CN Process/tools'
        }
        self.session_params = "&session=eyJpbmZvIjp7InVpZCI6IiIsInJ0IjoiMTc0MDY1ODI5NCIsInVuIjoiT1BHXzFlZGQ5OTZhNjQ3ZTQ1MjU4Nzc1MTE2YzFkNzViN2QwIiwiZnQiOiIxNzQwNjU4Mjk0In19&feedssession=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJ1dHlwIjowLCJidWlkIjoxNjMzOTY4MTI2MTQ4NjQxNTM2LCJhdWQiOiJkcmFtYSIsInZlciI6MiwicmF0IjoxNzQwNjU4Mjk0LCJ1bm0iOiJPUEdfMWVkZDk5NmE2NDdlNDUyNTg3NzUxMTZjMWQ3NWI3ZDAiLCJpZCI6IjNiMzViZmYzYWE0OTgxNDQxNDBlZjI5N2JkMDY5NGNhIiwiZXhwIjoxNzQxMjYzMDk0LCJkYyI6Imd6cXkifQ.JS3QY6ER0P2cQSxAE_OGKSMIWNAMsYUZ3mJTnEpf-Rc"
    
    def getName(self):
        return self.name

    def init(self, extend):
        pass

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def homeContent(self, filter):
        return {
            "class": [
                {"type_id": "都市", "type_name": "都市"},
                {"type_id": "青春", "type_name": "青春"},
                {"type_id": "现代", "type_name": "现代"},
                {"type_id": "豪门", "type_name": "豪门"},
                {"type_id": "逆袭", "type_name": "逆袭"},
                {"type_id": "穿越", "type_name": "穿越"},
                {"type_id": "打脸", "type_name": "打脸"}
            ]
        }

    def homeVideoContent(self):
        videos = []
        current_timestamp = int(datetime.datetime.now().timestamp())

        try:
            url = f"{self.host}/xifan/drama/portalPage?reqType=aggregationPage&offset=0&quickEngineVersion=-1&scene=&categoryNames=&categoryVersion=&density=1.5&pageID=page_theater&version=2001001&androidVersionCode=28&requestId={current_timestamp}d4aa487d53e646c2&appId=drama&teenMode=false&userBaseMode=false&session=eyJpbmZvIjp7InVpZCI6IiIsInJ0IjoiMTc0MDY0NjA2MiIsInVuIjoiT1BHXzYzZTYyMTdhZGJhMDQ4NGI5OWNmYTdkOWMyNmU2NTIwIiwiZnQiOiIxNzQwNjQ2MDYyIn19&feedssession=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJ1dHlwIjowLCJidWlkIjoxNjMzODY1NTEzMDAzNzYyNjg4LCJhdWQiOiJkrmFtYSIsInZlciI6MiwicmF0IjoxNzQwNjQ2MDYyLCJ1bm0iOiJPUEdfNjNlNjIxN2FkYmEwNDg0Yjk5Y2ZhN2Q5YzI2ZTY1MjAiLCJpZCI6Ijg4MmM2M2U3ZDRhYTQ4N2Q1M2U2NDZjMjQxMjg0NTcxIiwiZXhwIjoxNzQxMjUwODYyLCJkYyI6ImJqaHQifQ.zWhF-1Y92_NwuTzUQ_5dNoJwJN8g6UbMfVuH2QrSjjQ"
            response = requests.get(url=url, headers=self.headers)
            if response.status_code == 200:
                response_data = response.json()
                js = response_data['result']['elements']

                for soups in js:
                    for vod in soups['contents']:
                        name = vod['duanjuVo']['title']
                        id = vod['duanjuVo']['duanjuId']
                        id1 = vod['duanjuVo']['source']
                        pic = vod['duanjuVo']['coverImageUrl']
                        total_episodes = vod['duanjuVo'].get('total', '')
                        remark = f"{total_episodes}集" if total_episodes else ""

                        video = {
                            "vod_id": id + "#" + id1,
                            "vod_name": name,
                            "vod_remarks": remark,
                            "vod_pic": pic
                        }
                        videos.append(video)

            result = {'list': videos}
            return result
        except Exception as e:
            print(f"获取首页推荐失败: {e}")
            return {'list': []}

    def categoryContent(self, cid, pg, filter, ext):
        return self.getVideosByCategory(cid, pg)

    def getVideosByCategory(self, cid, pg):
        result = {}
        videos = []
        
        page = (int(pg) - 1) * 30
        current_timestamp = int(time.time())
        
        encoded_cid = quote(cid)
       
        if cid in ['都市', '青春', '现代']:
            category_id = "68"
        else:
            category_id = "67"
            
        url = f"{self.host}/xifan/drama/portalPage?reqType=aggregationPage&offset={page}&categoryId={category_id}&quickEngineVersion=-1&scene=&categoryNames={encoded_cid}&categoryVersion=1&density=1.5&pageID=page_theater&version=2001001&androidVersionCode=28&requestId={current_timestamp}aa498144140ef297&appId=drama&teenMode=false&userBaseMode=false{self.session_params}"
        
        try:
            response = requests.get(url=url, headers=self.headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                elements = data.get('result', {}).get('elements', [])
                
                for element in elements:
                    contents = element.get('contents', [])
                    for vod in contents:
                        duanjuVo = vod.get('duanjuVo', {})
                        if duanjuVo:
                            video = {
                                "vod_id": f"{duanjuVo.get('duanjuId', '')}#{duanjuVo.get('source', '')}",
                                "vod_name": duanjuVo.get('title', ''),
                                "vod_remarks": f"{duanjuVo.get('total', '')}集",
                                "vod_pic": duanjuVo.get('coverImageUrl', '')
                            }
                            videos.append(video)
        except Exception as e:
            print(f"获取视频列表失败: {e}")
        
        result['list'] = videos
        result['page'] = pg
        result['pagecount'] = 9999
        result['limit'] = 90
        result['total'] = 999999
        return result

    def shouldUseAutoNumbering(self, episodeList, vod_name):
        if not episodeList:
            return False
            
        valid_episode_count = 0
        for ep in episodeList:
            title = ep.get('title', '')
            
            patterns = [
                r'第\s*\d+\s*集', r'第\s*\d+\s*章', r'第\s*\d+\s*话',
                r'\d+\s*集', r'\d+\s*章', r'\d+\s*话',
                r'EP\s*\d+', r'ep\s*\d+', r'Ep\s*\d+'
            ]
            
            has_episode_pattern = False
            for pattern in patterns:
                if re.search(pattern, title):
                    has_episode_pattern = True
                    break
            
            if has_episode_pattern:
                valid_episode_count += 1
        
        if valid_episode_count > len(episodeList) / 2:
            return False
            
        return True

    def detailContent(self, ids):
        did = ids[0]
        result = {}
        videos = []
        
        if '#' in did:
            duanjuId, source = did.split("#")
        else:
            duanjuId, source = did, ""
            
        url = f"{self.host}/xifan/drama/getDuanjuInfo?duanjuId={duanjuId}&source={source}&openFrom=homescreen&type=&pageID=page_inner_flow&density=1.5&version=2001001&androidVersionCode=28&requestId=1740658944980aa498144140ef297&appId=drama&teenMode=false&userBaseMode=false{self.session_params}"
        
        try:
            response = requests.get(url=url, headers=self.headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                result_data = data.get('result', {})
                
                playUrls = []
                episodeList = result_data.get('episodeList', [])
                
                vod_name = result_data.get('title', '')
                
                use_auto_numbering = self.shouldUseAutoNumbering(episodeList, vod_name)
                
                for i, ep in enumerate(episodeList):
                    original_title = ep.get('title', '')
                    play_url = ep.get('playUrl', '')
                    
                    if use_auto_numbering:
                        episode_title = f"第{i+1}集"
                    else:
                        episode_title = self.extractEpisodeInfo(original_title, vod_name)
                        
                        if not episode_title:
                            episode_title = f"第{i+1}集"
                    
                    playUrls.append(f"{episode_title}${play_url}")
                
                vod_info = {
                    "vod_id": did,
                    "vod_name": vod_name,
                    "vod_pic": result_data.get('coverImageUrl', ''),
                    "vod_content": result_data.get('qualification', result_data.get('desc', '暂无简介')),
                    "vod_remarks": f"{result_data.get('total', '')}集",
                    "vod_play_from": "西饭短剧",
                    "vod_play_url": "#".join(playUrls)
                }
                
                videos.append(vod_info)
        except Exception as e:
            print(f"获取详情失败: {e}")
        
        result['list'] = videos
        return result

    def extractEpisodeInfo(self, title, vod_name):
        if title == vod_name:
            return None
            
        patterns = [
            (r'第\s*(\d+)\s*集', '第{}集'),
            (r'第\s*(\d+)\s*章', '第{}章'),
            (r'第\s*(\d+)\s*话', '第{}话'),
            (r'(\d+)\s*集', '第{}集'),
            (r'(\d+)\s*章', '第{}章'),
            (r'(\d+)\s*话', '第{}话'),
            (r'EP\s*(\d+)', '第{}集'),
            (r'ep\s*(\d+)', '第{}集'),
            (r'Ep\s*(\d+)', '第{}集')
        ]
        
        for pattern, format_str in patterns:
            match = re.search(pattern, title)
            if match:
                number = match.group(1)
                return format_str.format(number)
        
        if vod_name and title.startswith(vod_name):
            cleaned_title = title[len(vod_name):].strip()
            
            separators = ['：', ':', '-', '—', '——', ' ']
            for sep in separators:
                if cleaned_title.startswith(sep):
                    cleaned_title = cleaned_title[len(sep):].strip()
                    break
            
            if cleaned_title:
                for pattern, format_str in patterns:
                    match = re.search(pattern, cleaned_title)
                    if match:
                        number = match.group(1)
                        return format_str.format(number)
        
        return None

    def playerContent(self, flag, id, vipFlags):
        result = {}
        result["parse"] = 0
        result["playUrl"] = ''
        result["url"] = id
        result["header"] = self.headers
        return result

    def searchContent(self, key, quick, pg="1"):
        return self.searchContentPage(key, quick, pg)

    def searchContentPage(self, key, quick, page):
        result = {}
        videos = []
        
        current_timestamp = int(time.time())
        encoded_key = quote(key)
        url = f"{self.host}/xifan/search/getSearchList?keyword={encoded_key}&pageIndex={page}&version=2001001&androidVersionCode=28&requestId={current_timestamp}ea3a14bc0317d76f&appId=drama&teenMode=false&userBaseMode=false{self.session_params}"
        
        try:
            response = requests.get(url=url, headers=self.headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                elements = data.get('result', {}).get('elements', [])
                
                for element in elements:
                    contents = element.get('contents', [])
                    for vod in contents:
                        duanjuVo = vod.get('duanjuVo', {})
                        if duanjuVo:                            
                            title = duanjuVo.get('title', '')
                            if title and ('<' in title or '>' in title):
                                title = re.sub(r'<[^>]+>', '', title)
                            
                            video = {
                                "vod_id": f"{duanjuVo.get('duanjuId', '')}#{duanjuVo.get('source', '')}",
                                "vod_name": title,
                                "vod_remarks": f"{duanjuVo.get('total', '')}集",
                                "vod_pic": duanjuVo.get('coverImageUrl', '')
                            }
                            videos.append(video)
        except Exception as e:
            print(f"搜索失败: {e}")
        
        result['list'] = videos
        result['page'] = page
        result['pagecount'] = 9999
        result['limit'] = 90
        result['total'] = 999999
        return result

    def localProxy(self, params):
        if params['type'] == "m3u8":
            return self.proxyM3u8(params)
        elif params['type'] == "media":
            return self.proxyMedia(params)
        elif params['type'] == "ts":
            return self.proxyTs(params)
        return None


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
