"""业务活动入口（工单 03 测试边界 1）：用不含业务内容的假投影与假处理函数。
具体业务活动的后置结果、状态转换由工单 04 的基于模型的测试检验，这里不写。"""
from pathlib import Path

import psycopg
import pytest

from server.activity import ActivityRequest, Registry, Rejection, Writes, Row, invoke
from server.db.migrate import migrate
from server.projection import Projection

P = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")
COMMON = "created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), updated_by uuid, row_version int NOT NULL DEFAULT 1, model_version text NOT NULL DEFAULT ''"
SCHEMA = f"""
CREATE TABLE box (id int PRIMARY KEY, color text, capacity int, status text NOT NULL, note text, {COMMON});
CREATE TABLE item (id int PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), weight int, label text, {COMMON});
CREATE TABLE lid (id int PRIMARY KEY, box_id int NOT NULL UNIQUE REFERENCES box(id), material text, {COMMON});
"""
CONSULTANT = ("00000000-0000-0000-0000-000000000001", "consultant")


@pytest.fixture
def conn(empty_db):
    migrate(empty_db)
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute(SCHEMA)
        c.execute("INSERT INTO box (id, color, capacity, status) VALUES (1, 'red', 10, 'open'), (2, 'blue', 10, 'open')")
        yield c


def one(c, sql, *args):
    return c.execute(sql, args).fetchone()


def test_successful_activity_writes_transitions_emits_and_records(conn):
    reg = Registry()

    @reg.handles("act.t.seal")
    def seal(ctx):
        return Writes(rows=[Row("box", ctx.request.target[1], {"note": ctx.request.inputs["备注"]})])

    r = invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {"备注": "好了"}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT status, note, row_version, model_version FROM box WHERE id = 1") == ("sealed", "好了", 2, "fake-1")
    assert r.transition == ("open", "sealed")
    assert one(conn, "SELECT event_id, object_table, object_pk FROM event") == ("evt.t.sealed", "box", "1")
    assert r.events == ["evt.t.sealed"]
    assert one(conn, "SELECT activity_id, outcome, model_version FROM run") == ("act.t.seal", "ok", "fake-1")


def _sealer():
    reg = Registry()

    @reg.handles("act.t.seal")
    def seal(ctx):
        return Writes(rows=[Row("box", ctx.request.target[1], {"note": "x"})])
    return reg


def test_permission_and_precondition_rejections_write_nothing_but_a_run_record(conn):
    reg = _sealer()
    with pytest.raises(Rejection) as ex:
        invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {}, ("00000000-0000-0000-0000-000000000002", "operator"), "page"), conn)
    assert ex.value.kind == "permission"
    with pytest.raises(Rejection) as ex:
        invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 2), {}, CONSULTANT, "page"), conn)
    assert ex.value.kind == "precondition" and ex.value.failed == ["盒子.颜色", "=", "红"]
    assert one(conn, "SELECT count(*) FROM box WHERE note IS NOT NULL OR status <> 'open'") == (0,)
    assert one(conn, "SELECT count(*) FROM event") == (0,)
    assert conn.execute("SELECT outcome, detail->>'kind' FROM run ORDER BY started_at").fetchall() == [
        ("rejected", "permission"), ("rejected", "precondition")]


def _maker(values, table="box"):
    reg = Registry()

    @reg.handles("act.t.make_box")
    def make(ctx):
        return Writes(rows=[Row(table, None, {"id": 5, **values})])
    return reg


