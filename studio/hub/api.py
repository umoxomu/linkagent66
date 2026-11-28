# -*- coding: utf-8 -*-
"""内容中心 HTTP API。由 studio/app.py 调用，复用它的 _json/_send/_member。"""
import io
import json
import mimetypes
import re
import shutil
import urllib.parse
import zipfile
from pathlib import Path

from hub import db, notify, runners, scheduler, settings

PLATFORMS = {
    "bilibili": "B站",
    "xiaohongshu": "小红书",
    "douyin": "抖音",
    "wechat": "公众号",
    "zhihu": "知乎",
    "facebook": "Facebook",
}

# 目前真正接了浏览器采集适配器的平台（与 collect/platforms/__init__.py 保持一致）
SCANNABLE = ("bilibili", "zhihu", "facebook")

STATUS_FEISHU = ["待抓取", "抓取中", "已抓取", "抓取失败", "待改写", "已改写", "已发布", "已排除"]


def _qs(qs, key, default=""):
    v = qs.get(key)
    if isinstance(v, (list, tuple)):
        return v[0] if v else default
    return default if v is None or v == "" else v


def _int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def _like(q):
    return f"%{(q or '').strip()}%"


def _excerpt(text, n=120):
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:n] + ("…" if len(text) > n else "")


def _post_dict(r, full=False):
    d = db.row_to_dict(r)
    if not full:
        d["text"] = _excerpt(d.get("text"), 160)
        d["transcript"] = _excerpt(d.get("transcript"), 120)
    return d


def _comment_list(conn, target_type, target_id):
    return [db.row_to_dict(r) for r in conn.execute(
        "SELECT * FROM comment WHERE target_type=? AND target_id=? ORDER BY id DESC",
        (target_type, target_id))]


# ---------------------------------------------------------------- 对标库

def bench_summary(conn):
    h48s = db.cutoff_iso(48)
    accounts_by_platform = {}
    for r in conn.execute("SELECT platform, COUNT(*) n FROM account GROUP BY platform"):
        accounts_by_platform[r["platform"]] = r["n"]
    accounts = sum(accounts_by_platform.values())
    scannable = sum(n for p, n in accounts_by_platform.items() if p in SCANNABLE)
    unsupported = {p: n for p, n in accounts_by_platform.items() if p not in SCANNABLE}
    posts = conn.execute("SELECT COUNT(*) FROM post").fetchone()[0]
    new48 = conn.execute("SELECT COUNT(*) FROM post WHERE published_at>=?", (h48s,)).fetchone()[0]
    reports = conn.execute("SELECT COUNT(*) FROM report").fetchone()[0]
    last = conn.execute("SELECT * FROM scan_run ORDER BY id DESC LIMIT 1").fetchone()
    last_report = conn.execute(
        "SELECT id,title,report_date,created_at FROM report ORDER BY id DESC LIMIT 1").fetchone()
    by_platform = {}
    for r in conn.execute(
            "SELECT platform, COUNT(*) n FROM post WHERE published_at>=? GROUP BY platform", (h48s,)):
        by_platform[r["platform"]] = r["n"]
    return {
        "accounts": accounts, "scannable_accounts": scannable,
        "unsupported_accounts": sum(unsupported.values()),
        "accounts_by_platform": accounts_by_platform,
        "scannable_platforms": list(SCANNABLE),
        "unsupported": unsupported,
        "posts": posts, "new_48h": new48, "reports": reports,
        "by_platform": by_platform,
        "last_scan": db.row_to_dict(last) if last else None,
        "last_report": db.row_to_dict(last_report) if last_report else None,
        "server_time": db.now_iso(),
    }


