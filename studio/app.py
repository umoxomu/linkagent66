#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
领卓内容审阅台 —— 局域网自媒体内容协作与审阅服务
零依赖：仅用 Python 标准库（ThreadingHTTPServer + sqlite3）

启动：
    python studio/app.py                  # 默认 0.0.0.0:8899
    python studio/app.py --port 9000
"""
import argparse
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path

from hub import api as hub_api
from hub import db as hub_db
from hub import scheduler

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "static"
DB_PATH = DATA_DIR / "studio.db"

TZ = hub_db.TZ

# 设置后所有页面/接口需要访问码（公网隧道时用）；不设则保持局域网内部模式
HUB_KEY = os.environ.get("LZ_HUB_KEY", "").strip()

MAX_BODY = 8 * 1024 * 1024          # 请求体上限，防大包打满内存
SESSION_COOKIE = "lz_sess"
SESSION_DAYS = 7
LOGIN_MAX_FAILS = 5                 # 10 分钟内失败超过这个数就暂时锁 IP

STATUSES = ["待改写", "改写中", "待审核", "修改中", "已通过", "已发布", "已归档"]
FIELDS = ["raw_text", "rewrite_long", "rewrite_script", "script_original"]
FIELD_LABELS = {
    "raw_text": "原文素材",
    "rewrite_long": "改写长文稿",
    "rewrite_script": "口播稿",
    "script_original": "口播逐字稿",
}


def now_iso():
    return hub_db.now_iso()


def setup_logging():
    log_dir = DATA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("studio")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fh = RotatingFileHandler(log_dir / "studio.log", maxBytes=2 * 1024 * 1024,
                             backupCount=5, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


LOG = setup_logging()


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("223.5.5.5", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


# ---------------------------------------------------------------- 数据库

SCHEMA = """
CREATE TABLE IF NOT EXISTS member (
    name        TEXT PRIMARY KEY,
    color       TEXT,
    created_at  TEXT
);

