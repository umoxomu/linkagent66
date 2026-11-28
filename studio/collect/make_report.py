#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""对标账号话题报告：读窗口内的内容，聚类话题，生成 markdown 并入库。

用法：
    python studio/collect/make_report.py                 # 最近 24h
    python studio/collect/make_report.py --hours 48
    python studio/collect/make_report.py --dry-run       # 只打印不写库
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

STUDIO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(STUDIO_DIR))

from hub import db  # noqa: E402

PLATFORM_NAMES = {
    "bilibili": "B站", "xiaohongshu": "小红书", "douyin": "抖音",
    "wechat": "公众号", "zhihu": "知乎", "facebook": "Facebook",
}

# 话题词表：命中任意一个词，就算这条内容在聊这个话题（每条内容每个话题只计一次）
TOPICS = [
    ("学签 / 500", ["学签", "500签证", "学生签", "学生签证"]),
    ("485 毕业生工签", ["485"]),
    ("189 独立技术移民", ["189"]),
    ("190 州担保", ["190"]),
    ("491 偏远地区", ["491"]),
    ("494 偏远雇主", ["494"]),
    ("482 / SID 雇主担保", ["482", "SID", "雇主担保", "186"]),
    ("州担保 / 州提名", ["州担保", "州提名", "州政府"]),
    ("职业评估", ["职业评估", "职评", "ACS", "VETASSESS", "TRA", "EA评估"]),
    ("EOI / 获邀", ["EOI", "获邀", "邀请轮", "邀请"]),
    ("分数 / 打分", ["分数", "65分", "70分", "75分", "80分", "打分"]),
    ("PR / 入籍", ["PR", "永居", "入籍", "公民"]),
    ("CoE / offer", ["CoE", "offer", "录取", "offer雨"]),
    ("OSHC / 保险", ["OSHC", "保险"]),
    ("GS / 真实学生", ["GS", "真实学生", "GTE"]),
    ("英语考试", ["雅思", "PTE", "英语成绩", "语言班"]),
    ("职业清单", ["职业清单", "CSOL", "SOL", "MLTSSL"]),
    ("签证费 / 涨价", ["签证费", "涨价", "申请费"]),
    ("审理 / 下签", ["审理", "下签", "积压", "审批"]),
    ("留学申请", ["选校", "选专业", "硕士", "本科", "中学"]),
    ("求职 / 就业", ["求职", "找工作", "面试", "简历", "就业"]),
    ("落地生活", ["租房", "开户", "TFN", "税号", "Medicare", "驾照", "就医"]),
    ("政策变动", ["新政", "改革", "立法", "政策", "变政"]),
]

TITLE_HINTS = [
    ("疑问句", lambda t: "？" in t or "?" in t),
    ("带数字", lambda t: bool(re.search(r"\d", t))),
    ("劝退 / 反常识", lambda t: any(w in t for w in ("别", "不要", "劝退", "真相", "坑", "慎重", "后悔"))),
    ("时间紧迫", lambda t: any(w in t for w in ("最后", "倒计时", "截止", "抓紧", "马上", "月底"))),
]


def _score(post):
    return (post.get("likes") or 0) + (post.get("comments") or 0) * 2 + (post.get("collects") or 0)


def _excerpt(text, n=90):
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:n] + ("…" if len(text) > n else "")


