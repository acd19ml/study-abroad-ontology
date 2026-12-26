"""把 scripts/test_students.yaml 中的虚构学生录入测试环境（scripts/env test students）。

全部经页面用的接口录入，规则、权限、检查都照常执行；不直接写库。只对标明是测试环境的服务和数据库执行。
录完按投影列出：模型的哪些取值、哪些业务活动这批学生没有用到。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx
import psycopg
import yaml

from server import environment
from server.main import PROJECTION
from server.projection import Projection

DATA = Path(__file__).with_suffix(".yaml")
OBJECTS = ("学生", "背景事实", "背景原文", "申请", "清单项", "PS 版本")
IELTS = """FICTIONAL SAMPLE - NOT A REAL TEST REPORT FORM
IELTS Test Report Form            {module}
Candidate Number  000000     Centre Number  XX000
Test Date         {test}
Listening  {listening}    Reading  {reading}    Writing  {writing}    Speaking  {speaking}
Overall Band Score   {overall}
Date   {issue}        Test Report Form Number  {number}
This document was made up for the test environment. The person and the scores do not exist.
"""
used: set[str] = set()


class Client:
    """一位顾问的登录；call 按接口编号记下用过的业务活动。"""

    def __init__(self, base: str, origin: str, login: str, password: str):
        self.http = httpx.Client(base_url=base, headers={"origin": origin}, timeout=60)
        self.http.post("/api/session", json={"login": login, "password": password}).raise_for_status()

    def get(self, path: str):
        r = self.http.get(path)
        r.raise_for_status()
        return r.json()

    def call(self, activity: str, path: str, **body):
        r = self.http.post(path, json=body)
        if r.status_code != 200:
            raise SystemExit(f"{activity} 没有成功（{path}）：{r.status_code} {r.text[:300]}")
        used.add(activity)
        return r.json()

    def wait(self, task: str) -> None:
        for _ in range(120):
            t = self.get(f"/api/tasks/{task}")
            if t["status"] == "done":
                return
            if t["status"] == "failed":
                raise SystemExit(f"任务失败：{t['error']}")
            time.sleep(1)
        raise SystemExit("任务两分钟没有完成")


def add_student(c: Client, db, s: dict) -> None:
    sid = c.call("create_student", "/api/students", name=s["name"], study_status=s["study_status"],
                 distinction=s.get("distinction"),
                 **{k: s[k] for k in ("applicant_type", "surname_en", "given_name_en") if k in s})["written"]["student"][0]
    for f in s.get("facts", []):
        got = c.call("record_background_fact", f"/api/students/{sid}/background-facts", **{k: v for k, v in f.items() if k != "correction"})
        if f.get("correction"):
            c.call("correct_background_fact", f"/api/background-facts/{got['written']['background_fact'][0]}/corrections", content=f["correction"])
    if s.get("ielts"):
        up = c.http.post("/api/files", params={"name": "雅思成绩单（虚构）.txt"}, content=IELTS.format(**s["ielts"]).encode(),
                         headers={"content-type": "text/plain"})
        up.raise_for_status()
        c.wait(c.call("extract_background_facts", f"/api/students/{sid}/fact-extractions", file=up.json()["id"])["task"])
        draft = c.get(f"/api/fact-extractions/{c.get(f'/api/students/{sid}')['drafts'][0]['id']}")
        for n, item in enumerate(draft["content"]["items"]):
            c.call("record_background_fact", f"/api/students/{sid}/background-facts", **item["fact"], draft=draft["id"], item=n)
    if s.get("paste"):  # 真模型；草稿留给顾问确认
        c.wait(c.call("extract_background_facts", f"/api/students/{sid}/fact-extractions", text=s["paste"])["task"])
    for a in s.get("applications", []):
        add_application(c, db, sid, a)


def requirement(db, a: dict) -> tuple[str, str]:
    rows = db.execute("SELECT p.id, r.id FROM program p JOIN school s ON s.id = p.school_id JOIN program_requirement r ON r.program_id = p.id"
                      " WHERE s.school_name = %s AND p.program_name = %s AND r.season = %s AND (%s::text IS NULL OR r.stream = %s)",
                      (a["school"], a["program"], a["season"], a.get("stream"), a.get("stream"))).fetchall()
    if len(rows) != 1:
        raise SystemExit(f"项目知识库中应有一条，实际 {len(rows)} 条：{a['school']} {a['program']} {a['season']}")
    return str(rows[0][0]), str(rows[0][1])


def add_application(c: Client, db, sid: str, a: dict) -> None:
    program, _ = requirement(db, a)
    c.call("record_intention", f"/api/programs/{program}/applications", student=sid, season=a["season"], selected_stream=a.get("stream"))
    app = next(x["id"] for x in c.get(f"/api/applications?student={sid}")["applications"] if x["program_id"] == program and x["season"] == a["season"])
    at = f"/api/applications/{app}"
    for step in a["steps"]:
        (kind, value), *rest = step.items()
        if kind == "ps":
            op, path = {"manual": ("upload_manual_draft", "manual-drafts"), "student": ("upload_student_edit", "student-edits")}[value]
            c.call(op, f"{at}/ps/{path}", body=dict(rest)["body"])
            time.sleep(3)  # 检查在后台执行
        elif kind in ("student_review", "final"):
            version = max(c.get(f"{at}/ps")["versions"], key=lambda v: v["version_no"])["id"]
            op, path = {"student_review": ("record_student_review", "record-student-review"),
                        "final": ("record_final_confirmation", "record-final-confirmation")}[kind]
            c.call(op, f"/api/ps-versions/{version}/{path}")
        elif kind == "confirm":
            rows = c.get(at)["checklist"]
            items = [] if value == "all" else [next(x["id"] for x in rows if x["kind"] == k) for k in ("ps", "other")]
            c.call("record_checklist_confirmation", f"{at}/checklist-confirmations", items=items)
        elif kind == "correct_submitted":
            c.call("correct_submitted", f"{at}/correct-submitted", reason=value)
        else:
            op, path = {"materials_final": ("mark_other_materials_final", "mark-other-materials-final"), "send_checklist": ("send_checklist", "send-checklist"),
                        "submitted": ("record_submitted", "record-submitted"), "abandon": ("abandon_application", "abandon"),
                        "restore": ("restore_application", "restore")}[kind]
            c.call(op, f"{at}/{path}")


def report(db, p: Projection) -> None:
    """模型中每个有固定取值的成员和状态，库里出现了哪些；页面能执行的业务活动，用了哪些。"""
    print("\n模型取值")
    for name in OBJECTS:
        o = p.object(name)
        for m in o.members.values():
            if m.values and m.column:
                seen = {x for (x,) in db.execute(f'SELECT DISTINCT "{m.column}" FROM "{o.table}"')}
                missing = [v for k, v in m.values.items() if k not in seen]
                print(f"  {name}.{m.name}：{len(m.values) - len(missing)}/{len(m.values)}" + (f"，没有：{'、'.join(missing)}" if missing else ""))
    from server import application, ps, student_profile
    from server.auth.grants import Grants
    grants = Grants.load()
    acts = [a for a in (*student_profile.ACTIVITIES, *application.ACTIVITIES, *ps.ACTIVITIES) if grants.activity(a) is not None]
    names = p.labels()["elements"]
    left = [names[a]["name"] for a in acts if a.rsplit(".", 1)[-1] not in used and a not in used]
    print(f"\n业务活动（学生、申请、稿件）：人执行的 {len(acts)} 个中用了 {len(acts) - len(left)} 个" + (f"，没用：{'、'.join(left)}" if left else ""))


def run(env: dict, accounts: Path) -> None:
    if environment.check(env) != environment.TEST:
        sys.exit("虚构学生只能录入测试环境")
    base, origin = f"http://127.0.0.1:{env['API_PORT']}", env["APP_ORIGINS"].split(",")[0]
    data = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    passwords = {x.split()[0]: x.split()[1] for x in accounts.read_text().splitlines()}
    clients = {u: Client(base, origin, u, passwords[u]) for u in {s["consultant"] for s in data["students"]}}
    for c in clients.values():
        if c.get("/api/me")["environment"] != environment.TEST:
            sys.exit("这个服务不是测试环境")
        if c.get("/api/students")["students"]:
            sys.exit("测试环境里已有学生。要重新录入，先执行 scripts/env test reset")
    with psycopg.connect(env["DATABASE_URL"], autocommit=True) as db:
        one = next(iter(clients.values()))
        for x in data["library"]:
            _, req = requirement(db, x)
            if x.get("verify"):
                one.call("verify_ai_requirement", f"/api/requirements/{req}/verify", fixes={})
            else:
                one.call("record_manual_correction", f"/api/requirements/{req}/manual-corrections", item=x["correct"]["item"], value=int(x["correct"]["value"]))
        for s in data["students"]:
            add_student(clients[s["consultant"]], db, s)
            print(f"{s['consultant']}  {s['name']}{'（' + s['distinction'] + '）' if s.get('distinction') else ''}：{s['shows']}", flush=True)
        report(db, Projection.load(PROJECTION, expect_version=json.loads(PROJECTION.read_text(encoding="utf-8"))["version"]))
