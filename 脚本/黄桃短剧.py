#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ============================================================
# TVBox Python 爬虫 · 黄桃短剧 (huangtao) —— 海报修复版
# 兼容: TVBox / 影视仓 / FongMi / WebHomeTV / PeekPro
# 零第三方依赖
# ============================================================
# 【站点结构】SSR HTML 列表页 + 两条 JSON 接口
#   列表:  /ai-duanju/  /ai-manju/  /ai-mogai/  /ai-meinv/  分页 /<slug>/<page>/
#   详情:  /drama/<id>/             （h1 + og:image + og:description）
#   选集:  GET  /videos/<id>/episodes                 → data.eps[].n / videoId
#   取址:  POST /api/videos/<id>/episodes/<n>/playback → data.streams.main
#   搜索:  /search/?q=<kw>&page=<n>
# 【反爬】无 PoW、无响应加密。两道轻量手段：
#   1) 播放地址是带 auth_key 的签名 m3u8（约 2h 有效），必须现取现用，不能缓存 URL。
#   2) 取址接口要求 POST + JSON body，且 SSE 校验 manifest_method=GET；
#      响应里 cdn.authKey/authValue（x-cdn-auth: <32hex>）在 CDN 侧收紧时会用到。
#
# 【海报为什么加载不出来 —— 本次修复的核心】
#   原注释写的"pic.drleao.cn 的签名图直接可出图"是错的。那个地址取回来的
#   不是图片：Content-Type 是 binary/octet-stream，首字节随机、熵≈8.0、
#   长度恒为 16 的倍数 —— 是 AES-128-CBC 密文。同一套 CDN（与 91短剧 同源）
#   在前端用固定 key/iv 现解：
#     key = f5d965df75336270   iv = 97b60394abc2fbe1   mode=CBC  padding=NoPadding
#   解出来才是 JPEG（ffd8ff…，尾部带 PKCS7）。播放器不会解密，把密文当图渲染，
#   于是整页海报全白。
#   修法：vod_pic 一律指向本脚本 localProxy(
#         <壳代理前缀>&type=img&url=<quote 后的原地址>)，由 localProxy 现拉现解、
#         去 PKCS7、按魔数判 mime 返回明文图，带内存 + 磁盘缓存与列表预热。
# ============================================================
import sys
try:
    from base.spider import Spider as _BaseSpider
except Exception:
    _BaseSpider = object

import re
import os
import json
import base64
import hashlib
import html as _html
import tempfile
import threading
import time
import ssl
import urllib.request
import urllib.parse
import http.cookiejar

try:
    from Crypto.Cipher import AES as _PAES
except Exception:
    _PAES = None

NAME = "黄桃短剧"
HOST = "https://4fa6.bl30y42q.cc"
UA = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")
TIMEOUT = 20
PAGE_SIZE = 22
AES_KEY = b"a9yX32LpQvUt7wBc"   # /api 的 cipher 响应（本脚本未用到，留作兼容）
AES_IV = b"N7cPk2Bv38hWqFzM"
IMG_KEY = b"f5d965df75336270"
IMG_IV = b"97b60394abc2fbe1"
IMG_TIMEOUT = 20
# 1x1 透明 PNG，解密/下载失败时兜底，避免播放器画裂图
PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
IMG_CACHE_MAX = 60
IMG_DISK_MAX = 240
PROXY_FALLBACK_PORT = 9978
SEARCH_PAGE_SIZE = 11
CATS = [
    ("duanju", "短剧", "/ai-duanju/"),
    ("manju", "漫剧", "/ai-manju/"),
    ("mogai", "魔改", "/ai-mogai/"),
    ("meinv", "美女", "/ai-meinv/"),
]

try:
    _CTX = ssl.create_default_context()
    _CTX.check_hostname = False
    _CTX.verify_mode = ssl.CERT_NONE
except Exception:
    _CTX = None


# ============================================================
# AES-128 CBC
#   有 pycryptodome 走 C 实现；没有走内置 T-table（≈0.8 MB/s，
#   一张 140KB 封面约 0.16s，是原逐字节实现的 20 倍速）
# ============================================================
def _rotl8(x, n):
    return ((x << n) | (x >> (8 - n))) & 0xFF


