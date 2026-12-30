"""内容保存多久（数据保护设计第 5 节）：运行记录、任务、草稿和没有用到的文件用同一个期限。"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

DAYS = 180


def days() -> int:
    return int(os.environ.get("RUN_KEEP_DAYS", DAYS))


def before(now: datetime) -> datetime:
    """在它之前的已满期。"""
    return now - timedelta(days=days())
