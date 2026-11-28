# -*- coding: utf-8 -*-
"""B站适配器：搜索页解析空间地址 → 空间页捕获投稿接口 → 48h 内投稿入库。

不直接构造带签名的接口请求；签名参数由浏览器自己生成，我们只读渲染结果。
"""
import re
import urllib.parse
from datetime import datetime, timedelta

from browser import ts_to_iso, wait_human  # noqa: F401

SPACE_RE = re.compile(r"space\.bilibili\.com/(?:zh-Hans/|zh-CN/)?(\d+)")
BV_RE = re.compile(r"(BV[0-9A-Za-z]{10})")

DOM_JS = r"""
() => Array.from(document.querySelectorAll('.bili-video-card')).map(c => {
  const a = c.querySelector('a[href*="/video/BV"]');
  const m = a ? a.href.match(/video\/(BV[0-9A-Za-z]+)/) : null;
  const t = c.querySelector('.bili-video-card__info--tit, h3');
  const d = c.querySelector('.bili-video-card__info--date');
  const stats = Array.from(c.querySelectorAll('.bili-video-card__stats--item'))
    .map(x => (x.innerText || '').trim());
  return {
    bvid: m ? m[1] : '',
    url: a ? a.href : '',
    title: t ? (t.getAttribute('title') || t.innerText || '').trim() : '',
    date: d ? (d.innerText || '').trim() : '',
    stats: stats
  };
}).filter(x => x.bvid)
"""


