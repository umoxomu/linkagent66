# -*- coding: utf-8 -*-
"""把 6 份平台账号清单导入 benchmark.db。

用法：
    python studio/hub/import_accounts.py --dir "C:/Users/T/Desktop/账号清单/对标账号/各平台对标账号汇总"
    python studio/hub/import_accounts.py --dry-run
"""
import argparse
import json
import os
import re
import shutil
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from hub import db  # noqa: E402
from hub.xlsx import read_sheets  # noqa: E402

DEFAULT_DIR = Path(os.environ.get("LZ_ACCOUNTS_DIR")
                   or (Path.home() / "Desktop" / "账号清单" / "对标账号" / "各平台对标账号汇总"))

FILES = {
    "bilibili": "B站澳洲对标账号清单.xlsx",
    "facebook": "Facebook 对标账号清单.xlsx",
    "wechat": "公众号对标账号清单.xlsx",
    "xiaohongshu": "小红书对标账号清单(3).xlsx",
    "douyin": "抖音平台对标账号.xlsx",
    "zhihu": "知乎对标账号清单.xlsx",
}

# 只导数据表，不导调研总结
SKIP_SHEETS = ("调研发现总结", "内容比例建议")

NAME_KEYS = ("账号名称", "账号主体", "账号")
HANDLE_KEYS = ("抖音号", "账号ID", "账号id")
PROFILE_KEYS = ("主页链接", "账号地址", "账号主页", "主页")
SEARCH_KEYS = ("搜索链接", "搜索地址")
TIER_KEYS = ("账号档位", "档位")
FOLLOW_KEYS = ("粉丝量/获赞量", "粉丝量", "粉丝体量", "账号数据", "粉丝数", "关注者")
TYPE_KEYS = ("账号类型", "类型")
BIZ_KEYS = ("内容类目方向", "对应业务线", "业务方向", "目标群体/业务", "目标受众/业务")
POS_KEYS = ("账号定位",)
FORM_KEYS = ("内容形式",)
BORROW_KEYS = ("可借鉴点", "可借鉴内容", "具体可借鉴的作品/写法", "可借鉴的作品/写法")
WEAK_KEYS = ("明显短板", "短板")
NOTE_KEYS = ("账号数据", "更新频率", "固定栏目", "爆款内容Top3", "爆款内容TOP3",
             "变现路径", "变现方式", "获客动作", "目标受众", "内容主题", "主要发布内容",
             "发布频率", "Top 3 爆款内容及形式", "是否有 / 作品合集", "回答/文章数",
             "具体可借鉴的作品/写法", "爆款内容Top3（标题+赞数）")

URL_RE = re.compile(r"https?://[^\s\"'<>，。；）】\]]+", re.I)


