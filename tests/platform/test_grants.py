"""授权（模块设计 auth.md 第 3～7 节、Q-298）：按授权表检查，缺少声明不能启动；任务按发起人检查；变更角色留痕并撤销会话。"""
import logging
import uuid
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth, tasks, worker
from server.auth.grants import Grants, GrantsError
from server.db.migrate import migrate
from server.main import create_app, login
from server.registration import RegistryError

RAW = {"permissions": {"box:read": {"name": "看盒子", "interfaces": ["boxes"], "queries": ["box_list"], "objects": ["盒子"]},
                       "box:seal": {"name": "封盒子", "interfaces": ["seal"]}},
       "roles": {"keeper": {"name": "保管", "permissions": ["box:read", "box:seal"]}, "guest": {"name": "访客", "permissions": ["box:read"]}},
       "public": ["enter"], "signed_in": ["me"], "system": ["act.t.count"]}


def changed(**parts):
    return Grants.of({**RAW, **parts})


def test_a_user_with_several_roles_has_the_permissions_of_all_of_them():
    g = Grants.of(RAW)
    assert g.permissions(("guest",)) == ["box:read"] and g.permissions(("guest", "keeper")) == ["box:read", "box:seal"]
    assert not g.allows(("guest",), "box:seal") and not g.allows(("nobody",), "box:read") and not g.allows(("keeper",), None)
    assert g.activity("act.t.seal") == "box:seal" and g.activity("act.t.count") is None


@pytest.mark.parametrize("parts, said", [
    ({"roles": {"keeper": {"name": "保管", "permissions": ["box:read", "box:seal", "box:burn"]}}}, "box:burn"),
    ({"roles": {"guest": {"name": "访客", "permissions": ["box:read"]}}}, "box:seal"),
    ({"signed_in": ["me", "seal"]}, "seal"),
])
def test_a_table_that_contradicts_itself_is_refused(parts, said):
    with pytest.raises(GrantsError, match=said):
        changed(**parts)


def test_an_interface_a_query_an_object_or_an_activity_without_a_declaration_stops_the_start():
    g = Grants.of(RAW)
    g.check(interfaces=["boxes", "seal", "enter", "me"], queries=["box_list"], objects=["盒子"], activities=["act.t.seal", "act.t.count"])
    for part, name in (("interfaces", "burn"), ("queries", "lid_list"), ("objects", "盖子"), ("activities", "act.t.burn")):
        with pytest.raises(GrantsError, match=name):
            g.check(**{part: [name]})


def test_the_application_does_not_start_when_an_object_is_neither_owned_nor_declared_shared(empty_db, monkeypatch):
    from server.registration import Registry
    monkeypatch.setattr(Registry, "shares", lambda self, *objs: None)
    with pytest.raises(RegistryError, match="学校"):
        create_app(empty_db, llm_client=None)


def test_the_table_names_nothing_the_system_no_longer_has(empty_db):
    app = create_app(empty_db, llm_client=None)
    p, reg = app.state.projection, app.state.registry
    interfaces = {op["operationId"] for ops in app.openapi()["paths"].values() for op in ops.values()}
    assert reg.grants.unused(interfaces, app.state.query.all(), p.objects(), p.activities()) == []


# ---------- 验收矩阵（auth.md 9.1）：期望结果依据 PRD 手写，不从授权表读取 ----------

BOTH = ("consultant", "operator")
WHO = {"顾问": ("consultant",), "运营": ("operator",), "两者": BOTH, "主管": ("supervisor",), "三者": (*BOTH, "supervisor")}


@pytest.fixture
def site(empty_db, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, llm_client=None, data_dir=tmp_path)

    def sign_in(name, roles):
        with psycopg.connect(empty_db, autocommit=True) as c:
            auth.create_user(c, name, roles, "a long password")
        t = TestClient(app, headers={"origin": "http://testserver"})
        t.post("/api/session", json={"login": name, "password": "a long password"}).raise_for_status()
        return t
    app.state.sign_in = sign_in
    return app


