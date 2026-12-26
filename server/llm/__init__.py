"""大模型出口（模块设计 llm.md、ADR 0006）。B 类：所有大模型调用经这里——按任务类别选模型、去标识、超时与重试、用量与费用、告警。

接口为 OpenAI 兼容的 /chat/completions；地址、密钥、模型、单价来自配置（环境变量），不写在代码中。
用量另起连接写入 llm_call：调用花了钱就记下，不随调用方的事务回滚。
"""
from __future__ import annotations

import base64
import contextlib
import contextvars
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Callable

import httpx
import psycopg

from server.mask import Mask, Names, restore
from server.tasks import Explained

log = logging.getLogger("server.llm")
RETRIES = 2  # 超时或 5xx 重试 2 次（架构设计 9.4）
BACKOFF = 2.0  # 第 n 次重试前等 BACKOFF ** n 秒
CONCURRENT = 2
LIMIT_RETRIES, LIMIT_WAIT = 4, 20.0  # 频率超限（429）按分钟计：每次等 20 秒或接口给的时间，最多 4 次


_RUN: contextvars.ContextVar = contextvars.ContextVar("llm_run", default=None)


@contextlib.contextmanager
def run_scope(run_id):
    """在一次运行（业务活动、文件解析）中执行：其间没给运行 ID 的大模型调用都记到这个运行上（Q-246）。"""
    token = _RUN.set(run_id)
    try:
        yield
    finally:
        _RUN.reset(token)


def current_run():
    return _RUN.get()


class LlmError(Explained):
    """重试后仍失败，或请求本身有误：由调用方决定转兜底链下一步、任务记为失败等。"""


@dataclass(frozen=True)
class Config:
    base_url: str
    api_key: str
    models: dict  # 任务类别 -> 模型；"default" 为缺省
    price_in: float = 0.0  # 每百万输入 token 的费用（元）
    price_out: float = 0.0
    alert: float = 200.0  # 当月累计费用告警线（元）
    timeout: float = 60.0

    def model(self, task):
        return self.models.get(task) or self.models["default"]

    @classmethod
    def from_env(cls, env=os.environ) -> "Config | None":
        """LLM_BASE_URL、LLM_API_KEY、LLM_MODEL（缺省模型）、LLM_MODEL_<任务类别大写>、LLM_PRICE_IN/OUT、LLM_ALERT、LLM_TIMEOUT。
        没配地址或密钥时返回 None：没有大模型可调，兜底链跳过这一步，调用方另行处理。"""
        if not env.get("LLM_BASE_URL") or not env.get("LLM_API_KEY") or not env.get("LLM_MODEL"):
            return None
        models = {"default": env["LLM_MODEL"]}
        models |= {k[len("LLM_MODEL_"):].lower(): v for k, v in env.items() if k.startswith("LLM_MODEL_") and v}
        return cls(env["LLM_BASE_URL"].rstrip("/"), env["LLM_API_KEY"], models, float(env.get("LLM_PRICE_IN", 0)),
                   float(env.get("LLM_PRICE_OUT", 0)), float(env.get("LLM_ALERT", 200)), float(env.get("LLM_TIMEOUT", 60)))


@dataclass(frozen=True)
class Usage:
    model: str
    tokens_in: int
    tokens_out: int
    duration_ms: int
    cost: float
    retries: int


