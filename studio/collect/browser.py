# -*- coding: utf-8 -*-
"""浏览器采集底座：Playwright + 本机 Edge + 持久化 profile。

原则：先把页面完整渲染到本地 HTML（存 data/raw/），再解析；不裸抓接口。
同一时间只允许一个采集进程占用浏览器（profile 不能并发打开）。
"""
import json
import os
import random
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

STUDIO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(STUDIO_DIR))

from hub import db  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

PROFILE_DIR = db.DATA_DIR / "browser_profile_chrome"
LOCK_FILE = db.DATA_DIR / "browser.lock"
LOCK_STALE_SEC = 1800

# 用本机 Chrome；独立自动化 profile，不碰日常 Chrome 的配置
CHANNEL = os.environ.get("LZ_BROWSER_CHANNEL", "chrome")
FALLBACK_CHANNEL = "msedge"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class BrowserBusy(RuntimeError):
    pass


def _acquire_lock():
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    if LOCK_FILE.exists():
        try:
            if time.time() - LOCK_FILE.stat().st_mtime > LOCK_STALE_SEC:
                LOCK_FILE.unlink(missing_ok=True)
        except OSError:
            pass
    try:
        fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except FileExistsError:
        raise BrowserBusy("已有采集任务占用浏览器，稍后再试（或删除 data/browser.lock）")


def _release_lock():
    try:
        LOCK_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def ts_to_iso(ts):
    """unix 秒 → 东八区 ISO。"""
    from datetime import datetime
    try:
        return datetime.fromtimestamp(int(ts), db.TZ).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:  # noqa: BLE001
        return ""


def wait_human(a=0.8, b=2.0):
    time.sleep(random.uniform(a, b))


class Session:
    def __init__(self, headless=True, channel=None):
        self.headless = headless
        self.channel = channel or CHANNEL
        self._pw = None
        self.ctx = None
        self.page = None
        self.ua = UA

    def __enter__(self):
        _acquire_lock()
        try:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            PROFILE_DIR.mkdir(parents=True, exist_ok=True)
            kwargs = dict(
                headless=self.headless,
                viewport={"width": 1440, "height": 900},
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                args=["--disable-blink-features=AutomationControlled",
                      "--no-first-run", "--no-default-browser-check"],
            )
            try:
                self.ctx = self._pw.chromium.launch_persistent_context(
                    str(PROFILE_DIR), channel=self.channel, **kwargs)
            except Exception:
                if self.channel == FALLBACK_CHANNEL:
                    raise
                self.ctx = self._pw.chromium.launch_persistent_context(
                    str(PROFILE_DIR), channel=FALLBACK_CHANNEL, **kwargs)
                self.channel = FALLBACK_CHANNEL
            self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
            self.page.set_default_timeout(45000)
            try:
                self.ua = self.page.evaluate("navigator.userAgent") or UA
            except Exception:  # noqa: BLE001
                pass
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *exc):
        try:
            if self.ctx:
                self.ctx.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._pw:
                self._pw.stop()
        except Exception:  # noqa: BLE001
            pass
        _release_lock()

    # -------------------------------------------------- 渲染
    def capture(self, url, needles=(), wait_selectors=(), wait_ms=1800, scroll=0,
                save_as="", timeout=60000):
        """打开页面，等待渲染，保存 HTML，并收集命中 needles 的接口 JSON。"""
        responses = []

        def on_resp(r):
            responses.append(r)

        self.page.on("response", on_resp)
        try:
            try:
                self.page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            except Exception as e:  # noqa: BLE001
                if "Timeout" not in str(e):
                    raise
            time.sleep(0.6)
            for sel in wait_selectors:
                try:
                    self.page.wait_for_selector(sel, timeout=12000)
                except Exception:  # noqa: BLE001
                    pass
            for _ in range(max(0, int(scroll))):
                self.page.mouse.wheel(0, 1000)
                time.sleep(0.9)
            if wait_ms:
                self.page.wait_for_timeout(wait_ms)
            html = self.page.content()
            final_url = self.page.url
            title = self.page.title()
        finally:
            try:
                self.page.remove_listener("response", on_resp)
            except Exception:  # noqa: BLE001
                pass

        data = []
        if needles:
            for r in responses:
                u = r.url
                if not any(n in u for n in needles):
                    continue
                try:
                    data.append({"url": u, "status": r.status, "json": r.json()})
                except Exception:  # noqa: BLE001
                    continue
        out = {"url": final_url, "title": title, "html": html,
               "responses": data, "html_path": ""}
        if save_as:
            p = db.RAW_DIR / save_as
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(html, encoding="utf-8")
            out["html_path"] = str(p.relative_to(db.DATA_DIR)).replace("\\", "/")
        return out

    def eval(self, js):
        try:
            return self.page.evaluate(js)
        except Exception:  # noqa: BLE001
            return None

    # -------------------------------------------------- 请求
    def api_json(self, url, referer="", tries=2, timeout=30000):
        headers = {"Referer": referer or "https://www.bilibili.com/", "User-Agent": self.ua}
        for i in range(max(1, tries)):
            try:
                r = self.ctx.request.get(url, headers=headers, timeout=timeout)
                if r.ok:
                    return r.json()
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1.0 + i)
        return None

    def download(self, url, dest, referer="", timeout=180, max_bytes=600 * 1024 * 1024):
        """流式下载到 dest，返回字节数。Cookie 取自当前浏览器上下文。"""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            cookie = "; ".join(f"{c['name']}={c['value']}" for c in self.ctx.cookies())
        except Exception:  # noqa: BLE001
            cookie = ""
        req = urllib.request.Request(url, headers={
            "User-Agent": self.ua,
            "Referer": referer or "https://www.bilibili.com/",
            "Cookie": cookie,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        tmp = dest.with_name(dest.name + ".part")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
                total = 0
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise RuntimeError("文件超过大小上限")
                    f.write(chunk)
            tmp.replace(dest)
            return total
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            resp = self.ctx.request.get(
                url, headers={"Referer": referer or "https://www.bilibili.com/"},
                timeout=timeout * 1000)
            if not resp.ok:
                raise RuntimeError(f"下载失败 HTTP {resp.status}")
            body = resp.body()
            if len(body) > max_bytes:
                raise RuntimeError("文件超过大小上限")
            dest.write_bytes(body)
            return len(body)


def rel_to_data(path):
    try:
        return str(Path(path).resolve().relative_to(db.DATA_DIR.resolve())).replace("\\", "/")
    except Exception:  # noqa: BLE001
        return ""