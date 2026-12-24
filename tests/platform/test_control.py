"""控制层（模块设计 control.md 第 4 节，Q-238）：按执行等级分流、逐条处理与部分拦截后保持待确认、丢弃、“仅人工”拒绝。
逐条确认经各业务活动自己的接口执行，控制层只记处理结果。"""
import psycopg
import pytest

from server import control
from server.db.migrate import migrate
from tests.platform.fake_app import P

U = "00000000-0000-0000-0000-000000000001"


@pytest.fixture
def conn(empty_db):
    migrate(empty_db)
    with psycopg.connect(empty_db, autocommit=True) as c:
        c.execute("INSERT INTO app_user (id, login, password_hash, roles) VALUES (%s, 'u', 'x', '{consultant}')", (U,))
        yield c


def test_pre_confirmation_activity_is_stored_as_a_pending_draft(conn):
    did = control.submit(P, conn, "act.t.name_item", ("盒子", "1"), {"items": [{"名称": "a"}, {"名称": "b"}], "notes": ["问"]}, None)
    d = control.get(P, conn, did)
    assert d["status"] == "pending" and d["activity_id"] == "act.t.name_item" and d["target"] == ["盒子", "1"]
    assert [i["status"] for i in d["content"]["items"]] == ["pending", "pending"] and d["content"]["notes"] == ["问"]


def test_manual_only_activity_refuses_ai_submission(conn):
    with pytest.raises(control.ManualOnly):
        control.submit(P, conn, "act.t.make_box", None, {"items": [{}]}, None)


def test_items_are_settled_one_by_one_and_the_draft_closes_when_all_are_handled(conn):
    did = control.submit(P, conn, "act.t.name_item", ("盒子", "1"), {"items": [{"名称": "a"}, {"名称": "b"}]}, None)
    control.settle(conn, did, 0, "confirmed", U, {"名称": "a2"}, {"written": ["item", "9"]})
    d = control.get(P, conn, did)
    assert d["status"] == "pending"
    assert d["content"]["items"][0] | {} == {"名称": "a", "status": "confirmed", "final": {"名称": "a2"}, "receipt": {"written": ["item", "9"]}}
    with pytest.raises(control.AlreadyHandled):
        control.settle(conn, did, 0, "confirmed", U, None, None)
    control.discard(conn, did, U, item=1)
    d = control.get(P, conn, did)
    assert d["status"] == "confirmed" and d["confirmed_by"] == U and [i["status"] for i in d["content"]["items"]] == ["confirmed", "discarded"]


def test_discarding_the_whole_draft_abandons_it(conn):
    did = control.submit(P, conn, "act.t.name_item", ("盒子", "1"), {"items": [{"名称": "a"}]}, None)
    control.discard(conn, did, U)
    assert control.get(P, conn, did)["status"] == "discarded"
    with pytest.raises(control.AlreadyHandled):
        control.discard(conn, did, U)


def test_pending_drafts_are_listed_for_the_workbench(conn):
    a = control.submit(P, conn, "act.t.name_item", ("盒子", "1"), {"items": [{}]}, None)
    b = control.submit(P, conn, "act.t.name_item", ("盒子", "2"), {"items": [{}]}, None)
    control.discard(conn, b, U)
    assert [d["id"] for d in control.pending(conn, "act.t.name_item")] == [a]
