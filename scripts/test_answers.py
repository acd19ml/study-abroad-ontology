"""测试环境的问 AI 与观测台数据（scripts/test_answers.yaml）：scripts/env test answers 执行。

正常的回答经页面用的接口向真模型提问。失败的回答：在本进程内按正式服务的方式组装一个服务，大模型地址指向 Stub，数据写进测试库。
每人每分钟的提问次数仍受限制，超过时等待后再问。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import psycopg
import yaml

from server import environment

DATA = Path(__file__).with_name("test_answers.yaml")
ASKER, OPERATOR = "trial", "owner"
ERRORS = {"limited": (429, "Rate limit reached"), "server": (500, "Internal error"), "refused": (400, "Content Exists Risk"),
          "request": (400, "Invalid request"), "too_long": (400, "This model's maximum context length is exceeded"),
          "paused": (503, "Service unavailable"), "quota": (402, "Insufficient Balance"), "key": (401, "Authentication Fails")}
SILENCE = {"silent": "5"}  # 这一种等不到回应，缩短等待


class Stub(BaseHTTPRequestHandler):
    """假的大模型服务：地址的第一段是怎样回应。"""

    def log_message(self, format, *args):
        pass

    def _chunk(self, delta: dict, finish: str | None = None) -> None:
        self._line("data: " + json.dumps({"id": "stub", "object": "chat.completion.chunk", "created": 0, "model": "stub",
                                          "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}, ensure_ascii=False))

    def _line(self, text: str) -> None:
        self.wfile.write((text + "\n\n").encode())
        self.wfile.flush()

    def _open(self) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

    def _call(self, n: int) -> None:
        """要求查询一次。"""
        self._open()
        self._chunk({"role": "assistant", "tool_calls": [{"index": 0, "id": f"c{n}", "type": "function", "function": {
            "name": "search_definition", "arguments": json.dumps({"关键词": f"申请 {n}"}, ensure_ascii=False)}}]})
        self._chunk({}, "tool_calls")
        self._line("data: [DONE]")

    def do_POST(self):
        case = self.path.split("/")[1]
        sent = json.loads(self.rfile.read(int(self.headers["content-length"])))["messages"]
        looked = sum(m["role"] == "tool" for m in sent)
        self.close_connection = True
        if case == "later":
            if not looked:
                return self._call(0)
            case = "server"
        if case == "endless":
            return self._call(looked)
        if case in ERRORS:
            status, said = ERRORS[case]
            body = json.dumps({"error": {"message": said}}).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif case == "silent":
            time.sleep(8)
        elif case == "slow":
            self._open()
            try:
                for _ in range(300):
                    self._line(": keep-alive")
                    time.sleep(1)
            except OSError:  # 对方不再等
                pass
        elif case in ("cut", "invalid"):
            self._open()
            self._chunk({"role": "assistant", "content": "我先看一下这位学生的背景事实。"})
            if case == "invalid":
                self._line("data: {不是 JSON")
        # unreachable：不回应就断开


def ask(http, cid: str, question: str, focus=None, stop: bool = False) -> str:
    """提问并读到结束，返回最后的状态。stop：开始输出后停止。"""
    for _ in range(8):
        with http.stream("POST", f"/api/conversations/{cid}/messages", timeout=400,
                         json={"question": question, "focus": focus, "idempotency_key": str(uuid.uuid4())}) as r:
            if r.status_code == 429:
                time.sleep(10)
                continue
            if r.status_code != 200:
                raise SystemExit(f"提问没有成功：{r.status_code} {r.read().decode()[:200]}")
            kind, status = "", ""
            for line in r.iter_lines():
                if line.startswith("event: "):
                    kind = line[7:]
                elif line.startswith("data: ") and kind == "end":
                    status = json.loads(line[6:])["status"]
                elif stop and line.startswith("data: ") and kind == "text":
                    mid = http.get(f"/api/conversations/{cid}/messages").json()["messages"][-1]["id"]
                    http.post(f"/api/conversations/{cid}/messages/{mid}/stop").raise_for_status()
                    stop = False
            return status
    raise SystemExit(f"一直超过提问次数：{question}")


def conversation(http, focus=None) -> str:
    r = http.post("/api/conversations", json={"focus": focus})
    r.raise_for_status()
    return r.json()["id"]


def login(http, name: str, password: str):
    http.post("/api/session", json={"login": name, "password": password}).raise_for_status()
    return http


def assembled(env: dict, password: str, **llm: str):
    """按正式服务的方式在本进程内组装一个服务，只有大模型的配置不同；已经登录。"""
    from fastapi.testclient import TestClient

    from server.main import create_app
    os.environ.update(env | llm)
    return login(TestClient(create_app(environment=environment.ready()), headers={"origin": env["APP_ORIGINS"].split(",")[0]}), ASKER, password)


def focus_of(db, about: dict) -> list[dict]:
    row = db.execute("SELECT a.id::text, s.name || ' · ' || h.school_name || ' · ' || p.program_name || ' · ' || a.season FROM application a JOIN student s ON s.id = a.student_id"
                     " JOIN program p ON p.id = a.program_id JOIN school h ON h.id = p.school_id WHERE s.name = %s AND p.program_name = %s",
                     (about["student"], about["program"])).fetchone()
    return [{"id": row[0], "名称": row[1], "类型": "申请"}]


def run(env: dict, accounts: Path) -> None:
    if environment.check(env) != environment.TEST:
        sys.exit("只能录入测试环境")
    data = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    passwords = {x.split()[0]: x.split()[1] for x in accounts.read_text().splitlines()}
    password = passwords[ASKER]

    def client(name: str):
        return login(httpx.Client(base_url=f"http://127.0.0.1:{env['API_PORT']}", headers={"origin": env["APP_ORIGINS"].split(",")[0]}, timeout=60), name, passwords[name])
    http = client(ASKER)
    with psycopg.connect(env["DATABASE_URL"], autocommit=True) as db:
        asked = {q for (q,) in db.execute("SELECT question FROM conversation_message")}

        def told(question: str, status: str) -> None:
            print(f"{status:<10} {question}", flush=True)
        for x in data["asked"]:
            if x["ask"][0] in asked:
                continue
            focus = focus_of(db, x["about"]) if "about" in x else None
            cid = conversation(http, focus)
            for question in x["ask"]:
                told(question, ask(http, cid, question, focus, x.get("stop", False)))
            if x.get("hide"):
                http.delete(f"/api/conversations/{cid}").raise_for_status()
        more = data["compacted"]
        if more["ask"][0] not in asked:
            cid = conversation(http)
            for question in more["ask"][:-1]:
                told(question, ask(http, cid, question))
            told(more["ask"][-1], ask(assembled(env, password, LLM_CONTEXT=str(more["context"])), cid, more["ask"][-1]))
        if not db.execute("SELECT 1 FROM run_attribution WHERE fixed_at IS NOT NULL").fetchone():  # 最后一步是标为已改正
            judge(db, http, client(OPERATOR), data["judged"])
        left = [x for x in data["failed"] if x["ask"] not in asked]
        if left:
            fail(env, password, left, told)


def judge(db, asker, operator, said: dict) -> None:
    """提问人的反馈、运营的抽查和归因；归因和考题由后台起草，这里等起草完再确认。"""
    runs = dict(db.execute("SELECT question, run_id::text FROM conversation_message WHERE status = 'completed'"))

    def send(http, method: str, about: str, path: str, **body) -> None:
        r = http.request(method, f"/api/runs/{runs[about]}/{path}", json=body)
        if r.status_code != 200:
            raise SystemExit(f"{path} 没有成功：{about} {r.status_code} {r.text[:200]}")
    for question, note in said["wrong"].items():
        send(asker, "POST", question, "feedback", note=note)
    for question, x in said["spot"].items():
        send(operator, "POST", question, "evaluation", **x)
    wait(db, "SELECT 1 FROM task WHERE kind = 'draft_attribution' AND status IN ('pending', 'running')")
    for question, x in said["settled"].items():
        send(operator, "PUT", question, "attribution", **{k: x[k] for k in ("layer", "impact", "topic", "note") if k in x})
        if "exam" in x:
            send(operator, "PUT", question, "exam", settled=True, **x["exam"])
        if "same" in x:
            send(operator, "PUT", x["same"], "attribution", same_as=runs[question])
        if "fixed" in x:
            with operator.stream("POST", f"/api/runs/{runs[question]}/recheck", timeout=400) as r:
                r.read()
            wait(db, f"SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM run WHERE recheck_of = '{runs[question]}' AND outcome IS NOT NULL)")
            send(operator, "POST", question, "fix", fixed=True, change=x["fixed"])


def wait(db, busy: str) -> None:
    for _ in range(180):
        if not db.execute(busy).fetchone():
            return
        time.sleep(1)
    raise SystemExit("等了三分钟没有完成")


def fail(env: dict, password: str, cases: list[dict], told) -> None:
    stub = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    stub.daemon_threads = True
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    ready = []
    for x in cases:  # 每种各组装一个服务：连续失败的次数各算各的
        http = assembled(env, password, LLM_BASE_URL=f"http://127.0.0.1:{stub.server_port}/{x['case']}", LLM_API_KEY="stub", LLM_MODEL="stub",
                         LLM_SILENCE=SILENCE.get(x["case"], "30"))
        ready.append((x, http, conversation(http)))
    last = [r for r in ready if r[0]["case"] in ("quota", "key")]

    def one(r) -> None:
        x, http, cid = r
        if x["case"] == "paused":  # 先失败几次，之后的一问不再发送
            ask(http, cid, x["ask"])
        told(x["ask"], ask(http, cid, x["ask"]))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, [r for r in ready if r not in last]))
    for r in last:
        one(r)
    stub.shutdown()
