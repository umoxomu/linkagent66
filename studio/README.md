# 领卓内容中心

自媒体内容生产与审阅工作台：对标账号情报 + 飞书投稿 → 小红书图文，全在一个网页里。

## 启动

- 局域网：双击 `start-studio.bat`（会自动检查端口、等健康检查通过再开浏览器）
- 公网：双击 `start-tunnel.bat`（必须由它带访问码启动；检测到旧服务会拒绝，避免裸奔）
- 停止：双击 `stop-studio.bat`（只停 8899 上的服务，不影响其它程序）

命令行也可以：

```bash
python studio/app.py --port 8899
```

- 内容中心：http://127.0.0.1:8899/hub
- 旧审阅台：http://127.0.0.1:8899/desk（根路径 `/` 现在跳转到 `/hub`）

## 自动化（页面上的卡片）

`/hub` 顶部有一条自动化栏，改完立即生效，不用重启：

| 任务 | 间隔选项 | 说明 |
|---|---|---|
| 对标扫描 | 24 / 48 / 72 小时 | 默认 48 小时；扫完自动生成同窗口话题报告 |
| 飞书读取 | 1 / 2 / 6 / 12 / 24 小时 | 默认 2 小时；「立即读取」随点随跑 |
| 数据备份 | 每天 `backup_hour`（默认 03:00） | 保留最近 14 份 |

- 「立即扫描 / 立即读取 / 立即备份」与定时任务共用一把进程锁：重复点击、定时撞车都只会跑一个，第二个请求直接返回“已在运行”。
- 机器休眠错过的时间点，服务启动后会补跑一次（按上次运行时间判断，不会一启动就无脑重扫）。
- 状态区显示当前步骤、上次完成时间和失败原因；连续失败会直接标红（连续 2 次以上会显示次数）。
- 「对标扫描」前面的勾选决定跑哪些平台：知乎、Facebook、B站（B站风控较严，标为实验项）。定时任务和「立即扫描」都按这个选择执行，一个都不选会提示至少选一个。
- 每个任务后面的「日志」按钮可以直接看最近 200 行，不用去文件夹里找。

## 时间口径

- 全系统统一 **北京时间**（`Asia/Shanghai`），不依赖电脑本地时区。
- 对标内容只收 **48 小时内** 发布且发布时间明确的内容；Facebook 的 UTC 时间会自动换算，不会把 56 小时前的内容放进来。

## 飞书授权（PowerShell）

服务端靠 `lark-cli` 读群消息，授权是机器级的，一次登录长期有效；token 过期或换账号时按下面来。

```powershell
# 0. 确认 CLI 存在（Windows 上实际是 lark-cli.cmd）
Get-Command lark-cli | Select-Object Source
lark-cli --version

# 1. 看当前登录态：身份 / token / 已授 scope
lark-cli auth status --json --verify

# 2. 发起增量授权（只补 IM，不会清掉已有权限）
#    会返回 verification_url 和 device_code
lark-cli auth login --domain im --no-wait --json

# 3. 浏览器授权完成后，用上一步的 device_code 收尾
lark-cli auth login --device-code "<device_code>"

# 4. 校验关键权限
lark-cli auth check --scope "im:message im:message.group_msg:get_as_user" --json

# 5. 验证能读群（群 ID 见 studio/data/feishu.json）
lark-cli im +chat-messages-list --chat-id "oc_xxx" --order desc --page-size 5 --format json --as user

# 6. 换账号：先退出本机登录态
lark-cli auth logout --json
```

- 新机器第一次用，先跑 `lark-cli config init --new`，按提示在浏览器完成应用配置。
- PowerShell 直接执行 `.cmd` 没问题；Python 里必须经 `cmd /c` 调用（已在 `collect/feishu_api.py` 处理）。
- 授权后重启服务：`.\stop-studio.bat` → `.\start-studio.bat`，网页点「立即读取」。

## 失败通知

对标扫描 / 飞书读取 / 备份失败时，会自动把原因发到飞书群（默认发到 `studio/data/feishu.json` 里的群）。

- 应用身份（bot）优先发，失败再退回用户身份；bot 只要在群里、应用有 `im:message` 即可，不需要给每个人授权发送权限。
- 连续失败第一次必发，之后每 `notify_repeat`（默认 3）次合并一条，避免每 2 小时刷屏。
- 开关与「测试」按钮在网页自动化栏；设置项：`notify_feishu`、`notify_repeat`、`notify_chat`。
- 通知是单行文本（`｜` 分隔）：Windows 下 `lark-cli.cmd` 经 `cmd /c` 传参不接受换行。

## 访问码与公网

设置环境变量 `LZ_HUB_KEY` 后，所有页面和接口都要先登录：

