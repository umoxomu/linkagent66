# -*- coding: utf-8 -*-
"""两个内容库的 SQLite 连接与建表。只用标准库。"""
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
BENCH_DB = DATA_DIR / "benchmark.db"
FEISHU_DB = DATA_DIR / "feishu.db"
MEDIA_DIR = DATA_DIR / "media"
RAW_DIR = DATA_DIR / "raw"
SOURCES_DIR = DATA_DIR / "sources"

# 全系统统一用北京时间（Asia/Shanghai，含历史时区规则），不依赖机器本地时区
TZ = ZoneInfo("Asia/Shanghai")
FMT = "%Y-%m-%d %H:%M:%S"

# 视频转写状态：done / running / 具体失败原因；旧的“已完成”在启动时迁移
TRANSCRIPT_DONE = "done"
TRANSCRIPT_RUNNING = "running"


def now():
    return datetime.now(TZ)


def now_iso():
    return now().strftime(FMT)


def cutoff_iso(hours):
    """N 小时前的本地时间字符串；hours<=0 返回空串（表示不设窗口）。"""
    try:
        hours = int(hours)
    except (TypeError, ValueError):
        return ""
    if hours <= 0:
        return ""
    return (now() - timedelta(hours=hours)).strftime(FMT)


_ISO_RE = re.compile(r"([+-]\d{2})(\d{2})$")


