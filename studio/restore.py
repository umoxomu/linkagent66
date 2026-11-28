#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从 data/backups 恢复数据库与配置。

安全设计：
- 默认只看不写；要真正恢复必须加 --apply；
- 恢复前检查 8899 是否还在跑，在跑就拒绝（避免边写边被覆盖）；
- 恢复前先把当前库复制到 backups/pre-restore-<时间>/，恢复错了还能回来；
- 恢复后清掉旧库残留的 -wal / -shm，否则 SQLite 会把旧日志重放回来。

用法：
    python studio/restore.py --list
    python studio/restore.py --verify 2026-11-28_182457
    python studio/restore.py --from 2026-11-28_182457 --apply
"""
import argparse
import shutil
import socket
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hub import db  # noqa: E402

BACKUP_DIR = db.DATA_DIR / "backups"
DBS = ("studio.db", "benchmark.db", "feishu.db")
CONFIGS = ("settings.json", "feishu.json")
TABLES = {"studio.db": ("item", "submission", "comment"),
          "benchmark.db": ("account", "post", "report", "scan_run"),
          "feishu.db": ("link", "rewrite", "comment")}


def backups():
    if not BACKUP_DIR.is_dir():
        return []
    return sorted([p for p in BACKUP_DIR.iterdir()
                   if p.is_dir() and p.name != "profiles"
                   and not p.name.startswith("pre-restore")],
                  key=lambda p: p.name, reverse=True)


def _integrity(path):
    con = sqlite3.connect(str(path))
    try:
        return con.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        con.close()


def _counts(path):
    out = {}
    con = sqlite3.connect(str(path))
    try:
        for t in TABLES.get(path.name, ()):
            try:
                out[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            except sqlite3.DatabaseError:
                continue
    finally:
        con.close()
    return out


def verify(stamp):
    src = BACKUP_DIR / stamp
    if not src.is_dir():
        print(f"没有这份备份：{stamp}")
        return 1
    ok = True
    print(f"备份 {stamp}：")
    for name in DBS:
        p = src / name
        if not p.exists():
            print(f"  {name}: 缺失")
            ok = False
            continue
        res = _integrity(p)
        detail = " ".join(f"{k}={v}" for k, v in _counts(p).items())
        print(f"  {name}: {res}  {detail}")
        ok = ok and res == "ok"
    for name in CONFIGS:
        if not (src / name).exists():
            print(f"  {name}: 缺失（可选）")
    return 0 if ok else 1


def server_running(port=8899):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def apply(stamp):
    src = BACKUP_DIR / stamp
    if not src.is_dir():
        print(f"没有这份备份：{stamp}")
        return 1
    if verify(stamp) != 0:
        print("校验没通过，已停止恢复")
        return 1
    if server_running():
        print("检测到 8899 还在运行。请先双击 stop-studio.bat 停止服务，再执行恢复。")
        return 1

    safety = BACKUP_DIR / f"pre-restore-{db.now().strftime('%Y%m%d_%H%M%S')}"
    safety.mkdir(parents=True, exist_ok=True)
    for name in DBS + CONFIGS:
        cur = db.DATA_DIR / name
        if cur.exists():
            shutil.copy2(cur, safety / name)
    print(f"当前数据已备份到 {safety}")

    for name in DBS:
        src_db = src / name
        if not src_db.exists():
            continue
        shutil.copy2(src_db, db.DATA_DIR / name)
        for suffix in ("-wal", "-shm"):
            (db.DATA_DIR / (name + suffix)).unlink(missing_ok=True)
    for name in CONFIGS:
        if (src / name).exists():
            shutil.copy2(src / name, db.DATA_DIR / name)

    print(f"已恢复 {stamp}（{', '.join(DBS)} + 配置）。现在可以重新 start-studio.bat。")
    return 0


def list_all():
    rows = backups()
    if not rows:
        print("还没有备份")
        return 0
    for p in rows:
        size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        print(f"{p.name}  {size / 1024:.0f} KB")
    profiles = sorted((BACKUP_DIR / "profiles").glob("profile-*.zip")) if (BACKUP_DIR / "profiles").is_dir() else []
    if profiles:
        print("登录态备份：")
        for p in profiles[-5:]:
            print(f"  {p.name}  {p.stat().st_size / 1024:.0f} KB")
    return 0


def main():
    ap = argparse.ArgumentParser(description="从备份恢复 Studio 数据")
    ap.add_argument("--list", action="store_true", help="列出可用备份")
    ap.add_argument("--verify", metavar="STAMP", help="只校验某份备份")
    ap.add_argument("--from", dest="stamp", metavar="STAMP", help="指定要恢复的备份")
    ap.add_argument("--apply", action="store_true", help="真正写入（不加只预览）")
    args = ap.parse_args()

    if args.list:
        return list_all()
    if args.verify:
        return verify(args.verify)
    if not args.stamp:
        ap.print_help()
        return 1
    if not args.apply:
        print("预览模式：只校验，不写入。确认要恢复请加 --apply")
        return verify(args.stamp)
    return apply(args.stamp)


if __name__ == "__main__":
    sys.exit(main())