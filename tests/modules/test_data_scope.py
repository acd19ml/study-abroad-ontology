"""数据范围（工单 24、Q-278、auth.md 第 2 节）：一个顾问的学生及其申请、稿件、文件、任务、草稿、对话，另一个顾问读不到也改不了，
结果与不存在的相同。接口取应用实际挂载的全部路由，工具取实际构造的全部工具，新加的自动在内。"""
import itertools
import json
import re

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth, mbt
from server.ask_ai import tools as T
from server.db.migrate import migrate
from server.scope import Scope

from .test_fact_extraction import INPUTS, env, extract_text, run, student  # noqa: F401
from .test_ps import SIX_WORDS, _ins

ANY_ID = "00000000-0000-0000-0000-000000000009"
NAME, TEXT = "只属于甲的学生", "only the first consultant may read this"


class Two:
    """甲（mine）有一个学生的全套数据，乙（other）是另一个顾问。"""

    def __init__(self, c, replay):
        self.app, self.mine = c.app, c
        self.url, self.p = c.app.state.db_url, c.app.state.projection
        self.db = psycopg.connect(self.url, autocommit=True)
        self.other_id = auth.create_user(self.db, "second-consultant", "consultant", "pw-second-local")
        self.other = TestClient(c.app, headers={"origin": "http://testserver"})
        self.other.post("/api/session", json={"login": "second-consultant", "password": "pw-second-local"}).raise_for_status()
        self.sid = student(c, NAME)
        self.draft = extract_text(c, replay, self.sid, "new")
        fact = self.ok(c.post(f"/api/students/{self.sid}/background-facts", json={"category": "experience", "content": TEXT, "source": "student_verbal"}))
        self.fact = fact["background_fact"][0]
        self.ok(c.post(f"/api/background-facts/{self.fact}/corrections", json={"content": f"{TEXT}."}))
        school = _ins(self.db, "school", school_name="香港浸会大学", region="中国香港")
        self.pid = _ins(self.db, "program", school_id=school, program_name="虚构项目", program_page=[])
        _ins(self.db, "program_stream", program_id=self.pid, stream="")
        self.rid = _ins(self.db, "program_requirement", program_id=self.pid, season="2027-09", stream="", ps_submission="upload",
                        obtained_by="rule_parsed", ps_limit_certainty="found", ps_word_limit=500)
        self.aid = self.ok(c.post(f"/api/programs/{self.pid}/applications", json={"student": self.sid, "season": "2027-09"}))["application"][0]
        self.file = self.upload(c)
        self.vid = self.ok(c.post(f"/api/applications/{self.aid}/ps/manual-drafts", json={"body": SIX_WORDS, "file": self.file}))["ps_version"][0]
        run(c)
        self.ok(c.post(f"/api/ps-versions/{self.vid}/record-final-confirmation"))
        self.ok(c.post(f"/api/applications/{self.aid}/mark-other-materials-final"))
        self.ok(c.post(f"/api/applications/{self.aid}/send-checklist"))
        self.loose = self.upload(c)  # 还没关联到学生的文件
        self.conversation = c.post("/api/conversations").json()["id"]
        run(c)

    def ok(self, r):
        assert r.status_code == 200, r.text
        return r.json()["written"]

    def upload(self, c):
        r = c.post("/api/files?name=a.txt", content=TEXT.encode(), headers={"content-type": "text/plain"})
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def private(self) -> dict[str, str]:
        """甲的全部实例 ID -> 所在的表：属于学生的业务对象，加上文件、任务、草稿、对话。"""
        scope = Scope(self.p, self.app.state.registry.anchor, None)
        tables = [o.table for o in self.p.objects().values() if not scope.shared(o.name)]
        found = {str(r[0]): t for t in tables for r in self.db.execute(f'SELECT id FROM "{t}"')}
        assert {"student", "background_fact", "background_fact_correction", "background_source_text", "application", "material_checklist",
                "checklist_item", "ps_document", "ps_version"} <= set(found.values())
        rest = {str(r[0]): t for t in ("stored_file", "task", "control_draft", "conversation") for r in self.db.execute(f"SELECT id FROM {t}")}
        assert set(rest.values()) == {"stored_file", "task", "control_draft", "conversation"}
        return found | rest


@pytest.fixture
def two(env):  # noqa: F811
    t = Two(*env)
    with psycopg.connect(t.url, autocommit=True) as shared:  # 本文件要发几千个请求：读取共用一个连接，不逐个新开
        t.app.dependency_overrides[t.app.state.dep_conn] = lambda: shared
        yield t
    t.db.close()


