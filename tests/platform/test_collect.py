"""AA、IA 采集与分档（工单 04 测试边界 3、工单 25）：从假应用的 OpenAPI、处理函数注册表和测试库结构采集，按命名约定推出实现边，
与上次的采集结果比较后分为拦截、自动两档；没有业务元素对应的要写明原因，模型中的查询与代码登记的一致。"""
import psycopg
import pytest
from fastapi.testclient import TestClient

from server import views
from server.gate import classify, collect, queries, unexplained

from . import fake_app
from .test_mbt import SCHEMA


@pytest.fixture
def db(empty_db):
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute(SCHEMA)
    return empty_db


def snapshot(db, app):
    return collect(fake_app.P, app.openapi(), app.state.registry.ids(), db)


def tiers(findings, tier):
    return [f.text for f in findings if f.tier == tier]


def test_edges_follow_the_naming_convention(db):
    app = fake_app.build(db)
    c = snapshot(db, app)
    assert c["edges"]["act.t.seal"] == ["interface:seal", "handler:act.t.seal"]
    assert c["edges"]["盒子"] == ["table:box"]
    assert "column:box.color" in c["edges"]["盒子.颜色"]
    assert "act.t.ghost" not in c["edges"]


def test_first_collection_has_no_findings_but_records_nodes(db):
    app = fake_app.build(db)
    findings = classify(snapshot(db, app), None, fake_app.P)
    assert tiers(findings, "block") == []
    assert any("interface:seal" in t for t in tiers(findings, "auto"))


def test_an_unknown_handler_and_a_lost_interface_are_blocked(db):
    app = fake_app.build(db)
    base = snapshot(db, app)
    app.state.registry.handles("act.t.nonexistent")(lambda ctx: None)
    app.router.routes = [r for r in app.router.routes if getattr(r, "operation_id", None) != "seal"]
    app.openapi_schema = None
    block = tiers(classify(snapshot(db, app), base, fake_app.P), "block")
    assert any("act.t.nonexistent" in t for t in block)  # 实现边指向不存在的元素
    assert any("act.t.seal" in t and "接口" in t for t in block)  # 业务活动失去接口


def reasons(cur):
    """现有的都写了原因。"""
    out = {"interfaces": {}, "tables": {}, "columns": {}}
    kinds = {"接口": "interfaces", "表": "tables", "列": "columns"}
    for text in unexplained(cur, {}, fake_app.P):
        kind, name, *_ = text.split(" ")
        if kind in kinds:
            out[kinds[kind]][name] = "测试用"
    return out


def test_interfaces_tables_and_columns_without_a_business_element_need_a_reason(db):
    app = fake_app.build(db)
    listed = reasons(snapshot(db, app))
    before = unexplained(snapshot(db, app), listed, fake_app.P)

    @app.post("/boxes/{id}/polish", operation_id="polish")
    def polish(id: int):
        return {}

    app.openapi_schema = None
    with psycopg.connect(db, autocommit=True) as c:
        c.execute("ALTER TABLE box ADD COLUMN secret text")
        c.execute("CREATE TABLE attic (id int)")
    new = set(unexplained(snapshot(db, app), listed, fake_app.P)) - set(before)
    assert len(new) == 3 and all(any(x in t for t in new) for x in ("polish", "box.secret", "attic"))
    listed["interfaces"] |= {"polish": "测试用", "gone": "代码中已没有", "seal": "已有对应"}
    listed["tables"]["attic"], listed["columns"]["box.secret"] = "测试用", ""
    left = set(unexplained(snapshot(db, app), listed, fake_app.P)) - set(before)
    assert len(left) == 3 and all(any(x in t for t in left) for x in ("gone", "seal", "box.secret"))


def test_a_relation_needs_its_foreign_key(db):
    app = fake_app.build(db)
    before = unexplained(snapshot(db, app), {}, fake_app.P)
    with psycopg.connect(db, autocommit=True) as c:
        c.execute("ALTER TABLE item DROP CONSTRAINT item_box_id_fkey")
    assert any("外键" in t and "box_id" in t for t in set(unexplained(snapshot(db, app), {}, fake_app.P)) - set(before))


def test_a_registered_query_matches_the_model_and_its_interface():
    tool = {"id": "tool.t.box_list", "name": "盒子列表", "needs": [{"name": "颜色"}, {"name": "排序"}], "returns": [{"name": "编号"}]}
    cur = {"parameters": {"box_list": ["color"]}, "edges": {}}

    def found(needs=("颜色", "排序"), returns=("编号",), maps=None, own=("排序",)):
        v = views.View(tool, "box_list", views.params({n: views.text("") for n in needs}), returns, {"颜色": "color"} if maps is None else maps, own, lambda ctx, a: None, None)
        return queries(cur, {"盒子列表": v}, fake_app.P)

    assert found() == []
    assert "颜色" in found(needs=("排序",))[0]
    assert "重量" in found(returns=("编号", "重量"))[0]
    assert "排序" in found(own=())[0]
    assert "colour" in found(maps={"颜色": "colour"})[0]
