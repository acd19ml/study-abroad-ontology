"""agent 运行时：一次提问 = 大模型按需调用 6 个查询工具，给出带依据的回答，并写一条运行记录。

读模型运行的代码（ADR 0003 第 1 节）：系统提示词的骨架是通用的，“是谁、给谁用、举什么例子”在加载时从模型取。
大模型接口为 OpenAI 兼容的 /chat/completions，配置读环境变量 AGENT_*，没有时用 evals/baseline/.env 的 BASELINE_*。
调用大模型用流式，过程事件（思考、正文片段、工具调用与结果）经 emit 推给页面。
AGENT_FAKE=1 时不调用大模型，按固定步骤调用工具并拼出回答，用于测试和页面开发，不花钱。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from semantic import M, ROOT, ids_in
from instances import I
from tools import call, openai_tools

RUNS = ROOT / "var/runs"
FEEDBACK = ROOT / "var/feedback.jsonl"
ENV_FILES = [ROOT / "var/.env", ROOT / "evals/baseline/.env"]
MAX_CALLS = 15
MAX_RESULT = 14000


# ---------- 配置 ----------

def _load_env():
    for p in ENV_FILES:
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _price(v) -> float:
    m = re.search(r"\d+(?:\.\d+)?", str(v or ""))
    return float(m.group()) if m else 0.0


class Endpoint:
    def __init__(self):
        _load_env()
        g = lambda k: os.environ.get(f"AGENT_{k}") or os.environ.get(f"BASELINE_{k}") or ""
        self.base_url, self.api_key, self.model = g("BASE_URL").rstrip("/"), g("API_KEY"), g("MODEL")
        self.price_in, self.price_out = _price(g("PRICE_IN")), _price(g("PRICE_OUT"))
        self.fake = os.environ.get("AGENT_FAKE") == "1"
        if self.fake:
            self.model = "fake"

    def cost(self, usage: dict) -> float:
        return (usage.get("prompt_tokens", 0) * self.price_in + usage.get("completion_tokens", 0) * self.price_out) / 1e6


# ---------- 系统提示词：骨架通用，内容取自模型 ----------

def system_prompt(focus: dict | None = None) -> str:
    ctx = next((e for i, e in sorted(M.el.items()) if M.kind[i] == "限界上下文"), {})
    roles = {i: e for i, e in M.el.items() if M.kind[i] == "角色"}
    acts = [e for i, e in M.el.items() if M.kind[i] == "业务活动"]
    users = sorted({roles[a["role"]]["name"] for a in acts if a.get("role") in roles and roles[a["role"]].get("kind") == "human"})
    facts = [e["name"] for i, e in sorted(M.el.items()) if M.kind[i] == "业务事实"][:2]
    objs = [e["name"] for i, e in sorted(M.el.items()) if M.kind[i] == "业务对象"][:2]
    me = next((e["name"] for e in roles.values() if e.get("kind") == "agent"), "助手")
    return f"""你是“{ctx.get('name', '业务')}”业务系统中的{me}，使用者是{'、'.join(users) or '业务人员'}。
你看不到业务文档，业务知识都在“业务语义模型”里，只能通过工具查询。不要用常识补全业务规则。
{data_part(objs, focus)}

推荐的查询步骤（按需要取舍，简单问题不必走全）：
1. search 定位：用问题里的业务说法找元素；换几种说法还找不到，用 browse 从业务能力往下找。
2. get 读取元素全文和出处；需要相关元素时用 explore（影响分析用 direction=in 查“谁引用了它”）。
3. 涉及“能不能做、该不该拦”时，用 check_action 让系统判定；把问题中的情境按“对象名.成员名”传入，返回“需要补充信息”时按问题补齐再判定。
4. 涉及业务事实的取值（如{'、'.join(facts)}）时，用 compute_fact 按口径计算，不要自己算。

必须遵守：
- 结论只能来自工具返回的内容；每个结论都要能对应到查到的元素编号和出处（元素上标注的需求编号）。
- “能不能做”的结论必须来自 check_action 的判定，不能自己判断；判定为“拒绝”或“转人工”的，照此回答并说明命中的规则。
- 遇到决策场景（有多个方案），只列出方案、适用条件和由谁选定，不替人选择。
- 模型里查不到的，说明业务知识尚未覆盖或尚未定义；落在业务能力边界之外的，说明不提供。
- 使用者要求你执行操作时，你只能判定能不能执行，不能实际执行；不允许的，拒绝并说明原因。

