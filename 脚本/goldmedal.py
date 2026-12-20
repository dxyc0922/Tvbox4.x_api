# -*- coding: utf-8 -*-
# @Author  : Doubebly
# @Time    : 2025/5/29 22:07
# 移植自 QuickJS 源《金牌影视.js》：https://www.x8kb9k8.com
# 说明：旧站 m.sdzhgt.com 已失效（DNS 解析失败），本版对齐新站域名与签名方案。

import sys
import html
import time
import json
import hashlib
import re
import requests

sys.path.append('..')
from base.spider import Spider

DEFAULT_HOST = 'https://www.x8kb9k8.com'
SIGN_KEY = 'cb808529bae6b6be45ecfab29a4889bc'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
PAGE_SIZE = 48
ERROR_URL = ('https://sf1-cdn-tos.huoshanstatic.com/obj/media-fe/'
             'xgplayer_doc_video/mp4/xgplayer-demo-720p.mp4')
TAG_RE = re.compile(r'<[^>]*>')


class Spider(Spider):
    def getName(self):
        return "GoldMedal"

    def init(self, extend=''):
        host = DEFAULT_HOST
        if extend:
            cfg = extend
            if isinstance(cfg, str):
                try:
                    cfg = json.loads(cfg) if cfg.strip().startswith('{') else {'host': cfg}
                except Exception:
                    cfg = {'host': extend}
            if isinstance(cfg, dict):
                host = str(cfg.get('host') or cfg.get('ext') or host).strip() or host
        host = host.rstrip('/')
        if host and not host.startswith('http'):
            host = 'http://' + host
        self.home_url = host + '/'
        self.api_base = host + '/api/mw-movie'
        self.ua = UA
        self.device_id = 'jinpai-py-' + hashlib.md5(
            self.home_url.encode('utf-8')).hexdigest()[:16]
        self.error_url = ERROR_URL

    def getDependence(self):
        return []

    def isVideoFormat(self, url):
        u = str(url or '').split('?')[0].split('#')[0].lower()
        return u.endswith('.m3u8') or u.endswith('.mp4') or u.endswith('.mkv') or u.endswith('.flv')

    def manualVideoCheck(self):
        return False

    # ------------------------------------------------------------------
    # 网络与签名
    # ------------------------------------------------------------------
    def _sort_query(self, params):
        return '&'.join('%s=%s' % (k, params[k]) for k in sorted(params.keys()))

    def _api_call(self, path, params, referer=None):
        query = self._sort_query(params)
        ts = str(int(time.time() * 1000))
        source = query + ('&' if query else '') + 'key=' + SIGN_KEY + '&t=' + ts
        md5_hex = hashlib.md5(source.encode('utf-8')).hexdigest()
        sign = hashlib.sha1(md5_hex.encode('utf-8')).hexdigest()
        url = self.api_base + path + (('?' + query) if query else '')
        headers = {
            'User-Agent': self.ua,
            'Accept': 'application/json',
            'Referer': referer or self.home_url,
            'client-type': '1',
            'sign': sign,
            't': ts,
            'deviceId': self.device_id,
        }
        res = requests.get(url, headers=headers, timeout=15, verify=False)
        data = res.json()
        if int(data.get('code') or 0) != 200:
            raise RuntimeError('api %s code=%s msg=%s' % (path, data.get('code'), data.get('msg')))
        return data.get('data') or {}

    # ------------------------------------------------------------------
    # 通用工具
    # ------------------------------------------------------------------
    def _clean_text(self, value):
        text = TAG_RE.sub('', str(value or ''))
        text = html.unescape(text).replace('\u00a0', ' ')
        return text.strip()

    def _safe_name(self, name):
        text = str(name if name not in (None, '') else '正片')
        return text.replace('$', '＄').replace('#', '＃')

    def _remarks(self, item):
        remarks = str(item.get('vodRemarks') or item.get('vodVersion')
                      or item.get('vodSerial') or item.get('remark') or '').strip()
        if not remarks and item.get('vodScore'):
            remarks = str(item.get('vodScore'))
        return remarks

    def _map_item(self, item):
        if not item:
            return None
        vid = str(item.get('vodId') if item.get('vodId') is not None else (item.get('id') or ''))
        if not vid:
            return None
        return {
            'vod_id': vid,
            'vod_name': str(item.get('vodName') or item.get('name') or ''),
            'vod_pic': str(item.get('vodPic') or item.get('img') or ''),
            'vod_remarks': self._remarks(item),
            'vod_year': str(item.get('vodYear') or ''),
            'vod_area': str(item.get('vodArea') or ''),
            'type_name': str(item.get('vodClass') or item.get('typeName') or ''),
        }

    def _map_list(self, items):
        result = []
        for item in items or []:
            mapped = self._map_item(item)
            if mapped:
                result.append(mapped)
        return result

    @staticmethod
    def _to_page(pg):
        """页码归一化：非法或小于 1 一律回 1。"""
        try:
            return max(1, int(pg))
        except Exception:
            return 1

    def _normalize_page(self, data, pg):
        if not isinstance(data, dict):
            data = {'list': data if isinstance(data, list) else []}
        if not isinstance(data.get('list'), list):
            data['list'] = []
        page = self._to_page(pg)
        if not data.get('page'):
            data['page'] = page
        if not data.get('limit'):
            data['limit'] = len(data['list'])
        if not data.get('pagecount'):
            data['pagecount'] = page + 1 if data['list'] else page
        return data

    def _empty_page(self, pg):
        return self._normalize_page({'list': []}, pg)

    @staticmethod
    def _log_err(where, exc):
        """异常不静默吞掉：输出可诊断信息（Chaquopy 下进入应用日志）。"""
        try:
            print('[goldmedal] %s 失败: %s: %s' % (where, type(exc).__name__, exc))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 接口封装
    # ------------------------------------------------------------------
    def _api_category(self, tid, pg, extend):
        params = {
            'clientType': 1,
            'pageNum': self._to_page(pg),
            'pageSize': PAGE_SIZE,
            'type1': str(tid or '1'),
        }
        selected = extend if isinstance(extend, dict) else {}
        # 服务端不接受空字符串过滤值，非空才下发
        mapping = (('type', 'type'), ('class', 'v_class'), ('area', 'area'),
                   ('year', 'year'), ('lang', 'lang'))
        for src_key, api_key in mapping:
            val = str(selected.get(src_key) or '').strip()
            if val:
                params[api_key] = val
        data = self._api_call('/anonymous/video/list', params)
        items = self._map_list(data.get('list'))
        return {
            'list': items,
            'page': int(data.get('pageNum') or params['pageNum']),
            'pagecount': int(data.get('totalPage') or 1),
            'limit': int(data.get('pageSize') or PAGE_SIZE),
            'total': int(data.get('totalCount') or len(items)),
        }

    def _api_detail(self, vid):
        data = self._api_call('/anonymous/video/detail', {'id': str(vid)})
        episodes = data.get('episodeList')
        if not isinstance(episodes, list):
            episodes = []
        parts = []
        for ep in episodes:
            name = self._safe_name(ep.get('name'))
            nid = str(ep.get('nid') or '')
            if not nid:
                continue
            parts.append(name + '$' + str(vid) + '_' + nid)
        play_url = '#'.join(parts)
        if not data.get('vodName') and not play_url:
            return None
        year = str(data.get('vodYear') or data.get('vodPubdate') or '')[:4]
        return {
            'vod_id': str(vid),
            'vod_name': str(data.get('vodName') or ''),
            'vod_pic': str(data.get('vodPic') or ''),
            'vod_actor': str(data.get('vodActor') or ''),
            'vod_director': str(data.get('vodDirector') or ''),
            'vod_content': self._clean_text(data.get('vodContent') or data.get('vodBlurb') or ''),
            'vod_area': str(data.get('vodArea') or ''),
            'vod_lang': str(data.get('vodLang') or ''),
            'vod_year': year,
            'type_name': str(data.get('typeName') or data.get('vodClass') or ''),
            'vod_remarks': str(data.get('vodRemarks') or data.get('vodVersion') or ''),
            'vod_play_from': '金牌影院' if play_url else '',
            'vod_play_url': play_url,
        }

    def _api_search(self, key, pg):
        # 注意：服务端不接受 type='' 与 sourceCode=''，非空才下发
        params = {
            'keyword': str(key),
            'pageNum': self._to_page(pg),
            'pageSize': PAGE_SIZE,
        }
        data = self._api_call('/anonymous/video/searchByWordPageable', params)
        items = self._map_list(data.get('list'))
        return {
            'list': items,
            'page': int(data.get('pageNum') or params['pageNum']),
            'pagecount': int(data.get('totalPage') or 1),
            'limit': int(data.get('pageSize') or PAGE_SIZE),
            'total': int(data.get('totalCount') or len(items)),
        }

    def _api_play(self, vod_id, nid, referer=None):
        data = self._api_call('/anonymous/v2/video/episode/url',
                              {'clientType': 1, 'id': str(vod_id), 'nid': str(nid)},
                              referer=referer)
        items = data.get('list')
        return items if isinstance(items, list) else []

    @staticmethod
    def _playable(item):
        """JS playItem 的判据：flag 为真或无需登录。实测三条线路服务端均可拉取，
        此判据用于「优先挑选」，不作为「是否可取」的硬门槛。"""
        if not item or not item.get('url'):
            return False
        return item.get('flag') is True or item.get('needLogin') is False

    def _select_play(self, items):
        """线路排序：JS 判定优先的线路排前，其余有直链者按原序兜底。

        旧实现直接取 list[0]，会命中 JS 明确标注为需登录/非优先的线路；
        这里改为「优先 + 兜底」，既忠实移植 JS，也保证不因过滤而丢线路。
        """
        valid = [it for it in items if it and it.get('url')]
        if not valid:
            return []
        preferred = [it for it in valid if self._playable(it)]
        others = [it for it in valid if not self._playable(it)]
        ordered = preferred + others
        result = []
        for idx, it in enumerate(ordered):
            name = str(it.get('resolutionName') or '线路%d' % (idx + 1))
            result.append({'n': name, 'v': str(it.get('url'))})
        return result

    # ------------------------------------------------------------------
    # 六壳接口
    # ------------------------------------------------------------------
    def homeContent(self, filter):
        classes = [
            {'type_id': '1', 'type_name': '电影'},
            {'type_id': '2', 'type_name': '电视剧'},
            {'type_id': '3', 'type_name': '综艺'},
            {'type_id': '4', 'type_name': '动漫'},
            {'type_id': '88', 'type_name': '短剧'},
        ]

        def options(values):
            """把取值列表转成 filters 的 value 结构，首项补「全部」。"""
            items = [('全部', '')]
            for one in values:
                if isinstance(one, tuple):
                    items.append(one)
                else:
                    items.append((one, one))
            return [{'n': n, 'v': val} for n, val in items]

        year_full = ['2026', '2025', '2024', '2023', '2022', '2021', '2020', '2019',
                     '2018', '2017', '2016', '2015', '2014', '2013', '2012', '2011', '2010']
        area_all = ['中国大陆', '中国香港', '中国台湾', '美国', '日本', '韩国',
                    '印度', '泰国', '英国', '法国', '其他']

        # 结构：{分类 type_id: [(filters key, 显示名, 取值列表), ...]}
        spec = {
            '1': [
                ('class', '剧情', ['喜剧', '动作', '爱情', '科幻', '悬疑', '奇幻', '剧情',
                                   '恐怖', '犯罪', '动画', '惊悚', '战争', '冒险', '灾难',
                                   '伦理', '其他']),
                ('area', '地区', area_all),
                ('year', '年份', year_full + [('2009~2000', '2009~2000')]),
                ('lang', '语言', ['国语', '英语', '粤语', '韩语', '日语', '其他']),
            ],
            '2': [
                ('type', '类型', [('国产剧', '14'), ('欧美剧', '15'), ('港台剧', '16'),
                                  ('日韩剧', '62'), ('其他剧', '68')]),
                ('class', '剧情', ['古装', '战争', '喜剧', '家庭', '犯罪', '动作', '奇幻',
                                   '剧情', '历史', '短片', '其他']),
                ('area', '地区', area_all),
                ('year', '年份', year_full),
                ('lang', '语言', ['国语', '英语', '粤语', '韩语', '日语', '泰语', '其他']),
            ],
            '3': [
                ('type', '类型', [('国产综艺', '69'), ('港台综艺', '70'),
                                  ('日韩综艺', '72'), ('欧美综艺', '73')]),
                ('class', '剧情', ['真人秀', '音乐', '脱口秀']),
                ('area', '地区', area_all),
                ('year', '年份', year_full[:10]),
                ('lang', '语言', ['国语', '英语', '粤语', '韩语', '日语', '其他']),
            ],
            '4': [
                ('type', '类型', [('国产动漫', '75'), ('日韩动漫', '76'), ('欧美动漫', '77')]),
                ('class', '剧情', ['喜剧', '科幻', '热血', '冒险', '动作', '运动', '战争', '动画']),
                ('area', '地区', ['中国大陆', '日本', '美国', '其他']),
                ('year', '年份', year_full),
                ('lang', '语言', ['国语', '英语', '日语', '其他']),
            ],
            '88': [
                ('type', '类型', [('喜剧', '100'), ('奇幻', '99'), ('惊悚', '98'),
                                  ('悬疑', '97'), ('古装', '96'), ('爱情', '95'), ('剧情', '94')]),
                ('class', '剧情', ['逆袭', '甜宠', '虐恋', '穿越', '重生', '剧情', '科幻',
                                   '武侠', '爱情', '动作', '战争', '冒险', '其他']),
                ('year', '年份', year_full[:8] + [('更早', '更早')]),
            ],
        }
        filters = {}
        for tid, group in spec.items():
            filters[tid] = [
                {'key': key, 'name': name, 'value': options(values)}
                for key, name, values in group
            ]
        return {'class': classes, 'filters': filters}

    def homeVideoContent(self):
        items = []
        try:
            data = self._api_call('/anonymous/home/hotSearch', {})
            if isinstance(data, list):
                items = self._map_list(data)
        except Exception as exc:
            self._log_err('homeVideoContent hotSearch', exc)
        if not items:
            try:
                items = self._api_search('热门', '1').get('list') or []
            except Exception as exc:
                self._log_err('homeVideoContent 后备搜索', exc)
        return {'list': items, 'parse': 0, 'jx': 0}

    def categoryContent(self, tid, pg, filter, extend):
        page = self._to_page(pg)
        try:
            data = self._api_category(tid, page, extend)
        except Exception as exc:
            self._log_err('categoryContent tid=%s pg=%s' % (tid, page), exc)
            return self._empty_page(page)
        return self._normalize_page(data, page)

    def detailContent(self, ids):
        vid = str(ids[0] if isinstance(ids, (list, tuple)) and ids else ids or '')
        if not vid:
            return {'list': [], 'parse': 0, 'jx': 0}
        try:
            vod = self._api_detail(vid)
        except Exception as exc:
            self._log_err('detailContent id=%s' % vid, exc)
            vod = None
        if not vod:
            return {'list': [], 'parse': 0, 'jx': 0}
        return {'list': [vod], 'parse': 0, 'jx': 0}

    def searchContent(self, key, quick, pg="1"):
        page = self._to_page(pg)
        word = str(key or '').strip()
        if not word:
            return self._empty_page(page)
        try:
            data = self._api_search(word, page)
        except Exception as exc:
            self._log_err('searchContent key=%s pg=%s' % (word, page), exc)
            return self._empty_page(page)
        return self._normalize_page(data, page)

    def playerContent(self, flag, pid, vipFlags):
        header = {
            'User-Agent': self.ua,
            'Referer': self.home_url,
            'Origin': self.home_url.rstrip('/'),
        }
        raw = str(pid or '')
        parts = raw.split('_')
        vod_id = parts[0].strip() if parts else ''
        nid = parts[1].strip() if len(parts) > 1 else ''
        if not vod_id or not nid or not vod_id.isdigit():
            nums = [x for x in raw.split('/') if x.strip().isdigit()]
            if len(nums) >= 2:
                vod_id, nid = nums[-2], nums[-1]
        if not vod_id or not nid:
            return {'url': self.error_url, 'header': header, 'parse': 0, 'jx': 0}
        referer = '%svod/play/%s/sid/%s' % (self.home_url, vod_id, nid)
        try:
            items = self._api_play(vod_id, nid, referer)
        except Exception as exc:
            self._log_err('playerContent id=%s nid=%s' % (vod_id, nid), exc)
            return {'url': self.error_url, 'header': header, 'parse': 0, 'jx': 0}
        selected = self._select_play(items)
        if not selected:
            self._log_err('playerContent id=%s nid=%s 无可用线路' % (vod_id, nid), 'empty list')
            return {'url': self.error_url, 'header': header, 'parse': 0, 'jx': 0}
        # 契约：url 主线保持单字符串（旧壳只认单值）；可播线路优先排首位
        return {
            'parse': 0,
            'url': selected[0]['v'],
            'header': header,
        }

    def liveContent(self, url):
        return ''

    def action(self, action):
        return {}

    def localProxy(self, params):
        return None

    def destroy(self):
        return '正在Destroy'