def _mk_tables():
    sbox, inv = [0] * 256, [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if (p & 0x80) else 0)
        q ^= (q << 1) & 0xFF
        q ^= (q << 2) & 0xFF
        q ^= (q << 4) & 0xFF
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ _rotl8(q, 1) ^ _rotl8(q, 2) ^ _rotl8(q, 3) ^ _rotl8(q, 4)
        sbox[p] = x ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    for i, v in enumerate(sbox):
        inv[v] = i
    return sbox, inv


_S, _I = _mk_tables()
_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        b >>= 1
        a = ((a << 1) ^ 0x11B) & 0xFF if a & 0x80 else (a << 1) & 0xFF
    return r & 0xFF


def _mk_dec_tables():
    """逆列混淆 T 表：T[k] 的第 r 字节 = M[r][k]·S^-1[x]"""
    base = (14, 9, 13, 11)
    out = []
    for k in range(4):
        co = base[k:] + base[:k]
        tbl = [0] * 256
        for x in range(256):
            s = _I[x]
            tbl[x] = (_mul(s, co[0]) << 24) | (_mul(s, co[1]) << 16) | \
                     (_mul(s, co[2]) << 8) | _mul(s, co[3])
        out.append(tuple(tbl))
    return tuple(out)


_T0, _T1, _T2, _T3 = _mk_dec_tables()


def _invmc(x):
    a0, a1, a2, a3 = (x >> 24) & 255, (x >> 16) & 255, (x >> 8) & 255, x & 255
    m = _mul
    return ((m(a0, 14) ^ m(a1, 11) ^ m(a2, 13) ^ m(a3, 9)) << 24) | \
           ((m(a0, 9) ^ m(a1, 14) ^ m(a2, 11) ^ m(a3, 13)) << 16) | \
           ((m(a0, 13) ^ m(a1, 9) ^ m(a2, 14) ^ m(a3, 11)) << 8) | \
            (m(a0, 11) ^ m(a1, 13) ^ m(a2, 9) ^ m(a3, 14))