def _routes(app):
    """(方法, 路径, 路径参数, 按接口模式造的请求体)。"""
    doc = app.openapi()
    for op, (method, path, schema, _) in mbt.edges(doc).items():
        if path not in ("/api/session", "/api/changes"):  # 变化通知是不结束的长连接，隔离由 tests/platform/test_notify.py 检查
            body = mbt._body(schema, {}) if schema else None
            for name, prop in ((schema or {}).get("properties") or {}).items():
                if prop.get("format") == "uuid":
                    body[name] = ANY_ID
            yield op, method, path, re.findall(r"{(\w+)}", path), body


def _call(client, method, path, body):
    pages = f"?pages={path.split('/')[-3]}" if path.endswith("/home") else "?applicant_type=local" if path.endswith("/applicant-type-impact") else f"?name={NAME}" if path.endswith("/same-name") else ""
    r = client.request(method, path + pages, json=body, headers={"idempotency-key": path[-60:].encode().hex()[-80:]})
    return r.status_code, r.text


def test_every_route_with_an_id_answers_another_consultant_as_if_it_did_not_exist(two):
    ids, checked, seen, none = two.private(), 0, set(), {}
    for op, method, path, params, body in _routes(two.app):
        if not params:
            continue
        kinds = [o for o in two.p.objects()] if "object" in params else [None]
        tables = {o.name: o.table for o in two.p.objects().values()}
        for kind, i in ((k, i) for k, i in itertools.product(kinds, ids) if k is None or tables[k] == ids[i]):
            def at(x):
                return re.sub(r"{\w+}", x, path.replace("{object}", kind or ""))
            got = _call(two.other, method, at(i), body)
            if (op, kind) not in none:
                none[op, kind] = _call(two.other, method, at(ANY_ID), body)
            assert got[0] in (403, 404) and got == none[op, kind], (op, ids[i], got)
            checked += 1
            if method == "GET" and op not in seen and _call(two.mine, method, at(i), body)[0] == 200:
                seen.add(op)
    assert checked > 500
    # 甲自己都能读到：上面的 404 是因为不在范围内，不是因为 ID 用错了地方
    assert seen == {op for op, method, _, params, _ in _routes(two.app) if params and method == "GET"} - {
        "program_detail", "get_run", "explain_lookup", "run_thread", "answer_events", "conversation_compaction",  # 后两个要两种 ID，另有测试
        "deletion_impact"}  # 只有主管能删除


def test_lists_and_counts_do_not_show_another_consultants_data(two):
    ids, told = two.private(), set()
    _ins(two.db, "pending_requirement_item", program_requirement_id=two.rid, item="ps_word_limit", reason="教务处项目页没写", cause="unclear", found_at="2027-01-10")
    for op, method, path, params, _ in _routes(two.app):
        if method != "GET" or params:
            continue
        status, text = _call(two.other, method, path, None)
        assert status in (200, 403), (op, text)
        assert not [t for i, t in ids.items() if i in text] and NAME not in text and TEXT not in text, op
        mine = _call(two.mine, method, path, None)[1]
        if any(i in mine for i in ids):
            told.add(op)
    assert told >= {"student_list", "application_list", "workbench_items", "list_conversations"}
    items = {c: c.get("/api/workbench-items").json() for c in (two.mine, two.other)}
    assert two.other.get("/api/students").json()["students"] == [] and items[two.other]["items"] == []
    assert "requirement_pending" in {x["category"] for x in items[two.mine]["items"]}  # 只有甲有学生在申请这个项目（Q-290）
    assert items[two.other]["missing_sources"] == items[two.mine]["missing_sources"] == []


