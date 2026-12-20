from base.spider import Spider
import requests
import json
import re
import sys
import base64
from urllib.parse import quote

class Spider(Spider):
    def getName(self):
        return "小心儿悠悠"

    def init(self, extend=""):
        pass

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def homeContent(self, filter):
        result = {}
        cateId = [
            {"type_name": "华语男", "type_id": "1"},
            {"type_name": "华语女", "type_id": "2"},
            {"type_name": "华语组合", "type_id": "3"},
            {"type_name": "日韩男", "type_id": "4"},
            {"type_name": "日韩女", "type_id": "5"},
            {"type_name": "日韩组合", "type_id": "6"},
            {"type_name": "欧美男", "type_id": "7"},
            {"type_name": "欧美女", "type_id": "8"},
            {"type_name": "欧美组合", "type_id": "9"},
            {"type_name": "其他", "type_id": "0"}
        ]
        result['class'] = cateId
        return result

    def homeVideoContent(self):
        result = self.categoryContent("1", 1, False, {})
        return result

    def categoryContent(self, tid, pg, filter, extend):
        result = {}
        url = f"http://wapi.kuwo.cn/api/www/artist/artistInfo?category={tid}&prefix=&pn={pg}&rn=30"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': 'http://www.kuwo.cn/'
        }
        
        try:
            r = requests.get(url, headers=headers, timeout=10)
            data = r.json()
            videos = []
            if data.get('data') and data['data'].get('artistList'):
                for item in data['data']['artistList']:
                    video = {
                        "vod_id": str(item.get('id', '')),
                        "vod_name": item.get('name', ''),
                        "vod_pic": item.get('pic300') or item.get('pic') or item.get('pic120', ''),
                        "vod_remarks": f""
                    }
                    videos.append(video)
            
            result['list'] = videos
            result['page'] = pg
            result['pagecount'] = 9999
            result['limit'] = 90
            result['total'] = 999999
            
        except Exception as e:
            result['list'] = []
        
        return result

    def detailContent(self, ids):
        rid = ids[0]
        result = {}
        
        info_url = f"http://wapi.kuwo.cn/api/www/artist/artist?artistid={rid}"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': 'http://www.kuwo.cn/'
        }
        
        try:
            r = requests.get(info_url, headers=headers, timeout=10)
            info_data = r.json().get('data', {})
            
            artist_name = info_data.get('name', '')
            
            all_songs = self._get_artist_songs(rid)
            
            artist_info = info_data.get('info', '')
            artist_info = re.sub(r'<[^>]+>', '', artist_info)
            artist_info = artist_info.replace('&nbsp;', ' ')
            artist_info = artist_info.replace('\r\n', '\n').replace('\r', '\n')
            artist_info = artist_info.strip()
            
            max_songs = 300
            if len(all_songs) > max_songs:
                all_songs = all_songs[:max_songs]
            
            play_arr = []
            for i, song in enumerate(all_songs):
                name = re.sub(r'[$#]', '', song.get('name', '')).strip()
                song_id = song.get('rid', '')
                album = song.get('album', '')
                
                if album:
                    play_arr.append(f"{name} - {album}${song_id}")
                else:
                    play_arr.append(f"{name}${song_id}")
            
            vod = {
                "vod_id": rid,
                "vod_name": artist_name,
                "vod_pic": info_data.get('pic300') or info_data.get('pic', ''),
                "vod_content": artist_info if artist_info else "暂无歌手简介",
                "vod_remarks": f"歌曲 :   {len(all_songs)}首",
                "vod_actor": artist_name,
                "vod_play_from": "酷我音乐",
                "vod_play_url": "#".join(play_arr)
            }
            
            result['list'] = [vod]
            
        except Exception as e:
            vod = {
                "vod_id": rid,
                "vod_name": "加载失败",
                "vod_content": f"加载歌手信息失败: {str(e)}",
                "vod_remarks": "加载失败",
                "vod_actor": "未知",
                "vod_play_from": "酷我音乐",
                "vod_play_url": ""
            }
            result['list'] = [vod]
        
        return result

    def _get_artist_songs(self, rid):
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': 'http://www.kuwo.cn/'
        }
        
        songs = []
        max_pages = 10
        
        for page in range(1, max_pages + 1):
            try:
                url = f"http://wapi.kuwo.cn/api/www/artist/artistMusic?artistid={rid}&pn={page}&rn=30"
                response = requests.get(url, headers=headers, timeout=10)
                data = response.json()
                
                if data.get('code') == 200:
                    music_data = data.get('data', {})
                    song_list = music_data.get('list', [])
                    
                    if not song_list:
                        break
                    
                    for song in song_list:
                        song_name = song.get('name', '').strip()
                        if song_name:
                            songs.append({
                                'name': song_name,
                                'rid': song.get('rid', ''),
                                'album': song.get('album', ''),
                                'duration': song.get('duration', '')
                            })
                    
                    if len(songs) >= 300:
                        songs = songs[:300]
                        break
                        
            except Exception:
                continue
        
        return songs

    def playerContent(self, flag, id, vipFlags):
        result = {}
        rid = id
        
        qualities = []
        
        quality_list = [
            ("无损FLAC", 2000, "flac"),
            ("高品质320K", 320, "mp3"),
            ("标准128K", 128, "mp3")
        ]
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Linux; Android 10)',
            'Referer': 'https://www.kuwo.cn/'
        }
        
        for quality_name, bitrate, format_type in quality_list:
            try:
                api_url = f"https://nmobi.kuwo.cn/mobi.s?f=web&user=0&source=kwplayer_ar_4.4.2.7_B_nuoweida_vh.apk&type=convert_url_with_sign&rid={rid}&bitrate={bitrate}&format={format_type}"
                r = requests.get(api_url, headers=headers, timeout=5)
                data = r.json()
                if data.get('code') == 200 and data.get('data') and data['data'].get('url'):
                    qualities.append((quality_name, data['data']['url']))
            except Exception:
                continue
        
        if not qualities:
            result["parse"] = 0
            result["playUrl"] = ""
            result["url"] = ""
            result["header"] = {}
            return result
        
        urls = []
        for quality_name, quality_url in qualities:
            urls.append(quality_name)
            urls.append(quality_url)
        
        lrc = ""
        pic = ""
        
        try:
            lrc_api = f"https://kuwo.cn/openapi/v1/www/lyric/getlyric?musicId={rid}"
            lr = requests.get(lrc_api, timeout=5)
            lj = lr.json()
            if lj.get('data') and lj['data'].get('lrclist'):
                lrc = "\n".join([f"[{self._format_time(float(item.get('time', 0)))}]{item.get('lineLyric', '')}" 
                               for item in lj['data']['lrclist']])
        except Exception:
            pass
        
        try:
            pic_url = f"http://artistpicserver.kuwo.cn/pic.web?type=rid_pic&pictype=url&size=500&rid={rid}"
            pr = requests.get(pic_url, timeout=5)
            if pr.text.startswith('http'):
                pic = pr.text.strip()
            else:
                pic = pic_url
        except Exception:
            pic = f"http://artistpicserver.kuwo.cn/pic.web?type=rid_pic&pictype=url&size=500&rid={rid}"
        
        if lrc:
            try:
                ssa_lrc = self._create_ssa_subtitle(lrc)
                ssa_base64 = base64.b64encode(ssa_lrc.encode('utf-8')).decode('utf-8')
                ssa_url = f"data:text/x-ssa;base64,{ssa_base64}"
                
                result["subs"] = [{
                    "name": "5行歌词",
                    "url": ssa_url,
                    "format": "text/x-ssa",
                    "selected": True
                }]
            except Exception:
                pass
        
        result["parse"] = 0
        result["playUrl"] = ""
        result["url"] = urls
        result["header"] = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://www.kuwo.cn/"
        }
        
        return result

    def _format_time(self, seconds):
        m = int(seconds // 60)
        s = seconds % 60
        return f"{m:02d}:{s:05.2f}"

    def _create_ssa_subtitle(self, lrc_text):
        lines = []
        pattern = r'\[(\d{2}):(\d{2})\.(\d{2})\](.*)'
        
        for line in lrc_text.split('\n'):
            match = re.match(pattern, line)
            if match:
                minutes = int(match.group(1))
                seconds = int(match.group(2))
                hundredths = int(match.group(3))
                text = match.group(4).strip()
                
                total_seconds = minutes * 60 + seconds + hundredths / 100.0
                if text:
                    lines.append({
                        'start': total_seconds,
                        'text': text
                    })
        
        if not lines:
            return ""
        
        ssa_header = """[Script Info]
ScriptType: v4.00+
Collisions: Normal
PlayResX: 1280
PlayResY: 720
Timer: 100.0000
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: WAITING_TOP2,Roboto,55,&H0000FFFF,&H00808080,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,1,1,2,0,0,180,1
Style: WAITING_TOP1,Roboto,55,&H0000FFFF,&H00808080,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,1,1,2,0,0,260,1
Style: PLAYING_CENTER,Roboto,60,&H0000FF00,&H00808080,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,2,2,0,0,340,1
Style: PLAYED_BOTTOM1,Roboto,55,&H0000FFFF,&H00808080,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,1,1,2,0,0,420,1
Style: PLAYED_BOTTOM2,Roboto,55,&H0000FFFF,&H00808080,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,1,1,2,0,0,500,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        
        def format_ssa_time(seconds):
            h = int(seconds // 3600)
            m = int((seconds % 3600) // 60)
            s = int(seconds % 60)
            cs = int((seconds * 100) % 100)
            return f"{h}:{m:02d}:{s:02d}.{cs:02d}"
        
        events = []
        
        for i in range(len(lines)):
            current = lines[i]
            current_end = lines[i+1]['start'] if i+1 < len(lines) else current['start'] + 5.0
            
            wait2 = lines[i+2] if i+2 < len(lines) else None
            wait1 = lines[i+1] if i+1 < len(lines) else None
            played1 = lines[i-1] if i-1 >= 0 else None
            played2 = lines[i-2] if i-2 >= 0 else None
            
            start_str = format_ssa_time(current['start'])
            end_str = format_ssa_time(current_end)
            
            if wait2:
                events.append(f"Dialogue: 1,{start_str},{end_str},WAITING_TOP2,,0,0,0,,{wait2['text']}")
            
            if wait1:
                events.append(f"Dialogue: 2,{start_str},{end_str},WAITING_TOP1,,0,0,0,,{wait1['text']}")
            
            events.append(f"Dialogue: 3,{start_str},{end_str},PLAYING_CENTER,,0,0,0,,{current['text']}")
            
            if played1:
                events.append(f"Dialogue: 4,{start_str},{end_str},PLAYED_BOTTOM1,,0,0,0,,{played1['text']}")
            
            if played2:
                events.append(f"Dialogue: 5,{start_str},{end_str},PLAYED_BOTTOM2,,0,0,0,,{played2['text']}")
        
        return ssa_header + "\n".join(events)

    def searchContent(self, key, quick, pg=1):
        result = {}
        wd = quote(key)
        page_num = (int(pg) - 1) * 30
        url = f"https://search.kuwo.cn/r.s?client=kt&pn={page_num}&rn=30&all={wd}&vipver=1&ft=artist&encoding=utf8&rformat=json&mobi=1"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': 'http://www.kuwo.cn/'
        }
        
        try:
            r = requests.get(url, headers=headers, timeout=10)
            data = r.json()
            videos = []
            if data.get('abslist'):
                base_path = data.get('BASEPICPATH', 'http://img1.kuwo.cn/star/starheads/')
                for item in data['abslist']:
                    aid = item.get('ARTISTID') or item.get('DC_TARGETID', '')
                    pic = item.get('hts_PICPATH') or (base_path + item['PICPATH'] if item.get('PICPATH') else '')
                    video = {
                        "vod_id": str(aid),
                        "vod_name": item.get('ARTIST', ''),
                        "vod_pic": pic,
                        "vod_remarks": f"歌曲 :  {item.get('SONGNUM', 0)}首"
                    }
                    videos.append(video)
            
            result['list'] = videos
            result['page'] = pg
            result['pagecount'] = 9999
            result['limit'] = 30
            result['total'] = 999999
            
        except Exception as e:
            result['list'] = []
        
        return result

    def searchContentPage(self, key, quick, pg):
        return self.searchContent(key, quick, pg)

    def localProxy(self, param):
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
