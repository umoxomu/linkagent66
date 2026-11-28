#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
小红书图文渲染：把一份 JSON 选题稿渲染成 1080×1440 封面 + 内页 PNG。

用法：
    python studio/rewrite/xhs_render.py --spec spec.json --outdir data/media/rewrite/link3
    python studio/rewrite/xhs_render.py --spec spec.json --outdir ... --brand 领卓留学移民

spec 结构（缺省字段可省）：
{
  "brand": "领卓留学移民",
  "cover": {"kicker": "澳洲签证 · 政策解读",
            "title": "11月28日起\n学签申请费再涨价",
            "subtitle": "境内续签 / 485 / 配偶签全线上调",
            "footnote": "一张图算清你要多掏多少钱"},
  "pages": [
    {"heading": "涨了多少", "bullets": ["500 学签：…", "485：…"], "tip": "…"},
    {"heading": "谁受影响", "body": "整段说明文字…"},
    {"heading": "怎么办", "steps": ["第一步…", "第二步…"]}
  ]
}
"""
import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1440

FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"
FONT_REG = "C:/Windows/Fonts/msyh.ttc"

INK = (16, 32, 58)
MUTED = (91, 107, 132)
ACCENT = (30, 78, 216)
ACCENT_SOFT = (239, 244, 255)
CARD_BG = (255, 255, 255)
PAGE_BG_TOP = (9, 24, 46)
PAGE_BG_BOT = (20, 58, 105)
GOLD = (245, 185, 66)


def _font(path, size):
    # 字体缺失时退到常规体，避免整条渲染链直接崩
    if not Path(path).exists() and Path(FONT_REG).exists():
        path = FONT_REG
    return ImageFont.truetype(path, size)


def _gradient():
    # 先画 1px 宽的竖向渐变条再拉伸，比逐像素写 1080×1440 快一个量级
    strip = Image.new("RGB", (1, H))
    px = strip.load()
    for y in range(H):
        t = y / (H - 1)
        px[0, y] = tuple(int(a + (b - a) * t) for a, b in zip(PAGE_BG_TOP, PAGE_BG_BOT))
    return strip.resize((W, H), Image.BILINEAR)


def _decor(img):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse((W - 340, -220, W + 260, 380), fill=(255, 255, 255, 12))
    d.ellipse((-260, H - 320, 260, H + 200), fill=(255, 255, 255, 9))
    d.ellipse((W - 200, H - 420, W + 140, H - 80), fill=(245, 185, 66, 26))
    return Image.alpha_composite(img.convert("RGBA"), layer)


TOKEN_RE = re.compile(r"[A-Za-z0-9$€£¥.,:%/+·&'’\-]+|.", re.S)
NO_LINE_START = "，。、；：！？）】》”’,.;:!?)]}%…·"


def _wrap(draw, text, font, max_w):
    lines = []
    for para in (text or "").split("\n"):
        cur = ""
        for tok in TOKEN_RE.findall(para):
            if draw.textlength(cur + tok, font=font) <= max_w:
                cur += tok
                continue
            if cur.strip():
                lines.append(cur.rstrip())
                cur = ""
            while draw.textlength(tok, font=font) > max_w:
                piece = ""
                for ch in tok:
                    if draw.textlength(piece + ch, font=font) <= max_w:
                        piece += ch
                    else:
                        break
                piece = piece or tok[0]
                lines.append(piece)
                tok = tok[len(piece):]
            cur = tok
        lines.append(cur.rstrip())
    # 行首禁则：标点不能起行，把上一行末字带下来
    for i in range(1, len(lines)):
        while lines[i] and lines[i][0] in NO_LINE_START and len(lines[i - 1]) > 1:
            lines[i] = lines[i - 1][-1] + lines[i]
            lines[i - 1] = lines[i - 1][:-1]
    return lines or [""]


def _text_h(lines, size, gap=1.5):
    return int(len(lines) * size * gap)


def _brand_row(draw, y, brand, dark=False):
    x = 76
    sq = 56
    draw.rounded_rectangle((x, y, x + sq, y + sq), radius=16, fill=ACCENT)
    f = _font(FONT_BOLD, 30)
    tb = draw.textbbox((0, 0), "领", font=f)
    draw.text((x + sq / 2 - (tb[2] - tb[0]) / 2 - tb[0],
               y + sq / 2 - (tb[3] - tb[1]) / 2 - tb[1]), "领", font=f, fill="white")
    draw.text((x + sq + 18, y + 8), brand, font=_font(FONT_BOLD, 32),
              fill=(255, 255, 255) if not dark else INK)
    return y + sq


def _card(img):
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((48, 88, W - 48, H - 88), radius=40, fill=CARD_BG)
    return 88  # 卡片顶


def _page_chip(draw, idx, total):
    label = f"{idx:02d} / {total:02d}"
    f = _font(FONT_BOLD, 28)
    tw = draw.textlength(label, font=f)
    x1, y1 = W - 124 - tw - 36, 120
    draw.rounded_rectangle((x1, y1, W - 124, y1 + 58), radius=29, fill=ACCENT_SOFT)
    draw.text((x1 + 18, y1 + 9), label, font=f, fill=ACCENT)


def render_cover(spec, total_pages, brand):
    img = _decor(_gradient())
    top = _card(img)
    d = ImageDraw.Draw(img)
    cover = spec.get("cover") or {}
    brand = spec.get("brand") or brand

    y = top + 68
    y = _brand_row(d, y, brand)
    block_top = y + 64

    max_w = W - 124 - 76
    mid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    md = ImageDraw.Draw(mid)
    my = 0

    kicker = (cover.get("kicker") or "").strip()
    if kicker:
        f = _font(FONT_BOLD, 32)
        tw = md.textlength(kicker, font=f)
        md.rounded_rectangle((76, my, 76 + tw + 44, my + 64), radius=32, fill=ACCENT)
        md.text((98, my + 12), kicker, font=f, fill="white")
        my += 64 + 42

    title = cover.get("title") or spec.get("title") or "爆款图文"
    title_size, lines = 92, [title]
    for size in (92, 84, 76, 68):
        f = _font(FONT_BOLD, size)
        lines = _wrap(md, title, f, max_w)
        if _text_h(lines, size, 1.32) <= 460:
            title_size = size
            break
    else:
        title_size = 68
    f = _font(FONT_BOLD, title_size)
    for line in lines:
        md.text((76, my), line, font=f, fill=INK)
        my += int(title_size * 1.32)
    my += 18
    md.rounded_rectangle((76, my, 76 + 148, my + 14), radius=7, fill=GOLD)
    my += 46

    subtitle = (cover.get("subtitle") or "").strip()
    if subtitle:
        fs = 42
        f = _font(FONT_REG, fs)
        for line in _wrap(md, subtitle, f, max_w)[:4]:
            md.text((76, my), line, font=f, fill=MUTED)
            my += int(fs * 1.55)

    footnote = (cover.get("footnote") or "").strip()
    fn_h = 0
    if footnote:
        fn_h = 96
    fn_top = H - 88 - 76 - fn_h
    space = fn_top - 48 - block_top
    offset = int(max(0, space - my) * 0.38)
    img.alpha_composite(mid, (0, block_top + offset))
    d = ImageDraw.Draw(img)

    if footnote:
        f = _font(FONT_BOLD, 32)
        lines = _wrap(d, footnote, f, max_w - 80)[:2]
        bh = 40 + int(len(lines) * 32 * 1.5)
        yb = min(fn_top + (fn_h - bh) // 2, H - 88 - 90 - bh)
        yb = max(yb, block_top + offset + my + 40)
        d.rounded_rectangle((76, yb, W - 124, yb + bh), radius=26, fill=ACCENT_SOFT)
        ty = yb + 20
        for line in lines:
            d.text((108, ty), line, font=f, fill=ACCENT)
            ty += int(32 * 1.5)

    fy = H - 88 - 76
    d.text((76, fy), f"{brand} · 澳洲留学移民干货",
           font=_font(FONT_REG, 28), fill=MUTED)
    lab = "封面"
    tw = d.textlength(lab, font=_font(FONT_BOLD, 26))
    d.text((W - 124 - tw, fy), lab, font=_font(FONT_BOLD, 26), fill=MUTED)
    return img


def _bullet_block(d, y, items, numbered, card_w, x0, size=40, gap_after=24):
    f = _font(FONT_BOLD if numbered else FONT_REG, size)
    num_f = _font(FONT_BOLD, 30)
    inner_w = card_w - 64 - (86 if numbered else 0)
    for i, item in enumerate(items, 1):
        lines = _wrap(d, item, f, inner_w)
        text_h = int(len(lines) * size * 1.5)
        bh = max(text_h + 44, 104)
        d.rounded_rectangle((x0, y, x0 + card_w, y + bh), radius=26, fill=ACCENT_SOFT)
        ty = y + (bh - text_h) / 2
        tx = x0 + 32
        if numbered:
            cy = y + bh / 2
            d.ellipse((x0 + 30, cy - 29, x0 + 88, cy + 29), fill=ACCENT)
            lab = str(i)
            lb = d.textbbox((0, 0), lab, font=num_f)
            d.text((x0 + 59 - (lb[2] - lb[0]) / 2 - lb[0],
                    cy - (lb[3] - lb[1]) / 2 - lb[1]), lab, font=num_f, fill="white")
            tx = x0 + 110
        for line in lines:
            d.text((tx, ty), line, font=f, fill=INK)
            ty += int(size * 1.5)
        y += bh + gap_after
    return y - gap_after


def _content_layer(page, card_w, size):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    y = 0
    body = (page.get("body") or "").strip()
    bullets = page.get("bullets") or []
    steps = page.get("steps") or []
    tip = (page.get("tip") or "").strip()

    if body:
        bs = max(size - 2, 30)
        bf = _font(FONT_REG, bs)
        for line in _wrap(d, body, bf, card_w):
            d.text((76, y), line, font=bf, fill=INK)
            y += int(bs * 1.6)
        y += 28

    if bullets:
        y = _bullet_block(d, y, bullets, False, card_w, 76, size=size) + 28

    if steps:
        y = _bullet_block(d, y, steps, True, card_w, 76, size=size) + 28

    if tip:
        f = _font(FONT_BOLD, 32)
        lines = _wrap(d, tip, f, card_w - 60)[:3]
        bh = 44 + int(len(lines) * 32 * 1.5)
        d.rounded_rectangle((76, y, 76 + card_w, y + bh), radius=24,
                            fill=(255, 248, 232))
        d.rounded_rectangle((76, y, 88, y + bh), radius=6, fill=GOLD)
        ty = y + 22
        for line in lines:
            d.text((112, ty), line, font=f, fill=(122, 84, 18))
            ty += int(32 * 1.5)
        y += bh

    return layer, y


def render_page(page, idx, total, brand):
    img = _decor(_gradient())
    _card(img)
    d = ImageDraw.Draw(img)

    y = 88 + 64
    d.text((76, y + 8), brand, font=_font(FONT_BOLD, 30), fill=ACCENT)
    _page_chip(d, idx, total)
    y += 100

    heading = (page.get("heading") or "").strip()
    if heading:
        hs = 52
        for cand in (64, 58, 52):
            hf = _font(FONT_BOLD, cand)
            hlines = _wrap(d, heading, hf, W - 124 - 76 - 60)
            if len(hlines) <= 2:
                hs = cand
                break
        d.rounded_rectangle((76, y + 6, 92, y + 6 + hs * len(hlines) * 1.28 - 6),
                            radius=8, fill=GOLD)
        hy = y
        for line in hlines:
            d.text((112, hy), line, font=hf, fill=INK)
            hy += int(hs * 1.28)
        y = hy + 34

    card_w = W - 124 - 76
    area_bottom = H - 88 - 120
    area_h = area_bottom - y

    layer, used = _content_layer(page, card_w, 40)
    if used > area_h:
        for size in (36, 33, 30):
            layer, used = _content_layer(page, card_w, size)
            if used <= area_h:
                break
    offset = int(max(0, area_h - used) * 0.38)
    img.alpha_composite(layer, (0, y + offset))

    d = ImageDraw.Draw(img)
    fy = H - 88 - 72
    lab = f"{brand} · 第 {idx} / {total} 页"
    d.text((76, fy), lab, font=_font(FONT_REG, 27), fill=MUTED)
    return img


def render(spec, outdir):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    pages = spec.get("pages") or []
    total = len(pages)
    brand = spec.get("brand") or "领卓留学移民"

    outs = []
    cover_path = outdir / "01_cover.png"
    render_cover(spec, total, brand).save(cover_path, "PNG")
    outs.append({"path": str(cover_path), "kind": "cover", "index": 1})
    for i, page in enumerate(pages, 1):
        p = outdir / f"{i + 1:02d}.png"
        render_page(page, i, total, brand).save(p, "PNG")
        outs.append({"path": str(p), "kind": "page", "index": i + 1})

    # 列表/预览用的缩略图：480px JPEG，避免打开一篇图文就下几张 1080×1440 PNG
    for item in outs:
        src = Path(item["path"])
        thumb = src.with_name(src.stem + "_thumb.jpg")
        im = Image.open(src).convert("RGB")
        im.thumbnail((480, 640), Image.LANCZOS)
        im.save(thumb, "JPEG", quality=82, optimize=True)
        item["thumb"] = str(thumb)
    return outs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--brand", default="领卓留学移民")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    outs = render(spec, args.outdir)
    print(json.dumps(outs, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