def test_a_command_on_ones_own_data_cannot_bring_in_another_consultants(two):
    c = two.other
    sid = student(c, "乙的学生")
    aid = two.ok(c.post(f"/api/programs/{two.pid}/applications", json={"student": sid, "season": "2027-09"}))["application"][0]
    fact = {"category": "experience", "content": "x", "source": "student_verbal"}
    asks = [(f"/api/programs/{two.pid}/applications", "student", two.sid, {"season": "2027-09"}),  # 给别人的学生建申请
            *((f"/api/applications/{aid}/ps/{k}", "file", f, {"body": SIX_WORDS}) for k in ("manual-drafts", "student-edits") for f in (two.file, two.loose)),
            *((f"/api/students/{sid}/fact-extractions", "file", f, {}) for f in (two.file, two.loose)),
            (f"/api/students/{sid}/background-facts", "draft", two.draft["id"], fact | {"item": 0})]
    before = two.db.execute("SELECT count(*) FROM application").fetchone(), two.db.execute("SELECT count(*) FROM ps_version").fetchone()
    for path, field, theirs, rest in asks:
        got = c.post(path, json=rest | {field: theirs})
        assert got.status_code == 404, (path, field, got.text)
        assert got.text == c.post(path, json=rest | {field: ANY_ID}).text, (path, field)
    assert before == (two.db.execute("SELECT count(*) FROM application").fetchone(), two.db.execute("SELECT count(*) FROM ps_version").fetchone())
    vid = two.ok(c.post(f"/api/applications/{aid}/ps/manual-drafts", json={"body": SIX_WORDS}))["ps_version"][0]
    assert c.get(f"/api/ps-versions/{vid}/diff?against={two.vid}").text == c.get(f"/api/ps-versions/{vid}/diff?against={ANY_ID}").text


def test_every_tool_of_the_assistant_reads_only_what_the_asker_may_see(two):
    p, q = two.p, two.app.state.query
    specs = {t.name: t for t in T.build(q, two.app.state.semantic, two.url)}

    class Run:
        def __init__(self, user):
            self.actor, self.roles, self.shown = (user, "consultant"), ("consultant",), []

        def touch(self, ids): ...
        def emit(self, kind, data): ...
        def show(self, part): self.shown.append(part)

    me = two.mine.get("/api/me").json()["user_id"]
    owned = {o.table: o.name for o in p.objects().values()}
    ids = {i: owned[t] for i, t in two.private().items() if t in owned}
    used = {"search_definition", "read_definition", "explore_relations", "evaluate_assumption", "offer_choices"}  # 只读模型，或只用本问返回过的对象

    def ask(user, name, args):
        run = Run(user)
        out = specs[name].fn(json.loads(json.dumps(args)), run)
        return out["状态"], json.dumps([out, [{**x, "args": None} for x in run.shown]], ensure_ascii=False, default=str)

    def calls(said):
        """把一个 ID（或名称）填到每个工具、每种查询和组件能写自由文字的参数里。"""
        for v in q.catalogue().values():
            for name, s in v.schema["properties"].items():
                if s["type"] == "string" and "enum" not in s and {*v.schema["required"]} <= {name}:
                    yield "run_query", {"查询": v.name, "参数": {name: said}}
        for c in q.components().values():
            if "id" in c.takes:
                yield "show_component", {"组件": c.name, "id": said}
        for o in p.objects():
            yield "filter_objects", {"对象": o, "条件": [{"字段": "id", "比较": T.EQ, "值": said}]}

    mine_seen = set()
    for said, unknown in [(i, ANY_ID) for i in ids] + [(NAME, "没有这个名字的人")]:
        for name, args in calls(said):
            used.add(name)
            state, got = ask(two.other_id, name, args)
            _, none = ask(two.other_id, name, json.loads(json.dumps(args).replace(json.dumps(said)[1:-1], unknown)))
            assert got.replace(said, unknown) == none and state != "正常", (name, args, got)
            if ask(me, name, args)[0] == "正常":
                mine_seen.add((name, args.get("查询") or args.get("组件") or args.get("对象")))
    assert {o for n, o in mine_seen if n == "filter_objects"} >= set(ids.values())  # 本人都查得到，上面的比较才有意义
    assert {("show_component", "申请"), ("run_query", "学生详情"), ("run_query", "申请详情"), ("run_query", "申请的 PS"), ("run_query", "PS 版本详情")} <= mine_seen

    hidden = [*ids, NAME, TEXT]
    for v in q.catalogue().values():  # 不带条件的列表
        if not v.schema["required"]:
            assert not [x for x in hidden if x in ask(two.other_id, "run_query", {"查询": v.name, "参数": {}})[1]], v.name
    for o in p.objects():
        assert not [x for x in hidden if x in ask(two.other_id, "filter_objects", {"对象": o})[1]], o
    for i, obj in ((two.pid, "申请项目"), (two.rid, "项目要求")):  # 共用的项目资料读得到，但看不出别人的学生在申请
        state, seen = ask(two.other_id, "filter_objects", {"对象": obj, "条件": [{"字段": "id", "比较": T.EQ, "值": i}]})
        assert state == "正常" and not [x for x in hidden if x in seen]
    for c in ("项目要求", "项目列表"):
        state, seen = ask(two.other_id, "show_component", {"组件": c, **({"id": two.pid} if c == "项目要求" else {})})
        assert state == "正常" and not [x for x in hidden if x in seen]
    count = {"对象": "申请", "分组": "状态"}
    assert '"数量": 1' in ask(me, "filter_objects", count)[1] and "数量" not in ask(two.other_id, "filter_objects", count)[1]
    assert used == set(specs)  # 新加的工具要在这里核对


