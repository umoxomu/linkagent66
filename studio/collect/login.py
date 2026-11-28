#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""打开采集专用 Chrome，登录一次需要的平台，登录态保存在独立 profile。

用法：
    python studio/collect/login.py                       # 默认打开 Facebook / 知乎 / Instagram
    python studio/collect/login.py https://www.facebook.com https://www.xiaohongshu.com

说明：采集器用的是独立 Chrome profile（studio/data/browser_profile_chrome），
不会动你日常 Chrome 的登录状态，所以这里需要单独登录一次；之后都会记住。
"""
import sys
from pathlib import Path

STUDIO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(STUDIO_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Session, PROFILE_DIR  # noqa: E402

DEFAULT_URLS = [
    "https://www.facebook.com",
    "https://www.zhihu.com",
    "https://www.instagram.com",
]


def main():
    urls = sys.argv[1:] or DEFAULT_URLS
    print(f"采集 profile：{PROFILE_DIR}")
    print("打开：")
    for u in urls:
        print("  -", u)
    with Session(headless=False) as s:
        for i, u in enumerate(urls):
            if i == 0:
                s.page.goto(u, wait_until="domcontentloaded", timeout=60000)
            else:
                p = s.ctx.new_page()
                p.goto(u, wait_until="domcontentloaded", timeout=60000)
        print("\n请在弹出的 Chrome 窗口里登录（含验证码/二步验证）。")
        print("登录完成后回到这个窗口按回车，浏览器会关闭并保存登录态。")
        try:
            input()
        except EOFError:
            pass
    print("已保存。")


if __name__ == "__main__":
    main()