def test_creation_gets_fixed_values_from_the_entry_and_starts_the_state_machine(conn):
    r = invoke(P, _maker({"capacity": 3}), ActivityRequest("act.t.make_box", None, {}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT color, capacity, status FROM box WHERE id = 5") == ("red", 3, "open")
    assert r.transition == (None, "open")
    assert one(conn, "SELECT object_pk FROM event") == ("5",)


@pytest.mark.parametrize("values,table", [({"color": "blue"}, "box"), ({"note": "x"}, "box"), ({"weight": 1}, "item")])
def test_writing_outside_the_post_result_is_a_program_error(conn, values, table):
    from server.activity import ScopeError
    with pytest.raises(ScopeError):
        invoke(P, _maker(values, table), ActivityRequest("act.t.make_box", None, {}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT count(*) FROM box") == (2,)
    assert one(conn, "SELECT outcome FROM run") == ("error",)


def test_transition_condition_is_evaluated_on_data_after_the_write(conn):
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (10, 1, 8), (20, 2, 8)")
    reg = Registry()

    @reg.handles("act.t.resize")
    def resize(ctx):
        return Writes(rows=[Row("box", ctx.request.target[1], {"capacity": ctx.request.inputs["容量"]})])

    stay = invoke(P, reg, ActivityRequest("act.t.resize", ("盒子", 1), {"容量": 5}, CONSULTANT, "page"), conn)
    move = invoke(P, reg, ActivityRequest("act.t.resize", ("盒子", 2), {"容量": 20}, CONSULTANT, "page"), conn)
    assert stay.transition is None and move.transition == ("open", "sealed")
    assert conn.execute("SELECT status FROM box ORDER BY id").fetchall() == [("open",), ("sealed",)]


def _resizer():
    reg = Registry()

    @reg.handles("act.t.resize")
    def resize(ctx):
        return Writes(rows=[Row("box", ctx.request.target[1], {"capacity": ctx.request.inputs["容量"]})])
    return reg


@pytest.mark.parametrize("capacity,rule", [(200, "rule.t.max_capacity"), (2, "rule.t.small_sealed")])
def test_violated_constraint_rolls_back_with_rule_id(conn, capacity, rule):
    with pytest.raises(Rejection) as ex:
        invoke(P, _resizer(), ActivityRequest("act.t.resize", ("盒子", 1), {"容量": capacity}, CONSULTANT, "page"), conn)
    assert ex.value.kind == "constraint" and ex.value.rule_id == rule
    assert one(conn, "SELECT capacity, status FROM box WHERE id = 1") == (10, "open")
    assert one(conn, "SELECT outcome, detail->>'rule_id' FROM run") == ("rejected", rule)


def test_flag_rules_do_not_block_and_are_reported(conn):
    r = invoke(P, _resizer(), ActivityRequest("act.t.resize", ("盒子", 1), {"容量": 7}, CONSULTANT, "page"), conn)
    assert r.flags == ["rule.t.odd_note"]


def test_event_registers_policy_tasks_for_reachable_instances_in_the_same_transaction(conn):
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (10, 1, 3), (11, 1, 0), (20, 2, 3)")
    reg = _sealer()
    reg.handles("act.t.label_item")(lambda ctx: Writes())
    r = invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {"备注": "x"}, CONSULTANT, "page"), conn)
    tasks = conn.execute("SELECT kind, params->>'activity_id', object_pk, status FROM task").fetchall()
    assert tasks == [("activity", "act.t.label_item", "10", "pending")]
    assert len(r.tasks) == 1
    assert one(conn, "SELECT detail->'policies_disabled' FROM run") == (["pol.t.not_built"],)


def test_constraint_violation_registers_no_tasks(conn):
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (10, 1, 2)")
    conn.execute("UPDATE box SET capacity = 2 WHERE id = 1")  # 不超重，可封；封好后容量 < 3 违反约束
    reg = _sealer()
    reg.handles("act.t.label_item")(lambda ctx: Writes())
    with pytest.raises(Rejection) as ex:
        invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {}, CONSULTANT, "page"), conn)
    assert ex.value.rule_id == "rule.t.small_sealed"
    assert one(conn, "SELECT count(*) FROM task") == (0,)


def test_policy_task_runs_the_activity_as_system_and_is_blocked_when_rejected(conn):
    from datetime import datetime, timezone
    from server import tasks
    from server.activity import task_handler
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (10, 1, 3), (12, 1, 9)")
    reg = _sealer()

    @reg.handles("act.t.label_item")
    def label(ctx):
        return Writes(rows=[Row("item", ctx.request.target[1], {"label": "已贴"})])

    invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {}, CONSULTANT, "page"), conn)
    handlers = {"activity": task_handler(P, reg)}
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    while tasks.run_one(conn, handlers, now):
        pass
    assert conn.execute("SELECT object_pk, status, rule_id FROM task ORDER BY object_pk").fetchall() == [
        ("10", "done", None), ("12", "blocked", "act.t.label_item")]
    assert one(conn, "SELECT label FROM item WHERE id = 10") == ("已贴",)
    assert one(conn, "SELECT actor, via FROM run WHERE activity_id = 'act.t.label_item' AND outcome = 'ok'") == ("system", "policy")


def _adder():
    reg = Registry()

    @reg.handles("act.t.add_item")
    def add(ctx):
        return Writes(rows=[Row("item", None, {"id": 30, "box_id": ctx.request.target[1], "weight": 1})])
    return reg


def test_creation_checks_precondition_on_the_owning_instance_and_emits_on_the_new_row(conn):
    conn.execute("UPDATE box SET status = 'sealed' WHERE id = 2")
    with pytest.raises(Rejection):
        invoke(P, _adder(), ActivityRequest("act.t.add_item", ("盒子", 2), {}, CONSULTANT, "page"), conn)
    invoke(P, _adder(), ActivityRequest("act.t.add_item", ("盒子", 1), {}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT object_table, object_pk FROM event") == ("item", "30")


def test_precondition_is_never_skipped_for_lack_of_a_target(conn):
    with pytest.raises(Exception) as ex:
        invoke(P, _adder(), ActivityRequest("act.t.add_item", None, {}, CONSULTANT, "page"), conn)
    assert not isinstance(ex.value, Rejection)  # 调用方的程序错误
    assert one(conn, "SELECT count(*) FROM item") == (0,)


def test_owner_foreign_key_is_writable_only_when_inserting(conn):
    from server.activity import ScopeError
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (10, 1, 3)")
    reg = Registry()
    reg.handles("act.t.move_item")(lambda ctx: Writes(rows=[Row("item", 10, {"box_id": 2})]))
    with pytest.raises(ScopeError):
        invoke(P, reg, ActivityRequest("act.t.move_item", ("物品", 10), {}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT box_id FROM item WHERE id = 10") == (1,)