def norm_time(s, default_tz=TZ):
    """把各种来源的时间统一成东八区 "%Y-%m-%d %H:%M:%S"。

    支持 ISO 8601（含 +0000 / +00:00 / Z）、"YYYY-MM-DD HH:MM[:SS]"、纯日期。
    带偏移的时间（如 Facebook 的 UTC 时间）会换算到北京时间；不带偏移的按北京时间理解。
    无法识别返回空串，调用方据此把"时间未知"的内容排除在窗口外。
    """
    s = (s or "").strip()
    if not s:
        return ""
    raw = s.replace("Z", "+00:00")
    m = _ISO_RE.search(raw)
    if m and "T" in raw:
        raw = raw[:m.start()] + m.group(1) + ":" + m.group(2)
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=default_tz)
        return dt.astimezone(TZ).strftime(FMT)
    except ValueError:
        pass
    for fmt in (FMT, "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=default_tz).strftime(FMT)
        except ValueError:
            continue
    return ""


def connect(path):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def connect_bench():
    return connect(BENCH_DB)


def connect_feishu():
    return connect(FEISHU_DB)


def row_to_dict(row):
    return {k: row[k] for k in row.keys()} if row is not None else None


def jloads(s, default=None):
    try:
        return json.loads(s or "")
    except Exception:
        return default if default is not None else {}


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
EN_RE = re.compile(r"[A-Za-z][A-Za-z'’\-]*")


def cjk_len(s):
    return len(CJK_RE.findall(s or ""))


def en_words(s):
    return len(EN_RE.findall(s or ""))


BENCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS account (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    platform     TEXT NOT NULL,
    name         TEXT NOT NULL,
    side         TEXT DEFAULT 'C',
    tier         TEXT DEFAULT '',
    handle       TEXT DEFAULT '',
    profile_url  TEXT DEFAULT '',
    search_url   TEXT DEFAULT '',
    resolved_url TEXT DEFAULT '',
    followers    TEXT DEFAULT '',
    account_type TEXT DEFAULT '',
    business     TEXT DEFAULT '',
    positioning  TEXT DEFAULT '',
    content_form TEXT DEFAULT '',
    borrow       TEXT DEFAULT '',
    weakness     TEXT DEFAULT '',
    notes        TEXT DEFAULT '',
    seed_urls    TEXT DEFAULT '[]',
    source_file  TEXT DEFAULT '',
    source_sheets TEXT DEFAULT '',
    discovery    TEXT DEFAULT 'auto',
    status       TEXT DEFAULT '待扫描',
    last_scan_at TEXT DEFAULT '',
    last_error   TEXT DEFAULT '',
    created_at   TEXT,
    updated_at   TEXT,
    UNIQUE(platform, name)
);

CREATE TABLE IF NOT EXISTS post (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id   INTEGER NOT NULL,
    platform     TEXT NOT NULL,
    post_id      TEXT NOT NULL,
    url          TEXT DEFAULT '',
    title        TEXT DEFAULT '',
    text         TEXT DEFAULT '',
    author       TEXT DEFAULT '',
    published_at TEXT DEFAULT '',
    published_raw TEXT DEFAULT '',
    likes        INTEGER DEFAULT 0,
    comments     INTEGER DEFAULT 0,
    collects     INTEGER DEFAULT 0,
    shares       INTEGER DEFAULT 0,
    views        INTEGER DEFAULT 0,
    duration     INTEGER DEFAULT 0,
    media_type   TEXT DEFAULT '',
    cover_path   TEXT DEFAULT '',
    video_path   TEXT DEFAULT '',
    audio_path   TEXT DEFAULT '',
    transcript   TEXT DEFAULT '',
    transcript_status TEXT DEFAULT '',
    raw_path     TEXT DEFAULT '',
    extra        TEXT DEFAULT '{}',
    first_seen_at TEXT,
    content_hash TEXT DEFAULT '',
    UNIQUE(platform, post_id)
);
CREATE INDEX IF NOT EXISTS idx_post_account ON post(account_id);
CREATE INDEX IF NOT EXISTS idx_post_pub ON post(published_at);

CREATE TABLE IF NOT EXISTS scan_run (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    platform       TEXT DEFAULT '',
    scope          TEXT DEFAULT '',
    started_at     TEXT,
    finished_at    TEXT,
    accounts_total INTEGER DEFAULT 0,
    accounts_ok    INTEGER DEFAULT 0,
    accounts_fail  INTEGER DEFAULT 0,
    posts_new      INTEGER DEFAULT 0,
    posts_seen     INTEGER DEFAULT 0,
    errors         TEXT DEFAULT '',
    status         TEXT DEFAULT 'running'
);

CREATE TABLE IF NOT EXISTS report (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    report_date  TEXT NOT NULL,
    title        TEXT DEFAULT '',
    range_start  TEXT DEFAULT '',
    range_end    TEXT DEFAULT '',
    body_md      TEXT DEFAULT '',
    meta         TEXT DEFAULT '{}',
    status       TEXT DEFAULT 'draft',
    created_at   TEXT,
    updated_at   TEXT,
    UNIQUE(report_date)
);

CREATE TABLE IF NOT EXISTS comment (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type  TEXT NOT NULL,
    target_id    INTEGER NOT NULL,
    author       TEXT DEFAULT '',
    body         TEXT NOT NULL,
    rating       INTEGER DEFAULT 0,
    tags         TEXT DEFAULT '',
    resolved     INTEGER DEFAULT 0,
    resolved_by  TEXT DEFAULT '',
    resolved_at  TEXT,
    created_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_bcomment_target ON comment(target_type, target_id);

CREATE TABLE IF NOT EXISTS feedback_note (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    note_date          TEXT NOT NULL,
    body_md            TEXT DEFAULT '',
    source             TEXT DEFAULT '',
    source_comment_ids TEXT DEFAULT '',
    created_at         TEXT
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

FEISHU_SCHEMA = """
CREATE TABLE IF NOT EXISTS link (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url         TEXT NOT NULL UNIQUE,
    chat_id     TEXT DEFAULT '',
    chat_name   TEXT DEFAULT '',
    message_id  TEXT DEFAULT '',
    sender      TEXT DEFAULT '',
    sent_at     TEXT DEFAULT '',
    status      TEXT DEFAULT '待抓取',
    error       TEXT DEFAULT '',
    title       TEXT DEFAULT '',
    site        TEXT DEFAULT '',
    author      TEXT DEFAULT '',
    published   TEXT DEFAULT '',
    lang        TEXT DEFAULT '',
    raw_text    TEXT DEFAULT '',
    html_path   TEXT DEFAULT '',
    cjk_len     INTEGER DEFAULT 0,
    en_words    INTEGER DEFAULT 0,
    fetched_at  TEXT,
    created_at  TEXT,
    updated_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_link_status ON link(status);

CREATE TABLE IF NOT EXISTS rewrite (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    link_id       INTEGER NOT NULL UNIQUE,
    title         TEXT DEFAULT '',
    body_md       TEXT DEFAULT '',
    tags          TEXT DEFAULT '',
    images        TEXT DEFAULT '[]',
    cover_path    TEXT DEFAULT '',
    status        TEXT DEFAULT '待审核',
    style_version TEXT DEFAULT '',
    feedback_note TEXT DEFAULT '',
    created_at    TEXT,
    updated_at    TEXT
);

CREATE TABLE IF NOT EXISTS comment (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL,
    target_id   INTEGER NOT NULL,
    author      TEXT DEFAULT '',
    body        TEXT NOT NULL,
    rating      INTEGER DEFAULT 0,
    tags        TEXT DEFAULT '',
    resolved    INTEGER DEFAULT 0,
    resolved_by TEXT DEFAULT '',
    resolved_at TEXT,
    created_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_fcomment_target ON comment(target_type, target_id);

CREATE TABLE IF NOT EXISTS feedback_note (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    note_date          TEXT NOT NULL,
    body_md            TEXT DEFAULT '',
    source             TEXT DEFAULT '',
    source_comment_ids TEXT DEFAULT '',
    created_at         TEXT
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def init_all():
    for d in (DATA_DIR, MEDIA_DIR, RAW_DIR, SOURCES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    cb = connect_bench()
    cb.executescript(BENCH_SCHEMA)
    cb.commit()
    cb.close()
    cf = connect_feishu()
    cf.executescript(FEISHU_SCHEMA)
    cf.commit()
    cf.close()


def get_meta(conn, key, default=""):
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_meta(conn, key, value):
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, str(value)))


if __name__ == "__main__":
    init_all()
    print("initialized:", BENCH_DB, FEISHU_DB)