"""问 AI 的一次发送（模块设计 llm.md 第 2、5 节）。B 类。

只发一次，不重试：失败时判断种类、记下用量和计划等待的时间，再抛出 Failed，由推理循环决定是否再发。
服务方排队时发送的保活内容（以冒号开头的行）只能在 HTTP 层看到，封装会丢弃它，所以在传输层识别。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from server.llm import faults
from server.llm.faults import CUT, Failed, Fault

SILENCE = 30.0  # 秒：这么久没有收到任何内容（开始输出后，没有新的输出）就放弃


class Halt(Exception):
    """调用方要求停下（用户停止、时间用完）：不是发送失败。"""


@dataclass
class Watch:
    """看着一次发送。check(还没有开始输出)：该停下时抛出 Halt；queued：开始排队时调用一次。"""
    check: Callable[[bool], None] = lambda waiting: None
    queued: Callable[[], None] = lambda: None
    silence: float = SILENCE
    clock: Callable[[], float] = time.monotonic
    began: float = field(init=False)
    queued_at: float | None = None
    first_at: float | None = None
    last_at: float = 0.0

    def __post_init__(self):
        self.began = self.clock()

    def alive(self) -> None:
        self.check(self.first_at is None)
        now = self.clock()
        if self.first_at is not None:
            if now - self.last_at > self.silence:  # 开始输出以后，保活不算新的输出
                raise Failed(Fault(CUT))
        elif self.queued_at is None:
            self.queued_at = now
            self.queued()

    def output(self) -> None:
        self.last_at = self.clock()
        if self.first_at is None:
            self.first_at = self.last_at

    def ms(self, at: float | None, since: float | None) -> int | None:
        return None if at is None or since is None else int((at - since) * 1000)


class _Lines(httpx.SyncByteStream):
    def __init__(self, inner, watch: Watch):
        self.inner, self.watch, self.rest = inner, watch, b""

    def __iter__(self):
        for data in self.inner:
            *lines, self.rest = (self.rest + data).split(b"\n")
            for line in lines:
                if line.startswith(b":"):
                    self.watch.alive()
                elif line.startswith(b"data:"):
                    self.watch.output()
            yield data

    def close(self) -> None:
        self.inner.close()


class Watched(httpx.BaseTransport):
    def __init__(self, inner: httpx.BaseTransport, watch: Watch):
        self.inner, self.watch = inner, watch

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        r = self.inner.handle_request(request)
        if r.status_code != 200:
            return r
        return httpx.Response(r.status_code, headers=r.headers, stream=_Lines(r.stream, self.watch), extensions=r.extensions)

    def close(self) -> None:
        self.inner.close()


def digest(messages, tools: list[dict]) -> str:
    """发送内容的哈希：由保存的步骤拼出同样的内容时，用它核对。"""
    body = [[m.type, m.content, [[c["id"], c["name"], c["args"]] for c in getattr(m, "tool_calls", [])], getattr(m, "tool_call_id", None)] for m in messages]
    return hashlib.sha256(json.dumps([body, tools], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@dataclass
class Sent:
    """一次发送的结果，记入 llm_call。wait：失败后计划等待的秒数，不再发时为空。"""
    digest: str
    ms: int
    queued_ms: int | None
    first_ms: int | None
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int | None = None
    fault: Fault | None = None
    wait: float | None = None


@dataclass
class Chat:
    """make(watch)：建立聊天模型。clean：发出前处理每段文字（去标识、换代号）。record：记下一次发送。"""
    make: Callable[[Watch], Any]
    clean: Callable[[str], str] = lambda text: text
    record: Callable[[Sent, dict], None] = lambda sent, about: None
    silence: float = SILENCE
    name: str | None = None  # 模型

    def send(self, messages: list, tools: list[dict], on_text: Callable[[str], None], *, plan: Callable[[Fault], float | None] = lambda f: None,
             check: Callable[[bool], None] = lambda waiting: None, queued: Callable[[], None] = lambda: None,
             on_thinking: Callable[[str], None] = lambda t: None, **about):
        """发送一次，文字随到随交给 on_text，思考内容交给 on_thinking（不在返回中），返回完整的 AIMessage。check 抛出的 Halt 原样上抛，只记用量。about：所属步骤、第几次。"""
        from langchain_core.messages import AIMessage
        watch = Watch(check, queued, self.silence)
        out = [m.model_copy(update={"content": self.clean(m.content)}) if isinstance(m.content, str) else m for m in messages]
        whole: Any = None
        sent = Sent(digest(out, tools), 0, None, None)

        def close(fault: Fault | None) -> None:
            u = getattr(whole, "usage_metadata", None) or {}
            sent.tokens_in, sent.tokens_out = u.get("input_tokens", 0), u.get("output_tokens", 0)
            sent.tokens_cached = (u.get("input_token_details") or {}).get("cache_read")
            sent.ms = watch.ms(watch.clock(), watch.began) or 0
            sent.queued_ms = watch.ms(watch.first_at or watch.clock(), watch.queued_at)
            sent.first_ms = watch.ms(watch.first_at, watch.began)
            sent.fault = fault
            sent.wait = plan(fault) if fault else None
            self.record(sent, about)
        try:
            model = self.make(watch)
            for chunk in (model.bind_tools(tools) if tools else model).stream(out):
                watch.output()
                check(False)
                whole = chunk if whole is None else whole + chunk
                if thought := chunk.additional_kwargs.get("reasoning_content"):
                    on_thinking(thought)
                if isinstance(chunk.content, str) and chunk.content:
                    on_text(chunk.content)
            if (bad := faults.FINISH.get((getattr(whole, "response_metadata", None) or {}).get("finish_reason", ""))) is not None:
                raise Failed(bad)
            calls = _calls(whole)
            if whole is None or not (calls or str(whole.content).strip()):
                raise Failed(Fault(faults.INVALID))
        except Halt:
            close(None)
            raise
        except Exception as ex:
            fault = faults.classify(ex, watch.first_at is not None)
            close(fault)
            if fault.kind == faults.OTHER:  # 本系统的错误：保留原来的异常
                raise
            raise Failed(fault) from None
        close(None)
        return AIMessage(content=whole.content, tool_calls=calls, usage_metadata=whole.usage_metadata)


def _calls(whole) -> list[dict]:
    """工具调用。参数须是完整的 JSON：封装会把截断的 JSON 补全后当作正常的。"""
    out = []
    for c in getattr(whole, "tool_call_chunks", None) or []:
        try:
            args = json.loads(c["args"] or "{}")
        except json.JSONDecodeError:
            raise Failed(Fault(faults.INVALID)) from None
        if not isinstance(args, dict) or not c["name"]:
            raise Failed(Fault(faults.INVALID))
        out.append({"name": c["name"], "args": args, "id": c["id"] or f"call_{len(out)}", "type": "tool_call"})
    return out or [dict(c) for c in getattr(whole, "tool_calls", None) or []]