def bench_accounts(conn, qs):
    where, args = ["1=1"], []
    platform = _qs(qs, "platform")
    side = _qs(qs, "side")
    q = _qs(qs, "q")
    if platform:
        where.append("platform=?")
        args.append(platform)
    if side:
        where.append("side LIKE ?")
        args.append(f"%{side}%")
    if q:
        where.append("(name LIKE ? OR handle LIKE ? OR positioning LIKE ? OR business LIKE ?)")
        args += [_like(q)] * 4
    sql = f"""SELECT a.*,
              (SELECT COUNT(*) FROM post p WHERE p.account_id=a.id) AS post_count,
              (SELECT COUNT(*) FROM post p WHERE p.account_id=a.id
                 AND p.published_at>=?) AS new_48h,
              (SELECT MAX(published_at) FROM post p WHERE p.account_id=a.id) AS last_post_at
              FROM account a WHERE {' AND '.join(where)}
              ORDER BY CASE a.side WHEN 'C' THEN 0 ELSE 1 END, a.id"""
    rows = [db.row_to_dict(r) for r in conn.execute(sql, [db.cutoff_iso(48)] + args)]
    for r in rows:
        r["scannable"] = r["platform"] in SCANNABLE
    return rows


def bench_posts(conn, qs):
    where, args = ["1=1"], []
    account_id = _int(_qs(qs, "account_id"))
    platform = _qs(qs, "platform")
    hours = _int(_qs(qs, "hours"), 0)
    since = _qs(qs, "since")
    until = _qs(qs, "until")
    q = _qs(qs, "q")
    ids = _qs(qs, "ids")
    limit = min(_int(_qs(qs, "limit"), 200), 1000)
    if account_id:
        where.append("p.account_id=?")
        args.append(account_id)
    if platform:
        where.append("p.platform=?")
        args.append(platform)
    if since:
        where.append("p.published_at>=?")
        args.append(since)
    elif hours:
        where.append("p.published_at>=?")
        args.append(db.cutoff_iso(hours))
    if until:
        where.append("p.published_at<=?")
        args.append(until)
    if ids:
        id_list = [int(x) for x in re.findall(r"\d+", ids)][:500]
        if id_list:
            where.append(f"p.id IN ({','.join('?' * len(id_list))})")
            args += id_list
    if q:
        where.append("(p.title LIKE ? OR p.text LIKE ? OR p.transcript LIKE ?)")
        args += [_like(q)] * 3
    sql = f"""SELECT p.*, a.name AS account_name, a.side AS account_side
              FROM post p LEFT JOIN account a ON a.id=p.account_id
              WHERE {' AND '.join(where)}
              ORDER BY p.published_at DESC, p.id DESC LIMIT ?"""
    args.append(limit)
    return [_post_dict(r) for r in conn.execute(sql, args)]


def bench_reports(conn, qs):
    limit = min(_int(_qs(qs, "limit"), 60), 200)
    rows = []
    for r in conn.execute("SELECT * FROM report ORDER BY report_date DESC LIMIT ?", (limit,)):
        d = db.row_to_dict(r)
        meta = db.jloads(d.get("meta"), {})
        d["post_count"] = len(meta.get("post_ids") or [])
        d["body_md"] = _excerpt(d.get("body_md"), 180)
        d["meta"] = meta
        d["comments"] = conn.execute(
            "SELECT COUNT(*) FROM comment WHERE target_type='report' AND target_id=?", (d["id"],)).fetchone()[0]
        rows.append(d)
    return rows


def bench_report_detail(conn, rid):
    r = conn.execute("SELECT * FROM report WHERE id=?", (rid,)).fetchone()
    if not r:
        return None
    d = db.row_to_dict(r)
    d["meta"] = db.jloads(d.get("meta"), {})
    ids = d["meta"].get("post_ids") or []
    if ids:
        d["posts"] = bench_posts(conn, {"ids": ",".join(str(i) for i in ids), "limit": "500"})
    elif d.get("range_start"):
        # 没存 post_ids 的老报告：按报告自己的时间窗口取，不再写死 48h
        d["posts"] = bench_posts(conn, {"since": d["range_start"],
                                        "until": d.get("range_end") or "",
                                        "limit": "300"})
    else:
        d["posts"] = []
    d["post_count"] = len(d["posts"])
    d["comments"] = _comment_list(conn, "report", rid)
    return d


