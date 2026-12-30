"""一问的执行（ask-ai-run.md；回答协议第 2～5 节）：LangChain create_agent 作为库（ADR 0006），外面是项目自己的运行时。

- 大模型请求经 _ask_model：发送、按失败种类重试、逐步保存。文字按段（空行结束）收齐后解析引用再推送；解析不到的标“无依据”，计入越界。
- 工具经 _run_tool：返回登记为本问第 n 次返回 tn，开头列出可引用的项；假设判断一返回即推送卡片，同一问中同一项的第二个结果生成比较表；
  offer_choices 只接受本问返回过的对象和焦点对象。
- 护栏：步数、总时间、工具时限、重复调用、连续失败后暂停调用。
- 登记的名称：发给大模型的内容换成代号；工具参数执行前、回答显示前换回（数据保护设计第 3 节）。运行记录存代号，会话存原来的写法。
- 继续：由保存的步骤恢复消息，已完成的查询重新执行并与保存的返回比较；有变化的改为重新回答。
- 停止：在下一个文字分块、保活、等待或工具调用时生效；未收齐的段丢弃。
- 结束：同一事务写消息和运行的终态，提交后发 end。问 AI 只读，不调用业务活动入口。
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

from server.ask_ai import context as ctx
from server.ask_ai.breaker import Breaker
from server.ask_ai.cite import resolve
from server.ask_ai.retry import COUNTED, Retries
from server.ask_ai.values import Known
from server.llm import faults
from server.llm.chat import Chat, Halt, digest
from server.llm.faults import Failed, Fault
from server.mask import Mask, restore, restore_args
from server.observe import steps as record
from server.observe.steps import ANSWER, DECIDE
from server.views import FAILED, INVALID, LIMITED, OK, PAUSED, REPEATED, UNFILLED, Stop

log = logging.getLogger(__name__)

# 回答规则（协议第 1、3 节）：与业务无关，业务定义由语义服务按能力组装（第 3 段）
RULES = """你是只读的业务助手，只根据工具返回作答，不编造数据。
回答规则：
1. 第一句直接回答所问的问题，之后只写与它有关的内容。只说业务：会发生什么、对用户有什么影响、要做什么。
   不写元素、属性、关系、编号、工具名，也不写相连多少个、影响多少项这类数量。
2. 问能不能做：先说能不能、还差什么，再写办理时要注意的事。返回中的“提交时检查”“由人判断”改写成注意事项，说明现在还不能确定；“不满足的条件”已经列全，没有列出的都已满足，不从别的内容推断还差什么；与这次办理无关的不写；有这两项时不能只答“可以”。
   问在哪里操作：说页面的名称，引用“操作页面”中的那一项；不写地址。
   问会影响什么：说业务上的结果；没有说全的，用业务的话写明还有哪方面。
3. 结论与前面的回答不同时，用一句话说明是什么变了；只写现在的值，不写以前的值。
4. 假设判断的结果由系统以卡片显示，组件由 show_component 显示，你只做文字解释；不要拼装表格、组件、HTML 或链接。
5. 文字里出现业务值、判定、对象时，写行内引用标记：[[tN.键]]（本问第 N 次工具返回的“数据”中的一项，可接更深的键名或从 1 起的位置，例如 [[t2.列表.1.名称]]）、[[fN]]（焦点对象）、[[元素编号]]（模型元素）。引用标记显示为它的取值，不要再把取值写一遍。
6. 只用段落、列表、加粗。段与段之间空一行。
7. 需要用户从几个对象中选一个时，调用 offer_choices，只能列出工具返回过的对象。
   这时本次回答到此为止：最多用一句话说明要选什么，不列各个对象的内容，等用户选定再答。
8. 问题里的“这个”“他”等指代，按焦点对象和工具读到的关系确定：只有一个时直接用，并写明“指的是”哪一个（写引用标记）；
   有几个候选时按第 7 条给出选项；没有时直说没有找到，不猜。
9. 工具返回开头的“状态”说明结果：没有找到，直说没有找到，不用常识补；功能未上线、模型未定义、没有权限，按原因说明；查询失败、暂停使用是故障，不能说成没有数据；
   参数错误，按可选值改正后再查；内容过长，指定需要的内容再查；已达到上限，根据已有的返回作答，说明哪些没有查到。返回“需要补充”的，写明缺什么、补上后才能判断。
