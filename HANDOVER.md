# 交接说明（给下一个 Agent 看）

这个工作区是「领卓留学移民」自媒体内容生产系统。接手前先读完本文，5 分钟能跑起来。

最后更新：2026-11-28（内容中心 v3：内置调度 / 会话登录 / 自动备份）

> v3 的改动、用法与排错见 `CHANGELOG.md` 和 `studio/README.md`；本文其余部分描述的是 v2 的链路，仍然有效。

---

## 一、这套东西在干什么

两条流水线汇到一个网页内容中心：

```
对标账号（知乎/Facebook 为主）─┐
  每 24h 扫 48h 内新内容       ├→ 每日话题报告 ─┐
                              │               ├→ /hub 内容中心（局域网/隧道）
飞书投稿群链接 ─→ 抓正文 ────→ 小红书图文改写 ─┘   ├ 评论/评分/标签
  每 2h 收一次                                    └ 下载 md+图片 zip
```

- **对标账号库**：账号元数据 + 48 小时内新内容 + 每日话题报告（分区、平台、账号、切口）。
- **飞书链接库**：同事投的链接 → 浏览器渲染抓正文 → 改写成小红书图文（封面 + 3–8 内页，1080×1440）→ 审阅、评论、下载图文包。
- **反馈闭环**：网页评论每 24h 汇总到 `studio/data/learning/feedback.md`，agent 把可执行结论沉淀进 `style_notes.md`。

---

## 二、目录结构（v2 相关部分）

```
领卓长期agent/
├── start-studio.bat           ← 局域网启动（无访问码）
├── start-tunnel.bat           ← 公网访问启动（访问码 + Cloudflare 临时隧道）
├── skill/                     ← 人设/闸门/老采集引擎（roles.md 仍是文风唯一权威）
├── studio/
│   ├── app.py                 ← 服务端（标准库），默认 0.0.0.0:8899；LZ_HUB_KEY 开启访问码
│   ├── static/hub.{html,js,css} ← /hub 内容中心前端
│   ├── hub/                   ← 内容中心后端（api.py / db.py 两库）
│   ├── collect/
│   │   ├── bench_scan.py      ← 对标扫描（默认 zhihu+facebook，48h 硬窗口）
│   │   ├── platforms/         ← bilibili / zhihu / facebook 适配器
│   │   ├── browser.py         ← Playwright 常驻 Chrome profile、沙箱下载
│   │   ├── login.py           ← 一次性登录入口（Facebook/知乎/Instagram）
│   │   ├── feishu_links.py    ← 飞书群收链接 + fetch_web 抓正文
│   │   ├── make_report.py     ← 24h 话题报告生成
│   │   └── absorb_feedback.py ← 评论→学习摘要→标记已吸收
│   ├── rewrite/
│   │   ├── xhs_render.py      ← spec.json → 1080×1440 封面+内页 PNG（PIL 雅黑）
│   │   └── build_rewrite.py   ← 渲染并写入 rewrite 表（供 /hub 展示+打包）
│   ├── fetch_web.py           ← 通用网页正文抓取（Chrome 优先）
│   └── data/
│       ├── benchmark.db       ← 对标：account/post/scan_run/report/comment…
│       ├── feishu.db          ← 链接：link/rewrite/comment…
│       ├── studio.db          ← 旧审阅台数据（保留）
│       ├── browser_profile_chrome/ ← 采集专用 Chrome 配置（登录态在这）
│       ├── media/rewrite/     ← 小红书图文 PNG
│       ├── raw/               ← 采集时保存的整页 HTML（先渲染后解析）
│       └── learning/          ← feedback.md + style_notes.md（写作反馈沉淀）
├── work/                      ← 稿件中间产物 / 渲染 spec
└── tools/cloudflared.exe      ← 需自行下载（见第五节）
```

---

## 三、跑起来

```bash
cd "D:\workbuddy项目\领卓长期agent"
python studio/app.py --port 8899          # 局域网模式
set LZ_HUB_KEY=你的访问码 && python studio/app.py --port 8899   # 公网模式（需访问码）
```

- 内容中心：http://127.0.0.1:8899/hub ｜ 旧审阅台：http://127.0.0.1:8899/
- 同事（局域网）：http://<本机内网IP>:8899/hub

### 日常命令

```bash
# 对标扫描（48h 硬窗口；默认知乎+Facebook，B站显式指定才跑）
python studio/collect/bench_scan.py --hours 48
python studio/collect/bench_scan.py --platform bilibili --hours 48

# 生成当日 24h 话题报告
python studio/collect/make_report.py --hours 24

# 飞书群收链接 + 抓正文（需 lark-cli im 域授权）
python studio/collect/feishu_links.py --once
python studio/collect/feishu_links.py --fetch-id 12      # 单条重抓

# 小红书图文：写 spec → 渲染 → 入库
python studio/rewrite/build_rewrite.py --link-id 12 --spec work/specs/xxx.json

# 反馈吸收（网页评论 → learning/feedback.md）
python studio/collect/absorb_feedback.py

# 采集浏览器一次性登录（Facebook / 知乎 / Instagram）
python studio/collect/login.py
```

