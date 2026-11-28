# 实例配置（领卓留学移民 · 2026-11-28 定稿）

> 这一份是「真实值」台账，SKILL.md / sop.md / roles.md 里的 ⚙️ 以本文件为准。
> 换机器或换账号时，照这张表逐项替换即可。

## 一、账号与人设

| 项 | 真实值 |
|---|---|
| 账号归属（表里固定写） | `领卓留学移民` |
| 赛道 | 澳洲留学 + 移民 + 签证政策 + 落地生活（全收） |
| 语气 | 温暖朋友式（先接情绪 → 给判断 → 给动作） |
| 时长档 | 30–40 秒：视频口播 100–200 字；图文口播 230–300 字；文章类长文 ≥2200 字 + 口播 220–280 字 |
| 栏目 | 签证政策 / 留学申请 / 移民路径 / 职业评估 / 州担保 / 落地生活 / 行业观察 |

## 二、飞书坐标

| 目标 | 值 |
|---|---|
| spreadsheet_token | `JqjUsd6sZhWoyxt0K47cdHmhnfd` |
| 表格 URL | https://zi74hoqv3yf.feishu.cn/sheets/JqjUsd6sZhWoyxt0K47cdHmhnfd |
| 素材总表 sheet_id | `61dca6`（A-N：序号/账号归属/平台/类型/内容栏目/标题/链接/口播逐字稿(H=文档列)/口播改写/是否符合改写/迫切程度/完成情况(L)/发布情况/备注） |
| 对标博主 sheet_id | `2YEQCv`（序号/账号归属/平台/ID/主页链接/对标标签/备注） |
| 对标博主视频扒取 sheet_id | `EA5SBr`（日期/账号归属/平台/博主ID/链接/标题/逐字稿/改写稿/完成情况） |
| 政策资讯热点 sheet_id | `7he9yj`（日期/链接/内容/选题方向/是否改写(E)/文字稿/口播稿/完成情况） |
| 行业资讯热点 sheet_id | `2WNxd6`（同上） |
| wiki space_id | `7713118105253202875` |
| 知识库父节点 node_token | `NU5XwZHnuiN85okYc5fcOxWgn5e`（子文档父节点，obj_token `SKXBdp2troQXZUxwh2ZcaIFxnDd`） |
| 飞书域名 | `zi74hoqv3yf.feishu.cn` |

已建下拉（2–1000 行）：完成情况（四色，多选）、内容栏目、类型、平台、是否符合改写、迫切程度、发布情况。

## 三、筛选与信源

| 项 | 值 |
|---|---|
| 时间窗 | 近 30 天 |
| 点赞阈值 | > 150（重点/一般/次要三档统一） |
| 白名单 | 见 `roles.md` 第六节（500/485/189/190/491/494/482/SID/州担保/职业评估/EOI/CoE/OSHC/GS/落地生活…） |
| 黑名单 | 纯旅游打卡、代购、房产炒作、招生广告、政治敏感、纯娱乐 |
| 官方信源 | immi.homeaffairs.gov.au、SkillSelect、Study Australia、各州移民官网、MARA |
| 媒体信源 | SBS Chinese、ABC News Australia、The Guardian Australia、The Australian |

## 四、本机运行环境（已实测）

| 组件 | 路径 / 版本 |
|---|---|
| Python | 3.13.15（`C:\Users\T\AppData\Local\Programs\Python\Python313\python.exe`）；仓库文档写 3.12，实测 3.13 可跑 |
| faster-whisper venv | `C:\Users\T\.workbuddy\binaries\python\envs\whisper\Scripts\python.exe`（1.2.1） |
| Whisper 模型 | medium 已下载，`HF_HUB_OFFLINE=1` 离线加载通过（large-v3 未下） |
| ffmpeg | 9.0.2（含 ffprobe） |
| Playwright | 系统 Python 已装，`channel="msedge"` 无头实测通过 |
| lark-cli | 1.0.98，app `cli_你的应用ID`，用户身份 Terry（`ou_你的用户openid`） |
| MediaCrawler | `D:\workbuddy项目\领卓长期agent\tools\MediaCrawler`（镜像 zip 安装，.venv 依赖已装） |
| yt-dlp | 已装 |
| 脚本目录 | `C:\Users\T\.workbuddy\skills\self-media-content-base\scripts` |

## 五、闸门

| 类型 | 命令 | 字数/结构 |
|---|---|---|
| 文章 | `python scripts/qa_check.py <md> --type article` | 原文文字稿 + 改写长文稿（≥2200 字）+ 口播稿 |
| 视频 | `--type koubo --sub video` | 说明文字 ≤120 字 + 口播 100–200 字 |
| 图文 | `--type koubo --sub img` | 说明文字 ≤200 字 + 口播 230–300 字 |

口播稿必须带 `[Hook｜x-y 秒]` 与 `[CTA｜]` 分段标记，否则阻塞。英文白名单已补澳洲签证专名。
