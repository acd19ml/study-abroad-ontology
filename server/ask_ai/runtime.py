"""一问的执行（ask_ai.md 第 2 节；回答协议第 2～5 节）：LangChain create_agent 作为库（ADR 0006），外面是项目自己的运行时。

- 工具经包装：返回登记为本问第 n 次返回 tn，开头列出可引用的项；假设判断一返回即推送卡片，
  同一问中同一项的第二个结果生成比较表（之后只追加新行）；offer_choices 只接受本问返回过的对象和焦点对象。
- 模型文字按段（空行结束）收齐后解析引用再推送；解析不到的标“无依据”，计入越界。
- 护栏：每问的步数上限、工具超时、相同调用不重复执行（架构设计第 6 节）。
- 登记的名称：发给大模型的内容换成代号；工具参数执行前、回答显示前换回（数据保护设计第 3 节）。运行记录存代号，会话存原来的写法。
- 停止：设标记，在下一个文字分块或工具调用时生效；未收齐的段丢弃。
- 结束：同一事务写消息终态与运行记录，提交后发 end。问 AI 只读，不调用业务活动入口。
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import psycopg
from psycopg.types.json import Jsonb

from server.ask_ai.cite import resolve
from server.mask import Mask, restore
from server.views import Stop

log = logging.getLogger(__name__)

# 回答规则（协议第 1、3 节）：与业务无关，业务定义由语义服务按能力组装（第 3 段）
RULES = """你是只读的业务助手，只根据工具返回作答，不编造数据。
回答规则：
1. 假设判断的结果由系统以卡片显示，组件由 show_component 显示，你只做文字解释；不要拼装表格、组件、HTML 或链接。
2. 文字里出现业务值、判定、对象时，写行内引用标记：[[tN.键]]（本问第 N 次工具返回的“数据”中的一项，可接更深的键名或从 1 起的位置，例如 [[t2.列表.1.名称]]）、[[fN]]（焦点对象）、[[元素编号]]（模型元素）。引用标记显示为它的取值，不要再把取值写一遍。
3. 只用段落、列表、加粗。段与段之间空一行。
4. 需要用户从几个对象中选一个时，调用 offer_choices，只能列出工具返回过的对象。
   这时本次回答到此为止：最多用一句话说明要选什么，不列各个对象的内容，等用户选定再答。
5. 问题里的“这个”“他”等指代，按焦点对象和工具读到的关系确定：只有一个时直接用，并写明“指的是”哪一个（写引用标记）；
   有几个候选时按第 4 条给出选项；没有时直说没有找到，不猜。
6. 工具返回开头的“状态”说明结果：没有找到，直说没有找到，不用常识补；功能未上线、模型未定义、没有权限，按原因说明；查询失败是故障，不能说成没有数据；
   参数错误，按可选值改正后再查；内容过长，指定需要的内容再查。返回“需要补充”的，写明缺什么、补上后才能判断。
