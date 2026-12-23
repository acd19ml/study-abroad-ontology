"""查询入口与数据范围（模块设计 query.md）：假投影 + 测试库，盒子按 keeper 列归人，物品、盖子随盒子，标签（可以不属于盒子）也沿关系归属。"""
from datetime import datetime, timezone
from types import SimpleNamespace

import psycopg
import pytest

from server import auth
from server.query import NotVisible, Queries, ScopeNotApplied
from server.registration import OPERATOR, SHARED, By, Of, Registry, RegistryError, Within
from server.scope import Scope

from .fake_app import P

SCHEMA = """
CREATE TABLE box (id int PRIMARY KEY, color text, capacity int, status text NOT NULL DEFAULT 'open', note text, keeper text);
CREATE TABLE item (id int PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), weight int, label text);
CREATE TABLE lid (id int PRIMARY KEY, box_id int NOT NULL UNIQUE REFERENCES box(id), material text);
INSERT INTO box (id, color, keeper) VALUES (1, 'red', 'a'), (2, 'blue', 'b');
INSERT INTO item VALUES (11, 1, 3, 'x'), (21, 2, 4, 'y'), (22, 2, 5, 'z');
"""
A, B, OP = (SimpleNamespace(user_id=u, role=r) for u, r in (("a", "consultant"), ("b", "consultant"), ("o", auth.OPERATOR)))


@pytest.fixture
def conn(empty_db):
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute(SCHEMA)
        yield c


@pytest.fixture
def q():
    reg = Registry()
    reg.belongs("盒子", "keeper")
    return Queries(P, reg, lambda: datetime(2027, 1, 1, tzinfo=timezone.utc))


def test_ownership_follows_the_relations_of_the_model(conn):
    a = Scope(P, ("盒子", "keeper"), "a")
    assert a.visible(conn, "盒子", 1) and a.visible(conn, "物品", 11)
    assert not a.visible(conn, "盒子", 2) and not a.visible(conn, "物品", 21)
    assert not a.visible(conn, "物品", 99) and not a.visible(conn, "物品", "not-an-id")
    everyone = Scope(P, None, "a")  # 没有登记归属的应用：全部共用
    assert everyone.shared("盒子") and everyone.visible(conn, "物品", 21)


def test_a_module_may_decide_how_an_object_is_named_and_it_is_found_by_that_name(conn):
    reg = Registry()
    reg.belongs("盒子", "keeper")
    reg.names("盒子", lambda c, row: f"盒子（{row['color']}）")
    at = Queries(P, reg.with_extensions({}), lambda: datetime(2027, 1, 1, tzinfo=timezone.utc)).context(A, conn).at
    assert at.ref("盒子", 1)["名称"] == "盒子（red）" and at.find("盒子", "盒子（red）") == [1]


def test_one_object_is_checked_before_the_query_runs(conn, q):
    ran = []

    @q.query("item", Of("物品"))
    def item(ctx, id):
        ran.append(id)
        return ctx.conn.execute("SELECT label FROM item WHERE id = %s", (id,)).fetchone()[0]
    assert q.run("item", A, conn, id=11) == "x"
    for missing in (21, 99):
        with pytest.raises(NotVisible):
            q.run("item", A, conn, id=missing)
    assert ran == [11]


def test_a_list_is_limited_in_the_sql_and_one_that_forgets_is_an_error(conn, q):
    @q.query("items", Within("物品"))
    def items(ctx):
        cond, args = ctx.within("物品", "i")
        return ctx.conn.execute(f"SELECT count(*) FROM item i WHERE {cond}", args).fetchone()[0]

    @q.query("forgot", Within("物品"))
    def forgot(ctx):
        return ctx.conn.execute("SELECT count(*) FROM item").fetchone()[0]
    assert (q.run("items", A, conn), q.run("items", B, conn)) == (1, 2)
    with pytest.raises(ScopeNotApplied):
        q.run("forgot", A, conn)


def test_a_query_reaching_another_keeps_the_same_reader(conn, q):
    q.query("item", Of("物品"))(lambda ctx, id: id)
    q.query("pair", Of("盒子"))(lambda ctx, id, other: ctx.query("item", id=other))
    assert q.run("pair", B, conn, id=2, other=22) == 22
    with pytest.raises(NotVisible):
        q.run("pair", B, conn, id=2, other=11)


def test_registering_needs_a_scope_and_a_new_name(q):
    with pytest.raises(RegistryError):
        q.query("open")
    q.query("shared", SHARED)(lambda ctx: 1)
    with pytest.raises(RegistryError):
        q.query("shared", SHARED)


def test_operator_queries_and_custom_checks(conn, q):
    q.query("runs", OPERATOR)(lambda ctx: 1)
    q.query("own", By(lambda ctx, who: who == ctx.subject.user_id))(lambda ctx, who: who)
    assert q.run("runs", OP, conn) == 1 and q.run("own", A, conn, who="a") == "a"
    for name, subject, params in (("runs", A, {}), ("own", A, {"who": "b"})):
        with pytest.raises(NotVisible):
            q.run(name, subject, conn, **params)


def test_the_workbench_merges_the_sources_and_names_the_ones_that_failed(conn, q):
    q.query("one", SHARED, workbench="one")(lambda ctx: [{"x": 1}])

    @q.query("two", SHARED, workbench="two")
    def two(ctx):
        raise ValueError("boom")
    assert q.workbench(A, conn) == {"items": [{"x": 1}], "missing_sources": ["two"]}


def test_facts_count_only_what_the_reader_may_see(conn):
    """口径读到的关联实例也限在范围内（“待核对项需要顾问处理”据此只看自己的学生）。"""
    from server import rules
    assert len(rules.reach(P, ("盒子", 2), "物品", conn, Scope(P, ("盒子", "keeper"), "b"))) == 2
    assert rules.reach(P, ("盒子", 2), "物品", conn, Scope(P, ("盒子", "keeper"), "a")) == []