def _expand(key):
    w = [list(key[i * 4:i * 4 + 4]) for i in range(4)]
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = t[1:] + t[:1]
            t = [_S[b] for b in t]
            t[0] ^= _RCON[i // 4 - 1]
        w.append([w[i - 4][j] ^ t[j] for j in range(4)])
    return w


def _round_keys(key):
    """等价逆密码轮密钥：首尾轮原样，中间 9 轮先过 InvMixColumns"""
    w = _expand(key)
    rk = [[(w[4 * r + c][0] << 24) | (w[4 * r + c][1] << 16) |
           (w[4 * r + c][2] << 8) | w[4 * r + c][3] for c in range(4)]
          for r in range(11)]
    dk = [rk[10]]
    for r in range(9, 0, -1):
        dk.append([_invmc(x) for x in rk[r]])
    dk.append(rk[0])
    return dk


def _dec_block(blk, dk):
    s0 = (blk[0] << 24) | (blk[1] << 16) | (blk[2] << 8) | blk[3]
    s1 = (blk[4] << 24) | (blk[5] << 16) | (blk[6] << 8) | blk[7]
    s2 = (blk[8] << 24) | (blk[9] << 16) | (blk[10] << 8) | blk[11]
    s3 = (blk[12] << 24) | (blk[13] << 16) | (blk[14] << 8) | blk[15]
    T0, T1, T2, T3, I = _T0, _T1, _T2, _T3, _I
    k = dk[0]
    s0 ^= k[0]; s1 ^= k[1]; s2 ^= k[2]; s3 ^= k[3]
    for i in range(1, 10):
        k = dk[i]
        t0 = T0[s0 >> 24] ^ T3[(s3 >> 16) & 255] ^ T2[(s2 >> 8) & 255] ^ T1[s1 & 255] ^ k[0]
        t1 = T0[s1 >> 24] ^ T3[(s0 >> 16) & 255] ^ T2[(s3 >> 8) & 255] ^ T1[s2 & 255] ^ k[1]
        t2 = T0[s2 >> 24] ^ T3[(s1 >> 16) & 255] ^ T2[(s0 >> 8) & 255] ^ T1[s3 & 255] ^ k[2]
        t3 = T0[s3 >> 24] ^ T3[(s2 >> 16) & 255] ^ T2[(s1 >> 8) & 255] ^ T1[s0 & 255] ^ k[3]
        s0, s1, s2, s3 = t0, t1, t2, t3
    k = dk[10]
    o0 = ((I[s0 >> 24] << 24) | (I[(s3 >> 16) & 255] << 16) |
          (I[(s2 >> 8) & 255] << 8) | I[s1 & 255]) ^ k[0]
    o1 = ((I[s1 >> 24] << 24) | (I[(s0 >> 16) & 255] << 16) |
          (I[(s3 >> 8) & 255] << 8) | I[s2 & 255]) ^ k[1]
    o2 = ((I[s2 >> 24] << 24) | (I[(s1 >> 16) & 255] << 16) |
          (I[(s0 >> 8) & 255] << 8) | I[s3 & 255]) ^ k[2]
    o3 = ((I[s3 >> 24] << 24) | (I[(s2 >> 16) & 255] << 16) |
          (I[(s1 >> 8) & 255] << 8) | I[s0 & 255]) ^ k[3]
    return (o0 << 96) | (o1 << 64) | (o2 << 32) | o3


def _py_cbc_dec(raw, key, iv):
    if not raw or len(raw) % 16:
        return b""
    dk = _round_keys(key)
    prev = int.from_bytes(iv, "big")
    out = bytearray()
    dec = _dec_block
    for i in range(0, len(raw), 16):
        blk = raw[i:i + 16]
        out += (dec(blk, dk) ^ prev).to_bytes(16, "big")
        prev = int.from_bytes(blk, "big")
    return bytes(out)


def _cbc_decrypt(raw, key=AES_KEY, iv=AES_IV):
    """AES-128-CBC 解密，返回带 PKCS7 填充的明文"""
    if not raw or len(raw) % 16:
        return b""
    if _PAES is not None:
        try:
            return _PAES.new(key, _PAES.MODE_CBC, iv).decrypt(raw)
        except Exception:
            pass
    return _py_cbc_dec(raw, key, iv)


def _strip_pad(data):
    if not data:
        return data
    pad = data[-1]
    if 1 <= pad <= 16 and data.endswith(bytes([pad]) * pad):
        return data[:-pad]
    return data


def _decrypt_payload(b64txt):
    try:
        obj = json.loads(_strip_pad(_cbc_decrypt(base64.b64decode(b64txt))).decode("utf-8", "replace"))
    except Exception:
        return None
    if isinstance(obj, dict) and isinstance(obj.get("data"), (dict, list)):
        return obj["data"]
    return obj




def _img_mime(b):
    if not b:
        return ""
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    if b[4:8] == b"ftyp":
        return "image/avif" if b[8:12] in (b"avif", b"avis") else "image/heic"
    if b[:2] == b"\xff\xd8":
        return "image/jpeg"
    return ""


_IMG_MEM = {}
_IMG_MEM_ORDER = []
_disk_dir = None


def _cache_key(url):
    try:
        return hashlib.md5(url.encode("utf-8")).hexdigest()
    except Exception:
        return ""


def _disk_path(url):
    global _disk_dir
    if _disk_dir is None:
        base = None
        for cand in (tempfile.gettempdir(), "/tmp", os.path.expanduser("~")):
            try:
                if cand and os.path.isdir(cand):
                    base = os.path.join(cand, "dju91img")
                    os.makedirs(base, exist_ok=True)
                    _disk_dir = base
                    break
            except Exception:
                continue
        if _disk_dir is None:
            _disk_dir = ""
    if not _disk_dir:
        return ""
    k = _cache_key(url)
    return os.path.join(_disk_dir, k) if k else ""


def _cache_get(url):
    if url in _IMG_MEM:
        return _IMG_MEM[url]
    p = _disk_path(url)
    if p and os.path.isfile(p):
        try:
            with open(p, "rb") as f:
                b = f.read()
            if _img_mime(b):
                _cache_put(url, b, persist=False)
                return b
        except Exception:
            pass
    return None


def _cache_put(url, data, persist=True):
    if not data:
        return
    _IMG_MEM[url] = data
    _IMG_MEM_ORDER.append(url)
    while len(_IMG_MEM_ORDER) > IMG_CACHE_MAX:
        old = _IMG_MEM_ORDER.pop(0)
        _IMG_MEM.pop(old, None)
    if not persist:
        return
    p = _disk_path(url)
    if not p:
        return
    try:
        if _disk_dir and len(os.listdir(_disk_dir)) > IMG_DISK_MAX:
            _disk_prune()
        with open(p, "wb") as f:
            f.write(data)
    except Exception:
        pass


def _disk_prune():
    """缓存目录超量时删掉最旧的一半，避免长期占用手机空间"""
    try:
        d = _disk_dir
        if not d:
            return
        items = []
        for fn in os.listdir(d):
            fp = os.path.join(d, fn)
            try:
                items.append((os.path.getmtime(fp), fp))
            except Exception:
                continue
        items.sort()
        for _, fp in items[:max(1, len(items) // 2)]:
            try:
                os.remove(fp)
            except Exception:
                pass
    except Exception:
        pass


IMG_HOSTS = ("pic.drleao.cn", "images.09116.com")


def _mirror_urls(url):
    """主地址 → 去签名 → 换图床域名，逐级兜底（auth_key 过期/单域名故障都能过）"""
    out = [url]
    bare = url.split("?", 1)[0]
    if bare != url:
        out.append(bare)
    m = re.match(r"https?://([^/]+)(/.*)$", bare)
    if m:
        for h in IMG_HOSTS:
            if h != m.group(1):
                u = "https://" + h + m.group(2)
                if u not in out:
                    out.append(u)
    return out


def _decode_img(url):
    """取图 → 已是明文直接返回；否则 AES-128-CBC(IMG_KEY/IMG_IV) 解密去 padding"""
    last = b""
    for cand in _mirror_urls(url):
        try:
            data = _fetch_img(cand)
        except Exception:
            continue
        if not data:
            continue
        last = data
        mime = _img_mime(data)
        if mime:
            return mime, data
        pt = _strip_pad(_cbc_decrypt(data, IMG_KEY, IMG_IV))
        mime = _img_mime(pt)
        if mime:
            return mime, pt
    return "", b""


_INFLIGHT = {}
_IMG_LOCK = threading.Lock()


def _pull_once(url):
    """同一张图只解一次：预热线程与 localProxy 并发时后来者等前一个结果"""
    hit = _cache_get(url)
    if hit:
        return hit
    with _IMG_LOCK:
        ev = _INFLIGHT.get(url)
        leader = ev is None
        if leader:
            ev = threading.Event()
            _INFLIGHT[url] = ev
    if not leader:
        ev.wait(IMG_TIMEOUT + 5)
        return _cache_get(url)
    try:
        mime, data = _decode_img(url)
        if data:
            _cache_put(url, data)
        return data
    except Exception:
        return None
    finally:
        with _IMG_LOCK:
            _INFLIGHT.pop(url, None)
        ev.set()


def _warm(url):
    """后台预热一张封面：下载 + 解密 → 进缓存，播放器再要就 0 耗时"""
    try:
        if url in _IMG_MEM or _cache_get(url):
            return
        mime, data = _decode_img(url)
        if data:
            _cache_put(url, data)
    except Exception:
        pass




def _qs_get(s, key):
    m = re.search(r"(?:^|[?&])" + re.escape(key) + r"=([^&;]+)", s or "")
    if not m:
        return ""
    v = m.group(1)
    if "%" in v:
        try:
            v = urllib.parse.unquote(v)
        except Exception:
            pass
    return v.strip()


def _pget(param, key):
    if param is None:
        return ""
    if isinstance(param, (bytes, bytearray)):
        try:
            param = param.decode("utf-8", "ignore")
        except Exception:
            return ""
    if hasattr(param, "get"):
        try:
            v = param.get(key)
        except Exception:
            return ""
        if isinstance(v, (list, tuple)):
            return _pget(list(v), key)
        if isinstance(v, (bytes, bytearray)):
            v = v.decode("utf-8", "ignore")
        return v.strip() if isinstance(v, str) else ""
    if isinstance(param, (list, tuple)):
        segs = [str(x).strip() for x in param if x is not None and str(x).strip()]
        return _qs_get("&".join(segs), key)
    s = str(param).strip()
    if s.startswith("{"):
        try:
            return _pget(json.loads(s), key)
        except Exception:
            return ""
    return _qs_get(s, key)




def _fetch_img(url, headers=None, timeout=IMG_TIMEOUT):
    kw = {"timeout": timeout}
    if url.startswith("https") and _CTX is not None:
        kw["context"] = _CTX
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA,
                                                          "Accept": "image/*,*/*;q=0.8"})
    with urllib.request.urlopen(req, **kw) as r:
        return r.read()


def _headers(extra=None, ref=None):
    h = {"User-Agent": UA,
         "Accept": "text/html,application/json,*/*",
         "Accept-Language": "zh-CN,zh;q=0.9",
         "Referer": ref or (HOST + "/")}
    if extra:
        h.update(extra)
    return h


def _open(req, timeout=TIMEOUT, opener=None):
    if opener is not None:
        return opener.open(req, timeout=timeout)
    kw = {"timeout": timeout}
    if _CTX is not None:
        kw["context"] = _CTX
    return urllib.request.urlopen(req, **kw)


def _get(path, timeout=TIMEOUT, retry=2, ref=None):
    url = path if path.startswith("http") else HOST + path
    last = None
    for _ in range(retry + 1):
        try:
            req = urllib.request.Request(url, headers=_headers(ref=ref))
            with _open(req, timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
            time.sleep(0.6)
    raise last


def _post_json(path, body=None, timeout=TIMEOUT, retry=2, ref=None):
    url = path if path.startswith("http") else HOST + path
    data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
    last = None
    for _ in range(retry + 1):
        try:
            req = urllib.request.Request(
                url, data=data, method="POST",
                headers=_headers({"Content-Type": "application/json",
                                  "Accept": "application/json"}, ref=ref))
            with _open(req, timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            last = e
            time.sleep(0.6)
    raise last


def _clean(s):
    return _html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _fix_pic(p):
    p = (p or "").strip()
    if p.startswith("//"):
        return "https:" + p
    if p.startswith("/"):
        return HOST + p
    return p


def _parse_cards(html, limit=80):
    """列表页：<article class="drama-card"> 里取 id / 标题 / 封面 / 附加信息"""
    out = []
    for blk in re.findall(r'<article class="drama-card">(.*?)</article>', html, re.S):
        m = re.search(r'href="/drama/(\d+)/"', blk)
        if not m:
            continue
        vid = m.group(1)
        nm = re.search(r'data-track-item-name="([^"]*)"', blk)
        if not nm:
            nm = re.search(r"<h3>(.*?)</h3>", blk, re.S)
        name = _clean(nm.group(1)) if nm else vid
        pic = ""
        mp = re.search(r'data-src="([^"]+)"', blk) or re.search(r'<img[^>]+src="(https?://[^"]+)"', blk)
        if mp:
            pic = _fix_pic(mp.group(1))
        remark = ""
        mr = re.search(r"<p>(.*?)</p>", blk, re.S)
        if mr:
            remark = _clean(mr.group(1))
        if not remark:
            ms = re.search(r'card-score[^>]*>.*?</svg>\s*([\d.]+)', blk, re.S)
            if ms:
                remark = ms.group(1) + " 分"
        out.append({"vod_id": vid, "vod_name": name,
                    "vod_pic": pic, "vod_remarks": remark[:60]})
        if len(out) >= limit:
            break
    return out


def _total_pages(html, cur):
    m = re.search(r"共\s*(\d+)\s*页", html)
    if m:
        try:
            return max(1, min(int(m.group(1)), 2000))
        except Exception:
            pass
    n = html.count('class="drama-card"')
    return cur + 1 if n >= 10 else max(1, cur)


def _cat(path, lid):
    for cid, name, base in CATS:
        if cid == lid or name == lid:
            return base
    return path or CATS[0][2]


class Spider(_BaseSpider):

    def __init__(self):
        self._home_ts = 0.0
        self._home = None
        self._detail_cache = {}
        self._pbase = ""
        self._paddr = ""

    # ---------- 壳接口 ----------
    def init(self, extend=""):
        ext = (extend or "").strip()
        self._pbase = ""
        try:
            if ext.startswith("{"):
                cfg = json.loads(ext)
                if isinstance(cfg, dict) and cfg.get("proxy"):
                    self._pbase = str(cfg["proxy"]).rstrip("&").rstrip("?")
            else:
                m = re.search(r"(\d{2,5})", ext)
                if m:
                    port = int(m.group(1))
                    if 1024 < port < 65536:
                        self._paddr = "http://127.0.0.1:%d" % port
        except Exception:
            pass
        return

    # ---------- 海报代理 ----------
    def _proxy_base(self):
        if self._pbase:
            return self._pbase
        base = ""
        try:
            fn = getattr(self, "getProxyUrl", None)
            if callable(fn):
                base = fn() or ""
        except Exception:
            base = ""
        if not base or "://" not in base:
            base = (self._paddr or "http://127.0.0.1:%d" % PROXY_FALLBACK_PORT) + "/proxy?do=py"
        self._pbase = base.rstrip("&").rstrip("?")
        return self._pbase

    def _pic(self, url):
        u = (url or "").strip()
        if not u:
            return ""
        if u.startswith("//"):
            u = "https:" + u
        elif u.startswith("/"):
            u = HOST + u
        if not u.startswith("http"):
            return ""
        return "%s&type=img&url=%s" % (self._proxy_base(),
                                       urllib.parse.quote(u, safe=""))

    def _wrap(self, items):
        for it in items or []:
            it["vod_pic"] = self._pic(it.get("vod_pic"))
        return items or []

    def _prefetch(self, pics, limit=10):
        todo = []
        for u in (pics or [])[:limit]:
            if isinstance(u, str) and u.startswith("http") and u not in _IMG_MEM:
                todo.append(u)
        if not todo:
            return

        def one(u):
            try:
                if _cache_get(u):
                    return
                _pull_once(u)
            except Exception:
                pass

        def run():
            for i in range(0, len(todo), 4):
                ths = []
                for u in todo[i:i + 4]:
                    try:
                        t = threading.Thread(target=one, args=(u,))
                        t.daemon = True
                        t.start()
                        ths.append(t)
                    except Exception:
                        one(u)
                for t in ths:
                    try:
                        t.join(IMG_TIMEOUT + 5)
                    except Exception:
                        pass

        try:
            t = threading.Thread(target=run)
            t.daemon = True
            t.start()
        except Exception:
            pass

    def localProxy(self, param):
        typ = _pget(param, "type")
        if typ and typ != "img":
            return [404, "text/plain; charset=utf-8", b"not found"]
        url = _pget(param, "url")
        if not url.startswith("http"):
            return [404, "text/plain; charset=utf-8", b"bad url"]
        hit = _cache_get(url)
        if hit:
            return [200, _img_mime(hit) or "image/jpeg", hit]
        try:
            data = _pull_once(url)
        except Exception:
            data = None
        if data:
            return [200, _img_mime(data) or "image/jpeg", data]
        return [200, "image/png", PLACEHOLDER_PNG]

    def getName(self):
        return NAME

    def isVideoFormat(self, url):
        return bool(url and ".m3u8" in url)

    def manualVideoCheck(self):
        return False

    def destroy(self):
        return

    def homeContent(self, filter1=1):
        return {"class": [{"type_id": cid, "type_name": name} for cid, name, _ in CATS]}

    def homeVideoContent(self):
        if self._home and time.time() - self._home_ts < 600:
            return {"list": self._home}
        vods = []
        for slug in ("duanju", "manju"):
            base = _cat(None, slug)
            try:
                vods.extend(_parse_cards(_get(base), 30))
            except Exception:
                pass
        seen, uniq = set(), []
        for v in vods:
            if v["vod_id"] in seen:
                continue
            seen.add(v["vod_id"])
            uniq.append(v)
        self._home, self._home_ts = uniq[:60], time.time()
        raw = [v["vod_pic"] for v in self._home]
        self._wrap(self._home)
        self._prefetch(raw)
        return {"list": self._home}

    def categoryContent(self, tid, pg=1, filter1=1, extend=None):
        try:
            page = max(1, int(pg or 1))
        except Exception:
            page = 1
        base = _cat(None, str(tid))
        url = base if page == 1 else "%s%d/" % (base, page)
        try:
            html = _get(url)
        except Exception:
            return {"list": [], "page": page, "pagecount": page,
                    "limit": PAGE_SIZE, "total": 0}
        vods = _parse_cards(html, PAGE_SIZE + 10)
        pc = _total_pages(html, page)
        raw = [v["vod_pic"] for v in vods]
        self._wrap(vods)
        self._prefetch(raw)
        return {"list": vods, "page": page, "pagecount": pc,
                "limit": PAGE_SIZE, "total": pc * PAGE_SIZE}

    def detailContent(self, ids):
        vid = str(ids[0] if isinstance(ids, (list, tuple)) else ids).strip()
        vid = vid.split("-")[0]
        if not vid.isdigit():
            return {"list": []}
        html = ""
        try:
            html = _get("/drama/%s/" % vid)
        except Exception:
            pass
        name = ""
        pic = ""
        desc = ""
        if html:
            m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
            if m:
                name = _clean(m.group(1))
            if not name:
                m = re.search(r"<title>(.*?)</title>", html, re.S)
                if m:
                    name = _clean(m.group(1)).split("-")[0].split("|")[0].strip()
            m = re.search(r'data-src="(https?://pic\.drleao\.cn/[^"]+)"', html)
            if not m:
                m = re.search(r'property="og:image" content="([^"]+)"', html)
            if m:
                pic = _fix_pic(m.group(1))
            m = re.search(r'property="og:description" content="([^"]*)"', html)
            if m:
                desc = _html.unescape(m.group(1))
        eps = []
        try:
            raw = _get("/videos/%s/episodes" % vid)
            r = json.loads(raw)
        except Exception:
            r = None
        if isinstance(r, dict):
            data = r.get("data") or {}
            for ep in (data.get("eps") or []):
                n = ep.get("n")
                if n is None:
                    continue
                total = int(data.get("epTotal") or 0)
                title = (ep.get("heading") or "").strip()
                if not title or title in ("作品简介", "详情") or total <= 1:
                    title = ("第%s集" % n) if total > 1 else "正片"
                eps.append((title, "%s-%s" % (vid, n)))
        if not eps:
            eps = [("正片", "%s-1" % vid)]
        if not name:
            name = vid
        if not pic:
            try:
                pic = _parse_cards(_get(_cat(None, "duanju")), 60)[0]["vod_pic"]
            except Exception:
                pic = ""
        self._prefetch([pic], limit=1)
        vod = {"vod_id": vid, "vod_name": name, "vod_pic": self._pic(pic),
               "vod_content": desc,
               "vod_play_from": "huangtao",
               "vod_play_url": "#".join("%s$%s" % (t, i) for t, i in eps)}
        return {"list": [vod]}

    def playerContent(self, flag, id, vipFlags=None):
        sid = str(id or "").strip()
        if sid.startswith("http"):
            return {"parse": 0, "playUrl": "", "url": sid, "header": {"User-Agent": UA}}
        m = re.match(r"^(\d+)-(\d+)$", sid)
        if not m:
            return {"parse": 1, "playUrl": "", "url": "",
                    "header": {"User-Agent": UA}, "msg": "集编号无效"}
        vid, ep = m.group(1), m.group(2)
        try:
            r = _post_json("/api/videos/%s/episodes/%s/playback" % (vid, ep),
                           ref="%s/video/%s/" % (HOST, vid))
        except Exception as e:
            return {"parse": 1, "playUrl": "", "url": "",
                    "header": {"User-Agent": UA}, "msg": "取址失败: %s" % e}
        data = (r or {}).get("data") or {}
        streams = data.get("streams") or {}
        url = streams.get("main") or streams.get("preview") or data.get("src") or ""
        if not url:
            return {"parse": 1, "playUrl": "", "url": "",
                    "header": {"User-Agent": UA}, "msg": "该集暂不可播放"}
        hdr = {"User-Agent": UA, "Referer": HOST + "/", "Origin": HOST}
        cdn = data.get("cdn") or {}
        ak, av = cdn.get("authKey"), cdn.get("authValue")
        if ak and av:
            hdr[ak] = av
        return {"parse": 0, "playUrl": "", "url": url, "header": hdr}

    def searchContent(self, key, quick=False, pg="1"):
        kw = (key or "").strip()
        try:
            page = max(1, int(pg or 1))
        except Exception:
            page = 1
        if not kw:
            return {"list": [], "page": 1, "pagecount": 1, "limit": PAGE_SIZE, "total": 0}
        url = "/search/?q=%s&page=%d" % (urllib.parse.quote(kw), page)
        try:
            html = _get(url)
        except Exception:
            return {"list": [], "page": page, "pagecount": page,
                    "limit": PAGE_SIZE, "total": 0}
        vods = _parse_cards(html, 40)
        pc = _total_pages(html, page)
        if len(vods) < 10:
            pc = page
        raw = [v["vod_pic"] for v in vods]
        self._wrap(vods)
        self._prefetch(raw)
        # 搜索页每页 11 条（列表页 22 条），total 按搜索自己的单页容量算
        return {"list": vods, "page": page, "pagecount": max(1, pc),
                "limit": SEARCH_PAGE_SIZE, "total": max(1, pc) * SEARCH_PAGE_SIZE}

    def searchContentPage(self, key, quick=False, pg="1"):
        return self.searchContent(key, quick, pg)


_inst = None


def _spider():
    global _inst
    if _inst is None:
        _inst = Spider()
    return _inst


def init(ext=""):
    return _spider().init(ext)


def getName():
    return _spider().getName()


def homeContent(filter1=1):
    return _spider().homeContent(filter1)


def homeVideoContent():
    return _spider().homeVideoContent()


def categoryContent(tid, pg=1, filter1=1, extend=None):
    return _spider().categoryContent(tid, pg, filter1, extend)


def detailContent(ids):
    return _spider().detailContent(ids)


def playerContent(flag, id, vipFlags=None):
    return _spider().playerContent(flag, id, vipFlags)


def searchContent(key, quick=0, pg="1"):
    return _spider().searchContent(key, quick, pg)


def searchContentPage(key, quick=0, pg="1"):
    return _spider().searchContentPage(key, quick, pg)


def localProxy(param):
    return _spider().localProxy(param)


if __name__ == "__main__":
    s = Spider()
    print("home classes:", s.homeContent()["class"])
    hv = s.homeVideoContent()["list"]
    print("home list:", len(hv), hv[0] if hv else None)
    c = s.categoryContent("duanju", 1)
    print("cate p1:", len(c["list"]), "pagecount", c["pagecount"], c["list"][0])
    c2 = s.categoryContent("duanju", 2)
    print("cate p2 first:", c2["list"][0] if c2["list"] else None)
    vid = hv[0]["vod_id"] if hv else "20012"
    d = s.detailContent([vid])["list"][0]
    print("detail:", d["vod_name"], "| eps:", d["vod_play_url"][:120])
    pid = d["vod_play_url"].split("$")[1].split("#")[0]
    p = s.playerContent("huangtao", pid)
    print("play:", p.get("url", "")[:110])
    sr = s.searchContent("小姨", False, "1")
    print("search:", len(sr["list"]), sr["list"][0] if sr["list"] else None, "pc", sr["pagecount"])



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
_TVBOX_CAT_BLOCK = ["短剧", "漫剧", "美女"]
_TVBOX_CAT_IDS = []
_TVBOX_CAT_VALUES = []
_TVBOX_CAT_TITLES = []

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
