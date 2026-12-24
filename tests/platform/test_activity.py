"""业务活动入口（工单 03 测试边界 1）：用不含业务内容的假投影与假处理函数。
具体业务活动的后置结果、状态转换由工单 04 的基于模型的测试检验，这里不写。"""
from pathlib import Path

import psycopg
import pytest

from server.activity import COMPUTE, ActivityRequest, Rejection, Writes, Row, invoke
from server.auth import Subject
from server.db.migrate import migrate
from server.projection import Projection

from .fake_app import Registry

P = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")
COMMON = "created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), updated_by uuid, row_version int NOT NULL DEFAULT 1, model_version text NOT NULL DEFAULT ''"
SCHEMA = f"""
CREATE TABLE box (id int PRIMARY KEY, color text, capacity int, status text NOT NULL, note text, {COMMON});
CREATE TABLE item (id int PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), weight int, label text, {COMMON});
CREATE TABLE lid (id int PRIMARY KEY, box_id int NOT NULL UNIQUE REFERENCES box(id), material text, {COMMON});
CREATE TABLE tag (id int PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), word text, {COMMON});
CREATE TABLE item__tag (item_id int NOT NULL REFERENCES item(id) ON DELETE CASCADE,
                        tag_id int NOT NULL REFERENCES tag(id) ON DELETE CASCADE, PRIMARY KEY (item_id, tag_id));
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


def test_item_scope_constraint_withholds_only_the_violating_item(conn):
    """逐项约束（Q-232）：违反的项不写入，其余照写，活动不被拒绝；处理函数可先问同一规则。"""
    from server import rules
    conn.execute("INSERT INTO item (id, box_id, weight, label) VALUES (1, 1, 1, 'cup'), (2, 1, 1, 'pot')")
    reg = Registry()
    seen = {}

    @reg.handles("act.t.pack")
    def pack(ctx):
        box = ("盒子", 1)
        seen["cup"] = rules.check_item(ctx.projection, "act.t.pack", box, "cup", ctx.request.inputs, ctx.conn)
        seen["lamp"] = rules.check_item(ctx.projection, "act.t.pack", box, "lamp", ctx.request.inputs, ctx.conn)
        return Writes(rows=[Row("item", 1, {"weight": 9}, item=(box, "cup")),
                            Row("box", 1, {"note": "packed"}, item=(box, "lamp"))])

    r = invoke(P, reg, ActivityRequest("act.t.pack", None, {}, CONSULTANT, "page"), conn)
    assert seen == {"cup": ["rule.t.keep_named"], "lamp": []}
    assert one(conn, "SELECT weight FROM item WHERE id = 1") == (1,)
    assert one(conn, "SELECT note FROM box WHERE id = 1") == ("packed",)
    assert r.withheld == [("rule.t.keep_named", "cup")]
    assert one(conn, "SELECT outcome, detail->'withheld' FROM run") == ("ok", [["rule.t.keep_named", "cup"]])


def test_activity_on_a_member_locks_the_root_of_its_consistency_boundary(conn, empty_db):
    """组合成员上的活动锁一致性边界的根对象行：根被别的事务锁住时等待（这里用锁超时观察）。"""
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (1, 1, 1)")
    reg = Registry()
    reg.handles("act.t.label_item")(lambda ctx: Writes(rows=[Row("item", 1, {"label": "x"})]))
    SYSTEM = (None, "system")
    with psycopg.connect(empty_db) as other:
        other.execute("SELECT 1 FROM box WHERE id = 1 FOR UPDATE")
        conn.execute("SET lock_timeout = '200ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            invoke(P, reg, ActivityRequest("act.t.label_item", ("物品", 1), {}, SYSTEM, "policy"), conn)
        other.rollback()
    conn.execute("RESET lock_timeout")
    invoke(P, reg, ActivityRequest("act.t.label_item", ("物品", 1), {}, SYSTEM, "policy"), conn)
    assert one(conn, "SELECT label FROM item WHERE id = 1") == ("x",)


def test_members_are_removed_one_by_one_and_only_under_the_current_root(conn):
    """移除组合成员（Q-215）：只按标识移除当前根对象下、本活动写的表中的成员；别的根下的拒绝。"""
    from server.activity import ScopeError
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (1, 1, 1), (2, 1, 1), (3, 2, 1)")

    def unpack(*pks):
        reg = Registry()
        reg.handles("act.t.unpack")(lambda ctx: Writes(removes=[("item", pk) for pk in pks]))
        return invoke(P, reg, ActivityRequest("act.t.unpack", ("盒子", 1), {}, CONSULTANT, "page"), conn)

    r = unpack(1)
    assert conn.execute("SELECT id FROM item ORDER BY id").fetchall() == [(2,), (3,)]
    assert r.removed == {"item": [1]}
    with pytest.raises(ScopeError):
        unpack(3)  # 另一个盒子的物品
    with pytest.raises(ScopeError):
        unpack(99)  # 不存在
    assert conn.execute("SELECT id FROM item ORDER BY id").fetchall() == [(2,), (3,)]


def test_removal_accepts_a_target_key_given_as_text(conn):
    """任务参数是 JSON，目标主键以文本给出；与库中取出的主键类型不同也是同一个根。"""
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (1, 1, 1)")
    reg = Registry()
    reg.handles("act.t.unpack")(lambda ctx: Writes(removes=[("item", 1)]))
    r = invoke(P, reg, ActivityRequest("act.t.unpack", ("盒子", "1"), {}, CONSULTANT, "page"), conn)
    assert r.removed == {"item": [1]}


def _retag(conn, rows=(), removes=(), target=1):
    reg = Registry()
    reg.handles("act.t.retag")(lambda ctx: Writes(rows=list(rows), removes=list(removes)))
    return invoke(P, reg, ActivityRequest("act.t.retag", ("物品", target), {}, CONSULTANT, "page"), conn)


def test_links_in_an_association_table_are_added_and_removed_by_their_ends(conn):
    """多对多引用关系（Q-239）：关联表没有自己的主键，按两端插入（重复插入无副作用）、按两端解除。"""
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (1, 1, 1)")
    conn.execute("INSERT INTO tag (id, box_id) VALUES (1, 1), (2, 1)")
    link = lambda t: Row("item__tag", None, {"item_id": 1, "tag_id": t})
    r = _retag(conn, rows=[link(1), link(2), link(2)])
    assert conn.execute("SELECT item_id, tag_id FROM item__tag ORDER BY tag_id").fetchall() == [(1, 1), (1, 2)]
    assert r.written == {"item__tag": [{"item_id": 1, "tag_id": 1}, {"item_id": 1, "tag_id": 2}, {"item_id": 1, "tag_id": 2}]}
    r = _retag(conn, removes=[("item__tag", {"item_id": 1, "tag_id": 1})])
    assert conn.execute("SELECT item_id, tag_id FROM item__tag").fetchall() == [(1, 2)]
    assert r.removed == {"item__tag": [{"item_id": 1, "tag_id": 1}]}


def test_links_must_stay_under_the_current_root(conn):
    from server.activity import ScopeError
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (1, 1, 1), (2, 2, 1)")
    conn.execute("INSERT INTO tag (id, box_id) VALUES (1, 1), (3, 2)")
    with pytest.raises(ScopeError):
        _retag(conn, rows=[Row("item__tag", None, {"item_id": 1, "tag_id": 3})])  # 另一个盒子的标签
    with pytest.raises(ScopeError):
        _retag(conn, rows=[Row("item__tag", None, {"item_id": 2, "tag_id": 3})])  # 两端都在别的盒子下
    assert one(conn, "SELECT count(*) FROM item__tag") == (0,)


def test_an_activity_removes_members_it_declares_even_without_writing_them(conn):
    """后置结果的 removes（Q-239）：活动可删除声明过的对象，即使不写该表；仍只限当前根下。"""
    from server.activity import ScopeError
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (1, 1, 1)")
    conn.execute("INSERT INTO tag (id, box_id) VALUES (1, 1), (3, 2)")
    conn.execute("INSERT INTO item__tag VALUES (1, 1)")
    r = _retag(conn, removes=[("tag", 1)])
    assert r.removed == {"tag": [1]}
    assert conn.execute("SELECT id FROM tag").fetchall() == [(3,)]
    assert one(conn, "SELECT count(*) FROM item__tag") == (0,)
    with pytest.raises(ScopeError):
        _retag(conn, removes=[("tag", 3)])
    with pytest.raises(ScopeError):
        _retag(conn, removes=[("box", 2)])  # 没有声明


@pytest.mark.parametrize("failures,ok", [(1, True), (2, False)])
def test_deadlock_or_serialization_failure_is_retried_once(conn, failures, ok):
    reg = Registry()
    calls = []

    @reg.handles("act.t.seal")
    def seal(ctx):
        calls.append(1)
        if len(calls) <= failures:
            raise psycopg.errors.DeadlockDetected("模拟死锁")
        return Writes(rows=[Row("box", 1, {"note": "x"})])

    req = ActivityRequest("act.t.seal", ("盒子", 1), {}, CONSULTANT, "page")
    if ok:
        invoke(P, reg, req, conn)
        assert one(conn, "SELECT note FROM box WHERE id = 1") == ("x",)
    else:
        with pytest.raises(psycopg.errors.DeadlockDetected):
            invoke(P, reg, req, conn)
    assert len(calls) == 2


def test_an_extension_is_registered_with_the_way_it_is_implemented():
    from server.activity import RegistryError
    with pytest.raises(RegistryError):
        Registry().provides("ext.t.measure", "别的方式")


def test_check_registry_finds_missing_handlers_and_unknown_activities():
    from server.activity import RegistryError, check_registry
    reg = Registry()
    reg.handles("act.t.seal")(lambda ctx: Writes())
    check_registry(P, reg, ["act.t.seal"])
    with pytest.raises(RegistryError, match="act.t.resize"):
        check_registry(P, reg, ["act.t.seal", "act.t.resize"])  # 声明了却没有处理函数
    reg.handles("act.t.renamed")(lambda ctx: Writes())
    with pytest.raises(RegistryError, match="act.t.renamed"):
        check_registry(P, reg, ["act.t.seal"])  # 处理函数挂在投影里没有的活动上


def _with_events(when):
    """封箱事件带“原因”；封箱时给每件物品贴标签的策略另看事件的内容。"""
    import json
    data = json.loads(Path(__file__).with_name("fake_projection.json").read_text(encoding="utf-8"))
    data["events"] = {"evt.t.sealed": ["原因"]}
    next(x for x in data["policies"] if x["id"] == "pol.t.label_on_seal")["when"] = when
    return Projection(data)


@pytest.mark.parametrize("payload,registered", [({"原因": "搬家"}, True), ({"原因": "丢弃"}, False), ({}, False)])
def test_a_policy_condition_reads_the_data_the_event_carries(conn, payload, registered):
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (10, 1, 5)")
    reg = Registry()
    reg.handles("act.t.seal")(lambda ctx: Writes(rows=[Row("box", 1, {"note": "x"})], payload=payload))
    reg.handles("act.t.label_item")(lambda ctx: Writes())
    r = invoke(_with_events(["事件.原因", "=", "搬家"]), reg, ActivityRequest("act.t.seal", ("盒子", 1), {}, CONSULTANT, "page"), conn)
    assert bool(r.tasks) is registered


def test_an_event_carries_only_the_data_the_model_declares(conn):
    from server.activity import ScopeError
    reg = Registry()
    reg.handles("act.t.seal")(lambda ctx: Writes(rows=[Row("box", 1, {"note": "x"})], payload={"没登记的": 1}))
    with pytest.raises(ScopeError, match="没登记的"):
        invoke(_with_events(None), reg, ActivityRequest("act.t.seal", ("盒子", 1), {}, CONSULTANT, "page"), conn)


def test_event_without_an_instance_registers_an_untargeted_task_with_the_event_payload(conn):
    """事件没有所属实例时（Q-233），策略登记不带目标的任务，事件内容作为任务输入。"""
    reg = Registry()
    reg.handles("act.t.ask")(lambda ctx: Writes(payload={"部件": "lamp"}))
    reg.handles("act.t.pack")(lambda ctx: Writes())
    r = invoke(P, reg, ActivityRequest("act.t.ask", None, {}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT object_table, object_pk, payload FROM event") == (None, None, {"部件": "lamp"})
    params = one(conn, "SELECT params FROM task WHERE id = %s", r.tasks[0])[0]
    assert (params["activity_id"], params["target"], params["inputs"]) == ("act.t.pack", None, {"部件": "lamp"})


def test_untargeted_task_is_split_by_the_registered_splitter_into_idempotent_subtasks(conn):
    """拆分函数（Q-233）：不带目标的任务按业务模块的拆分函数拆成子任务；重复执行不重复登记；子任务照常执行活动。"""
    from datetime import datetime, timezone
    from server import tasks
    from server.activity import task_handler
    reg = Registry()
    reg.handles("act.t.pack")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"note": ctx.request.inputs["部件"]})]))
    reg.splits("act.t.pack")(lambda conn, p, inputs: [(("盒子", 1), {"部件": "a"}), (("盒子", 2), {"部件": "b"})])
    handlers = {"activity": task_handler(P, reg)}
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    tasks.enqueue(conn, "activity", {"activity_id": "act.t.pack", "target": None, "inputs": {}, "batch": "2027-01"}, "k1")
    while tasks.run_one(conn, handlers, now):
        pass
    assert conn.execute("SELECT id, note FROM box ORDER BY id").fetchall() == [(1, "a"), (2, "b")]
    assert one(conn, "SELECT count(*) FROM task WHERE status = 'done'") == (3,)
    assert one(conn, "SELECT count(*) FROM run WHERE activity_id = 'act.t.pack'") == (2,)
    # 同一批次再登记一次拆分：子任务幂等，不重复
    tasks.enqueue(conn, "activity", {"activity_id": "act.t.pack", "target": None, "inputs": {}, "batch": "2027-01"}, "k2")
    while tasks.run_one(conn, handlers, now):
        pass
    assert one(conn, "SELECT count(*) FROM task") == (4,)


def test_handlers_call_extensions_through_the_entry_and_only_those_serving_the_activity(conn):
    """扩展点经入口给的上下文调用（Q-236）：输出用模型名称，平台按投影换成列；没服务本活动的扩展点不能调。"""
    from server.activity import ScopeError
    reg = Registry()
    reg.provides("ext.t.measure", COMPUTE)(lambda inputs: {"盒子": {"容量": 42}})

    @reg.handles("act.t.resize")
    def resize(ctx):
        out = ctx.extension("ext.t.measure")({"盒子": {"颜色": "红"}})
        return Writes(rows=[Row("box", ctx.request.target[1], ctx.projection.columns("盒子", out["盒子"]))])

    invoke(P, reg, ActivityRequest("act.t.resize", ("盒子", 1), {}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT capacity FROM box WHERE id = 1") == (42,)
    reg.handles("act.t.ghost")(lambda ctx: ctx.extension("ext.t.measure")({}) and Writes())
    with pytest.raises(ScopeError, match="ext.t.measure"):
        invoke(P, reg, ActivityRequest("act.t.ghost", ("盒子", 1), {}, CONSULTANT, "page"), conn)


def test_extensions_can_be_replaced_for_testing():
    reg = Registry()
    reg.provides("ext.t.measure", COMPUTE)(lambda inputs: {"盒子": {"容量": 1}})
    fake = reg.with_extensions({"ext.t.measure": lambda inputs: {"盒子": {"容量": 2}}})
    assert fake.extension("ext.t.measure")({})["盒子"]["容量"] == 2
    assert reg.extension("ext.t.measure")({})["盒子"]["容量"] == 1


def test_check_registry_finds_extensions_missing_from_the_projection():
    from server.activity import RegistryError, check_registry
    reg = Registry()
    reg.provides("ext.t.gone", COMPUTE)(lambda inputs: {})
    with pytest.raises(RegistryError, match="ext.t.gone"):
        check_registry(P, reg, [])


def test_availability_reports_permission_and_the_failed_precondition_without_writing(conn):
    """页面按钮可不可用（界面约定 Q-138）：按授权和前置条件判断，不执行、不留运行记录；不可用时给出拦下的规则或条件。"""
    from server.activity import available
    CAN = Subject("1", "", ("consultant",))
    assert available(P, Registry(), conn, "act.t.seal", ("盒子", 1), CAN) == {"ok": True}
    assert available(P, Registry(), conn, "act.t.seal", ("盒子", 1), Subject("2", "", ("operator",))) == {
        "ok": False, "kind": "permission"}
    assert available(P, Registry(), conn, "act.t.seal", ("盒子", 2), CAN) == {
        "ok": False, "kind": "precondition", "failed": ["盒子.颜色", "=", "红"]}
    assert one(conn, "SELECT count(*) FROM run") == (0,)


def test_item_scope_constraint_with_a_protected_object_withholds_only_writes_to_that_object(conn):
    """逐项约束写明保护的对象时（Q-237），只拦写该对象的那一项；同一项写到别的对象照常写入。"""
    conn.execute("INSERT INTO item (id, box_id, weight, label) VALUES (1, 1, 1, 'cup')")
    reg = Registry()
    box = ("盒子", 1)
    reg.handles("act.t.pack_box")(lambda ctx: Writes(rows=[Row("item", 1, {"weight": 9}, item=(box, "cup")),
                                                           Row("box", 1, {"note": "packed"}, item=(box, "cup"))]))
    r = invoke(P, reg, ActivityRequest("act.t.pack_box", None, {}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT weight FROM item WHERE id = 1") == (9,)
    assert one(conn, "SELECT note FROM box WHERE id = 1") == (None,)
    assert r.withheld == [("rule.t.keep_named_box", "cup")]



def test_the_run_records_who_acted_and_model_calls_inside_belong_to_it(conn):
    from server import llm
    reg, seen = Registry(), []

    @reg.handles("act.t.seal")
    def seal(ctx):
        seen.append(llm.current_run())  # 处理函数里的大模型调用经 llm 出口取当前运行 ID
        return Writes(rows=[Row("box", ctx.request.target[1], {"note": "x"})])

    r = invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {}, CONSULTANT, "page"), conn)
    assert seen == [r.run_id] and llm.current_run() is None
    assert one(conn, "SELECT actor, actor_id::text FROM run WHERE id = %s", r.run_id) == ("consultant", CONSULTANT[0])
    with pytest.raises(Rejection):
        invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {}, CONSULTANT, "page"), conn)  # 已封好
    assert one(conn, "SELECT actor_id::text FROM run WHERE outcome = 'rejected'") == (CONSULTANT[0],)


@pytest.mark.parametrize("fault, outcome, status", [("rule", "rejected", "blocked"), ("bug", "error", "pending")])
def test_a_background_activity_that_does_not_go_through_still_leaves_a_run_record(conn, fault, outcome, status):
    """任务失败时整个事务回滚，运行记录要留下来，否则观测台看不到后台的失败。"""
    from datetime import datetime, timezone
    from server import tasks
    from server.activity import task_handler
    conn.execute("INSERT INTO item (id, box_id, weight) VALUES (12, 1, 9), (10, 1, 3)")
    reg = Registry()

    @reg.handles("act.t.label_item")
    def label(ctx):
        raise RuntimeError("坏了")

    pk = "12" if fault == "rule" else "10"
    tasks.enqueue(conn, "activity", {"activity_id": "act.t.label_item", "target": ["物品", pk]}, "k")
    tasks.run_one(conn, {"activity": task_handler(P, reg)}, datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert one(conn, "SELECT status FROM task") == (status,)
    assert conn.execute("SELECT activity_id, outcome FROM run").fetchall() == [("act.t.label_item", outcome)]


def test_a_run_starts_when_the_work_starts_not_when_it_is_written(conn, empty_db):
    reg, seen = Registry(), []

    @reg.gathers("act.t.seal")
    def look(ctx):
        with psycopg.connect(empty_db) as other:
            seen.append(one(other, "SELECT clock_timestamp() FROM pg_sleep(0.05)")[0])

    reg.handles("act.t.seal")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"note": "x"})]))
    invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT started_at FROM run")[0] < seen[0]


def test_slow_gathering_happens_before_the_transaction_and_conditions_are_checked_again_after_it(conn, empty_db):
    """抓网页、调大模型在事务外：期间不锁数据，别人能改；写入前按最新数据重新检查。"""
    reg = Registry()

    @reg.gathers("act.t.seal")
    def look(ctx):
        with psycopg.connect(empty_db) as other:
            other.execute("SELECT 1 FROM box WHERE id = 1 FOR UPDATE NOWAIT")
            other.execute("UPDATE box SET color = %s WHERE id = 1", (ctx.request.inputs["改成"],))
        return "取到的内容"

    @reg.handles("act.t.seal")
    def seal(ctx):
        return Writes(rows=[Row("box", ctx.request.target[1], {"note": ctx.gathered})])

    with pytest.raises(Rejection) as ex:
        invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {"改成": "blue"}, CONSULTANT, "page"), conn)
    assert ex.value.kind == "precondition"
    conn.execute("UPDATE box SET color = 'red' WHERE id = 1")
    invoke(P, reg, ActivityRequest("act.t.seal", ("盒子", 1), {"改成": "red"}, CONSULTANT, "page"), conn)
    assert one(conn, "SELECT note, status FROM box WHERE id = 1") == ("取到的内容", "sealed")
    assert conn.execute("SELECT outcome FROM run ORDER BY started_at").fetchall() == [("rejected",), ("ok",)]
