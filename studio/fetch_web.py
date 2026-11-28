#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
通用网页正文抓取（主打英文媒体）。用 Playwright 无头浏览器渲染后提取正文。

用法：
    python studio/fetch_web.py "https://www.abc.net.au/news/..."
    python studio/fetch_web.py URL --out article.txt --json meta.json
    python studio/fetch_web.py URL --browser chrome      # 换浏览器内核
"""
import argparse
import json
import re
import sys
from pathlib import Path

EXTRACT_JS = r"""
() => {
  const text = (el) => (el ? (el.innerText || '').trim() : '');

  // 弹窗/干扰节点先清掉
  const killSel = ['script', 'style', 'noscript', 'iframe', 'nav', 'header', 'footer',
                   'aside', 'form', 'svg', 'button',
                   '[role="navigation"]', '[role="banner"]', '[role="complementary"]',
                   '[aria-hidden="true"]', '.advert', '.advertisement', '.ads', '.ad',
                   '.newsletter', '.subscribe', '.paywall', '.cookie', '.consent',
                   '.related', '.recommended', '.social-share', '.comments',
                   '.sidebar', '.breadcrumb', '.tags', '.byline-social'];
  killSel.forEach(s => document.querySelectorAll(s).forEach(e => e.remove()));

  const cands = [];
  const add = (el, weight) => {
    if (!el) return;
    const t = text(el);
    const paras = el.querySelectorAll('p').length;
    if (t.length < 300 || paras < 2) return;
    cands.push({ el, score: t.length * weight + paras * 60 });
  };

  document.querySelectorAll('article').forEach(e => add(e, 1.6));
  document.querySelectorAll('[itemprop="articleBody"]').forEach(e => add(e, 1.5));
  document.querySelectorAll('[class*="article-body"],[class*="story-body"],[class*="articleBody"],'
    + '[class*="post-content"],[class*="entry-content"],[class*="content-body"],'
    + '[class*="article__body"],[class*="story__body"],[class*="article-content"]')
    .forEach(e => add(e, 1.35));
  document.querySelectorAll('main').forEach(e => add(e, 1.0));

  // 兜底：p 标签总字数最多的公共父容器
  const scoreMap = new Map();
  document.querySelectorAll('p').forEach(p => {
    const t = (p.innerText || '').trim();
    if (t.length < 40) return;
    let cur = p.parentElement;
    for (let i = 0; i < 3 && cur; i++) {
      scoreMap.set(cur, (scoreMap.get(cur) || 0) + t.length);
      cur = cur.parentElement;
    }
  });
  let bestP = null, bestV = 0;
  scoreMap.forEach((v, k) => { if (v > bestV) { bestV = v; bestP = k; } });
  if (bestP) cands.push({ el: bestP, score: bestV * 1.1 });

  cands.sort((a, b) => b.score - a.score);
  const win = cands.length ? cands[0].el : document.body;

  // 元数据
  const meta = (names) => {
    for (const n of names) {
      const m = document.querySelector(`meta[property="${n}"],meta[name="${n}"]`);
      if (m && m.content && m.content.trim()) return m.content.trim();
    }
    return '';
  };
  const timeAttr = document.querySelector('time[datetime]');

  return {
    title: meta(['og:title', 'twitter:title']) || (document.querySelector('h1') ? text(document.querySelector('h1')) : '') || document.title,
    site: meta(['og:site_name']) || location.hostname,
    author: meta(['article:author', 'author', 'og:article:author']) || text(document.querySelector('[rel="author"],[class*="byline"],[class*="author"]')),
    published: meta(['article:published_time', 'og:updated_time', 'datePublished', 'pubdate'])
               || (timeAttr ? timeAttr.getAttribute('datetime') : ''),
    description: meta(['og:description', 'description']),
    lang: document.documentElement.lang || '',
    text: (win.innerText || '').trim(),
    wordCount: (win.innerText || '').trim().length,
  };
}
"""

NOISE_LINES = re.compile(
    r"^(advertisement|subscribe|sign up|share this|read more|related|"
    r"cookie|accept all|skip to|jump to|menu|search|log in|sign in|"
    r"follow us|download the app|listen|watch|play|image:|photo:|credit:|"
    r"topic:|posted\s|updated\s|by\s+[A-Z][a-z]+\s+[A-Z]|published\s)",
    re.I,
)

# 整行是括号包裹的图片/视频说明，如 "(ABC News: Ebony ten Broeke)"
CAPTION_RE = re.compile(r"^[\(（][^\)）]{3,80}[\)）]$")


def clean(text):
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        if NOISE_LINES.match(line):
            continue
        if CAPTION_RE.match(line):
            continue
        if len(line) <= 2 and not line.isalnum():
            continue
        lines.append(line)
    out = "\n".join(lines).strip()
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out


def fetch(url, browser="chrome", timeout=45000, wait=2500, save_html=""):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel=browser, headless=True)
        except Exception:
            b = p.chromium.launch(channel="msedge", headless=True)
        ctx = b.new_context(
            viewport={"width": 1366, "height": 900},
            locale="en-AU",
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        )
        pg = ctx.new_page()
        pg.goto(url, wait_until="domcontentloaded", timeout=timeout)
        pg.wait_for_timeout(wait)
        # 懒加载：滚到底再回顶
        try:
            pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            pg.wait_for_timeout(1200)
            pg.evaluate("window.scrollTo(0, 0)")
            pg.wait_for_timeout(400)
        except Exception:
            pass
        data = pg.evaluate(EXTRACT_JS)
        final_url = pg.url
        if save_html:
            p_html = Path(save_html)
            p_html.parent.mkdir(parents=True, exist_ok=True)
            p_html.write_text(pg.content(), encoding="utf-8")
            data["html_path"] = save_html
        b.close()

    data["text"] = clean(data.get("text", ""))
    data["url"] = url
    data["final_url"] = final_url
    data["ok"] = len(data["text"]) >= 300
    if not data["ok"]:
        data["reason"] = "正文过短或提取失败（可能是付费墙/需登录/JS 渲染异常）"
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--out", help="正文输出文件")
    ap.add_argument("--json", help="元数据输出文件")
    ap.add_argument("--browser", default="chrome")
    ap.add_argument("--timeout", type=int, default=45000)
    ap.add_argument("--save-html", default="", help="把渲染后的 HTML 存到本地")
    args = ap.parse_args()

    data = fetch(args.url, args.browser, args.timeout, save_html=args.save_html)

    if args.out:
        Path(args.out).write_text(data["text"], encoding="utf-8")
        print(f"正文 {len(data['text'])} 字符 → {args.out}", file=sys.stderr)
    else:
        print(data["text"])

    meta = {k: v for k, v in data.items() if k != "text"}
    if args.json:
        Path(args.json).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(meta, ensure_ascii=False), file=sys.stderr)
    return 0 if data.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main())