最终回答格式：
结论：一句话给出明确结论。
说明：列出得出结论所需的要点。
依据：列出所依据的模型元素编号，以及元素上标注的出处编号。"""


def data_part(objs: list[str], focus: dict | None) -> str:
    """业务数据与对话焦点（US-1805，Q-135）。"""
    if not I.available():
        return f"系统中没有{'、'.join(objs)}等实例数据可查。"
    s = ("业务数据（如具体的" + "、".join(objs) + "）用 list_instances、get_instance 读取；业务事实的取值以 get_instance 按口径算出的为准。\n"
         "问题中的指代（这、他、这一稿）按对话焦点和模型中的对象关系落到实例：唯一时直接使用，并在回答中写明“指的是……”；"
         "有多个候选时调用 offer_choices 给出选择组件，不用文字反问；没有时说明找不到；不猜。")
    if focus:
        b = I.briefs(focus.get("object", ""), [focus.get("id", "")])
        if b:
            s += f"\n当前对话焦点：{b[0]['对象']}“{b[0]['标识']}”（{b[0]['对象编号']}，id {b[0]['id']}）。"
    return s


# ---------- 大模型调用 ----------

def _chat_stream(ep: Endpoint, messages, tools, emit, timeout=1800, retries=3):
    """流式调用：边收边经 emit 推送思考（reasoning_content 或 <think> 标签内的文字）和正文片段，
    最后返回拼好的消息和用量。已经推送过内容后出错不再重试，免得页面上内容重复。"""
    # 不设输出上限：推理模型会把上限用在思考上（Q-156）
    body = {"model": ep.model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}}
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(f"{ep.base_url}/chat/completions", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {ep.api_key}"})
    last = None
    for attempt in range(retries + 1):
        sent = False
        try:
            content, calls, usage, in_think = "", {}, {}, False
            with urllib.request.urlopen(req, timeout=timeout) as r:
                for raw in r:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    usage = chunk.get("usage") or usage
                    for ch in chunk.get("choices") or []:
                        d = ch.get("delta") or {}
                        if d.get("reasoning_content"):
                            sent = True
                            emit({"type": "thinking", "text": d["reasoning_content"]})
                        piece = d.get("content") or ""
                        while piece:  # 有的模型把思考放在正文的 <think>…</think> 里
                            tag = "</think>" if in_think else "<think>"
                            head, found, piece = piece.partition(tag)
                            if head:
                                sent = True
                                if in_think:
                                    emit({"type": "thinking", "text": head})
                                else:
                                    content += head
                                    emit({"type": "text", "text": head})
                            if found:
                                in_think = not in_think
                        for tc in d.get("tool_calls") or []:
                            c = calls.setdefault(tc.get("index", 0), {"id": "", "function": {"name": "", "arguments": ""}})
                            c["id"] = tc.get("id") or c["id"]
                            f = tc.get("function") or {}
                            c["function"]["name"] += f.get("name") or ""
                            c["function"]["arguments"] += f.get("arguments") or ""
            msg = {"content": content}
            if calls:
                msg["tool_calls"] = [{"id": c["id"] or f"call{i}", "type": "function", "function": c["function"]}
                                     for i, c in sorted(calls.items())]
            return msg, usage
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}"
            if e.code < 500 and e.code != 429:
                break
        except Exception as e:  # 网络错误等，没推送过内容时重试
            last = f"{type(e).__name__}: {e}"
        if sent:
            break
        time.sleep(min(30, 2 ** attempt * 3))
    raise RuntimeError(last)


def _fake_stream(question, messages, emit):
    """测试模式的流式：按固定步骤给出思考、工具调用和逐段输出的回答。"""
    msg, usage = _fake_chat(question, messages)
    emit({"type": "thinking", "text": "（测试模式）先在模型中查找相关元素，再读取第一个结果。"})
    text = msg.get("content") or ""
    for i in range(0, len(text), 8):
        time.sleep(0.03)
        emit({"type": "text", "text": text[i:i + 8]})
    return msg, usage


def _fake_chat(question, messages):
    """不调用大模型：先 search，再 get 第一个结果，然后拼出回答。"""
    tool_msgs = [m for m in messages if m["role"] == "tool"]
    if not tool_msgs:
        return {"tool_calls": [{"id": "f1", "function": {"name": "search", "arguments": json.dumps({"query": question}, ensure_ascii=False)}}]}, {}
    if len(tool_msgs) == 1:
        first = (json.loads(tool_msgs[0]["content"]).get("结果") or [{}])[0].get("id")
        if first:
            return {"tool_calls": [{"id": "f2", "function": {"name": "get", "arguments": json.dumps({"id": first})}}]}, {}
    got = json.loads(tool_msgs[-1]["content"])
    gist = next((str(v) for k, v in got.items() if k not in ("模型版本", "id", "类型", "所属", "name", "status")), "")
    return {"content": f"结论：（测试模式，未调用大模型）找到“{got.get('name', '')}”。\n说明：\n- {gist[:120]}\n"
                       f"依据：{got.get('id', '')}"}, {}


# ---------- 一次提问 ----------

def ask(question: str, focus: dict | None = None, emit=None) -> dict:
    """一次提问。emit(event) 收到过程中的事件（思考、正文片段、工具调用、工具结果），供页面流式显示；不给时不推送。"""
    emit = emit or (lambda e: None)
    ep = Endpoint()
    if not ep.fake and not (ep.base_url and ep.api_key and ep.model):
        raise RuntimeError("没有配置大模型接口（AGENT_* 或 evals/baseline/.env 的 BASELINE_*）")
    run_id, t0 = uuid.uuid4().hex[:12], time.time()
    msgs = [{"role": "system", "content": system_prompt(focus)}, {"role": "user", "content": question}]
    choices: list[dict] = []
    tools, trace, usage_tot, calls, text = openai_tools(), [], {"prompt_tokens": 0, "completion_tokens": 0}, 0, ""
    for _ in range(MAX_CALLS + 2):
        forced = calls >= MAX_CALLS
        if forced:
            msgs.append({"role": "user", "content": "工具调用已达上限，请根据已查到的内容给出最终回答。"})
        emit({"type": "step", "n": len(trace)})
        msg, usage = (_fake_stream(question, msgs, emit) if ep.fake
                      else _chat_stream(ep, msgs, None if forced else tools, emit))
        for k in usage_tot:
            usage_tot[k] += usage.get(k, 0)
        tcs = msg.get("tool_calls") or []
        if not tcs or forced:
            text = msg.get("content") or ""
            break
        msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": tcs})
        for tc in tcs:
            calls += 1
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
                res = call(name, args)
            except json.JSONDecodeError as e:
                args, res = {}, json.dumps({"错误": f"参数不是合法 JSON：{e}"}, ensure_ascii=False)
            if len(res) > MAX_RESULT:
                res = res[:MAX_RESULT] + "\n…（结果过长已截断，请缩小查询范围）"
            emit({"type": "tool_call", "id": tc["id"], "name": name, "args": args})
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": res})
            trace.append({"tool": name, "args": args, "ids": ids_in(res)})
            emit({"type": "tool_result", "id": tc["id"], "name": name, "result": res[:4000], "chars": len(res),
                  "ids": ids_in(res)[:20]})
            if name == "offer_choices" and isinstance(args, dict):
                choices = I.briefs(args.get("object", ""), args.get("ids") or [])
                note = args.get("note") or ""
                choices = [c | {"说明": note} for c in choices]
    record = {"run_id": run_id, "time": dt.datetime.now().isoformat(timespec="seconds"), "model_version": M.version,
              "llm": ep.model, "question": question, "focus": focus, "choices": choices, "tool_calls": trace, "answer": text,
              "cited": [i for i in ids_in(text) if i in M.el], "seconds": round(time.time() - t0, 1),
              "usage": usage_tot, "cost": round(ep.cost(usage_tot), 4)}
    _append(RUNS / f"{record['time'][:10]}.jsonl", record)
    return record


def feedback(run_id: str, note: str = "", by: str = "") -> dict:
    """“答错了”：只记录，不改模型；由起草 agent 定期归因（docs/design/architecture.md 第 3 节）。"""
    rec = {"run_id": run_id, "time": dt.datetime.now().isoformat(timespec="seconds"), "by": by, "note": note}
    _append(FEEDBACK, rec)
    return rec


def _append(path: Path, rec: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
