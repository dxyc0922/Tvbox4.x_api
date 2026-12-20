# coding=utf-8
# !/usr/bin/python



from Crypto.Util.Padding import unpad
from Crypto.Util.Padding import pad
from urllib.parse import unquote
from Crypto.Cipher import ARC4
from urllib.parse import quote
from base.spider import Spider
from Crypto.Cipher import AES
from datetime import datetime
from bs4 import BeautifulSoup
from base64 import b64decode
import urllib.request
import urllib.parse
import datetime
import binascii
import requests
import base64
import json
import time
import sys
import re
import os

sys.path.append('..')

xurl = "https://www.acfun.cn" #  首页 https://www.acfun.cn/

headerx = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 6.1; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/50.0.2661.87 Safari/537.36'
          }

class Spider(Spider):
    global xurl
    global headerx

    def getName(self):
        return "首页"

    def init(self, extend):
        pass

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def extract_middle_text(self, text, start_str, end_str, pl, start_index1: str = '', end_index2: str = ''):
        if pl == 3:
            plx = []
            while True:
                start_index = text.find(start_str)
                if start_index == -1:
                    break
                end_index = text.find(end_str, start_index + len(start_str))
                if end_index == -1:
                    break
                middle_text = text[start_index + len(start_str):end_index]
                plx.append(middle_text)
                text = text.replace(start_str + middle_text + end_str, '')
            if len(plx) > 0:
                purl = ''
                for i in range(len(plx)):
                    matches = re.findall(start_index1, plx[i])
                    output = ""
                    for match in matches:
                        match3 = re.search(r'(?:^|[^0-9])(\d+)(?:[^0-9]|$)', match[1])
                        if match3:
                            number = match3.group(1)
                        else:
                            number = 0
                        if 'http' not in match[0]:
                            output += f"#{match[1]}${number}{xurl}{match[0]}"
                        else:
                            output += f"#{match[1]}${number}{match[0]}"
                    output = output[1:]
                    purl = purl + output + "$$$"
                purl = purl[:-3]
                return purl
            else:
                return ""
        else:
            start_index = text.find(start_str)
            if start_index == -1:
                return ""
            end_index = text.find(end_str, start_index + len(start_str))
            if end_index == -1:
                return ""

        if pl == 0:
            middle_text = text[start_index + len(start_str):end_index]
            return middle_text.replace("\\", "")

        if pl == 1:
            middle_text = text[start_index + len(start_str):end_index]
            matches = re.findall(start_index1, middle_text)
            if matches:
                jg = ' '.join(matches)
                return jg

        if pl == 2:
            middle_text = text[start_index + len(start_str):end_index]
            matches = re.findall(start_index1, middle_text)
            if matches:
                new_list = [f'{item}' for item in matches]
                jg = '$$$'.join(new_list)
                return jg

    def extract_nth_middle_text(self, text, start_str, end_str, n=0):

        results = []
        start_index = 0
        while True:
            start_index = text.find(start_str, start_index)
            if start_index == -1:
                break
            start_index += len(start_str)
            end_index = text.find(end_str, start_index)
            if end_index == -1:
                break
            middle_text = text[start_index:end_index].replace("\\", "")
            results.append(middle_text)

        if n < len(results) and n >= 0:
            return results[n]
        else:
            return None

    def parse_video_info(self, res, doc):

        try:
            description = self.extract_middle_text(res, "description-container'>", '<', 0)
            if not description:
                content = "为您介绍剧情📢 无简介"
            else:
                content = '为您介绍剧情📢' + description
        except Exception:
            content = "为您介绍剧情📢 无简介"

        try:
            director = self.extract_middle_text(res, "class='viewsCount'>", '<', 0)
            if not director or director.strip() == '':
                director = "无信息"
            else:
                director += "播放"
        except Exception:
            director = "无信息"

        try:
            actor = self.extract_middle_text(res, 'likeCount">', '<', 0)
            if not actor or actor.strip() == '':
                actor = "无信息"
            else:
                actor += "点赞"
        except Exception:
            actor = "无信息"

        try:
            tag_div = doc.find('div', class_="tag")
            remarks = tag_div.text.strip() if tag_div else "未知"
        except Exception:
            remarks = "未知"

        return content, director, actor, remarks

    def homeContent(self, filter):
        result = {"class": []}

        detail = requests.get(url=xurl, headers=headerx)
        detail.encoding = "utf-8"
        res = detail.text
        res = self.extract_middle_text(res, '番剧列表', '文章', 0)
        pattern = r'href="(.*?)">(.*?)</a>'
        matches = re.findall(pattern, res)

        skip_keywords = {r'\b动画\b', r'\b娱乐\b', r'\b生活\b', r'\b音乐\b', r'\b舞蹈·偶像\b', r'\b游戏\b', r'\b科技\b', r'\b影视\b', r'\体育\b', r'\鱼塘\b'}

        for href, title in matches:

            type_name = title
            if any(re.search(keyword, type_name) for keyword in skip_keywords):
                continue

            type_id = xurl + href

            result["class"].append({"type_id": type_id, "type_name":type_name})

        result["class"].insert(0, {"type_id": f"{xurl}/bangumilist", "type_name": "番剧"})

        return result

    def homeVideoContent(self):
        pass

    def categoryContent(self, cid, pg, filter, ext):
        result = {}
        videos = []

        if pg:
            page = int(pg)
        else:
            page = 1

        if 'bangumilist' not in cid:
            url = f'{cid}?page={str(page)}'
            detail = requests.get(url=url, headers=headerx)
            detail.encoding = "utf-8"
            res = detail.text
            doc = BeautifulSoup(res, "lxml")

            soups = doc.find_all('div', class_="list-wrapper")

            for soup in soups:
                vods = soup.find_all('div', class_="list-content-item")

                for vod in vods:
                    names = vod.find('h1', class_="list-content-title")
                    name = names.find('a')['title']

                    id = names.find('a')['href']
                    if 'http' not in id:
                        id = xurl + id

                    pic = vod.find('img')['src']

                    try:
                        remarks = vod.find('div', class_="danmaku-mask")
                        remark = "时长 " + remarks.text.strip() if remarks else "未知"
                    except Exception:
                        remark = "未知"

                    video = {
                        "vod_id": id,
                        "vod_name": name,
                        "vod_pic": pic,
                        "vod_remarks":remark
                            }
                    videos.append(video)

        else:
            url = f'{cid}?pageNum={str(page)}'
            detail = requests.get(url=url, headers=headerx)
            detail.encoding = "utf-8"
            res = detail.text
            doc = BeautifulSoup(res, "lxml")

            soups = doc.find_all('ul', class_="ac-mod-ul")

            for soup in soups:
                vods = soup.find_all('li')

                for vod in vods:
                    names = vod.find('div', class_="ac-mod-title")
                    name = names['title']

                    ids = vod.find('a', class_="ac-mod-link")
                    id = ids['href']

                    pic = vod.find('img')['src']

                    try:
                        remark = self.extract_middle_text(str(vod), '<em>', '<', 0)
                        if not remark:
                            remark = "未知"
                    except Exception:
                        remark = "未知"

                    video = {
                        "vod_id": id,
                        "vod_name": name,
                        "vod_pic": pic,
                        "vod_remarks": remark
                            }
                    videos.append(video)

        result = {'list': videos}
        result['page'] = pg
        result['pagecount'] = 9999
        result['limit'] = 90
        result['total'] = 999999
        return result

    def detailContent(self, ids):
        did = ids[0]
        result = {}
        videos = []
        xianlu = ''
        bofang = ''

        if 'bangumi' not in did:
            res = requests.get(url=did, headers=headerx)
            res.encoding = "utf-8"
            res = res.text
            doc = BeautifulSoup(res, "lxml")

            content, director, actor, remarks = self.parse_video_info(res, doc)

            soups = doc.find('ul', class_="scroll-div")
            if soups:
                soup = soups.find_all('li')

                for sou in soup:

                    id = sou['data-href']
                    if 'http' not in id:
                        id = xurl + id

                    name = sou['title']

                    bofang = bofang + name + '$' + id + '#'

                bofang = bofang[:-1]

                xianlu = 'Acfun专线'

            else:
                id = self.extract_middle_text(res, '"shareUrl":"', '"', 0)

                name = self.extract_middle_text(res, 'class="title"><span>', '<', 0)
                name = name.replace('#', '')
                
                bofang = name + '$' + id

                xianlu = 'Acfun专线'

            videos.append({
                "vod_id": did,
                "vod_director": director,
                "vod_actor": actor,
                "vod_remarks": remarks,
                "vod_content": content,
                "vod_play_from": xianlu,
                "vod_play_url": bofang
                         })
        else:
            res = requests.get(url=did, headers=headerx)
            res.encoding = "utf-8"
            res = res.text
            doc = BeautifulSoup(res, "lxml")

            content, director, actor, remarks = self.parse_video_info(res, doc)

            res = self.extract_middle_text(res, '"items":', "};", 0)
            data = json.loads(res)

            for sou in data:
                bangumiId = sou['bangumiId']

                itemId = sou['itemId']

                id = str(bangumiId) + '@' + str(itemId)

                name = sou.get('title', sou.get('episodeName', '未知'))

                bofang = bofang + name + '$' + id + '#'

            bofang = bofang[:-1]

            xianlu = 'Acfun专线'

            videos.append({
                "vod_id": did,
                "vod_director": director,
                "vod_actor": actor,
                "vod_remarks": remarks,
                "vod_content": content,
                "vod_play_from": xianlu,
                "vod_play_url": bofang
                          })

        result['list'] = videos
        return result

    def playerContent(self, flag, id, vipFlags):

        if '@' not in id:
            detail = requests.get(url=id, headers=headerx)
            detail.encoding = "utf-8"
            res = detail.text.replace("\\", "")
            url = self.extract_middle_text(res, '[{"id":1,"url":"', '"', 0)

        else:
            fenge = id.split("@")
            url = f'{xurl}/bangumi/aa{fenge[0]}_36188_{fenge[1]}'
            detail = requests.get(url=url, headers=headerx)
            detail.encoding = "utf-8"
            res = detail.text.replace("\\", "")
            url = self.extract_middle_text(res, '[{"id":1,"url":"', '"', 0)

        result = {}
        result["parse"] = 0
        result["playUrl"] = ''
        result["url"] = url
        result["header"] = headerx
        return result

    def searchContentPage(self, key, quick, pg):
        result = {}
        videos = []

        if pg:
            page = int(pg)
        else:
            page = 1

        url = f'{xurl}/search?keyword={key}&pCursor={str(page)}'
        detail = requests.get(url=url, headers=headerx)
        detail.encoding = "utf-8"
        res = detail.text
        res = self.extract_nth_middle_text(res, 'bigPipe.onPageletArrive(', '</script>', n=5)
        doc = BeautifulSoup(res, "lxml")

        soups = doc.find_all('div', class_="search-bangumi")
        if soups:
            soup = doc.find_all('div', class_="bangumi__cover")

            for vod in soup:

                name = vod.find('img')['alt']

                id1 = self.extract_middle_text(str(vod), 'content_id":', ',', 0)
                id = f"{xurl}/bangumi/aa{id1}"

                pic = vod.find('img')['src']

                try:
                    remarks = vod.find('span', class_="episode-info")
                    remark = remarks.text.strip() if remarks else "未知"
                except Exception:
                    remark = "未知"

                video = {
                    "vod_id": id,
                    "vod_name": name,
                    "vod_pic": pic,
                    "vod_remarks": remark
                        }
                videos.append(video)

        else:
            soups = doc.find_all('div', class_="search-video")

            for vod in soups:

                names = vod.find('div', class_="video__main__title")
                name = names.text.strip()

                id = names.find('a')['href']
                if 'http' not in id:
                    id = xurl + id

                pic = vod.find('img')['src']

                try:
                    remarks = vod.find('span', class_="video__duration")
                    remark = "时长 " + remarks.text.strip() if remarks else "未知"
                except Exception:
                    remark = "未知"

                video = {
                    "vod_id": id,
                    "vod_name": name,
                    "vod_pic": pic,
                    "vod_remarks": remark
                        }
                videos.append(video)

        result['list'] = videos
        result['page'] = pg
        result['pagecount'] = 9999
        result['limit'] = 90
        result['total'] = 999999
        return result

    def searchContent(self, key, quick, pg="1"):
        return self.searchContentPage(key, quick, '1')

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