def build_report_md(report):
    lines = [f"# {report.get('title') or '对标账号每日分析'}", ""]
    if report.get("report_date"):
        lines.append(f"- 日期：{report['report_date']}")
    if report.get("range_start") and report.get("range_end"):
        lines.append(f"- 数据窗口：{report['range_start']} ~ {report['range_end']}")
    lines += ["", "---", "", (report.get("body_md") or "").strip(), ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- 飞书库

def feishu_summary(conn):
    total = conn.execute("SELECT COUNT(*) FROM link").fetchone()[0]
    by_status = {}
    for r in conn.execute("SELECT status, COUNT(*) n FROM link GROUP BY status"):
        by_status[r["status"]] = r["n"]
    rewrites = conn.execute("SELECT COUNT(*) FROM rewrite").fetchone()[0]
    last = conn.execute("SELECT * FROM link ORDER BY id DESC LIMIT 1").fetchone()
    return {"links": total, "rewrites": rewrites, "by_status": by_status,
            "last_link": db.row_to_dict(last) if last else None,
            "server_time": db.now_iso()}


def feishu_links(conn, qs):
    where, args = ["1=1"], []
    status = _qs(qs, "status")
    q = _qs(qs, "q")
    limit = min(_int(_qs(qs, "limit"), 200), 1000)
    if status:
        where.append("l.status=?")
        args.append(status)
    if q:
        where.append("(l.title LIKE ? OR l.url LIKE ? OR l.site LIKE ? OR l.raw_text LIKE ?)")
        args += [_like(q)] * 4
    sql = f"""SELECT l.*, r.id AS rewrite_id, r.title AS rewrite_title, r.status AS rewrite_status,
              r.cover_path AS cover_path,
              (SELECT COUNT(*) FROM comment c WHERE c.target_type='link' AND c.target_id=l.id) AS comments
              FROM link l LEFT JOIN rewrite r ON r.link_id=l.id
              WHERE {' AND '.join(where)} ORDER BY l.id DESC LIMIT ?"""
    args.append(limit)
    out = []
    for r in conn.execute(sql, args):
        d = db.row_to_dict(r)
        d["raw_text"] = _excerpt(d.get("raw_text"), 200)
        d["thumb"] = thumb_of(d.get("cover_path"))
        out.append(d)
    return out


def thumb_of(rel_path):
    """封面缩略图相对路径（渲染时生成，例如 01_cover_thumb.jpg）。"""
    if not rel_path:
        return ""
    p = str(rel_path)
    if re.search(r"_thumb\.(jpg|png|webp)$", p, re.I):
        return p
    stem, dot, ext = p.rpartition(".")
    if not dot:
        return ""
    return f"{stem}_thumb.jpg"


def feishu_detail(conn, lid):
    r = conn.execute("SELECT * FROM link WHERE id=?", (lid,)).fetchone()
    if not r:
        return None
    d = db.row_to_dict(r)
    rw = conn.execute("SELECT * FROM rewrite WHERE link_id=?", (lid,)).fetchone()
    d["rewrite"] = db.row_to_dict(rw) if rw else None
    if d["rewrite"]:
        d["rewrite"]["images"] = db.jloads(d["rewrite"].get("images"), [])
        for im in d["rewrite"]["images"]:
            if isinstance(im, dict) and im.get("path"):
                im["thumb"] = im.get("thumb") or thumb_of(im["path"])
    d["comments"] = _comment_list(conn, "link", lid)
    return d


def build_rewrite_zip(link, rewrite, images):
    buf = io.BytesIO()
    title = (rewrite or {}).get("title") or link.get("title") or "爆款图文"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        md = [f"# {title}", ""]
        md.append(f"- 来源：{link.get('url')}")
        if link.get("site"):
            md.append(f"- 站点：{link['site']}")
        if link.get("published"):
            md.append(f"- 原文日期：{link['published']}")
        tags = (rewrite or {}).get("tags") or ""
        if tags:
            md.append(f"- 话题：{tags}")
        md += ["", "---", "", (rewrite or {}).get("body_md") or "", ""]
        z.writestr("正文.md", "\n".join(md))
        for i, im in enumerate(images or [], 1):
            rel = im.get("path") if isinstance(im, dict) else str(im)
            if not rel:
                continue
            p = (db.DATA_DIR / rel).resolve()
            if not p.is_relative_to(db.DATA_DIR.resolve()) or not p.is_file():
                continue
            z.write(p, f"图片/{i:02d}{p.suffix or '.jpg'}")
    buf.seek(0)
    return buf.getvalue(), title


# ---------------------------------------------------------------- 任务触发

def _platform_list(payload, conf):
    """请求里指定的平台 > 设置里的平台 > 默认知乎+Facebook。"""
    raw = payload.get("platforms") or payload.get("platform") or conf.get("bench_platforms")
    if isinstance(raw, str):
        raw = [p.strip() for p in raw.replace("，", ",").split(",") if p.strip()]
    out = [p for p in (raw or []) if p in SCANNABLE]
    return out or ["zhihu", "facebook"]


def trigger(kind, payload=None):
    """统一触发入口：同名任务在跑时直接返回 already，不会重复起进程。"""
    payload = payload or {}
    conf = settings.load()
    if kind == "bench":
        hours = _int(payload.get("hours"), conf.get("bench_interval_hours") or 48) or 48
        steps = runners.bench_steps(
            hours=hours,
            platforms=_platform_list(payload, conf),
            limit=_int(payload.get("limit"), 0),
            with_report=bool(payload.get("report", conf.get("bench_report", True))),
        )
        return runners.start("bench", steps, "bench_scan.log", f"对标扫描 {hours}h")
    if kind == "feishu":
        return runners.start("feishu", runners.feishu_steps(), "feishu_links.log", "飞书读取")
    if kind == "backup":
        return runners.start("backup", runners.backup_steps(), "backup.log", "手动备份")
    raise ValueError(f"未知任务 {kind}")


def trigger_fetch(lid):
    """单条链接重抓：按链接 id 加锁，同一条不会并发抓两次。"""
    steps = [(db.BASE_DIR / "collect" / "feishu_links.py", ["--fetch-id", str(lid)])]
    return runners.start(f"fetch-{lid}", steps, "feishu_links.log",
                         f"抓取链接 #{lid}", stale_sec=1800)


# ---------------------------------------------------------------- HTTP

LOG_FILES = {
    "bench": "bench_scan.log",
    "feishu": "feishu_links.log",
    "backup": "backup.log",
    "studio": "studio.log",
    "server": "server.out.log",
}


def tail_log(name, lines=200):
    """只允许读白名单日志，按字节取尾部，避免整文件读进内存。"""
    fn = LOG_FILES.get(name)
    if not fn:
        return None
    p = db.DATA_DIR / "logs" / fn
    if not p.is_file():
        return ""
    with open(p, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 256 * 1024))
        data = f.read()
    rows = data.decode("utf-8", "replace").splitlines()
    return "\n".join(rows[-lines:])


