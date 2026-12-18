# -*- coding: utf-8 -*-
# by @Qist
"""
网飞猫 (ncat25.com / ncat1.app) - Netflix/韩剧在线观看
cdndefend 反爬：SHA1 工作量证明，每域名 hash 不同，动态求解
"""
import re
import time
import hashlib
import requests
from urllib.parse import quote
from base.spider import Spider


class Spider(Spider):
    def getName(self):
        return '网飞猫'

    def init(self, extend=""):
        # 多域名，按顺序尝试（CDN 可能封 IP）
        self.hosts = ['https://www.ncat25.com', 'https://www.ncat1.app']
        self.header = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36',
            'Accept-Language': 'zh-CN,zh;q=0.9',
        }
        self.timeout = 20
        self.session = requests.Session()
        self.session.headers.update(self.header)
        self._token = ''
        self._res = ''  # 封面资源域（window.RDUL 里测速选出的最快 vres.* 主机）
        self.host = self.hosts[0]
        self._ensure_host()

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    def _crack(self, host):
        """对指定域名解 cdndefend 挑战，成功返回 True"""
        try:
            r = self.session.get(host + '/', timeout=self.timeout, allow_redirects=False)
        except:
            return False
        m = re.search(r"a0_0x2a54=\['([0-9A-F]{40})'", r.text)
        if not m:
            # 没有挑战页，说明 cookie 已生效或无需挑战
            return True
        h = m.group(1)
        n1 = int(h[0], 16)
        i = 0
        while True:
            d = hashlib.sha1((h + str(i)).encode()).digest()
            if d[n1] == 0xb0 and d[n1 + 1] == 0x0b:
                break
            i += 1
            if i > 20000000:
                return False
        domain = host.split('//')[1].split('/')[0]
        self.session.cookies.set('cdndefend_js_cookie', h + str(i), domain=domain)
        r2 = self.session.get(host + '/', timeout=self.timeout)
        return 'cdndefend' not in r2.text and 'a0_0x2a54' not in r2.text

    def _ensure_host(self):
        """选择第一个可用域名并解挑战"""
        for h in self.hosts:
            self.host = h
            self.header['Referer'] = h + '/'
            self.session.headers['Referer'] = h + '/'
            if self._crack(h):
                return

    def _safe_get(self, url, headers=None):
        try:
            resp = self.session.get(url, headers=headers, timeout=self.timeout)
            resp.encoding = 'utf-8'
            if resp.status_code == 200:
                return resp
        except:
            pass
        return None

    def _get_token(self):
        """搜索所需的 t token（从首页搜索表单提取）"""
        if self._token:
            return self._token
        resp = self._safe_get(self.host + '/')
        if resp:
            m = re.search(r'name="t" value="([^"]+)"', resp.text)
            if m:
                self._token = m.group(1)
        return self._token

    def _pic(self, src):
        if not src:
            return ''
        if src.startswith('http'):
            return src
        # 封面是站内相对路径 /vod1/vod/cover/...，真实主机在 window.RDUL
        # （vres.* 资源域，站点测速选最快；直挂站内域会 403/挑战页）。
        return self._res_base() + src

    def _res_base(self):
        """选一个可用的封面资源域（window.RDUL 候选 → heartbeat 测速取最快）。"""
        if self._res:
            return self._res
        hosts = []
        try:
            r = self.session.get(
                'https://vf.esadj.com/vod_pc_static_ncat/js/rdul.js',
                timeout=8)
            m = re.search(r'RDUL\s*=\s*\[(.*?)\]', r.text, re.S)
            if m:
                hosts = re.findall(r'"(https?://[^"]+)"', m.group(1))
        except Exception:
            pass
        if not hosts:
            hosts = ['https://vres.cyscyy.com',
                     'https://vres.enbymae.com',
                     'https://vres.zyxpedu.com']
        best, best_t = '', 1e9
        for h in hosts:
            try:
                t0 = time.time()
                rr = self.session.get(h + '/vod1/heartbeat.check', timeout=5)
                if rr.status_code == 200:
                    dt = time.time() - t0
                    if dt < best_t:
                        best, best_t = h, dt
            except Exception:
                continue
        self._res = best or hosts[0]
        return self._res

    def _parse_videos(self, html):
        """解析 module-item 列表 / search-result-item 搜索项"""
        videos = []
        seen = set()
        # 频道/首页列表
        for m in re.finditer(
            r'<div class="module-item">\s*<a href="(/detail/(\d+)\.html)"[^>]*>'
            r'.*?<div class="v-item-bottom">\s*<span>\s*([^<]*?)\s*</span>.*?'
            r'<div class="v-item-title">([^<]*)</div>',
            html, re.S):
            url, vid, remarks, name = m.group(1), m.group(2), m.group(3), m.group(4)
            name = name.strip()
            if not name or vid in seen:
                continue
            seen.add(vid)
            # 封面：取真实图（跳过 logo 占位）
            pic = ''
            pm = re.search(r'data-original="([^"]+)"', m.group(0))
            while pm:
                p = pm.group(1)
                if 'logo_placeholder' not in p and 'vod_pc_static_ncat' not in p:
                    pic = p
                    break
                pm = re.search(r'data-original="([^"]+)"', m.group(0)[pm.end():])
            videos.append({
                'vod_id': vid,
                'vod_name': name,
                'vod_pic': self._pic(pic),
                'vod_remarks': remarks.strip(),
            })
        # 搜索项
        if not videos:
            for m in re.finditer(
                r'<a href="(/detail/(\d+)\.html)" class="search-result-item">'
                r'.*?<img[^>]+data-original="([^"]+)"[^>]*>',
                html, re.S):
                url, vid, pic = m.group(1), m.group(2), m.group(3)
                if vid in seen:
                    continue
                seen.add(vid)
                nm = re.search(r'<img[^>]+alt="([^"]+)"', m.group(0))
                videos.append({
                    'vod_id': vid,
                    'vod_name': nm.group(1) if nm else '',
                    'vod_pic': self._pic(pic),
                    'vod_remarks': '',
                })
        return videos

    # ------------------------------------------------------------------ #
    # 首页
    # ------------------------------------------------------------------ #
    def homeContent(self, filter):
        result = {'class': [], 'list': []}
        for tid, name in [('1', '电影'), ('2', '连续剧'), ('3', '动漫'), ('4', '综艺纪录'), ('6', '短剧')]:
            result['class'].append({'type_name': name, 'type_id': tid})
        resp = self._safe_get(self.host + '/')
        if resp:
            result['list'] = self._parse_videos(resp.text)[:30]
        return result

    def homeVideoContent(self):
        return {}

    # ------------------------------------------------------------------ #
    # 分类（每频道固定 48 条，无分页）
    # ------------------------------------------------------------------ #
    def categoryContent(self, tid, pg, filter, extend):
        pg = int(pg)
        result = {'list': [], 'page': pg, 'pagecount': 1, 'limit': 0, 'total': 0}
        resp = self._safe_get(f'{self.host}/channel/{tid}.html')
        if not resp:
            return result
        videos = self._parse_videos(resp.text)
        result['list'] = videos
        result['limit'] = len(videos)
        result['total'] = len(videos)
        return result

    # ------------------------------------------------------------------ #
    # 详情
    # ------------------------------------------------------------------ #
    def detailContent(self, ids):
        if not ids or not ids[0]:
            return {'list': []}
        vid = ids[0]
        resp = self._safe_get(f'{self.host}/detail/{vid}.html')
        if not resp:
            return {'list': []}
        html = resp.text

        # 标题（.detail-title 里的 strong，排除水印域名）
        name = ''
        dm = re.search(r'class="detail-title[^"]*"[^>]*>(.*?)</div>', html, re.S)
        if dm:
            for m in re.finditer(r'<strong[^>]*>([^<]{2,60})</strong>', dm.group(1)):
                t = m.group(1).strip()
                # 水印用数学字母（U+1D400 起）伪装域名，排除之
                if t and not any('\U0001D400' <= ch <= '\U0001D7FF' for ch in t) and not re.search(r'[a-zA-Z0-9]{2,}\.', t):
                    name = t
                    break

        # 封面
        pic = ''
        m = re.search(r'data-original="(/vod1/vod/cover/[^"]+)"', html)
        if m:
            pic = m.group(1)

        # 详情信息
        info = {}
        for m in re.finditer(r'class="detail-info-row-side">([^<]*)</div>\s*<div class="detail-info-row-main">(.*?)</div>', html, re.S):
            side = m.group(1).strip().rstrip('：:')
            main = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', m.group(2))).strip()
            if side in ('导演', '演员', '首映', '备注'):
                info[side] = main

        vod = {
            'vod_id': vid,
            'vod_name': name,
            'vod_pic': self._pic(pic),
            'vod_remarks': info.get('备注', ''),
            'vod_year': (info.get('首映') or '')[:4],
            'vod_director': info.get('导演', ''),
            'vod_actor': info.get('演员', ''),
            'vod_content': '',
        }

        # 播放列表：source-item 线路名 + episode-list 集数
        sources = re.findall(r'<span class="source-item-label">([^<]*)</span>', html)
        box = re.search(r'<div class="episode-list-box-main[^"]*"[^>]*>(.*?)</div>\s*</div>\s*</div>', html, re.S)
        play_from, play_url = [], []
        if box and sources:
            lists = re.findall(r'<div class="episode-list[^"]*"[^>]*>(.*?)</div>', box.group(1), re.S)
            for idx, src in enumerate(sources):
                if idx >= len(lists):
                    break
                eps = re.findall(r'href="(/play/[^"]+)"[^>]*class="episode-item"[^>]*>\s*<span>([^<]*)</span>', lists[idx])
                if not eps:
                    continue
                play_from.append(src)
                play_url.append('#'.join(f'{ep}$' + self.host + href for href, ep in eps))
        if not play_url:
            return {'list': []}
        vod['vod_play_from'] = '$$$'.join(play_from)
        vod['vod_play_url'] = '$$$'.join(play_url)
        return {'list': [vod]}

    # ------------------------------------------------------------------ #
    # 搜索（需首页 t token）
    # ------------------------------------------------------------------ #
    def searchContent(self, key, quick, pg="1"):
        result = {'list': []}
        token = self._get_token()
        if not token:
            return result
        try:
            url = f'{self.host}/search?k={quote(str(key))}&t={quote(token)}'
            resp = self.session.get(url, headers={'Referer': self.host + '/'}, timeout=self.timeout)
            resp.encoding = 'utf-8'
            result['list'] = self._parse_videos(resp.text)
        except:
            pass
        return result

    # ------------------------------------------------------------------ #
    # 播放（明文 m3u8 直接嵌在播放页 JS）
    # ------------------------------------------------------------------ #
    def playerContent(self, flag, id, vipFlags):
        h = {'User-Agent': self.header['User-Agent'], 'Referer': self.host + '/'}
        resp = self._safe_get(id, {'Referer': id})
        if not resp:
            return {'parse': 1, 'url': id, 'header': h, 'playUrl': ''}
        html = resp.text
        m = re.search(r'playSource\s*=\s*\{\s*src:\s*"([^"]+)"', html)
        if m and m.group(1).startswith('http'):
            return {'parse': 0, 'url': m.group(1), 'header': h, 'playUrl': ''}
        return {'parse': 1, 'url': id, 'header': h, 'playUrl': ''}

    def fetch(self, url):
        try:
            resp = self.session.get(url, timeout=self.timeout)
            resp.encoding = 'utf-8'
            return resp.text if resp.status_code == 200 else None
        except:
            return None

    def localProxy(self, param):
        return None



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["4K", "FF线路", "HN线路", "LZ线路", "SB线路", "SLL线路", "WJ线路", "XL线路", "大陆专用"]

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
