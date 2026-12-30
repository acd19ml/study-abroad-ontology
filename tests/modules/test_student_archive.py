"""归档、恢复和删除学生（工单 59、Q-342、Q-347、数据保护设计第 5 节）：归档后谁能看到什么，自动归档怎样计算，删除后留下什么。
前置条件、状态转换和“已归档的不能办理业务”由基于模型的测试检验，这里不写。"""
import json
import re
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import auth, tasks, worker
from server.ask_ai import tools as T


from .test_data_scope import NAME, TEXT, Two, _call, _routes
from .test_fact_extraction import env, extract_text, student  # noqa: F401

AUTO = "act.apply.auto_archive_student"


class Office(Two):
    """甲有一个学生的全套数据；另有主管，和兼任主管的顾问丙。"""

    def __init__(self, c, replay):
        super().__init__(c, replay)
        self.replay = replay
        self.boss, self.both = self.login("boss", "supervisor"), self.login("both", "consultant", "supervisor")

    def login(self, name, *roles):
        auth.create_user(self.db, name, roles[0], f"pw-{name}-local")
        self.db.execute("UPDATE app_user SET roles = %s WHERE login = %s", (list(roles), name))
        t = TestClient(self.app, headers={"origin": "http://testserver"})
        t.post("/api/session", json={"login": name, "password": f"pw-{name}-local"}).raise_for_status()
        return t

    def act(self, client, name, sid=None):
        return client.post(f"/api/students/{sid or self.sid}/{name}")

    def archive(self, client=None):
        r = self.act(client or self.mine, "archive")
        assert r.status_code == 200, r.text

    def ids(self, client, query="") -> list[str]:
        r = client.get(f"/api/students{query}")
        assert r.status_code == 200, r.text
        return [s["id"] for s in r.json()["students"]]

    def subject(self, client):
        me = client.get("/api/me").json()
        return auth.Subject(me["user_id"], me["login"], tuple(me["roles"]))

    def tool(self, client, name, **args):
        who = self.subject(client)
        spec = next(t for t in T.build(self.app.state.query, self.app.state.semantic, self.url) if t.name == name)
        return spec.fn(json.loads(json.dumps(args)), _Run(who))

    def left(self) -> dict[str, int]:
        """业务表中属于学生的行数。"""
        return {t: n for t in set(self.private_tables()) if (n := self.db.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0])}

    def private_tables(self):
        from server.scope import Scope
        s = Scope(self.p, self.app.state.registry.anchor, None)
        return [o.table for o in self.p.objects().values() if not s.shared(o.name)]


class _Run:
    def __init__(self, who):
        self.actor, self.roles = (who.user_id, who.roles[0]), who.roles

    def touch(self, *a): ...
    def show(self, *a): ...


@pytest.fixture
def office(env):  # noqa: F811
    o = Office(*env)
    with psycopg.connect(o.url, autocommit=True) as shared:
        o.app.dependency_overrides[o.app.state.dep_conn] = lambda: shared
        yield o
    o.db.close()


# ---------- 归档后谁能看到 ----------

def test_an_archived_student_leaves_every_list_and_comes_back_as_before(office):
    before = office.mine.get(f"/api/students/{office.sid}").json()
    lists = ("/api/students", "/api/applications", "/api/workbench-items")
    shown = {x: office.mine.get(x).text for x in lists}
    assert office.sid in shown["/api/students"] and office.aid in shown["/api/applications"] and NAME in shown["/api/workbench-items"]
    office.archive()
    for who in (office.mine, office.boss, office.both):
        for x in lists:
            if who.get(x).status_code == 200:
                assert not any(i in who.get(x).text for i in (office.sid, office.aid, NAME)), x
    assert office.ids(office.boss, "?status=archived") == [office.sid]
    assert office.mine.get("/api/students?status=archived").status_code == 403
    assert office.act(office.mine, "restore").status_code == 403
    assert office.act(office.boss, "restore").status_code == 200
    after = office.mine.get(f"/api/students/{office.sid}").json()
    changes = {"row_version", "status", "archived_at", "archive_mode"}
    assert {k: v for k, v in after.items() if k not in changes} == {k: v for k, v in before.items() if k not in changes}
    assert (after["status"], after["archived_at"], after["archive_mode"]) == ("in_service", None, None)
    assert {x: office.mine.get(x).text for x in lists[1:]} == {x: shown[x] for x in lists[1:]}


