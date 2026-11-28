# -*- coding: utf-8 -*-
"""后台任务的统一入口：拿锁 → 起子进程 → 顺序执行多步 → 释放锁并记录结果。

网页"立即执行"和内置调度器都走这里，所以重复点击、定时与手动重叠时，
第二个请求会直接拿到 already=True，不会起第二个进程。
"""
import os
import subprocess
import sys
import threading

from hub import db, runlock

STUDIO = db.BASE_DIR
LOG_DIR = db.DATA_DIR / "logs"


def bench_steps(hours=48, platforms=("zhihu", "facebook"), limit=0, with_report=True):
    if isinstance(platforms, str):
        platforms = [p.strip() for p in platforms.replace("，", ",").split(",") if p.strip()]
    args = ["--platform", ",".join(platforms) or "all", "--hours", str(hours)]
    if limit:
        args += ["--limit", str(limit)]
    steps = [(STUDIO / "collect" / "bench_scan.py", args)]
    if with_report:
        steps.append((STUDIO / "collect" / "make_report.py", ["--hours", str(hours)]))
    return steps


def feishu_steps():
    return [(STUDIO / "collect" / "feishu_links.py", ["--once"])]


def backup_steps():
    return [(STUDIO / "backup.py", [])]


def _watch(name, steps, log_name, label=""):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / log_name
    rc, err = 0, ""
    for i, (script, args) in enumerate(steps, 1):
        cmd = [sys.executable, str(script)] + [str(a) for a in args]
        try:
            log = open(log_path, "a", encoding="utf-8")
        except OSError:
            rc, err = -1, f"无法写日志 {log_path}"
            break
        with log:
            log.write(f"\n[{db.now_iso()}] RUN {' '.join(cmd)}\n")
            log.flush()
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            try:
                p = subprocess.Popen(cmd, cwd=str(db.BASE_DIR.parent), stdout=log,
                                     stderr=subprocess.STDOUT, env=env)
            except Exception as e:  # noqa: BLE001
                rc, err = -1, f"启动失败 {type(e).__name__}: {e}"
                break
            runlock.update(name, pid=p.pid, stage=i, stages=len(steps))
            rc = p.wait()
        if rc != 0:
            err = f"第 {i} 步退出码 {rc}"
            break
    runlock.release(name, rc=rc, error=err)
    if rc != 0:
        try:
            from hub import notify
            ok, detail = notify.notify_failure(name, label or name, runlock.status(name))
            print(f"[{db.now_iso()}] 失败通知 {'已发送' if ok else '未发送'}：{detail}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[{db.now_iso()}] 失败通知异常 {type(e).__name__}: {e}", flush=True)


def start(name, steps, log_name, label="", stale_sec=4 * 3600):
    """返回 {started, already, status}。已有同名任务在跑时不重复启动。"""
    lock = runlock.acquire(name, stale_sec=stale_sec)
    if not lock:
        return {"started": False, "already": True, "status": status(name)}
    runlock.update(name, label=label or name, steps=[getattr(s[0], "name", str(s[0])) for s in steps],
                   stages=len(steps), stage=0)
    threading.Thread(target=_watch, args=(name, steps, log_name, label or name),
                     daemon=True).start()
    return {"started": True, "already": False, "status": status(name)}


def status(name, stale_sec=4 * 3600):
    st = runlock.status(name, stale_sec=stale_sec)
    st["label"] = st.get("label") or ""
    return st