def test_reaching_for_another_consultants_data_leaves_a_trace(two, caplog):
    """命令记入运行记录，查询记入应用日志；返回仍与不存在时一样（auth.md 第 7 节、Q-299）。"""
    ids = two.private()
    sid, aid = (next(i for i, t in ids.items() if t == x) for x in ("student", "application"))
    who = two.other.get("/api/me").json()["user_id"]
    rejected = "SELECT actor_id::text, request->'target'->>1, detail->>'kind' FROM run WHERE outcome = 'rejected' AND activity_id = %s"
    record = "act.apply.send_checklist"
    before = two.db.execute(rejected, (record,)).fetchall()
    for target in (aid, ANY_ID):
        assert two.other.post(f"/api/applications/{target}/send-checklist", json={}, headers={"idempotency-key": "k-" + target}).status_code == 404
    assert two.db.execute(rejected + " ORDER BY started_at", (record,)).fetchall()[len(before):] == [(who, aid, "not_found"), (who, ANY_ID, "not_found")]

    with caplog.at_level("WARNING", logger="server.access"):
        assert two.other.get(f"/api/students/{sid}").status_code == 404
    [said] = [r.getMessage() for r in caplog.records if r.name == "server.access"]
    assert who in said and sid in said and "student_detail" in said and NAME not in said


READS = ["program:read", "student:read", "application:read", "ps:read", "file:read", "task:read", "conversation:use", "workspace:read"]
HIDES_WHOLE = {"file_detail", "file_content", "task_status", "locate_instance"}  # 随所属对象：看不了对象就当作不存在


@pytest.fixture
def granted(two):
    """改动这个应用里顾问角色的权限，相当于另设一个角色。"""
    roles = two.app.state.registry.grants.roles
    full = roles["consultant"]
    yield lambda permissions: roles.__setitem__("consultant", frozenset(permissions)), full
    roles["consultant"] = full


def _readable(two) -> dict[tuple[str, str], str]:
    """(接口, 地址) -> 甲用全部权限读到的内容。"""
    ids, found = [*two.private(), two.pid, two.rid], {}
    objects = {o.table: o.name for o in two.p.objects().values()}
    table = two.private()
    for op, method, path, params, _ in _routes(two.app):
        if method != "GET":
            continue
        for i in ids if params else [""]:
            if "object" in params and table.get(i) not in objects:
                continue
            at = re.sub(r"{\w+}", i, path.replace("{object}", objects.get(table.get(i, ""), "")))
            status, text = _call(two.mine, "GET", at, None)
            if status == 200:
                found[op, at] = text
    return found


def test_without_one_reading_permission_only_that_part_is_missing(two, granted):
    """汇总几种资源的查询缺一项权限时只省去那一部分，不拒绝整页（auth.md 3.4）。"""
    grant, full = granted
    g, pages = two.app.state.registry.grants, _readable(two)
    drafts = [i for i, t in two.private().items() if t in ("ps_version", "ps_document")]
    assert {op for op, _ in pages} >= {"application_detail", "ps_of_application", "student_detail", "workbench_items"}
    for lost in READS:
        grant(full - {lost})
        for op, at in pages:
            status, text = _call(two.mine, "GET", at, None)
            if g.interfaces.get(op) == lost:
                assert status == 403, (lost, op)
            else:
                assert status == 200 or (status == 404 and op in HIDES_WHOLE), (lost, op, at, status, text[:200])
                if lost == "ps:read" and op not in HIDES_WHOLE | {"list_runs"}:
                    assert not [i for i in drafts if i in text], op
        if lost != "workspace:read":
            assert two.mine.get("/api/workbench-items").json()["missing_sources"] == [], lost  # 没有权限的来源不算没取到
    grant(full - {"application:read"})
    assert [s["applications"] for s in two.mine.get("/api/students").json()["students"]] == [None]


