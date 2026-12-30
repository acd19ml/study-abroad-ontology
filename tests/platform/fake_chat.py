"""按脚本回答的假聊天模型（问 AI 的协议测试用，不调用真实模型）。

脚本每一项是一次发送（"think" 为思考内容的分块，先于文字输出）：{"raise": 异常} 表示输出完文字分块后失败；{"text": [文字分块…], "tools": [(工具名, 参数)…], "wait": threading.Event}。
wait 给出时，在输出完文字分块后停住，直到事件被置位（测试停止、生成中再发问）。
"""
from __future__ import annotations

import threading
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from pydantic import PrivateAttr


class ScriptedChat(BaseChatModel):
    script: list[dict]
    fail_at: int | None = None  # 第几轮抛错（从 0 起）
    _turn: int = PrivateAttr(default=0)
    _seen: list = PrivateAttr(default_factory=list)  # 每一轮收到的消息
    _lock: Any = PrivateAttr(default_factory=threading.Lock)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    @property
    def seen(self) -> list:
        return self._seen

    def _next(self, messages) -> dict:
        self._seen.append(messages)
        with self._lock:
            n = self._turn
            self._turn += 1
        if self.fail_at is not None and n == self.fail_at:
            raise RuntimeError("假模型按脚本失败")
        return self.script[n] if n < len(self.script) else {"text": []}

    @staticmethod
    def _calls(turn, n0=0):
        return [{"name": name, "args": args, "id": f"c{n0 + k}"} for k, (name, args) in enumerate(turn.get("tools", []))]

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        turn = self._next(messages)
        msg = AIMessage(content="".join(turn.get("text", [])), tool_calls=self._calls(turn, self._turn * 10))
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        turn = self._next(messages)
        for piece in turn.get("think", []):
            yield ChatGenerationChunk(message=AIMessageChunk(content="", additional_kwargs={"reasoning_content": piece}))
        for piece in turn.get("text", []):
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
            if run_manager:
                run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk
        if turn.get("raise") is not None:
            raise turn["raise"]
        if turn.get("wait") is not None:
            turn["wait"].wait(10)
        calls = self._calls(turn, self._turn * 10)
        if calls:
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[
                {"name": c["name"], "args": __import__("json").dumps(c["args"], ensure_ascii=False), "id": c["id"], "index": k}
                for k, c in enumerate(calls)]))