def add_student(t, name="林一"):
    return t.post("/api/students", json={"name": name, "study_status": "graduated"})


@pytest.mark.parametrize("who, students, programs, ask, runs", [
    ("顾问", True, True, True, False), ("运营", False, False, False, True), ("两者", True, True, True, True)])  # 主管见下一个测试
def test_what_each_kind_of_account_may_do(site, who, students, programs, ask, runs):
    t = site.state.sign_in("x", WHO[who])
    other = add_student(login(TestClient(site), "consultant")).json()["written"]["student"][0]
    assert (add_student(t).status_code == 200) is students
    assert (t.get("/api/students").status_code == 200) is students
    assert t.get(f"/api/students/{other}").status_code == (404 if students else 403)  # 别人的学生
    assert (t.get("/api/programs").status_code == 200) is programs
    assert (t.post("/api/programs/resync").status_code != 403) is programs  # 维护共用资料
    made = t.post("/api/conversations", json={})
    assert (made.status_code == 200) is ask
    assert (t.get("/api/runs").status_code == 200) is runs
    if ask:  # 别人不能在问 AI 中打开，运营也不能
        cid = made.json()["id"]
        assert site.state.sign_in("y", BOTH).get(f"/api/conversations/{cid}/messages").status_code == 404
    if not students:
        assert t.get("/api/changes").status_code == 403


def test_a_refusal_names_the_missing_permission_and_is_logged_without_business_data(site, caplog):
    t = site.state.sign_in("op", "operator")
    with caplog.at_level(logging.WARNING, logger="server.access"):
        r = t.get("/api/students")
    assert r.status_code == 403 and r.json()["kind"] == "permission" and r.json()["permission"] == "student:read"
    assert [x.permission for x in caplog.records if x.name == "server.access"] == ["student:read"]


def test_me_gives_the_permissions(site):
    assert site.state.sign_in("op", "operator").get("/api/me").json()["permissions"] == [
        "program:read_pending_causes", "run:read", "run:improve", "run:reveal_run_actor"]


# ---------- 用户发起的后台任务 ----------

def drain(site):
    worker.drain(site.state.db_url, site.state.projection, site.state.registry, lambda: datetime.now(timezone.utc), extra=site.state.task_kinds)


def test_a_task_a_user_started_stops_when_that_user_no_longer_has_the_permission(site):
    t = site.state.sign_in("x", "consultant")
    tid = t.post("/api/files?name=a.txt", content="你好".encode(), headers={"content-type": "text/plain"}).json()["task"]
    with psycopg.connect(site.state.db_url, autocommit=True) as c:
        who, permission = c.execute("SELECT u.login, t.permission FROM task t JOIN app_user u ON u.id = t.initiated_by WHERE t.id = %s", (tid,)).fetchone()
        assert (who, permission) == ("x", "file:upload")
        auth.set_roles(c, "x", ("operator",), "测试", datetime.now(timezone.utc), site.state.redis)
        drain(site)
        assert c.execute("SELECT status, rule_id FROM task WHERE id = %s", (tid,)).fetchone() == ("blocked", "file:upload")


def test_the_run_of_a_task_a_user_started_names_that_user(empty_db):
    """执行者是后台进程，发起人另记；数据范围按发起人（auth.md 第 6 节）。"""
    from server.activity import task_handler
    from server.registration import Row, Writes

    from .fake_app import P, Registry
    from .test_mbt import SCHEMA
    migrate(empty_db)
    reg = Registry()
    reg.handles("act.t.label_item")(lambda ctx: Writes(rows=[Row("item", ctx.request.target[1], {"label": "x"})]))
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute(SCHEMA)
        box = c.execute("INSERT INTO box (color, capacity, status) VALUES ('red', 10, 'open') RETURNING id").fetchone()[0]
        item = c.execute("INSERT INTO item (box_id, weight) VALUES (%s, 1) RETURNING id", (box,)).fetchone()[0]
        uid = auth.create_user(c, "x", "consultant", "a long password")
        task_handler(P, reg)(c, {"activity_id": "act.t.label_item", "target": ["物品", str(item)], "inputs": {}, tasks.INITIATOR: uid})
        assert c.execute("SELECT actor_id, actor, initiated_by::text FROM run").fetchall() == [(None, "system", uid)]


