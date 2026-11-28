# -*- coding: utf-8 -*-
"""冒烟测试：只跑纯逻辑与本地接口，不碰真实采集、不写业务数据。

运行：
    python -m unittest discover -s tests -v
"""
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "studio"))
sys.path.insert(0, str(ROOT / "studio" / "collect"))

from hub import db, runlock, settings  # noqa: E402
import make_report  # noqa: E402


class TimeTests(unittest.TestCase):
    def test_fb_utc_to_beijing(self):
        self.assertEqual(db.norm_time("2026-11-27T10:00:00+0000"), "2026-11-27 18:00:00")

    def test_z_suffix(self):
        self.assertEqual(db.norm_time("2026-11-27T10:00:00Z"), "2026-11-27 18:00:00")

    def test_naive_kept_as_beijing(self):
        self.assertEqual(db.norm_time("2026-11-27 10:00:00"), "2026-11-27 10:00:00")

    def test_relative_unknown(self):
        self.assertEqual(db.norm_time("10 分钟前"), "")

    def test_cutoff_format(self):
        self.assertRegex(db.cutoff_iso(48), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

    def test_cutoff_zero_means_no_window(self):
        self.assertEqual(db.cutoff_iso(0), "")


class TopicTests(unittest.TestCase):
    def test_price_not_hit(self):
        self.assertFalse(make_report._hit("报名费 500 元", "500"))

    def test_visa_hit(self):
        self.assertTrue(make_report._hit("500 学签涨价", "500"))

    def test_score_hit(self):
        self.assertTrue(make_report._hit("190分获邀", "190"))

    def test_number_boundary(self):
        self.assertFalse(make_report._hit("1500 签证", "500"))


class SettingsTests(unittest.TestCase):
    def test_platforms_filter_unknown(self):
        self.assertEqual(settings._clean({"bench_platforms": ["bilibili", "weird"]}),
                         {"bench_platforms": ["bilibili"]})

    def test_platforms_empty_ignored(self):
        self.assertEqual(settings._clean({"bench_platforms": []}), {})

    def test_platforms_from_string(self):
        self.assertEqual(settings._clean({"bench_platforms": "zhihu, facebook"}),
                         {"bench_platforms": ["zhihu", "facebook"]})


class LockTests(unittest.TestCase):
    name = "selftest-lock"

    def tearDown(self):
        runlock.release(self.name, rc=0)
        for p in (runlock._path(self.name), runlock._last_path(self.name)):
            p.unlink(missing_ok=True)

    def test_mutex_and_fail_streak(self):
        self.assertIsNotNone(runlock.acquire(self.name, stale_sec=60))
        self.assertIsNone(runlock.acquire(self.name, stale_sec=60))

        runlock.release(self.name, rc=1, error="第一次失败")
        self.assertEqual(runlock.status(self.name)["fail_streak"], 1)

        self.assertIsNotNone(runlock.acquire(self.name, stale_sec=60))
        runlock.release(self.name, rc=1, error="第二次失败")
        self.assertEqual(runlock.status(self.name)["fail_streak"], 2)

        runlock.release(self.name, rc=0)
        self.assertEqual(runlock.status(self.name)["fail_streak"], 0)


class RenderTests(unittest.TestCase):
    def test_gradient_size(self):
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            self.skipTest("Pillow 未安装")
        sys.path.insert(0, str(ROOT / "studio" / "rewrite"))
        import xhs_render
        self.assertEqual(xhs_render._gradient().size, (1080, 1440))


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as r:
            return r.status, r.read()

    def test_health(self):
        code, _ = self.get("/healthz")
        self.assertEqual(code, 200)

    def test_hub_page_has_automation(self):
        code, body = self.get("/hub")
        self.assertEqual(code, 200)
        self.assertIn(b"auto-bar", body)

    def test_log_whitelist_rejects_unknown(self):
        import app
        self.assertIsNone(app.hub_api.tail_log("../../etc/passwd"))
        self.assertIsNotNone(app.hub_api.tail_log("bench", 5))


class NotifyTests(unittest.TestCase):
    def test_format_failure(self):
        from hub import notify
        msg = notify.format_failure("bench", "对标扫描 48h", {
            "last_finished_at": "2026-11-28 18:40:00",
            "fail_streak": 2,
            "last_error": "第 1 步退出码 1",
        })
        self.assertIn("任务失败", msg)
        self.assertIn("连续失败：2", msg)
        self.assertIn("bench_scan.log", msg)

    def test_throttle(self):
        from hub import notify
        ok, detail = notify.notify_failure("bench", "x", {"fail_streak": 2})
        self.assertFalse(ok)
        self.assertIn("不重复提醒", detail)


class BackupTests(unittest.TestCase):
    def test_integrity_ok(self):
        import sqlite3
        import tempfile
        import backup
        p = Path(tempfile.mkdtemp()) / "t.db"
        con = sqlite3.connect(p)
        con.execute("CREATE TABLE t(a)")
        con.commit()
        con.close()
        self.assertEqual(backup._integrity(p), "ok")

    def test_system_info_shape(self):
        import app
        info = app.hub_api.system_info()
        for key in ("data", "media", "backups", "profile", "logs", "disk"):
            self.assertIn(key, info)


if __name__ == "__main__":
    unittest.main()