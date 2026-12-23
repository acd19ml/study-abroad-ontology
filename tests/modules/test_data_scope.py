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
    pages = f"?pages={path.split('/')[-3]}" if path.endswith("/home") else ""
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
    assert seen == {op for op, method, _, params, _ in _routes(two.app) if params and method == "GET"} - {"program_detail", "get_run"}


def test_lists_and_counts_do_not_show_another_consultants_data(two):
    ids, told = two.private(), set()
    _ins(two.db, "pending_requirement_item", program_requirement_id=two.rid, item="ps_word_limit", reason="教务处项目页没写", found_at="2027-01-10")
    for op, method, path, params, _ in _routes(two.app):
        if method != "GET" or params:
            continue
        status, text = _call(two.other, method, path, None)
        assert status in (200, 403), (op, text)
        assert not [t for i, t in ids.items() if i in text] and NAME not in text and TEXT not in text, op
        mine = _call(two.mine, method, path, None)[1]
        if any(i in mine for i in ids):
            told.add(op)
    assert told >= {"student_list", "application_list", "active_applications", "workbench_items", "list_conversations"}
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
    p, sem = two.p, two.app.state.semantic
    specs = {t.name: t for t in T.build(p, sem, two.url, two.app.state.registry.anchor)}

    class Run:
        def __init__(self, user):
            self.actor = (user, "consultant")

        def touch(self, ids): ...
        def emit(self, kind, data): ...

    me = two.mine.get("/api/me").json()["user_id"]
    owned = {o.table: o.name for o in p.objects().values()}
    ids = {i: owned[t] for i, t in two.private().items() if t in owned}
    acts = {}
    for a in p.activities().values() if isinstance(p.activities(), dict) else map(p.activity, p.activities()):
        acts.setdefault(a.object, a.id)
    ranks = [(i, n["fields"]["check"]["among"]) for i, n in sem.nodes.items()
             if isinstance(n.get("fields", {}).get("check"), dict) and "among" in n["fields"]["check"]]

    def calls(i, obj):
        yield "get_instance", {"对象": obj, "id": i}
        yield from (("compute_fact", {"事实": f.id, "对象": {"类型": obj, "id": i}}) for f in p.facts().values() if f.ref.partition(".")[0] == obj)
        if obj in acts:
            yield "check_action", {"活动": acts[obj], "对象": {"类型": obj, "id": i}}
        yield from (("list_instances", {"对象": o, "关联": {"对象": obj, "id": i}}) for o in p.objects())
        yield from (("rank", {"规则": r, "实例": [i]}) for r, among in ranks if among == obj)

    used, mine_seen = {"search", "browse", "get", "explore"}, 0  # 这几个只读模型
    for i, obj in ids.items():
        for name, args in calls(i, obj):
            used.add(name)
            got = json.dumps(specs[name].fn(args, Run(two.other_id)), ensure_ascii=False, default=str)
            none = json.dumps(specs[name].fn(json.loads(json.dumps(args).replace(i, ANY_ID)), Run(two.other_id)), ensure_ascii=False, default=str)
            assert got.replace(i, ANY_ID) == none and "错误" in none, (name, args, got)
            mine_seen += "错误" not in specs[name].fn(args, Run(me))
    assert mine_seen > len(ids)
    for o in p.objects():
        listed = json.dumps(specs["list_instances"].fn({"对象": o}, Run(two.other_id)), ensure_ascii=False, default=str)
        assert not [i for i in ids if i in listed] and NAME not in listed
    for i in (two.pid, two.rid):  # 共用的项目资料读得到，但看不出别人的学生在申请
        obj = "申请项目" if i == two.pid else "项目要求"
        seen = json.dumps(specs["get_instance"].fn({"对象": obj, "id": i}, Run(two.other_id)), ensure_ascii=False, default=str)
        assert "错误" not in seen and NAME not in seen and not [x for x in ids if x in seen]
    count = {"对象": "申请", "按": "状态"}
    used.add("count")
    assert two.aid and "1" in json.dumps(specs["count"].fn(count, Run(me)), ensure_ascii=False)
    assert "1" not in json.dumps(specs["count"].fn(count, Run(two.other_id)), ensure_ascii=False)
    assert used == set(specs)  # 新加的工具要在这里核对
