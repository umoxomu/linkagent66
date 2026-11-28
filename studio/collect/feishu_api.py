# -*- coding: utf-8 -*-
"""飞书群消息读取的公共实现：lark-cli 调用、链接提取、时间解析。

内容中心（feishu_links.py）和旧的投稿箱脚本（studio/scan_feishu.py）都用它，
避免同一套解析逻辑维护两份。
"""
import json
import os
import re
import shutil
import subprocess
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

STUDIO_DIR = Path(__file__).resolve().parent.parent
CONF_FILE = STUDIO_DIR / "data" / "feishu.json"
TZ = None  # 延迟到 db 里取，避免循环导入

BLOCK_HOSTS = (
    "feishu.cn", "larksuite.com", "feishu.net", "feishu-boe.cn",
    "internal-api-drive-stream", "vconsole", "applink.feishu",
)
BLOCK_EXT = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp",
    ".mp4", ".mov", ".mp3", ".m4a", ".wav", ".pdf", ".zip", ".apk",
)
URL_RE = re.compile(r'https?://[^\s"\'<>,;）)】\]}]+', re.I)


def _tz():
    from hub import db
    return db.TZ


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def save_json(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def cli_command(args):
    """Windows 上 lark-cli 是 .CMD 包装脚本，直接 Popen 会 WinError 2，必须经 cmd /c。"""
    cli = os.environ.get("LZ_LARK_CLI") or shutil.which("lark-cli") or "lark-cli"
    if cli.lower().endswith((".cmd", ".bat")):
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        return [comspec, "/c", cli] + [str(a) for a in args]
    return [cli] + [str(a) for a in args]


def run_cli(args, timeout=90):
    """调 lark-cli，返回 (json, error)。"""
    cmd = cli_command(args)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError:
        return None, "找不到 lark-cli，请确认已安装并在 PATH 里"
    except subprocess.TimeoutExpired:
        return None, "lark-cli 调用超时"
    out = (p.stdout or "").strip()
    if not out:
        return None, (p.stderr or "").strip()[:300] or f"退出码 {p.returncode}"
    try:
        return json.loads(out), None
    except json.JSONDecodeError:
        i = out.find("{")
        if i >= 0:
            try:
                return json.loads(out[i:]), None
            except Exception:  # noqa: BLE001
                pass
        return None, out[:300]


def clean_url(u):
    return u.replace("\\/", "/").rstrip(".,;:!?")


def is_article_url(u):
    low = u.lower()
    if any(h in low for h in BLOCK_HOSTS):
        return False
    path = urllib.parse.urlparse(low).path.lower()
    if any(path.endswith(e) for e in BLOCK_EXT):
        return False
    return len(u) >= 14


def extract_urls(message):
    found = []

    def walk(node):
        if isinstance(node, str):
            if node[:1] in ("{", "[") and len(node) > 2:
                try:
                    walk(json.loads(node))
                except Exception:  # noqa: BLE001
                    pass
            for m in URL_RE.finditer(node):
                found.append(clean_url(m.group(0)))
        elif isinstance(node, dict):
            href = node.get("href") or node.get("url") or node.get("link")
            if isinstance(href, str) and href.startswith("http"):
                found.append(clean_url(href))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(message)
    out, seen = [], set()
    for u in found:
        if u in seen or not is_article_url(u):
            continue
        seen.add(u)
        out.append(u)
    return out


def sender_name(m):
    s = m.get("sender") or {}
    if isinstance(s, str):
        return s[:24]
    for k in ("name", "sender_name", "display_name"):
        if s.get(k):
            return str(s[k])[:24]
    sid = s.get("id") or s.get("sender_id") or {}
    if isinstance(sid, dict) and sid.get("open_id"):
        return "ou_" + sid["open_id"][-6:]
    return "同事"


def msg_time(m):
    t = m.get("create_time") or m.get("createTime") or ""
    s = str(t).strip()
    if not s:
        return None
    try:
        if s.isdigit():
            return datetime.fromtimestamp(int(s) / 1000, _tz())
        # 实测 lark-cli 返回的是 "2026-11-28 17:22" 这种本地时间字符串
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(s, fmt).replace(tzinfo=_tz())
            except ValueError:
                continue
        iso = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return iso if iso.tzinfo else iso.replace(tzinfo=_tz())
    except Exception:  # noqa: BLE001
        return None


def fetch_messages(chat_id, start_iso, page_all=True):
    args = ["im", "+chat-messages-list", "--chat-id", chat_id,
            "--order", "asc", "--format", "json", "--as", "user",
            "--no-reactions"]
    if start_iso:
        args += ["--start", start_iso]
    if page_all:
        args += ["--page-all", "--page-limit", "20", "--page-size", "50"]
    data, err = run_cli(args)
    if err:
        return None, err
    if not isinstance(data, dict):
        return [], None
    node = data
    for _ in range(4):
        if isinstance(node, list):
            return node, None
        if isinstance(node, dict):
            # lark-cli 的群消息接口把数组放在 data.messages，部分接口用 items
            for key in ("items", "messages"):
                if isinstance(node.get(key), list):
                    return node[key], None
            if "data" in node:
                node = node["data"]
                continue
        break
    return [], None


def watermark(newest):
    """水位线往前留 60 秒，避免消息写入延迟漏读。"""
    if not newest:
        return ""
    return (newest - timedelta(seconds=60)).isoformat(timespec="seconds")