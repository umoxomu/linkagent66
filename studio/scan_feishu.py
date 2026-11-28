#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""【已废弃】飞书群 → 投稿箱。

现在的正式链路是 studio/collect/feishu_links.py（直接进内容中心的「飞书链接库」）。
这个脚本只在需要把链接送进旧审阅台投稿箱时手工用，不再由定时任务调用。

用法：
    python studio/scan_feishu.py --once
    python studio/scan_feishu.py --bind oc_xxx
"""
import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

STUDIO_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(STUDIO_DIR))
sys.path.insert(0, str(STUDIO_DIR / "collect"))

import feishu_api as fa  # noqa: E402
from hub import db  # noqa: E402

CONF_FILE = fa.CONF_FILE
STATE_FILE = db.DATA_DIR / "feishu_state.json"
STUDIO = "http://127.0.0.1:8899"


def log(msg):
    print(f"[{db.now_iso()}] {msg}", flush=True)


def post_submission(url, submitted_by, source):
    body = json.dumps({"url": url, "submitted_by": submitted_by, "source": source},
                      ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        STUDIO + "/api/submissions", data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "X-Member": urllib.parse.quote("飞书机器人")})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8")), None
    except urllib.error.HTTPError as e:
        return None, e.read().decode("utf-8", "replace")[:200]
    except Exception as e:  # noqa: BLE001
        return None, str(e)[:200]


def scan(args):
    conf = fa.load_json(CONF_FILE, {})
    chat_id = args.chat_id or conf.get("chat_id")
    if not chat_id:
        log("还没绑定群。先运行： python studio/scan_feishu.py --bind oc_xxxx")
        return 2

    state = fa.load_json(STATE_FILE, {})
    start_iso = args.start or state.get("last_ts") or ""
    seen = set(state.get("seen_urls") or [])

    log(f"扫描 {conf.get('chat_name') or chat_id}，起点 {start_iso or '（全部历史，首轮只取最近 20 条）'}")
    msgs, err = fa.fetch_messages(chat_id, start_iso, page_all=bool(start_iso))
    if err:
        log(f"读消息失败：{err}")
        return 3

    newest, added, dup = None, [], []
    for m in msgs or []:
        mt = fa.msg_time(m)
        if mt and (newest is None or mt > newest):
            newest = mt
        urls = fa.extract_urls(m)
        if not urls:
            continue
        who = fa.sender_name(m)
        for u in urls:
            if u in seen:
                dup.append(u)
                continue
            if args.dry_run:
                log(f"  [dry-run] {who} → {u}")
                continue
            r, e = post_submission(u, who, f"飞书群·{who}")
            if e:
                log(f"  投稿失败 {u} → {e}")
                continue
            if (r or {}).get("duplicated"):
                dup.append(u)
                log(f"  已存在：{u}")
            else:
                added.append(u)
                log(f"  收录 #{(r or {}).get('id')} ← {who}：{u}")
            seen.add(u)

    if newest and not args.dry_run:
        state["last_ts"] = fa.watermark(newest)
    elif not start_iso and not args.dry_run:
        state["last_ts"] = db.now_iso()
    state["seen_urls"] = sorted(seen)[-2000:]
    state["last_run"] = db.now_iso()
    if not args.dry_run:
        fa.save_json(STATE_FILE, state)

    log(f"完成：新增 {len(added)}，重复 {len(dup)}")
    return 0


def bind(chat_id, chat_name):
    conf = fa.load_json(CONF_FILE, {})
    conf["chat_id"] = chat_id
    if chat_name:
        conf["chat_name"] = chat_name
    fa.save_json(CONF_FILE, conf)
    log(f"已绑定群 {chat_name or ''} {chat_id}")
    return 0


def main():
    print("=" * 60)
    print("注意：这是旧投稿箱链路，已由 studio/collect/feishu_links.py 取代。")
    print("日常采集请用内容中心的「立即读取飞书」，或让它按间隔自动跑。")
    print("=" * 60)
    ap = argparse.ArgumentParser(description="飞书群投稿扫描器（已废弃）")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--chat-id")
    ap.add_argument("--bind", metavar="CHAT_ID")
    ap.add_argument("--bind-name")
    ap.add_argument("--start")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.bind:
        return bind(args.bind, args.bind_name)
    return scan(args)


if __name__ == "__main__":
    sys.exit(main())