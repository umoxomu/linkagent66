# -*- coding: utf-8 -*-
"""内置调度器：对标扫描（默认 48h）、飞书读取（默认 2h）、每日备份。

- 60 秒一轮，只读 settings.json，改设置立即生效，不用重启；
- 记录上次启动时间，机器休眠/关机错过的轮次，启动后会立刻补一次；
- 任务本身有进程锁，和网页「立即执行」不会撞车。
"""
import threading
import time
from datetime import datetime

from hub import db, runners, settings

_LOOP_SEC = 60
_started = False
_lock = threading.Lock()


def _seed_ts(name):
    """没有运行记录时，用业务库里最后一次运行时间兜底，避免升级后一启动就重扫。"""
    try:
        if name == "bench":
            conn = db.connect_bench()
            row = conn.execute("SELECT started_at FROM scan_run ORDER BY id DESC LIMIT 1").fetchone()
            conn.close()
            if row and row["started_at"]:
                return db.datetime.strptime(row["started_at"], db.FMT).replace(tzinfo=db.TZ).timestamp()
        if name == "feishu":
            state = db.jloads((db.DATA_DIR / "feishu_links_state.json").read_text(encoding="utf-8"), {})
            last = state.get("last_run") or ""
            if last:
                return db.datetime.fromisoformat(last).timestamp()
    except Exception:  # noqa: BLE001
        return None
    return None


def _due(name, interval_hours):
    st = runners.status(name)
    ts = st.get("started_ts") or _seed_ts(name)
    if not ts:
        return True
    return (time.time() - float(ts)) >= max(1, interval_hours) * 3600


def _start(name, steps, log_name, label):
    res = runners.start(name, steps, log_name, label)
    if res.get("started"):
        print(f"[{db.now_iso()}] 调度：启动 {label}", flush=True)
    elif res.get("already"):
        print(f"[{db.now_iso()}] 调度：{label} 已在运行，跳过", flush=True)
    return res


def tick():
    """跑一轮检查。返回本轮实际启动的任务名，便于测试。"""
    conf = settings.load()
    fired = []

    if conf.get("bench_auto") and _due("bench", conf["bench_interval_hours"]):
        steps = runners.bench_steps(hours=48,
                                    platforms=conf.get("bench_platforms") or ("zhihu", "facebook"),
                                    with_report=bool(conf.get("bench_report")))
        if _start("bench", steps, "bench_scan.log",
                  f"对标扫描 {conf['bench_interval_hours']}h").get("started"):
            fired.append("bench")

    if conf.get("feishu_auto") and _due("feishu", conf["feishu_interval_hours"]):
        if _start("feishu", runners.feishu_steps(), "feishu_links.log",
                  f"飞书读取 {conf['feishu_interval_hours']}h").get("started"):
            fired.append("feishu")

    if conf.get("backup_auto"):
        now = datetime.now(db.TZ)
        st = runners.status("backup")
        last_day = (st.get("last_finished_at") or "")[:10]
        if now.hour >= int(conf.get("backup_hour", 3)) and last_day != now.strftime("%Y-%m-%d"):
            if _start("backup", runners.backup_steps(), "backup.log", "每日备份").get("started"):
                fired.append("backup")

    return fired


def _loop():
    while True:
        try:
            tick()
        except Exception as e:  # noqa: BLE001
            print(f"[{db.now_iso()}] 调度异常 {type(e).__name__}: {e}", flush=True)
        time.sleep(_LOOP_SEC)


def start():
    global _started
    with _lock:
        if _started:
            return False
        _started = True
        threading.Thread(target=_loop, daemon=True, name="lz-scheduler").start()
        return True


def snapshot():
    conf = settings.load()
    return {
        "settings": conf,
        "runs": {k: runners.status(k) for k in ("bench", "feishu", "backup")},
        "server_time": db.now_iso(),
    }