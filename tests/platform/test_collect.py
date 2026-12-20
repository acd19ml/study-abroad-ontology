"""AA、IA 采集与分档（工单 04 测试边界 3）：从假应用的 OpenAPI、处理函数注册表和测试库结构采集，按命名约定推出实现边，
与上次的采集结果比较后分为拦截、提醒、自动三档。"""
import psycopg
import pytest
from fastapi.testclient import TestClient

from server.gate import collect, classify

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
    assert tiers(findings, "block") == [] and tiers(findings, "remind") == []
    assert any("interface:seal" in t for t in tiers(findings, "auto"))


def test_violations_are_sorted_into_block_and_remind(db):
    app = fake_app.build(db)
    base = snapshot(db, app)
    # 改动：注册一个模型中没有的活动；加一个没有实现边的接口；加一列找不到含义的列；去掉封箱的接口
    app.state.registry.handles("act.t.nonexistent")(lambda ctx: None)

    @app.post("/boxes/{id}/polish", operation_id="polish")
    def polish(id: int):
        return {}

    app.router.routes = [r for r in app.router.routes if getattr(r, "operation_id", None) != "seal"]
    app.openapi_schema = None
    with psycopg.connect(db, autocommit=True) as c:
        c.execute("ALTER TABLE box ADD COLUMN secret text")
    findings = classify(snapshot(db, app), base, fake_app.P)
    block, remind = tiers(findings, "block"), tiers(findings, "remind")
    assert any("act.t.nonexistent" in t for t in block)  # 实现边指向不存在的元素
    assert any("act.t.seal" in t and "接口" in t for t in block)  # 业务活动失去接口
    assert any("polish" in t for t in remind)  # 新接口没有实现边
    assert any("box.secret" in t for t in remind)  # 新增列找不到含义
    assert not any("polish" in t or "secret" in t for t in block)


def test_reminders_already_in_the_baseline_are_not_repeated(db):
    app = fake_app.build(db)

    @app.post("/boxes/{id}/polish", operation_id="polish")
    def polish(id: int):
        return {}
    app.openapi_schema = None
    first = snapshot(db, app)
    assert tiers(classify(snapshot(db, app), first, fake_app.P), "remind") == []
