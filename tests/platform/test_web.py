"""接口外壳（工单 05 测试边界 2）：入口拦截映射到 403/409/422、同源写请求、幂等键、row_version 冲突、越权与不存在同结果。
用假投影、假处理函数和测试库。"""
import psycopg
import pytest
from fastapi import Body, Depends, Request
from fastapi.testclient import TestClient

from server import web
from server.registration import Row, Writes
from server.db.migrate import migrate
from server.main import login
from server.web import app as web_app

from .fake_app import P, Registry, grants
from .test_mbt import SCHEMA


@pytest.fixture
def client(empty_db):
    migrate(empty_db)
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute(SCHEMA)
        c.execute("INSERT INTO box (color, capacity, status) VALUES ('red', 10, 'open'), ('blue', 10, 'open'), ('red', 1, 'open')")
    reg = Registry()
    reg.grants = grants(read=("box", "workbench_items", "task_status", "task_retry", "task_pasted_text"))
    reg.handles("act.t.seal")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"note": "封"})]))
    reg.handles("act.t.resize")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"capacity": ctx.request.inputs["容量"]})]))
    app = web_app.build(empty_db, P, reg)

    @app.state.api.post("/boxes/{id}/seal", operation_id="seal")
    def seal(id: int, request: Request):
        return web.command(request, "act.t.seal", ("盒子", id), {})

    @app.state.api.post("/boxes/{id}/resize", operation_id="resize")
    def resize(id: int, request: Request, capacity: int = Body(embed=True, title="容量")):
        return web.command(request, "act.t.resize", ("盒子", id), {"容量": capacity})

    @app.state.api.get("/boxes/{id}", operation_id="box")
    def box(id: int, s=Depends(app.state.dep_subject)):
        if id != 1:  # 假的范围：只有 1 号对当前用户可见
            raise web.NotVisible()
        return {"id": 1}

    web_app.finish(app)
    return TestClient(app)


def test_rejections_map_to_status_codes_and_bodies(client):
    c = login(client, "consultant")
    r = c.post("/api/boxes/2/seal")
    assert r.status_code == 409 and r.json()["activity_id"] == "act.t.seal" and r.json()["failed"] == ["盒子.颜色", "=", "红"]
    r = c.post("/api/boxes/1/resize", json={"capacity": 200})
    assert r.status_code == 422 and r.json()["rule_id"] == "rule.t.max_capacity"
    r = login(client, "operator").post("/api/boxes/1/seal")
    assert r.status_code == 403 and r.json()["kind"] == "permission"
    r = c.post("/api/boxes/1/seal")
    assert r.status_code == 200 and r.json()["transition"] == ["open", "sealed"] and r.json()["model_version"] == "fake-1"


def test_cross_site_writes_are_refused(client):
    c = login(client, "consultant")
    assert c.post("/api/boxes/1/seal", headers={"origin": "https://evil.example"}).status_code == 403
    with psycopg.connect(client.app.state.db_url) as db:
        assert db.execute("SELECT status FROM box WHERE id = 1").fetchone() == ("open",)


def test_same_idempotency_key_returns_the_original_receipt_and_conflicts_on_other_params(client):
    c = login(client, "consultant")
    first = c.post("/api/boxes/1/resize", json={"capacity": 20}, headers={"idempotency-key": "k1"})
    again = c.post("/api/boxes/1/resize", json={"capacity": 20}, headers={"idempotency-key": "k1"})
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    with psycopg.connect(client.app.state.db_url) as db:
        assert db.execute("SELECT row_version FROM box WHERE id = 1").fetchone() == (2,)  # 只执行了一次
    assert c.post("/api/boxes/1/resize", json={"capacity": 30}, headers={"idempotency-key": "k1"}).status_code == 409


def test_receipts_past_their_time_are_deleted_and_the_rest_are_kept(client):
    c, st = login(client, "consultant"), client.app.state
    c.post("/api/boxes/1/resize", json={"capacity": 20}, headers={"idempotency-key": "old"}).raise_for_status()
    c.post("/api/boxes/1/resize", json={"capacity": 21}, headers={"idempotency-key": "new"}).raise_for_status()
    with psycopg.connect(st.db_url, autocommit=True) as db:
        db.execute("UPDATE idempotency_key SET expires_at = now() - interval '1 hour' WHERE key = 'old'")
        (kind,) = st.daily_kinds
        st.task_kinds[kind](db, {})
        assert db.execute("SELECT key FROM idempotency_key").fetchall() == [("new",)]


