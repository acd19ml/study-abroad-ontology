"""大模型调用失败的种类（模块设计 llm.md 第 5 节）。B 类，纯函数：由谁重试、重试几次由调用方决定。"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

QUOTA, LIMITED, SERVER, UNREACHABLE = "额度用完", "限流", "服务端错误", "连不上"
TIMEOUT, CUT, INVALID, KEY = "超时", "输出中断", "返回无效", "密钥失效"
TOO_LONG, REFUSED, REQUEST, OTHER = "上下文超长", "内容不予回答", "请求错误", "其他错误"
RETRIABLE = {LIMITED, SERVER, UNREACHABLE, TIMEOUT, CUT, INVALID}
NOTIFY = {QUOTA, KEY, TOO_LONG}  # 需要负责人处理

_QUOTA = re.compile(r"insufficient[\s_-]*(balance|quota)|exceeded your current quota|余额不足|额度(已)?用完|欠费", re.I)
_TOO_LONG = re.compile(r"context[\s_-]*(window|length)|maximum context|上下文(长度)?(超|过长)", re.I)
_REFUSED = re.compile(r"content[\s_-]*(filter|exists risk|policy)|敏感内容|违规", re.I)


@dataclass(frozen=True)
class Fault:
    kind: str
    status: int | None = None
    wait: float | None = None  # 服务方要求等待的秒数

    @property
    def retriable(self) -> bool:
        return self.kind in RETRIABLE

    def __str__(self) -> str:
        return self.kind + (f"（HTTP {self.status}）" if self.status else "")


class Failed(Exception):
    """一次发送失败。说明只有种类和状态码：服务方返回的内容可能复述请求内容。"""

    def __init__(self, fault: Fault):
        super().__init__(str(fault))
        self.fault = fault


def waiting(headers, now: datetime | None = None) -> float | None:
    """服务方给出的等待时间：秒数，或到某个时刻。"""
    if ms := headers.get("retry-after-ms", ""):
        try:
            return float(ms) / 1000
        except ValueError:
            pass
    v = headers.get("retry-after", "")
    try:
        return max(float(v), 0.0)
    except ValueError:
        pass
    try:
        return max((parsedate_to_datetime(v) - (now or datetime.now(timezone.utc))).total_seconds(), 0.0)
    except (ValueError, TypeError):
        return None


def of_status(status: int, body: str, headers=None) -> Fault:
    """按状态码和内容判断；从上到下，先符合的为准。"""
    if status == 402 or _QUOTA.search(body):
        return Fault(QUOTA, status)
    if status == 429:
        return Fault(LIMITED, status, waiting(headers or {}))
    if status >= 500:
        return Fault(SERVER, status, waiting(headers or {}))
    if status in (401, 403):
        return Fault(KEY, status)
    if _TOO_LONG.search(body):
        return Fault(TOO_LONG, status)
    return Fault(REFUSED if _REFUSED.search(body) else REQUEST, status)


# 正常返回时的结束原因；没有列出的（stop、tool_calls）是正常结束
FINISH = {"length": Fault(REQUEST), "content_filter": Fault(REFUSED), "insufficient_system_resource": Fault(SERVER)}


def classify(ex: BaseException, started: bool = False) -> Fault:
    """异常 -> 失败的种类。started：已经开始输出。"""
    import httpx
    import openai
    from langchain_core.exceptions import IncompleteStreamError
    if isinstance(ex, Failed):
        return ex.fault
    if isinstance(ex, IncompleteStreamError):
        return Fault(CUT)
    if isinstance(ex, openai.APIStatusError):
        return of_status(ex.status_code, f"{ex.message} {ex.body}", ex.response.headers)
    chain, e = [], ex
    while e is not None and e not in chain:
        chain.append(e)
        e = e.__cause__ or e.__context__
    if any(isinstance(x, httpx.ConnectTimeout | httpx.ConnectError) for x in chain):
        return Fault(UNREACHABLE)
    if any(isinstance(x, httpx.TimeoutException | openai.APITimeoutError) for x in chain):
        return Fault(CUT if started else TIMEOUT)
    if any(isinstance(x, httpx.TransportError | openai.APIConnectionError) for x in chain):
        return Fault(CUT if started else UNREACHABLE)
    if isinstance(ex, openai.APIError):  # 已返回 200，在输出中途报告的错误
        fault = of_status(500, f"{ex.message} {ex.body}")
        return replace(fault, status=None) if not _TOO_LONG.search(ex.message) else Fault(TOO_LONG)
    return Fault(INVALID) if isinstance(ex, ValueError) and started else Fault(OTHER)
