#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
投稿选题判定与派发 —— 自动出稿的第一道关。

做的事：
  1. 取出投稿箱里「已抓取但还没转素材」的条目
  2. 按人设的黑白名单判定收不收（不看点赞，因为飞书投稿没有这个信号）
  3. 命中的定栏目、给改写提示，输出待写清单
  4. 不命中的标「已排除」并写清原因，不静默丢弃

用法：
    python studio/draft_prep.py                列出待写清单（JSON）
    python studio/draft_prep.py --mark         同时把不收的标为「已排除」
    python studio/draft_prep.py --id 3         只处理某一条
    python studio/draft_prep.py --text         人读格式
"""

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "studio.db"

# ---------------------------------------------------------------- 选题词表
# 中英双语：投稿里有公众号中文稿，也有 ABC/SBS/Guardian 英文稿
WHITE = {
    "学签": r"500\s*(学签|签证|subclass)|subclass\s*500|student\s*visa|学生签|学签|500签证",
    "监护人签": r"590|guardian\s*visa|监护人",
    "485": r"485|temporary\s*graduate|毕业生工签|毕业生签证",
    "189": r"189|skilled\s*independent|独立技术移民",
    "190": r"190|skilled\s*nominated|州担保(技术)?移民",
    "491": r"491|skilled\s*work\s*regional|偏远地区(技术)?移民",
    "494": r"494|employer\s*sponsored\s*regional",
    "482": r"482|TSS|temporary\s*skill\s*shortage|临时技术短缺",
    "SID": r"SID|skills\s*in\s*demand|紧缺技能",
    "雇主担保": r"employer\s*sponsor|雇主担保|担保资质|SBS|standard\s*business\s*sponsor",
    "州担保": r"state\s*nomination|state\s*nominated|州提名|州担保|nomination",
    "职业评估": r"skills?\s*assessment|职业评估|VETASSESS|AITSL|ACS|EA\b|TRA\b|ANMAC",
    "EOI": r"\bEOI\b|expression\s*of\s*interest|意向书",
    "获邀": r"invitation\s*round|邀请轮|获邀|invited\s*to\s*apply|invitation\s*cut",
    "分数": r"points?\s*test|分数|打分|65\s*分|70\s*分|85\s*分",
    "PR": r"\bPR\b|permanent\s*residen|永居|绿卡",
    "入籍": r"citizenship|入籍|公民",
    "CoE": r"\bCoE\b|confirmation\s*of\s*enrol",
    "OSHC": r"OSHC|海外学生保险|学生保险",
    "GS": r"genuine\s*student|\bGS\b|真实学生",
    "英语要求": r"IELTS|PTE|英语(要求|成绩)|English\s*(requirement|test|language)",
    "职业清单": r"occupation\s*list|CSOL|MLTSSL|\bSOL\b|职业清单|技能清单",
    "留学申请": r"admission|offer|申请(澳洲|留学)|留学申请|university|大学|院校",
    "语言班": r"ELICOS|语言(班|课程)|English\s*Language\s*Intensive",
    "澳洲求职": r"\bjob\b|employment|求职|就业|招聘|hiring|workforce|labour\s*(market|shortage)",
    "落地生活": r"rental|租房|TFN|tax\s*file|Medicare|bank\s*account|开户|医保|落地",
    "政策变动": r"policy|reform|change[sd]?\s*to|new\s*rule|crackdown|tighten|loosen|新政|改革|调整|收紧|放宽|变更",
    "签证费": r"visa\s*(fee|charge|cost)|签证费|涨价|申请费",
    "审理时间": r"processing\s*time|审理(时间|周期)|积压|backlog|queue",
}

BLACK = {
    "旅游打卡": r"旅游(攻略|打卡)|travel\s*(vlog|guide)|景点|自由行|holiday\s*photos",
    "代购": r"代购|daigou|买手|直邮|拼单",
    "房产炒作": r"房产(投资|炒作)|property\s*invest|炒房|楼花|house\s*price\s*surge",
    "招生广告": r"招生(广告|简章)|课程(招商|加盟)|限时(优惠|报名)|立即咨询(顾问)?|免费评估|扫码(咨询|报名)|加微信咨询",
    "政治敏感": r"选举|大选|党派|protest\s*against\s*(government|china)|涉港|涉台|涉疆",
    "纯娱乐": r"明星|八卦|综艺|网红(翻车|塌房)|cosplay",
}

# 栏目判定：命中词越多越优先，平手按顺序
CATEGORY_RULES = [
    ("州担保", r"state\s*nominat|州担保|州提名|190|491"),
    ("签证政策", r"policy|reform|new\s*rule|crackdown|新政|改革|收紧|放宽|签证费|审理时间|processing\s*time"),
    ("移民路径", r"189|190|491|494|482|485|PR\b|permanent\s*residen|永居|入籍|points|获邀|invitation"),
    ("职业评估", r"skills?\s*assessment|职业评估|VETASSESS|AITSL|occupation\s*list|CSOL|MLTSSL"),
    ("留学申请", r"student\s*visa|500|CoE|offer|admission|university|ELICOS|留学|院校|offer"),
    ("落地生活", r"rental|租房|TFN|Medicare|job|employment|求职|开户"),
    ("行业观察", r"enrolment|figures?|data|report|survey|industry|市场|数据|报告"),
]

FIELD_KEYS = ("raw_text",)


def connect(path=None):
    conn = sqlite3.connect(path or DB)
    conn.row_factory = sqlite3.Row
    return conn


def hit_patterns(text, table):
    low = text.lower()
    hits = []
    for name, pat in table.items():
        if re.search(pat, low, re.I):
            hits.append(name)
    return hits


def pick_category(text):
    low = text.lower()
    best, best_n = "", 0
    for name, pat in CATEGORY_RULES:
        n = len(re.findall(pat, low, re.I))
        if n > best_n:
            best, best_n = name, n
    return best or "行业观察"


def judge(row):
    """返回 (收不收, 栏目, 原因, 命中词)"""
    title = (row["title"] or "")
    body = (row["raw_text"] or "")
    # 标题权重高：同样的词出现在标题里更能代表主题
    blob = (title + "\n") * 3 + body[:3000]

    black = hit_patterns(blob, BLACK)
    # 招生广告类容易误伤（很多正规文章带「咨询」），只有标题命中才算
    title_black = hit_patterns(title, BLACK)
    if title_black:
        black = list(set(black) | set(title_black))

    if black:
        return False, "", f"命中黑名单：{'、'.join(black[:3])}", black

    white = hit_patterns(blob, WHITE)
    if not white:
        return False, "", "未命中选题范围（既不属签证/留学/移民，也不是行业观察）", []

    return True, pick_category(blob), "", white[:6]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mark", action="store_true", help="把不收的标为已排除")
    ap.add_argument("--id", type=int, help="只处理某一篇投稿")
    ap.add_argument("--text", action="store_true", help="人读格式输出")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--db", help="指定数据库（测试用）")
    args = ap.parse_args()

    conn = connect(args.db)
    sql = ("SELECT id,title,url,site,author,published,lang,raw_text,status,submitted_by "
           "FROM submission WHERE status='已抓取' AND item_id IS NULL")
    params = []
    if args.id:
        sql = ("SELECT id,title,url,site,author,published,lang,raw_text,status,submitted_by "
               "FROM submission WHERE id=?")
        params = [args.id]
    sql += " ORDER BY id LIMIT " + str(max(1, args.limit))

    rows = conn.execute(sql, params).fetchall()
    take, drop = [], []

    for r in rows:
        ok, cat, reason, hits = judge(r)
        # 黑名单/不相关先定性，别被长度检查盖掉真实原因；
        # 长度只用来拦「判定通过但正文没抓全」的
        if ok:
            text_len = len(r["raw_text"] or "")
            if text_len < 300:
                ok, cat, reason = False, "", f"正文太短（{text_len} 字符），可能是列表页或抓取不全"
        if ok:
            take.append({
                "id": r["id"], "title": r["title"], "url": r["url"],
                "site": r["site"], "author": r["author"], "published": r["published"],
                "lang": r["lang"] or "zh", "chars": text_len,
                "category": cat, "matched": hits,
                "submitted_by": r["submitted_by"],
            })
        else:
            drop.append({"id": r["id"], "title": r["title"], "url": r["url"],
                         "reason": reason})

    if args.mark:
        for d in drop:
            conn.execute("UPDATE submission SET status='已排除', error=? WHERE id=?",
                         (d["reason"], d["id"]))
        conn.commit()
    conn.close()

    if args.text:
        print(f"待写 {len(take)} 篇 / 排除 {len(drop)} 篇")
        for t in take:
            print(f"\n[{t['id']}] {t['title']}")
            print(f"     栏目={t['category']} 语言={t['lang']} {t['chars']}字符 来源={t['site']}")
            print(f"     命中={','.join(t['matched'])}")
            print(f"     {t['url']}")
        for d in drop:
            print(f"\n[x] [{d['id']}] {d['title'][:40]} → {d['reason']}")
    else:
        print(json.dumps({"take": take, "drop": drop}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
