# -*- coding: utf-8 -*-
"""平台适配器注册表。新增平台在这里挂一行。"""

from . import bilibili, zhihu, facebook  # noqa: F401

ADAPTERS = {
    "bilibili": bilibili,
    "zhihu": zhihu,
    "facebook": facebook,
}

PLATFORM_NAMES = {
    "bilibili": "B站",
    "xiaohongshu": "小红书",
    "douyin": "抖音",
    "wechat": "公众号",
    "zhihu": "知乎",
    "facebook": "Facebook",
}