# 去标识（llm.md 第 3 节）：确定性替换，占位符不还原。前后不接字母数字，避免截取更长编号中的一段。
_EDGE_L, _EDGE_R = r"(?<![0-9A-Za-z])", r"(?![0-9A-Za-z])"
PATTERNS = [
    (re.compile(_EDGE_L + r"\d{17}[\dXx]" + _EDGE_R), "[ID]"),
    (re.compile(_EDGE_L + r"[EGDSP][A-Z]?\d{7,8}" + _EDGE_R), "[PASSPORT]"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[EMAIL]"),
    (re.compile(r"(?:\+?86[\s-]?)?" + _EDGE_L + r"1[3-9]\d(?:[\s-]?\d{4}){2}" + _EDGE_R), "[PHONE]"),
]


def deidentify(text: str) -> str:
    """证件号、护照号、邮箱、手机号换成占位符，不还原。"""
    for pat, ph in PATTERNS:
        text = pat.sub(ph, text)
    return text


def _clean(messages, mask: Mask, seen: dict):
    """去标识，并把名称换成代号；seen 收集用到的 代号 -> 原来的写法。"""
    out = []
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            c = mask(deidentify(c), seen)
        else:
            c = [dict(p, text=mask(deidentify(p["text"]), seen)) if p.get("type") == "text" else p for p in c]
        out.append({**m, "content": c})
    return out


def _local_slots(n: int) -> Callable[[], Any]:
    slots = threading.BoundedSemaphore(n)
    return lambda: slots


@dataclass
class Llm:
    """slots()：占用一个调用名额的上下文，结构化与看图调用同时不超过 2 个，避免费用突增（tasks.md 第 3 节）；缺省只限本进程，
    应用换成所有进程共用的（server.redis.limits.Slots）。问 AI 的流式调用不在此列。"""
    config: Config
    db_url: str
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    names: Callable[[Any], Names] = field(default=lambda conn: {})  # 连接 -> 要代替的姓名和代号，应用登记的
    slots: Callable[[], Any] = field(default_factory=lambda: _local_slots(CONCURRENT), repr=False)

    def _mask(self) -> Mask:
        with psycopg.connect(self.db_url) as c:
            return Mask(self.names(c))

    def structured(self, task: str, messages: list, schema: dict, run_id):
        """结构化输出：返回 (解析后的 JSON, Usage)。名称换成代号发出，返回中的代号换回这次输入中的写法。输出格式写进系统消息（接口只保证 JSON 对象，不校验结构）。"""
        sys = {"role": "system", "content": "只输出一个 JSON 对象，符合以下 JSON Schema：\n" + json.dumps(schema, ensure_ascii=False)}
        seen: dict[str, str] = {}
        msgs = [sys, *_clean(messages, self._mask(), seen)]
        for attempt in range(RETRIES + 1):  # 输出不是 JSON 也在同一重试次数内重问（实测偶发，工单 07）
            content, usage = self._call(task, msgs, run_id, json_mode=True)
            try:
                return restore(json.loads(content), seen), replace(usage, retries=usage.retries + attempt)
            except json.JSONDecodeError as ex:
                if attempt == RETRIES:
                    raise LlmError(f"输出不是 JSON：{ex}") from ex
                self.sleep(BACKOFF ** (attempt + 1))

    def vision_text(self, task: str, image: bytes, content_type: str, run_id, prompt: str = "逐字读出图中的全部文字，保留原有的分行，不加说明。"):
        url = f"data:{content_type};base64,{base64.b64encode(image).decode()}"
        msg = {"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]}
        return self._call(task, [msg], run_id, json_mode=False)

    def chat_model(self, task: str, run_id=None):
        """问 AI：已配置的 LangChain 模型（ADR 0006）。发出前按正则去标识；每次调用的用量记入 llm_call，关联 run_id。
        重试由 HTTP 调用层做（2 次）；流式不设总超时，超时配置用作单次请求的超时。"""
        cls: Any = _chat_class()  # 参数按别名给，类型检查器只认字段名
        return cls(model=self.config.model(task), api_key=self.config.api_key, api_base=self.config.base_url,
                   max_retries=RETRIES, request_timeout=self.config.timeout, stream_usage=True,
                   http_client=httpx.Client(transport=self.transport, timeout=self.config.timeout),
                   callbacks=[_usage_handler(self, task, run_id)]).guarded_by(self._mask())

    def month_cost(self) -> float:
        start = self.clock().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        with psycopg.connect(self.db_url) as c:
            row = c.execute("SELECT coalesce(sum(cost), 0) FROM llm_call WHERE at >= %s", (start,)).fetchone()
            return float(row[0]) if row else 0.0

    def _call(self, task, messages, run_id, json_mode):
        run_id = run_id or _RUN.get()
        model = self.config.model(task)
        body = {"model": model, "messages": messages} | ({"response_format": {"type": "json_object"}} if json_mode else {})
        headers = {"Authorization": f"Bearer {self.config.api_key}"}
        started, retries, limited, error = time.monotonic(), 0, 0, None
        with self.slots(), httpx.Client(transport=self.transport, timeout=self.config.timeout) as http:
            while True:
                try:
                    r = http.post(f"{self.config.base_url}/chat/completions", json=body, headers=headers)
                    if r.status_code == 429 and limited < LIMIT_RETRIES:
                        limited += 1
                        after = r.headers.get("retry-after", "")
                        self.sleep(min(float(after), 60.0) if after.isdigit() else LIMIT_WAIT)
                        continue
                    if r.status_code < 500:
                        break
                    error = f"HTTP {r.status_code}"
                except httpx.TimeoutException as ex:
                    error = f"超时：{ex}"
                except httpx.TransportError as ex:  # 连不上、连接中断
                    error = f"连接失败：{type(ex).__name__}"
                if retries == RETRIES:
                    self._record(task, model, run_id, 0, 0, started, retries + limited, error)
                    raise LlmError(error)
                retries += 1
                self.sleep(BACKOFF ** retries)
        if r.status_code >= 400:
            self._record(task, model, run_id, 0, 0, started, retries + limited, f"HTTP {r.status_code}")
            log.warning("大模型接口返回 %s", r.status_code)  # 正文可能复述请求内容，不写日志，也不进任务错误
            raise LlmError(f"大模型接口返回 HTTP {r.status_code}")
        data = r.json()
        u = data.get("usage") or {}
        usage = self._record(task, model, run_id, u.get("prompt_tokens", 0), u.get("completion_tokens", 0), started, retries + limited, None)
        return data["choices"][0]["message"]["content"], usage

    def _record(self, task, model, run_id, tin, tout, started, retries, error) -> Usage:
        ms = int((time.monotonic() - started) * 1000)
        cost = tin * self.config.price_in / 1e6 + tout * self.config.price_out / 1e6
        with psycopg.connect(self.db_url, autocommit=True) as c:
            c.execute("INSERT INTO llm_call (run_id, task, model, tokens_in, tokens_out, duration_ms, cost, retries, outcome, error, at)"
                      " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                      (run_id, task, model, tin, tout, ms, cost, retries, "error" if error else "ok", error, self.clock()))
        if cost:
            total = self.month_cost()
            if total - cost < self.config.alert <= total:
                log.warning("本月大模型费用 %s 已达告警线 %s", round(total, 3), self.config.alert)
        return Usage(model, tin, tout, ms, cost, retries)


def _chat_class():
    from langchain_core.messages import BaseMessage
    from langchain_deepseek import ChatDeepSeek
    from pydantic import PrivateAttr

    def clean(messages, mask):
        out = []
        for m in messages:
            if isinstance(m, BaseMessage) and isinstance(m.content, str):
                m = m.model_copy(update={"content": mask(deidentify(m.content))})
            out.append(m)
        return out

    class Chat(ChatDeepSeek):
        _mask: Mask = PrivateAttr(default_factory=lambda: Mask({}))

        def guarded_by(self, mask: Mask) -> "Chat":
            """问 AI 的运行时已经替换过；这里在出口再替换一次，遗漏的不会发出。"""
            self._mask = mask
            return self

        def _generate(self, messages, *a, **k):
            return super()._generate(clean(messages, self._mask), *a, **k)

        def _stream(self, messages, *a, **k):
            return super()._stream(clean(messages, self._mask), *a, **k)

    return Chat


def _said(error) -> str:
    """错误的种类和状态码；说明可能复述请求内容，不记。"""
    code = getattr(error, "status_code", None)
    return type(error).__name__ + (f" HTTP {code}" if code else "")


def _usage_handler(client: "Llm", task: str, run_id):
    from langchain_core.callbacks import BaseCallbackHandler

    class Usage(BaseCallbackHandler):
        started = 0.0

        def on_chat_model_start(self, *a, **k):
            self.started = time.monotonic()

        def on_llm_end(self, response, **k):
            msg = getattr(response.generations[0][0], "message", None) if response.generations and response.generations[0] else None
            u = getattr(msg, "usage_metadata", None) or {}
            if not u:
                t = (response.llm_output or {}).get("token_usage") or {}
                u = {"input_tokens": t.get("prompt_tokens", 0), "output_tokens": t.get("completion_tokens", 0)}
            client._record(task, client.config.model(task), run_id, u.get("input_tokens", 0), u.get("output_tokens", 0),
                           self.started, 0, None)

        def on_llm_error(self, error, **k):
            client._record(task, client.config.model(task), run_id, 0, 0, self.started, 0, _said(error))

    return Usage()