def test_opening_archived_data_tells_its_consultant_so_shows_a_supervisor_and_hides_it_from_others(office):
    office.archive()
    pages = (f"/api/students/{office.sid}", f"/api/applications/{office.aid}", f"/api/applications/{office.aid}/ps", f"/api/ps-versions/{office.vid}")
    for x in pages:
        r = office.mine.get(x)
        assert (r.status_code, r.json()["kind"], r.json()["name"]) == (403, "closed", NAME), x
        assert TEXT not in r.text
        assert office.boss.get(x).status_code == 200, x
        assert office.other.get(x).status_code == 404, x
    seen = office.boss.get(pages[0]).json()
    assert (seen["status"], seen["archive_mode"], seen["editable"]) == ("archived", "manual", False)
    assert [a["id"] for a in office.boss.get(f"/api/applications?student={office.sid}").json()["applications"]] == [office.aid]
    assert office.boss.get(f"/api/files/{office.file}/content").status_code == 200
    assert office.mine.get(f"/api/files/{office.file}/content").status_code == 404


def test_no_reading_route_gives_its_consultant_anything_of_an_archived_student(office):
    ids = {i for i, t in office.private().items() if t not in ("conversation", "task", "control_draft", "stored_file")}
    office.archive()
    for _, method, path, params, body in _routes(office.app):
        if method != "GET" or path.endswith("/same-name"):  # 建立前提示已归档的同名学生，另有测试
            continue
        for i in ids if params else [None]:
            code, text = _call(office.mine, method, path.format(**{p: i for p in params}) if params else path, body)
            assert code >= 400 or TEXT not in text and not (ids - {i}) & set(_words(text)), (path, text[:300])


def _words(text):

    return re.findall(r"[0-9a-f]{8}-[0-9a-f-]{27}", text)


def test_ask_ai_says_its_own_student_is_archived_and_nothing_about_anyone_elses(office):
    office.archive()
    asked = {"查询": "学生详情", "参数": {"学生": NAME}}
    own = office.tool(office.mine, "run_query", **asked)
    assert own["状态"] == "已归档" and "主管" in own["说明"] and "数据" not in own
    nobody = office.tool(office.mine, "run_query", **{**asked, "参数": {"学生": "没有这个人"}})
    for who in (office.other, office.both):
        said = office.tool(who, "run_query", **asked)
        assert said["状态"] == nobody["状态"] == "没有找到" and "归档" not in str(said)
    for who in (office.mine, office.both):
        assert office.tool(who, "filter_objects", 对象="学生")["状态"] == "没有找到"
        assert office.sid not in str(office.tool(who, "filter_objects", 对象="申请"))


def test_only_the_consultant_and_supervisors_archive_and_supervisors_may_archive_anyones(office):
    assert office.act(office.other, "archive").status_code == 404
    listed = office.boss.get(f"/api/students/{office.sid}/archive-impact")
    assert [a["id"] for a in listed.json()["applications"]] == [office.aid]
    office.archive(office.boss)
    assert office.boss.post(f"/api/students/{office.sid}/corrections", json={"applicant_type": "local"}).status_code == 403  # 只放宽这几项


def test_creating_a_student_finds_ones_own_archived_namesake_only(office):
    office.archive()
    assert office.other.get(f"/api/students/same-name?name={NAME}").json() == {"students": []}
    [found] = office.mine.get(f"/api/students/same-name?name={NAME}").json()["students"]
    assert (found["id"], found["archived"]) == (office.sid, True)


# ---------- 自动归档 ----------

def daily(office, at):
    """到了某一天的凌晨：登记定时策略并执行完。"""
    st = office.app.state
    with psycopg.connect(st.db_url, autocommit=True) as c:
        due = [t for t in tasks.schedule_due(c, st.projection, at) if t]
        kept = c.execute("SELECT array_agg(id) FROM task WHERE id = ANY(%s::uuid[]) AND params->>'activity_id' = %s", (due, AUTO)).fetchone()[0]
        c.execute("DELETE FROM task WHERE id = ANY(%s::uuid[]) AND params->>'activity_id' <> %s", (due, AUTO))
    assert kept
    worker.drain(st.db_url, st.projection, st.registry, lambda: at + timedelta(days=1), extra=st.task_kinds)


