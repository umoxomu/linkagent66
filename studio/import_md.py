#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
把已生成的 markdown 稿件导入审阅台。

用法：
    python studio/import_md.py work/loop-test/article.md
    python studio/import_md.py work/loop-test/article.md --url "https://..." --platform 网站 --type 文章 --category 签证政策
    python studio/import_md.py --scan work          # 扫描目录下所有 .md
"""
import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "studio.db"
TZ = timezone(timedelta(hours=8))

SECTION_MAP = {
    "原文文字稿": "raw_text",
    "原文": "raw_text",
    "逐字稿": "raw_text",
    "改写长文稿": "rewrite_long",
    "改写长文": "rewrite_long",
    "长文稿": "rewrite_long",
    "口播稿": "rewrite_script",
    "口播改写": "rewrite_script",
    "口播逐字稿": "script_original",
}


def now_iso():
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def cjk_len(s):
    return len(CJK_RE.findall(s or ""))


def set_cjk(conn, item_id):
    r = conn.execute("SELECT raw_text,rewrite_long,rewrite_script FROM item WHERE id=?",
                     (item_id,)).fetchone()
    conn.execute("UPDATE item SET cjk_raw=?,cjk_long=?,cjk_script=? WHERE id=?",
                 (cjk_len(r["raw_text"]), cjk_len(r["rewrite_long"]),
                  cjk_len(r["rewrite_script"]), item_id))


def parse_md(path: Path):
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    title = ""
    sections = {k: [] for k in set(SECTION_MAP.values())}
    current = None
    preamble = []

    for line in lines:
        m = re.match(r"^(#{1,3})\s+(.+?)\s*$", line)
        if m:
            level, head = len(m.group(1)), m.group(2).strip()
            if level == 1 and not title:
                title = head
                continue
            key = None
            for k, v in SECTION_MAP.items():
                if head == k or head.startswith(k):
                    key = v
                    break
            if key:
                current = key
                continue
            if level <= 2:
                # 未知二级标题，归入当前段
                if current:
                    sections[current].append(line)
                else:
                    preamble.append(line)
                continue
        if current:
            sections[current].append(line)
        else:
            preamble.append(line)

    out = {k: "\n".join(v).strip() for k, v in sections.items()}
    if not out.get("raw_text"):
        out["raw_text"] = "\n".join(preamble).strip()
    return title or path.stem, out


def insert(conn, title, sections, meta):
    exists = conn.execute("SELECT id FROM item WHERE title=?", (title,)).fetchone()
    ts = now_iso()
    if exists:
        conn.execute(
            "UPDATE item SET raw_text=?,rewrite_long=?,rewrite_script=?,script_original=?,"
            "source_url=?,platform=?,media_type=?,category=?,note=?,version=version+1,updated_at=? "
            "WHERE id=?",
            (sections.get("raw_text", ""), sections.get("rewrite_long", ""),
             sections.get("rewrite_script", ""), sections.get("script_original", ""),
             meta["url"], meta["platform"], meta["type"], meta["category"], meta["note"],
             ts, exists["id"]))
        set_cjk(conn, exists["id"])
        conn.commit()
        return exists["id"], "更新"
    cur = conn.execute(
        "INSERT INTO item(title,platform,media_type,category,account,source_url,source_author,"
        "source_date,status,note,raw_text,rewrite_long,rewrite_script,script_original,"
        "editor_name,editor_at,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (title, meta["platform"], meta["type"], meta["category"], meta["account"],
         meta["url"], meta["author"], meta["date"], meta["status"], meta["note"],
         sections.get("raw_text", ""), sections.get("rewrite_long", ""),
         sections.get("rewrite_script", ""), sections.get("script_original", ""),
         meta["editor"], ts, ts, ts))
    set_cjk(conn, cur.lastrowid)
    conn.execute("INSERT INTO review_log(item_id,actor,action,to_status,note,created_at) "
                 "VALUES(?,?,?,?,?,?)",
                 (cur.lastrowid, meta["editor"], "导入稿件", meta["status"],
                  f"来源文件 {meta['file']}", ts))
    conn.commit()
    return cur.lastrowid, "新建"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?", help="markdown 文件路径")
    ap.add_argument("--scan", help="扫描目录下所有 .md")
    ap.add_argument("--url", default="")
    ap.add_argument("--platform", default="网站")
    ap.add_argument("--type", default="文章", choices=["文章", "图文", "视频"])
    ap.add_argument("--category", default="签证政策")
    ap.add_argument("--account", default="领卓留学移民")
    ap.add_argument("--author", default="")
    ap.add_argument("--date", default="")
    ap.add_argument("--status", default="待审核")
    ap.add_argument("--note", default="")
    ap.add_argument("--editor", default="系统导入")
    ap.add_argument("--submission", type=int, help="关联的投稿 id（自动出稿用）")
    ap.add_argument("--db", help="指定数据库（测试用）")
    args = ap.parse_args()

    db_path = Path(args.db) if args.db else DB_PATH
    if not db_path.exists():
        sys.exit(f"数据库不存在，请先启动一次服务：python {BASE_DIR / 'app.py'}")

    files = []
    if args.scan:
        files = sorted(Path(args.scan).rglob("*.md"))
    elif args.file:
        files = [Path(args.file)]
    else:
        sys.exit("请给出文件路径或用 --scan 指定目录")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # 从投稿带出元数据，省得调用方重复传
    sub = None
    if args.submission:
        sub = conn.execute("SELECT * FROM submission WHERE id=?",
                           (args.submission,)).fetchone()
        if not sub:
            sys.exit(f"投稿 #{args.submission} 不存在")

    for f in files:
        if not f.is_file():
            continue
        title, sections = parse_md(f)
        if sub:
            # 投稿原文兜底：agent 若未在 md 里重贴原文，用抓取到的正文
            if not sections.get("raw_text"):
                sections["raw_text"] = sub["raw_text"] or ""
            args.url = args.url or (sub["url"] or "")
            args.author = args.author or (sub["author"] or "")
            args.date = args.date or (sub["published"] or "")
        meta = {
            "url": args.url, "platform": args.platform, "type": args.type,
            "category": args.category, "account": args.account, "author": args.author,
            "date": args.date, "status": args.status, "note": args.note,
            "editor": args.editor, "file": f.name,
        }
        iid, act = insert(conn, title, sections, meta)
        if sub:
            conn.execute("UPDATE submission SET status='已出稿',item_id=? WHERE id=?",
                         (iid, sub["id"]))
            conn.commit()
            sub = None
        print(f"[{act}] #{iid}  {title}  "
              f"(原文 {len(sections.get('raw_text',''))} / "
              f"长文 {len(sections.get('rewrite_long',''))} / "
              f"口播 {len(sections.get('rewrite_script',''))} 字)")
    conn.close()


if __name__ == "__main__":
    main()
