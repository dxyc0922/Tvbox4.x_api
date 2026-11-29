# coding=utf-8
"""
听书世界 365ting / 275听书 | TVBox Python 爬虫 
关键:
  - 固定 device_id 登录拾音盘 (跨启动同一账号)
  - 拾音盘匹配失败/曲目为空 -> 275 原生章节兜底
  - AppGetChapterUrl 签名 (timeStamp + 盐 双重 md5)
  - 落盘缓存 album_map/plat_map/meta, 重复打开详情走快路径
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import uuid

import requests as N

sys.path.append('..')

try:
    from base.spider import Spider
except ImportError:
    try:
        from base.spider import BaseSpider as Spider
    except ImportError:
        try:
            from t4.base.spider import BaseSpider as Spider
        except ImportError:
            import requests as _rq
            try:
                import urllib3
                urllib3.disable_warnings()
            except Exception:
                pass

            class _BaseSpider:
                def __init__(self):
                    self._session = None

                @property
                def _sess(self):
                    if self._session is None:
                        self._session = _rq.Session()
                        self._session.verify = False
                        adapter = _rq.adapters.HTTPAdapter(
                            pool_connections=10, pool_maxsize=10, max_retries=0)
                        self._session.mount('https://', adapter)
                        self._session.mount('http://', adapter)
                    return self._session

                def fetch(self, url, headers=None, **kw):
                    timeout = kw.pop('timeout', 15)
                    r = self._sess.get(url, headers=headers, timeout=timeout, **kw)
                    r.encoding = 'utf-8'
                    return r

                def log(self, *a, **kw):
                    try:
                        print("[tingshijie]", *a)
                    except Exception:
                        pass

            Spider = _BaseSpider


# ===================== 常量 =====================
UA = 'TingShiJie/1.8.8 (m.i275.com)'
APP_UA = 'okhttp/4.9.3'
DEFAULT_BASE = 'https://app.365ting.com/listen/Apitzg2025/'
CONFIG_URLS = ['http://101.43.48.231:8090/config/tingchina2025.txt']
API = 'https://api.365ting.com'
TY = API + '/tingyou-app'
PLAY_FLAG = '拾音盘'
NATIVE_FLAG = '275听书'

# AppGetChapterUrl2023 签名盐 (逆向自 java 版)
SIGN_KEY = 'J9gSpfUlzYxE8Hn5IXiGaD2jVMrwAm0K'
SEARCH_TOKEN = 'abcSEARCH-2025'
SRC_TTL = 300          # 275 播放地址缓存时长 (auth_key 过期后仍可播, 5 分钟很安全)
PAGE_SIZE = 120
DEVICE_PREFIX = 'tvbox-tingshijie-'
# 落盘缓存: 固定 device_id + 专辑映射, 让重复打开详情页走快路径
CACHE_FILE = os.path.join(tempfile.gettempdir(), 'tvbox_tingshijie_cache.json')
META_KEYS = ('id', 'title', 'cover_url', 'teller', 'author', 'count', 'description')

CLASSES = [
    {"type_id": "6",  "type_name": "玄幻奇幻"},
    {"type_id": "7",  "type_name": "都市言情"},
    {"type_id": "8",  "type_name": "宫斗女频"},
    {"type_id": "9",  "type_name": "官场商战"},
    {"type_id": "10", "type_name": "武侠仙侠"},
    {"type_id": "11", "type_name": "刑侦推理"},
    {"type_id": "12", "type_name": "探险科幻"},
    {"type_id": "13", "type_name": "重生穿越"},
    {"type_id": "14", "type_name": "恐怖惊悚"},
    {"type_id": "15", "type_name": "文学历史"},
    {"type_id": "49", "type_name": "两性情感"},
]

FILTERS = {}


# ===================== 正则 =====================
_RE_WS       = re.compile(r'\s+')
_RE_EPS_NAME = re.compile(r'[#$]')
_RE_URL      = re.compile(r'^https?://[^\s"\'<>]+$')


def _md5(s):
    return hashlib.md5(s.encode('utf-8')).hexdigest()


class Spider(Spider):

    def getName(self):
        return getattr(self, 'name', '听书世界')

    def init(self, extend=""):
        try:
            self.extend = json.loads(extend) if extend else {}
            if not isinstance(self.extend, dict):
                self.extend = {}
        except Exception as e:
            self.log('init extend 解析失败: %s' % e)
            self.extend = {}
        self.name = '听书世界'
        if self.extend.get('name'):
            self.name = self.extend.get('name')
        self.error_play_url = ''
        self._app = None
        self.base = DEFAULT_BASE
        self._uid = None
        self._device_id = ''
        self._album_map = {}    # 275 bookId -> 拾音盘专辑 id
        self._plat_map = {}     # 拾音盘专辑 id -> 平台歌单 id (已提取过)
        self._info_cache = {}   # 拾音盘专辑 id -> {tracks,...} 进程内缓存
        self._ty_meta = {}      # 拾音盘专辑 id -> 搜索结果元数据 (标题兜底)
        self._src_cache = {}    # 275 播放地址短期缓存 (键 -> (url, 时间))
        self._book_cache = {}   # 275 bookId -> bookData (进程内, 重复打开秒出)
        self._chap_cache = {}   # 275 bookId -> (chapters, total)
        self._ty_miss = set()   # 拾音盘确认没这本书的 bookId (本会话不再白搜)
        self._disk = None       # 落盘缓存 (懒加载)
        self._boot()

    # ==================== 启动 / 落盘缓存 ====================
    def _boot(self):
        """懒启动: 即使运行时没调 init 也不会挂"""
        if getattr(self, '_app', None) is not None:
            return
        self._disk = self._loadDisk()
        self._device_id = self._disk.get('device_id') or ''
        self._album_map = dict(self._disk.get('album_map') or {})
        self._plat_map = dict(self._disk.get('plat_map') or {})
        self._ty_meta = dict(self._disk.get('meta') or {})
        self._info_cache = getattr(self, '_info_cache', {}) or {}
        self._src_cache = getattr(self, '_src_cache', {}) or {}
        self._book_cache = getattr(self, '_book_cache', {}) or {}
        self._chap_cache = getattr(self, '_chap_cache', {}) or {}
        self._ty_miss = getattr(self, '_ty_miss', set()) or set()
        self._uid = getattr(self, '_uid', None)
        self.base = getattr(self, 'base', None) or DEFAULT_BASE

        self._app = N.Session()
        self._app.verify = False
        try:
            adapter = N.adapters.HTTPAdapter(
                pool_connections=10, pool_maxsize=10, max_retries=0)
            self._app.mount('https://', adapter)
            self._app.mount('http://', adapter)
        except Exception:
            pass
        self._app.headers.update({'User-Agent': APP_UA, 'Content-Type': 'application/json'})

        self.base = self._resolveBase()
        self.log('base = %s (device=%s, 映射缓存 %d 条)'
                 % (self.base, self._device_id or 'new', len(self._album_map)))

    @staticmethod
    def _loadDisk():
        try:
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict):
                return d
        except Exception:
            pass
        return {}

    def _saveDisk(self):
        try:
            d = {
                'device_id': self._device_id or '',
                'album_map': self._album_map,
                'plat_map': self._plat_map,
                'meta': self._ty_meta,
            }
            tmp = CACHE_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, CACHE_FILE)
        except Exception as e:
            self.log('cache 落盘失败: %s' % e)

    def _resolveBase(self):
        def probe(c):
            try:
                r = N.get(c + 'appHomeByCategory?categoryId=6&page=1&size=1',
                          timeout=4, headers={'User-Agent': UA})
                return r.json().get('status') == 0
            except Exception:
                return False
        # 默认地址直接探活; 分发服务器(常年失效)只在默认地址挂掉时才去查
        if probe(DEFAULT_BASE):
            return DEFAULT_BASE
        for u in CONFIG_URLS:
            try:
                text = N.get(u, timeout=2, headers={'User-Agent': UA}).text.strip()
                if text and len(text) <= 200 and _RE_URL.match(text):
                    c = text if text.endswith('/') else text + '/'
                    if probe(c):
                        return c
            except Exception:
                pass
        return DEFAULT_BASE

    # ==================== 带重试的 HTTP (详情页健壮性核心) ====================
    def _req(self, method, url, tries=3, **kw):
        """网络抖动/超时/429/5xx 自动退避重试, 全部失败才抛异常"""
        kw.setdefault('timeout', 15)
        last = None
        for i in range(tries):
            try:
                r = self._app.request(method, url, **kw)
                if r.status_code in (429, 500, 502, 503, 504) and i < tries - 1:
                    last = RuntimeError('HTTP %d' % r.status_code)
                    time.sleep(0.6 * (i + 1))
                    continue
                r.raise_for_status()
                return r
            except Exception as e:
                last = e
                time.sleep(0.6 * (i + 1))
        raise last

    def _json(self, method, url, **kw):
        r = self._req(method, url, **kw)
        try:
            return r.json()
        except Exception:
            raise RuntimeError('响应非 JSON: %s' % url)

    def _uidGet(self):
        if not self._uid:
            if not self._device_id:   # 固定设备号: 跨启动同一账号, 已提取专辑直接命中
                self._device_id = DEVICE_PREFIX + uuid.uuid4().hex[:12]
                self._saveDisk()
            j = self._json('POST', API + '/api/auth/device-login',
                           json={'device_id': self._device_id}, timeout=15)
            uid = (j.get('data') or {}).get('user_id')
            if not uid:
                raise RuntimeError('device-login 无 user_id: %s' % str(j)[:120])
            self._uid = uid
        return self._uid

    # ==================== 275 官方书单接口 ====================
    def _api275(self, path, timeout=10):
        return self._json('GET', self.base + path,
                          headers={'User-Agent': UA}, timeout=timeout)

    def _item(self, x):
        return {
            'vod_id': '275_' + str(x.get('id') or ''),
            'vod_name': x.get('bookTitle') or '',
            'vod_pic': x.get('bookImage') or '',
            'vod_remarks': x.get('bookAnchor') or '',
        }

    def _listByCat(self, tid, pg, size=PAGE_SIZE):
        data = self._api275('appHomeByCategory?categoryId=%s&page=%d&size=%d'
                            % (tid, int(pg or 1), size)).get('data') or []
        return [self._item(x) for x in data]

    # ==================== 拾音盘接口 ====================
    def _tySearch(self, keyword):
        j = self._json('GET', TY + '/search', params={'keyword': keyword}, timeout=15)
        items = (j.get('data') or {}).get('items') or []
        added = False
        for it in items:
            if it.get('id'):
                k = str(it['id'])
                if k not in self._ty_meta:
                    added = True
                self._ty_meta[k] = {x: it.get(x) for x in META_KEYS}
        if added:
            self._saveDisk()
        return items

    def _tyMatch(self, title, teller):
        """标题真正对得上才认; 对不上返回 None 走 275 原生兜底。
        不再拿 items[0] 硬凑 —— 否则 TME 独家书会错绑到别的演播版本。"""
        items = self._tySearch(title or '') or []
        title = _RE_WS.sub('', title or '')
        if not title or not items:
            return None

        def ok(it):
            t = _RE_WS.sub('', it.get('title') or '')
            return bool(t) and (t.startswith(title) or title in t or t in title)

        for it in items:   # 标题+演播都对上最优先
            if ok(it) and teller and teller in (it.get('teller') or ''):
                return it
        for it in items:   # 标题对上即可
            if ok(it):
                return it
        return None

    def _albumMeta(self, uid, ty_id):
        """查用户歌单拿专辑元数据 (title/cover), 拿不到返回 {}"""
        try:
            j = self._json('GET', API + '/api/users/%d/albums' % uid, timeout=15)
            for a in j.get('data') or []:
                if str(a.get('external_id')) == str(ty_id):
                    return a
        except Exception as e:
            self.log('用户歌单查询失败(忽略): %s' % e)
        return {}

    def _doImport(self, uid, ty_id, rounds=2):
        """提交提取任务并轮询; 轮询单次异常不中断, 失败再提交一轮. 返回 plat id 或 None"""
        for _ in range(rounds):
            try:
                j = self._json('POST', TY + '/import',
                               json={'user_id': uid, 'album_id': ty_id}, timeout=30)
                task = (j.get('data') or {}).get('task_id')
            except Exception as e:
                self.log('提取提交异常(重试): %s' % e)
                time.sleep(1)
                continue
            if not task:
                self.log('提取任务无 task_id: %s' % str(j)[:120])
                time.sleep(1)
                continue
            deadline = time.time() + 20      # 服务端冷门书抓取上限
            plat, failed = None, False
            while time.time() < deadline:
                try:
                    st = (self._json('GET', TY + '/import/status',
                                     params={'task_id': task}, timeout=10).get('data')) or {}
                except Exception as e:
                    self.log('状态轮询异常(继续等): %s' % e)   # 抖动不中断提取
                    time.sleep(1)
                    continue
                if st.get('status') == 'done':
                    plat = st.get('album_id')
                    break
                if st.get('status') == 'failed':
                    failed = True
                    break
                time.sleep(0.5)              # 先查后睡: 热门书克隆缓存常秒回
            if plat:
                return plat
            self.log('提取%s (task=%s)' % ('失败' if failed else '超时', task))
            time.sleep(1)
        return None

    def _getTracks(self, plat, uid, tries=3):
        """拉曲目列表: 瞬时异常/空列表都重试 (服务端 status=done 后曲目可能还没就绪)"""
        tracks = []
        for i in range(tries):
            try:
                j = self._json('GET', API + '/api/albums/%s/tracks' % plat,
                               params={'user_id': uid}, timeout=20)
                tracks = j.get('data') or []
                if not isinstance(tracks, list):
                    tracks = tracks.get('tracks') or tracks.get('list') or []
            except Exception as e:
                tracks = []
                self.log('曲目获取异常: %s' % e)
            if tracks:
                return tracks
            time.sleep(0.8)
        return []

    def _ensureAlbum(self, ty_id, _retried=False):
        """返回 {platform_id, title, cover, desc, teller, count, tracks}, 带缓存"""
        ty_id = str(ty_id)
        if ty_id in self._info_cache:
            return self._info_cache[ty_id]
        uid = self._uidGet()
        meta = {}
        plat = self._plat_map.get(ty_id)   # 落盘快路径: 该专辑已提取过
        if plat is None:                   # 兜底: 从歌单里找 (老缓存/别处提取的)
            meta = self._albumMeta(uid, ty_id)
            plat = meta.get('id')
        if plat is None:                   # 提交提取任务 (内部自带重试)
            plat = self._doImport(uid, ty_id)
            if plat is None:
                raise RuntimeError('提取未完成, 稍后重试')
            self._plat_map[ty_id] = plat
            self._saveDisk()
        if not meta and ty_id not in self._ty_meta:
            meta = self._albumMeta(uid, ty_id)  # 仅缺元数据时才回查 (历史记录直开)
        tracks = self._getTracks(plat, uid)
        if not tracks and not _retried:
            # 盘缓存的 plat 失效 (服务端重建歌单等): 重置缓存重新提取一次
            self.log('曲目为空, 重置提取缓存重试: %s' % ty_id)
            self._plat_map.pop(ty_id, None)
            self._saveDisk()
            return self._ensureAlbum(ty_id, _retried=True)
        cached = self._ty_meta.get(ty_id) or {}
        info = {
            'platform_id': plat, 'ty_id': ty_id,
            'title': meta.get('title') or cached.get('title') or '',
            'cover': meta.get('cover_url') or cached.get('cover_url') or '',
            'desc': meta.get('description') or cached.get('description') or '',
            'teller': cached.get('teller') or '',
            'count': int(meta.get('count') or cached.get('count') or 0),
            'tracks': tracks,
        }
        if tracks:   # 空曲目不落缓存 (服务端还没抓好时, 下次进来还能再试)
            self._info_cache[ty_id] = info
        return info

    # ==================== 275 原生兜底 (拾音盘没有的书) ====================
    def _bookData(self, bid):
        if bid in self._book_cache:
            return self._book_cache[bid]
        try:
            data = (self._api275('book?bookId=' + bid).get('data') or {}).get('bookData') or {}
        except Exception as e:
            self.log('275 book 获取失败: %s' % e)
            return {}
        if data:
            if len(self._book_cache) > 32:
                self._book_cache.clear()
            self._book_cache[bid] = data
        return data

    def _bookChapters(self, bid, max_pages=8):
        """275 官方章节列表 -> (章节列表, 总数)"""
        if bid in self._chap_cache:
            return self._chap_cache[bid]
        out, page, total = [], 1, 0
        while page <= max_pages:
            d = self._api275('chapter?size=1000&page=%d&sort=asc&bookId=%s' % (page, bid),
                             timeout=20).get('data') or {}
            lst = d.get('list') or []
            out.extend(lst)
            total = int(d.get('count') or 0)
            if not lst or len(out) >= total or len(lst) < 1000:
                break
            page += 1
        if out:
            if len(self._chap_cache) > 8:   # 章节列表大, 少存点
                self._chap_cache.clear()
            self._chap_cache[bid] = (out, total)
        return out, total

    def _bookNative(self, bid, book):
        """拾音盘拿不到时用 275 原生章节造详情 (TME 独家书也能出选集)"""
        try:
            chapters, total = self._bookChapters(bid)
        except Exception as e:
            self.log('275 章节获取失败 [%s]: %s' % (bid, e))
            return None
        if not chapters:
            self.log('275 章节为空: %s' % bid)
            return None
        return {
            'native': True, 'bid': str(bid), 'ty_id': '', 'platform_id': '',
            'title': book.get('bookTitle') or '',
            'cover': book.get('bookImage') or '',
            'desc': book.get('bookDesc') or '',
            'teller': book.get('bookAnchor') or '',
            'count': total or len(chapters),
            'tracks': [], 'chapters': chapters,
        }

    def _bookToAlbum(self, bid):
        """拾音盘优先; 搜不到/提取失败/曲目为空 -> 275 原生章节兜底, 详情永不出空"""
        book = self._bookData(bid)
        info = None
        if bid in self._album_map:
            try:   # 已有映射: 书名拿不到也不影响播放
                info = self._ensureAlbum(self._album_map[bid])
            except Exception as e:
                self.log('拾音盘缓存专辑失败, 转275原生: %s' % e)
        elif book.get('bookTitle'):
            hit = None
            if bid in self._ty_miss:       # 会话内已确认拾音盘没有, 直接走原生
                self.log('拾音盘已知无此书, 走275原生: %s' % book.get('bookTitle'))
            else:
                hit = self._tyMatch(book.get('bookTitle', ''), book.get('bookAnchor') or '')
                if hit:
                    ty_id = str(hit['id'])
                    self._album_map[bid] = ty_id
                    self._saveDisk()
                    try:
                        info = self._ensureAlbum(ty_id)
                    except Exception as e:
                        self.log('拾音盘提取失败, 转275原生: %s' % e)
                else:
                    self._ty_miss.add(bid)
                    self.log('拾音盘未匹配到专辑, 走275原生: %s' % book.get('bookTitle'))
        if info and info.get('tracks'):
            # 275 侧的书名/封面/简介更干净, 优先使用
            info['title'] = book.get('bookTitle') or info['title']
            info['cover'] = book.get('bookImage') or info['cover']
            info['desc'] = book.get('bookDesc') or info['desc']
            info['teller'] = book.get('bookAnchor') or info.get('teller') or ''
            return info
        if info:
            self.log('拾音盘曲目为空, 转275原生: %s' % book.get('bookTitle'))
        if not book.get('bookTitle'):
            self.log('275 book 无数据: %s' % bid)
            return info
        native = self._bookNative(bid, book)
        if native:
            return native
        return info   # 原生也拿不到才退回按集数合成

    # ==================== 模板接口 ====================
    def homeContent(self, filter=False):
        S = {'class': [], 'filters': FILTERS, 'list': [], 'parse': 0, 'jx': 0}
        try:
            self._boot()
            S['class'] = CLASSES
            S['list'] = self._listByCat('6', 1, 12)   # 首页推荐 (玄幻热门)
        except Exception as e:
            self.log('homeContent 失败: %s' % e)
        return S

    def homeVideoContent(self):
        try:
            self._boot()
            return {'list': self._listByCat('6', 1, 12)}
        except Exception as e:
            self.log('homeVideoContent 失败: %s' % e)
            return {'list': []}

    def categoryContent(self, tid, pg, filter, extend):
        S = {'list': [], 'page': int(pg or 1), 'pagecount': int(pg or 1),
             'limit': PAGE_SIZE, 'total': 0, 'parse': 0, 'jx': 0}
        try:
            self._boot()
            S['list'] = self._listByCat(tid, pg)
            if len(S['list']) >= PAGE_SIZE:
                S['pagecount'] = int(pg or 1) + 1
            S['total'] = S['pagecount'] * PAGE_SIZE
        except Exception as e:
            self.log('categoryContent 失败: %s' % e)
        return S

    def _buildVod(self, raw, info):
        """三路出选集: 拾音盘 tracks / 275 原生章节 / 按集数合成 (详情永不出空)"""
        eps, flag = [], PLAY_FLAG
        if info.get('native'):
            bid = info['bid']
            for i, ch in enumerate(info.get('chapters') or []):
                cid = ch.get('chapterId') or ch.get('url')
                if not cid:
                    continue
                name = _RE_EPS_NAME.sub(' ', ch.get('title') or '') or ('第%d集' % (i + 1))
                eps.append('%s$275|%s|%s' % (name, bid, cid))
            if not eps:
                return None
            flag = NATIVE_FLAG
        else:
            ty_id = info['ty_id']
            tracks = info.get('tracks') or []
            if tracks:
                for i, t in enumerate(tracks):
                    idx = t.get('track_no') or i + 1
                    name = _RE_EPS_NAME.sub(' ', t.get('title') or '') or ('第%d集' % idx)
                    eps.append('%s$%s|%s' % (name, ty_id, idx))
            else:
                count = int(info.get('count') or 0)
                if count <= 0:
                    return None
                self.log('曲目列表不可用, 按集数合成选集兜底: %s x%d' % (ty_id, count))
                eps = ['第%d集$%s|%d' % (n, ty_id, n) for n in range(1, count + 1)]
        return {
            'vod_id': raw,
            'vod_name': info.get('title') or '',
            'vod_pic': info.get('cover') or '',
            'vod_remarks': info.get('teller') or '',
            'vod_content': info.get('desc') or '',
            'vod_play_from': flag,
            'vod_play_url': '#'.join(eps),
        }

    def detailContent(self, ids):
        raw = str(ids[0]).strip()
        S = {'list': [], 'parse': 0, 'jx': 0}
        t0 = time.time()
        for attempt in (1, 2):   # 整体重试一轮: 瞬时失败时第一轮往往已把各环节缓存焐热
            info, vod = None, None
            try:
                self._boot()
                if raw.startswith('ty_'):
                    info = self._ensureAlbum(raw[3:])
                else:
                    info = self._bookToAlbum(raw.replace('275_', ''))
                if info:
                    vod = self._buildVod(raw, info)
            except Exception as e:
                self.log('detailContent 异常(第%d次) [%s]: %s' % (attempt, raw, e))
            if vod:
                S['list'].append(vod)
                self.log('detail %s: %d集 %.2fs (第%d次)'
                         % (raw, vod['vod_play_url'].count('#') + 1,
                            time.time() - t0, attempt))
                return S
            if attempt < 2:
                time.sleep(0.8)
        self.log('detailContent 失败 [%s] %.2fs' % (raw, time.time() - t0))
        return S

    def searchContent(self, key, quick, pg="1"):
        S = {'list': [], 'page': 1, 'pagecount': 1, 'limit': 20, 'total': 0,
             'parse': 0, 'jx': 0}
        try:
            self._boot()
            seen = set()
            for it in self._tySearch(key) or []:
                name = it.get('title') or ''
                seen.add(_RE_WS.sub('', name))
                S['list'].append({
                    'vod_id': 'ty_' + str(it.get('id') or ''),
                    'vod_name': name,
                    'vod_pic': it.get('cover_url') or '',
                    'vod_remarks': '%s·%s集' % (it.get('teller') or it.get('author') or '',
                                                it.get('count') or '?'),
                })
            # 275 官方搜索: 拾音盘没有的书 (TME 独家等) 也能搜到
            try:
                j = self._json('GET', self.base + 'appSearch',
                               params={'client': 'babala-android', 'search': key,
                                       'app_token': SEARCH_TOKEN},
                               headers={'User-Agent': UA}, timeout=15)
                for x in (j.get('data') or {}).get('bookData') or []:
                    name = x.get('bookTitle') or ''
                    k = _RE_WS.sub('', name)
                    if not k or k in seen:
                        continue
                    seen.add(k)
                    S['list'].append({
                        'vod_id': '275_' + str(x.get('id') or ''),
                        'vod_name': name,
                        'vod_pic': x.get('bookImage') or '',
                        'vod_remarks': x.get('bookAnchor') or '',
                    })
            except Exception as e:
                self.log('275 搜索失败(忽略): %s' % e)
            S['total'] = len(S['list'])
        except Exception as e:
            self.log('searchContent 失败 [%s]: %s' % (key, e))
        return S

    def searchContentPage(self, key, quick, pg="1"):
        return self.searchContent(key, quick, pg)

    # -------- 播放 --------
    def _nativeSrc(self, bid, cid):
        """275 原生播放地址: timeStamp+盐 双重 md5 签名 (缺签名服务端回 data:null)。
        主用老接口 AppGetChapterUrl (xmcdn 源, 实测 12/12 稳定);
        AppGetChapterUrl2023 (自家 audio.tingshijie.com 源) 经常 status:1
        "分集地址解析失败", 只当备用。拿到后短期缓存, 复播不再打接口。"""
        key = '%s|%s' % (bid, cid)
        c = self._src_cache.get(key)
        if c and time.time() - c[1] < SRC_TTL:
            return c[0]
        for i in range(3):
            for path in ('AppGetChapterUrl', 'AppGetChapterUrl2023'):
                try:
                    ts = str(int(time.time() * 1000))
                    sign = _md5(_md5(ts + SIGN_KEY) + SIGN_KEY)
                    j = self._json('GET', self.base + path,
                                   params={'timeStamp': ts, 'uid': '', 'chapterId': cid,
                                           'addItParapet': sign, 'bookId': bid},
                                   headers={'User-Agent': APP_UA}, tries=2, timeout=10)
                    src = j.get('src')
                    if src:
                        self._src_cache[key] = (src, time.time())
                        if len(self._src_cache) > 64:
                            self._src_cache.clear()
                        return src
                    self.log('275 播放地址为空[%s]: %s/%s %s'
                             % (path[-4:], bid, cid, str(j)[:70]))
                except Exception as e:
                    self.log('275 播放地址获取异常[%s]: %s' % (path[-4:], e))
            time.sleep(1.0 * (i + 1))   # 抖动/频控冷却
        return ''

    def playerContent(self, flag, id, vipFlags):
        # 直链由 album+idx 规则拼出, 不做探活: 探活请求一旦抖动就返回空 url,
        # 播放器必然报"暂无播放数据" —— 交给播放器自己拉流即可。
        # header 用 okhttp UA: audio.tingshijie.com 会拦截官方 UA
        # (Access Denied: Please use the official App), okhttp/浏览器 UA 放行
        pid = id
        S = {'parse': 0, 'jx': 0, 'playUrl': '', 'url': '',
             'header': {'User-Agent': APP_UA}}
        try:
            parts = str(pid).split('|')
            if len(parts) == 3 and parts[0] == '275':        # 275 原生章节
                S['url'] = self._nativeSrc(parts[1], parts[2])
                if not S['url']:
                    self.log('playerContent 275 播放地址获取失败: %s' % pid)
            elif len(parts) == 2 and parts[1].isdigit():     # 拾音盘直链
                S['url'] = '%s/tingyou/stream?album=%s&idx=%s' % (API, parts[0], parts[1])
            else:
                self.log('playerContent 参数异常: %s' % pid)
        except Exception as e:
            self.log('playerContent 参数异常 [%s]: %s' % (pid, e))
        return S

    def localProxy(self, param):
        return 0

    def isVideoFormat(self, url):
        return False

    def manualVideoCheck(self):
        return False

    def destroy(self):
        try:
            app = getattr(self, '_app', None)
            if app is not None:
                app.close()
        except Exception:
            pass

    def close(self):
        self.destroy()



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
