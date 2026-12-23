"""本地走查问 AI 用：假模型 + 真实工具 + 开发库，不调用大模型、不产生费用（工单 09 第 4 段）。只在本机开发时用。

    uv run python -m scripts.dev_ask_fake      # 在 8000 端口启动后端，前端照常 npm run dev

假模型按问题里的关键词选脚本，工具参数取自焦点和之前的工具返回：
- 含“能不能递交”：对焦点判定“记录已递交”，文字引用判定和焦点。
- 含“哪些申请”：列出焦点学生的申请，给出点选组件。
- 含“比较”：对焦点学生的每个申请判定，生成比较表。
- 含“慢”：逐字慢慢输出，用来试停止。
- 其他：浏览业务能力。
"""
from __future__ import annotations

import json
import re
import time

import uvicorn
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

ACT = "act.apply.record_submitted"
APPLICATION = "申请"


class DevChat(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "dev-fake"

    def bind_tools(self, tools, **kwargs):
        return self

    def _plan(self, messages) -> tuple[str, list]:
        human = next(m for m in reversed(messages) if isinstance(m, HumanMessage)).content
        focus = [json.loads(x) for x in re.findall(r"\[\[f\d+\]\]：(\{.*\})", human)]
        returns = [json.loads(m.content.split("\n", 1)[1]) for m in messages if isinstance(m, ToolMessage) and "\n" in m.content]
        n = len(returns)
        f = focus[0] if focus else None
        q = human.split("\n\n焦点对象")[0]
        if "能不能递交" in q and f:
            if n == 0:
                return "", [("check_action", {"活动": ACT, "对象": {"类型": f["类型"], "id": f["id"]}})]
            return "[[f1]]现在记录已递交的判定是[[t1.判定]]。\n\n前置条件：[[t1.前置条件.结果]]。", []
        if "哪些申请" in q and f:
            if n == 0:
                return "", [("list_instances", {"对象": APPLICATION, "关联": {"对象": f["类型"], "id": f["id"]}})]
            if n == 1:
                ids = [x["id"] for x in returns[0]["实例"]]
                return "", [("offer_choices", {"对象类型": APPLICATION, "实例": ids, "说明": "选一个申请继续问"})]
            return f"[[f1]]共有 [[t1.共]] 个申请，点上面的一个作为焦点继续问。", []
        if "比较" in q and f:
            if n == 0:
                return "", [("list_instances", {"对象": APPLICATION, "关联": {"对象": f["类型"], "id": f["id"]}})]
            if n == 1:
                return "", [("check_action", {"活动": ACT, "对象": {"类型": APPLICATION, "id": x["id"]}}) for x in returns[0]["实例"]]
            return "各申请能否记录已递交见上面的比较表。第一个是[[t2.判定]]，编一个引用看看：[[t2.不存在]]。", []
        if "慢" in q:
            return "这一段会慢慢输出。\n\n" + "第二段一个字一个字地出来，可以在这时点停止。" * 3, []
        if n == 0:
            return "", [("browse", {})]
        return "能回答的范围见各业务能力：[[t1.业务能力]]。", []

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        text, calls = self._plan(messages)
        tc = [{"name": a, "args": b, "id": f"c{k}"} for k, (a, b) in enumerate(calls)]
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text, tool_calls=tc))])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        text, calls = self._plan(messages)
        slow = "慢" in text or "慢慢" in text
        for ch in (list(text) if slow else re.split(r"(?<=\n\n)", text)):
            if ch:
                time.sleep(0.25 if slow else 0.05)
                yield ChatGenerationChunk(message=AIMessageChunk(content=ch))
        if calls:
            time.sleep(0.3)
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[
                {"name": a, "args": json.dumps(b, ensure_ascii=False), "id": f"c{k}", "index": k} for k, (a, b) in enumerate(calls)]))


def app():
    from server.ask_ai import Ask
    from server.ask_ai import tools as T
    from server.main import create_app
    base = create_app(llm_client=None, ask=None)  # 先建一次拿投影和语义服务
    p, s = base.state.projection, base.state.semantic
    return create_app(llm_client=None, ask=Ask(model=DevChat(), tools=T.build(p, s, base.state.db_url, base.state.registry.anchor), system_prompt=T.system_prompt(p, s), semantic=s))


if __name__ == "__main__":
    uvicorn.run(app(), port=8000)
