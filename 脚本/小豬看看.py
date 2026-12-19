# coding=utf-8
import sys
import os
import re
import json
import urllib.parse
from bs4 import BeautifulSoup

try:
    from base.spider import Spider
except ImportError:
    class Spider:
        def fetch(self, url, headers=None):
            import requests
            return requests.get(url, headers=headers, timeout=15)
        def getDependence(self):
            return ["bs4"]

class Spider(Spider):
    def getName(self):
        return "小豬看看"
    
    def init(self, extend=""):
        self.host = "https://xiaozhukankan.com"
    
    def getDependence(self):
        return ["bs4"]
    
    def header(self):
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": self.host,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
    
    def build_full_url(self, url):
        if not url or not isinstance(url, str):
            return ""
        url = url.strip()
        if url.startswith("http://") or url.startswith("https://"):
            return url
        if not url or url in ["null", "undefined", ""]:
            return ""
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("/"):
            return self.host + url
        return self.host + "/" + url
    
    def extract_pic(self, element):
        pic = ""
        if hasattr(element, "find"):
            img = element.find("img")
            if img:
                pic = img.get("data-src", "") or img.get("data-original", "") or img.get("src", "")
        if not pic:
            pic = element.get("data-src", "") or element.get("data-original", "")
        if not pic:
            pic = element.get("src", "")
        if not pic and hasattr(element, "get"):
            style = element.get("style", "")
            match = re.search(r"url\(['\"]?(.*?)['\"]?\)", style)
            if match:
                pic = match.group(1)
        return self.build_full_url(pic) if pic else ""
    
    def parse_video_items(self, soup):
        videos = []
        items = soup.select(".w4-item")
        for item in items:
            link = item if item.name == "a" else item.find("a")
            if not link or not link.get("href"):
                continue
            href = link.get("href", "")
            if not href or not href.startswith("/v/"):
                continue
            vod_id = href.replace("/v/", "").replace(".html", "")
            title = link.get("title", "")
            if not title:
                title_el = link.select_one(".t")
                if title_el:
                    title = title_el.text.strip()
            if not title:
                img = link.find("img")
                if img and img.get("alt"):
                    title = img.get("alt")
            pic = self.extract_pic(link)
            remark = ""
            remark_el = link.select_one(".i")
            if remark_el:
                remark = remark_el.text.strip()
            if title:
                videos.append({"vod_id": vod_id, "vod_name": title, "vod_pic": pic, "vod_remarks": remark})
        return videos
    
    def homeContent(self, filter):
        classes = [
            {"type_id": "10", "type_name": "電影"},
            {"type_id": "11", "type_name": "連續劇"},
            {"type_id": "12", "type_name": "綜藝"},
            {"type_id": "13", "type_name": "動漫"},
        ]
        filters = {
            "10": [{"key": "tid", "name": "類型", "value": [{"n": "全部電影", "v": "10"},{"n": "動作片", "v": "1001"},{"n": "喜劇片", "v": "1002"},{"n": "愛情片", "v": "1003"},{"n": "科幻片", "v": "1004"},{"n": "恐怖片", "v": "1005"},{"n": "劇情片", "v": "1006"},{"n": "戰爭片", "v": "1007"},{"n": "紀錄片", "v": "1008"},{"n": "動漫電影", "v": "1010"},{"n": "奇幻片", "v": "1011"},{"n": "動畫片", "v": "1013"},{"n": "犯罪片", "v": "1014"},{"n": "懸疑片", "v": "1016"},{"n": "邵氏電影", "v": "1019"},{"n": "歌舞片", "v": "1022"},{"n": "家庭片", "v": "1024"},{"n": "古裝片", "v": "1025"},{"n": "曆史片", "v": "1026"},{"n": "4K電影", "v": "1027"}]}],
            "11": [{"key": "tid", "name": "類型", "value": [{"n": "全部連續劇", "v": "11"},{"n": "國產劇", "v": "1101"},{"n": "香港劇", "v": "1102"},{"n": "台灣劇", "v": "1105"},{"n": "韓國劇", "v": "1103"},{"n": "歐美劇", "v": "1104"},{"n": "日本劇", "v": "1106"},{"n": "泰國劇", "v": "1108"},{"n": "港台劇", "v": "1110"},{"n": "日韓劇", "v": "1111"},{"n": "海外劇", "v": "1107"}]}],
            "12": [{"key": "tid", "name": "類型", "value": [{"n": "全部綜藝", "v": "12"},{"n": "內地綜藝", "v": "1201"},{"n": "港台綜藝", "v": "1202"},{"n": "日韓綜藝", "v": "1203"},{"n": "歐美綜藝", "v": "1204"},{"n": "國外綜藝", "v": "1205"}]}],
            "13": [{"key": "tid", "name": "類型", "value": [{"n": "全部動漫", "v": "13"},{"n": "國產動漫", "v": "1301"},{"n": "日韓動漫", "v": "1302"},{"n": "歐美動漫", "v": "1303"},{"n": "海外動漫", "v": "1305"},{"n": "裏番", "v": "1307"}]}],
        }
        try:
            rsp = self.fetch(self.host, headers=self.header())
            soup = BeautifulSoup(rsp.text, "html.parser")
            videos = self.parse_video_items(soup)
            seen = set()
            unique = []
            for v in videos:
                if v["vod_id"] not in seen:
                    seen.add(v["vod_id"])
                    unique.append(v)
            return {"class": classes, "list": unique[:20], "filters": filters}
        except Exception as e:
            print(f"homeContent error: {e}")
            return {"class": classes, "list": [], "filters": filters}
    
    def homeVideoContent(self):
        return self.homeContent(False)
    
    def categoryContent(self, tid, pg, filter, extend):
        try:
            actual_tid = tid
            if extend and isinstance(extend, dict) and "tid" in extend:
                actual_tid = extend["tid"]
            if pg == 1:
                url = f"{self.host}/t/{actual_tid}.html"
            else:
                url = f"{self.host}/t/{actual_tid}/p{pg}.html"
            rsp = self.fetch(url, headers=self.header())
            soup = BeautifulSoup(rsp.text, "html.parser")
            videos = self.parse_video_items(soup)
            max_page = 1
            page_links = soup.select(".w4-page .pager a, .w4-page .next a")
            for a in page_links:
                href = a.get("href", "")
                match = re.search(r"/p(\d+)\.html", href)
                if match:
                    p = int(match.group(1))
                    if p > max_page:
                        max_page = p
            return {"list": videos, "pagecount": max_page, "page": pg, "limit": len(videos)}
        except Exception as e:
            print(f"categoryContent error: {e}")
            return {"list": [], "pagecount": 1, "page": pg, "limit": 0}
    
    def detailContent(self, ids):
        try:
            if isinstance(ids, list):
                vid = ids[0]
            else:
                vid = ids
            url = f"{self.host}/v/{vid}.html"
            rsp = self.fetch(url, headers=self.header())
            html = rsp.text
            soup = BeautifulSoup(html, "html.parser")
            vod = {"vod_id": vid, "vod_name": "", "vod_pic": "", "vod_actor": "", "vod_director": "", "vod_content": "", "vod_area": "", "vod_year": "", "vod_remarks": "", "vod_play_from": "", "vod_play_url": ""}
            title_tag = soup.find("h1")
            if title_tag:
                vod["vod_name"] = title_tag.text.strip()
            else:
                bread = soup.select(".w4-bread li:last-child")
                if bread:
                    vod["vod_name"] = bread[0].text.strip()
            pic = soup.find("meta", property="og:image")
            if pic and pic.get("content"):
                vod["vod_pic"] = self.build_full_url(pic.get("content"))
            if not vod["vod_pic"]:
                player = soup.select_one(".w4-player img")
                if player:
                    vod["vod_pic"] = self.extract_pic(player)
            desc = soup.find("meta", property="og:description")
            if desc and desc.get("content"):
                vod["vod_content"] = desc.get("content")
            play_froms = []
            play_urls = []
            pp_match = re.search(r'var pp=(\{.*?\});', html, re.DOTALL)
            if pp_match:
                try:
                    pp_data = json.loads(pp_match.group(1))
                    la = pp_data.get("la", [])
                    for item in la:
                        if len(item) >= 5:
                            line_name = item[1]
                            base_url = item[4]
                            if base_url:
                                ep_count = 1
                                if len(item) >= 3 and isinstance(item[2], int):
                                    ep_count = item[2]
                                episodes = []
                                for i in range(1, ep_count + 1):
                                    ep_name = f"第{i:02d}集"
                                    ep_url = base_url.replace("第01集", f"第{i:02d}集")
                                    episodes.append(f"{ep_name}${ep_url}")
                                if episodes:
                                    play_froms.append(line_name)
                                    play_urls.append("#".join(episodes))
                except:
                    pass
            if not play_urls:
                awp = soup.select_one("#awp1")
                current_play_url = awp.get("data-src") if awp else ""
                ep_links = soup.select(".w4-episode-list .w a")
                if ep_links and current_play_url:
                    episodes = []
                    for a in ep_links:
                        ep_name = a.text.strip() or "播放"
                        href = a.get("href", "")
                        if href:
                            ep_url = self.build_full_url(href)
                            episodes.append(f"{ep_name}${ep_url}")
                    if episodes:
                        play_froms.append("线路1")
                        play_urls.append("#".join(episodes))
            if not play_urls:
                awp = soup.select_one("#awp1")
                if awp and awp.get("data-src"):
                    play_froms.append("线路1")
                    play_urls.append(f"播放${awp.get('data-src')}")
            vod["vod_play_from"] = "$$$".join(play_froms) if play_froms else ""
            vod["vod_play_url"] = "$$$".join(play_urls) if play_urls else ""
            return {"list": [vod]}
        except Exception as e:
            print(f"detailContent error: {e}")
            return {"list": []}
    
    def searchContent(self, key, quick, pg=1):
        try:
            import urllib.parse
            encoded_key = urllib.parse.quote(key)
            if pg == 1:
                search_url = f"{self.host}/s/{encoded_key}.html"
            else:
                search_url = f"{self.host}/s/{encoded_key}/p{pg}.html"
            rsp = self.fetch(search_url, headers=self.header())
            soup = BeautifulSoup(rsp.text, "html.parser")
            videos = self.parse_video_items(soup)
            return {"list": videos, "pagecount": 1, "page": pg, "limit": len(videos)}
        except Exception as e:
            print(f"searchContent error: {e}")
            return {"list": [], "pagecount": 1, "page": pg, "limit": 0}
    
    def playerContent(self, flag, id, vipFlags):
        try:
            if id and (".m3u8" in id or ".mp4" in id):
                return {"parse": 0, "url": id, "header": json.dumps(self.header())}
            play_url = self.build_full_url(id)
            rsp = self.fetch(play_url, headers=self.header())
            soup = BeautifulSoup(rsp.text, "html.parser")
            awp = soup.select_one("#awp1")
            if awp and awp.get("data-src"):
                return {"parse": 0, "url": awp.get("data-src"), "header": json.dumps(self.header())}
            return {"parse": 1, "url": play_url, "header": json.dumps(self.header())}
        except Exception as e:
            print(f"playerContent error: {e}")
            return {"parse": 1, "url": id, "header": json.dumps(self.header())}
    
    def isVideoFormat(self, url):
        if not url:
            return False
        video_exts = [".mp4", ".m3u8", ".flv"]
        return any(ext in url.lower() for ext in video_exts)
    
    def manualVideoCheck(self):
        pass
    
    def destroy(self):
        pass



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = []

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

