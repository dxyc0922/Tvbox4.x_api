# -*- coding: utf-8 -*-
"""
金帝影视 (jdmv.net) —— 自动注册 / 自动登录版
自研 Nuxt SPA + apibase.01233.xyz/api

【破解要点 2026-09-14 实测】
  ① 注册接口 POST /auth/register {phone, password} —— ★ 不要短信验证码！
  ② 登录 POST /auth/login-password {phone, password} → data.token.access_token
  ③ 播放 POST /parse {url, from} 带 Authorization: Bearer <token> → data.url 真实 m3u8
  ④ 账号字段 child_daily_limit=40（每日 40 次）

【ext 填法】
  写法 A：手机号,密码          （用你自己的号，最稳）
  写法 B：{"phone":"...","password":"...","host":"..."}
  留空：★ 源自动注册一个随机号，存到本地文件，下次复用

【账号持久化】
  存到 SPIDER_ROOT（壳端 workdir）下的 jdmv_account.json
"""
import json
import os
import re
import time
import random
import string
import requests
from base.spider import Spider


class Spider(Spider):

    LINE_NAME = {
        "co": "智能线路1",
        "qq": "智能线路2",
        "iqiyi": "智能线路3",
        "youku": "智能线路4",
        "bilibili": "智能线路5",
    }

    ACC_FILE = "jdmv_account.json"
    POOL_FILE = "jdmv_pool.json"      # ★ 账号池（多账号轮换）
    POOL_MAX = 3                       # 每天最多 3 个号（IP 限制）

    def getName(self):
        return "金帝影视"

    # ================= 初始化 =================
    def init(self, extend=""):
        self.name = "金帝影视"
        self.host = "https://www.jdmv.net"
        self.api = "https://apibase.01233.xyz/api"
        self.phone = ""
        self.password = ""
        self.token = ""
        self._cats = None
        self._relogin_tried = False
        self._acc_path = self._acc_file_path()

        # ---------- 解析 ext ----------
        raw = extend if isinstance(extend, str) else (json.dumps(extend) if extend else "")
        raw = (raw or "").strip()
        if raw.startswith("{"):
            try:
                cfg = json.loads(raw)
                self.phone = str(cfg.get("phone") or cfg.get("user") or "").strip()
                self.password = str(cfg.get("password") or cfg.get("pass") or cfg.get("pwd") or "").strip()
                h = str(cfg.get("host") or "").strip()
                if h.startswith("http"):
                    self.host = h.rstrip("/")
            except Exception:
                pass
        elif "," in raw:
            a, _, b = raw.partition(",")
            self.phone, self.password = a.strip(), b.strip()
        elif raw.startswith("http"):
            self.host = raw.rstrip("/")

        # ---------- session ----------
        self.device_id = self._new_device_id()
        self.session = requests.Session()
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
            "Referer": self.host + "/",
            "Accept": "application/json, text/plain, */*",
            "X-Device-Type": "mobile",
            "X-Device-ID": self.device_id,
            "X-Device-Name": "Android",
            "X-Device-Model": "Chrome",
        }
        self.session.headers.update(self.headers)

        # ---------- 账号：ext 为空时读本地存档 ----------
        if not self.phone:
            acc = self._load_account()
            if acc:
                self.phone = acc.get("phone", "")
                self.password = acc.get("password", "")

        # ---------- 登录（失败则自动注册）----------
        if self.phone and self.password:
            if not self._login():
                # 存档的号失效 → 清掉重注册
                if not (raw.startswith("{") or "," in raw):
                    self._clear_account()
                    self.phone = self.password = ""
        if not self.phone:
            self._auto_register()

    # ================= 账号存取（单账号，兼容旧存档）=================
    def _acc_file_path(self):
        cands = []
        env = os.environ.get("SPIDER_ROOT")
        if env:
            cands.append(env)
        cands += ["/sdcard/Download", "/storage/emulated/0/Download", os.getcwd(), "/tmp"]
        for d in cands:
            try:
                if d and os.path.isdir(d):
                    return os.path.join(d, self.ACC_FILE)
            except Exception:
                continue
        return self.ACC_FILE

    def _load_account(self):
        try:
            if os.path.exists(self._acc_path):
                with open(self._acc_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict) and d.get("phone"):
                    return d
        except Exception:
            pass
        return {}

    def _save_account(self, phone, password):
        try:
            with open(self._acc_path, "w", encoding="utf-8") as f:
                json.dump({"phone": phone, "password": password,
                           "ts": int(time.time())}, f, ensure_ascii=False)
            return True
        except Exception:
            return False

    def _clear_account(self):
        try:
            if os.path.exists(self._acc_path):
                os.remove(self._acc_file_path())
        except Exception:
            pass

    # ================= ★ 账号池（多账号轮换）=================
    def _pool_path(self):
        base = os.path.dirname(self._acc_path) or "."
        return os.path.join(base, self.POOL_FILE)

    def _load_pool(self):
        """账号池结构：{"date":"20260914","reg_count":2,"active":"135..","accounts":[{"phone","password","vip","used"}]}"""
        try:
            p = self._pool_path()
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict) and isinstance(d.get("accounts"), list):
                    # 跨天重置注册计数
                    today = time.strftime("%Y%m%d")
                    if d.get("date") != today:
                        d["date"] = today
                        d["reg_count"] = 0
                    return d
        except Exception:
            pass
        return {"date": time.strftime("%Y%m%d"), "reg_count": 0, "active": "", "accounts": []}

    def _save_pool(self, pool):
        try:
            with open(self._pool_path(), "w", encoding="utf-8") as f:
                json.dump(pool, f, ensure_ascii=False, indent=1)
            return True
        except Exception:
            return False

    def _pool_add(self, phone, password, vip=""):
        pool = self._load_pool()
        for a in pool["accounts"]:
            if a.get("phone") == phone:
                a["password"] = password
                if vip:
                    a["vip"] = vip
                self._save_pool(pool)
                return pool
        pool["accounts"].append({"phone": phone, "password": password, "vip": vip, "used": 0})
        self._save_pool(pool)
        return pool

    def _use_next_account(self):
        """★ 换下一个可用账号（VIP 未过期的优先）"""
        pool = self._load_pool()
        if not pool["accounts"]:
            return False
        now = time.time()
        # 排序：VIP 未过期的排前面，其次 used 少的
        def vip_ok(a):
            v = str(a.get("vip") or "")
            if not v:
                return 0
            try:
                ts = time.mktime(time.strptime(v[:19], "%Y-%m-%dT%H:%M:%S")) - 8 * 3600
                return 1 if ts > now else 0
            except Exception:
                return 0
        cands = sorted(pool["accounts"], key=lambda a: (-vip_ok(a), a.get("used", 0)))
        for a in cands:
            if a.get("phone") == pool.get("active"):
                continue
            self.phone, self.password = a["phone"], a.get("password", "")
            if self._login():
                pool["active"] = a["phone"]
                a["used"] = int(a.get("used", 0)) + 1
                self._save_pool(pool)
                return True
        return False

    # ================= 设备 =================
    @staticmethod
    def _new_device_id():
        r = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(14))
        return "web_" + r + format(int(time.time()), "x")

    @staticmethod
    def _rand_phone():
        # 1 开头 11 位；用不常见的号段，降低撞号概率
        seg = random.choice(["355", "356", "357", "358", "359", "370", "371", "372",
                             "373", "374", "375", "376", "377", "378", "379"])
        return "1" + seg + "".join(random.choice(string.digits) for _ in range(7))

    @staticmethod
    def _rand_pwd():
        return "Ab" + "".join(random.choice(string.ascii_letters + string.digits) for _ in range(12))

    # ================= 注册 / 登录 =================
    def _auto_register(self):
        """自动注册：随机手机号 + 随机密码，成功即存本地 + 加进账号池"""
        pool = self._load_pool()
        # ★ 每日注册上限（IP 限制 3 个）
        if int(pool.get("reg_count", 0)) >= self.POOL_MAX:
            # 到上限了 → 用池里已有的号顶上
            if self._use_next_account():
                return True
            return False

        for i in range(3):
            phone = self._rand_phone()
            pwd = self._rand_pwd()
            try:
                self.device_id = self._new_device_id()
                self.headers["X-Device-ID"] = self.device_id
                self.session.headers.update({"X-Device-ID": self.device_id})
                r = self.session.post(self.api + "/auth/register",
                                      json={"phone": phone, "password": pwd, "nickname": "u" + phone[-4:]},
                                      headers=self.headers, timeout=(8, 18), verify=False)
                d = r.json()
                code = d.get("code")
                if code == 0:
                    self.phone, self.password = phone, pwd
                    self._save_account(phone, pwd)
                    data = d.get("data") or {}
                    vip = str((data.get("user") or {}).get("vip_expire_at") or "")
                    # ★ 加进账号池 + 记注册次数
                    pool = self._pool_add(phone, pwd, vip)
                    pool["reg_count"] = int(pool.get("reg_count", 0)) + 1
                    pool["active"] = phone
                    self._save_pool(pool)

                    tk = (data.get("token") or {}).get("access_token")
                    if tk:
                        self.token = str(tk).strip()
                        self.session.headers.update({"Authorization": "Bearer " + self.token})
                        return True
                    return self._login()
                msg = str(d.get("message") or "")
                if "频繁" in msg:
                    # 到 IP 上限 → 试池里其他号
                    if self._use_next_account():
                        return True
                    break
                if "已注册" in msg:
                    continue
            except Exception:
                time.sleep(1.5 + i * 2)
        return False

    def _login(self):
        try:
            r = self.session.post(self.api + "/auth/login-password",
                                  json={"phone": self.phone, "password": self.password},
                                  headers=self.headers, timeout=(8, 18), verify=False)
            d = r.json()
            if d.get("code") != 0:
                return False
            tk = ((d.get("data") or {}).get("token") or {}).get("access_token") or ""
            self.token = str(tk).strip()
            if self.token:
                self.session.headers.update({"Authorization": "Bearer " + self.token})
                return True
        except Exception:
            pass
        return False

    def _relogin(self):
        """token 失效 → 重登一次（失败则重注册）"""
        if self._relogin_tried:
            return False
        self._relogin_tried = True
        self.token = ""
        try:
            self.session.headers.pop("Authorization", None)
        except Exception:
            pass
        if self.phone and self.password and self._login():
            return True
        # 存档号废了 → 清掉重注册
        self._clear_account()
        self.phone = self.password = ""
        return self._auto_register()

    # ================= 请求 =================
    def _auth_headers(self):
        h = dict(self.headers)
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        return h

    def _get(self, path, params=None, retry=True):
        for _ in range(2):
            try:
                r = self.session.get(self.api + path, params=params or {},
                                     headers=self._auth_headers(), timeout=(6, 14), verify=False)
                if r.status_code != 200:
                    continue
                d = r.json()
                if d.get("code") == 40110 and retry and self._relogin():
                    return self._get(path, params, retry=False)
                if d.get("code") == 0:
                    return d.get("data") or {}
                return {}
            except Exception:
                continue
        return {}

    def _post(self, path, body, retry=True):
        try:
            r = self.session.post(self.api + path, json=body,
                                  headers=self._auth_headers(), timeout=(8, 22), verify=False)
            d = r.json()
            if d.get("code") == 40110 and retry and self._relogin():
                return self._post(path, body, retry=False)
            return d
        except Exception:
            return {}

    # ================= 工具 =================
    def _fix(self, url):
        url = str(url or "").strip().replace("\\/", "/")
        if not url:
            return ""
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("http"):
            return url
        if url.startswith("/"):
            return self.host + url
        return self.host + "/" + url

    def _clean(self, s):
        return str(s or "").replace("#", " ").replace("$", " ").strip()

    def _item(self, v):
        remark = str(v.get("vod_remarks") or "").strip()
        if remark and re.search(r"(广告|推广|加群|下载)", remark):
            remark = ""
        sub = str(v.get("vod_sub") or "").strip()
        if not remark and sub:
            remark = self._clean(sub)[:18]
        return {
            "vod_id": str(v.get("vod_id") or ""),
            "vod_name": str(v.get("vod_name") or "").strip(),
            "vod_pic": self._fix(v.get("vod_pic") or ""),
            "vod_remarks": remark,
        }

    # ================= 分类 =================
    def _categories(self):
        if self._cats is not None:
            return self._cats
        data = self._get("/categories")
        rows = data if isinstance(data, list) else []
        cats = []
        for c in rows:
            if not isinstance(c, dict):
                continue
            try:
                if int(c.get("type_pid") or 0) != 0:
                    continue
            except Exception:
                pass
            name = str(c.get("type_name") or "").strip()
            tid = str(c.get("type_id") or "").strip()
            if name and tid:
                cats.append({"type_id": tid, "type_name": name})
        self._cats = cats
        return cats

    def homeContent(self, filter):
        classes = [dict(c) for c in self._categories()]

        # ★ 只保有真实数据的筛选项（2026-09-14 实测探测结果）
        # 结构：tid -> (地区列表, 年份列表)
        REAL = {
            "1":  (["中国大陆", "美国", "韩国", "日本", "英国"], ["2026", "2025", "2024", "2023", "2022", "2021"]),
            "2":  (["中国大陆", "美国", "韩国", "英国"],       ["2026", "2025", "2024", "2023", "2022", "2021"]),
            "3":  ([],                                          []),
            "4":  ([],                                          []),
            "5":  ([],                                          ["2024", "2023", "2022", "2021"]),
            "6":  ([],                                          ["2026", "2025", "2024", "2023", "2022", "2021"]),
            "9":  (["美国", "日本"],                            ["2026", "2023", "2022"]),
            "10": (["中国大陆", "美国", "日本", "英国"],        ["2026", "2025", "2024", "2023", "2022", "2021"]),
        }
        SORTS = [("最热", "hits"), ("最新", "time"), ("评分", "score")]
        sort_opts = [{"n": n, "v": v} for n, v in SORTS]

        filters = {}
        for c in classes:
            tid = c["type_id"]
            areas, years = REAL.get(tid, ([], []))
            groups = []
            if areas:
                groups.append({"key": "area", "name": "地区",
                               "value": [{"n": a, "v": a} for a in areas]})
            if years:
                groups.append({"key": "year", "name": "年份",
                               "value": [{"n": y, "v": y} for y in years]})
            # 排序永远有
            groups.append({"key": "sort", "name": "排序", "value": sort_opts})
            # 首个筛选加「全部」回默认
            for g in groups:
                g["value"] = [{"n": "全部", "v": ""}] + g["value"]
            filters[tid] = groups
        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        data = self._get("/videos", {"page": 1, "limit": 36})
        rows = data.get("list") or [] if isinstance(data, dict) else []
        return {"list": [self._item(v) for v in rows]}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        if pg < 1:
            pg = 1
        params = {"page": pg, "limit": 24}
        tid = str(tid or "").strip()
        if tid.isdigit() and int(tid) > 0:
            params["t"] = tid

        # ---------- 筛选参数 ----------
        ext = extend
        if isinstance(ext, str):
            s = ext.strip()
            if s.startswith("{"):
                try:
                    ext = json.loads(s)
                except Exception:
                    ext = {}
            elif "=" in s:
                # 兼容 "area=中国大陆&year=2025" 形式
                try:
                    ext = dict(kv.split("=", 1) for kv in s.split("&") if "=" in kv)
                except Exception:
                    ext = {}
            else:
                ext = {}
        if isinstance(ext, dict):
            for k in ("area", "year", "sort"):
                v = str(ext.get(k) or "").strip()
                if v and v != "全部":
                    params[k] = v

        data = self._get("/videos", params)
        if not isinstance(data, dict):
            data = {}
        rows = data.get("list") or []

        try:
            total = int(data.get("total") or 0)
        except Exception:
            total = 0
        try:
            limit = int(data.get("page_size") or 24) or 24
        except Exception:
            limit = 24
        pagecount = (total + limit - 1) // limit if total > 0 else pg
        return {"page": pg, "pagecount": pagecount, "limit": limit, "total": total,
                "list": [self._item(v) for v in rows]}

    # ================= 详情 =================
    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, list) and ids else ids
        vid = str(vid or "").strip()
        if not vid:
            return {"list": []}
        d = self._get("/videos/" + vid)
        if not isinstance(d, dict) or not d:
            return {"list": []}

        play_from, play_url = [], []

        plist = d.get("play_list")
        if isinstance(plist, list):
            for line in plist:
                if not isinstance(line, dict):
                    continue
                frm = str(line.get("from") or "").strip()
                eps = line.get("episodes")
                if not frm or not isinstance(eps, list) or not eps:
                    continue
                items = []
                for i, ep in enumerate(eps):
                    if not isinstance(ep, dict):
                        continue
                    u = str(ep.get("url") or "").strip()
                    if not u:
                        continue
                    nm = self._clean(ep.get("name")) or ("第%d集" % (i + 1))
                    if nm.isdigit():
                        nm = "第%s集" % nm
                    items.append(nm + "$" + u)
                if items:
                    play_from.append(self.LINE_NAME.get(frm, frm))
                    play_url.append("#".join(items))

        if not play_from:
            fraw = str(d.get("vod_play_from") or "")
            uraw = str(d.get("vod_play_url") or "")
            if fraw and uraw:
                fs, us = fraw.split("$$$"), uraw.split("$$$")
                for i, f in enumerate(fs):
                    if i >= len(us) or not us[i].strip():
                        continue
                    items = []
                    for seg in us[i].split("#"):
                        if "$" not in seg:
                            continue
                        nm, _, u = seg.partition("$")
                        items.append((self._clean(nm) or "正片") + "$" + u.strip())
                    if items:
                        play_from.append(self.LINE_NAME.get(f.strip(), f.strip()))
                        play_url.append("#".join(items))

        content = re.sub(r"<[^>]+>", "", str(d.get("vod_content") or "")).strip()
        tag = str(d.get("vod_class") or d.get("vod_tag") or "").strip()
        vod = {
            "vod_id": vid,
            "vod_name": str(d.get("vod_name") or ""),
            "vod_pic": self._fix(d.get("vod_pic") or ""),
            "vod_content": content,
            "vod_remarks": tag or str(d.get("vod_remarks") or ""),
            "vod_year": str(d.get("vod_year") or ""),
            "vod_area": str(d.get("vod_area") or ""),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [vod]}

    # ================= 搜索 =================
    def searchContent(self, key, quick, pg="1"):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        if pg < 1:
            pg = 1
        kw = str(key or "").strip()
        if not kw:
            return {"page": pg, "pagecount": pg, "limit": 20, "total": 0, "list": []}
        data = self._get("/search", {"wd": kw, "page": pg})
        if not isinstance(data, dict):
            data = {}
        rows = data.get("list") or []
        try:
            total = int(data.get("total") or 0)
        except Exception:
            total = 0
        try:
            limit = int(data.get("page_size") or 20) or 20
        except Exception:
            limit = 20
        pagecount = (total + limit - 1) // limit if total > 0 else pg
        return {"page": pg, "pagecount": pagecount, "limit": limit, "total": total,
                "list": [self._item(v) for v in rows]}

    def searchContentPage(self, key, quick, page):
        return self.searchContent(key, quick, page)

    # ================= 播放 =================
    def playerContent(self, flag, id, vipFlags=None):
        raw = str(id or "").strip()
        if not raw:
            return {"parse": 1, "playUrl": "", "url": "", "header": ""}
        hdr = json.dumps(self._auth_headers())

        if raw.startswith("http://") or raw.startswith("https://"):
            return {"parse": 0, "url": raw, "playUrl": raw, "header": hdr}

        frm = raw.split("_")[0] if "_" in raw else ""

        # 账号还没拿到 → 现注册一次
        if not self.token:
            if not self._relogin():
                return {"parse": 1, "playUrl": "", "url": "", "header": hdr}
            hdr = json.dumps(self._auth_headers())

        # ★ 最多换 3 次账号（VIP 过期就换下一个）
        for attempt in range(3):
            d = self._post("/parse", {"url": raw, "from": frm})
            code = d.get("code")
            if code == 0 and isinstance(d.get("data"), dict):
                dd = d["data"]
                u = str(dd.get("url") or "").strip()
                if u:
                    hdr = json.dumps(self._auth_headers())
                    if self.isVideoFormat(u):
                        return {"parse": 0, "url": u, "playUrl": u, "header": hdr}
                    if dd.get("player_type") == 1:
                        return {"parse": 0, "url": u, "playUrl": u, "header": hdr}
                    return {"parse": 1, "playUrl": u, "url": u, "header": hdr}
            # 40310 = VIP 过期 → 换号
            if code == 40310:
                if self._use_next_account():
                    continue
                # 池里没号了 → 试再注册一个
                self._relogin_tried = False
                if self._auto_register():
                    continue
                break
            # 40110 = 未登录 → 重登
            if code == 40110:
                self._relogin_tried = False
                if self._relogin():
                    continue
                break
            break
        return {"parse": 1, "playUrl": "", "url": "", "header": hdr}

    def isVideoFormat(self, url):
        u = str(url or "").lower()
        return any(f in u for f in (".m3u8", ".mp4", ".flv", ".ts"))

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        try:
            d = json.loads(param) if isinstance(param, str) else dict(param or {})
            url = str(d.get("url") or "")
            if not url.startswith("http"):
                return [404, "text/plain", b""]
            r = self.session.get(url, headers={
                "User-Agent": self.headers["User-Agent"],
                "Referer": self.host + "/"}, timeout=(6, 18), verify=False)
            if r.status_code != 200:
                return [404, "text/plain", b""]
            ct = r.headers.get("Content-Type") or "application/octet-stream"
            return [200, ct, r.content]
        except Exception:
            return [404, "text/plain", b""]

    def destroy(self):
        try:
            self.session.close()
        except Exception:
            pass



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