def load_posts(conn, hours):
    cutoff = (datetime.now(db.TZ) - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    rows = conn.execute(
        """SELECT p.*, a.name AS account_name, a.side AS account_side, a.tier
           FROM post p LEFT JOIN account a ON a.id=p.account_id
           WHERE p.published_at>=? ORDER BY p.published_at DESC""", (cutoff,))
    return [db.row_to_dict(r) for r in rows]


# 数字类关键词后面跟这些单位时不是签证编号（价格/数量），不算命中
_UNIT_TAIL = "元块刀万亿人天年个月号次"


def _hit(blob, kw):
    """关键词命中判定：数字词要求独立成词，且不是价格/数量的一部分。"""
    k = (kw or "").strip().lower()
    if not k:
        return False
    low = blob.lower()
    if k.isdigit():
        for m in re.finditer(rf"(?<![\d.]){re.escape(k)}(?![\d.])", low):
            tail = low[m.end():].lstrip()[:1]
            if tail and tail in _UNIT_TAIL:
                continue
            return True
        return False
    return k in low


def topic_stats(posts):
    out = []
    for name, kws in TOPICS:
        hit = []
        for p in posts:
            blob = " ".join([p.get("title") or "", p.get("text") or "", p.get("transcript") or ""])
            if any(_hit(blob, k) for k in kws):
                hit.append(p)
        if hit:
            accounts = {p.get("account_name") for p in hit}
            top = max(hit, key=_score)
            out.append({"name": name, "posts": len(hit), "accounts": len(accounts),
                        "top_title": top.get("title") or "", "top_url": top.get("url") or "",
                        "top_account": top.get("account_name") or ""})
    out.sort(key=lambda x: (-x["accounts"], -x["posts"]))
    return out


def platform_stats(posts):
    stat = {}
    for p in posts:
        k = p.get("platform") or ""
        s = stat.setdefault(k, {"posts": 0, "accounts": set(), "likes": 0, "comments": 0})
        s["posts"] += 1
        s["accounts"].add(p.get("account_name") or "")
        s["likes"] += p.get("likes") or 0
        s["comments"] += p.get("comments") or 0
    return stat


def account_stats(posts):
    stat = {}
    for p in posts:
        k = p.get("account_name") or "未知账号"
        s = stat.setdefault(k, {"platform": p.get("platform") or "", "posts": 0, "score": 0,
                                "top": p})
        s["posts"] += 1
        s["score"] += _score(p)
        if _score(p) > _score(s["top"]):
            s["top"] = p
    return sorted(stat.items(), key=lambda kv: (-kv[1]["posts"], -kv[1]["score"]))


def build_md(posts, topics, hours, report_date):
    start = (datetime.now(db.TZ) - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
    end = datetime.now(db.TZ).strftime("%Y-%m-%d %H:%M")
    n_acc = len({p.get("account_name") for p in posts})
    lines = [f"# 对标账号 {hours}h 话题报告 · {report_date}", "",
             f"> 数据窗口 {start} ~ {end} ｜ 覆盖 {n_acc} 个账号 / {len(posts)} 条内容", ""]

    if not posts:
        lines += ["## 本期没有新内容", "",
                  "窗口内没有采集到 48 小时内的新发布。可能是账号停更、平台风控拦截，或本轮扫描未覆盖该平台。",
                  "", "建议：先看「账号库」里各账号的 `last_scan_at` 与错误信息，再决定是否重扫。"]
        return "\n".join(lines)

    lines += ["## 一句话结论", ""]
    if topics:
        t1 = topics[0]
        t2 = topics[1] if len(topics) > 1 else None
        s = f"本期最集中的话题是 **{t1['name']}**（{t1['accounts']} 个账号、{t1['posts']} 条内容）"
        if t2:
            s += f"，其次是 **{t2['name']}**（{t2['accounts']} 个账号、{t2['posts']} 条）。"
        else:
            s += "。"
        lines += [s, ""]

    lines += ["## 话题热度", "", "| # | 话题 | 账号数 | 内容数 | 代表标题 |", "|---|---|---|---|---|"]
    for i, t in enumerate(topics[:12], 1):
        title = t["top_title"].replace("|", "｜")
        lines.append(f"| {i} | {t['name']} | {t['accounts']} | {t['posts']} | {title} |")
    lines.append("")

    ps = platform_stats(posts)
    lines += ["## 平台分布", "", "| 平台 | 内容数 | 活跃账号 | 点赞合计 | 评论合计 |", "|---|---|---|---|---|"]
    for k, s in sorted(ps.items(), key=lambda kv: -kv[1]["posts"]):
        lines.append(f"| {PLATFORM_NAMES.get(k, k)} | {s['posts']} | {len(s['accounts'])} | "
                     f"{s['likes']} | {s['comments']} |")
    lines.append("")

    lines += ["## 账号产出", "", "| 账号 | 平台 | 内容数 | 互动分 | 最高互动内容 |", "|---|---|---|---|---|"]
    for name, s in account_stats(posts)[:15]:
        top = s["top"]
        lines.append(f"| {name} | {PLATFORM_NAMES.get(s['platform'], s['platform'])} | {s['posts']} | "
                     f"{s['score']} | {_excerpt(top.get('title'), 40).replace('|', '｜')} |")
    lines.append("")

    all_titles = [p.get("title") or "" for p in posts]
    hints = []
    for label, fn in TITLE_HINTS:
        n = sum(1 for t in all_titles if t and fn(t))
        if n:
            hints.append(f"{label} {n} 条")
    if hints:
        lines += ["## 标题写法", "", "这批内容的标题特征：" + "；".join(hints) + "。", ""]

    if topics:
        lines += ["## 值得跟的切口", ""]
        seen_titles = set()
        for t in topics:
            key = (t["top_title"] or "").strip()
            if key in seen_titles:
                continue
            seen_titles.add(key)
            lines.append(f"- **{t['name']}**：{t['top_account']} 的《{_excerpt(t['top_title'], 50)}》"
                         f"已经把话题带起来，可以做「谁能用、谁用不上」的拆解。")
            if len(seen_titles) >= 5:
                break
        lines.append("")

    lines += ["## 内容清单", ""]
    groups = {}
    for p in posts:
        groups.setdefault((p.get("platform") or "", p.get("account_name") or "未知账号"), []).append(p)
    for (platform, account), items in groups.items():
        lines.append(f"### {PLATFORM_NAMES.get(platform, platform)} · {account}")
        lines.append("")
        for p in items:
            when = (p.get("published_at") or "")[5:16]
            title = p.get("title") or _excerpt(p.get("text"), 30) or "(无标题)"
            meta = []
            if p.get("likes"):
                meta.append(f"赞 {p['likes']}")
            if p.get("comments"):
                meta.append(f"评 {p['comments']}")
            if p.get("duration"):
                meta.append(f"{p['duration']//60}:{p['duration']%60:02d}")
            link = p.get("url") or ""
            lines.append(f"- `{when}` **{title}**" + (f"（{' / '.join(meta)}）" if meta else "")
                         + (f" [原链接]({link})" if link else ""))
            body = p.get("transcript") or p.get("text") or ""
            if body:
                lines.append(f"  - {_excerpt(body, 110)}")
        lines.append("")

    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="生成对标账号话题报告")
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--date", default="", help="报告日期，默认今天")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = db.connect_bench()
    try:
        posts = load_posts(conn, args.hours)
        topics = topic_stats(posts)
        report_date = args.date or datetime.now(db.TZ).strftime("%Y-%m-%d")
        md = build_md(posts, topics, args.hours, report_date)
        if args.dry_run:
            print(md)
            return 0
        title = f"对标账号 {args.hours}h 话题报告 · {report_date}"
        meta = {
            "hours": args.hours,
            "post_ids": [p["id"] for p in posts],
            "accounts": len({p.get("account_name") for p in posts}),
            "generated_at": db.now_iso(),
            "topics": [{"name": t["name"], "posts": t["posts"], "accounts": t["accounts"]}
                       for t in topics[:12]],
        }
        ts = db.now_iso()
        old = conn.execute("SELECT id FROM report WHERE report_date=?", (report_date,)).fetchone()
        if old:
            conn.execute(
                """UPDATE report SET title=?,range_start=?,range_end=?,body_md=?,meta=?,
                   status='draft',updated_at=? WHERE id=?""",
                (title,
                 (datetime.now(db.TZ) - timedelta(hours=args.hours)).strftime("%Y-%m-%d %H:%M:%S"),
                 datetime.now(db.TZ).strftime("%Y-%m-%d %H:%M:%S"),
                 md, json.dumps(meta, ensure_ascii=False), ts, old["id"]))
            rid = old["id"]
        else:
            cur = conn.execute(
                """INSERT INTO report(report_date,title,range_start,range_end,body_md,meta,
                   status,created_at,updated_at) VALUES(?,?,?,?,?,?,'draft',?,?)""",
                (report_date, title,
                 (datetime.now(db.TZ) - timedelta(hours=args.hours)).strftime("%Y-%m-%d %H:%M:%S"),
                 datetime.now(db.TZ).strftime("%Y-%m-%d %H:%M:%S"),
                 md, json.dumps(meta, ensure_ascii=False), ts, ts))
            rid = cur.lastrowid
        conn.commit()
        print(f"OK report #{rid} {title} posts={len(posts)}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())