def test_the_assistant_answers_without_the_part_the_asker_may_not_read(two, granted):
    grant, full = granted
    g, q = two.app.state.registry.grants, two.app.state.query
    run_query = next(t for t in T.build(q, two.app.state.semantic, two.url) if t.name == "run_query")
    me = two.mine.get("/api/me").json()["user_id"]

    class Run:
        actor, roles = (me, "consultant"), ("consultant",)
        def touch(self, ids): ...
        def emit(self, kind, data): ...

    of = {"学生": two.sid, "申请": two.aid, "版本": two.vid, "项目": two.pid}
    asks = [(v, {k: of[k] for k in v.schema["required"]}) for v in q.catalogue().values() if {*v.schema["required"]} <= set(of)]
    def state(v, args):  # noqa: E306
        return run_query.fn({"查询": v.name, "参数": dict(args)}, Run())["状态"]
    before = {v.name: state(v, args) for v, args in asks}
    assert {"学生详情", "申请详情"} <= {n for n, s in before.items() if s == "正常"}
    for lost in ("program:read", "application:read", "ps:read"):
        grant(full - {lost})
        for v, args in asks:
            needs = g.interfaces.get(v.operation)
            assert needs is not None, v.operation
            assert (state(v, args) == "没有权限") is (needs == lost), (lost, v.name, state(v, args))


def test_a_role_that_only_reads_sees_the_same_and_can_change_nothing(two, granted):
    grant, full = granted
    pages = {k: v for k, v in _readable(two).items() if k[0] not in ("list_conversations", "conversation_messages", "my_feedback", "same_name_students", "archive_impact")}  # 后两个随建立、归档的权限
    grant(p for p in full if p.endswith(":read"))
    for op, at in pages:
        assert _call(two.mine, "GET", at, None)[0] == 200, op
    for op, method, path, _, body in _routes(two.app):
        if method != "GET" and op not in ("session_logout", "ps_preview"):  # 预览只计数，不保存
            status, text = _call(two.mine, method, re.sub(r"{\w+}", two.sid, path), body)
            assert status == 403 and json.loads(text)["kind"] == "permission", (op, status)


@pytest.fixture
def chief(two):
    """兼任顾问、运营和主管，名下没有学生（Q-300）。"""
    auth.create_user(two.db, "chief", ("consultant", "operator", "supervisor"), "pw-chief-local-1")
    t = TestClient(two.app, headers={"origin": "http://testserver"})
    t.post("/api/session", json={"login": "chief", "password": "pw-chief-local-1"}).raise_for_status()
    return t


OWN_ONLY = {"list_conversations", "conversation_messages", "workbench_items", "same_name_students"}
ANYONES = {"archive_student", "restore_student", "delete_student"}  # 主管可以对任何学生做（Q-342），见 test_student_archive.py


def test_the_applications_list_can_be_limited_to_ones_own(two, chief):
    seen = lambda c, more="": [a["student_id"] for a in c.get(f"/api/applications{more}").json()["applications"]]  # noqa: E731
    assert two.sid in seen(chief) and two.sid in seen(two.mine, "?mine=true") and seen(chief, "?mine=true") == []


def test_a_supervisor_reads_every_students_data_but_the_work_to_do_stays_with_who_is_responsible(two, chief):
    pages, ids = _readable(two), two.private()
    for op, at in pages:
        status, text = _call(chief, "GET", at, None)
        if op == "conversation_messages" or at.endswith(two.loose) or f"/{two.loose}/" in at:
            assert status == 404, op  # 别人的会话、还没关联到学生的文件仍只有本人能看
        elif op in OWN_ONLY:
            assert status == 200 and not [t for i, t in ids.items() if i in text], op
        elif op == "task_status":
            assert status in (200, 404)
        else:
            assert status == 200, (op, at, status, text[:200])
    assert [s["id"] for s in chief.get("/api/students").json()["students"]] == [two.sid]


