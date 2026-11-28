#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""数据库与配置备份：用 SQLite 在线备份 API 取一致快照，按日期滚动保留。

用法：
    python studio/backup.py              # 备份一次，保留最近 14 份
    python studio/backup.py --keep 30
    python studio/backup.py --list
"""
import argparse
import os
import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hub import db, settings  # noqa: E402

BACKUP_DIR = db.DATA_DIR / "backups"
PROFILE_SRC = db.DATA_DIR / "browser_profile_chrome"
PROFILE_DIR = BACKUP_DIR / "profiles"

# 这些是浏览器缓存，备份登录态时要跳过，否则 zip 会大十几倍
PROFILE_SKIP = {"Cache", "Code Cache", "GPUCache", "ShaderCache", "GrShaderCache",
                "DawnCache", "Crashpad", "CacheStorage", "ScriptCache",
                "Application Cache", "blob_storage"}


def _profile_backup(keep=3):
    """把采集用 Chrome 的登录态打包（Cookie、Local Storage、IndexedDB）。

    只在本机滚动保留，不进 git、不上传；zip 打开失败视为本次备份失败。
    """
    if not PROFILE_SRC.is_dir():
        return ""
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    target = PROFILE_DIR / f"profile-{db.now().strftime('%Y-%m-%d')}.zip"
    tmp = target.with_name(target.name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for p in PROFILE_SRC.rglob("*"):
                if not p.is_file():
                    continue
                rel = p.relative_to(PROFILE_SRC)
                if any(part in PROFILE_SKIP for part in rel.parts):
                    continue
                try:
                    if p.stat().st_size > 30 * 1024 * 1024:
                        continue
                except OSError:
                    continue
                z.write(p, rel.as_posix())
        if zipfile.ZipFile(tmp).testzip() is not None:
            return ""
        os.replace(tmp, target)
    except Exception:  # noqa: BLE001
        return ""
    for old in sorted(PROFILE_DIR.glob("profile-*.zip"))[:-max(1, keep)]:
        try:
            old.unlink()
        except OSError:
            pass
    return target.name


def _copy_db(src: Path, dest: Path):
    con = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
    out = sqlite3.connect(str(dest))
    try:
        con.backup(out)
    finally:
        out.close()
        con.close()
    return _integrity(dest)


def _integrity(path: Path):
    con = sqlite3.connect(str(path))
    try:
        return con.execute("PRAGMA integrity_check").fetchone()[0]
    except Exception as e:  # noqa: BLE001
        return f"校验异常 {e}"
    finally:
        con.close()


def run(keep=14):
    stamp = db.now().strftime("%Y-%m-%d_%H%M%S")
    dest = BACKUP_DIR / stamp
    dest.mkdir(parents=True, exist_ok=True)

    done, bad = [], []
    for name in ("studio.db", "benchmark.db", "feishu.db"):
        src = db.DATA_DIR / name
        if src.exists():
            result = _copy_db(src, dest / name)
            done.append(name)
            if result != "ok":
                bad.append(f"{name}: {result}")

    for name in ("settings.json", "feishu.json"):
        src = db.DATA_DIR / name
        if src.exists():
            shutil.copy2(src, dest / name)
            done.append(name)

    learning = db.DATA_DIR / "learning"
    if learning.is_dir():
        shutil.copytree(learning, dest / "learning", dirs_exist_ok=True)
        done.append("learning")

    conf = settings.load()
    if conf.get("backup_profile", True) and PROFILE_SRC.is_dir():
        name = _profile_backup(int(conf.get("profile_keep", 3)))
        if name:
            done.append(f"登录态({name})")
        else:
            bad.append("登录态: 打包或校验失败")

    # 只保留最近 keep 份（profiles 子目录不参与这套滚动）
    dirs = sorted([p for p in BACKUP_DIR.iterdir()
                   if p.is_dir() and p.name != "profiles"], key=lambda p: p.name)
    removed = 0
    for old in dirs[:-max(1, keep)]:
        shutil.rmtree(old, ignore_errors=True)
        removed += 1

    if bad:
        print(f"[{db.now_iso()}] 备份校验失败 {'；'.join(bad)}")
        return None
    print(f"[{db.now_iso()}] 备份完成 {dest}（{', '.join(done) or '无文件'}），"
          f"完整性校验 ok，清理 {removed} 份")
    return dest


def main():
    ap = argparse.ArgumentParser(description="备份 Studio 数据")
    ap.add_argument("--keep", type=int, default=0, help="保留份数（默认读设置）")
    ap.add_argument("--list", action="store_true", help="列出已有备份")
    args = ap.parse_args()

    if args.list:
        if not BACKUP_DIR.is_dir():
            print("还没有备份")
            return 0
        for p in sorted(BACKUP_DIR.iterdir(), reverse=True):
            if p.is_dir():
                size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
                print(f"{p.name}  {size / 1024:.0f} KB")
        return 0

    keep = args.keep or int(settings.load().get("backup_keep", 14))
    return 0 if run(keep=keep) else 1


if __name__ == "__main__":
    sys.exit(main())