def state(office, sid):
    return office.db.execute("SELECT status, archive_mode FROM student WHERE id = %s", (sid,)).fetchone()


@pytest.mark.parametrize("days, archived", [(0, True), (-1, False)])
def test_two_years_without_anyone_working_on_a_student_archives_automatically(office, monkeypatch, days, archived):
    """整两年的当天归档；系统自己做的重新检查不算（PRD US-0608-AC4）。"""
    now = office.app.state.clock()
    last = now.replace(year=now.year - 2, hour=2) - timedelta(days=days)
    office.db.execute("UPDATE student SET created_on = '2020-01-01'")
    office.db.execute("UPDATE run SET started_at = %s", (last,))
    office.db.execute("UPDATE run SET started_at = now() WHERE actor_id IS NULL AND initiated_by IS NULL")
    daily(office, now)
    assert state(office, office.sid) == (("archived", "automatic") if archived else ("in_service", None))


def test_restoring_starts_the_two_years_again(office):
    now = office.app.state.clock()
    office.archive()
    assert office.act(office.boss, "restore").status_code == 200
    office.db.execute("UPDATE student SET created_on = '2020-01-01'")
    office.db.execute("UPDATE run SET started_at = '2020-01-01' WHERE activity_id <> 'act.apply.restore_student'")
    daily(office, now)
    assert state(office, office.sid)[0] == "in_service"


# ---------- 删除 ----------

def test_deleting_removes_everything_of_the_student_keeps_history_and_nothing_else_changes(office, caplog):
    c, db = office.mine, office.db
    twin = student(c, "另一个学生")
    c.post(f"/api/students/{twin}/background-facts", json={"category": "experience", "content": "别人的经历", "source": "student_verbal"}).raise_for_status()
    open_draft = extract_text(c, office.replay, office.sid, "new")
    mid = db.execute("INSERT INTO conversation_message (conversation_id, seq, question, parts, status, model_version) VALUES"
                     " (%s, 1, %s, %s, 'completed', 't') RETURNING id", (office.conversation, f"{NAME}的雅思够吗", '[{"type": "text", "markdown": "6.5"}]')).fetchone()[0]
    path = Path(office.app.state.data_dir) / db.execute("SELECT path FROM stored_file WHERE id = %s", (office.file,)).fetchone()[0]
    db.execute("DELETE FROM stored_file WHERE id = %s", (office.loose,))  # 与 file 内容相同
    assert office.act(office.boss, "delete").status_code == 409  # 先归档
    office.archive()
    assert office.act(office.mine, "delete").status_code == 403
    impact = office.boss.get(f"/api/students/{office.sid}/deletion-impact").json()
    assert (impact["facts"], impact["applications"], impact["ps_versions"], impact["files"]) == (1, 1, 1, 1)
    r = office.act(office.boss, "delete")
    assert r.status_code == 200, r.text
    assert office.left() == {"student": 1, "background_fact": 1}
    assert office.sid in caplog.text and NAME not in caplog.text  # 从备份恢复后，按日志再删一次
    assert path.exists()  # 提交后由后台任务删除
    worker.drain(office.url, office.p, office.app.state.registry, office.app.state.clock, extra=office.app.state.task_kinds)
    assert not path.exists() and db.execute("SELECT count(*) FROM stored_file").fetchone()[0] == 0
    assert TEXT not in str(db.execute("SELECT params, result FROM task").fetchall())
    assert [x for x, in db.execute("SELECT content->'items' FROM control_draft WHERE id IN (%s, %s)", (office.draft["id"], open_draft["id"]))] == [[], []]
    assert db.execute("SELECT question, parts->0->>'markdown' FROM conversation_message WHERE id = %s", (mid,)).fetchone() == (f"{NAME}的雅思够吗", "6.5")
    for who in (office.mine, office.boss):
        assert who.get(f"/api/students/{office.sid}").status_code == 404
    kept = db.execute("SELECT actor_id::text, started_at IS NOT NULL, request->'target' FROM run WHERE activity_id = 'act.apply.delete_student' AND outcome = 'ok'").fetchall()
    assert kept == [(office.subject(office.boss).user_id, True, ["学生", office.sid])]


