#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""对标账号采集：渲染 → 解析 → 入库 → 下载视频 → Whisper 转写。

用法：
    python studio/collect/bench_scan.py --platform bilibili --hours 48 --limit 5
    python studio/collect/bench_scan.py --account-id 12 --dry-run
    python studio/collect/bench_scan.py --platform all --no-media
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

COLLECT_DIR = Path(__file__).resolve().parent
STUDIO_DIR = COLLECT_DIR.parent
ROOT_DIR = STUDIO_DIR.parent
sys.path.insert(0, str(STUDIO_DIR))
sys.path.insert(0, str(COLLECT_DIR))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from hub import db  # noqa: E402
from browser import Session, BrowserBusy, rel_to_data  # noqa: E402
from platforms import ADAPTERS, PLATFORM_NAMES  # noqa: E402

# 转写解释器：优先环境变量，换机器只改 LZ_WHISPER_PY，不用动代码
WHISPER_PY = Path(os.environ.get(
    "LZ_WHISPER_PY",
    r"C:\Users\T\.workbuddy\binaries\python\envs\whisper\Scripts\python.exe"))
TRANSCRIBE = ROOT_DIR / "skill" / "scripts" / "transcribe_fw.py"

# 本轮先跳过 B站（风控会返回空列表）；需要时显式 --platform bilibili
DEFAULT_PLATFORMS = ("zhihu", "facebook")


def log(msg):
    print(f"[{db.now_iso()}] {msg}", flush=True)


def _cutoff(hours):
    return db.cutoff_iso(hours)