10. 列表没有全部列出时，说明共有多少条、只列出了一部分。能一次查到的不分几次查。"""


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
    """各项限额和等待时间为初定值，发布验收时按实测调整（ask-ai-run.md 第 4 节）。"""
    model: Any = None  # LangChain 聊天模型（测试为假模型）
    chat: Callable[[str], Chat] | None = None  # 运行 ID -> 大模型出口（llm.chat("ask_ai", run_id)），每次发送各记一条
    context: int | None = None  # 大模型的上下文长度（token）；不知道时不压缩
    tools: list[ToolSpec] = field(default_factory=list)
    system_prompt: str = ""  # 全系统相同；空时只有回答规则
    describe_type: Callable[[str], str | None] = lambda t: None  # 对象类型 -> 属性和关系的说明
    semantic: Any = None  # 语义服务：推理图节点的类别、名称和节点间的边（Q-246 第 1 项）
    max_steps: int = 30  # 每问的步数（模型请求与工具调用都算）
    total: float = 180  # 秒：每问的总时间，包括重试和等待
    grace: float = 30  # 秒：总时间用完后留给写回答的时间
    tool_timeout: float = 20  # 秒
    waits: tuple[float, float] = (1.0, 3.0)
    longest_wait: float = 15  # 服务方要求等更久的，不等
    clock: Callable[[], float] = time.monotonic
    breaker: Breaker = field(default_factory=Breaker)

    def chat_for(self, run_id: str) -> Chat:
        return self.chat(run_id) if self.chat else Chat(lambda watch: self.model)

    def definitions(self) -> list[dict]:
        """工具定义，按发给大模型的形式。"""
        return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.params}} for t in self.tools]


class Stopped(Halt):
    pass


class Expired(Halt):
    """总时间用完：在排队中，或留给写回答的时间也用完了。"""


class OverLimit(Exception):
    """已告诉模型不能再调用工具，它仍继续调用。"""


class Changed(Exception):
    """继续时重做的查询与保存的返回不同。"""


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


TIMEOUT, BROKEN = "超时", "出错"  # 工具失败的种类
SHOWN = ("offer_choices", "show_component")  # 往回答中加一段的工具
LABELS = ("共", "已列出", "数量", "名称", "编号", "id")  # 返回中的条数和名称
SENTENCE = "。！？；\n"  # 思考内容按句推送
SEEN = ("text", "card", "component", "choices", "table")  # 用户能看到的回答内容
MODEL, TOOL, SELF = "大模型服务", "查询工具", "本系统"  # 失败的来源
STOP_CALLING = "暂停调用"
RESUME, RERUN = "resume", "rerun"
ACTIONS = {faults.REFUSED: [RERUN], faults.QUOTA: [], faults.KEY: [], faults.TOO_LONG: []}  # 其余的可以继续


@dataclass(frozen=True)
class Asked:
    """这一问：发送的问题和前文，都已换成代号。compaction：较早的问答压缩成的（编号，消息）。"""
    question: str
    history: list[tuple[str, str]]
    compaction: tuple[str, str] | None = None

    def prefix(self) -> list:
        from langchain_core.messages import AIMessage, HumanMessage
        out: list = [HumanMessage(self.compaction[1])] if self.compaction else []
        for q, a in self.history:
            out += [HumanMessage(q), AIMessage(a)]
        return out


class Run:
    def __init__(self, ask: Ask, db_url: str, message_id: str | None, run_id: str, question: str, focus: list | None,
                 asked: Asked, version: str, describe: Callable[[list], dict], actor: tuple, context: Any = None, roles: tuple = (),
                 mask: Mask | None = None, shown: dict[str, str] | None = None, resume: bool = False, again: bool = False,
                 shrink: Callable[[str, Callable, Callable], Asked | None] | None = None, publish: Callable[[int, str, dict], None] | None = None,
                 recheck_of: str | None = None):
        """mask：把名称换成代号。shown：代号 -> 名称，提问人有权查看的。resume：从 run_id 停下的步骤继续。again：重新回答，页面上还有原来的内容。publish：另发一份事件，供断线后续传。
        shrink(原因, 检查, 开始时)：需要时压缩较早的问答，返回新的前文。
        recheck_of：核对改正结果时再问一次，值为原来的运行；没有 message_id，不写会话。"""
        self.ask, self.db_url, self.message_id, self.run_id = ask, db_url, message_id, run_id
        self.question, self.focus, self.asked, self.version = question, focus or [], asked, version
        self.describe, self.actor, self.context, self.roles = describe, actor, context, roles
        self.focus_map = {f"f{k}": f for k, f in enumerate(self.focus, 1)}
        self.mask, self.allowed, self.publish, self.shrink = mask or Mask({}), dict(shown or {}), publish, shrink
        self.recheck_of = recheck_of
        self.events: list[tuple[str, dict]] = []
        self.cond = threading.Condition()
        self.finished = False
        self.stop_flag = threading.Event()
        self.tool_lock = threading.Lock()  # 工具调用串行：步骤、tN 编号和本步涉及的元素一一对应
        self.resume = resume
        self.tools = {t.name: t for t in ask.tools}
        self._clear()
        if again:
            self._replace(0)

    def _replace(self, n: int) -> None:
        """页面上第 n 部分以后的内容，在新的输出到达时替换。"""
        self.stale, self.leftover = (n, self.unsupported, len(self.citations), self.unbacked), True

    def _clear(self) -> None:
        """一次运行的状态；重新回答时从头开始。"""
        self.shown = dict(self.allowed)
        self.record = record.Recorder(self.db_url, self.run_id)
        self.chat = self.ask.chat_for(self.run_id)
        self.started = self.ask.clock()
        self.first_ms: int | None = None  # 用户看到第一段回答用了多久
        self.spent = 0  # 继续时，以前用掉的毫秒
        self.deadline = self.started + self.ask.total
        self.parts: list[dict] = []
        self.returns: dict[str, dict] = {}
        self.instances: set[tuple[str, str]] = set()
        self.names: dict[tuple[str, str], str] = {}
        self._collect(self.focus)
        self.by_metric: dict[tuple, list[str]] = {}
        self.tables: dict[tuple, dict] = {}
        self.buffer = ""
        self.thought, self.thought_sent = "", 0  # 这次发送的思考内容（代号），已推送到第几个字
        self.unsupported = self.unbacked = 0
        self.known: tuple[int, Any] = (-1, None)  # （已有几次返回，其中出现过的值）
        self.citations: list[dict] = []
        self.step = self.done_before = 0  # 当前步骤的序号；继续时以前用掉的步数
        self.current, self.tried = "理解问题", 0  # 当前步骤，和它重试了几次
        self.turn = 0  # 当前模型请求的步骤序号
        self.refused_at: int | None = None  # 到上限后，在哪一轮告诉了模型不能再调用工具
        self.called: dict[str, tuple[str, str, int]] = {}  # 工具名与参数 -> （返回编号，状态，连续几次）
        self.uses: list[tuple[str, str, bool, list[str]]] = []  # （返回编号、工具、是否正常、涉及的元素）
        self.graph_nodes: dict[str, dict] = {}
        self.graph_edges: list = []
        self.complete = True  # 每一步都保存成功：可以继续
        self.replaying = False
        self.given = 0  # 框架的消息列表中，前文占几条
        self.shrunk = False
        self.expect: str | None = None  # 继续时，下一次请求应与上次失败的相同
        self.stale: tuple | None = None  # 失败的那次输出留在页面上的内容：新的输出到达时从这里替换
        self.leftover = False  # 页面上还有上一次运行的内容

    def _coded(self, v) -> Any:
        """换成代号；其中出现的名称可以还原：都是提问人自己写的，或按他的权限查到的。"""
        said: dict[str, str] = {}
        out = self.mask(json.loads(json.dumps(v, ensure_ascii=False, default=str)), said)
        self.shown = {**said, **self.shown}
        return out

    # ---------- 事件 ----------

    def emit(self, kind: str, data: dict) -> None:
        if self.replaying:
            return
        if kind in SEEN and self.first_ms is None:
            self.first_ms = self.spent + int((self.ask.clock() - self.started) * 1000)
        with self.cond:
            # 已发的不再改写：存一份副本，之后对卡片、表格的增补不影响已发事件
            data = json.loads(json.dumps({**data, "message": self.message_id}, ensure_ascii=False, default=str))
            self.events.append((kind, data))
            n = len(self.events)
            self.cond.notify_all()
        if self.publish:
            self.publish(n, kind, data)

    def subscribe(self):
        """依次给出（编号，事件，内容）。"""
        i = 0
        while True:
            with self.cond:
                while i >= len(self.events) and not self.finished:
                    self.cond.wait(1)
                batch, i = self.events[i:], len(self.events)
                done = self.finished
            yield from ((i - len(batch) + k, *e) for k, e in enumerate(batch, 1))
            if done and i >= len(self.events):
                return

    def _step(self, actor: str, node: str, status: str, **extra) -> None:
        self.current = node
        self.emit("step", {"step": self.step, "actor": actor, "node": node, "status": status, **extra})

    # ---------- 步骤的保存 ----------

    def _save(self, fn, *args):
        """不成功的再保存一次；仍失败时照常回答，这一问以后不能继续。"""
        for attempt in (1, 2):
            try:
                return fn(*args)
            except psycopg.Error as ex:
                if attempt == 2:
                    log.error("步骤没有存下：%s %s", self.message_id, type(ex).__name__)
                    self.complete = False
        return None

    def _open(self, kind: str, actor: str, name: str, input: dict | None) -> str | None:
        self.step += 1
        return self._save(self.record.start, self.step, kind, actor, name, input)

    def _close(self, step: str | None, status: str, output: dict | None, elements: list[str], began: float, name: str | None = None) -> int:
        ms = int((self.ask.clock() - began) * 1000)
        if step:
            self._save(self.record.finish, step, status, output, elements, ms, name)
        return ms

    # ---------- 限额与等待 ----------

    def _check(self, queueing: bool = False) -> None:
        if self.stop_flag.is_set():
            raise Stopped()
        if self.ask.clock() > self.deadline + (0 if queueing else self.ask.grace):
            raise Expired()

    def _limited(self) -> bool:
        return self.step - self.done_before >= self.ask.max_steps or self.ask.clock() >= self.deadline

    def _wait(self, seconds: float) -> None:
        if self.stop_flag.wait(seconds):
            raise Stopped()

    # ---------- 大模型 ----------

    def _ask_model(self, messages: list, definitions: list[dict]):
        """一个模型请求步骤：可能发送几次。"""
        began, step = self.ask.clock(), self._open("model", "AI", "思考", None)
        self.turn = self.step
        self._step("AI", "思考", "running")
        base = (len(self.parts), self.unsupported, len(self.citations), self.unbacked)
        retries, self.tried, sends = Retries(self.ask.waits, self.ask.longest_wait), 0, 0
        while True:
            whole = [messages[0], *self.asked.prefix(), *messages[1 + self.given:]]
            if self.expect not in (None, digest(whole, definitions)):
                raise Changed()
            self.expect, sends = None, sends + 1
            if not self.ask.breaker.allow("llm"):
                self._close(step, "failed", self._thinking(), [], began)
                raise Failed(Fault(STOP_CALLING))
            self.buffer, self.thought, self.thought_sent = "", "", 0
            try:
                reply = self.chat.send(whole, definitions, self._text, plan=lambda f: retries.plan(f, self.deadline - self.ask.clock()),
                                       check=self._check, queued=lambda: self.emit("queued", {"step": self.step, "at": datetime.now(timezone.utc).isoformat()}),
                                       on_thinking=self._think, step=step, attempt=sends)
                self.ask.breaker.ok("llm")
                break
            except Failed as ex:
                fault, wait = ex.fault, retries.wait
                if fault.kind in COUNTED:
                    self.ask.breaker.fail("llm")
                self.stale = base  # 已显示的文字先留着
                if fault.kind == faults.TOO_LONG and self._shorter("too_long"):
                    continue
                if wait is None:
                    self._close(step, "failed", self._thinking(), [], began)
                    raise
                self.tried = retries.count
                self.emit("retry", {"step": self.step, "source": MODEL, "kind": fault.kind, "attempt": retries.count, "wait": round(wait, 1)})
                self._wait(wait)
            except Expired:
                self.ask.breaker.fail("llm")
                self._close(step, "failed", self._thinking(), [], began)
                raise
            except Exception:
                self._close(step, "interrupted" if self.stop_flag.is_set() else "failed", self._thinking(), [], began)
                raise
        self._thought_out(len(self.thought))
        self._paragraph(self.buffer)
        self.buffer = ""
        self._fresh()
        label = DECIDE if reply.tool_calls else ANSWER
        usage = reply.usage_metadata or {}
        output = {"content": self.mask(reply.content), "calls": [{k: c[k] for k in ("id", "name", "args")} for c in reply.tool_calls],
                  "usage": {k: usage.get(k) for k in ("input_tokens", "output_tokens")}, **(self._thinking() or {})}
        self._step("AI", label, "done", ms=self._close(step, "done", output, [], began, label))
        return reply

    def _stop_only(self) -> None:
        if self.stop_flag.is_set():
            raise Stopped()

    def _shorter(self, why: str) -> bool:
        """先压缩较早的问答再继续：每问至多一次，时间不计入这一问。"""
        if self.shrink is None or self.shrunk:
            return False
        began = self.ask.clock()
        asked = self.shrink(why, self._stop_only, lambda: self.emit("compacting", {}))
        self.deadline += self.ask.clock() - began
        if asked is None:
            return False
        self.asked, self.shrunk = asked, True
        self._save(self.record.compacted, asked.compaction and asked.compaction[0])
        return True

    # ---------- 工具 ----------

    def _run_tool(self, call: dict) -> str:
        """执行一次工具调用，返回发给大模型的文字。"""
        with self.tool_lock:
            self._check()
            name, args, spec = call["name"], call["args"], self.tools.get(call["name"])
            began, actor = self.ask.clock(), "系统" if spec and spec.card else "读取"
            if self._limited():
                if self.refused_at not in (None, self.turn):
                    raise OverLimit()
                self.refused_at = self.turn
                return self._refuse(call, actor, LIMITED, "已到这一问的上限，没有执行。根据已有的返回作答，并说明哪些还没有查到")
            if spec is None:
                return self._refuse(call, actor, INVALID, f"没有工具 {name}，可用的有：{'、'.join(self.tools)}")
            same = json.dumps([name, args], ensure_ascii=False, sort_keys=True, default=str)
            tid, status, times = self.called.get(same, ("", "", 0))
            if status == OK or (status == INVALID and times >= 2):
                return self._refuse(call, actor, REPEATED, f"与 {tid} 的调用完全相同，没有执行；" + (f"直接引用 {tid}" if status == OK else "换一种查法"))
            target = f"{name}:{args.get('查询')}" if name == "run_query" else name
            if not self.ask.breaker.allow(target):
                return self._refuse(call, actor, PAUSED, "这项查询近期连续出错，暂停使用；说明这一项暂时查不到")
            step = self._open("tool", actor, name, {"call": call["id"], "args": args})
            real = restore_args(args, self.shown)
            self._step(actor, name, "running", args=real)
            ret, now = self._call(spec, real, target)
            text, tid, extra = self._returned(spec, ret, now)
            again = times + 1 if status == ret.get("状态") else 1
            self.called[same] = (tid, ret.get("状态", ""), again)
            self._close(step, "done", {"tid": tid, "status": ret.get("状态"), "text": text, "ran": True}, now.elements, began)
            self._step(actor, name, "done", ret=tid, **extra)
            return text

    def _refuse(self, call: dict, actor: str, status: str, said: str) -> str:
        """没有执行的调用：同样保存，恢复消息时每个调用都有返回。"""
        text = json.dumps({"状态": status, "说明": said}, ensure_ascii=False)
        began, step = self.ask.clock(), self._open("tool", actor, call["name"], {"call": call["id"], "args": call["args"]})
        self._close(step, "done", {"status": status, "text": text}, [], began)
        self._step(actor, call["name"], "done", refused=status)
        return text

    def _call(self, spec: ToolSpec, args: dict, target: str) -> tuple[dict, Call]:
        for attempt in (1, 2):
            now = Call(self)
            ret, failed = self._within(spec, args, now)
            if failed is None:
                self.ask.breaker.ok(target)
                return ret, now
            self.ask.breaker.fail(target)
            wait = self.ask.waits[0]
            if attempt == 2 or failed == TIMEOUT or self.ask.clock() + wait >= self.deadline or not self.ask.breaker.allow(target):
                return ret, now
            self.emit("retry", {"step": self.step, "source": TOOL, "kind": failed, "attempt": 1, "wait": round(wait, 1)})
            self._wait(wait)
        raise AssertionError

    def _returned(self, spec: ToolSpec, ret: dict, now: Call) -> tuple[str, str, dict]:
        """登记一次返回：可引用的项、卡片、推理图。返回（发给大模型的文字，返回编号，步骤事件的内容）。"""
        tid = f"t{len(self.returns) + 1}"
        self.returns[tid] = ret
        ok = ret.get("状态") == OK
        self._collect([ret.get("数据"), ret.get("候选")])
        if spec.card and ok:
            self._card(ret["数据"])
        now.elements = list(dict.fromkeys(now.elements))
        nodes, edges = self._grow(now.elements)
        self.uses.append((tid, spec.name, ok, now.elements))
        sent = self._coded(ret)
        named = [*(sent.get("数据") or {}), *(k for k in ("共", "已列出") if k in sent)]
        head = f"[{tid}]" + (" 可引用：" + "、".join(f"[[{tid}.{k}]]" for k in named) if named else "")
        return head + "\n" + json.dumps(sent, ensure_ascii=False), tid, {"nodes": nodes, "edges": edges}

    def _within(self, spec: ToolSpec, args: dict, call: Call) -> tuple[dict, str | None]:
        """执行一次，限时。线程停不下来，超时后它的结果和报告都不再采用；读库的由数据库的语句时限停下。"""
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
            return {"状态": FAILED, "说明": f"{spec.name} 超过 {self.ask.tool_timeout:g} 秒没有返回；缩小范围再试，或说明这次没有查到"}, TIMEOUT
        return (ret, None) if ex is None else ({"状态": FAILED, "说明": f"{spec.name} 出现故障，没有查到"}, BROKEN)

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
        used = {e for tid, tool, _, elements in self.uses if tid in cited or tool in SHOWN for e in elements}
        used |= {c["ref"] for c in self.citations if c["ok"] and c["ref"] in self.graph_nodes}
        return {"nodes": [{**n, "used": n["id"] in used} for n in self.graph_nodes.values()], "edges": self.graph_edges}

    def _used(self) -> bool:
        """回答用到了正常的返回：引用了它，或由它生成了卡片、选择、组件。"""
        cited = {c["ref"].split(".")[0] for c in self.citations if c["ok"]} | {p["return"] for p in self.parts if p["type"] == "card"}
        return any(ok and (tid in cited or tool in SHOWN) for tid, tool, ok, _ in self.uses)

    def _blank(self) -> bool:
        """回答引用的业务取值全是“未填写”：查到了对象，但要答的那一项没有数据。条数和名称不算取值。"""
        if any(p["type"] != "text" for p in self.parts):
            return False
        found = [r.get("value") for p in self.parts for r in p["refs"] if r["ok"] and r["ref"].split(".")[-1] not in LABELS]
        return bool(found) and all(v == UNFILLED for v in found)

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
        if part["type"] == "component":  # 下一问带上改过的筛选时，用编号指明是哪一个组件
            part["id"] = f"k{sum(p['type'] == 'component' for p in self.parts) + 1}"
        self._fresh()
        self.parts.append(part)
        self.emit(part["type"], part)

    def _card(self, data: dict) -> None:
        cid = f"c{sum(p['type'] == 'card' for p in self.parts) + 1}"
        category, metric = data["结果类别"], data["编号"]
        card = {"type": "card", "card": cid, "category": category, "metric": metric, "object": {"类型": data.get("对象类型"), "假设": True},
                "value": data["结果"], "name": data.get("名称"), "basis": {k: v for k, v in data.items() if k not in ("编号", "名称", "结果类别", "对象类型", "结果") and v not in (None, [], "")},
                "return": f"t{len(self.returns)}"}
        self._fresh()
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

    # ---------- 思考内容 ----------

    def _think(self, chunk: str) -> None:
        """按句推送：代号不会被拆在两次推送中。"""
        self.thought += chunk
        self._thought_out(max(self.thought.rfind(x) for x in SENTENCE) + 1)

    def _thought_out(self, end: int) -> None:
        """at：从这一步思考内容的第几个字开始；重复收到或重试时，页面从这里覆盖。"""
        if end > self.thought_sent:
            before, now = (restore(self.thought[:n], self.shown) for n in (self.thought_sent, end))
            self.emit("thinking", {"step": self.step, "at": len(before), "text": now[len(before):]})
            self.thought_sent = end

    def _thinking(self) -> dict | None:
        return {"thinking": self.mask(self.thought)} if self.thought else None

    # ---------- 文字 ----------

    def _fresh(self) -> None:
        """新的输出到达：去掉失败的那次留下的文字。"""
        if self.stale is None:
            return
        n, self.unsupported, cited, self.unbacked = self.stale
        self.stale = None
        if len(self.parts) > n or self.leftover:
            del self.parts[n:]
            del self.citations[cited:]
            self.leftover = False
            self.emit("reset", {"parts": n})

    def _text(self, chunk: str) -> None:
        self.buffer += chunk
        while "\n\n" in self.buffer:
            para, self.buffer = self.buffer.split("\n\n", 1)
            self._paragraph(para)

    def _paragraph(self, text: str) -> None:
        if not text.strip():
            return
        self._fresh()
        r = resolve(restore(text.strip(), self.shown), self.returns, self.focus_map, lambda ids: {
            i: d["name"] for i, d in self.describe(ids).items()})
        self.unsupported += r["unsupported"]
        self.citations += [{"ref": x["ref"], "ok": x["ok"]} for x in r["refs"]]
        self._mark_values(r)
        part = {"type": "text", "para": sum(p["type"] == "text" for p in self.parts) + 1, "markdown": r["markdown"],
                "refs": r["refs"]}
        self.parts.append(part)
        self.emit("text", part)

    def _mark_values(self, r: dict) -> None:
        """没有写成引用的日期、金额和带单位的数：这一问的返回、当前对象和问题中都没有的，在后面标“无依据”。单独计数，不计入越界。"""
        if self.known[0] != len(self.returns):
            self.known = (len(self.returns), Known(json.dumps(x, ensure_ascii=False, default=str) for x in (self.question, self.focus, *self.returns.values())))
        for value, (_, end) in reversed(self.known[1].missing(r["markdown"])):
            n = len(r["refs"]) + 1
            r["markdown"] = f"{r['markdown'][:end]}[[{n}]]{r['markdown'][end:]}"
            r["refs"].append({"n": n, "ref": value, "ok": False, "source": "value", "value": None})
            self.unbacked += 1

    # ---------- 执行 ----------

    def execute(self) -> None:
        failure: dict | None = None
        status = "completed"
        try:
            prompt = self.mask(self.ask.system_prompt or RULES)
            definitions = self.ask.definitions()
            try:
                self._go(prompt, definitions)
            except Changed:  # 数据、权限或模型版本变了：从头回答，前一次运行保留
                self._rerun("数据已变化")
                self._go(prompt, definitions)
        except Stopped:
            status = "stopped"
        except Exception as ex:  # noqa: BLE001 —— 已发出的保留，写明停在哪一步和原因
            status, failure = ("stopped", None) if self.stop_flag.is_set() else ("failed", self._failure(ex))
        self._finish(status, failure)

    def _failure(self, ex: Exception) -> dict:
        """原因只写来源和种类：错误的说明可能复述请求内容，不保存。"""
        source, kind = SELF, type(ex).__name__
        if isinstance(ex, Failed):
            source, kind = MODEL, ex.fault.kind
            if kind in faults.NOTIFY:
                log.error("大模型服务需要处理：%s", ex.fault)
        elif isinstance(ex, Expired):
            source, kind = MODEL, "时间用完"
        elif isinstance(ex, OverLimit):
            kind = "超过每问的步数上限"
        else:
            where = "".join(traceback.format_list(traceback.extract_tb(ex.__traceback__)))
            log.error("这一问失败：%s %s\n%s", self.message_id, kind, where)
        actions = ACTIONS.get(kind, [RESUME, RERUN])
        return {"step": self.current, "at": self.step, "tried": self.tried if source == MODEL else 0, "source": source, "kind": kind, "actions": actions if self.complete else [a for a in actions if a != RESUME]}

    def _go(self, prompt: str, definitions: list[dict]) -> None:
        from langchain.agents import create_agent
        from langchain.agents.middleware import AgentMiddleware
        from langchain_core.language_models.fake_chat_models import FakeListChatModel  # 只占位：请求都由 Steps 发出
        from langchain_core.messages import HumanMessage, ToolMessage
        from langchain_core.tools import StructuredTool
        run = self

        class Steps(AgentMiddleware):
            def wrap_model_call(self, request, handler):
                return run._ask_model([request.system_message, *request.messages], definitions)

            def wrap_tool_call(self, request, handler):
                return ToolMessage(run._run_tool(dict(request.tool_call)), tool_call_id=request.tool_call["id"], name=request.tool_call["name"])

        if not self.resume:
            self._shorter("before")
        msgs = self.asked.prefix()
        self.given = len(msgs)
        msgs.append(HumanMessage(self.asked.question))
        self._coded([self.question, self.focus])  # 提问人自己写的名称，回答中照样显示
        if self.resume:
            msgs += self._replay(prompt, definitions)
        else:
            self.record.begin(self.message_id, self.actor, self.mask({"question": self.question, "focus": self.focus}), self.version, prompt,
                              definitions, self._llm(), self.asked.compaction and self.asked.compaction[0], self.recheck_of)
        # 工具只在 wrap_tool_call 中执行；这里登记名称和定义，供框架分派
        tools = [StructuredTool.from_function(func=lambda **_: "", name=t.name, description=t.description, args_schema=t.params) for t in self.ask.tools]
        agent = create_agent(self.ask.model or FakeListChatModel(responses=[]), tools=tools, system_prompt=prompt, middleware=[Steps()])
        agent.invoke({"messages": msgs}, config={"max_concurrency": 1, "recursion_limit": 4 * self.ask.max_steps + 50})  # type: ignore[arg-type]

    def _llm(self) -> str | None:
        return getattr(self.chat, "name", None)

    def _replay(self, prompt: str, definitions: list[dict]) -> list:
        """由保存的步骤恢复消息：重做查询，与保存的返回不同时抛出 Changed；中断时还没有返回的工具调用在这里执行。"""
        from langchain_core.messages import AIMessage, ToolMessage
        with psycopg.connect(self.db_url) as c:
            row = c.execute("SELECT prompt_id, llm, resumable, coalesce(duration_ms, 0), (detail->>'first_ms')::int FROM run WHERE id = %s", (self.run_id,)).fetchone()
            last = c.execute("SELECT l.request_hash FROM llm_call l JOIN run_step s ON s.id = l.step_id WHERE l.run_id = %s AND s.status <> 'done' ORDER BY l.at DESC LIMIT 1", (self.run_id,)).fetchone()
            rows = c.execute("SELECT kind, name, input, output, status, elements FROM run_step WHERE run_id = %s ORDER BY seq", (self.run_id,)).fetchall()
        if row is None or not row[2] or row[:2] != (record.prompt_id(prompt, definitions), self._llm()):
            raise Changed()
        self.spent, self.first_ms = row[3:]
        self.record.reopen()
        out: list = []
        owed: dict[str, dict] = {}  # 已要求、还没有返回的工具调用
        self.replaying = True
        try:
            for kind, name, input, output, status, _ in rows:
                if status != "done":
                    break
                self.step += 1
                if kind == "model":
                    for para in output["content"].split("\n\n"):
                        self._paragraph(para)
                    calls = [{**x, "type": "tool_call"} for x in output["calls"]]
                    out.append(AIMessage(content=output["content"], tool_calls=calls))
                    owed = {x["id"]: x for x in calls}
                    continue
                if output.get("ran"):
                    self._check()
                    spec = self.tools[name]
                    ret, now = self._call(spec, restore_args(input["args"], self.shown), name)
                    text, tid, _ = self._returned(spec, ret, now)
                    if text != output["text"]:
                        raise Changed()
                    self.called[json.dumps([name, input["args"]], ensure_ascii=False, sort_keys=True, default=str)] = (tid, ret.get("状态", ""), 1)
                out.append(ToolMessage(output["text"], tool_call_id=input["call"], name=name))
                owed.pop(input["call"], None)
        finally:
            self.replaying = False
        self.done_before, self.started = self.step, self.ask.clock()
        self.deadline = self.started + self.ask.total  # 重新计算步数和总时间
        self._replace(len(self.parts))
        self.emit("resume", {"parts": self.parts, "steps": self.step})
        self.expect = last[0] if last and not owed else None
        for x in owed.values():
            out.append(ToolMessage(self._run_tool(x), tool_call_id=x["id"], name=x["name"]))
        return out

    def _rerun(self, why: str) -> None:
        """改为重新回答：建立新的运行。"""
        self.resume = False
        with psycopg.connect(self.db_url) as c, c.transaction():
            record.abandon(c, self.run_id)
            self.run_id = str(uuid.uuid4())
            c.execute("UPDATE conversation_message SET run_id = %s, model_version = %s WHERE id = %s", (self.run_id, self.version, self.message_id))
        self._clear()
        self._replace(0)
        self.emit("restart", {"reason": why, "run_id": self.run_id})

    # ---------- 结束 ----------

    def _store(self, status: str, failure: dict | None, parts: list, detail: dict) -> None:
        # 工具返回带着业务表的原值（日期、UUID、小数），存之前都转成 JSON 能表示的
        plain = lambda v: json.loads(json.dumps(v, ensure_ascii=False, default=str))  # noqa: E731
        failed = failure and f"{failure['step']}：{failure['kind']}"
        detail = {**detail, "status": status, "failed_step": failed, "failure": failure, "first_ms": self.first_ms, "question": self.question, "focus": self.focus}
        ms = int((self.ask.clock() - self.started) * 1000)
        answered = self.mask(ctx.answer_text(plain(parts), status == "stopped")) if status != "failed" else None
        with psycopg.connect(self.db_url) as c, c.transaction():
            c.execute("UPDATE conversation_message SET status = %s, parts = %s, failed_step = %s, failure = %s, run_id = %s, sent_question = %s, sent_answer = %s,"
                      " finished_at = now() WHERE id = %s", (status, Jsonb(plain(parts)), failed, failure and Jsonb(failure), self.run_id, self.asked.question,
                                                            answered, self.message_id))
            record.close(c, self.run_id, status != "failed", self.mask(plain(detail)), ms, bool(failure and RESUME in failure["actions"]), self._used(), self._blank())

    def _finish(self, status: str, failure: dict | None) -> None:
        """保存并结束。存不下时记为失败、不带回答再存一次；无论如何都发结束事件，不让这一问停在“生成中”。"""
        try:
            self._store(status, failure, self.parts, {"citations": self.citations, "unsupported": self.unsupported, "unbacked": self.unbacked, "graph": self._graph(),
                                                     "limited": self.refused_at is not None, "parts": self.parts})
        except Exception as ex:  # noqa: BLE001
            log.error("问 AI 的回答没有存下：%s %s", self.message_id, type(ex).__name__)
            status, failure = "failed", {"step": "保存回答", "source": SELF, "kind": type(ex).__name__, "actions": [RERUN]}
            try:
                self._store(status, failure, [], {"parts": []})
            except Exception as again:  # noqa: BLE001 —— 数据库连不上：消息留待重启时标为失败
                log.error("失败状态也没有存下：%s %s", self.message_id, type(again).__name__)
        end = {"run_id": self.run_id, "status": status}
        if failure:
            end |= {"failed_step": f"{failure['step']}：{failure['kind']}", "failure": failure}
        self.emit("end", end)
        with self.cond:
            self.finished = True
            self.cond.notify_all()


def new_ids() -> tuple[str, str]:
    return str(uuid.uuid4()), str(uuid.uuid4())