def test_operators_never_see_the_name_of_a_deleted_student(office):
    office.db.execute("DELETE FROM run WHERE activity_id = 'act.apply.create_student'")  # 建立时的运行记录早已到期
    office.archive()
    assert office.act(office.boss, "delete").status_code == 200
    watcher = office.login("watcher", "operator")
    runs = watcher.get("/api/runs").json()["runs"]
    assert runs
    for r in office.db.execute("SELECT id::text FROM run").fetchall():
        assert NAME not in watcher.get(f"/api/runs/{r[0]}").text


def test_a_deletion_that_fails_half_way_deletes_nothing(office):
    office.archive()
    before = office.left()

    def broken(conn, owned):
        def after():
            raise RuntimeError("清理失败")
        return after
    office.app.state.registry.forgets(broken)
    with pytest.raises(RuntimeError):
        office.act(office.boss, "delete")
    assert office.left() == before and state(office, office.sid)[0] == "archived"


# ---------- 问 AI 的当前对象，和到期删除 ----------

def test_a_question_cannot_be_asked_about_an_archived_or_deleted_student(office):
    def ask(client, cid):  # noqa: E306
        return client.post(f"/api/conversations/{cid}/messages", json={"question": "他的雅思", "focus": [{"类型": "学生", "id": office.sid, "名称": NAME}]})
    office.archive()
    r = ask(office.mine, office.conversation)
    assert (r.status_code, r.json()["kind"]) == (409, "focus") and "已归档" in r.json()["detail"]
    theirs = office.other.post("/api/conversations").json()["id"]
    assert "归档" not in ask(office.other, theirs).json()["detail"]
    office.act(office.boss, "delete").raise_for_status()
    assert "不存在" in ask(office.mine, office.conversation).json()["detail"]


def expire(office, days):
    st, now = office.app.state, office.app.state.clock()
    office.db.execute("UPDATE task SET updated_at = %s", (now - timedelta(days=days),))
    office.db.execute("UPDATE control_draft SET confirmed_at = %s WHERE status <> 'pending'", (now - timedelta(days=days),))
    office.db.execute("UPDATE stored_file SET created_at = %s", (now - timedelta(days=days),))
    with psycopg.connect(st.db_url, autocommit=True) as c:
        tasks.schedule_daily(c, st.daily_kinds, now + timedelta(days=days))  # 每天只登记一次
    worker.drain(st.db_url, st.projection, st.registry, st.clock, extra=st.task_kinds)


def test_task_contents_finished_drafts_and_unused_files_go_after_180_days(office):
    c, db = office.mine, office.db
    done = extract_text(c, office.replay, office.sid, "new")
    c.post(f"/api/fact-extractions/{done['id']}/discard", json={}).raise_for_status()
    waiting = office.upload(c)
    db.execute("UPDATE task SET status = 'waiting_input' WHERE object_pk = %s", (waiting,))
    pasted = "SELECT count(*) FROM task WHERE params->'inputs'->>'原文' IS NOT NULL"
    files = lambda: {str(i) for i, in db.execute("SELECT id FROM stored_file")}  # noqa: E731
    contents = lambda: {str(i): bool(x) for i, x in db.execute("SELECT id, jsonb_array_length(content->'items') FROM control_draft")}  # noqa: E731
    expire(office, 179)
    assert db.execute(pasted).fetchone()[0] == 2 and files() == {office.file, office.loose, waiting} and contents()[done["id"]]
    expire(office, 181)
    assert db.execute(pasted).fetchone()[0] == 0
    assert files() == {office.file, waiting}  # 稿件引用的、任务还在用的不删
    assert contents() == {done["id"]: False, office.draft["id"]: True}  # 没有处理完的草稿不删
    assert c.get(f"/api/students/{office.sid}").json()["drafts"][0]["id"] == office.draft["id"]
