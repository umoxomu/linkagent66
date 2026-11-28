#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
把一份图文 spec 渲染成图片并写入飞书库的 rewrite 记录。

用法：
    python studio/rewrite/build_rewrite.py --link-id 3 --spec spec.json
    python studio/rewrite/build_rewrite.py --link-id 3 --spec spec.json --dry-run
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import hub.db as db  # noqa: E402
import xhs_render  # noqa: E402


def rel(path):
    try:
        return str(Path(path).resolve().relative_to(db.DATA_DIR.resolve())).replace("\\", "/")
    except ValueError:
        # 输出目录不在 data 下（比如手工指定到别处）时保留绝对路径，不中断渲染
        return str(Path(path).resolve()).replace("\\", "/")


def build(link_id, spec, outdir=None, dry_run=False):
    outdir = Path(outdir) if outdir else db.DATA_DIR / "media" / "rewrite" / f"link{link_id}"
    outs = xhs_render.render(spec, outdir)
    images = [{"path": rel(o["path"]), "kind": o["kind"], "index": o["index"],
               "thumb": rel(o["thumb"]) if o.get("thumb") else ""} for o in outs]
    cover = images[0]["path"] if images else ""

    result = {
        "link_id": link_id,
        "title": spec.get("title") or (spec.get("cover") or {}).get("title") or "",
        "tags": spec.get("tags") or "",
        "images": images,
        "cover_path": cover,
        "pages": len(images),
    }
    if dry_run:
        result["dry_run"] = True
        return result

    conn = db.connect_feishu()
    try:
        link = conn.execute("SELECT id, title FROM link WHERE id=?", (link_id,)).fetchone()
        if not link:
            raise SystemExit(f"link {link_id} 不存在")
        ts = db.now_iso()
        title = result["title"] or (link["title"] or "爆款图文")
        vals = (title, spec.get("body_md") or "", result["tags"],
                json.dumps(images, ensure_ascii=False), cover,
                spec.get("style_version") or "", ts)
        old = conn.execute("SELECT id FROM rewrite WHERE link_id=?", (link_id,)).fetchone()
        if old:
            conn.execute("""UPDATE rewrite SET title=?,body_md=?,tags=?,images=?,cover_path=?,
                          status='待审核',style_version=?,updated_at=? WHERE link_id=?""",
                         vals + (link_id,))
        else:
            conn.execute("""INSERT INTO rewrite(link_id,title,body_md,tags,images,cover_path,
                          status,style_version,created_at,updated_at)
                          VALUES(?,?,?,?,?,?,'待审核',?,?,?)""",
                         (link_id,) + vals[:6] + (ts, ts))
        conn.execute("UPDATE link SET status='已改写',updated_at=? WHERE id=?", (ts, link_id))
        conn.commit()
    finally:
        conn.close()
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--link-id", type=int, required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--outdir")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    result = build(args.link_id, spec, args.outdir, args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())