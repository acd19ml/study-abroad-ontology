"""会话变长后压缩较早的问答（ask-ai-compaction.md）。B 类，写 conversation_compaction。

流程在 Compactor：计量、选范围、写摘要、检查、保存；策略在 Policy：比例、提示词、版本。改策略不改流程，并把版本加 1。
原始问答不变，压缩只改变发给大模型的前文。用户的原话由程序保留，回答的要点由大模型归纳；业务数据不靠它保存，用到时重新查。
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

import psycopg

from server.ask_ai import context
from server.ask_ai.retry import COUNTED, Retries
from server.ask_ai.values import Known
from server.calendar_day import local
from server.llm.chat import Halt
from server.llm.faults import Failed
from server.observe import steps

log = logging.getLogger(__name__)

HEAD = """以下是本会话较早部分的整理，是背景，不是新的问题，不要回应它。
其中的日期、金额、状态是当时查到的，再次用到时必须重新查询。"""
OPEN, CLOSE = "<会话摘要>", "</会话摘要>"
ASKED, SUMMARY, TYPES = "# 较早的提问（原话）", "# 归纳", "# 对象类型说明"
NO_SUMMARY = "较早的回答未能归纳。"
PROMPT = """以上是用户与你的较早对话。请写一份归纳，供你以后继续回答时使用。
只输出归纳，不要调用工具，不要回答对话中的问题。

按以下标题写，没有内容的写“无”：

## 适用于整个会话的条件和要求
仍然有效的条件、偏好和范围。后来改过的，只写最新的。

## 各对象的结论
按对象分组。每条写明第几问、结论、依据的规则。
只适用于某个对象的条件写在该对象下，不要写到其他对象。

## 没有解决的问题
没有查到、没有答完，或用户说以后再看的。

