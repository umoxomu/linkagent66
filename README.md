# 领卓内容中心（LinkAgent）

面向留学移民内容团队的自媒体内容生产与审阅系统：把「对标账号情报」和「同事投稿」汇到一个本地网页里，产出小红书图文。

## 能力

- **对标账号库**：账号元数据、48 小时内新内容、每日话题报告（知乎 / Facebook / B站，可勾选）
- **飞书投稿**：群里丢链接 → 自动抓正文 → 改写成 1080×1440 图文（封面 + 3–8 内页）
- **审阅台**：批注、版本冲突提示、状态流转、图文包下载
- **自动化**：对标扫描默认 48h、飞书读取默认 2h、每日备份；任务失败推飞书群；网页直接看任务日志
- **运维**：访问码登录（会话 Token）、媒体 Range 传输、SQLite 在线备份与恢复、采集登录态备份

## 快速开始（Windows）

需要 Python 3.11+；采集与渲染另需 `playwright` 与 `Pillow`（见 `requirements.txt`）。

```powershell
pip install -r requirements.txt
python -m playwright install chromium
.\start-studio.bat
```

打开 `http://127.0.0.1:8899/hub`。

- 停止服务：`stop-studio.bat`
- 公网访问：`start-tunnel.bat`（必须带访问码启动）
- 开机自启：`install-autostart.bat`（可选，未默认执行）

## 目录

```
studio/      服务端、内容中心、采集、渲染、备份与恢复
skill/       人设、质检、平台采集参考
tests/       冒烟测试（时间换算、话题词、任务锁、通知、备份）
```

- 服务端只用 Python 标准库；采集用 Playwright + 本机 Chrome。
- 运行数据（数据库、媒体、日志、采集登录态、备份）都在 `studio/data/`，**不进版本库**。
- 详细用法与排错见 `studio/README.md`，改动记录见 `CHANGELOG.md`。

## 测试

```powershell
.\run-tests.bat
```

覆盖时间归一化、话题词边界、任务锁与失败计数、通知文案、备份完整性、HTTP 健康检查与日志白名单，不触碰真实采集与业务数据。