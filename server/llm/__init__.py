"""大模型出口（模块设计 llm.md、ADR 0006）。B 类：所有大模型调用经这里——按任务类别选模型、去标识、失败分类、用量与费用、告警。
结构化与看图的调用在这里重试；问 AI 只发一次（chat.py），由推理循环重试。

接口为 OpenAI 兼容的 /chat/completions；地址、密钥、模型、单价来自配置（环境变量），不写在代码中。
每次发送另起连接记入 llm_call：调用花了钱就记下，不随调用方的事务回滚。
"""
from __future__ import annotations

import base64
import contextlib
import contextvars
import hashlib
import itertools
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

from server.llm import faults
from server.llm.chat import SILENCE, Chat, Sent, Watch, Watched
from server.llm.faults import Fault
from server.mask import Mask, Names, restore
from server.calendar_day import local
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
    price_cached: float | None = None  # 命中缓存的输入；没有配置时按 price_in
    periods: tuple[tuple[str, str, float], ...] = ()  # （从 HH:MM，到 HH:MM，折扣）：服务方分时段定价，按 APP_TIMEZONE
    context: int | None = None  # 模型的上下文长度（token）
    silence: float = SILENCE
    alert: float = 200.0  # 当月累计费用告警线（元）
    timeout: float = 60.0

    def model(self, task):
        return self.models.get(task) or self.models["default"]

    def cost(self, tokens_in: int, tokens_out: int, cached: int | None, at: datetime) -> float:
        hit = cached or 0
        price = self.price_in if self.price_cached is None else self.price_cached
        now = f"{local(at):%H:%M}"
        off = next((x for a, b, x in self.periods if (a <= now < b if a < b else now >= a or now < b)), 1.0)
        return ((tokens_in - hit) * self.price_in + hit * price + tokens_out * self.price_out) / 1e6 * off

    @classmethod
    def from_env(cls, env=os.environ) -> "Config | None":
        """LLM_BASE_URL、LLM_API_KEY、LLM_MODEL（缺省模型）、LLM_MODEL_<任务类别大写>、LLM_PRICE_IN/OUT/IN_CACHED、
        LLM_PRICE_PERIODS（00:30-08:30=0.5，逗号分隔）、LLM_CONTEXT、LLM_SILENCE、LLM_ALERT、LLM_TIMEOUT。
        没配地址或密钥时返回 None：没有大模型可调，兜底链跳过这一步，调用方另行处理。"""
        env = {k: v for k, v in env.items() if v}  # 留空等于没有配置
        if not env.get("LLM_BASE_URL") or not env.get("LLM_API_KEY") or not env.get("LLM_MODEL"):
            return None
        models = {"default": env["LLM_MODEL"]}
        models |= {k[len("LLM_MODEL_"):].lower(): v for k, v in env.items() if k.startswith("LLM_MODEL_") and v}
        periods = [re.fullmatch(r"(\d\d:\d\d)-(\d\d:\d\d)=([\d.]+)", x.strip()) for x in env.get("LLM_PRICE_PERIODS", "").split(",") if x.strip()]
        if None in periods:
            raise ValueError("LLM_PRICE_PERIODS 的写法应为 00:30-08:30=0.5，多个用逗号分隔")
        number = lambda k: float(env[k]) if env.get(k) else None  # noqa: E731
        return cls(env["LLM_BASE_URL"].rstrip("/"), env["LLM_API_KEY"], models, float(env.get("LLM_PRICE_IN", 0)),
                   float(env.get("LLM_PRICE_OUT", 0)), number("LLM_PRICE_IN_CACHED"), tuple((m[1], m[2], float(m[3])) for m in periods if m),
                   int(env["LLM_CONTEXT"]) if env.get("LLM_CONTEXT") else None, number("LLM_SILENCE") or SILENCE,
                   float(env.get("LLM_ALERT", 200)), float(env.get("LLM_TIMEOUT", 60)))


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
        out, usage = self._call(task, [sys, *_clean(messages, self._mask(), seen)], run_id, {"response_format": {"type": "json_object"}}, json.loads)
        return restore(out, seen), usage

    def vision_text(self, task: str, image: bytes, content_type: str, run_id, prompt: str = "逐字读出图中的全部文字，保留原有的分行，不加说明。"):
        url = f"data:{content_type};base64,{base64.b64encode(image).decode()}"
        msg = {"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]}
        return self._call(task, [msg], run_id, {}, str)

    def chat(self, task: str, run_id=None) -> Chat:
        """问 AI 用：每次 send 只发一次，不重试。发出前去标识、换代号：运行时已换过，这里再换一次，遗漏的不会发出。"""
        mask = self._mask()

        def make(watch: Watch):
            from langchain_deepseek import ChatDeepSeek
            from openai import Timeout
            cls: Any = ChatDeepSeek  # 参数按别名给，类型检查器只认字段名
            http = httpx.Client(transport=Watched(self.transport or httpx.HTTPTransport(trust_env=True), watch), headers={"accept-encoding": "identity"},
                                timeout=self.config.silence)
            return cls(model=self.config.model(task), api_key=self.config.api_key, api_base=self.config.base_url, max_retries=0,
                       request_timeout=Timeout(self.config.silence, connect=min(10.0, self.config.silence)), stream_usage=True, require_finish_signal=True, http_client=http)
        return Chat(make, lambda text: mask(deidentify(text)), lambda sent, about: self._record(task, run_id, sent, **about) and None, self.config.silence, self.config.model(task))

    def month_cost(self) -> float:
        start = self.clock().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        with psycopg.connect(self.db_url) as c:
            row = c.execute("SELECT coalesce(sum(cost), 0) FROM llm_call WHERE at >= %s", (start,)).fetchone()
            return float(row[0]) if row else 0.0

    def _call(self, task, messages, run_id, extra: dict, parse: Callable[[str], Any]):
        """发送并在需要时重试（llm.md 第 5 节）：返回 (parse 后的内容, Usage)。"""
        run_id = run_id or _RUN.get()
        body = {"model": self.config.model(task), "messages": messages} | extra
        tries = {"limited": 0, "other": 0}

        def plan(fault: Fault) -> float | None:
            key = "limited" if fault.kind == faults.LIMITED else "other"
            if not fault.retriable or tries[key] == (LIMIT_RETRIES if key == "limited" else RETRIES):
                return None
            tries[key] += 1
            return min(fault.wait or LIMIT_WAIT, 60.0) if key == "limited" else max(fault.wait or 0.0, BACKOFF ** tries[key])

        hashed = hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        with self.slots(), httpx.Client(transport=self.transport, timeout=self.config.timeout) as http:
            for attempt in itertools.count(1):
                started, usage, out, fault = time.monotonic(), {}, None, None
                try:
                    r = http.post(f"{self.config.base_url}/chat/completions", json=body, headers={"Authorization": f"Bearer {self.config.api_key}"})
                    if r.status_code >= 400:
                        fault = faults.of_status(r.status_code, r.text, r.headers)
                    else:
                        data = r.json()
                        usage, choice = data.get("usage") or {}, data["choices"][0]
                        fault = faults.FINISH.get(choice.get("finish_reason") or "")
                        out = parse(choice["message"]["content"] or "") if fault is None else None
                except httpx.HTTPError as ex:
                    fault = faults.classify(ex)
                except (ValueError, KeyError, IndexError):  # 不是 JSON，或没有要的字段（实测偶发，工单 07）
                    fault = Fault(faults.INVALID)
                wait = plan(fault) if fault else None
                kept = self._record(task, run_id, Sent(hashed, int((time.monotonic() - started) * 1000), None, None, usage.get("prompt_tokens", 0),
                                                       usage.get("completion_tokens", 0), _cached(usage), fault, wait), attempt=attempt)
                if fault is None:
                    return out, kept
                if wait is None:
                    log.warning("大模型调用失败：%s", fault)  # 服务方的正文可能复述请求内容，不写日志，也不进任务错误
                    raise LlmError(f"大模型调用失败：{fault}")
                self.sleep(wait)
        raise AssertionError

    def _record(self, task, run_id, sent: Sent, step=None, attempt: int = 1) -> Usage:
        """记下一次发送的用量和费用；失败的也可能已产生费用。"""
        model, at, f = self.config.model(task), self.clock(), sent.fault
        cost = self.config.cost(sent.tokens_in, sent.tokens_out, sent.tokens_cached, at)
        with psycopg.connect(self.db_url, autocommit=True) as c:
            c.execute("INSERT INTO llm_call (run_id, step_id, attempt, task, model, tokens_in, tokens_out, tokens_cached, duration_ms, first_ms, queued_ms,"
                      " cost, outcome, fault, error, wait_ms, request_hash, at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                      (run_id, step, attempt, task, model, sent.tokens_in, sent.tokens_out, sent.tokens_cached, sent.ms, sent.first_ms, sent.queued_ms, cost,
                       "error" if f else "ok", f and f.kind, f and f.status and f"HTTP {f.status}", None if sent.wait is None else int(sent.wait * 1000), sent.digest, at))
        if cost:
            total = self.month_cost()
            if total - cost < self.config.alert <= total:
                log.warning("本月大模型费用 %s 已达告警线 %s", round(total, 3), self.config.alert)
        return Usage(model, sent.tokens_in, sent.tokens_out, sent.ms, cost, attempt - 1)


def forget(conn, run_ids: list) -> None:
    """运行满保存期后调用。以前的错误说明可能复述请求内容，只留错误类型。"""
    conn.execute(r"UPDATE llm_call SET error = substring(error FROM '^\w+( HTTP \d+)?') WHERE error IS NOT NULL AND run_id = ANY(%s)", (run_ids,))


def _cached(usage: dict) -> int | None:
    """命中缓存的输入 token；服务方没有返回时为空，不当作 0。"""
    v = usage.get("prompt_cache_hit_tokens")
    return v if v is not None else (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
