"""顾问核对、更正要求项：模型声明能写的每一项都要写得进去（US-0402-AC5）。要求项的清单和取值从模型取得，不逐项手写。
前提数据直接写入测试库，结果只经接口读取。"""
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server.db.migrate import migrate
from server.main import create_app, login
from server.program_knowledge import INT_ITEMS, VERIFY_AI, item_keys

from .test_ps import _ins

PAGE = "https://example.edu/programme"


@pytest.fixture
def env(empty_db, tmp_path):
    migrate(empty_db)
    app = create_app(empty_db, clock=lambda: datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc), data_dir=tmp_path)
    client = login(TestClient(app), "consultant")
    db = psycopg.connect(empty_db, autocommit=True)
    pid = _ins(db, "program", school_id=_ins(db, "school", school_name="香港浸会大学", region="中国香港"), program_name="项目", program_page=[])
    _ins(db, "program_stream", program_id=pid, stream="")

    def requirement(obtained_by, season):
        return _ins(db, "program_requirement", program_id=pid, season=season, stream="", obtained_by=obtained_by, ps_submission="upload")

    def read(rid):
        return next(r for r in client.get(f"/api/programs/{pid}").json()["requirements"] if r["id"] == rid)
    yield type("Env", (), {"client": client, "db": db, "p": app.state.projection, "requirement": staticmethod(requirement), "read": staticmethod(read)})
    db.close()


def samples(p, items):
    """各要求项的样例：给接口的值 -> 库中的值。数字项用数字，枚举项取最后一个取值，其余用文字。"""
    members = {m.column: m for m in p.object("项目要求").members.values()}
    return {i: 321 if i in INT_ITEMS else list(members[i].values)[-1] if members[i].values else f"核实的{i}" for i in items}


def test_every_item_can_be_corrected_one_by_one(env):
    rid, items = env.requirement("rule_parsed", "2027-09"), item_keys(env.p)
    for i in items:
        _ins(env.db, "pending_requirement_item", program_requirement_id=rid, item=i, reason="测试", cause="unclear", found_at="2026-12-01")
    want = samples(env.p, items)
    for i, v in want.items():
        r = env.client.post(f"/api/requirements/{rid}/pending-items/verify", json={"item": i, "mode": "更正", "value": str(v), "page": PAGE})
        assert r.status_code == 200, (i, r.text)
    got = env.read(rid)
    assert {i: got[i] for i in items} == want and got["pending"] == []
    assert {s["item"]: s["source_page"] for s in got["sources"]} == dict.fromkeys(items, PAGE)


def test_every_item_can_be_corrected_when_checking_the_whole_extraction(env):
    rid = env.requirement("ai_unverified", "2028-09")
    items = [c for c in env.p.activity(VERIFY_AI).writes["program_requirement"] if c != "obtained_by"]
    want = samples(env.p, items)
    r = env.client.post(f"/api/requirements/{rid}/verify", json={"fixes": want}, headers={"If-Match": str(env.read(rid)["row_version"])})
    assert r.status_code == 200, r.text
    got = env.read(rid)
    assert {i: got[i] for i in items} == want and got["obtained_by"] == "ai_verified"


def test_a_character_limit_found_in_the_application_system_is_recorded(env):
    rid = env.requirement("rule_parsed", "2027-09")
    env.client.post(f"/api/requirements/{rid}/manual-corrections", json={"item": "ps_char_limit", "value": 4000}).raise_for_status()
    assert env.read(rid)["ps_char_limit"] == 4000


def test_a_checked_value_that_differs_from_the_correction_records_a_conflict_and_keeps_the_correction(env):
    rid = env.requirement("rule_parsed", "2027-09")
    env.client.post(f"/api/requirements/{rid}/manual-corrections", json={"item": "ps_word_limit", "value": 800}).raise_for_status()
    _ins(env.db, "pending_requirement_item", program_requirement_id=rid, item="ps_word_limit", reason="测试", cause="unclear", found_at="2026-12-01")
    env.client.post(f"/api/requirements/{rid}/pending-items/verify",
                    json={"item": "ps_word_limit", "mode": "更正", "value": "500", "page": PAGE}).raise_for_status()
    got = env.read(rid)
    assert got["ps_word_limit"] == 800
    assert [(c["item"], c["official_value"], c["manual_value"]) for c in got["conflicts"]] == [("ps_word_limit", "500", "800")]
