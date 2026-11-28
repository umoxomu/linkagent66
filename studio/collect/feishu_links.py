#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""飞书投稿群 → 链接入库 → 浏览器渲染抓正文。

用法：
    python studio/collect/feishu_links.py --once            # 扫群 + 抓待抓取
    python studio/collect/feishu_links.py --once --no-fetch # 只扫群
    python studio/collect/feishu_links.py --fetch-id 12     # 单条重抓
"""
import argparse
import json
import subprocess
import sys
import urllib.parse
from pathlib import Path

STUDIO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(STUDIO_DIR))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from hub import db  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import feishu_api as fa  # noqa: E402

STATE_FILE = db.DATA_DIR / "feishu_links_state.json"
FETCH_WEB = STUDIO_DIR / "fetch_web.py"


def log(msg):
    print(f"[{db.now_iso()}] {msg}", flush=True)


def _load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_state(state):
    db.DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def scan_group(conn):
    conf = fa.load_json(fa.CONF_FILE, {})
    chat_id = conf.get("chat_id") or ""
    if not chat_id:
        log("还没绑定飞书群，先运行 studio/scan_feishu.py --bind oc_xxx")
        return 0
    state = _load_state()
    start = state.get("last_ts") or ""
    msgs, err = fa.fetch_messages(chat_id, start, page_all=bool(start))
    if err:
        log(f"读飞书消息失败：{err}")
        log("  需要 lark-cli 具备 im:message 读权限并完成设备授权")
        return 3
    if not msgs:
        log("飞书群没有新消息")
        return 0

    newest, added, dup = None, 0, 0
    for m in msgs:
        mt = fa.msg_time(m)
        if mt and (newest is None or mt > newest):
            newest = mt
        urls = fa.extract_urls(m)
        if not urls:
            continue
        who = fa.sender_name(m)
        mid = m.get("message_id") or m.get("id") or ""
        sent_at = mt.strftime("%Y-%m-%d %H:%M:%S") if mt else ""
        for u in urls:
            ts = db.now_iso()
            cur = conn.execute(
                """INSERT OR IGNORE INTO link(url,chat_id,chat_name,message_id,sender,sent_at,
                   status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (u, chat_id, conf.get("chat_name") or "", mid, who, sent_at,
                 "待抓取", ts, ts))
            if cur.rowcount:
                added += 1
                log(f"  新增链接 ← {who}：{u}")
            else:
                dup += 1
    conn.commit()

    if newest:
        state["last_ts"] = (newest - fa.timedelta(seconds=60)).isoformat(timespec="seconds")
    state["last_run"] = db.now_iso()
    state["last_result"] = {"added": added, "dup": dup, "messages": len(msgs)}
    _save_state(state)
    log(f"扫群完成：消息 {len(msgs)}，新链接 {added}，已存在 {dup}")
    return 0


def fetch_one(conn, lid):
    row = conn.execute("SELECT * FROM link WHERE id=?", (lid,)).fetchone()
    if not row:
        return False, "链接不存在"
    url = row["url"]
    html_rel = f"raw/web/link_{lid}.html"
    html_abs = db.DATA_DIR / html_rel
    conn.execute("UPDATE link SET status='抓取中',error='',updated_at=? WHERE id=?",
                 (db.now_iso(), lid))
    conn.commit()
    try:
        p = subprocess.run(
            [sys.executable, str(FETCH_WEB), url, "--save-html", str(html_abs)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
        text = (p.stdout or "").strip()
        lines = [x for x in (p.stderr or "").strip().splitlines() if x.strip()]
        meta = {}
        if lines:
            try:
                meta = json.loads(lines[-1])
            except Exception:  # noqa: BLE001
                meta = {}
        ok = bool(text) and len(text) >= 300
        status = "待改写" if ok else "抓取失败"
        err = "" if ok else (meta.get("reason") or f"正文过短（{len(text)} 字符）")
        conn.execute(
            """UPDATE link SET status=?,error=?,title=?,site=?,author=?,published=?,lang=?,
               raw_text=?,html_path=?,cjk_len=?,en_words=?,fetched_at=?,updated_at=? WHERE id=?""",
            (status, err, meta.get("title") or "", meta.get("site") or "",
             meta.get("author") or "", meta.get("published") or "", meta.get("lang") or "",
             text, html_rel if html_abs.exists() else "", db.cjk_len(text),
             db.en_words(text), db.now_iso(), db.now_iso(), lid))
        conn.commit()
        log(f"  {'✓' if ok else '✗'} #{lid} {meta.get('title') or url}：{len(text)} 字符")
        return ok, err
    except subprocess.TimeoutExpired:
        conn.execute("UPDATE link SET status='抓取失败',error='抓取超时',updated_at=? WHERE id=?",
                     (db.now_iso(), lid))
        conn.commit()
        return False, "抓取超时"
    except Exception as e:  # noqa: BLE001
        conn.execute("UPDATE link SET status='抓取失败',error=?,updated_at=? WHERE id=?",
                     (f"{type(e).__name__}: {str(e)[:150]}", db.now_iso(), lid))
        conn.commit()
        return False, str(e)


def main():
    ap = argparse.ArgumentParser(description="飞书链接采集")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--fetch-id", type=int, default=0)
    ap.add_argument("--limit", type=int, default=10, help="本轮最多抓几条")
    ap.add_argument("--no-fetch", action="store_true", help="只扫群不抓正文")
    args = ap.parse_args()

    conn = db.connect_feishu()
    try:
        if args.fetch_id:
            ok, err = fetch_one(conn, args.fetch_id)
            return 0 if ok else 1

        rc = scan_group(conn)
        if rc != 0:
            return rc
        if args.no_fetch:
            return 0

        pending = [r["id"] for r in conn.execute(
            "SELECT id FROM link WHERE status IN ('待抓取','抓取失败') ORDER BY id LIMIT ?",
            (max(0, args.limit),))]
        if not pending:
            log("没有待抓取的链接")
            return 0
        log(f"抓取正文 {len(pending)} 条 …")
        fail = 0
        for lid in pending:
            ok, _ = fetch_one(conn, lid)
            fail += 0 if ok else 1
        log(f"抓取完成：成功 {len(pending) - fail}，失败 {fail}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())