"""规则取数（工单 02 测试边界 2）：假投影 + 测试库，检查成员路径取数、沿关联取数、缺数据时的取值。
表达式本身的正确性由 model/cases.yaml 的关键例子保证，这里不重复。"""
from datetime import date
from pathlib import Path

import psycopg
import pytest

from server.projection import Projection
from server import rules

P = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")

SCHEMA = """
CREATE TABLE box (id int PRIMARY KEY, color text, capacity int, status text NOT NULL);
CREATE TABLE item (id int PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), weight int, label text);
CREATE TABLE lid (id int PRIMARY KEY, box_id int NOT NULL UNIQUE REFERENCES box(id), material text);
CREATE TABLE box_tag (id serial PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), tag text NOT NULL);
CREATE TABLE fact_box_inspected (box_id int PRIMARY KEY REFERENCES box(id), value text NOT NULL);
"""


@pytest.fixture
def conn(empty_db):
    with psycopg.connect(empty_db) as c:
        c.execute(SCHEMA)
        yield c


def box(c, id, color="red", capacity=10, status="open", weights=()):
    c.execute("INSERT INTO box VALUES (%s, %s, %s, %s)", (id, color, capacity, status))
    for i, w in enumerate(weights):
        c.execute("INSERT INTO item VALUES (%s, %s, %s, %s)", (id * 100 + i, id, w, f"i{i}"))


def test_fact_reads_collection_through_relation_and_returns_value_key(conn):
    box(conn, 1, capacity=10, weights=[3, 4])
    box(conn, 2, capacity=10, weights=[3, 12])
    assert rules.fact(P, "fact.t.overweight", ("盒子", 1), conn).value == "no"
    v = rules.fact(P, "fact.t.overweight", ("盒子", 2), conn)
    assert v.value == "yes" and v.model_version == "fake-1"


def test_fact_depending_on_another_fact_is_computed_recursively(conn):
    box(conn, 1, weights=[3])
    box(conn, 2, weights=[30])
    box(conn, 3, status="sealed", weights=[3])
    assert [rules.fact(P, "fact.t.sealable", ("盒子", i), conn).value for i in (1, 2, 3)] == ["yes", "no", "no"]


def test_precondition_reports_first_failed_subcondition(conn):
    box(conn, 1)
    box(conn, 2, color="blue")
    ok = rules.check_pre(P, "act.t.seal", ("盒子", 1), {}, conn)
    assert ok.result == "yes" and ok.failed is None
    no = rules.check_pre(P, "act.t.seal", ("盒子", 2), {}, conn)
    assert no.result == "no" and no.failed == ["盒子.颜色", "=", "红"]


def test_null_column_is_not_recorded_rather_than_missing(conn):
    box(conn, 1, color=None)
    v = rules.check_pre(P, "act.t.seal", ("盒子", 1), {}, conn)
    assert v.result == "no" and v.missing == []


def test_retained_fact_is_read_from_fact_table_and_missing_when_absent(conn):
    box(conn, 1)
    box(conn, 2)
    conn.execute("INSERT INTO fact_box_inspected VALUES (1, 'yes')")
    assert rules.check_pre(P, "act.t.weigh", ("盒子", 1), {}, conn).result == "yes"
    v = rules.check_pre(P, "act.t.weigh", ("盒子", 2), {}, conn)
    assert v.result == "missing" and v.missing == ["盒子.已检查"]


def test_reference_to_related_object_follows_to_one_path(conn):
    box(conn, 1, color="blue", weights=[3])
    box(conn, 2, color="red", weights=[3])
    assert rules.check_pre(P, "act.t.relabel", ("物品", 100), {}, conn).result == "yes"
    assert rules.check_pre(P, "act.t.relabel", ("物品", 200), {}, conn).result == "no"


def test_text_only_precondition_is_not_evaluated(conn):
    box(conn, 1)
    v = rules.check_pre(P, "act.t.note", ("盒子", 1), {}, conn)
    assert v.result == "yes" and v.unformalized


def test_predict_matches_check_pre_and_does_not_write(conn):
    box(conn, 1, color="blue")
    assert rules.predict(P, "act.t.seal", ("盒子", 1), {}, conn) == rules.check_pre(P, "act.t.seal", ("盒子", 1), {}, conn)


def test_one_to_one_with_foreign_key_on_the_other_table(conn):
    box(conn, 1)
    box(conn, 2)
    conn.execute("INSERT INTO lid VALUES (10, 1, '木')")
    assert rules.check_pre(P, "act.t.ship", ("盒子", 1), {}, conn).result == "yes"
    assert rules.check_pre(P, "act.t.ship", ("盒子", 2), {}, conn).result == "no"


def test_list_member_stored_in_child_table(conn):
    box(conn, 1)
    box(conn, 2)
    conn.execute("INSERT INTO box_tag (box_id, tag) VALUES (1, '易碎'), (1, '加急')")
    assert rules.check_pre(P, "act.t.fragile", ("盒子", 1), {}, conn).result == "yes"
    assert rules.check_pre(P, "act.t.untagged", ("盒子", 1), {}, conn).result == "no"
    assert rules.check_pre(P, "act.t.untagged", ("盒子", 2), {}, conn).result == "yes"


def test_system_parameter_comes_from_the_registered_provider_unless_given(conn):
    """系统参数（如“今天”）由业务模块登记提供方，按目标实例给值；调用方给出的（测试固定日期）优先；没有提供方即信息不足。"""
    seen = []

    def provider(p, target, c):
        seen.append(target)
        return 10 if target[1] == 1 else None

    box(conn, 1)
    box(conn, 2)
    rules.register_system_param("门槛", provider)
    try:
        cond = ["盒子.容量", ">=", {"ref": "参数.门槛"}]
        assert rules.holds(P, cond, ("盒子", 1), {}, conn) is True  # 容量 10 >= 10
        assert seen == [("盒子", 1)]
        assert rules.holds(P, cond, ("盒子", 1), {"门槛": 11}, conn) is False
        assert rules.holds(P, cond, ("盒子", 2), {}, conn) is None  # 提供方给不出值
    finally:
        rules.register_system_param("门槛", None)
    assert rules.holds(P, cond, ("盒子", 1), {}, conn) is None
