# -*- coding: utf-8 -*-
"""采集/备份任务的进程级互斥锁与运行状态。

一个任务对应 data/locks/<name>.lock 一个 JSON 文件：
- 用 O_CREAT|O_EXCL 原子创建，拿到锁才允许起进程；
- 文件里存 pid / 开始时间 / 最后结果，网页据此显示"运行中/上次结果"；
- 超过 stale_sec 的旧锁视为残留，直接接管，避免上次崩溃后永久卡死。
"""
import json
import os
import time

from hub import db

LOCK_DIR = db.DATA_DIR / "locks"


def _path(name):
    return LOCK_DIR / f"{name}.lock"


def _read(name):
    try:
        return json.loads(_path(name).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _last_path(name):
    return LOCK_DIR / f"{name}.last.json"


def _read_last(name):
    try:
        return json.loads(_last_path(name).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _write_last(name, data):
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _last_path(name).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, _last_path(name))


def _write(name, data):
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _path(name).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, _path(name))


def acquire(name, stale_sec=4 * 3600):
    """拿到锁返回状态字典，已被占用返回 None。"""
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(_path(name)), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            st = _read(name)
            if not st.get("running"):
                # 上一次已经结束，锁文件只留了结果，直接接管
                try:
                    _path(name).unlink()
                except OSError:
                    pass
                continue
            age = time.time() - float(st.get("started_ts") or 0)
            if age > stale_sec:
                try:
                    _path(name).unlink()
                except OSError:
                    pass
                continue
            return None
        data = {
            "name": name,
            "pid": os.getpid(),
            "started_ts": time.time(),
            "started_at": db.now_iso(),
            "running": True,
            "label": "",
            "last_finished_at": "",
            "last_rc": None,
            "last_error": "",
        }
        os.write(fd, json.dumps(data, ensure_ascii=False).encode("utf-8"))
        os.close(fd)
        return data
    return None


def update(name, **fields):
    st = _read(name)
    st.update(fields)
    try:
        _write(name, st)
    except OSError:
        pass
    return st


def release(name, rc=0, error=""):
    # 连续失败次数单独存一份历史，锁文件被接管/清理也不丢
    prev = _read_last(name)
    streak = 0 if rc == 0 else int(prev.get("fail_streak") or 0) + 1
    now = db.now_iso()
    _write_last(name, {"last_finished_at": now, "last_rc": rc,
                       "last_error": (error or "")[:300], "fail_streak": streak})
    return update(name, running=False, finished_ts=time.time(), last_finished_at=now,
                  last_rc=rc, last_error=(error or "")[:300], fail_streak=streak)


def status(name, stale_sec=4 * 3600):
    st = _read(name)
    hist = _read_last(name)
    if not st:
        st = {"name": name, "running": False, "started_at": "", "label": ""}
    for k in ("last_finished_at", "last_rc", "last_error", "fail_streak"):
        if st.get(k) in (None, "") and hist.get(k) not in (None, ""):
            st[k] = hist[k]
    st.setdefault("last_finished_at", "")
    st.setdefault("last_rc", None)
    st.setdefault("last_error", "")
    st.setdefault("fail_streak", 0)
    age = time.time() - float(st.get("started_ts") or 0)
    if st.get("running") and age > stale_sec:
        st["running"] = False
        st["last_error"] = st.get("last_error") or "上次运行中断（超时未结束）"
    return st