7. 列表没有全部列出时，说明共有多少条、只列出了一部分。能一次查到的不分几次查。"""


@dataclass
class ToolSpec:
    """params：参数结构（JSON Schema），原样交给大模型。card：结果由系统计算，返回即推送卡片。"""
    name: str
    description: str
    params: dict
    fn: Callable[[dict, Any], dict]
    card: bool = False


@dataclass
class Ask:
    model: Any = None  # LangChain 聊天模型（测试为假模型）
    model_for: Callable[[str], Any] | None = None  # 运行 ID -> 模型（llm.chat_model("ask_ai", run_id)，用量按运行记录）
    tools: list[ToolSpec] = field(default_factory=list)
    system_prompt: Callable[[list], str] | None = None  # 焦点 -> 系统提示；缺省只有回答规则
    semantic: Any = None  # 语义服务：推理图节点的类别、名称和节点间的边（Q-246 第 1 项）
    max_steps: int = 30  # 每问的步数（模型调用与工具调用都算）；初定，发布验收时按实测调整（Q-264）
    tool_timeout: float = 20  # 秒


class Stopped(Exception):
    pass


class OverLimit(Exception):
    """到了步数上限、已告诉模型不能再调用工具，它仍继续调用。"""


class Call:
    """一次工具调用看到的运行：涉及的元素记在本次调用上；超时后再报告的不算数。"""

    def __init__(self, run: "Run"):
        self._run, self.elements, self.live = run, [], True

    def __getattr__(self, name):
        return getattr(self._run, name)

    def touch(self, element_ids) -> None:
        """工具报告本步读到或产生的模型元素（推理图的节点）。"""
        self.elements += [i for i in element_ids if i]

    def emit(self, kind: str, data: dict) -> None:
        if self.live:
            self._run.emit(kind, data)


OK, INVALID, FAILED = "正常", "参数错误", "查询失败"  # 返回中的“状态”（agent-tools.md 第 5 节）
SHOWN = ("offer_choices", "show_component")  # 往回答中加一段的工具


class Run:
    def __init__(self, ask: Ask, db_url: str, message_id: str, run_id: str, question: str, focus: list | None,
                 history: list, version: str, describe: Callable[[list], dict], actor: tuple, context: Any = None, roles: tuple = (),
                 mask: Mask | None = None, shown: dict[str, str] | None = None):
        """mask：把名称换成代号。shown：代号 -> 名称，提问人有权查看的。"""
        self.ask, self.db_url, self.message_id, self.run_id = ask, db_url, message_id, run_id
        self.question, self.focus, self.history, self.version = question, focus or [], history, version
        self.describe, self.actor, self.context, self.roles = describe, actor, context, roles
        self.focus_map = {f"f{k}": f for k, f in enumerate(self.focus, 1)}
        self.mask, self.shown = mask or Mask({}), dict(shown or {})
        self.events: list[tuple[str, dict]] = []
        self.cond = threading.Condition()
        self.finished = False
        self.stop_flag = threading.Event()
        self.parts: list[dict] = []
        self.returns: dict[str, dict] = {}
        self.instances: set[tuple[str, str]] = set()
        self.names: dict[tuple[str, str], str] = {}
        self._collect(self.focus)
        self.by_metric: dict[tuple, list[str]] = {}
        self.tables: dict[tuple, dict] = {}
        self.buffer = ""
        self.unsupported = 0
        self.citations: list[dict] = []
        self.step = 0
        self.current = "理解问题"
        self.started = self._turn_started = time.monotonic()
        self.tool_lock = threading.Lock()  # 工具调用串行：步骤、tN 编号和本步涉及的元素一一对应
        self.turn = 0  # 第几轮模型调用
        self._refused_at: int | None = None  # 到上限后，在第几轮告诉了模型不能再调用工具
        self.called: dict[str, str] = {}  # 已成功的调用（工具名与参数）-> 返回编号
        self.steps: list[dict] = []
        self.graph_nodes: dict[str, dict] = {}
        self.graph_edges: list = []

    def _coded(self, v) -> Any:
        """换成代号；其中出现的名称可以还原：都是提问人自己写的，或按他的权限查到的。"""
        said: dict[str, str] = {}
        out = self.mask(json.loads(json.dumps(v, ensure_ascii=False, default=str)), said)
        self.shown = {**said, **self.shown}
        return out

    # ---------- 事件 ----------

    def emit(self, kind: str, data: dict) -> None:
        with self.cond:
            # 已发的不再改写：存一份副本，之后对卡片、表格的增补不影响已发事件
            self.events.append((kind, json.loads(json.dumps({**data, "message": self.message_id}, ensure_ascii=False, default=str))))
            self.cond.notify_all()

    def subscribe(self):
        i = 0
        while True:
            with self.cond:
                while i >= len(self.events) and not self.finished:
                    self.cond.wait(1)
                batch, i = self.events[i:], len(self.events)
                done = self.finished
            yield from batch
            if done and i >= len(self.events):
                return

    def _step(self, actor: str, node: str, status: str, **extra) -> None:
        if status == "running":
            self.step += 1
            self.current = node
        self.emit("step", {"step": self.step, "actor": actor, "node": node, "status": status, **extra})

    # ---------- 工具 ----------

    def _wrap(self, spec: ToolSpec):
        from langchain_core.tools import StructuredTool

        def call(**args):
            with self.tool_lock:
                return run_tool(args)

        def run_tool(args):
            if self.stop_flag.is_set():
                raise Stopped()
            if self.step >= self.ask.max_steps:
                if self._refused_at not in (None, self.turn):
                    raise OverLimit()
                self._refused_at = self.turn
                return "已到这一问的步数上限，不能再调用工具。根据已有的返回作答，并说明哪些还没有查到。"
            args = restore(args, self.shown)
            t0, now = time.monotonic(), Call(self)
            self._step("系统" if spec.card else "读取", spec.name, "running", args=args)
            ret: dict[str, Any]
            same = json.dumps([spec.name, args], ensure_ascii=False, sort_keys=True, default=str)
            ret = {"状态": INVALID, "说明": f"与 {self.called[same]} 的调用完全相同，没有重复执行；直接引用 {self.called[same]}"} if same in self.called \
                else self._within(spec, args, now)
            tid = f"t{len(self.returns) + 1}"
            self.returns[tid] = ret
            failed = ret.get("状态") != OK
            if not failed:
                self.called[same] = tid
            self._collect([ret.get("数据"), ret.get("候选")])
            if spec.card and not failed:
                self._card(ret["数据"])
            elements = list(dict.fromkeys(now.elements))
            nodes, edges = self._grow(elements)
            self.steps.append({"step": self.step, "actor": "系统" if spec.card else "读取", "tool": spec.name, "args": args, "ret": tid,
                               "ms": int((time.monotonic() - t0) * 1000), "elements": elements})
            self._step("系统" if spec.card else "读取", spec.name, "done", ret=tid, nodes=nodes, edges=edges)
            sent = self._coded(ret)
            named = [*(sent.get("数据") or {}), *(k for k in ("共", "已列出") if k in sent)]
            head = f"[{tid}]" + (" 可引用：" + "、".join(f"[[{tid}.{k}]]" for k in named) if named else "")
            return head + "\n" + json.dumps(sent, ensure_ascii=False)

        return StructuredTool.from_function(func=call, name=spec.name, description=spec.description, args_schema=spec.params)

    def _within(self, spec: ToolSpec, args: dict, call: Call) -> dict:
        """限时执行。线程停不下来，超时后它的结果和报告都不再采用；读库的由数据库的语句时限停下。"""
        out: queue.Queue = queue.Queue()

        def work():
            try:
                out.put((spec.fn(args, call), None))
            except Exception as ex:  # noqa: BLE001 —— 一个工具出错不中断回答，如实告诉大模型
                where = "".join(traceback.format_list(traceback.extract_tb(ex.__traceback__)))  # 不写异常的说明，其中可能有业务取值
                log.error("工具 %s 出错：%s %s\n%s", spec.name, self.message_id, type(ex).__name__, where)
                out.put((None, ex))
        threading.Thread(target=work, daemon=True, name=f"tool-{spec.name}").start()
        try:
            ret, ex = out.get(timeout=self.ask.tool_timeout)
        except queue.Empty:
            call.live, call.elements = False, []
            return {"状态": FAILED, "说明": f"{spec.name} 超过 {self.ask.tool_timeout:g} 秒没有返回；缩小范围再试，或说明这次没有查到"}
        return ret if ex is None else {"状态": FAILED, "说明": f"{spec.name} 出现故障，没有查到"}

    def _turns(self):
        """每轮模型调用记为一个 AI 步骤（Q-247 第 2 项）：调用开始“思考”，结束时按有无工具调用定为“决定下一步”或“写回答”。
        费用只在 llm_call；观测台按先后把同一运行的模型调用与 AI 步骤配对。"""
        from langchain_core.callbacks import BaseCallbackHandler
        run = self

        class Turns(BaseCallbackHandler):
            def on_chat_model_start(self, serialized, messages, **kw):
                run.turn += 1
                run._turn_started = time.monotonic()
                run._step("AI", "思考", "running")

            def on_llm_end(self, response, **kw):
                msg = getattr(response.generations[0][0], "message", None) if response.generations and response.generations[0] else None
                label = "决定下一步" if getattr(msg, "tool_calls", None) else "写回答"
                usage = getattr(msg, "usage_metadata", None) or {}
                ms = int((time.monotonic() - run._turn_started) * 1000)
                run.steps.append({"step": run.step, "actor": "AI", "tool": None, "label": label, "args": None, "ret": None,
                                  "ms": ms, "elements": [], "tokens": {k: usage.get(k) for k in ("input_tokens", "output_tokens")}})
                run._step("AI", label, "done", ms=ms)
        return Turns()

    def _grow(self, elements: list[str]) -> tuple[list, list]:
        """新出现的节点及其与已有节点之间的边（边取自语义服务索引）。"""
        new = [i for i in elements if i not in self.graph_nodes]
        sem = self.ask.semantic
        info = sem.describe(new)["items"] if sem else {i: {"name": n} for i, n in self.describe(new).items()} if new else {}
        nodes = []
        for i in new:
            # 类别取索引的：有的元素自己也有叫 kind 的字段，describe 里会盖掉类别
            n = {"id": i, "kind": sem.nodes[i]["kind"] if sem and i in sem.nodes else None, "name": info.get(i, {}).get("name", i), "step": self.step}
            self.graph_nodes[i] = n
            nodes.append(n)
        edges = []
        if sem:
            for i in new:
                for e in sem.out.get(i, []) + sem.inc.get(i, []):
                    if e[0] in self.graph_nodes and e[4] in self.graph_nodes and e not in self.graph_edges and e not in edges:
                        edges.append(e)
        self.graph_edges += edges
        return nodes, edges

    def _graph(self) -> dict:
        """用上的：返回被引用或生成了卡片、选择的步骤所涉及的元素，以及文字直接引用的元素（Q-130：读到没用上是归因线索）。"""
        cited = {c["ref"].split(".")[0] for c in self.citations if c["ok"]}
        cited |= {p["return"] for p in self.parts if p["type"] == "card"}
        used = {e for st in self.steps if st["ret"] in cited or st["tool"] in SHOWN for e in st["elements"]}
        used |= {c["ref"] for c in self.citations if c["ok"] and c["ref"] in self.graph_nodes}
        return {"nodes": [{**n, "used": n["id"] in used} for n in self.graph_nodes.values()], "edges": self.graph_edges}

    def _collect(self, v) -> None:
        """返回中出现的对象（含相连的）都可供点选。"""
        if isinstance(v, dict):
            if "类型" in v and "id" in v:
                self.instances.add((v["类型"], str(v["id"])))
                if v.get("名称"):
                    self.names[(v["类型"], str(v["id"]))] = v["名称"]
            for x in v.values():
                self._collect(x)
        elif isinstance(v, list):
            for x in v:
                self._collect(x)

    def offer(self, kind: str, ids: list[str], note: str) -> int:
        """供点选的对象：只能是本问返回过的或焦点对象。"""
        if bad := [i for i in ids if (kind, i) not in self.instances]:
            raise Stop(INVALID, 错误=[{"参数": "选项", "原因": f"不是本次提问返回过的{kind}：{'、'.join(bad)}", "可选值": [i for k, i in self.instances if k == kind]}])
        self.show({"type": "choices", "object_type": kind, "note": note, "instances": [
            {"类型": kind, "id": i, **({"名称": self.names[(kind, i)]} if (kind, i) in self.names else {})} for i in ids]})
        return len(ids)

    def show(self, part: dict) -> None:
        """往回答中加一段并推送；随回答保存，以后看到的是当时的内容。"""
        part = {**part, "at": datetime.now(timezone.utc).isoformat()}
        self.parts.append(part)
        self.emit(part["type"], part)

    def _card(self, data: dict) -> None:
        cid = f"c{sum(p['type'] == 'card' for p in self.parts) + 1}"
        category, metric = data["结果类别"], data["编号"]
        card = {"type": "card", "card": cid, "category": category, "metric": metric, "object": {"类型": data.get("对象类型"), "假设": True},
                "value": data["结果"], "basis": {k: v for k, v in data.items() if k not in ("编号", "名称", "结果类别", "对象类型", "结果") and v not in (None, [], "")},
                "return": f"t{len(self.returns)}"}
        self.parts.append(card)
        self.emit("card", card)
        key = (category, metric)
        same = self.by_metric.setdefault(key, [])
        same.append(cid)
        row = lambda c: {"card": c, "object": next(p["object"] for p in self.parts if p.get("card") == c)}  # noqa: E731
        if len(same) == 2:
            table = {"type": "table", "table": f"tb{len(self.tables) + 1}", "category": category, "metric": key[1],
                     "rows": [row(c) for c in same]}
            self.tables[key] = table
            self.parts.append(table)
            self.emit("table", table)
        elif len(same) > 2:
            self.tables[key]["rows"].append(row(cid))
            self.emit("table", {**{k: v for k, v in self.tables[key].items() if k != "rows"}, "rows": [row(cid)]})

    # ---------- 文字 ----------

    def _text(self, chunk: str) -> None:
        if self.stop_flag.is_set():
            raise Stopped()
        self.buffer += chunk
        while "\n\n" in self.buffer:
            para, self.buffer = self.buffer.split("\n\n", 1)
            self._paragraph(para)

    def _paragraph(self, text: str) -> None:
        if not text.strip():
            return
        r = resolve(restore(text.strip(), self.shown), self.returns, self.focus_map, lambda ids: {
            i: d["name"] for i, d in self.describe(ids).items()})
        self.unsupported += r["unsupported"]
        self.citations += [{"ref": x["ref"], "ok": x["ok"]} for x in r["refs"]]
        part = {"type": "text", "para": sum(p["type"] == "text" for p in self.parts) + 1, "markdown": r["markdown"],
                "refs": r["refs"]}
        self.parts.append(part)
        self.emit("text", part)

    # ---------- 执行 ----------

    def execute(self) -> None:
        from langchain.agents import create_agent
        from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage

        status, failed = "completed", None
        try:
            tools = [self._wrap(t) for t in self.ask.tools]
            prompt = self.ask.system_prompt(self.focus) if self.ask.system_prompt else RULES
            model = self.ask.model_for(self.run_id) if self.ask.model_for else self.ask.model
            agent = create_agent(model, tools=tools, system_prompt=self.mask(prompt))
            msgs = []
            for q, a in self.history:
                msgs += [HumanMessage(self.mask(q)), AIMessage(self.mask(a))]
            msgs.append(HumanMessage(self._coded(self._question())))
            for chunk, _meta in agent.stream({"messages": msgs}, stream_mode="messages",
                                             config={"callbacks": [self._turns()]}):
                if self.stop_flag.is_set():
                    raise Stopped()
                if isinstance(chunk, AIMessageChunk) and isinstance(chunk.content, str) and chunk.content:
                    self._text(chunk.content)
            self._paragraph(self.buffer)
            self.buffer = ""
        except Stopped:
            status = "stopped"
        except OverLimit:
            status, failed = "failed", f"超过每问 {self.ask.max_steps} 步的上限"
        except Exception as ex:  # noqa: BLE001 —— 大模型或工具失败：注明哪一步，已发出的保留
            if self.stop_flag.is_set():
                status = "stopped"
            else:
                status, failed = "failed", f"{self.current}：{type(ex).__name__}"  # 错误的说明可能复述请求内容，不保存
                log.error("这一问失败：%s %s", self.message_id, failed)
        self._finish(status, failed)

    def _question(self) -> str:
        if not self.focus:
            return self.question
        lines = [f"[[{k}]]：{json.dumps(v, ensure_ascii=False)}" for k, v in self.focus_map.items()]
        return self.question + "\n\n焦点对象（可用 [[fN]] 引用）：\n" + "\n".join(lines)

    def _save(self, status: str, failed: str | None, parts: list, detail: dict) -> None:
        # 工具返回带着业务表的原值（日期、UUID、小数），存之前都转成 JSON 能表示的
        plain = lambda v: json.loads(json.dumps(v, ensure_ascii=False, default=str))  # noqa: E731
        detail = {**detail, "status": status, "failed_step": failed, "message": self.message_id,
                  "question": self.question, "focus": self.focus}
        ms = int((time.monotonic() - self.started) * 1000)
        with psycopg.connect(self.db_url) as c, c.transaction():
            c.execute("UPDATE conversation_message SET status = %s, parts = %s, failed_step = %s, run_id = %s,"
                      " finished_at = now() WHERE id = %s", (status, Jsonb(plain(parts)), failed, self.run_id, self.message_id))
            c.execute("INSERT INTO run (id, kind, actor, actor_id, via, request, outcome, detail, model_version, duration_ms, started_at)"
                      " VALUES (%s, 'ask', %s, %s, 'page', %s, %s, %s, %s, %s, clock_timestamp() - %s * interval '1 ms')",
                      (self.run_id, self.actor[1], self.actor[0], Jsonb(self.mask({"question": self.question, "focus": self.focus})),
                       "error" if status == "failed" else "ok", Jsonb(self.mask(plain(detail))), self.version,
                       ms, ms))

    def _finish(self, status: str, failed: str | None) -> None:
        """保存并结束。存不下时记为失败、不带回答再存一次；无论如何都发结束事件，不让这一问停在“生成中”。"""
        try:
            self._save(status, failed, self.parts, {
                "returns": self.returns, "citations": self.citations, "unsupported": self.unsupported, "steps": self.steps,
                "graph": self._graph(), "limited": self._refused_at is not None, "parts": self.parts, "history": [{"question": q, "answer": a} for q, a in self.history]})
        except Exception as ex:  # noqa: BLE001
            log.exception("问 AI 的回答没有存下：%s", self.message_id)
            status, failed = "failed", f"保存回答：{type(ex).__name__}"
            try:
                self._save(status, failed, [], {"steps": [], "parts": []})
            except Exception:  # noqa: BLE001 —— 数据库连不上：消息留待重启时标为失败
                log.exception("失败状态也没有存下：%s", self.message_id)
        end = {"run_id": self.run_id, "status": status}
        if failed:
            end["failed_step"] = failed
        self.emit("end", end)
        with self.cond:
            self.finished = True
            self.cond.notify_all()


def new_ids() -> tuple[str, str]:
    return str(uuid.uuid4()), str(uuid.uuid4())