def _upsert_post(conn, acc_id, p, now):
    row = conn.execute(
        "SELECT id FROM post WHERE platform=? AND post_id=?",
        (p["platform"], p["post_id"])).fetchone()
    if row:
        conn.execute(
            """UPDATE post SET account_id=?,url=?,title=?,text=?,author=?,published_at=?,
               published_raw=?,likes=?,comments=?,collects=?,shares=?,views=?,duration=?,
               media_type=?,raw_path=?,extra=? WHERE id=?""",
            (acc_id, p.get("url", ""), p.get("title", ""), p.get("text", ""),
             p.get("author", ""), p.get("published_at", ""), p.get("published_raw", ""),
             p.get("likes", 0), p.get("comments", 0), p.get("collects", 0),
             p.get("shares", 0), p.get("views", 0), p.get("duration", 0),
             p.get("media_type", ""), p.get("raw_path", ""),
             json.dumps(p.get("extra") or {}, ensure_ascii=False), row["id"]))
        return row["id"], False
    cur = conn.execute(
        """INSERT INTO post(account_id,platform,post_id,url,title,text,author,published_at,
           published_raw,likes,comments,collects,shares,views,duration,media_type,raw_path,
           extra,first_seen_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (acc_id, p["platform"], p["post_id"], p.get("url", ""), p.get("title", ""),
         p.get("text", ""), p.get("author", ""), p.get("published_at", ""),
         p.get("published_raw", ""), p.get("likes", 0), p.get("comments", 0),
         p.get("collects", 0), p.get("shares", 0), p.get("views", 0),
         p.get("duration", 0), p.get("media_type", ""), p.get("raw_path", ""),
         json.dumps(p.get("extra") or {}, ensure_ascii=False), now))
    return cur.lastrowid, True


def _transcribe(conn, pid, media_path):
    outdir = db.RAW_DIR / "transcripts" / media_path.parent.name / media_path.stem
    conn.execute("UPDATE post SET transcript_status=? WHERE id=?", (db.TRANSCRIPT_RUNNING, pid))
    conn.commit()
    if not WHISPER_PY.exists() or not TRANSCRIBE.exists():
        conn.execute("UPDATE post SET transcript_status='转写环境缺失' WHERE id=?", (pid,))
        conn.commit()
        return
    try:
        p = subprocess.run(
            [str(WHISPER_PY), str(TRANSCRIBE), str(media_path), str(outdir),
             "--model", "medium", "--language", "zh"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
        plain = outdir / (media_path.stem + ".plain.txt")
        if p.returncode == 0 and plain.exists():
            text = plain.read_text(encoding="utf-8").strip()
            conn.execute("UPDATE post SET transcript=?,transcript_status=? WHERE id=?",
                         (text, db.TRANSCRIPT_DONE, pid))
        else:
            tail = (p.stdout or p.stderr or "").strip().splitlines()[-1:] or [""]
            conn.execute("UPDATE post SET transcript_status=? WHERE id=?",
                         (f"转写失败 {p.returncode} {tail[0][:80]}", pid))
    except subprocess.TimeoutExpired:
        conn.execute("UPDATE post SET transcript_status='转写超时' WHERE id=?", (pid,))
    except Exception as e:  # noqa: BLE001
        conn.execute("UPDATE post SET transcript_status=? WHERE id=?",
                     (f"转写异常 {type(e).__name__}", pid))
    conn.commit()


def _grab_media(session, conn, adapter, pid, post, cfg):
    row = conn.execute("SELECT * FROM post WHERE id=?", (pid,)).fetchone()
    if not row:
        return
    # 硬闸门：只下载 48h 窗口内、且发布时间明确的内容
    cutoff = _cutoff(getattr(cfg, "hours", 48))
    pub = post.get("published_at") or ""
    if cutoff and (not pub or pub < cutoff):
        return
    m = adapter.media(session, post)
    media_path = None

    cover_url = post.get("cover_url") or ""
    if cover_url and not row["cover_path"]:
        dest = db.MEDIA_DIR / post["platform"] / f"{post['post_id']}.jpg"
        try:
            session.download(cover_url, dest, referer=post.get("url", ""), timeout=60)
            conn.execute("UPDATE post SET cover_path=? WHERE id=?",
                         (rel_to_data(dest), pid))
        except Exception:  # noqa: BLE001
            pass

    if m and m.get("video_url"):
        dest = db.MEDIA_DIR / post["platform"] / f"{post['post_id']}.mp4"
        if not dest.exists() or dest.stat().st_size < 1024:
            try:
                size = session.download(m["video_url"], dest, referer=post.get("url", ""))
                log(f"    视频 {size/1048576:.1f}MB → {rel_to_data(dest)}")
            except Exception as e:  # noqa: BLE001
                conn.execute("UPDATE post SET transcript_status=? WHERE id=?",
                             (f"视频下载失败 {str(e)[:60]}", pid))
                conn.commit()
                return
        conn.execute("UPDATE post SET video_path=?,duration=? WHERE id=?",
                     (rel_to_data(dest), m.get("duration") or row["duration"], pid))
        media_path = dest
    elif m and m.get("audio_url"):
        dest = db.MEDIA_DIR / post["platform"] / f"{post['post_id']}.m4a"
        if not dest.exists() or dest.stat().st_size < 1024:
            try:
                size = session.download(m["audio_url"], dest, referer=post.get("url", ""))
                log(f"    音频 {size/1048576:.1f}MB → {rel_to_data(dest)}")
            except Exception as e:  # noqa: BLE001
                conn.execute("UPDATE post SET transcript_status=? WHERE id=?",
                             (f"音频下载失败 {str(e)[:60]}", pid))
                conn.commit()
                return
        conn.execute("UPDATE post SET audio_path=?,duration=? WHERE id=?",
                     (rel_to_data(dest), m.get("duration") or row["duration"], pid))
        media_path = dest
    elif m and m.get("error"):
        conn.execute("UPDATE post SET transcript_status=? WHERE id=?",
                     (str(m["error"])[:100], pid))

    conn.commit()
    if media_path and not cfg.no_transcribe:
        log(f"    转写 {post['post_id']} …")
        _transcribe(conn, pid, media_path)


def scan_account(session, conn, adapter, acc, args, stats, errors):
    name = acc["name"]
    try:
        res = adapter.collect(session, acc, args) or {}
    except Exception as e:  # noqa: BLE001
        res = {"error": f"{type(e).__name__}: {str(e)[:160]}"}

    now = db.now_iso()
    acc_up = res.get("account") or {}
    if acc_up.get("resolved_url") or acc_up.get("followers"):
        sets, vals = [], []
        if acc_up.get("resolved_url"):
            sets.append("resolved_url=?")
            vals.append(acc_up["resolved_url"])
        if acc_up.get("followers"):
            sets.append("followers=?")
            vals.append(str(acc_up["followers"]))
        vals.append(acc["id"])
        conn.execute(f"UPDATE account SET {','.join(sets)} WHERE id=?", vals)
        conn.commit()

    if res.get("error"):
        conn.execute("UPDATE account SET last_scan_at=?,last_error=?,status='扫描失败' WHERE id=?",
                     (now, res["error"][:300], acc["id"]))
        conn.commit()
        stats["fail"] += 1
        errors.append({"account": name, "platform": acc["platform"], "error": res["error"][:300]})
        log(f"  ✗ {name}：{res['error']}")
        return

    sets, vals = ["last_scan_at=?", "last_error=''", "status='已扫描'",
                  "updated_at=?"], [now, now]
    if acc_up.get("resolved_url"):
        sets.append("resolved_url=?")
        vals.append(acc_up["resolved_url"])
    if acc_up.get("followers"):
        sets.append("followers=?")
        vals.append(str(acc_up["followers"]))
    vals.append(acc["id"])
    conn.execute(f"UPDATE account SET {','.join(sets)} WHERE id=?", vals)
    conn.commit()

    cutoff = _cutoff(args.hours)
    posts = res.get("posts") or []
    # 硬闸门：发布时间明确且落在窗口内才入库/下载；时间未知一律当窗口外
    in_window = [p for p in posts if p.get("published_at")
                 and (not cutoff or p["published_at"] >= cutoff)]
    skipped = len(posts) - len(in_window)

    new, seen = 0, 0
    videos = 0
    for p in in_window:
        if args.dry_run:
            log(f"    [dry] {p.get('published_at')} {p.get('title') or p['post_id']}")
            new += 1
            continue
        pid, is_new = _upsert_post(conn, acc["id"], p, now)
        conn.commit()
        new += 1 if is_new else 0
        seen += 0 if is_new else 1
        if not args.no_media and p.get("media_type") == "video":
            if videos >= args.max_videos:
                continue
            row = conn.execute("SELECT video_path,audio_path,transcript FROM post WHERE id=?",
                               (pid,)).fetchone()
            if row["transcript"]:
                continue
            videos += 1
            _grab_media(session, conn, adapter, pid, p, args)

    stats["ok"] += 1
    stats["new"] += new
    stats["seen"] += seen
    extra = f"，窗口外/无发布时间 {skipped}（不下载）" if skipped else ""
    if res.get("truncated"):
        extra += "，首页 30 条全在窗口内（可能需翻页）"
    log(f"  ✓ {name}：{len(posts)} 条，窗口内 {len(in_window)}，新增 {new}，已见 {seen}{extra}")
    if res.get("truncated"):
        errors.append({"account": name, "platform": acc["platform"],
                       "error": "空间首页 30 条全部落在 48h 内，可能漏掉更早或更晚内容"})


def main():
    ap = argparse.ArgumentParser(description="对标账号采集")
    ap.add_argument("--platform", default="all",
                    help="bilibili / zhihu / facebook / all")
    ap.add_argument("--hours", type=int, default=48, help="只收最近 N 小时（0=不限）")
    ap.add_argument("--limit", type=int, default=0, help="每个平台最多扫几个账号（0=全部）")
    ap.add_argument("--account-id", default="", help="指定账号 id，逗号分隔")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-media", action="store_true", help="不下载视频/音频")
    ap.add_argument("--no-transcribe", action="store_true")
    ap.add_argument("--max-videos", type=int, default=8, help="单次最多处理几个视频")
    ap.add_argument("--headed", action="store_true", help="[已默认] 显示浏览器窗口（B站风控要求）")
    ap.add_argument("--headless", action="store_true", help="无头模式（B站可能被风控拦成空列表）")
    args = ap.parse_args()

    raw = (args.platform or "").strip()
    if raw in ("all", ""):
        platforms = list(DEFAULT_PLATFORMS)
        log("本轮跳过 B站（如需采集：--platform bilibili）")
    else:
        names = [p.strip() for p in raw.replace("，", ",").split(",") if p.strip()]
        bad = [p for p in names if p not in ADAPTERS]
        if bad:
            log(f"平台 {'、'.join(bad)} 还没接入浏览器采集（抖音/小红书走 MediaCrawler，公众号靠飞书链接）")
            return 2
        platforms = names

    conn = db.connect_bench()
    run_cur = conn.execute(
        "INSERT INTO scan_run(platform,scope,started_at,status) VALUES(?,?,?,'running')",
        (args.platform, f"hours={args.hours}", db.now_iso()))
    run_id = run_cur.lastrowid
    conn.commit()

    stats = {"ok": 0, "fail": 0, "new": 0, "seen": 0}
    errors = []
    try:
        with Session(headless=bool(args.headless)) as session:
            for platform in platforms:
                adapter = ADAPTERS[platform]
                sql = "SELECT * FROM account WHERE platform=?"
                vals = [platform]
                if args.account_id.strip():
                    ids = [int(x) for x in args.account_id.replace("，", ",").split(",") if x.strip().isdigit()]
                    if ids:
                        sql += f" AND id IN ({','.join('?' * len(ids))})"
                        vals += ids
                sql += " ORDER BY CASE side WHEN 'C' THEN 0 ELSE 1 END, id"
                if args.limit:
                    sql += f" LIMIT {int(args.limit)}"
                accounts = [db.row_to_dict(r) for r in conn.execute(sql, vals)]
                if not accounts:
                    log(f"{PLATFORM_NAMES.get(platform, platform)}：没有待扫账号")
                    continue
                log(f"== {PLATFORM_NAMES.get(platform, platform)}：{len(accounts)} 个账号 ==")
                for i, acc in enumerate(accounts, 1):
                    log(f"[{i}/{len(accounts)}] {acc['name']}")
                    scan_account(session, conn, adapter, acc, args, stats, errors)
                    time.sleep(1.2)
    except BrowserBusy as e:
        log(str(e))
        conn.execute("UPDATE scan_run SET finished_at=?,status='失败',errors=? WHERE id=?",
                     (db.now_iso(), str(e), run_id))
        conn.commit()
        conn.close()
        return 3
    finally:
        try:
            conn.execute(
                """UPDATE scan_run SET finished_at=?,accounts_total=?,accounts_ok=?,
                   accounts_fail=?,posts_new=?,posts_seen=?,errors=?,status=? WHERE id=?""",
                (db.now_iso(), stats["ok"] + stats["fail"], stats["ok"], stats["fail"],
                 stats["new"], stats["seen"],
                 json.dumps(errors[:50], ensure_ascii=False),
                 "完成" if stats["fail"] == 0 else "部分失败", run_id))
            conn.commit()
        finally:
            conn.close()

    log(f"完成：成功 {stats['ok']}，失败 {stats['fail']}，新增内容 {stats['new']}，已见 {stats['seen']}")
    return 0 if stats["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())