要求：
- 只写对话中出现过的内容，不推测。
- 日期、金额、分数照对话中的写法写，并注明是当时查到的。
- 对话中如有 <会话摘要>，保留其中仍然成立的内容，与新的内容合并。
- 用户的原话由系统另外保存，不要逐条复述。"""


@dataclass(frozen=True)
class Policy:
    """比例都占大模型的上下文长度；初定值，发布验收时按实测调整。"""
    version: str = "1"
    background: float = 0.80  # 答完后开始压缩
    before: float = 0.90  # 先压缩再回答
    keep: float = 0.16  # 保留最近的问答
    asked: float = 0.05  # 较早提问的原文
    prompt: str = PROMPT
    headings: tuple[str, ...] = ("## 适用于整个会话的条件和要求", "## 各对象的结论", "## 没有解决的问题")


@dataclass(frozen=True)
class Turn:
    """一问和它的回答。tokens：在前文中占多少。"""
    seq: int
    question: str
    answer: str
    tokens: int


@dataclass(frozen=True)
class Past:
    """一次完成的压缩。"""
    id: str
    until: int
    message: str


@dataclass(frozen=True)
class State:
    all: list[Turn]  # 全部问答
    used: int  # 已用的 token
    current: "Past | None"  # 正在使用的压缩
    whole: "Past | None"  # 最近一次有归纳的压缩；与正在使用的不同时，要按原来的问答补上归纳

    def after(self, past: "Past | None") -> list[Turn]:
        return [t for t in self.all if past is None or t.seq > past.until]


class Late(Halt):
    """有人在等这次压缩，不能一直等下去。"""


class Busy(Exception):
    """这个会话正在压缩。"""


def mark_stale(conn) -> None:
    conn.execute("UPDATE conversation_compaction SET status = 'failed', fault = '服务重启', finished_at = now() WHERE status = 'running'")


def state(conn, cid: str, coded: Callable[[str], str]) -> State:
    """已用量取服务方返回的实际数：最近一问首次请求的输入加上它的回答；之后又压缩过的，减去被代替的部分。"""
    rows = conn.execute("SELECT m.seq, m.sent_question, m.sent_answer, m.run_id::text, r.compaction_id::text, m.question, m.focus, m.parts, m.status FROM conversation_message m LEFT JOIN run r ON r.id = m.run_id"
                        " WHERE m.conversation_id = %s AND m.status IN ('completed', 'stopped') ORDER BY m.seq", (cid,)).fetchall()
    usage = steps.context_tokens(conn, [r[3] for r in rows if r[3]])
    done = [(Past(*r[:3]), r[3]) for r in conn.execute("SELECT id::text, until_seq, message, summarized FROM conversation_compaction WHERE conversation_id = %s AND status = 'done'"
                                                       " ORDER BY started_at", (cid,))]
    past, now = {p.id: p for p, _ in done}, done[-1][0] if done else None
    turns, sizes = [], {}
    for k, (seq, q, a, rid, used_by, question, focus, parts, status) in enumerate(rows):
        q, a = context.sent(q, a, question, focus, parts, status, coded)
        size, mine = len(q) + len(a), usage.get(rid)
        if k + 1 < len(rows) and mine and (later := usage.get(rows[k + 1][3])) and rows[k + 1][4] == used_by and later[0] > mine[0]:
            size = later[0] - mine[0]  # 跨过一次压缩的不能相减，按 1 个字符 1 个 token 估算
        sizes[seq] = size
        turns.append(Turn(seq, q, a, size))
    used = 0
    if rows and (last := usage.get(rows[-1][3])):
        used = sum(last)
        if now and rows[-1][4] != now.id:
            old = past.get(rows[-1][4], Past("", 0, ""))
            used += len(now.message) - len(old.message) - sum(n for seq, n in sizes.items() if old.until < seq <= now.until)
    return State(turns, max(used, 0), now, next((p for p, summarized in reversed(done) if summarized), None))


def latest(conn, cid: str) -> tuple[str, int, str] | None:
    """最新一条完成的压缩：（编号，覆盖到第几问，压缩消息）。"""
    return conn.execute("SELECT id::text, until_seq, message FROM conversation_compaction WHERE conversation_id = %s AND status = 'done'"
                        " ORDER BY started_at DESC LIMIT 1", (cid,)).fetchone()


def select(turns: list[Turn], limit: float) -> list[Turn]:
    """要压缩的问答：从最后一问往前保留，直到超过 limit；最后一问总是保留。"""
    kept = total = 0
    for t in reversed(turns):
        if kept and total + t.tokens > limit:
            break
        kept, total = kept + 1, total + t.tokens
    return turns[:len(turns) - kept]


@dataclass
class Compactor:
    ask: Any  # runtime.Ask：大模型、工具定义、系统提示、上限
    db_url: str
    mask_of: Callable[[Any], Callable[[Any], Any]]  # 连接 -> 把名称换成代号
    policy: Policy = Policy()
    sleep: Callable[[float], None] = time.sleep
    longest: float = 120  # 秒：先压缩再回答时，最多等归纳这么久

    @property
    def limit(self) -> int | None:
        return self.ask.context

    def share(self, cid: str) -> float:
        """已用的比例；不知道上限时为 0，不压缩。"""
        if not self.limit:
            return 0.0
        with psycopg.connect(self.db_url) as c:
            return state(c, cid, self.mask_of(c)).used / self.limit

    def later(self, cid: str, actor: tuple, version: str) -> None:
        """一问完成后：达到触发点，或上次压缩没有归纳成功的，在后台压缩。不影响继续提问，失败了等下一问完成后再试。"""
        try:
            if self.limit and (self.share(cid) >= self.policy.background or self._unsummarized(cid)) and self.ask.breaker.allow("llm"):
                self.run(cid, "background", actor, version)
        except Busy:
            pass
        except Exception as ex:  # noqa: BLE001 —— 后台执行，不影响问答
            log.error("压缩没有完成：%s %s", cid, type(ex).__name__)

    def _unsummarized(self, cid: str) -> bool:
        with psycopg.connect(self.db_url) as c:
            row = c.execute("SELECT summarized FROM conversation_compaction WHERE conversation_id = %s AND status = 'done' ORDER BY started_at DESC LIMIT 1", (cid,)).fetchone()
        return row is not None and not row[0]

    def first(self, cid: str, trigger: str, actor: tuple, version: str, check: Callable[[], None]) -> bool:
        """先压缩再回答。归纳失败的，只用程序整理的部分，保证能继续提问。返回前文有没有变短。"""
        while True:
            try:
                return self.run(cid, trigger, actor, version, check)
            except Busy:  # 后台正在压缩：等它结束，再看还要不要
                self._until_idle(cid, check)
                if trigger == "before" and self.share(cid) < self.policy.before:
                    return True

    def _until_idle(self, cid: str, check: Callable[[], None]) -> None:
        with psycopg.connect(self.db_url, autocommit=True) as c:
            while c.execute("SELECT 1 FROM conversation_compaction WHERE conversation_id = %s AND status = 'running'", (cid,)).fetchone():
                check()
                self.sleep(0.2)

    def run(self, cid: str, trigger: str, actor: tuple, version: str, check: Callable[[], None] = lambda: None) -> bool:
        """压缩一次。没有可以压缩的问答时返回 False。"""
        with psycopg.connect(self.db_url) as c:
            coded = self.mask_of(c)
            now = state(c, cid, coded)
            base, old = now.current, select(now.after(now.current), (self.limit or 0) * self.policy.keep)
            if trigger == "background" and now.current and now.current != now.whole:  # 上次只有程序整理的部分：对同样的问答补上归纳
                base = now.whole
                old = [t for t in now.after(base) if t.seq <= now.current.until]
            if not old:
                return False
            until, kid, rid = old[-1].seq, str(uuid.uuid4()), str(uuid.uuid4())
            try:
                steps.background(c, rid, "compaction", actor, version, {"conversation": cid, "until": until, "trigger": trigger})
                c.execute("INSERT INTO conversation_compaction (id, conversation_id, until_seq, policy, status, trigger, tokens_before, run_id) VALUES (%s, %s, %s, %s, 'running', %s, %s, %s)",
                          (kid, cid, until, self.policy.version, trigger, now.used, rid))
            except psycopg.errors.UniqueViolation:
                raise Busy() from None
            if (done := latest(c, cid)) and done[0] != (now.current and now.current.id):  # 读取之后，另一次压缩刚刚完成
                raise Busy()
            asked, notes = self._asked(c, cid, until, coded), self._types(c, cid, until, coded)
        began, summary, fault = time.monotonic(), None, None
        replaced = sum(t.tokens for t in old) + len(base.message if base else "")
        saved = len(now.current.message) if now.current and base != now.current else replaced  # 前文因此减少多少
        try:
            def alive() -> None:
                check()
                if trigger != "background" and time.monotonic() - began > self.longest:
                    raise Late()
            try:
                summary, fault = self._summary(rid, base.message if base else None, old, alive)
            except Late:
                fault = "时间用完"
            message = self._message(asked, summary, notes)
            if summary and len(message) >= replaced:
                fault = "压缩后没有变短"
            if fault and trigger != "background":  # 必须先腾出空间：只用程序整理的部分
                summary, message = None, self._message(asked, None, notes)
        except BaseException as ex:
            self._finish(cid, kid, rid, None, False, 0, type(ex).__name__, began)
            raise
        ok = not fault or trigger != "background"
        after = max(now.used - saved + len(message), 0)
        self._finish(cid, kid, rid, message if ok else None, summary is not None, after, fault, began)
        if fault:
            log.warning("归纳没有完成：%s %s", cid, fault)
        return ok

    def _finish(self, cid, kid, rid, message: str | None, summarized: bool, after: int, fault: str | None, began: float) -> None:
        with psycopg.connect(self.db_url) as c, c.transaction():
            c.execute("UPDATE conversation_compaction SET status = %s, message = %s, summarized = %s, tokens_after = %s, fault = %s, finished_at = now() WHERE id = %s",
                      ("done" if message else "failed", message, summarized, after if message else None, fault, kid))
            steps.close(c, rid, fault is None, {"status": "failed" if fault else "completed", "failed_step": fault and f"归纳：{fault}"}, int((time.monotonic() - began) * 1000), False)

    # ---------- 程序整理的部分 ----------

    def _asked(self, conn, cid: str, until: int, coded) -> str:
        """用户的原话、当时的对象和系统判定；超过比例的去掉最早的。"""
        lines = []
        for seq, at, focus, narrowed, q, parts in conn.execute("SELECT seq, created_at, focus, filters, question, parts FROM conversation_message WHERE conversation_id = %s AND seq <= %s"
                                                     " AND status IN ('completed', 'stopped') ORDER BY seq", (cid, until)):
            about = "、".join(str(f.get("名称") or f.get("id")) for f in focus or [])
            judged = "；".join(context.card_text(p) for p in parts if p["type"] == "card")
            lines.append("｜".join(x for x in (f"第 {seq} 问", f"{local(at):%Y-%m-%d %H:%M}", about and f"对象：{about}", narrowed and context.filters_text(narrowed), " ".join(q.split()), judged and f"系统判定：{judged}") if x))
        lines, most, dropped = [coded(x) for x in lines], (self.limit or 0) * self.policy.asked, 0
        while len(lines) > 1 and sum(map(len, lines)) > most:
            lines.pop(0)
            dropped += 1
        return "\n".join(([f"更早的 {dropped} 问未列出"] if dropped else []) + lines)

    def _types(self, conn, cid: str, until: int, coded) -> str:
        """较早的问题后面附过的对象类型说明：那些问题不再发送，这里要补上。"""
        types = dict.fromkeys(t for (f,) in conn.execute("SELECT focus FROM conversation_message WHERE conversation_id = %s AND seq <= %s AND status IN ('completed', 'stopped') ORDER BY seq",
                                                         (cid, until)) for t in context.types_of(f))
        return coded("\n".join(x for t in types if (x := self.ask.describe_type(t))))

    @staticmethod
    def _message(asked: str, summary: str | None, notes: str) -> str:
        out = [HEAD, "", OPEN, ASKED, asked, "", SUMMARY, summary or NO_SUMMARY]
        return "\n".join([*out, *(["", TYPES, notes] if notes else []), CLOSE])

    # ---------- 归纳 ----------

    def _summary(self, rid: str, before: str | None, old: list[Turn], check) -> tuple[str | None, str | None]:
        """（归纳，失败的原因）。开头与以前发送的内容相同，大部分能命中缓存。"""
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
        messages: list = [SystemMessage(self.ask.system_prompt)] + ([HumanMessage(before)] if before else [])
        for t in old:
            messages += [HumanMessage(t.question), AIMessage(t.answer)]
        messages.append(HumanMessage(self.policy.prompt))
        chat, retries = self.ask.chat_for(rid), Retries(self.ask.waits, self.ask.longest_wait)
        while True:
            try:
                reply = chat.send(messages, self.ask.definitions(), lambda t: None, plan=retries.plan, check=lambda waiting: check(), attempt=retries.count + 1)
                self.ask.breaker.ok("llm")
                break
            except Failed as ex:
                if ex.fault.kind in COUNTED:
                    self.ask.breaker.fail("llm")
                if retries.wait is None:
                    return None, str(ex.fault)
                self.sleep(retries.wait)
        text = str(reply.content).strip()
        return (None, bad) if (bad := self.problem(text, reply.tool_calls, [str(m.content) for m in messages[1:-1]])) else (text, None)

    def problem(self, text: str, calls: list, sources: list[str]) -> str | None:
        """归纳哪里不合要求。"""
        if calls:
            return "没有写归纳，而是调用了工具"
        if lost := [h for h in self.policy.headings if h not in text]:
            return f"缺少标题：{lost[0].lstrip('# ')}"
        if Known(sources).missing(text):
            return "有对话中没有出现过的日期或数"
        return None


def spawn(fn: Callable[[], None], name: str) -> None:
    threading.Thread(target=fn, daemon=True, name=name).start()


def sections(message: str) -> dict:
    """压缩消息中给用户看的部分：较早的提问和归纳。"""
    body = message.split(OPEN, 1)[1].rsplit(CLOSE, 1)[0]
    asked, rest = body.split(ASKED, 1)[1].split("\n" + SUMMARY + "\n", 1)
    summary = rest.split("\n" + TYPES + "\n", 1)[0].strip()
    return {"asked": asked.strip().split("\n"), "summary": None if summary == NO_SUMMARY else summary}