def test_a_supervisor_changes_nothing_of_the_students_others_are_responsible_for(two, chief):
    tables = [o.table for o in two.p.objects().values()] + ["control_draft", "task", "stored_file", "conversation", "conversation_message"]

    def state():
        return {t: two.db.execute(f'SELECT md5(coalesce(string_agg(x::text, chr(10) ORDER BY x::text), \'\')) FROM "{t}" x').fetchone() for t in tables}
    mine, before, refused = two.private(), state(), set()
    for op, method, path, params, body in _routes(two.app):
        if method == "GET" or not params or op in ANYONES or op in ("reveal_run_actor", "mark_run_wrong", "evaluate_run", "review_repeat", "save_attribution", "save_exam", "recheck_answer", "mark_fixed"):  # 运营复盘用，不按学生归属
            continue
        for i in mine:
            status, text = _call(chief, method, re.sub(r"{\w+}", i, path), body)
            assert status in (403, 404), (op, mine[i], status, text[:200])
            if status == 403:
                assert json.loads(text)["kind"] == "not_yours", (op, text)
                refused.add(op)
    assert state() == before
    assert two.db.execute("SELECT count(*) FROM run WHERE activity_id = 'act.apply.record_submitted' AND outcome = 'rejected' AND detail::text LIKE '%permission%'").fetchone()[0]
    assert refused >= {"send_checklist", "record_submitted", "record_background_fact", "correct_background_fact", "extract_background_facts",
                       "discard_fact_extraction", "upload_manual_draft", "record_final_confirmation", "undo_checklist_confirmation", "task_retry"}
    r = chief.post(f"/api/programs/{two.pid}/applications", json={"student": two.sid, "season": "2027-09"})
    assert r.status_code == 404 and state()["application"] == before["application"]  # 请求体里引用别人的学生


def test_the_pages_know_which_students_a_supervisor_may_only_look_at(two, chief):
    own = chief.post("/api/students", json={"name": "主管自己的学生", "study_status": "graduated"}).json()["written"]["student"][0]
    assert {s["id"]: s["editable"] for s in chief.get("/api/students").json()["students"]} == {two.sid: False, own: True}
    assert [chief.get(f"/api/students/{i}").json()["editable"] for i in (two.sid, own)] == [False, True]
    assert two.mine.get(f"/api/students/{two.sid}").json()["editable"] is True
    for at in (f"/api/applications/{two.aid}", f"/api/applications/{two.aid}/ps"):
        d = chief.get(at).json()
        assert d["editable"] is False and two.mine.get(at).json()["editable"] is True
        said = [a for x in [d, *d.get("checklist", []), *d.get("versions", [])] for a in x["actions"].values()]
        assert said and {a.get("kind") for a in said} == {"permission"}
    fact = chief.post(f"/api/students/{own}/background-facts", json={"category": "experience", "content": "实习", "source": "student_verbal"})
    assert fact.status_code == 200, fact.text  # 自己负责的照常能改


def test_the_assistant_of_a_supervisor_reads_all_students_and_tells_the_same_names_apart(two, chief):
    namesake = chief.post("/api/students", json={"name": NAME, "study_status": "graduated"}).json()["written"]["student"][0]
    specs = {t.name: t for t in T.build(two.app.state.query, two.app.state.semantic, two.url)}
    me = chief.get("/api/me").json()["user_id"]

    class Run:
        actor, roles = (me, "consultant"), ("consultant", "operator", "supervisor")
        def touch(self, ids): ...
        def emit(self, kind, data): ...

    def ask(query, **args):
        return specs["run_query"].fn({"查询": query, "参数": args}, Run())
    d = ask("申请详情", 申请=two.aid)
    assert d["状态"] == "正常" and d["数据"]["活动判断"] == []  # 看得到，但没有他能做的
    both = json.dumps(ask("学生详情", 学生=NAME), ensure_ascii=False)
    assert two.sid in both and namesake in both and "gate-consultant" in both and "chief" in both
    names = {s["shown_name"] for s in chief.get("/api/students").json()["students"]}
    assert len(names) == 2
    assert [s["shown_name"] for s in two.mine.get("/api/students").json()["students"]] == [NAME]  # 顾问看不出别处有同名的


def test_a_supervisor_alone_may_only_look(two):
    auth.create_user(two.db, "only-chief", "supervisor", "pw-chief-local-2")
    t = TestClient(two.app, headers={"origin": "http://testserver"})
    t.post("/api/session", json={"login": "only-chief", "password": "pw-chief-local-2"}).raise_for_status()
    assert t.get(f"/api/applications/{two.aid}").status_code == 200 and t.get("/api/runs").status_code == 403
    for op, method, path, _, body in _routes(two.app):
        if method != "GET" and op not in ("session_logout", "ps_preview") and op not in ANYONES:
            assert _call(t, method, re.sub(r"{\w+}", two.sid, path), body)[0] == 403, op