def _dir_size(path):
    p = Path(path)
    if not p.is_dir():
        return 0
    total = 0
    for f in p.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            continue
    return total


def system_info():
    data = db.DATA_DIR
    try:
        usage = shutil.disk_usage(str(data))
        disk = {"total": usage.total, "free": usage.free}
    except OSError:
        disk = {}
    return {
        "data": _dir_size(data),
        "media": _dir_size(db.MEDIA_DIR),
        "raw": _dir_size(db.RAW_DIR),
        "backups": _dir_size(data / "backups"),
        "profile": _dir_size(data / "browser_profile_chrome"),
        "logs": _dir_size(data / "logs"),
        "dbs": {n: (data / n).stat().st_size for n in
                ("studio.db", "benchmark.db", "feishu.db") if (data / n).exists()},
        "disk": disk,
        "server_time": db.now_iso(),
    }


def serve_media(h, path):
    rel = urllib.parse.unquote(path[len("/media/"):])
    root = (db.DATA_DIR / "media").resolve()
    target = (root / rel).resolve()
    if not target.is_relative_to(root):
        h._error(404, "not found")
        return True
    if not target.is_file() and re.search(r"_thumb\.jpg$", target.name, re.I):
        # 老图文没有缩略图：退回原图，页面不至于出现裂图
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            alt = target.with_name(re.sub(r"_thumb\.jpg$", ext, target.name, flags=re.I))
            if alt.is_file():
                target = alt
                break
    if not target.is_file():
        h._error(404, "not found")
        return True
    ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
    h._send_file(target, ctype, {"Cache-Control": "max-age=3600"})
    return True