if __name__ == '__main__':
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

# ---- TVBox 成人分类过滤（自动生成，勿改） ----
_TVBOX_CAT_BLOCK = ["情色", "伦理"]
_TVBOX_CAT_IDS = []
_TVBOX_CAT_VALUES = []
_TVBOX_CAT_TITLES = ["金瓶梅"]

def _tvbox_cat_hit(value):
    text = str(value or "")
    for name in _TVBOX_CAT_BLOCK:
        if name and name in text:
            return True
    return False

def _tvbox_cat_value_hit(value):
    text = str(value or "")
    return any(v and v in text for v in _TVBOX_CAT_VALUES)

def _tvbox_cat_extend_hit(args, kwargs):
    for value in list(args) + list(kwargs.values()):
        if isinstance(value, dict):
            for item in value.values():
                if _tvbox_cat_value_hit(item):
                    return True
    return False

def _tvbox_cat_text(item):
    if not isinstance(item, dict):
        return ""
    return " ".join(str(item.get(k) or "") for k in ("type_name", "vod_class", "class", "category"))

def _tvbox_cat_title_hit(item):
    if not isinstance(item, dict):
        return False
    text = str(item.get("vod_name") or item.get("name") or "")
    for title in _TVBOX_CAT_TITLES:
        if title and title in text:
            return True
    return False