### 硬规则（不许破）

1. **48h 规则**：只入库、只下载 48 小时内发布且发布时间明确的内容；时间未知一律不下载。`bench_scan.py` 与 `_grab_media` 双重校验。
2. **B站默认跳过**（空间页风控返回空列表）；需要时显式 `--platform bilibili`，且用有头模式。
3. **浏览器只用 Chrome**（`channel="chrome"`，msedge 仅兜底）；登录态在 `studio/data/browser_profile_chrome`。**不要碰用户日常 Chrome 配置目录。**
4. **先渲染再读取**：所有采集先把整页 HTML 落盘 `studio/data/raw/`，再解析。

---

## 四、飞书坐标

| 目标 | 值 |
|---|---|
| 素材库工作簿 | `JqjUsd6sZhWoyxt0K47cdHmhnfd` |
| 素材总表 | sheet_id `61dca6` |
| 对标博主 | `2YEQCv` |
| 知识库「改写稿」父节点 | `NU5XwZHnuiN85okYc5fcOxWgn5e` |
| 投稿群 | `oc_你的投稿群ID`（「📥 素材投稿」） |

飞书 CLI 用法参考 `skill/SKILL.md`；所有命令加 `--as user`。

---

## 五、外部依赖与手动步骤

| 依赖 | 状态 | 说明 |
|---|---|---|
| lark-cli im 域授权 | **待用户操作** | `lark-cli auth login --domain sheets,wiki,docs,drive,im` 并完成设备授权，否则 2h 采集任务会报权限错误 |
| 采集浏览器登录 | **待用户操作** | 跑 `python studio/collect/login.py`，在弹出 Chrome 里登录 Facebook / 知乎 / Instagram，回车保存 |
| cloudflared.exe | **待用户下载** | https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe → 放到 `tools\cloudflared.exe`，然后双击 `start-tunnel.bat` |
| faster-whisper + medium | 已就绪 | 模型缓存在 `~/.cache/huggingface/hub`（1.5G），`transcribe_fw.py` 直连可用 |
| Python | 3.13 实测可用 | Pillow 13 已装（渲图）；服务端零第三方依赖 |

## 六、定时任务（Qoder 本地自动化）

| 任务 | 时间 | Prompt 要点 |
|---|---|---|
| 飞书投稿链接采集 | 每 2 小时（18:00 起锚） | `feishu_links.py --once`，权限失败不重试，6 行简报 |
| 每日闭环 | 每天 09:00 Asia/Shanghai | 扫描 48h → 报告 24h → 吸收反馈 → 更新 style_notes，10 行简报 |

任务 ID 见 Qoder Automations 面板；都跑在本工作区，独立会话。

---

## 七、写作口径

**`skill/references/roles.md`** 是账号人设与红线的唯一权威；**`studio/data/learning/style_notes.md`** 是小红书图文的落地版（含封面/内页规范与反馈沉淀）。改文风两个一起改。

小红书图文 spec 结构（`xhs_render.py` 顶部注释有完整示例）：

```json
{"brand":"领卓留学移民","title":"笔记标题","tags":"#澳洲留学 #签证费",
 "body_md":"笔记正文…",
 "cover":{"kicker":"澳洲签证 · 费用变动","title":"封面大字（可换行）","subtitle":"一行副题","footnote":"底部提示"},
 "pages":[{"heading":"小标题","bullets":["要点1","要点2"],"tip":"提示"},
          {"heading":"…","body":"整段说明"},
          {"heading":"…","steps":["第一步","第二步"]}]}
```

---

## 八、当前状态（2026-11-28）

**已跑通**：/hub 双库浏览与评论评分、报告详情与下载、图文包 zip 下载、B站全链路（已按用户要求默认停）、对标报告生成、反馈吸收闭环、访问码鉴权、两个本地定时任务、小红书渲染器（封面+内页实测）。

**待用户操作**：lark-cli im 授权、采集浏览器登录、下载 cloudflared。

**已知遗留**：
- 旧 8898 调试实例可能还在（跑旧代码），直接关掉即可。
- 微信公众号/抖音/小红书尚未接浏览器采集适配器。
- 报告详情页的 `post_count` 已修；历史报告重建即可显示正确条数。

---

## 九、给接手 Agent 的硬提醒

1. **字数统计口径**：和 `qa_check.py` 一致，只数汉字。别用 `len(str)`。
2. **英文源不许直译**：`is considering`→「正在考虑」，`could/may`→「可能」，`is projected to`→「预计」。这是造谣与不失真的分界线。
3. **禁承诺**：包过、保签、百分百获邀、内部渠道、加急必下；禁引流词（扫码领取/进群/资料包）。
4. **政策数字必须追到官方来源**，查不到写「以官网为准」，不许估。
5. **用户会逐句校验**稿件与源文件的一致性；不要留 TODO、占位符、断链。
6. **不要强杀进程**（taskkill 被安全策略拦）。要换代码跑新端口，或请用户手动关窗口。
7. **访问码只在公网模式启用**（LZ_HUB_KEY）；局域网模式不设卡，别把访问码写进代码。