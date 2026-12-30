"""把 scripts/test_students.yaml 中的虚构学生录入测试环境（scripts/env test students）。

全部经页面用的接口录入，规则、权限、检查都照常执行；官网的变化由同步活动对已保存的页面执行，不访问官网；不直接改业务数据。
只对标明是测试环境的服务和数据库执行。已经录入的学生（同一顾问、姓名和区分说明）跳过，可以只补新加的。录完按投影列出：模型的哪些取值、哪些业务活动这批学生没有用到。
"""
from __future__ import annotations

import json
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import psycopg
import yaml

from server import environment
from server.main import PROJECTION
from server.projection import Projection

DATA = Path(__file__).with_suffix(".yaml")
OBJECTS = ("学生", "背景事实", "背景原文", "申请", "清单项", "PS 版本", "项目要求", "待核对项")
IELTS = """FICTIONAL SAMPLE - NOT A REAL TEST REPORT FORM
IELTS Test Report Form            {module}
Candidate Number  000000     Centre Number  XX000
Test Date         {test}
Listening  {listening}    Reading  {reading}    Writing  {writing}    Speaking  {speaking}
Overall Band Score   {overall}
Date   {issue}        Test Report Form Number  {number}
This document was made up for the test environment. The person and the scores do not exist.
"""


class Client:
    """一位顾问的登录；call 执行一个业务活动，没有成功就停下。"""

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


class Official:
    """官网：用已保存的页面执行“月度同步官网”，可以先改页面上的一处，或让页面打不开。任务由这里执行，不交给后台进程。"""

    def __init__(self, env: dict, db, projection: Projection):
        self.db, self.p, self.url, self.redis, self.files = db, projection, env["DATABASE_URL"], env["REDIS_URL"], Path(env["DATA_DIR"])

    def _saved(self, url: str) -> str:
        row = self.db.execute("SELECT path FROM site_snapshot WHERE url = %s AND outcome = 'ok' ORDER BY fetched_at DESC LIMIT 1", (url,)).fetchone()
        if row is None:
            raise SystemExit(f"没有保存过这个页面：{url}")
        return (self.files / row[0]).read_text(encoding="utf-8")

    def sync(self, program: str, change: tuple[str, str] | None = None, broken: bool = False) -> None:
        from server import application, program_knowledge, ps, student_profile, tasks
        from server.main import create_app
        from server.program_knowledge.fetch import FetchFailed
        from server.redis import Store
        from server.registration import Registry
        from server.worker import handlers
        hits = 0

        def fetch(url: str) -> str:
            nonlocal hits
            if broken:
                raise FetchFailed(url, "network")
            page = self._saved(url)
            if change and change[0] in page:
                hits, page = hits + 1, page.replace(*change)
            return page
        registry = Registry()  # 与服务的组装相同，只是取页换成上面的 fetch，也不留快照：改过的页面不能进官网记录
        program_knowledge.register(registry, self.p, fetch=fetch)
        for module in (student_profile, application, ps):
            module.register(registry, self.p)
        state = create_app(self.url, projection=self.p, registry=registry, llm_client=None, ocr=None, ask=None, data_dir=self.files,
                           store=Store(self.redis, self.url.rsplit("/", 1)[-1])).state
        later = datetime.now(timezone.utc) + timedelta(days=1)  # 后台进程看不到还没到点的任务，由这里领取
        with self.db.transaction():
            task = tasks.enqueue(self.db, "activity", {"activity_id": "act.apply.sync_official_site", "target": ["申请项目", program], "inputs": {}},
                                 f"test-students:{uuid.uuid4()}", obj=("program", program))
            self.db.execute("UPDATE task SET run_after = %s WHERE id = %s", (later, task))
        for _ in range(len(tasks.BACKOFF) + 1):
            if tasks.run_one(self.db, handlers(self.p, registry), later, notifier=state.notifier) != task:
                raise SystemExit("领到了别的任务，先等后台任务做完再执行")
            later = self.db.execute("SELECT run_after FROM task WHERE id = %s", (task,)).fetchone()[0]
            if self.db.execute("SELECT status <> 'pending' FROM task WHERE id = %s", (task,)).fetchone()[0]:
                break
        status, error = self.db.execute("SELECT status, error FROM task WHERE id = %s", (task,)).fetchone()
        if status != ("failed" if broken else "done") or change and not hits:
            raise SystemExit(f"同步没有得到想要的结果：{status} {error or ''}{'，页面上没有要改的文字' if change and not hits else ''}")


def quiet(db) -> None:
    """等后台任务都做完：重新检查稿件等由后台进程执行。"""
    for _ in range(120):
        if not db.execute("SELECT 1 FROM task WHERE status = 'running' OR status = 'pending' AND run_after <= now() LIMIT 1").fetchone():
            return
        time.sleep(0.5)
    raise SystemExit("后台任务一分钟没有做完，看后台进程是否在运行")


def upload(c: Client, name: str, text: str) -> str:
    up = c.http.post("/api/files", params={"name": name}, content=text.encode(), headers={"content-type": "text/plain"})
    up.raise_for_status()
    return up.json()["id"]


