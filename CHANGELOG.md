# 变更记录

## 2026-11-28（v3.4）

- 任务失败推飞书群：`hub/notify.py` 调 `lark-cli im +messages-send`，bot 优先、user 兜底；连续失败第一次必发，之后每 `notify_repeat` 次合并；网页加开关与「测试」按钮，接口 `/api/hub/notify/test`。实测 bot 发送成功。
- 通知文案压成单行（`｜` 分隔）：`lark-cli.cmd` 经 `cmd /c` 传参时换行会截断命令，这是实测踩到的坑。
- 新增根 `README.md`；GitHub 入库前脱敏 chat_id / app_id / open_id，并把 `.workbuddy/`、评审文档、源码 zip 及其解包目录移出版本库。

## 2026-11-28（v3.3）

- 登录态备份：`browser_profile_chrome` 每天打包成 `backups/profiles/profile-YYYY-MM-DD.zip`，排除 Cache 等缓存目录，保留 3 份，zip 校验失败算备份失败。实测 223KB，含 Cookies / Local Storage / Login Data。
- 新增 `studio/restore.py`：`--list` / `--verify` / `--from --apply`；恢复前校验完整性、检查 8899 是否在跑、自动做 `pre-restore-*` 快照并清理 `-wal/-shm`。
- 新增 `start-hidden.vbs` + `install-autostart.bat` / `uninstall-autostart.bat`（未自动执行），解决重启后 48h 调度不跑的问题。
- 新增 `/api/hub/system`，首页「存储」可点开查看数据/媒体/原始网页/备份/登录态/日志分布与磁盘剩余。
- 冒烟测试增至 20 项（备份完整性、系统信息结构）。

## 2026-11-28（v3.2）

- 修复“找不到 lark-cli”：Windows 上 CLI 是 `.CMD` 包装脚本，Python 直接 Popen 会 WinError 2，现改为 `shutil.which` + `cmd /c`，并支持 `LZ_LARK_CLI` 覆盖路径。
- 修复群消息解析：lark-cli 返回 `data.messages` 而不是 `data.items`，之前会静默当成 0 条。
- 修复消息时间：`create_time` 是 `2026-11-28 17:22` 字符串，之前只认毫秒时间戳，导致水位线永远为空。
- 完成飞书授权（用户 Terry，token valid，含 `im:message` / `im:message.group_msg:get_as_user`），读群与扫群实测通过。

## 2026-11-28（v3.1）

- 对标扫描平台可勾选（知乎 / Facebook / B站），定时与手动共用同一选择；B站标为实验项。
- 连续失败计数（`fail_streak`），网页状态直接标红并显示次数。
- 新增 `/api/hub/logs`（白名单 + 尾部 256KB）：每个任务后面「日志」按钮可看最近 200 行。
- 备份增加 `PRAGMA integrity_check`，校验不过返回非 0，调度器会显示失败。
- 新增 `tests/test_smoke.py` 与 `run-tests.bat`：覆盖时间换算、话题词边界、任务锁与失败计数、渲染、HTTP 健康检查与日志白名单。

## 2026-11-28（v3）

针对代码评审的 P0/P1/P2 全部落地。

### 正确性

- 全系统改用 `ZoneInfo("Asia/Shanghai")`；新增 `db.norm_time()` 统一时间归一化。
- Facebook `<time datetime>` 的 UTC 偏移不再被丢弃，入库前换算成北京时间；知乎相对时间也改用北京时间。
- 首页 48h 统计去掉 SQLite `localtime`，与扫描窗口共用 `db.cutoff_iso(48)`。
- 报告详情没有 `post_ids` 时，按报告自己的 `range_start ~ range_end` 取内容，不再写死 48h。
- 转写状态统一为 `done / running / 失败原因`，前端按新状态显示，旧的“已完成”也能识别。

### 自动化与防重入

- 新增 `hub/settings.py`、`hub/runlock.py`、`hub/runners.py`、`hub/scheduler.py`：内置调度器按设置跑对标扫描（默认 48h）、飞书读取（默认 2h）、每日备份。
- 任务用文件锁互斥，重复点击/定时撞车只跑一个；结束后锁保留结果，可直接再触发；卡死 4 小时后自动接管。
- `/hub` 新增自动化条：24/48/72h、1/2/6/12/24h、立即扫描/读取/备份、运行状态与上次结果。

### 安全

- 访问码改为 `POST /login` 换签名会话 Cookie，URL 不再带 key；Cookie 支持 Secure；登录失败 10 分钟内 5 次锁定。
- 增加 `nosniff / X-Frame-Options / Referrer-Policy` 响应头；请求体上限 8MB。
- `start-tunnel.bat` 不再在 URL 里打印访问码；检测到已有服务时拒绝启动，避免无鉴权暴露。

### 维护性

- 飞书解析逻辑收口到 `collect/feishu_api.py`；`scan_feishu.py` 降级为废弃的旧投稿箱脚本。
- `/` 跳转 `/hub`，旧审阅台移到 `/desk`；README 重写。
- 服务日志写 `studio/data/logs/studio.log`（轮转）；51 处吞异常改为关键路径记录。
- 去掉硬编码：局域网 IP 动态获取、whisper 解释器读 `LZ_WHISPER_PY`、字体缺失回退、导入目录可传参。
- 启动脚本检查端口占用、等服务健康后再开浏览器。

### 性能与体验

- 静态文件与 `/media` 按 256KB 分块发送并支持 Range（视频可拖动，大图不全量进内存）。
- 图文渲染渐变改为 1px 条带拉伸（1080×1440 从百万级 Python 循环降到千级），渲染同时生成 480px 缩略图，列表不再加载整张 PNG。
- 报告话题命中加数字边界与单位排除（`500元` 不算 500 签证），去掉“申请/费用”这类过宽词。
- 数据库启动不再全表回填字数，只做一次。
- 新增 `backup.py`：SQLite 在线备份 + 每日自动 + 保留份数。
- 新增 `.gitignore`、`requirements.txt`、git 仓库初始化。