# ---- TVBox 成人分类过滤（自动生成，勿改） ----
_TVBOX_CAT_BLOCK = ["動漫"]
_TVBOX_CAT_IDS = []

def _tvbox_cat_hit(value):
    text = str(value or "")
    for name in _TVBOX_CAT_BLOCK:
        if name and name in text:
            return True
    return False

def _tvbox_cat_text(item):
    if not isinstance(item, dict):
        return ""
    return " ".join(str(item.get(k) or "") for k in ("type_name", "vod_class", "class", "category"))

def _tvbox_cat_item_hit(item):
    if not isinstance(item, dict):
        return False
    if _tvbox_cat_hit(_tvbox_cat_text(item)):
        return True
    for key in ("t_id", "d_type", "type_id", "tid"):
        if str(item.get(key) or "") in _TVBOX_CAT_IDS:
            return True
    return False

def _tvbox_cat_filter_raw(result):
    if isinstance(result, dict):
        for key in ("list", "vod"):
            arr = result.get(key)
            if isinstance(arr, list):
                result[key] = [it for it in arr if not _tvbox_cat_item_hit(it)]
    return result

def _tvbox_cat_filter_payload(payload):
    if isinstance(payload, dict) and isinstance(payload.get("list"), list):
        payload["list"] = [it for it in payload["list"] if not _tvbox_cat_item_hit(it)]
    return payload

