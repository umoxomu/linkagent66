# -*- coding: utf-8 -*-
"""知乎适配器（尽力而为）：主页文章 / 回答。多数内容需要登录态。"""
import re
from datetime import timedelta

from browser import ts_to_iso  # noqa: F401
from hub import db

LIST_JS = r"""
() => Array.from(document.querySelectorAll('.List-item, .Profile-list .List-item')).map(it => {
  const a = it.querySelector('.ContentItem-title a[href*="/p/"], .ContentItem-title a[href*="/answer/"]')
    || it.querySelector('a[href*="/p/"], a[href*="/answer/"]');
  const timeEl = it.querySelector('.ContentItem-time, time');
  const vote = it.querySelector('.VoteButton--up, .VoteButton');
  const excerpt = it.querySelector('.RichText, .ContentItem-excerpt');
  return {
    url: a ? a.href : '',
    title: a ? (a.innerText || '').trim() : '',
    time: timeEl ? (timeEl.getAttribute('datetime') || timeEl.innerText || '').trim() : '',
    vote: vote ? (vote.innerText || '').trim() : '',
    text: excerpt ? (excerpt.innerText || '').trim().slice(0, 800) : ''
  };
}).filter(x => x.url)
"""


def _parse_zhihu_time(s):
    s = (s or "").strip()
    if not s:
        return ""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})", s)
    if m:
        return "%s-%s-%s %s:%s:00" % m.groups()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return "%s-%s-%s 00:00:00" % m.groups()
    iso = db.norm_time(s)
    if iso:
        return iso
    now = db.now()
    m = re.search(r"(\d+)\s*分钟前", s)
    if m:
        return (now - timedelta(minutes=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
    m = re.search(r"(\d+)\s*小时前", s)
    if m:
        return (now - timedelta(hours=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
    m = re.search(r"(\d+)\s*天前", s)
    if m:
        return (now - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
    if "昨天" in s:
        return (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    return ""


def collect(session, acc, cfg):
    handle = (acc.get("handle") or "").strip()
    base = (acc.get("resolved_url") or acc.get("profile_url") or "").strip()
    if not base:
        if not handle:
            return {"error": "知乎账号缺主页地址，需人工补链接"}
        base = f"https://www.zhihu.com/people/{handle}"
    base = base.split("?")[0].rstrip("/")
    posts, html_paths, blocked = [], [], False

    for tab, label in (("/posts", "文章"), ("/answers", "回答")):
        res = session.capture(
            base + tab,
            wait_selectors=[".List-item, .ProfileMain"],
            wait_ms=2400,
            scroll=1,
            save_as=f"zhihu/{acc.get('id')}{tab.replace('/', '_')}.html")
        if "/signin" in (res.get("url") or "") or "安全验证" in (res.get("title") or ""):
            blocked = True
            break
        html_paths.append(res.get("html_path") or "")
        items = session.eval(LIST_JS) or []
        for it in items:
            u = it.get("url") or ""
            m = re.search(r"/p/(\d+)", u)
            kind, pid = ("article", m.group(1)) if m else (None, None)
            if not pid:
                m = re.search(r"/answer/(\d+)", u)
                kind, pid = ("answer", m.group(1)) if m else (None, None)
            if not pid:
                continue
            posts.append({
                "platform": "zhihu",
                "post_id": f"{kind}_{pid}",
                "url": u,
                "title": it.get("title") or ("知乎回答" if kind == "answer" else ""),
                "text": it.get("text") or "",
                "author": acc.get("name") or "",
                "published_at": _parse_zhihu_time(it.get("time")),
                "published_raw": it.get("time") or "",
                "likes": _num(it.get("vote")),
                "comments": 0, "collects": 0, "shares": 0, "views": 0,
                "duration": 0,
                "media_type": "text",
                "cover_url": "",
                "extra": {"tab": label},
                "raw_path": res.get("html_path") or "",
            })
        if posts:
            break

    if blocked:
        return {"error": "知乎要求登录/安全验证，先在采集浏览器里登录一次",
                "account": {"resolved_url": base}}
    if not posts:
        return {"error": "知乎主页没解析到内容（登录墙或页面改版）",
                "account": {"resolved_url": base},
                "raw_path": html_paths[0] if html_paths else ""}
    return {"account": {"resolved_url": base}, "posts": posts}


def _num(s):
    s = (s or "").strip().replace(",", "")
    m = re.match(r"(\d+(?:\.\d+)?)\s*万", s)
    if m:
        return int(float(m.group(1)) * 10000)
    m = re.match(r"(\d+)", s)
    return int(m.group(1)) if m else 0


def media(session, post):
    return {}