def test_rejected_command_leaves_no_receipt_so_the_key_can_be_retried(client):
    c = login(client, "consultant")
    assert c.post("/api/boxes/1/resize", json={"capacity": 200}, headers={"idempotency-key": "k2"}).status_code == 422
    assert c.post("/api/boxes/1/resize", json={"capacity": 200}, headers={"idempotency-key": "k2"}).status_code == 422


def test_stale_row_version_is_a_conflict(client):
    c = login(client, "consultant")
    assert c.post("/api/boxes/1/resize", json={"capacity": 20}, headers={"if-match": "1"}).status_code == 200
    r = c.post("/api/boxes/1/resize", json={"capacity": 30}, headers={"if-match": "1"})
    assert r.status_code == 409 and r.json()["kind"] == "stale"


def test_not_visible_and_missing_objects_look_the_same(client):
    c = login(client, "consultant")
    a, b = c.get("/api/boxes/2"), c.get("/api/boxes/999")
    assert a.status_code == b.status_code == 404 and a.json() == b.json()


def test_command_on_a_missing_target_is_not_found(client):
    c = login(client, "consultant")
    r = c.post("/api/boxes/999/seal")
    assert r.status_code == 404 and r.json() == c.get("/api/boxes/999").json()


def test_task_status_can_be_polled_and_missing_tasks_are_not_found(client):
    from server import tasks
    with psycopg.connect(client.app.state.db_url, autocommit=True) as db:
        tid = tasks.enqueue(db, "activity", {"activity_id": "act.t.seal", "target": ["盒子", 1]}, "poll-1", obj=("box", 1))
    c = login(client, "consultant")
    r = c.get(f"/api/tasks/{tid}")
    assert r.status_code == 200
    assert r.json() == {"id": tid, "status": "pending", "attempts": 0, "error": None, "object": ["box", "1"], "run_id": None}
    assert c.get("/api/tasks/00000000-0000-0000-0000-000000000000").status_code == 404


def test_a_task_that_split_reports_its_subtasks_and_is_done_only_when_they_are(client):
    """拆分出子任务的任务，自己很快做完；页面要看到的是整批的结果。"""
    import json
    from server import tasks
    c = login(client, "consultant")
    with psycopg.connect(client.app.state.db_url, autocommit=True) as db:
        kids = [tasks.enqueue(db, "x", {}, f"kid{i}") for i in range(2)]
        mid = tasks.enqueue(db, "x", {}, "mid")
        top = tasks.enqueue(db, "x", {}, "top")

        def put(tid, status, split=None):
            db.execute("UPDATE task SET status = %s, result = %s WHERE id = %s", (status, json.dumps({"split": split} if split else {}), tid))
        put(top, "done", [mid])
        put(mid, "done", kids)
        put(kids[0], "done")
        r = c.get(f"/api/tasks/{top}").json()
        assert (r["status"], r["subtasks"]) == ("running", {"total": 2, "done": 1, "failed": 0})
        put(kids[1], "failed")
        r = c.get(f"/api/tasks/{top}").json()
        assert (r["status"], r["subtasks"]) == ("failed", {"total": 2, "done": 1, "failed": 1})


def test_a_failed_task_can_be_retried_by_hand_and_only_a_failed_one(client):
    from server import tasks
    c = login(client, "consultant")
    with psycopg.connect(client.app.state.db_url, autocommit=True) as db:
        tid = tasks.enqueue(db, "x", {}, "retry-1")
        assert c.post(f"/api/tasks/{tid}/retry").status_code == 409
        db.execute("UPDATE task SET status = 'failed', attempts = 3, error = 'RuntimeError' WHERE id = %s", (tid,))
    assert c.post(f"/api/tasks/{tid}/retry").status_code == 200
    r = c.get(f"/api/tasks/{tid}").json()
    assert (r["status"], r["attempts"], r["error"]) == ("pending", 0, None)