def handle_draft(c: Client, sid: str, act: dict) -> None:
    """处理最近一份草稿中的几条，其余留着：confirm、discard 是第几条。"""
    draft = c.get(f"/api/fact-extractions/{c.get(f'/api/students/{sid}')['drafts'][0]['id']}")
    fresh = [n for n, x in enumerate(draft["content"]["items"]) if x["关系"] == "新增"]
    for n in fresh[:act.get("confirm", 0)]:
        c.call("record_background_fact", f"/api/students/{sid}/background-facts", **draft["content"]["items"][n]["fact"], draft=draft["id"], item=n)
    for n in fresh[act.get("confirm", 0):][:act.get("discard", 0)]:
        c.call("discard_fact_extraction", f"/api/fact-extractions/{draft['id']}/discard", item=n)


def add_student(c: Client, db, official: Official, s: dict) -> None:
    sid = c.call("create_student", "/api/students", name=s["name"], study_status=s["study_status"],
                 distinction=s.get("distinction"),
                 **{k: s[k] for k in ("applicant_type", "surname_en", "given_name_en") if k in s})["written"]["student"][0]
    for f in s.get("facts", []):
        got = c.call("record_background_fact", f"/api/students/{sid}/background-facts", **{k: v for k, v in f.items() if k != "correction"})
        if f.get("correction"):
            c.call("correct_background_fact", f"/api/background-facts/{got['written']['background_fact'][0]}/corrections", content=f["correction"])
    if s.get("ielts"):
        file = upload(c, "雅思成绩单（虚构）.txt", IELTS.format(**s["ielts"]))
        c.wait(c.call("extract_background_facts", f"/api/students/{sid}/fact-extractions", file=file)["task"])
        draft = c.get(f"/api/fact-extractions/{c.get(f'/api/students/{sid}')['drafts'][0]['id']}")
        for n, item in enumerate(draft["content"]["items"]):
            c.call("record_background_fact", f"/api/students/{sid}/background-facts", **item["fact"], draft=draft["id"], item=n)
    if s.get("paste"):  # 真模型；草稿留给顾问确认
        c.wait(c.call("extract_background_facts", f"/api/students/{sid}/fact-extractions", text=s["paste"])["task"])
        handle_draft(c, sid, s.get("draft", {}))
    if s.get("ielts_again"):  # 又传一份成绩单，草稿留给顾问看
        file = upload(c, "雅思成绩单 2（虚构）.txt", IELTS.format(**s["ielts_again"]))
        c.wait(c.call("extract_background_facts", f"/api/students/{sid}/fact-extractions", file=file)["task"])
    if s.get("correct_student"):
        c.call("correct_student", f"/api/students/{sid}/corrections", **s["correct_student"])
    for a in s.get("applications", []):
        add_application(c, db, official, sid, a)


def requirement(db, a: dict) -> tuple[str, str]:
    rows = db.execute("SELECT p.id, r.id FROM program p JOIN school s ON s.id = p.school_id JOIN program_requirement r ON r.program_id = p.id"
                      " WHERE s.school_name = %s AND p.program_name = %s AND r.season = %s AND (%s::text IS NULL OR r.stream = %s)",
                      (a["school"], a["program"], a["season"], a.get("stream"), a.get("stream"))).fetchall()
    if len(rows) != 1:
        raise SystemExit(f"项目知识库中应有一条，实际 {len(rows)} 条：{a['school']} {a['program']} {a['season']}")
    return str(rows[0][0]), str(rows[0][1])


