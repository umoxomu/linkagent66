#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""吸收网页反馈：把未处理的评论汇总成学习摘要。

只做机械动作：查未吸收评论 → 写 learning/feedback.md → 存 feedback_note → 标记已吸收。
真正的"吸收"由 agent 读 feedback.md 后更新 learning/style_notes.md。

用法：
    python studio/collect/absorb_feedback.py
    python studio/collect/absorb_feedback.py --dry-run
    python studio/collect/absorb_feedback.py --keep-unresolved
"""
import argparse
import sys
from pathlib import Path

STUDIO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(STUDIO_DIR))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from hub import db  # noqa: E402

LEARN_DIR = db.DATA_DIR / "learning"
FEEDBACK_MD = LEARN_DIR / "feedback.md"

TYPE_NAMES = {
    "report": "报告", "account": "账号", "post": "内容", "link": "链接",
}


def _title(conn, which, target_type, target_id):
    try:
        if which == "bench":
            if target_type == "report":
                r = conn.execute("SELECT title FROM report WHERE id=?", (target_id,)).fetchone()
            elif target_type == "account":
                r = conn.execute("SELECT name FROM account WHERE id=?", (target_id,)).fetchone()
            else:
                r = conn.execute("SELECT title FROM post WHERE id=?", (target_id,)).fetchone()
        else:
            r = conn.execute(
                "SELECT COALESCE(NULLIF(rw.title,''), l.title) FROM link l "
                "LEFT JOIN rewrite rw ON rw.link_id=l.id WHERE l.id=?", (target_id,)).fetchone()
        return (r[0] if r else "") or f"#{target_id}"
    except Exception:  # noqa: BLE001
        return f"#{target_id}"


def digest(conn, which, rows):
    if not rows:
        return ""
    lines = [f"### {'对标账号库' if which == 'bench' else '飞书链接库'}（{len(rows)} 条）", ""]
    for r in rows:
        stars = f" ★{r['rating']}" if r["rating"] else ""
        tags = f" · 标签：{r['tags']}" if r["tags"] else ""
        title = _title(conn, which, r["target_type"], r["target_id"])
        lines.append(f"- **[{TYPE_NAMES.get(r['target_type'], r['target_type'])}] {title}**{stars}{tags}")
        body = (r["body"] or "").replace("\n", " ")
        lines.append(f"  - {r['author'] or '匿名'}：{body}（{r['created_at'] or ''}）")
    lines.append("")
    return "\n".join(lines)


def absorb(conn, which, dry_run=False, keep_unresolved=False):
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM comment WHERE resolved=0 ORDER BY id")]
    if not rows:
        return 0, ""
    text = digest(conn, which, rows)
    if dry_run:
        return len(rows), text
    if not keep_unresolved:
        ids = [r["id"] for r in rows]
        conn.execute(
            f"UPDATE comment SET resolved=1,resolved_by='agent',resolved_at=? "
            f"WHERE id IN ({','.join('?' * len(ids))})",
            [db.now_iso()] + ids)
    conn.execute(
        "INSERT INTO feedback_note(note_date,body_md,source,source_comment_ids,created_at) "
        "VALUES(?,?,?,?,?)",
        (db.now_iso()[:10], text, "comments",
         ",".join(str(r["id"]) for r in rows), db.now_iso()))
    conn.commit()
    return len(rows), text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--keep-unresolved", action="store_true", help="只记录，不标记已吸收")
    args = ap.parse_args()

    parts = []
    total = 0
    for which, connect in (("bench", db.connect_bench), ("feishu", db.connect_feishu)):
        conn = connect()
        try:
            n, text = absorb(conn, which, args.dry_run, args.keep_unresolved)
        finally:
            conn.close()
        total += n
        if text:
            parts.append(text)

    if not parts:
        print("没有新的反馈")
        return 0

    body = "\n".join(parts)
    if args.dry_run:
        print(body)
        print(f"[dry] 共 {total} 条未吸收评论")
        return 0

    LEARN_DIR.mkdir(parents=True, exist_ok=True)
    header = "" if FEEDBACK_MD.exists() else "# 网页反馈记录\n\n"
    with FEEDBACK_MD.open("a", encoding="utf-8") as f:
        f.write(header)
        f.write(f"\n## {db.now_iso()} 吸收 {total} 条\n\n{body}\n")
    print(f"已吸收 {total} 条 → {FEEDBACK_MD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())