def test_a_task_changes_hands_only_when_it_is_really_retried(site):
    t = site.state.sign_in("x", "consultant")
    tid = t.post("/api/files?name=a.txt", content="你好".encode(), headers={"content-type": "text/plain"}).json()["task"]
    with psycopg.connect(site.state.db_url, autocommit=True) as c:
        someone = auth.create_user(c, "z", "consultant", "a long password")
        c.execute("UPDATE task SET initiated_by = %s WHERE id = %s", (someone, tid))
        who = lambda: c.execute("SELECT u.login FROM task t JOIN app_user u ON u.id = t.initiated_by WHERE t.id = %s", (tid,)).fetchone()[0]  # noqa: E731
        assert t.post(f"/api/tasks/{tid}/retry").status_code == 409 and who() == "z"
        c.execute("UPDATE task SET status = 'failed' WHERE id = %s", (tid,))
        assert t.post(f"/api/tasks/{tid}/retry").status_code == 200 and who() == "x"


def test_the_check_is_repeated_before_writing(empty_db):
    migrate(empty_db)
    said, wrote = iter([True, False]), []

    def handler(conn, params, got):
        wrote.append(1)
    handler.gather = lambda conn, params: None
    with psycopg.connect(empty_db, autocommit=True) as c:
        uid = auth.create_user(c, "x", "consultant", "a long password")
        tid = tasks.enqueue(c, "k", {}, "k:1", initiator=(uid, "box:seal"))
        tasks.run_one(c, {"k": handler}, datetime(2099, 1, 1, tzinfo=timezone.utc), authorize=lambda conn, t: next(said))
        assert c.execute("SELECT status FROM task WHERE id = %s", (tid,)).fetchone() == ("blocked",) and wrote == []


# ---------- 变更角色 ----------

def test_changing_roles_is_recorded_and_ends_the_sessions(empty_db, store, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, llm_client=None, data_dir=tmp_path, store=store)
    with psycopg.connect(empty_db, autocommit=True) as c:
        uid = auth.create_user(c, "x", "consultant", "a long password")
        t = TestClient(app, headers={"origin": "http://testserver"})
        t.post("/api/session", json={"login": "x", "password": "a long password"}).raise_for_status()
        assert t.get("/api/me").status_code == 200  # 已进缓存
        auth.set_roles(c, "x", ("operator",), "root", datetime.now(timezone.utc), store)
        assert t.get("/api/me").status_code == 401
        assert c.execute("SELECT user_id::text, before, after, changed_by FROM account_change").fetchall() == [(uid, ["consultant"], ["operator"], "root")]
        with pytest.raises(ValueError):
            auth.set_roles(c, "nobody-" + uuid.uuid4().hex, ("operator",), "root", datetime.now(timezone.utc), store)


@pytest.mark.parametrize("who, changes, runs", [("主管", False, False), ("三者", True, True)])
def test_a_supervisor_looks_at_every_student(site, who, changes, runs):
    t = site.state.sign_in("x", WHO[who])
    other = add_student(login(TestClient(site), "consultant")).json()["written"]["student"][0]
    assert t.get(f"/api/students/{other}").status_code == 200 and t.get("/api/programs").status_code == 200
    assert t.post(f"/api/students/{other}/background-facts", json={"category": "experience", "content": "x", "source": "student_verbal"}).status_code == 403
    assert (add_student(t, "林二").status_code == 200) is changes
    assert (t.get("/api/runs").status_code == 200) is runs