- 登录页用 `POST /login`，访问码不会出现在 URL、浏览器历史或隧道日志里；
- 登录成功发一个 7 天有效的签名会话 Cookie（HttpOnly + SameSite=Lax；HTTPS 下自动加 Secure）；
- 同一 IP 10 分钟内错 5 次，锁定 10 分钟；
- 公网模式请用 `start-tunnel.bat`；固定域名在 Cloudflare 建命名隧道，把 Token 放进 `LZ_TUNNEL_TOKEN`。

## 备份与恢复

- 每天自动一次，SQLite 用在线备份 API 取一致快照（不是直接复制正在写的库）；
- 登录态（采集用 Chrome 的 Cookie / Local Storage / Login Data）每天打一份 zip 到 `studio/data/backups/profiles/`，保留 3 份，已排除 Cache 等缓存目录；zip 打不开或校验失败会算作备份失败；
- 位置 `studio/data/backups/<日期_时间>/`，含三个库、`settings.json`、`feishu.json`、`learning/`；
- 手动备份：`python studio/backup.py`；列表：`python studio/backup.py --list`；
- 恢复：
  ```powershell
  python studio/restore.py --list                     # 看有哪些备份
  python studio/restore.py --verify 2026-11-28_183914 # 只校验，不写
  .\stop-studio.bat                                   # 先停服务
  python studio/restore.py --from 2026-11-28_183914 --apply
  ```
  恢复前会把当前库自动备份到 `backups/pre-restore-<时间>/`，并清掉旧库的 `-wal/-shm`；服务仍在跑时会拒绝执行。

## 开机自启

服务是普通进程，机器重启后不会自己起来，48 小时调度也会跟着停。

- 安装：双击 `install-autostart.bat`，创建「登录后自动隐藏启动 8899」的计划任务（当前用户，无需管理员）；
- 取消：双击 `uninstall-autostart.bat`；
- 实际启动命令在 `start-hidden.vbs`，想改端口改这里；
- 脚本已经备好但**没有替你执行**，需要时点一次即可。

## 日志与排错

- `studio/data/logs/studio.log`：服务请求与异常（轮转，5×2MB）
- `studio/data/logs/bench_scan.log`：对标扫描 + 报告生成
- `studio/data/logs/feishu_links.log`：飞书读取与单条抓取
- `studio/data/logs/backup.log`：备份
- `studio/data/locks/*.lock`：任务锁与上次结果；卡死超过 4 小时会自动接管

飞书读取返回 3（退出码）时，通常是 `lark-cli` 没登录或缺少 `im:message` 读权限，按提示重新授权即可。

## 测试

双击 `run-tests.bat`，或命令行 `python -m unittest discover -s tests -v`。

覆盖时间换算（UTC→北京时间）、话题词边界、任务锁与连续失败计数、渲染尺寸、HTTP 健康检查与日志白名单，不碰真实采集，也不写业务数据。

## 目录

```
studio/
├── app.py                  # HTTP 服务 + 会话登录 + 静态/媒体（支持 Range）
├── backup.py               # 数据库与配置备份
├── fetch_web.py            # 通用网页正文抓取（Playwright）
├── scan_feishu.py          # 【已废弃】旧投稿箱链路，日常不用
├── hub/
│   ├── api.py              # 内容中心 API
│   ├── db.py               # 两库连接、北京时间、时间归一化
│   ├── settings.py         # 自动化设置（data/settings.json）
│   ├── runlock.py          # 进程锁与运行状态
│   ├── runners.py          # 后台任务入口（防重入）
│   └── scheduler.py        # 内置调度器
├── collect/
│   ├── bench_scan.py       # 对标扫描（48h 硬窗口）
│   ├── make_report.py      # 话题报告
│   ├── feishu_api.py       # 飞书消息/链接解析（公共）
│   ├── feishu_links.py     # 飞书链接 → 抓正文 → 进内容中心
│   └── platforms/          # bilibili / zhihu / facebook 适配器
├── rewrite/                # 1080×1440 图文渲染 + 缩略图
└── static/                 # hub.html/js/css、index.html/app.js（旧审阅台）
```

## 数据

- `studio/data/studio.db`：审阅台素材、批注、投稿箱
- `studio/data/benchmark.db`：对标账号、内容、报告、扫描记录
- `studio/data/feishu.db`：飞书链接、改写稿、评论
- `studio/data/settings.json`：自动化设置
- `studio/data/browser_profile_chrome/`：采集登录态（**不要提交、不要外发**）

## 目前能扫哪些平台

已接浏览器适配器：B站、知乎、Facebook。
抖音、小红书、公众号还没有适配器（`/hub` 统计里会显示“可扫 59 · 待接入 73”），别把“48h 新内容 0”误读成账号停更。