def _tvbox_install_cat_filter(cls):
    originals = {}
    for name in ("homeContent", "categoryContent", "homeVideoContent", "searchContent"):
        fn = cls.__dict__.get(name)
        if callable(fn):
            originals[name] = fn

    def blocked_ids(spider):
        ids = getattr(spider, "_tvbox_blocked_ids", None)
        if ids is not None:
            return ids
        ids = set(_TVBOX_CAT_IDS)
        fn = originals.get("homeContent")
        if fn:
            try:
                payload = fn(spider, False)
                for c in (payload or {}).get("class") or []:
                    if _tvbox_cat_item_hit(c):
                        ids.add(str((c or {}).get("type_id")))
            except Exception:
                pass
        spider._tvbox_blocked_ids = ids
        return ids

    if "homeContent" in originals:
        def home(self, *a, **kw):
            payload = _tvbox_cat_filter_payload(originals["homeContent"](self, *a, **kw))
            if isinstance(payload, dict):
                classes = payload.get("class")
                if isinstance(classes, list):
                    removed = {str((c or {}).get("type_id")) for c in classes if _tvbox_cat_item_hit(c)}
                    payload["class"] = [c for c in classes if not _tvbox_cat_item_hit(c)]
                    filters = payload.get("filters")
                    if isinstance(filters, dict):
                        for tid in removed:
                            filters.pop(tid, None)
            return payload
        setattr(cls, "homeContent", home)

    if "categoryContent" in originals:
        def category(self, tid, *a, **kw):
            if str(tid) in blocked_ids(self):
                pg = kw.get("pg") or (a[0] if a else 1)
                try:
                    pg = int(pg)
                except Exception:
                    pg = 1
                return {"list": [], "page": pg, "pagecount": 1, "limit": 0, "total": 0}
            return _tvbox_cat_filter_payload(originals["categoryContent"](self, tid, *a, **kw))
        setattr(cls, "categoryContent", category)

    for name in ("homeVideoContent", "searchContent"):
        if name in originals:
            def make(fn):
                def wrapped(self, *a, **kw):
                    return _tvbox_cat_filter_payload(fn(self, *a, **kw))
                return wrapped
            setattr(cls, name, make(originals[name]))

    # MacCMS _api / fetch 返回的原始 list 带分类字段，先过滤再归一化。
    for name in tuple(dir(cls)):
        if not (
            name.endswith("_api")
            or name in ("fetch", "get_data", "request", "api")
        ):
            continue
        fn = cls.__dict__.get(name)
        if not callable(fn):
            continue
        def make_api(fn):
            def wrapped(self, *a, **kw):
                return _tvbox_cat_filter_raw(fn(self, *a, **kw))
            return wrapped
        setattr(cls, name, make_api(fn))

_tvbox_install_cat_filter(Spider)
