# -*- coding: utf-8 -*-
"""Facebook 适配器（尽力而为）：主页公开帖子。多数主页对未登录浏览器设墙。"""
import re
from datetime import datetime, timedelta

from hub import db

LIST_JS = r"""
() => Array.from(document.querySelectorAll('[role="article"]')).map(a => {
  const links = Array.from(a.querySelectorAll(
    'a[href*="/posts/"], a[href*="/permalink/"], a[href*="story_fbid="]'));
  const t = a.querySelector('time, abbr');
  const msg = a.querySelector('[data-ad-preview="message"], [data-ad-comet-preview="message"]');
  return {
    url: links.length ? links[0].href : '',
    text: msg ? (msg.innerText || '').trim() : (a.innerText || '').trim().slice(0, 1500),
    time: t ? (t.getAttribute('datetime') || t.getAttribute('title') || (t.innerText || '')) : ''
  };
}).filter(x => x.text && x.text.length > 20)
"""


def _parse_time(s):
    s = (s or "").strip()
    if not s:
        return ""
    # <time datetime="2026-11-27T10:00:00+0000"> 是 UTC，必须换算成北京时间再入库，
    # 否则会早 8 小时，48 小时窗口会放进 56 小时前的内容
    iso = db.norm_time(s)
    if iso:
        return iso
    now = db.now()
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", s)
    if m:
        return "%s-%02d-%02d 00:00:00" % (m.group(1), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{1,2})月(\d{1,2})日", s)
    if m:
        dt = datetime(now.year, int(m.group(1)), int(m.group(2)))
        if dt > now:
            dt = datetime(now.year - 1, int(m.group(1)), int(m.group(2)))
        return dt.strftime("%Y-%m-%d 00:00:00")
    m = re.search(r"(\d+)\s*(?:分钟|minutes?)", s, re.I)
    if m:
        return (now - timedelta(minutes=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
    m = re.search(r"(\d+)\s*(?:小时|hours?)", s, re.I)
    if m:
        return (now - timedelta(hours=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
    m = re.search(r"(\d+)\s*(?:天|days?)", s, re.I)
    if m:
        return (now - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
    if "昨天" in s or "Yesterday" in s:
        return (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    return ""


def _pid(url):
    for pat in (r"/posts/(\w+)", r"story_fbid=(\w+)", r"/permalink/(\w+)"):
        m = re.search(pat, url or "")
        if m:
            return m.group(1)
    return ""


def collect(session, acc, cfg):
    url = acc.get("resolved_url") or acc.get("profile_url") or ""
    if not url:
        return {"error": "Facebook 账号缺主页地址"}
    res = session.capture(
        url,
        wait_selectors=['[role="article"]'],
        wait_ms=3000,
        scroll=2,
        save_as=f"facebook/{(acc.get('handle') or acc.get('id'))}.html")
    low = (res.get("url") or "").lower()
    if "/login" in low or "log in" in (res.get("title") or "").lower():
        return {"error": "Facebook 要求登录，先在采集浏览器里登录一次",
                "account": {"resolved_url": url}}
    items = session.eval(LIST_JS) or []
    posts, seen = [], set()
    for it in items:
        u = it.get("url") or ""
        pid = _pid(u) or f"h{abs(hash(it.get('text', '')))}"
        if pid in seen:
            continue
        seen.add(pid)
        text = re.sub(r"\s+", " ", it.get("text") or "").strip()
        title = text[:40] + ("…" if len(text) > 40 else "")
        posts.append({
            "platform": "facebook",
            "post_id": pid,
            "url": u or url,
            "title": title,
            "text": text,
            "author": acc.get("name") or "",
            "published_at": _parse_time(it.get("time")),
            "published_raw": it.get("time") or "",
            "likes": 0, "comments": 0, "collects": 0, "shares": 0, "views": 0,
            "duration": 0,
            "media_type": "text",
            "cover_url": "",
            "extra": {},
            "raw_path": res.get("html_path") or "",
        })
    if not posts:
        return {"error": "Facebook 主页没解析到公开帖子（多为登录墙）",
                "account": {"resolved_url": url},
                "raw_path": res.get("html_path") or ""}
    return {"account": {"resolved_url": url}, "posts": posts}


def media(session, post):
    return {}