def _parse_rel_date(s):
    now = datetime.now()
    s = (s or "").strip()
    if not s:
        return ""
    try:
        m = re.match(r"(\d+)\s*分钟前", s)
        if m:
            return (now - timedelta(minutes=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
        m = re.match(r"(\d+)\s*小时前", s)
        if m:
            return (now - timedelta(hours=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
        if s in ("刚刚", "刚才"):
            return now.strftime("%Y-%m-%d %H:%M:%S")
        if s == "昨天":
            return (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        if s == "前天":
            return (now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
        m = re.match(r"(\d+)\s*天前", s)
        if m:
            return (now - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d %H:%M:%S")
        m = re.match(r"(\d{1,2})-(\d{1,2})$", s)
        if m:
            dt = datetime(now.year, int(m.group(1)), int(m.group(2)))
            if dt > now:
                dt = datetime(now.year - 1, int(m.group(1)), int(m.group(2)))
            return dt.strftime("%Y-%m-%d 00:00:00")
        m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
        if m:
            return "%s-%02d-%02d 00:00:00" % (m.group(1), int(m.group(2)), int(m.group(3)))
    except Exception:  # noqa: BLE001
        return ""
    return ""


def _dur_sec(length):
    try:
        parts = [int(x) for x in str(length).split(":")]
        sec = 0
        for p in parts:
            sec = sec * 60 + p
        return sec
    except Exception:  # noqa: BLE001
        return 0


def resolve_space(session, acc):
    """账号 → (空间地址, mid)。优先用已解析地址，其次渲染搜索页。"""
    candidates = [acc.get("resolved_url"), acc.get("profile_url")]
    try:
        import json
        candidates += json.loads(acc.get("seed_urls") or "[]")
    except Exception:  # noqa: BLE001
        pass
    for raw in candidates:
        m = SPACE_RE.search(str(raw or ""))
        if m:
            return f"https://space.bilibili.com/{m.group(1)}", m.group(1)

    search_url = acc.get("search_url") or ""
    if not search_url and acc.get("handle"):
        search_url = ("https://search.bilibili.com/upuser?keyword="
                      + urllib.parse.quote(acc["handle"]))
    if not search_url:
        return "", ""

    res = session.capture(
        search_url,
        wait_selectors=[".b-user-card, .user-list, .bili-user-card"],
        wait_ms=2200,
        save_as=f"bilibili/search_{acc.get('id')}.html")
    hrefs = session.eval(
        "() => Array.from(document.querySelectorAll("
        "'a[href*=\"space.bilibili.com\"]')).map(a => a.href).slice(0, 40)") or []
    for href in hrefs:
        m = SPACE_RE.search(href)
        if m:
            return f"https://space.bilibili.com/{m.group(1)}", m.group(1)
    m = SPACE_RE.search(res.get("html") or "")
    if m:
        return f"https://space.bilibili.com/{m.group(1)}", m.group(1)
    return "", ""


def collect(session, acc, cfg):
    space, mid = resolve_space(session, acc)
    if not space:
        return {"error": "未能解析 B站空间地址（搜索无结果 / 搜索页需登录）"}
    wait_human(2.0, 3.5)  # 搜索页之后立刻开空间页容易触发风控

    vlist, uinfo, followers, res = [], {}, "", None
    risk = ""
    for attempt in range(2):
        res = session.capture(
            space + "/video",
            needles=["arc/search", "acc/info", "relation/stat"],
            wait_selectors=[".bili-video-card"],
            wait_ms=4200 if attempt == 0 else 6500,
            scroll=1,
            save_as=f"bilibili/space_{mid}.html")
        vlist, uinfo, followers = [], {}, ""
        for item in res["responses"]:
            u, j = item["url"], item.get("json") or {}
            if not isinstance(j.get("data"), dict):
                if isinstance(j, dict) and j.get("code") in (-352, -412, -401):
                    risk = f"接口返回 {j.get('code')} {j.get('message') or ''}".strip()
                continue
            if "arc/search" in u and not vlist:
                vlist = ((j["data"].get("list") or {}).get("vlist") or [])
            elif "acc/info" in u:
                uinfo = j["data"]
            elif "relation/stat" in u:
                followers = j["data"].get("follower") or ""
        if vlist:
            break
        if attempt == 0:
            wait_human(16.0, 20.0)  # B站对同一空间短时间重复访问会返回空列表

    posts = []
    for v in vlist:
        bvid = v.get("bvid") or ""
        if not bvid:
            continue
        created = v.get("created") or 0
        posts.append({
            "platform": "bilibili",
            "post_id": bvid,
            "url": f"https://www.bilibili.com/video/{bvid}",
            "title": (v.get("title") or "").replace('<em class="keyword">', "").replace("</em>", ""),
            "text": v.get("description") or "",
            "author": v.get("author") or uinfo.get("name") or acc.get("name") or "",
            "published_at": ts_to_iso(created),
            "published_raw": str(created or ""),
            "likes": int(v.get("like") or 0),
            "comments": int(v.get("comment") or 0),
            "collects": int(v.get("favorites") or 0),
            "shares": 0,
            "views": int(v.get("play") or 0),
            "duration": _dur_sec(v.get("length")),
            "media_type": "video",
            "cover_url": ("https:" + v["pic"]) if str(v.get("pic") or "").startswith("//") else (v.get("pic") or ""),
            "extra": {"aid": v.get("aid"), "mid": mid, "typeid": v.get("typeid")},
            "raw_path": res.get("html_path") or "",
        })

    if not posts:
        cards = session.eval(DOM_JS) or []
        for c in cards:
            published_raw = c.get("date") or ""
            posts.append({
                "platform": "bilibili",
                "post_id": c["bvid"],
                "url": c.get("url") or f"https://www.bilibili.com/video/{c['bvid']}",
                "title": c.get("title") or "",
                "text": "",
                "author": uinfo.get("name") or acc.get("name") or "",
                "published_at": _parse_rel_date(published_raw),
                "published_raw": published_raw,
                "likes": 0, "comments": 0, "collects": 0, "shares": 0, "views": 0,
                "duration": 0,
                "media_type": "video",
                "cover_url": "",
                "extra": {"mid": mid, "from_dom": True},
                "raw_path": res.get("html_path") or "",
            })

    if not posts:
        return {"error": f"空间页未解析到投稿（{risk or '可能需要登录、或 B站短时间重复访问风控'}）",
                "space": space, "mid": mid,
                "account": {"resolved_url": space,
                            "followers": str(followers or acc.get("followers") or "")}}

    account = {
        "resolved_url": space,
        "followers": str(followers or acc.get("followers") or ""),
        "notes": "",
    }
    if uinfo.get("sign"):
        account["notes"] = str(uinfo["sign"])[:200]
    return {
        "account": account,
        "posts": posts,
        "truncated": bool(vlist) and all(
            p["published_at"] and p["published_at"] >= _hours_ago(48) for p in posts),
        "space": space,
        "mid": mid,
    }


def _hours_ago(h):
    return (datetime.now() - timedelta(hours=h)).strftime("%Y-%m-%d %H:%M:%S")


def media(session, post):
    """取播放地址：优先 durl 单文件 mp4，退而取 DASH 音频。"""
    bvid = post.get("post_id") or ""
    url = post.get("url") or f"https://www.bilibili.com/video/{bvid}"
    if not bvid:
        return {}
    j = session.api_json(
        f"https://api.bilibili.com/x/player/pagelist?bvid={bvid}", referer=url)
    cid = 0
    if isinstance(j, dict) and isinstance(j.get("data"), list) and j["data"]:
        cid = j["data"][0].get("cid") or 0
    if not cid:
        return {"error": "取不到 cid"}
    p = session.api_json(
        f"https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}"
        "&qn=32&fnval=1&fnver=0&fourk=0", referer=url)
    d = (p or {}).get("data") if isinstance(p, dict) else None
    if not isinstance(d, dict):
        return {"error": "playurl 无数据（可能需要登录）"}
    out = {}
    durl = d.get("durl") or []
    if durl:
        out["video_url"] = durl[0].get("url") or ""
        out["duration"] = int((durl[0].get("length") or 0) / 1000)
    else:
        dash = d.get("dash") or {}
        audios = dash.get("audio") or []
        if audios:
            out["audio_url"] = audios[0].get("baseUrl") or audios[0].get("base_url") or ""
            out["duration"] = int(float(dash.get("duration") or 0))
    return out