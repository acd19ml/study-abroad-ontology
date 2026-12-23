"""人记录日期时的“今天”。B 类。

按使用者所在地的时区（APP_TIMEZONE，默认北京时间），不按服务器或 UTC：否则当地凌晨记的会早一天。
与某个地方有关的截止日期另按那里的日期算，不用这个。
"""
from __future__ import annotations

import os
from datetime import date, datetime
from zoneinfo import ZoneInfo


def local(at: datetime) -> datetime:
    return at.astimezone(ZoneInfo(os.environ.get("APP_TIMEZONE", "Asia/Shanghai")))


def local_day(now: datetime) -> date:
    return local(now).date()
