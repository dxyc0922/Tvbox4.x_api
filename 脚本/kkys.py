# -*- coding: utf-8 -*-
import re
import sys
import json
import socket
from urllib.parse import quote, urlparse
from lxml import etree

try:
    import urllib3
    urllib3.disable_warnings()
except Exception:
    pass

sys.path.append('..')
from base.spider import Spider

class Spider(Spider):
	def getName(self): return "可可影视"

	def init(self, extend=""):
		self.host = "https://www.kkys20.com"
		self.image_host = "https://vres.esadj.com"
		self.headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36", "Referer": self.host + "/"}
		self.image_hosts = ["https://vres.esadj.com", "https://103.39.111.180:51050", "https://103.39.111.184:51050", "https://vres.enbymae.com", "https://vres.cyscyy.com"]
		try:
			r = self.fetch("https://vf.esadj.com/vod_pc_static_kkdy/js/rdul.js?ver=123456666", headers=self.headers, timeout=10, verify=False)
			if r is not None and getattr(r, "status_code", 0) == 200 and r.text and "vres." in r.text:
				hs = re.findall(r'"(https?://[^"]+)"', r.text or "")
				hs = [h.rstrip("/") for h in hs if "vres." in h or ":51050" in h]
				if hs:
					seen, uniq = set(), []
					for h in self.image_hosts + hs:
						if h not in seen:
							seen.add(h)
							uniq.append(h)
					self.image_hosts = uniq
					self.image_host = uniq[0]
		except Exception:
			pass
		self._img_ok = {}
		self.categories = [
			{"type_id": "1", "type_name": "电影"},
			{"type_id": "2", "type_name": "连续剧"},
			{"type_id": "3", "type_name": "动漫"},
			{"type_id": "4", "type_name": "综艺"},
			{"type_id": "6", "type_name": "短剧"},
		]
		self.filters = self._build_filters()

	def _build_filters(self):
		types = {
			"1": ["剧情", "喜剧", "动作", "爱情", "恐怖", "惊悚", "犯罪", "科幻", "悬疑", "奇幻", "冒险", "战争", "历史", "古装", "家庭", "传记", "武侠", "歌舞", "短片", "动画", "儿童", "职场"],
			"2": ["剧情", "爱情", "喜剧", "犯罪", "悬疑", "古装", "动作", "家庭", "惊悚", "奇幻", "美剧", "科幻", "历史", "战争", "韩剧", "武侠", "言情", "恐怖", "冒险", "都市", "职场"],
			"3": ["动态漫画", "剧情", "动画", "喜剧", "冒险", "动作", "奇幻", "科幻", "儿童", "搞笑", "爱情", "家庭", "短片", "热血", "益智", "悬疑", "经典", "校园", "Anime", "运动", "亲子", "青春", "恋爱", "武侠", "惊悚"],
			"4": ["纪录", "真人秀", "记录", "脱口秀", "剧情", "历史", "喜剧", "传记", "相声", "节目", "歌舞", "冒险", "运动", "Season", "犯罪", "短片", "搞笑", "晚会"],
			"6": ["王爷太子", "霸道总裁", "屌丝逆袭", "赘婿系列", "重生系列", "穿越短剧", "美女总裁", "娇妻系列", "龙王系列", "都市言情", "逆袭", "甜宠", "虐恋", "穿越", "重生", "剧情", "科幻", "武侠", "爱情", "动作", "战争", "冒险", "其它"],
		}
		areas = {
			"1": [("大陆", "中国大陆"), ("香港", "中国香港"), ("台湾", "中国台湾"), ("美国", "美国"), ("日本", "日本"), ("韩国", "韩国"), ("英国", "英国"), ("法国", "法国"), ("德国", "德国"), ("印度", "印度"), ("泰国", "泰国"), ("丹麦", "丹麦"), ("瑞典", "瑞典"), ("巴西", "巴西"), ("加拿大", "加拿大"), ("俄罗斯", "俄罗斯"), ("意大利", "意大利"), ("比利时", "比利时"), ("爱尔兰", "爱尔兰"), ("西班牙", "西班牙"), ("澳大利亚", "澳大利亚"), ("其他", "其他")],
			"2": [("大陆", "中国大陆"), ("香港", "中国香港"), ("韩国", "韩国"), ("美国", "美国"), ("日本", "日本"), ("法国", "法国"), ("英国", "英国"), ("德国", "德国"), ("台湾", "中国台湾"), ("泰国", "泰国"), ("印度", "印度"), ("其他", "其他")],
			"3": [("日本", "日本"), ("大陆", "中国大陆"), ("台湾", "中国台湾"), ("美国", "美国"), ("香港", "中国香港"), ("韩国", "韩国"), ("英国", "英国"), ("法国", "法国"), ("德国", "德国"), ("印度", "印度"), ("泰国", "泰国"), ("丹麦", "丹麦"), ("瑞典", "瑞典"), ("巴西", "巴西"), ("加拿大", "加拿大"), ("俄罗斯", "俄罗斯"), ("意大利", "意大利"), ("比利时", "比利时"), ("爱尔兰", "爱尔兰"), ("西班牙", "西班牙"), ("澳大利亚", "澳大利亚"), ("其他", "其他")],
			"4": [("大陆", "中国大陆"), ("香港", "中国香港"), ("台湾", "中国台湾"), ("美国", "美国"), ("日本", "日本"), ("韩国", "韩国"), ("其他", "其他")],
		}
		langs = ["国语", "粤语", "英语", "日语", "韩语", "法语", "其他"]
		years = [("2026", "2026"), ("2025", "2025"), ("2024", "2024"), ("2023", "2023"), ("2022", "2022"), ("2021", "2021"), ("2020", "2020"), ("10年代", "2010_2019"), ("00年代", "2000_2009"), ("90年代", "1990_1999"), ("80年代", "1980_1989"), ("更早", "0_1979")]
		sorts = {"1": [("综合", "1"), ("最新", "2"), ("最热", "3"), ("评分", "4")], "2": [("综合", "1"), ("最新", "2"), ("最热", "3"), ("评分", "4")], "3": [("综合", "1"), ("最新", "2"), ("最热", "3"), ("评分", "4")], "4": [("综合", "1"), ("最新", "2"), ("最热", "3"), ("评分", "4")], "6": [("综合", "1"), ("最新", "2"), ("最热", "3")]}
		result = {}
		for c in self.categories:
			tid = c["type_id"]
			items = [{"key": "type", "name": "类型", "value": [{"n": "全部", "v": ""}] + [{"n": t, "v": t} for t in types.get(tid, [])]}]
			if tid != "6":
				items += [
					{"key": "area", "name": "地区", "value": [{"n": "全部", "v": ""}] + [{"n": n, "v": v} for n, v in areas.get(tid, [])]},
					{"key": "lang", "name": "语言", "value": [{"n": "全部", "v": ""}] + [{"n": l, "v": l} for l in langs]},
					{"key": "year", "name": "年份", "value": [{"n": "全部", "v": ""}] + [{"n": n, "v": v} for n, v in years]},
				]
			items.append({"key": "sort", "name": "排序", "value": [{"n": n, "v": v} for n, v in sorts.get(tid, sorts["1"])]})
			result[tid] = items
		return result

	def _get(self, url):
		try:
			r = self.fetch(url, headers=self.headers, timeout=15, verify=False)
			r.encoding = "utf-8"  # 站点固定 UTF-8;apparent_encoding 探测很慢且多余
			return r.text
		except Exception:
			return None

	def _fix(self, u):
		if not u: return ""
		if u.startswith("//"): return "https:" + u
		if u.startswith("/"): return self.host + u
		return u

	def _pic(self, u):
		if not u: return ""
		u = str(u).strip()
		if not u or "logo_placeholder" in u.lower(): return ""
		if u.startswith("//"): u = "https:" + u
		if u.startswith("http"):
			try:
				host = (urlparse(u).hostname or "").lower()
				if "vres." in host or ":51050" in u:
					return self._img(u)
			except Exception:
				pass
			return u
		if u.startswith("/"):
			return self._img(self.image_host + u)
		return self._img(self.image_host + "/" + u.lstrip("/"))

	def _img_ok_host(self, host_url):
		try:
			if host_url in self._img_ok:
				return self._img_ok[host_url]
			host = urlparse(host_url).hostname or ""
			if not host:
				return False
			try:
				ips = socket.gethostbyname_ex(host)[2] or []
			except Exception:
				self._img_ok[host_url] = True
				return True
			if not ips:
				self._img_ok[host_url] = True
				return True
			ok = any(ip and not ip.startswith("127.") for ip in ips)
			self._img_ok[host_url] = ok
			return ok
		except Exception:
			return True

	def _img(self, url):
		try:
			path = urlparse(url).path or ""
			if not path:
				return url
			for h in (getattr(self, "image_hosts", None) or [getattr(self, "image_host", "")]):
				try:
					if not h:
						continue
					if not self._img_ok_host(h):
						continue
					return h.rstrip("/") + path
				except Exception:
					continue
			return url
		except Exception:
			return url

	def _html(self, content):
		# Chaquopy(UCS-4)下 etree.HTML(str) 遇数学字母等增补平面字符会报
		# "encoding not supported USC4 little endian",统一走 bytes 路径
		if not content: return None
		return etree.HTML(content.encode('utf-8'))

	def _playable(self, url):
		# 播放页是否内嵌可直接播放的 m3u8/mp4(否则为 APP 专属线路)。
		# 光有 URL 不够——部分 CDN(如 vip.ffzy-plays.com)会 403,需带播放器同款 headers 实测出流
		h = self._get(url)
		if not h: return False
		m = re.search(r'playSource\s*=\s*\{[^}]*?src:\s*"([^"]+)"', h) or \
			re.search(r'https?://[^\s"\'<>]+\.(?:m3u8|mp4|flv|mkv|webm)[^\s"\'<>]*', h)
		if not m: return False
		u = self._fix(m.group(1))
		header = {"User-Agent": self.headers["User-Agent"], "Referer": self._referer(u)}
		try:
			r = self.fetch(u, headers=header, timeout=8, verify=False, stream=True)
			head = r.raw.read(16).decode('utf-8', 'ignore').lstrip().lower()
			r.close()
			return r.status_code == 200 and bool(head) and not head.startswith('<')
		except Exception:
			return False

	def _referer(self, url):
		# 统一使用站点标准 host 作为 Referer:
		# 实测该 CDN 对 m3u8/ts 均接受 host 根地址;精确 m3u8 地址反而
		# 在部分线路(ts 分片)触发防盗链返回 3 字节 "OK\n"
		return self.host + "/"

	def _play_lines(self, tree):
		# 详情页“切换线路”与“选集播放”通过索引一一对应,这里成对提取。
		sources = []
		for a in tree.xpath('//div[contains(@class,"source-list-box-main")]//a[contains(@class,"source-item")]'):
			name = "".join(a.xpath('.//span[contains(@class,"source-item-label")]//text()')).strip()
			if name:
				sources.append(name)
		lines = []
		for li in tree.xpath('//div[contains(@class,"episode-list-box-main")]/div[contains(@class,"episode-list")]'):
			eps = [f'{"".join(a.xpath(".//text()")).strip() or "播放"}${self._fix(a.get("href", ""))}' for a in li.xpath('.//a[contains(@href,"/play/")]')]
			if eps:
				lines.append(eps)
		if not lines:
			return []
		if not sources:
			sources = [f"线路{i + 1}" for i in range(len(lines))]
		while len(lines) > len(sources):
			sources.append(f"线路{len(sources) + 1}")
		pairs = list(zip(sources[:len(lines)], lines))
		return [(name, eps) for name, eps in pairs if "4k" not in name.lower()]

	def _parse_list(self, html):
		if not html: return []
		tree = self._html(html)
		if tree is None: return []
		out, seen = [], set()
		for a in tree.xpath('//div[contains(@class,"module-item")]//a[contains(@class,"v-item")]'):
			href = a.get("href", "")
			m = re.search(r'/detail/(\d+)\.html', href)
			if not m or m.group(1) in seen: continue
			seen.add(m.group(1))
			name = "".join(a.xpath('.//div[contains(@class,"v-item-title")][not(@style)]//text()')).strip()
			if not name: continue
			pic = (a.xpath('.//img[not(contains(@data-original,"logo_placeholder"))]/@data-original') or [""])[0]
			rem = "".join(a.xpath('.//div[contains(@class,"v-item-bottom")]//text()')).strip()
			out.append({"vod_id": m.group(1), "vod_name": name, "vod_pic": self._pic(pic), "vod_remarks": rem})
		return out

	def homeContent(self, filter):
		return {"class": self.categories, "list": self._parse_list(self._get(self.host + "/")), "filters": self.filters}

	def homeVideoContent(self):
		return {"list": self._parse_list(self._get(self.host + "/"))}

	def categoryContent(self, tid, pg, filter, extend):
		extend = extend or {}
		typ = quote(str(extend.get("type", "")))
		area = quote(str(extend.get("area", "")))
		lang = quote(str(extend.get("lang", "")))
		year = quote(str(extend.get("year", "")))
		sort = str(extend.get("sort", "3") or "3")
		try:
			page = int(pg or 1)
		except (TypeError, ValueError):
			page = 1
		html = self._get(f"{self.host}/show/{tid}-{typ}-{area}-{lang}-{year}-{sort}-{page}.html")
		items = self._parse_list(html)
		pagecount = page + 1 if html and "page-item-next" in html else page
		return {"page": page, "pagecount": pagecount, "limit": len(items), "total": len(items), "list": items}

	def _names(self, txt):
		txt = re.sub(r'\s*/\s*', '/', txt)
		return re.sub(r'\s+', ' ', txt).strip(' /')

	def detailContent(self, ids):
		vid = ids[0]
		html = self._get(f"{self.host}/detail/{vid}.html")
		result = {"list": []}
		if not html: return result
		tree = self._html(html)
		if tree is None: return result
		# 站点用 CSS 隐藏奇数位 strong(水印),可见标题为偶数位;无水印时退化为 strong[1]
		name = "".join(tree.xpath('//div[contains(@class,"detail-title")]//strong[position() mod 2 = 0]/text()')).strip()
		if not name: name = "".join(tree.xpath('//div[contains(@class,"detail-title")]//strong[1]/text()')).strip()
		pic = (tree.xpath('//div[contains(@class,"detail-pic")]//img[not(contains(@data-original,"logo_placeholder"))]/@data-original') or [""])[0]
		desc = "".join(tree.xpath('//div[contains(@class,"detail-desc")]//text()')).strip()
		vod = {"vod_id": vid, "vod_name": name, "vod_pic": self._pic(pic), "vod_content": desc}
		rows = {}
		for r in tree.xpath('//div[contains(@class,"detail-info-row")]'):
			k = "".join(r.xpath('.//*[contains(@class,"detail-info-row-side")]//text()')).strip().rstrip(":")
			v = "".join(r.xpath('.//*[contains(@class,"detail-info-row-main")]//text()')).strip()
			if k and v: rows[k] = v
		if "导演" in rows: vod["vod_director"] = self._names(rows["导演"])
		if "演员" in rows: vod["vod_actor"] = self._names(rows["演员"])
		if "首映" in rows:
			ym = re.search(r'(19|20)\d{2}', rows["首映"])
			if ym: vod["vod_year"] = ym.group(0)
		if "备注" in rows: vod["vod_remarks"] = rows["备注"]
		# detail-tags 形如 [年份, 地区, 类型...]
		tags = ["".join(a.xpath('.//text()')).strip() for a in tree.xpath('//a[contains(@class,"detail-tags-item")]')]
		tags = [t for t in tags if t]
		if tags:
			ym = re.search(r'(19|20)\d{2}', tags[0])
			if "vod_year" not in vod and ym: vod["vod_year"] = ym.group(0)
			if len(tags) > 1: vod["vod_area"] = tags[1]
			if len(tags) > 2: vod["vod_type"] = "/".join(tags[2:])
		lines = self._play_lines(tree)
		if not lines: return result
		# 只探测少量线路的首集;非直连线路仍保留给 App 手动切换,不放过多网络请求。
		if not self._playable(lines[0][1][0].split('$', 1)[1]):
			for i in range(1, min(len(lines), 8)):
				if self._playable(lines[i][1][0].split('$', 1)[1]):
					lines.insert(0, lines.pop(i))
					break
		vod["vod_play_from"] = "$$$".join(name for name, _ in lines)
		vod["vod_play_url"] = "$$$".join("#".join(eps) for _, eps in lines)
		result["list"].append(vod)
		return result

	def searchContent(self, key, quick, pg="1"):
		k = quote(key)
		items = []
		h = self._get(f"{self.host}/search?k={k}")
		m = re.search(r'name="t"\s+value="([^"]+)"', h or "")
		if m:
			url = f"{self.host}/search?k={k}&t={quote(m.group(1))}"
			if pg and pg != "1": url += f"&page={pg}"
			h2 = self._get(url)
			if h2:
				tree = self._html(h2)
				if tree is not None:
					for a in tree.xpath('//a[contains(@class,"search-result-item")]'):
						m2 = re.search(r'/detail/(\d+)\.html', a.get("href", ""))
						if not m2: continue
						name = "".join(a.xpath('.//*[contains(@class,"title")]//text()')).strip()
						if not name: continue
						pic = (a.xpath('.//img[not(contains(@data-original,"logo_placeholder"))]/@data-original') or [""])[0]
						items.append({"vod_id": m2.group(1), "vod_name": name, "vod_pic": self._pic(pic)})
		return {"list": items, "page": int(pg or 1)}

	def playerContent(self, flag, id, vipFlags):
		url = self._fix(id)
		play = ""
		html = self._get(url)
		if html:
			for pat in [r'playSource\s*=\s*\{[^}]*?src:\s*"([^"]+)"',
						r'(https?://[^\s"\'<>]+\.m3u8[^\s"\'<>]*)',
						r'(https?://[^\s"\'<>]+\.(?:mp4|flv|mkv|webm)[^\s"\'<>]*)']:
				m = re.search(pat, html)
				if m:
					play = m.group(1)
					break
		play = self._fix(play)
		if not play:
			return {"parse": 1, "url": url, "header": json.dumps(self.headers)}
		header = {"User-Agent": self.headers["User-Agent"]}
		header["Referer"] = self._referer(play)
		return {"parse": 0, "url": play, "header": json.dumps(header)}

	def isVideoFormat(self, url): return ".m3u8" in url or ".mp4" in url

	def manualVideoCheck(self): return False

	def localProxy(self, param): return None

	def destroy(self): return None



# ---- TVBox 本地线路过滤（自动生成，勿改） ----
_TVBOX_DROP_LINES = ["FF线路", "HN线路", "IK线路", "LZ线路", "SB线路", "SLL线路", "WJ线路", "XL线路", "大陆专用", "蓝光1"]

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
