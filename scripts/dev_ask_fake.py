"""本地走查问 AI 用：假模型 + 真实工具 + 开发库，不调用大模型、不产生费用（工单 09 第 4 段）。只在本机开发时用。

    uv run python -m scripts.dev_ask_fake      # 在 8000 端口启动后端，前端照常 npm run dev

假模型按问题里的关键词选脚本，工具参数取自焦点和之前的工具返回：
- 含“能不能递交”：查焦点申请的详情，并显示申请组件。
- 含“哪些申请”：列出焦点学生的申请，给出点选。
- 含“项目”：显示项目列表组件。
- 含“慢”：逐字慢慢输出，用来试停止。
- 其他：读取业务目录。
"""
from __future__ import annotations

import json
import re
import time

import uvicorn
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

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
                return "", [("run_query", {"查询": "申请详情", "参数": {"申请": f["id"]}}), ("show_component", {"组件": APPLICATION, "id": f["id"]})]
            return "[[f1]]的状态是[[t1.状态]]，下一步见上面。", []
        if "哪些申请" in q and f:
            if n == 0:
                return "", [("filter_objects", {"对象": APPLICATION, "条件": [{"字段": f"{f['类型']}.id", "比较": "等于", "值": f["id"]}]})]
            if n == 1:
                return "", [("offer_choices", {"对象": APPLICATION, "选项": [x["id"] for x in returns[0]["数据"]["列表"]], "说明": "选一个申请继续问"})]
            return "[[f1]]共有 [[t1.共]] 个申请，点上面的一个作为焦点继续问。", []
        if "项目" in q:
            if n == 0:
                return "", [("show_component", {"组件": "项目列表"})]
            return "项目见上面。编一个引用看看：[[t1.不存在]]。", []
        if "慢" in q:
            return "这一段会慢慢输出。\n\n" + "第二段一个字一个字地出来，可以在这时点停止。" * 3, []
        if n == 0:
            return "", [("read_definition", {})]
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
    from server import environment
    from server.main import create_app
    environment.check()
    base = create_app(llm_client=None, ask=None)  # 先建一次拿投影和语义服务
    q, s = base.state.query, base.state.semantic
    return create_app(llm_client=None, ask=Ask(model=DevChat(), tools=T.build(q, s, base.state.db_url), system_prompt=T.system_prompt(q, s),
                                               describe_type=lambda t: T.describe_type(q.p, t), semantic=s))


if __name__ == "__main__":
    uvicorn.run(app(), port=8000)