def handle_get(h, path, qs):
    if path == "/api/hub/system":
        h._json({"ok": True, **system_info()})
        return True

    if path == "/api/hub/logs":
        name = _qs(qs, "name", "studio")
        if name not in LOG_FILES:
            h._error(400, "未知日志")
            return True
        lines = min(max(_int(_qs(qs, "lines"), 200), 20), 500)
        h._json({"ok": True, "name": name, "text": tail_log(name, lines) or ""})
        return True

    if path == "/api/hub/summary":
        cb, cf = db.connect_bench(), db.connect_feishu()
        try:
            h._json({"ok": True, "bench": bench_summary(cb), "feishu": feishu_summary(cf),
                     "platforms": PLATFORMS, "status_feishu": STATUS_FEISHU,
                     "system": system_info()})
        finally:
            cb.close(); cf.close()
        return True

    if path == "/api/hub/automation":
        snap = scheduler.snapshot()
        snap.update({"scan_platforms": list(SCANNABLE), "platforms": PLATFORMS})
        h._json({"ok": True, **snap})
        return True

    if path == "/api/hub/bench/accounts":
        conn = db.connect_bench()
        try:
            h._json({"ok": True, "accounts": bench_accounts(conn, qs), "platforms": PLATFORMS,
                     "scannable": list(SCANNABLE)})
        finally:
            conn.close()
        return True

    if path == "/api/hub/bench/posts":
        conn = db.connect_bench()
        try:
            h._json({"ok": True, "posts": bench_posts(conn, qs)})
        finally:
            conn.close()
        return True

    m = re.fullmatch(r"/api/hub/bench/posts/(\d+)", path)
    if m:
        conn = db.connect_bench()
        try:
            r = conn.execute("""SELECT p.*, a.name AS account_name, a.side AS account_side
                                FROM post p LEFT JOIN account a ON a.id=p.account_id WHERE p.id=?""",
                             (int(m.group(1)),)).fetchone()
            if not r:
                h._error(404, "内容不存在")
                return True
            h._json({"ok": True, "post": _post_dict(r, full=True)})
        finally:
            conn.close()
        return True

    if path == "/api/hub/bench/reports":
        conn = db.connect_bench()
        try:
            h._json({"ok": True, "reports": bench_reports(conn, qs)})
        finally:
            conn.close()
        return True

    m = re.fullmatch(r"/api/hub/bench/reports/(\d+)", path)
    if m:
        conn = db.connect_bench()
        try:
            d = bench_report_detail(conn, int(m.group(1)))
            if not d:
                h._error(404, "报告不存在")
                return True
            h._json({"ok": True, "report": d})
        finally:
            conn.close()
        return True

    m = re.fullmatch(r"/api/hub/bench/reports/(\d+)/download", path)
    if m:
        conn = db.connect_bench()
        try:
            d = bench_report_detail(conn, int(m.group(1)))
            if not d:
                h._error(404, "报告不存在")
                return True
            md = build_report_md(d)
            fname = f"对标分析_{d.get('report_date') or d['id']}.md"
            h._send(200, md.encode("utf-8"), "text/markdown; charset=utf-8", {
                "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(fname)})
        finally:
            conn.close()
        return True

    if path == "/api/hub/feishu/links":
        conn = db.connect_feishu()
        try:
            h._json({"ok": True, "links": feishu_links(conn, qs), "statuses": STATUS_FEISHU})
        finally:
            conn.close()
        return True

    m = re.fullmatch(r"/api/hub/feishu/links/(\d+)", path)
    if m:
        conn = db.connect_feishu()
        try:
            d = feishu_detail(conn, int(m.group(1)))
            if not d:
                h._error(404, "链接不存在")
                return True
            h._json({"ok": True, "link": d})
        finally:
            conn.close()
        return True

    m = re.fullmatch(r"/api/hub/feishu/links/(\d+)/download", path)
    if m:
        conn = db.connect_feishu()
        try:
            d = feishu_detail(conn, int(m.group(1)))
            if not d:
                h._error(404, "链接不存在")
                return True
            rw = d.get("rewrite")
            if not rw:
                h._error(400, "还没有改写稿")
                return True
            blob, title = build_rewrite_zip(d, rw, rw.get("images") or [])
            fname = re.sub(r"[\\/:*?\"<>|]", "_", title)[:50] + ".zip"
            h._send(200, blob, "application/zip", {
                "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(fname)})
        finally:
            conn.close()
        return True

    if path == "/api/hub/feedback":
        which = _qs(qs, "db", "bench")
        conn = db.connect_feishu() if which == "feishu" else db.connect_bench()
        try:
            rows = [db.row_to_dict(r) for r in conn.execute(
                "SELECT * FROM feedback_note ORDER BY id DESC LIMIT 30")]
            h._json({"ok": True, "notes": rows})
        finally:
            conn.close()
        return True

    m = re.fullmatch(r"/api/hub/(bench|feishu)/comments", path)
    if m:
        which = m.group(1)
        target_type = _qs(qs, "target_type")
        target_id = _int(_qs(qs, "target_id"))
        if not target_type or not target_id:
            h._error(400, "target_type / target_id 必填")
            return True
        conn = db.connect_feishu() if which == "feishu" else db.connect_bench()
        try:
            h._json({"ok": True, "comments": _comment_list(conn, target_type, target_id)})
        finally:
            conn.close()
        return True

    return False


def handle_mutate(h, method, path, body):
    member = h._member()
    body = body or {}

    if path == "/api/hub/notify/test" and method == "POST":
        ok, detail = notify.send_text(
            "[测试] 领卓内容中心的任务失败提醒通道已接通。\n"
            "以后对标扫描 / 飞书读取 / 备份失败，会按连续次数发到这个群。")
        h._json({"ok": True, "sent": ok, "detail": detail})
        return True


    # 自动化设置 / 立即执行
    if path == "/api/hub/automation" and method == "POST":
        action = (body.get("action") or "").strip()
        if action in ("bench", "feishu", "backup"):
            try:
                res = trigger(action, body.get("payload") or {})
            except ValueError as e:
                h._error(400, str(e))
                return True
            h._json({"ok": True, **res, "settings": settings.load()})
            return True
        if "settings" in body:
            conf = settings.update(body.get("settings") or {})
            h._json({"ok": True, "settings": conf})
            return True
        h._error(400, "需要 action 或 settings")
        return True

    # 评论 / 评分
    m = re.fullmatch(r"/api/hub/(bench|feishu)/comments", path)
    if m and method == "POST":
        which = m.group(1)
        target_type = (body.get("target_type") or ("report" if which == "bench" else "link")).strip()
        target_id = _int(body.get("target_id"))
        text = (body.get("body") or "").strip()
        if not target_id or not text:
            h._error(400, "内容和对象不能为空")
            return True
        rating = max(0, min(5, _int(body.get("rating"), 0)))
        tags = ",".join(t for t in re.split(r"[,，]", body.get("tags") or "") if t.strip())[:120]
        conn = db.connect_feishu() if which == "feishu" else db.connect_bench()
        try:
            cur = conn.execute(
                "INSERT INTO comment(target_type,target_id,author,body,rating,tags,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (target_type, target_id, member, text, rating, tags, db.now_iso()))
            conn.commit()
            h._json({"ok": True, "id": cur.lastrowid})
        finally:
            conn.close()
        return True

    m = re.fullmatch(r"/api/hub/(bench|feishu)/comments/(\d+)", path)
    if m and method in ("PATCH", "DELETE"):
        which, cid = m.group(1), int(m.group(2))
        conn = db.connect_feishu() if which == "feishu" else db.connect_bench()
        try:
            if method == "DELETE":
                conn.execute("DELETE FROM comment WHERE id=?", (cid,))
            else:
                conn.execute("UPDATE comment SET resolved=?,resolved_by=?,resolved_at=? WHERE id=?",
                             (1 if body.get("resolved") else 0, member, db.now_iso(), cid))
            conn.commit()
            h._json({"ok": True})
        finally:
            conn.close()
        return True

    # 手动加链接
    if path == "/api/hub/feishu/links" and method == "POST":
        url = (body.get("url") or "").strip()
        if not re.match(r"^https?://", url):
            h._error(400, "链接要以 http(s):// 开头")
            return True
        conn = db.connect_feishu()
        try:
            old = conn.execute("SELECT id FROM link WHERE url=?", (url,)).fetchone()
            if old:
                h._json({"ok": True, "id": old["id"], "duplicated": True})
                return True
            ts = db.now_iso()
            cur = conn.execute(
                "INSERT INTO link(url,chat_name,sender,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?)",
                (url, "手动添加", member, "待抓取", ts, ts))
            conn.commit()
            lid = cur.lastrowid
        finally:
            conn.close()
        trigger_fetch(lid)
        h._json({"ok": True, "id": lid})
        return True

    m = re.fullmatch(r"/api/hub/feishu/links/(\d+)/fetch", path)
    if m and method == "POST":
        conn = db.connect_feishu()
        try:
            if not conn.execute("SELECT id FROM link WHERE id=?", (int(m.group(1)),)).fetchone():
                h._error(404, "链接不存在")
                return True
            conn.execute("UPDATE link SET status='待抓取',error='' WHERE id=?", (int(m.group(1)),))
            conn.commit()
        finally:
            conn.close()
        res = trigger_fetch(int(m.group(1)))
        h._json({"ok": True, "status": "抓取中", "already": res.get("already", False)})
        return True

    if path == "/api/hub/feishu/scan" and method == "POST":
        res = trigger("feishu")
        h._json({"ok": True, **res})
        return True

    if path == "/api/hub/bench/scan" and method == "POST":
        res = trigger("bench", body)
        h._json({"ok": True, **res})
        return True

    # 直接保存改写（供 agent / 脚本回写）
    if path == "/api/hub/feishu/rewrite" and method == "POST":
        lid = _int(body.get("link_id"))
        if not lid:
            h._error(400, "link_id 必填")
            return True
        conn = db.connect_feishu()
        try:
            old = conn.execute("SELECT id FROM rewrite WHERE link_id=?", (lid,)).fetchone()
            ts = db.now_iso()
            vals = (body.get("title") or "", body.get("body_md") or "",
                    body.get("tags") or "", json.dumps(body.get("images") or [], ensure_ascii=False),
                    body.get("cover_path") or "", body.get("status") or "待审核",
                    body.get("style_version") or "", body.get("feedback_note") or "", ts)
            if old:
                conn.execute("""UPDATE rewrite SET title=?,body_md=?,tags=?,images=?,cover_path=?,
                              status=?,style_version=?,feedback_note=?,updated_at=? WHERE link_id=?""",
                             vals + (lid,))
            else:
                conn.execute("""INSERT INTO rewrite(link_id,title,body_md,tags,images,cover_path,
                              status,style_version,feedback_note,created_at,updated_at)
                              VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                             (lid,) + vals[:8] + (ts, ts))
            conn.execute("UPDATE link SET status='已改写',updated_at=? WHERE id=?", (ts, lid))
            conn.commit()
            h._json({"ok": True})
        finally:
            conn.close()
        return True

    return False