def add_application(c: Client, db, official: Official, sid: str, a: dict) -> None:
    program, req = requirement(db, a)
    if a.get("official_was"):  # 官网原来的写法，录入申请以后再同步成现在的
        official.sync(program, tuple(a["official_was"]))
        quiet(db)
    chosen = {}
    if a.get("round"):
        chosen["target_round"] = str(db.execute("SELECT id FROM application_round WHERE program_requirement_id = %s AND round_name = %s", (req, a["round"])).fetchone()[0])
    c.call("record_intention", f"/api/programs/{program}/applications", student=sid, season=a["season"], selected_stream=a.get("stream"), **chosen)
    app = next(x["id"] for x in c.get(f"/api/applications?student={sid}")["applications"] if x["program_id"] == program and x["season"] == a["season"])
    at = f"/api/applications/{app}"
    for step in a["steps"]:
        (kind, value), *rest = step.items()
        if kind == "ps":
            op, path = {"manual": ("upload_manual_draft", "manual-drafts"), "student": ("upload_student_edit", "student-edits")}[value]
            body = dict(rest)["body"]  # 与页面一样先预览：按要点分别作答的，由预览切成各回答
            seen = c.http.post(f"{at}/ps/previews", json={"body": body})
            seen.raise_for_status()
            c.call(op, f"{at}/ps/{path}", body=body, answers=[x["answer_text"] for x in seen.json()["answers"]] or None)
            quiet(db)  # 检查在后台执行
        elif kind == "official":
            official.sync(program, broken=value == "broken")
            quiet(db)
        elif kind == "correct_limit":
            c.call("record_manual_correction", f"/api/requirements/{req}/manual-corrections", item="ps_word_limit", value=value)
            quiet(db)
        elif kind == "confirm_conflict":
            open_ = db.execute("SELECT id FROM requirement_conflict WHERE program_requirement_id = %s AND human_confirmation IS NULL", (req,)).fetchone()[0]
            c.call("confirm_conflict", f"/api/conflicts/{open_}/confirm", value=value)
            quiet(db)
        elif kind == "acknowledge":
            c.call("acknowledge_requirement_changes", f"{at}/acknowledge-requirement-changes", seen_until=c.get(at)["requirement_changes"][0]["synced_at"])
        elif kind == "change_round":
            to = db.execute("SELECT id FROM application_round WHERE program_requirement_id = %s AND round_name = %s", (req, value)).fetchone()[0]
            c.call("change_target_round", f"{at}/change-target-round", target_round=str(to))
        elif kind in ("undo_item", "replace_item"):  # 第一个 PS 以外的已确认项
            item = next(x["id"] for x in c.get(at)["checklist"] if x["kind"] != "ps" and x["confirmed_on"])
            op, path = {"undo_item": ("undo_checklist_confirmation", "undo-confirmation"), "replace_item": ("replace_checklist_material", "replace-material")}[kind]
            c.call(op, f"/api/checklist-items/{item}/{path}")
        elif kind in ("student_review", "final", "undo_review", "undo_final"):
            version = max(c.get(f"{at}/ps")["versions"], key=lambda v: v["version_no"])["id"]
            op, path = {"student_review": ("record_student_review", "record-student-review"),
                        "final": ("record_final_confirmation", "record-final-confirmation"),
                        "undo_review": ("undo_student_review", "undo-student-review"),
                        "undo_final": ("undo_final_confirmation", "undo-final-confirmation")}[kind]
            c.call(op, f"/api/ps-versions/{version}/{path}")
        elif kind == "confirm":
            rows = c.get(at)["checklist"]
            items = [] if value == "all" else [next(x["id"] for x in rows if x["kind"] == k) for k in ("ps", "other")]
            c.call("record_checklist_confirmation", f"{at}/checklist-confirmations", items=items)
        elif kind == "correct_submitted":
            c.call("correct_submitted", f"{at}/correct-submitted", reason=value)
        else:
            op, path = {"materials_final": ("mark_other_materials_final", "mark-other-materials-final"),
                        "materials_open": ("unmark_other_materials_final", "unmark-other-materials-final"), "send_checklist": ("send_checklist", "send-checklist"),
                        "submitted": ("record_submitted", "record-submitted"), "abandon": ("abandon_application", "abandon"),
                        "restore": ("restore_application", "restore")}[kind]
            c.call(op, f"{at}/{path}")


def report(db, p: Projection) -> None:
    """模型中每个有固定取值的成员和状态，库里出现了哪些；页面能执行的业务活动，成功执行过哪些。"""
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
    done = {a for (a,) in db.execute("SELECT DISTINCT activity_id FROM run WHERE outcome = 'ok'")}
    left = [names[a]["name"] for a in acts if a not in done]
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
    with psycopg.connect(env["DATABASE_URL"], autocommit=True) as db:
        projection = Projection.load(PROJECTION, expect_version=json.loads(PROJECTION.read_text(encoding="utf-8"))["version"])
        official, one = Official(env, db, projection), clients["trial"]
        have = {tuple(x) for x in db.execute("SELECT u.login, s.name, s.distinction FROM student s JOIN app_user u ON u.id = s.responsible_consultant_id")}
        for x in data["library"]:
            _, req = requirement(db, x)
            for item, value in x.get("verify_items", {}).items():
                if db.execute("SELECT 1 FROM pending_requirement_item WHERE program_requirement_id = %s AND item = %s", (req, item)).fetchone():
                    one.call("verify_requirement_item", f"/api/requirements/{req}/pending-items/verify", item=item, mode="更正", value=str(value), page=x["page"])
            if "verify" not in x and "correct" not in x or db.execute("SELECT 1 FROM program_requirement q WHERE id = %s AND (obtained_by = 'ai_verified'"
                          " OR EXISTS (SELECT 1 FROM manual_correction WHERE program_requirement_id = q.id))", (req,)).fetchone():
                continue
            if x.get("verify"):
                one.call("verify_ai_requirement", f"/api/requirements/{req}/verify", fixes={})
            else:
                one.call("record_manual_correction", f"/api/requirements/{req}/manual-corrections", item=x["correct"]["item"], value=x["correct"]["value"])
        for s in data["students"]:
            if (s["consultant"], s["name"], s.get("distinction") or "") in have:
                continue
            quiet(db)
            add_student(clients[s["consultant"]], db, official, s)
            print(f"{s['consultant']}  {s['name']}{'（' + s['distinction'] + '）' if s.get('distinction') else ''}：{s['shows']}", flush=True)
        report(db, projection)