CREATE TABLE IF NOT EXISTS item (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    title              TEXT NOT NULL DEFAULT '',
    platform           TEXT DEFAULT '',
    media_type         TEXT DEFAULT '',
    category           TEXT DEFAULT '',
    account            TEXT DEFAULT '领卓留学移民',
    source_url         TEXT DEFAULT '',
    source_author      TEXT DEFAULT '',
    source_date        TEXT DEFAULT '',
    status             TEXT DEFAULT '待改写',
    priority           TEXT DEFAULT '',
    note               TEXT DEFAULT '',
    raw_text           TEXT DEFAULT '',
    rewrite_long       TEXT DEFAULT '',
    rewrite_script     TEXT DEFAULT '',
    script_original    TEXT DEFAULT '',
    version            INTEGER DEFAULT 1,
    editor_name        TEXT DEFAULT '',
    editor_at          TEXT DEFAULT '',
    created_at         TEXT,
    updated_at         TEXT,
    feishu_doc         TEXT DEFAULT '',
    feishu_row         TEXT DEFAULT '',
    cjk_raw            INTEGER DEFAULT 0,
    cjk_long           INTEGER DEFAULT 0,
    cjk_script         INTEGER DEFAULT 0,
    en_raw             INTEGER DEFAULT 0,
    en_long            INTEGER DEFAULT 0,
    en_script          INTEGER DEFAULT 0,
    extra              TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS comment (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     INTEGER NOT NULL,
    field       TEXT DEFAULT '',
    anchor      TEXT DEFAULT '',
    body        TEXT NOT NULL,
    author      TEXT DEFAULT '',
    resolved    INTEGER DEFAULT 0,
    created_at  TEXT,
    resolved_by TEXT DEFAULT '',
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS review_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     INTEGER NOT NULL,
    actor       TEXT DEFAULT '',
    action      TEXT DEFAULT '',
    from_status TEXT DEFAULT '',
    to_status   TEXT DEFAULT '',
    note        TEXT DEFAULT '',
    created_at  TEXT
);

CREATE TABLE IF NOT EXISTS revision (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id    INTEGER NOT NULL,
    field      TEXT NOT NULL,
    content    TEXT,
    saved_by   TEXT DEFAULT '',
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS presence (
    item_id   INTEGER NOT NULL,
    member    TEXT NOT NULL,
    field     TEXT DEFAULT '',
    last_seen REAL,
    PRIMARY KEY (item_id, member)
);

CREATE TABLE IF NOT EXISTS submission (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    url          TEXT NOT NULL UNIQUE,
    title        TEXT DEFAULT '',
    site         TEXT DEFAULT '',
    author       TEXT DEFAULT '',
    published    TEXT DEFAULT '',
    lang         TEXT DEFAULT '',
    raw_text     TEXT DEFAULT '',
    status       TEXT DEFAULT '待抓取',
    error        TEXT DEFAULT '',
    submitted_by TEXT DEFAULT '',
    source       TEXT DEFAULT '',
    item_id      INTEGER DEFAULT 0,
    created_at   TEXT,
    fetched_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_comment_item ON comment(item_id);
CREATE INDEX IF NOT EXISTS idx_log_item ON review_log(item_id);
CREATE INDEX IF NOT EXISTS idx_rev_item ON revision(item_id);
CREATE INDEX IF NOT EXISTS idx_sub_status ON submission(status);
"""


def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def init_db():
    conn = connect()
    conn.executescript(SCHEMA)
    # 轻量迁移：补齐后加的列
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(item)")}
    for name, ddl in (("cjk_raw", "INTEGER DEFAULT 0"),
                      ("cjk_long", "INTEGER DEFAULT 0"),
                      ("cjk_script", "INTEGER DEFAULT 0"),
                      ("en_raw", "INTEGER DEFAULT 0"),
                      ("en_long", "INTEGER DEFAULT 0"),
                      ("en_script", "INTEGER DEFAULT 0"),
                      ("feishu_doc", "TEXT DEFAULT ''")):
        if name not in cols:
            conn.execute(f"ALTER TABLE item ADD COLUMN {name} {ddl}")
    conn.execute("CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()
    # 字数回填只做一次，不再每次启动全表重算
    done = conn.execute("SELECT value FROM kv WHERE key='cjk_backfill_v1'").fetchone()
    if not done:
        for r in conn.execute("SELECT id FROM item").fetchall():
            refresh_cjk(conn, r["id"])
        conn.execute("INSERT OR REPLACE INTO kv(key,value) VALUES('cjk_backfill_v1',?)",
                     (now_iso(),))
        conn.commit()
    conn.close()


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
EN_RE = re.compile(r"[A-Za-z][A-Za-z'’\-]*")


def cjk_len(s):
    return len(CJK_RE.findall(s or ""))


def en_words(s):
    return len(EN_RE.findall(s or ""))


def refresh_cjk(conn, item_id):
    r = conn.execute("SELECT raw_text,rewrite_long,rewrite_script FROM item WHERE id=?",
                     (item_id,)).fetchone()
    if r:
        conn.execute(
            "UPDATE item SET cjk_raw=?,cjk_long=?,cjk_script=?,en_raw=?,en_long=?,en_script=? "
            "WHERE id=?",
            (cjk_len(r["raw_text"]), cjk_len(r["rewrite_long"]), cjk_len(r["rewrite_script"]),
             en_words(r["raw_text"]), en_words(r["rewrite_long"]), en_words(r["rewrite_script"]),
             item_id))


# ---------------------------------------------------------------- 投稿箱 / 抓取

FETCH_SCRIPT = BASE_DIR / "fetch_web.py"
_fetch_lock = threading.Lock()
_fetching = set()


def run_fetch(sub_id):
    """后台抓取一条投稿正文。"""
    with _fetch_lock:
        if sub_id in _fetching:
            return
        _fetching.add(sub_id)
    try:
        conn = connect()
        row = conn.execute("SELECT * FROM submission WHERE id=?", (sub_id,)).fetchone()
        if not row:
            conn.close()
            return
        url = row["url"]
        conn.execute("UPDATE submission SET status='抓取中',error='' WHERE id=?", (sub_id,))
        conn.commit()
        conn.close()

        status, err, text, meta = "抓取失败", "", "", {}
        try:
            p = subprocess.run([sys.executable, str(FETCH_SCRIPT), url],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=200)
            text = (p.stdout or "").strip()
            lines = [l for l in (p.stderr or "").strip().splitlines() if l.strip()]
            if lines:
                try:
                    meta = json.loads(lines[-1])
                except Exception:  # noqa: BLE001
                    meta = {}
            if text and len(text) >= 300:
                status = "已抓取"
            else:
                err = meta.get("reason") or f"正文过短（{len(text)} 字符）"
        except subprocess.TimeoutExpired:
            err = "抓取超时（>200 秒）"
        except Exception as e:  # noqa: BLE001
            err = f"抓取异常：{type(e).__name__}: {e}"

        conn = connect()
        conn.execute(
            "UPDATE submission SET status=?,error=?,raw_text=?,title=?,site=?,author=?,"
            "published=?,lang=?,fetched_at=? WHERE id=?",
            (status, err, text, meta.get("title", ""), meta.get("site", ""),
             meta.get("author", ""), meta.get("published", ""), meta.get("lang", ""),
             now_iso(), sub_id))
        conn.commit()
        conn.close()
    finally:
        with _fetch_lock:
            _fetching.discard(sub_id)


def list_submissions(conn, status=""):
    sql = """SELECT id,url,title,site,author,published,lang,status,error,
                    submitted_by,source,item_id,created_at,fetched_at,
                    LENGTH(raw_text) AS text_len
             FROM submission WHERE 1=1"""
    args = []
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY id DESC"
    return [row_to_dict(r) for r in conn.execute(sql, args)]


def row_to_dict(row):
    return {k: row[k] for k in row.keys()}


# ---------------------------------------------------------------- 业务逻辑

def list_items(conn, q="", status="", category=""):
    sql = """SELECT id,title,platform,media_type,category,account,source_url,source_author,
                    source_date,status,priority,note,version,editor_name,editor_at,
                    created_at,updated_at,
                    cjk_raw AS raw_len, cjk_long AS long_len, cjk_script AS script_len,
                    en_raw AS raw_en, en_long AS long_en, en_script AS script_en
             FROM item WHERE 1=1"""
    args = []
    if q:
        sql += " AND (title LIKE ? OR note LIKE ? OR source_author LIKE ?)"
        like = f"%{q}%"
        args += [like, like, like]
    if status:
        sql += " AND status = ?"
        args.append(status)
    if category:
        sql += " AND category = ?"
        args.append(category)
    sql += " ORDER BY updated_at DESC, id DESC"
    rows = [row_to_dict(r) for r in conn.execute(sql, args)]
    # 批注统计
    stat = {r["item_id"]: r for r in conn.execute(
        "SELECT item_id, COUNT(*) total, SUM(resolved=0) open FROM comment GROUP BY item_id")}
    for r in rows:
        s = stat.get(r["id"])
        r["comments_total"] = s["total"] if s else 0
        r["comments_open"] = (s["open"] or 0) if s else 0
    return rows


def get_item(conn, item_id):
    row = conn.execute("SELECT * FROM item WHERE id=?", (item_id,)).fetchone()
    if not row:
        return None
    item = row_to_dict(row)
    item["extra"] = json.loads(item.get("extra") or "{}")
    item["words"] = {f: cjk_len(item.get(f)) for f in FIELDS}
    item["words_en"] = {f: en_words(item.get(f)) for f in FIELDS}
    item["chars"] = {f: len((item.get(f) or "").replace("\n", "").replace(" ", "")) for f in FIELDS}
    return item


def touch_presence(conn, item_id, member, field=""):
    conn.execute(
        "INSERT INTO presence(item_id,member,field,last_seen) VALUES(?,?,?,?) "
        "ON CONFLICT(item_id,member) DO UPDATE SET field=excluded.field,last_seen=excluded.last_seen",
        (item_id, member, field, time.time()),
    )


def get_presence(conn, item_id, exclude=""):
    cutoff = time.time() - 70
    rows = conn.execute(
        "SELECT member,field,last_seen FROM presence WHERE item_id=? AND last_seen>? AND member<>?",
        (item_id, cutoff, exclude),
    )
    out = []
    for r in rows:
        m = conn.execute("SELECT color FROM member WHERE name=?", (r["member"],)).fetchone()
        out.append({
            "member": r["member"],
            "field": r["field"],
            "field_label": FIELD_LABELS.get(r["field"], r["field"]),
            "color": (m["color"] if m else "#888"),
            "seconds_ago": int(time.time() - r["last_seen"]),
        })
    return out


# ---------------------------------------------------------------- HTTP 服务

class Handler(BaseHTTPRequestHandler):
    server_version = "LingzhuoStudio/1.0"
    protocol_version = "HTTP/1.1"

    # ---------- 基础工具 ----------
    def log_message(self, fmt, *args):
        LOG.info(fmt % args)

    def _safe_headers(self):
        return (("X-Content-Type-Options", "nosniff"),
                ("X-Frame-Options", "DENY"),
                ("Referrer-Policy", "no-referrer"))

    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in self._safe_headers():
            self.send_header(k, v)
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_file(self, path, ctype=None, extra=None):
        """按块发送文件，支持 Range（视频可拖动、大图不全量进内存）。"""
        path = Path(path)
        try:
            size = path.stat().st_size
        except OSError:
            return self._error(404, "not found")
        ctype = ctype or (mimetypes.guess_type(str(path))[0] or "application/octet-stream")
        start, end, code = 0, max(0, size - 1), 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if m and size > 0:
            a, b = m.group(1), m.group(2)
            if a:
                start = int(a)
                end = int(b) if b else size - 1
            elif b:
                start = max(0, size - int(b))
                end = size - 1
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            code = 206
        extra = dict(extra or {})
        cache = extra.pop("Cache-Control", "no-store")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", cache)
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        for k, v in self._safe_headers():
            self.send_header(k, v)
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(path, "rb") as f:
                f.seek(start)
                remain = end - start + 1
                while remain > 0:
                    chunk = f.read(min(256 * 1024, remain))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remain -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _redirect(self, loc):
        self._send(302, b"", "text/plain; charset=utf-8", {"Location": loc})

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _error(self, code, msg):
        self._json({"ok": False, "error": msg}, code)

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not length:
            return {}
        if length > MAX_BODY:
            raise ValueError(f"请求体过大（{length} 字节，上限 {MAX_BODY} 字节）")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    # ---------- 访问控制 ----------
    _fails = {}
    _fails_lock = threading.Lock()

    def _secret(self):
        return hashlib.sha256(("lz-sess:" + HUB_KEY).encode("utf-8")).digest()

    def _client_ip(self):
        fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return fwd or self.client_address[0]

    def _session_token(self, ttl=SESSION_DAYS * 86400):
        exp = str(int(time.time()) + ttl)
        sig = hmac.new(self._secret(), exp.encode(), hashlib.sha256).hexdigest()
        return f"{exp}.{sig}"

    def _session_ok(self):
        cookie = self.headers.get("Cookie") or ""
        for part in cookie.split(";"):
            k, _, v = part.strip().partition("=")
            if k != SESSION_COOKIE:
                continue
            exp, _, sig = urllib.parse.unquote(v).partition(".")
            if not exp.isdigit() or int(exp) < time.time():
                return False
            want = hmac.new(self._secret(), exp.encode(), hashlib.sha256).hexdigest()
            return hmac.compare_digest(sig, want)
        return False

    def _cookie_attrs(self):
        secure = "; Secure" if ((self.headers.get("X-Forwarded-Proto") or "").lower() == "https"
                                or os.environ.get("LZ_COOKIE_SECURE") == "1") else ""
        return f"Path=/; Max-Age={SESSION_DAYS * 86400}; HttpOnly; SameSite=Lax" + secure

    def _rate_limited(self):
        ip, now = self._client_ip(), time.time()
        with self._fails_lock:
            hits = [t for t in self._fails.get(ip, []) if now - t < 600]
            self._fails[ip] = hits
        return (600 - int(now - hits[0])) if len(hits) >= LOGIN_MAX_FAILS else 0

    def _record_fail(self):
        ip, now = self._client_ip(), time.time()
        with self._fails_lock:
            self._fails.setdefault(ip, []).append(now)

    def _grant(self, path, rest):
        loc = path + ("?" + urllib.parse.urlencode(rest) if rest else "")
        self._send(302, b"", "text/plain; charset=utf-8", {
            "Location": loc,
            "Set-Cookie": f"{SESSION_COOKIE}={urllib.parse.quote(self._session_token())}; "
                          + self._cookie_attrs(),
        })

    def _login_page(self, error="", code=200):
        tip = (f'<p class="err">{error}</p>' if error else "")
        html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>访问验证 · 领卓内容中心</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0f1f38;font-family:'Microsoft YaHei',sans-serif}
.card{background:#fff;border-radius:18px;padding:40px 36px;width:320px;box-shadow:0 20px 60px rgba(0,0,0,.35)}
h1{font-size:20px;margin:0 0 8px;color:#10203a}p{font-size:13px;color:#5b6b84;margin:0 0 22px}
p.err{color:#c92a2a;margin:0 0 14px}
input{width:100%;box-sizing:border-box;padding:12px 14px;border:1px solid #d7dfec;border-radius:10px;font-size:15px;outline:none}
input:focus{border-color:#1e4ed8}button{margin-top:14px;width:100%;padding:12px;border:0;border-radius:10px;background:#1e4ed8;color:#fff;font-size:15px;cursor:pointer}
small{display:block;color:#8b95a5;font-size:11px;margin-top:12px}
</style></head><body><form class="card" method="post" action="/login">
<h1>领卓内容中心</h1><p>请输入访问码（向管理员索取）</p>@@ERR@@
<input name="key" type="password" autofocus placeholder="访问码">
<button type="submit">进入</button>
<small>登录一次后，这台设备 7 天内不用再输。</small></form></body></html>"""
        self._send(code, html.replace("@@ERR@@", tip).encode("utf-8"), "text/html; charset=utf-8")

    def _handle_login(self):
        self.close_connection = True
        if not HUB_KEY:
            return self._redirect("/hub")
        if self._rate_limited():
            return self._login_page("尝试次数过多，请 10 分钟后再试。", 429)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(min(length, 4096)).decode("utf-8", "replace") if length else ""
        given = (urllib.parse.parse_qs(raw).get("key") or [""])[0]
        if given and hmac.compare_digest(given, HUB_KEY):
            with self._fails_lock:
                self._fails.pop(self._client_ip(), None)
            self._send(302, b"", "text/plain; charset=utf-8", {
                "Location": "/hub",
                "Set-Cookie": f"{SESSION_COOKIE}={urllib.parse.quote(self._session_token())}; "
                              + self._cookie_attrs(),
            })
            return
        self._record_fail()
        self._login_page("访问码不对，再试一次。")

    def _key_ok(self, qs):
        if not HUB_KEY:
            return True
        if self._session_ok():
            return True
        given = (qs.get("key") or [""])[0]
        if given and hmac.compare_digest(given, HUB_KEY):
            return "grant"
        return False

    def _check_key(self, path, qs):
        """返回 True 表示已放行；否则已自行响应，调用方直接 return。"""
        if not HUB_KEY:
            return True
        if path == "/login":
            return True
        auth = self._key_ok(qs)
        if auth == "grant":
            rest = [(k, v) for k, vals in qs.items() if k != "key" for v in vals]
            self._grant(path, rest)
            return False
        if auth:
            return True
        wait = self._rate_limited()
        if wait:
            if path.startswith("/api/"):
                self._error(429, f"尝试次数过多，请在 {wait // 60 + 1} 分钟后再试")
            else:
                self._login_page(f"尝试次数过多，请在 {wait // 60 + 1} 分钟后再试。", 429)
            return False
        if path.startswith("/api/"):
            self._error(401, "需要访问码")
        else:
            self._login_page()
        return False

    def _member(self):
        raw = self.headers.get("X-Member") or ""
        try:
            raw = urllib.parse.unquote(raw)
        except Exception:  # noqa: BLE001
            pass
        # 兼容未做 URL 编码、直接发 UTF-8 字节的客户端（HTTP 头默认按 latin-1 解析）
        try:
            raw = raw.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        return (raw or "匿名").strip()[:24]

    def _static(self, path):
        target = (STATIC_DIR / path.lstrip("/")).resolve()
        if not target.is_relative_to(STATIC_DIR.resolve()) or not target.is_file():
            self._error(404, "not found")
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._send_file(target, ctype)

    # ---------- 路由 ----------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path, qs = parsed.path, urllib.parse.parse_qs(parsed.query)
        try:
            if path == "/healthz":
                return self._json({"ok": True, "time": now_iso()})
            if not self._check_key(path, qs):
                return
            if path == "/login":
                return self._login_page()
            if path in ("/", ""):
                return self._redirect("/hub")
            if path in ("/desk", "/desk/"):
                return self._static("/index.html")
            if path.startswith("/api/hub/"):
                if hub_api.handle_get(self, path, qs):
                    return
                return self._error(404, "unknown hub api")
            if path.startswith("/media/"):
                if hub_api.serve_media(self, path):
                    return
            if path in ("/hub", "/hub/"):
                return self._static("/hub.html")
            if path.startswith("/api/"):
                return self.api_get(path, qs)
            self._static(path)
        except Exception as e:  # noqa: BLE001
            LOG.exception("GET %s failed", path)
            self._error(500, "服务器内部错误（详见 studio/data/logs/studio.log）")

    def do_POST(self):
        self._mutate("POST")

    def do_PATCH(self):
        self._mutate("PATCH")

    def do_DELETE(self):
        self._mutate("DELETE")

    def _mutate(self, method):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if parsed.path == "/login" and method == "POST":
                return self._handle_login()
            if not self._check_key(parsed.path, qs):
                return
            if parsed.path.startswith("/api/hub/"):
                if hub_api.handle_mutate(self, method, parsed.path, self._body()):
                    return
                return self._error(404, "unknown hub api")
            return self.api_mutate(method, parsed.path, self._body())
        except ValueError as e:
            self._error(413, str(e))
        except Exception as e:  # noqa: BLE001
            LOG.exception("%s %s failed", method, parsed.path)
            self._error(500, "服务器内部错误（详见 studio/data/logs/studio.log）")

    # ---------- API: 读 ----------
    def api_get(self, path, qs):
        conn = connect()
        try:
            one = lambda k, d="": (qs.get(k) or [d])[0]  # noqa: E731

            if path == "/api/items":
                self._json({"ok": True, "items": list_items(conn, one("q"), one("status"), one("category")),
                            "statuses": STATUSES})
                return

            if path == "/api/meta":
                cats = [r[0] for r in conn.execute(
                    "SELECT DISTINCT category FROM item WHERE category<>'' ORDER BY category")]
                self._json({"ok": True, "statuses": STATUSES, "categories": cats,
                            "field_labels": FIELD_LABELS})
                return

            m = re.fullmatch(r"/api/items/(\d+)", path)
            if m:
                item = get_item(conn, int(m.group(1)))
                if not item:
                    return self._error(404, "素材不存在")
                comments = [row_to_dict(r) for r in conn.execute(
                    "SELECT * FROM comment WHERE item_id=? ORDER BY created_at DESC", (item["id"],))]
                logs = [row_to_dict(r) for r in conn.execute(
                    "SELECT * FROM review_log WHERE item_id=? ORDER BY id DESC LIMIT 60", (item["id"],))]
                member = self._member()
                if member != "匿名":
                    touch_presence(conn, item["id"], member, one("field"))
                    conn.commit()
                item["comments"] = comments
                item["logs"] = logs
                item["presence"] = get_presence(conn, item["id"], exclude=member)
                self._json({"ok": True, "item": item})
                return

            m = re.fullmatch(r"/api/items/(\d+)/history", path)
            if m:
                rows = [row_to_dict(r) for r in conn.execute(
                    "SELECT id,field,saved_by,created_at,LENGTH(content) len,content FROM revision "
                    "WHERE item_id=? ORDER BY id DESC LIMIT 80", (int(m.group(1)),))]
                self._json({"ok": True, "revisions": rows})
                return

            m = re.fullmatch(r"/api/items/(\d+)/export", path)
            if m:
                item = get_item(conn, int(m.group(1)))
                if not item:
                    return self._error(404, "素材不存在")
                md = build_markdown(item)
                body = md.encode("utf-8")
                fname = re.sub(r"[\\/:*?\"<>|]", "_", item["title"])[:60] + ".md"
                self._send(200, body, "text/markdown; charset=utf-8", {
                    "Content-Disposition": "attachment; filename*=UTF-8''" +
                    urllib.parse.quote(fname)})
                return

            if path == "/api/submissions":
                self._json({"ok": True, "submissions": list_submissions(conn, one("status"))})
                return

            m = re.fullmatch(r"/api/submissions/(\d+)", path)
            if m:
                row = conn.execute("SELECT * FROM submission WHERE id=?", (int(m.group(1)),)).fetchone()
                if not row:
                    return self._error(404, "投稿不存在")
                self._json({"ok": True, "submission": row_to_dict(row)})
                return

            if path == "/api/members":
                rows = [row_to_dict(r) for r in conn.execute(
                    "SELECT * FROM member ORDER BY created_at")]
                self._json({"ok": True, "members": rows})
                return

            self._error(404, "unknown api")
        finally:
            conn.close()

    # ---------- API: 写 ----------
    def api_mutate(self, method, path, body):
        conn = connect()
        member = self._member()
        try:
            # 注册成员
            if path == "/api/members" and method == "POST":
                name = (body.get("name") or "").strip()[:24]
                if not name:
                    return self._error(400, "昵称不能为空")
                exists = conn.execute("SELECT color FROM member WHERE name=?", (name,)).fetchone()
                if not exists:
                    palette = ["#e8590c", "#2f9e44", "#1971c2", "#9c36b5", "#c2255c",
                               "#0c8599", "#e67700", "#5f3dc4"]
                    n = conn.execute("SELECT COUNT(*) FROM member").fetchone()[0]
                    conn.execute("INSERT INTO member(name,color,created_at) VALUES(?,?,?)",
                                 (name, palette[n % len(palette)], now_iso()))
                    conn.commit()
                return self._json({"ok": True, "name": name})

            # 新建素材
            if path == "/api/items" and method == "POST":
                cols = ["title", "platform", "media_type", "category", "account", "source_url",
                        "source_author", "source_date", "status", "priority", "note",
                        "raw_text", "rewrite_long", "rewrite_script", "script_original"]
                data = {c: body.get(c, "") for c in cols}
                data["title"] = (data["title"] or "未命名素材").strip()
                data["status"] = data["status"] if data["status"] in STATUSES else "待改写"
                data["account"] = data["account"] or "领卓留学移民"
                data["created_at"] = data["updated_at"] = now_iso()
                data["editor_name"] = member
                data["editor_at"] = data["updated_at"]
                keys = list(data.keys())
                cur = conn.execute(
                    f"INSERT INTO item({','.join(keys)}) VALUES({','.join('?' * len(keys))})",
                    [data[k] for k in keys])
                item_id = cur.lastrowid
                refresh_cjk(conn, item_id)
                conn.execute("INSERT INTO review_log(item_id,actor,action,to_status,created_at) "
                             "VALUES(?,?,?,?,?)",
                             (item_id, member, "创建素材", data["status"], now_iso()))
                conn.commit()
                return self._json({"ok": True, "id": item_id})

            # 保存字段（乐观锁）
            m = re.fullmatch(r"/api/items/(\d+)", path)
            if m and method == "PATCH":
                item_id = int(m.group(1))
                row = conn.execute("SELECT * FROM item WHERE id=?", (item_id,)).fetchone()
                if not row:
                    return self._error(404, "素材不存在")
                item = row_to_dict(row)
                base = body.get("base_version")
                if base is not None and int(base) != item["version"]:
                    return self._json({
                        "ok": False, "conflict": True,
                        "error": f"{item['editor_name'] or '他人'} 刚刚保存过这条内容，你的修改未覆盖。",
                        "version": item["version"],
                        "editor_name": item["editor_name"],
                        "updated_at": item["updated_at"],
                    }, 409)

                changed = []
                sets, args = [], []
                meta_cols = ["title", "platform", "media_type", "category", "account", "source_url",
                             "source_author", "source_date", "priority", "note", "feishu_doc"]
                for c in meta_cols:
                    if c in body and body[c] != item.get(c):
                        sets.append(f"{c}=?")
                        args.append(body[c])
                        changed.append(c)
                for c in FIELDS:
                    if c in body and body[c] != item.get(c):
                        sets.append(f"{c}=?")
                        args.append(body[c])
                        changed.append(c)
                        conn.execute("INSERT INTO revision(item_id,field,content,saved_by,created_at) "
                                     "VALUES(?,?,?,?,?)",
                                     (item_id, c, item.get(c) or "", member, now_iso()))

                if sets:
                    sets += ["version=version+1", "editor_name=?", "editor_at=?", "updated_at=?"]
                    ts = now_iso()
                    args += [member, ts, ts, item_id]
                    conn.execute(f"UPDATE item SET {','.join(sets)} WHERE id=?", args)
                    refresh_cjk(conn, item_id)
                    touch_presence(conn, item_id, member, body.get("_field", ""))
                    conn.commit()
                resp = get_item(conn, item_id)
                return self._json({"ok": True, "version": resp["version"], "changed": changed,
                                   "updated_at": resp["updated_at"],
                                   "editor_name": resp["editor_name"]})

            # 删除素材
            if m and method == "DELETE" and not path.endswith("/comments"):
                item_id = int(m.group(1))
                for t in ("comment", "review_log", "revision", "presence"):
                    conn.execute(f"DELETE FROM {t} WHERE item_id=?", (item_id,))
                conn.execute("DELETE FROM item WHERE id=?", (item_id,))
                conn.commit()
                return self._json({"ok": True})

            # 状态流转
            m = re.fullmatch(r"/api/items/(\d+)/status", path)
            if m and method == "POST":
                item_id = int(m.group(1))
                row = conn.execute("SELECT status FROM item WHERE id=?", (item_id,)).fetchone()
                if not row:
                    return self._error(404, "素材不存在")
                new = (body.get("status") or "").strip()
                if new not in STATUSES:
                    return self._error(400, "非法状态")
                note = (body.get("note") or "").strip()
                ts = now_iso()
                conn.execute("UPDATE item SET status=?,version=version+1,editor_name=?,editor_at=?,"
                             "updated_at=? WHERE id=?", (new, member, ts, ts, item_id))
                conn.execute("INSERT INTO review_log(item_id,actor,action,from_status,to_status,note,"
                             "created_at) VALUES(?,?,?,?,?,?,?)",
                             (item_id, member, "状态流转", row["status"], new, note, ts))
                conn.commit()
                return self._json({"ok": True, "status": new, "logs": [
                    row_to_dict(r) for r in conn.execute(
                        "SELECT * FROM review_log WHERE item_id=? ORDER BY id DESC LIMIT 60",
                        (item_id,))]})

            # 心跳
            if path == "/api/presence" and method == "POST":
                touch_presence(conn, int(body.get("item_id") or 0), member, body.get("field", ""))
                conn.commit()
                return self._json({"ok": True,
                                   "presence": get_presence(conn, int(body.get("item_id") or 0),
                                                            exclude=member)})

            # 新增批注
            m = re.fullmatch(r"/api/items/(\d+)/comments", path)
            if m and method == "POST":
                item_id = int(m.group(1))
                body_text = (body.get("body") or "").strip()
                if not body_text:
                    return self._error(400, "批注内容不能为空")
                cur = conn.execute(
                    "INSERT INTO comment(item_id,field,anchor,body,author,created_at) VALUES(?,?,?,?,?,?)",
                    (item_id, body.get("field", ""), (body.get("anchor") or "")[:300],
                     body_text, member, now_iso()))
                conn.commit()
                return self._json({"ok": True, "id": cur.lastrowid})

            # 批注解决/重开/删除
            m = re.fullmatch(r"/api/comments/(\d+)", path)
            if m and method in ("PATCH", "DELETE"):
                cid = int(m.group(1))
                if method == "DELETE":
                    conn.execute("DELETE FROM comment WHERE id=?", (cid,))
                    conn.commit()
                    return self._json({"ok": True})
                resolved = 1 if body.get("resolved") else 0
                conn.execute("UPDATE comment SET resolved=?,resolved_by=?,resolved_at=? WHERE id=?",
                             (resolved, member, now_iso(), cid))
                conn.commit()
                return self._json({"ok": True})

            # ---------- 投稿箱 ----------
            if path == "/api/submissions" and method == "POST":
                url = (body.get("url") or "").strip()
                if not re.match(r"^https?://", url):
                    return self._error(400, "链接格式不对，要以 http(s):// 开头")
                exists = conn.execute("SELECT id FROM submission WHERE url=?", (url,)).fetchone()
                if exists:
                    return self._json({"ok": True, "id": exists["id"], "duplicated": True})
                cur = conn.execute(
                    "INSERT INTO submission(url,status,submitted_by,source,created_at) "
                    "VALUES(?,?,?,?,?)",
                    (url, "待抓取", body.get("submitted_by") or member,
                     body.get("source") or "手动添加", now_iso()))
                sub_id = cur.lastrowid
                conn.commit()
                threading.Thread(target=run_fetch, args=(sub_id,), daemon=True).start()
                return self._json({"ok": True, "id": sub_id})

            m = re.fullmatch(r"/api/submissions/(\d+)/fetch", path)
            if m and method == "POST":
                sub_id = int(m.group(1))
                if not conn.execute("SELECT id FROM submission WHERE id=?", (sub_id,)).fetchone():
                    return self._error(404, "投稿不存在")
                threading.Thread(target=run_fetch, args=(sub_id,), daemon=True).start()
                return self._json({"ok": True, "status": "抓取中"})

            m = re.fullmatch(r"/api/submissions/(\d+)/promote", path)
            if m and method == "POST":
                sub_id = int(m.group(1))
                s = conn.execute("SELECT * FROM submission WHERE id=?", (sub_id,)).fetchone()
                if not s:
                    return self._error(404, "投稿不存在")
                if s["item_id"]:
                    return self._json({"ok": True, "id": s["item_id"], "existed": True})
                title = (body.get("title") or s["title"] or "未命名投稿").strip()
                raw = (s["raw_text"] or "").strip()
                ts = now_iso()
                cur = conn.execute(
                    "INSERT INTO item(title,platform,media_type,category,account,source_url,"
                    "source_author,source_date,status,note,raw_text,editor_name,editor_at,"
                    "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (title, "网站", body.get("media_type") or "文章",
                     body.get("category") or "", "领卓留学移民", s["url"],
                     s["author"] or "", (s["published"] or "")[:10], "待改写",
                     f"投稿人：{s['submitted_by'] or '未知'}（{s['source'] or '投稿箱'}）"
                     + (f"｜抓取站点：{s['site']}" if s["site"] else ""),
                     raw, member, ts, ts, ts))
                item_id = cur.lastrowid
                refresh_cjk(conn, item_id)
                conn.execute("INSERT INTO review_log(item_id,actor,action,to_status,note,created_at) "
                             "VALUES(?,?,?,?,?,?)",
                             (item_id, member, "投稿转入", "待改写",
                              f"由投稿箱 #{sub_id} 转入", ts))
                conn.execute("UPDATE submission SET status='已入库',item_id=? WHERE id=?",
                             (item_id, sub_id))
                conn.commit()
                return self._json({"ok": True, "id": item_id})

            m = re.fullmatch(r"/api/submissions/(\d+)", path)
            if m and method == "DELETE":
                conn.execute("DELETE FROM submission WHERE id=?", (int(m.group(1)),))
                conn.commit()
                return self._json({"ok": True})

            self._error(404, "unknown api")
        finally:
            conn.close()


def build_markdown(item):
    lines = [f"# {item['title']}", ""]
    meta = [("平台", item["platform"]), ("类型", item["media_type"]),
            ("栏目", item["category"]), ("账号", item["account"]),
            ("来源", item["source_url"]), ("原文作者", item["source_author"]),
            ("发布日期", item["source_date"]), ("状态", item["status"])]
    for k, v in meta:
        if v:
            lines.append(f"- {k}：{v}")
    lines.append("")
    for f in ("rewrite_long", "rewrite_script", "raw_text"):
        content = (item.get(f) or "").strip()
        if content:
            lines += [f"## {FIELD_LABELS[f]}", "", content, ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8899)
    args = ap.parse_args()

    # 输出重定向到日志文件时也按行刷新，启动横幅不会卡在缓冲区
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:  # noqa: BLE001
        pass

    init_db()
    hub_db.init_all()
    (DATA_DIR / "backups").mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    srv.daemon_threads = True
    if os.environ.get("LZ_NO_SCHEDULER") != "1":
        scheduler.start()
    print(f"领卓内容中心已启动")
    print(f"  本机：   http://127.0.0.1:{args.port}/hub")
    print(f"  局域网： http://{lan_ip()}:{args.port}/hub")
    print(f"  数据库： {DB_PATH}")
    print(f"  访问码： {'已开启' if HUB_KEY else '未设置（局域网内部模式）'}")
    print(f"  自动化： 对标扫描/飞书读取/每日备份已交给内置调度器，网页可改间隔")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