def clean(s):
    s = str(s or "").replace("\r", " ").replace("\n", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", s).strip()


def header_index(rows):
    for i, r in enumerate(rows[:5]):
        joined = " ".join(clean(x) for x in r)
        if "账号名称" in joined or "账号主体" in joined:
            return i
    return 0


def col_map(header):
    out = {}
    for i, h in enumerate(header):
        h = clean(h)
        if not h:
            continue
        for keys, field in ((NAME_KEYS, "name"), (HANDLE_KEYS, "handle"),
                            (PROFILE_KEYS, "profile_url"), (SEARCH_KEYS, "search_url"),
                            (TIER_KEYS, "tier"), (FOLLOW_KEYS, "followers"),
                            (TYPE_KEYS, "account_type"), (BIZ_KEYS, "business"),
                            (POS_KEYS, "positioning"), (FORM_KEYS, "content_form"),
                            (BORROW_KEYS, "borrow"), (WEAK_KEYS, "weakness"),
                            (NOTE_KEYS, "notes")):
            if field in out:
                continue
            if any(k in h for k in keys):
                out[field] = i
                break
    return out


def side_of(sheet):
    if "面向C端" in sheet:
        return "C"
    if "面向B端" in sheet or "B端" in sheet or "B（" in sheet or "A（" in sheet:
        return "B"
    return "C"


def urls_in(text):
    out = []
    for m in URL_RE.finditer(str(text or "")):
        u = m.group(0).rstrip(".,;:!?)）】]")
        if u not in out:
            out.append(u)
    return out


def handle_from(platform, row_urls, raw_handle, name):
    raw_handle = clean(raw_handle)
    if platform == "douyin":
        h = re.split(r"\s*/\s*", raw_handle)[0] if raw_handle else ""
        return h or name
    if platform == "wechat":
        return name
    if platform in ("bilibili", "xiaohongshu"):
        for u in row_urls:
            if "search" in u and "keyword=" in u:
                try:
                    q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
                    if q.get("keyword"):
                        return q["keyword"][0]
                except Exception:
                    pass
        for u in row_urls:
            if platform == "xiaohongshu" and "xhslink" in u:
                return u.rsplit("/", 1)[-1]
        return name
    if platform in ("zhihu", "facebook"):
        for u in row_urls:
            p = urllib.parse.urlparse(u)
            if platform == "zhihu" and "/people/" in p.path:
                return p.path.split("/people/")[-1].strip("/")
            if platform == "facebook":
                if "profile.php" in p.path:
                    q = urllib.parse.parse_qs(p.query)
                    if q.get("id"):
                        return q["id"][0]
                elif p.path.strip("/"):
                    return p.path.strip("/")
        return name
    return name


def merge(existing, new):
    """把新数据并进已有 dict：side 合并、空字段补齐、文本去重拼接。"""
    if not existing:
        return new
    sides = set((existing.get("side") or "").split("+")) | set((new.get("side") or "").split("+"))
    existing["side"] = "+".join(sorted(s for s in sides if s)) or "C"
    for k, v in new.items():
        if k in ("side",):
            continue
        if k == "seed_urls":
            old = existing.get("seed_urls") or []
            existing["seed_urls"] = list(dict.fromkeys(old + (v or [])))
            continue
        if not existing.get(k) and v:
            existing[k] = v
        elif existing.get(k) and v and k in ("borrow", "weakness", "notes", "business",
                                            "positioning", "content_form", "account_type"):
            if str(v) not in str(existing[k]):
                existing[k] = f"{existing[k]}｜{v}"
    return existing


def parse_file(platform, path):
    sheets = read_sheets(path)
    accounts = {}
    for sheet, rows in sheets.items():
        if any(s in sheet for s in SKIP_SHEETS):
            continue
        if len(rows) < 2:
            continue
        hi = header_index(rows)
        header = rows[hi]
        cmap = col_map(header)
        if "name" not in cmap:
            continue
        side = side_of(sheet)
        for row in rows[hi + 1:]:
            def cell(field):
                idx = cmap.get(field)
                return clean(row[idx]) if idx is not None and idx < len(row) else ""
            name = cell("name")
            if not name or re.fullmatch(r"\d+", name) or name in ("Facebook",):
                continue
            row_urls = []
            for c in row:
                row_urls += urls_in(c)
            profile_url = cell("profile_url")
            search_url = cell("search_url")
            # 账号地址列同时可能是主页或搜索链接
            primary = profile_url or search_url
            if platform in ("bilibili", "xiaohongshu") and primary:
                if profile_url and ("search" in profile_url or "keyword=" in profile_url):
                    search_url, profile_url = profile_url, ""
                elif profile_url and platform == "xiaohongshu":
                    pass
            if platform == "facebook" and profile_url and "facebook.com" not in profile_url:
                profile_url = ""
            if platform == "zhihu" and profile_url and "zhihu.com" not in profile_url:
                profile_url = ""
            seed = [u for u in row_urls if u not in (profile_url, search_url)]
            # 公众号/抖音的爆款链接当种子
            if platform in ("wechat", "douyin", "xiaohongshu", "bilibili"):
                seeds = [u for u in seed if any(d in u for d in
                         ("mp.weixin.qq.com", "douyin.com", "xiaohongshu.com", "xhslink",
                          "bilibili.com"))]
            else:
                seeds = []
            # 备注：把更新频率、固定栏目、爆款、变现等拼起来
            notes_parts = []
            for i, h in enumerate(header):
                h = clean(h)
                if not h or i >= len(row):
                    continue
                if any(k in h for k in ("更新频率", "固定栏目", "爆款内容Top3", "爆款内容TOP3",
                                        "变现路径", "变现方式", "获客动作", "目标受众",
                                        "内容主题", "主要发布内容", "发布频率",
                                        "Top 3 爆款内容及形式", "是否有 / 作品合集",
                                        "回答/文章数")):
                    v = clean(row[i])
                    if v:
                        notes_parts.append(v)
            notes = "｜".join(dict.fromkeys(notes_parts))
            rec = {
                "platform": platform,
                "name": name,
                "side": side,
                "tier": cell("tier"),
                "handle": handle_from(platform, row_urls, cell("handle"), name),
                "profile_url": profile_url,
                "search_url": search_url,
                "resolved_url": "",
                "followers": cell("followers"),
                "account_type": cell("account_type"),
                "business": cell("business"),
                "positioning": cell("positioning"),
                "content_form": cell("content_form"),
                "borrow": cell("borrow"),
                "weakness": cell("weakness"),
                "notes": notes,
                "seed_urls": seeds,
                "discovery": ("manual" if platform == "wechat"
                              else "profile" if platform in ("zhihu", "facebook")
                              else "search"),
                "source_file": path.name,
                "source_sheets": sheet,
            }
            key = (platform, name)
            accounts[key] = merge(accounts.get(key), rec)
    return accounts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(DEFAULT_DIR))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    base = Path(args.dir)
    if not base.is_dir():
        sys.exit(f"目录不存在：{base}")

    db.init_all()
    all_accounts = {}
    for platform, fname in FILES.items():
        p = base / fname
        if not p.exists():
            print(f"[跳过] {fname} 不存在")
            continue
        got = parse_file(platform, p)
        print(f"[{platform}] {fname}: {len(got)} 个账号")
        all_accounts.update(got)
        if not args.dry_run:
            db.SOURCES_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, db.SOURCES_DIR / fname)

    print(f"\n合计（去重后）: {len(all_accounts)}")
    by_platform = {}
    for (plat, _), rec in all_accounts.items():
        by_platform.setdefault(plat, []).append(rec)
    for plat, recs in by_platform.items():
        c = sum(1 for r in recs if "C" in r["side"])
        b = sum(1 for r in recs if "B" in r["side"])
        no_url = sum(1 for r in recs if not r["profile_url"] and not r["search_url"])
        print(f"  {plat}: {len(recs)}（C端 {c} / B端 {b}，无链接 {no_url}）")
        for r in recs[:2]:
            print("    -", r["name"], "|", r["handle"], "|", r["profile_url"] or r["search_url"] or "无链接")

    if args.dry_run:
        print("\n干跑，不写库。")
        return

    conn = db.connect_bench()
    inserted = updated = 0
    for (plat, name), rec in all_accounts.items():
        old = conn.execute("SELECT * FROM account WHERE platform=? AND name=?", (plat, name)).fetchone()
        ts = db.now_iso()
        if old:
            oldd = db.row_to_dict(old)
            try:
                oldd["seed_urls"] = json.loads(oldd.get("seed_urls") or "[]")
            except Exception:
                oldd["seed_urls"] = []
            merged = merge(oldd, rec)
            conn.execute("""UPDATE account SET side=?,tier=?,handle=?,profile_url=?,search_url=?,
                followers=?,account_type=?,business=?,positioning=?,content_form=?,borrow=?,
                weakness=?,notes=?,seed_urls=?,source_file=?,source_sheets=?,discovery=?,
                updated_at=? WHERE id=?""",
                         (merged.get("side"), merged.get("tier"), merged.get("handle"),
                          merged.get("profile_url"), merged.get("search_url"),
                          merged.get("followers"), merged.get("account_type"), merged.get("business"),
                          merged.get("positioning"), merged.get("content_form"), merged.get("borrow"),
                          merged.get("weakness"), merged.get("notes"),
                          json.dumps(merged.get("seed_urls") or [], ensure_ascii=False),
                          merged.get("source_file"), merged.get("source_sheets"),
                          merged.get("discovery"), ts, old["id"]))
            updated += 1
        else:
            conn.execute("""INSERT INTO account(platform,name,side,tier,handle,profile_url,search_url,
                resolved_url,followers,account_type,business,positioning,content_form,borrow,weakness,
                notes,seed_urls,source_file,source_sheets,discovery,status,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (plat, name, rec["side"], rec["tier"], rec["handle"], rec["profile_url"],
                          rec["search_url"], "", rec["followers"], rec["account_type"],
                          rec["business"], rec["positioning"], rec["content_form"], rec["borrow"],
                          rec["weakness"], rec["notes"],
                          json.dumps(rec["seed_urls"], ensure_ascii=False), rec["source_file"],
                          rec["source_sheets"], rec["discovery"], "待扫描", ts, ts))
            inserted += 1
    db.set_meta(conn, "accounts_imported_at", db.now_iso())
    conn.commit()
    conn.close()
    print(f"\n写入完成：新增 {inserted}，更新 {updated}")


if __name__ == "__main__":
    main()