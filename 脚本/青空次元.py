# -*- coding: utf-8 -*-
"""青空次元 Sorani Spider
站点: https://www.sorani.net/
播放接口需要 Origin/Referer，播放地址为短时效 HLS。
"""
import re
import json
import html as _html
try:
    import requests
except Exception:
    requests = None
try:
    from urllib.parse import urljoin, quote
    from urllib.request import Request, urlopen
except Exception:
    urljoin = lambda b, u: u
    quote = lambda x: x
    Request = urlopen = None


class _URLSession(object):
    def __init__(self):
        self.headers = {}
    def get(self, url, headers=None, timeout=15, **kwargs):
        hs = dict(self.headers)
        if headers: hs.update(headers)
        r = urlopen(Request(url, headers=hs), timeout=timeout)
        class R:
            status_code = getattr(r, 'status', 200)
            text = r.read().decode('utf-8', 'ignore')
            content = text.encode('utf-8')
            def json(self): return json.loads(self.text)
        return R()


class Spider:
    HOST = 'https://www.sorani.net'
    API = 'https://api.sorani.cc/sorani-cms'
    UA = 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/125 Mobile Safari/537.36'

    def __init__(self):
        self.s = None
        self.session = None
        self.sess = None
        self._init_session()

    def _init_session(self):
        if requests:
            self.s = requests.Session()
            self.s.headers.update({'User-Agent': self.UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        else:
            self.s = _URLSession()
            self.s.headers.update({'User-Agent': self.UA})
        self.session = self.s
        self.sess = self.s

    def getDependence(self):
        return []

    def init(self, extend=''):
        if self.s is None:
            self._init_session()
        return None

    def destroy(self):
        try:
            self.s.close()
        except Exception:
            pass

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        return '.m3u8' in str(url).lower() or '.mp4' in str(url).lower()

    def action(self, action):
        return {}

    def _get(self, url, api=False):
        headers = {'User-Agent': self.UA, 'Accept': 'text/html,application/xhtml+xml,application/json'}
        if api:
            headers.update({'Origin': self.HOST, 'Referer': self.HOST + '/', 'Accept': 'application/json'})
        try:
            r = self.s.get(url, headers=headers, timeout=18)
            # requests 可能误判 SSR 页面编码；站点实际统一 UTF-8
            try:
                if hasattr(r, 'content') and r.content:
                    r.encoding = 'utf-8'
            except Exception:
                pass
            return r
        except Exception:
            return None

    def _page(self, url):
        r = self._get(url)
        if not r:
            return ''
        try:
            if hasattr(r, 'content') and r.content:
                return r.content.decode('utf-8', 'ignore')
        except Exception:
            pass
        return getattr(r, 'text', '') or ''

    def _js_unquote(self, value):
        try:
            return json.loads('"' + value + '"')
        except Exception:
            return value.replace('\\"', '"').replace('\\n', ' ').strip()

    def _meta(self, text, vid):
        """从 SSR 注入的 video 对象读取准确标题和封面。"""
        p = re.search(r'(?<!\d)id:' + re.escape(str(vid)) + r',title:"((?:\\.|[^"\\])*)"', text, re.S)
        title = self._js_unquote(p.group(1)) if p else ''
        # cover 字段通常位于同一对象，兼容 cover/coverThumb/coverSmall
        pic = ''
        if p:
            near = text[p.start():p.start() + 5000]
            q = re.search(r'(?:coverThumb|coverSmall|cover|coverLarge):"((?:\\.|[^"\\])*)"', near, re.S)
            if q: pic = self._js_unquote(q.group(1))
        return title.strip(), urljoin(self.HOST, pic) if pic else ''

    def _cards(self, text):
        out, seen = [], set()
        pat = re.compile(r'<a[^>]+href=["\']/anime/mal/(\d+)["\'][^>]*>(.*?)</a>', re.S | re.I)
        for m in pat.finditer(text):
            vid, block = m.group(1), m.group(2)
            if vid in seen:
                continue
            meta_title, meta_pic = self._meta(text, vid)
            clean = meta_title
            if not clean:
                clean = _html.unescape(re.sub(r'<[^>]+>', ' ', block))
                clean = re.sub(r'\s+', ' ', clean).strip()
            if not clean or clean in ('详情', '播放'):
                near = text[max(0, m.start()-1200):m.end()+400]
                vals = re.findall(r'(?:alt|title)=["\']([^"\']+)', near, re.I)
                clean = vals[-1].strip() if vals else ('动漫 ' + vid)
            pic = meta_pic or self._pic(text[max(0,m.start()-1000):m.end()+500])
            seen.add(vid)
            out.append({'vod_id': vid, 'vod_name': clean, 'vod_pic': pic, 'vod_remarks': ''})
        return out

    def _pic(self, block):
        # 详情页也可能只在 og:image 或 SSR 对象中出现封面
        xs = re.findall(r'(?:src|data-src|data-original|content)=["\']([^"\']+)', block, re.I)
        for x in xs:
            if 'video-cover' in x or 'media-thumbs' in x:
                return urljoin(self.HOST, _html.unescape(x))
        m = re.search(r'https?://[^"\' ]+(?:video-cover|media-thumbs)[^"\' ]+', block, re.I)
        return _html.unescape(m.group(0)) if m else ''

    def _api_json(self, path):
        # API 偶发 TLS EOF/限流；短重试避免影视仓翻页时偶尔空页
        for i in range(3):
            r = self._get(self.API + path, api=True)
            try:
                obj = r.json() if r else {}
                if isinstance(obj, dict) and (obj.get('success') or obj.get('code') == 200):
                    return obj
            except Exception:
                pass
        return {}

    def _fallback_pic(self, x):
        # 少数记录主封面为空，但通常仍有背景图或 OG 图
        for k in ('coverThumb', 'coverSmall', 'cover', 'coverLarge', 'coverOg', 'backgroundThumb', 'backgroundImage', 'backgroundLarge'):
            v = x.get(k)
            if v:
                return str(v)
        return ''

    def _api_records(self, data):
        rows = (data.get('data') or {}).get('records') or []
        out = []
        for x in rows:
            if not isinstance(x, dict):
                continue
            vid = str(x.get('id', ''))
            pic = self._fallback_pic(x)
            # 只有确实没有任何图片字段时才使用统一默认图，避免影视仓显示空白
            if not pic:
                pic = self.HOST + '/favicon.ico'
            out.append({'vod_id': vid, 'vod_name': str(x.get('title') or x.get('alias') or ('动漫 ' + vid)), 'vod_pic': pic, 'vod_remarks': str(x.get('latestEpisodeLabel') or x.get('statusText') or '')})
        return out

    def _filter_values(self):
        tags = '奇幻,搞笑,战斗,校园,冒险,恋爱,科幻,治愈,热血,百合,后宫,悬疑,励志,青春,轻小说,剧情,机战,竞技,萝莉,异世界,泡面番,神魔,魔法,运动,战争,女性向,日常,肉番,推理,歌舞,犯罪,社会,恐怖,职场,美少女,游戏,历史,耽美,欢乐向,血腥,吸血鬼,伪娘,惊悚'.split(',')
        years = ['2026','2025','2024','2023','2022','2021','2020','2019','2018','2017','2016','2015','2014','2013','2012','2011','2010','2009','2008','2007','2006','2005','2004','2003','2002','2001','2000','90年代','80年代','70年代','更早']
        initials = ['0-9'] + list('ABCDEFGHIJKLMNOPQRSTUVWXYZ')
        def vals(items): return [{'n': '全部', 'v': ''}] + [{'n': x, 'v': x} for x in items]
        return {
            'tag': {'name':'类型', 'value': vals(tags)},
            'year': {'name':'年份', 'value': vals(years)},
            'initial': {'name':'字母', 'value': vals(initials)},
            'status': {'name':'状态', 'value': [{'n':'全部','v':''},{'n':'连载中','v':'0'},{'n':'已完结','v':'1'},{'n':'即将播出','v':'2'}]},
            'sort': {'name':'排序', 'value': [{'n':'最新','v':'latest'},{'n':'热门','v':'trending'},{'n':'好评','v':'rating'}]}
        }

    def homeContent(self, filter=None):
        classes = [{'type_id':'1','type_name':'TV番剧'}, {'type_id':'2','type_name':'剧场动画'}, {'type_id':'5','type_name':'特摄剧场'}]
        fs = {}
        for c in classes:
            fs[c['type_id']] = list(self._filter_values().keys())
        text = self._page(self.HOST + '/')
        return {'class': classes, 'filter': self._filter_values(), 'list': self._cards(text)[:40]}

    def homeVideoContent(self):
        return self.homeContent(None)

    def categoryContent(self, tid, pg=1, filter=None, extend=None):
        tid, pg = str(tid or '1'), str(pg or '1')
        # 兼容影视仓：筛选通常从 extend 传入，也兼容 filter 直接传 dict
        q = {'page': pg, 'size': '24', 'categoryId': tid, 'enabled': 'true', 'sortMode': 'latest', 'sortDesc': 'true'}
        opt = extend if isinstance(extend, dict) else (filter if isinstance(filter, dict) else {})
        if isinstance(opt, str):
            try: opt = json.loads(opt)
            except Exception: opt = {}
        for key in ('tag','tags','year','initial','status','sortMode','sort'):
            val = opt.get(key, '') if isinstance(opt, dict) else ''
            if isinstance(val, (list, tuple)): val = ','.join(map(str, val))
            if val not in ('', None, '全部'):
                if key == 'tag': key = 'tags'
                if key == 'sort': key = 'sortMode'
                q[key] = str(val)
        if 'sortMode' not in q: q['sortMode'] = 'latest'
        path = '/api/video?' + '&'.join(quote(str(k)) + '=' + quote(str(v)) for k,v in q.items())
        data = self._api_json(path)
        body = data.get('data') or {}
        current = int(body.get('current') or body.get('page') or (int(pg) if pg.isdigit() else 1))
        limit = int(body.get('size') or body.get('pageSize') or 24)
        total = int(body.get('total') or body.get('totalCount') or 0)
        pages = int(body.get('pages') or body.get('totalPages') or ((total + limit - 1) // limit if total else 1))
        return {'page': current, 'pagecount': pages, 'limit': limit, 'total': total, 'list': self._api_records(data)}

    def detailContent(self, ids):
        if isinstance(ids, (list, tuple)):
            vid = str(ids[0]) if ids else ''
        else:
            vid = str(ids or '')
        vid = re.search(r'\d+', vid).group(0) if re.search(r'\d+', vid) else vid
        text = self._page(self.HOST + '/anime/mal/' + vid)
        title = ''
        mt = re.search(r'<title>(.*?)</title>', text, re.S | re.I)
        if mt:
            raw_title = _html.unescape(mt.group(1))
            # 页面标题可能出现 UTF-8 被错误按 Latin-1 解码的 SSR 片段
            try:
                fixed = raw_title.encode('latin1').decode('utf-8')
                if any('一' <= c <= '鿿' for c in fixed): raw_title = fixed
            except Exception:
                pass
            title = re.sub(r'\s*-\s*青空次元.*$', '', raw_title).strip()
        if not title:
            mt = re.search(r'(?:title|name):["\']([^"\']+)', text, re.I)
            title = _html.unescape(mt.group(1)) if mt else ('动漫 ' + vid)
        pic = self._pic(text)
        eps = []
        # SSR 数据同时含 episodeId（真实播放接口 ID）和 episodeLabel；
        # href 中的 01/02 只是显示序号，不能拿来请求播放接口。
        for m in re.finditer(r'episodeId:(\d+),videoId:\d+.*?episodeLabel:["\']([^"\']+)', text, re.S | re.I):
            eid = m.group(1)
            name = re.sub(r'\s+', '', _html.unescape(m.group(2)))
            if not any(x.split('$', 1)[1] == eid for x in eps):
                eps.append(name + '$' + eid)
        if not eps:
            for i, eid in enumerate(re.findall(r'episodeId:(\d+)', text), 1):
                eps.append('第%02d集$%s' % (i, eid))
        return {'list':[{'vod_id':vid, 'vod_name':title, 'vod_pic':pic, 'vod_content':'', 'vod_play_from':'青空次元', 'vod_play_url':'#'.join(eps)}]}

    def searchContent(self, key, quick=False, pg='1'):
        # 搜索页参数在不同前端版本间有变化，依次尝试常见形式
        pg = str(pg or '1')
        for path in ['/anime/explore?keyword=%s&page=%s' % (quote(str(key)), quote(pg)), '/search?keyword=%s&page=%s' % (quote(str(key)), quote(pg))]:
            text = self._page(self.HOST + path)
            cards = self._cards(text)
            if cards: return {'page': int(pg) if pg.isdigit() else 1, 'pagecount': 9999, 'limit':24, 'total':999999, 'list':cards[:24]}
        return {'page':1, 'pagecount':1, 'limit':24, 'total':0, 'list':[]}

    def playerContent(self, flag, ids, vipFlags=None):
        eid = str(ids or '')
        if isinstance(ids, (list, tuple)): eid = str(ids[0]) if ids else ''
        m = re.search(r'\d+', eid)
        if not m: return {'parse':1, 'url':'', 'header':{}}
        eid = m.group(0)
        url = self.API + '/api/video/episode/' + eid + '/play?lineCode=anime_jp_m3u8'
        r = self._get(url, api=True)
        play = ''
        try: play = (r.json().get('data') or {}).get('playUrl') or ''
        except Exception: pass
        return {'parse':0, 'jx':0, 'url':play, 'header':{'User-Agent':self.UA, 'Referer':self.HOST + '/', 'Origin':self.HOST, 'format':'application/x-mpegURL'}}

    def localProxy(self, param):
        return [404, 'text/plain', b'', {}]

    def getName(self):
        return '青空次元'


if __name__ == '__main__':
    s = Spider(); s.init()
    print(json.dumps(s.homeContent(), ensure_ascii=False)[:1000])
    print(s.detailContent(['4631']))
    print(s.playerContent('', '64454'))
    s.destroy()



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