def _tvbox_cat_item_hit(item):
    if not isinstance(item, dict):
        return False
    if _tvbox_cat_title_hit(item):
        return True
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

def _tvbox_cat_strip_filters(obj):
    if isinstance(obj, dict):
        name = obj.get("n") or obj.get("name")
        value = obj.get("v") or obj.get("value")
        if (name and _tvbox_cat_hit(name)) or (value and _tvbox_cat_value_hit(value)):
            return None
        for key in list(obj):
            cleaned = _tvbox_cat_strip_filters(obj[key])
            if cleaned is None:
                obj.pop(key, None)
            else:
                obj[key] = cleaned
    elif isinstance(obj, list):
        obj[:] = [x for x in (_tvbox_cat_strip_filters(i) for i in obj) if x is not None]
    return obj

def _tvbox_install_cat_filter(cls):
    originals = {}
    for name in ("homeContent", "categoryContent", "detailContent", "homeVideoContent", "searchContent"):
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
            payload = _tvbox_cat_strip_filters(payload)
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
            if str(tid) in blocked_ids(self) or _tvbox_cat_extend_hit(a, kw):
                pg = kw.get("pg") or (a[0] if a else 1)
                try:
                    pg = int(pg)
                except Exception:
                    pg = 1
                return {"list": [], "page": pg, "pagecount": 1, "limit": 0, "total": 0}
            return _tvbox_cat_filter_payload(originals["categoryContent"](self, tid, *a, **kw))
        setattr(cls, "categoryContent", category)

    if "detailContent" in originals:
        def detail(self, *a, **kw):
            return _tvbox_cat_filter_payload(originals["detailContent"](self, *a, **kw))
        setattr(cls, "detailContent", detail)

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
