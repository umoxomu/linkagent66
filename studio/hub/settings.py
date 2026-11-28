# -*- coding: utf-8 -*-
"""自动化设置：存在 data/settings.json，网页与调度器共用。

写入用临时文件 + os.replace，避免并发写坏；读时与默认值合并，新增字段自动带默认。
"""
import json
import os
import re
import threading

from hub import db

PATH = db.DATA_DIR / "settings.json"

DEFAULTS = {
    # 飞书群读取：按小时，0 表示不自动
    "feishu_auto": True,
    "feishu_interval_hours": 2,
    # 对标账号扫描：默认 48 小时一轮，扫完顺带出一份 48h 报告
    "bench_auto": True,
    "bench_interval_hours": 48,
    "bench_report": True,
    # 参与对标扫描的平台；bilibili 是实验项，风控较严
    "bench_platforms": ["zhihu", "facebook"],
    # 每天几点做备份
    "backup_auto": True,
    "backup_hour": 3,
    "backup_keep": 14,
    # 登录态（Cookie/本地存储）每天打包一份，滚动保留
    "backup_profile": True,
    "profile_keep": 3,
    # 任务失败推到飞书群（默认发到 studio/data/feishu.json 里的群）
    "notify_feishu": True,
    "notify_repeat": 3,
    "notify_chat": "",
}

BENCH_PLATFORMS = ("zhihu", "facebook", "bilibili")

_LOCK = threading.Lock()


def _platforms(v):
    """接受列表或 "zhihu,facebook" 字符串，只保留已接适配器的平台。"""
    if isinstance(v, str):
        v = re.split(r"[,，\s]+", v)
    if not isinstance(v, (list, tuple)):
        return None
    out = [p for p in (str(x).strip() for x in v) if p in BENCH_PLATFORMS]
    return out or None


def _clean(patch):
    out = {}
    for k, v in (patch or {}).items():
        if k not in DEFAULTS:
            continue
        if isinstance(DEFAULTS[k], bool):
            out[k] = bool(v)
        elif isinstance(DEFAULTS[k], list):
            cleaned = _platforms(v)
            if cleaned:
                out[k] = cleaned
        elif isinstance(DEFAULTS[k], int):
            try:
                out[k] = int(v)
            except (TypeError, ValueError):
                continue
        else:
            out[k] = v
    if "feishu_interval_hours" in out:
        out["feishu_interval_hours"] = max(1, min(168, out["feishu_interval_hours"]))
    if "bench_interval_hours" in out:
        out["bench_interval_hours"] = max(1, min(720, out["bench_interval_hours"]))
    if "backup_hour" in out:
        out["backup_hour"] = max(0, min(23, out["backup_hour"]))
    if "backup_keep" in out:
        out["backup_keep"] = max(1, min(90, out["backup_keep"]))
    if "profile_keep" in out:
        out["profile_keep"] = max(1, min(10, out["profile_keep"]))
    if "notify_repeat" in out:
        out["notify_repeat"] = max(1, min(20, out["notify_repeat"]))
    return out


def load():
    data = {}
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = {}
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    if isinstance(data, dict):
        out.update(_clean(data))
    return out


def update(patch):
    with _LOCK:
        cur = load()
        cur.update(_clean(patch))
        db.DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, PATH)
        return cur