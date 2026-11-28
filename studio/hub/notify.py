# -*- coding: utf-8 -*-
"""任务失败通知：发到飞书群。

优先用应用身份（bot）发，权限不够再退回用户身份；两者都走已授权的 lark-cli。
通知失败只记日志，不影响任务本身。
"""
import json
import os
import shutil
import subprocess

from hub import db, settings

MAX_LEN = 900


def _cli():
    cli = os.environ.get("LZ_LARK_CLI") or shutil.which("lark-cli") or "lark-cli"
    if cli.lower().endswith((".cmd", ".bat")):
        return [os.environ.get("COMSPEC") or "cmd.exe", "/c", cli]
    return [cli]


def chat_id():
    cid = (settings.load().get("notify_chat") or "").strip()
    if cid:
        return cid
    try:
        conf = json.loads((db.DATA_DIR / "feishu.json").read_text(encoding="utf-8"))
        return conf.get("chat_id") or ""
    except Exception:  # noqa: BLE001
        return ""


def format_failure(name, label, status):
    status = status or {}
    streak = status.get("fail_streak") or 1
    lines = [f"[领卓内容中心] 任务失败：{label or name}",
             f"时间：{status.get('last_finished_at') or db.now_iso()}",
             f"连续失败：{streak} 次"]
    err = (status.get("last_error") or "").strip()
    if err:
        lines.append(f"原因：{err}")
    log = {"bench": "bench_scan.log", "feishu": "feishu_links.log",
           "backup": "backup.log"}.get(name)
    if log:
        lines.append(f"日志：studio/data/logs/{log}")
    lines.append("处理：打开 http://127.0.0.1:8899/hub 查看，或点该任务的「日志」")
    return " ｜ ".join(lines)[:MAX_LEN]


def send_text(text, dry_run=False, timeout=30):
    text = " ｜ ".join((text or "").splitlines())  # cmd /c 不接受多行参数
    cid = chat_id()
    if not cid:
        return False, "没有配置群 chat_id（studio/data/feishu.json）"
    last = ""
    for identity in ("bot", "user"):
        cmd = _cli() + ["im", "+messages-send", "--chat-id", cid, "--text", text,
                        "--as", identity, "--format", "json"]
        if dry_run:
            cmd.append("--dry-run")
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout)
        except Exception as e:  # noqa: BLE001
            last = f"{identity}: {type(e).__name__} {e}"
            continue
        out = (p.stdout or "").strip()
        try:
            data = json.loads(out[out.find("{"):]) if out else {}
        except Exception:  # noqa: BLE001
            data = {}
        if p.returncode == 0 and data.get("ok") is not False:
            return True, identity
        last = f"{identity}: rc={p.returncode} {(p.stderr or out)[:150]}"
    return False, last


def notify_failure(name, label, status):
    """连续失败第一次提醒，之后每 notify_repeat 次合并一次，避免刷屏。"""
    conf = settings.load()
    if not conf.get("notify_feishu", True):
        return False, "未开启失败通知"
    streak = int((status or {}).get("fail_streak") or 1)
    every = max(1, int(conf.get("notify_repeat", 3)))
    if streak != 1 and streak % every != 0:
        return False, f"第 {streak} 次失败，按每 {every} 次合并，本轮不重复提醒"
    return send_text(format_failure(name, label, status))
