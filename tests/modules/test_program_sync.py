"""对接（模块设计 2.1、第 4 节）：同步经任务执行，用录下的浸大页面，结果只经接口读取。
两种触发方式结果一致、重复同步不重复建项、发现新项目、缺页列待核对且下次成功时解除。
差异、冲突等后置结果由基于模型的测试覆盖，不在这里手写。"""
from datetime import datetime, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from server import tasks, worker
from server.db.migrate import migrate
from server.main import create_app, login

from .recorded import fetcher

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)  # 香港已是 12 月 21 日
R05 = "Master of Arts (MA) in Producing for Film, Television and New Media"
R06 = "Master of Arts (MA) in Communication"
R07 = "Master of Social Sciences (MSocSc) in Media Management"
CHINESE = "Master of Arts (MA) in Chinese Literature, Language and Culture"


@pytest.fixture
def env(empty_db):
    migrate(empty_db)
    page = {"edit": None}
    base = fetcher("hkbu")
    app = create_app(empty_db, clock=lambda: NOW, fetch=lambda url: page["edit"](url, base(url)) if page["edit"] else base(url))
    client = login(TestClient(app), "consultant")

    def drain():
        return worker.drain(empty_db, app.state.projection, app.state.registry, lambda: NOW)

    def resync():
        assert client.post("/api/programs/resync").status_code == 200
        return drain()

    def monthly():
        with psycopg.connect(empty_db, autocommit=True) as c:
            tasks.schedule_due(c, app.state.projection, datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc))
        return drain()

    def programs():
        return {p["program_name"]: p for g in client.get("/api/programs").json()["groups"] for s in g["schools"] for p in s["programs"]}

    def detail(name):
        return client.get(f"/api/programs/{programs()[name]['id']}").json()

    return type("Env", (), {"resync": staticmethod(resync), "monthly": staticmethod(monthly), "programs": staticmethod(programs),
                            "detail": staticmethod(detail), "page": page, "client": client, "db": empty_db})


@pytest.mark.parametrize("trigger", ["resync", "monthly"])
def test_sync_on_an_empty_knowledge_base_discovers_and_records_the_school_programs(env, trigger):
    getattr(env, trigger)()
    groups = env.client.get("/api/programs").json()["groups"]
    assert [(g["region"], [s["school_name"] for s in g["schools"]]) for g in groups] == [("中国香港", ["香港浸会大学"])]
    progs = env.programs()
    assert set(progs) == {R05, R06, R07, CHINESE}
    assert progs[R05]["season"] == "2027-09" and progs[R05]["next_deadline"] == "2027-06-07" and progs[R05]["pending"] == 0
    assert progs[CHINESE]["pending"] >= 3  # 没有课程结构页、入学要求读不出
    r05 = env.detail(R05)["requirements"]
    assert [(q["season"], q["stream"]) for q in r05] == [("2027-09", "")]
    assert [(x["round_name"], x["closes_on"]) for x in r05[0]["rounds"]] == [("non-local", "2027-06-07"), ("local", "2027-07-23")]
    assert {s["item"]: s["verified_at"] for s in r05[0]["sources"]}["ps_word_limit"] == "2026-12-21"  # 学校所在地的日期
    assert r05[0]["obtained_by"] == "rule_parsed" and r05[0]["ps_word_limit"] == 500
    assert [q["stream"] for q in env.detail(R06)["requirements"]] == ["Interactive Media Concentration", "不选方向"]


def test_syncing_again_creates_nothing_new_and_records_no_differences(env):
    env.resync()
    first = env.programs()
    env.resync()
    assert env.programs() == first
    for name in first:
        assert all(q["changes"] == [] for q in env.detail(name)["requirements"])


def test_unreachable_page_keeps_the_value_lists_it_pending_and_next_success_clears_it(env):
    env.resync()
    before = env.detail(R07)["requirements"][0]["curriculum"]
    env.page["edit"] = lambda url, html: (_ for _ in ()).throw(TimeoutError()) if "mmgt" in url else html
    env.resync()
    q = env.detail(R07)["requirements"][0]
    assert q["curriculum"] == before and [p["item"] for p in q["pending"]] == ["curriculum"]
    env.page["edit"] = None
    env.resync()
    assert env.detail(R07)["requirements"][0]["pending"] == []



# ---------- 兜底（临时）：同步的后置结果。基于模型的测试覆盖系统活动后删除（工单 06 第 3 段，用户选 A 先以 B 兜底） ----------

def _word_limit_450(url, html):
    return html.replace("500-word", "450-word") if "producing" in url else html


def test_bridge_changed_official_value_overwrites_and_records_the_difference(env):
    env.resync()
    env.page["edit"] = _word_limit_450
    env.resync()
    q = env.detail(R05)["requirements"][0]
    assert q["ps_word_limit"] == 450
    assert [(c["item"], c["old_value"], c["new_value"]) for c in q["changes"]] == [("ps_word_limit", "500", "450")]


def test_bridge_manual_correction_is_kept_and_a_differing_official_value_becomes_one_conflict(env):
    env.resync()
    rid = env.detail(R05)["requirements"][0]["id"]
    r = env.client.post(f"/api/requirements/{rid}/manual-corrections", json={"item": "ps_word_limit", "value": 600})
    assert r.status_code == 200, r.text
    env.page["edit"] = _word_limit_450
    env.resync()
    env.resync()
    q = env.detail(R05)["requirements"][0]
    assert q["ps_word_limit"] == 600 and q["changes"] == []
    assert [(c["item"], c["official_value"], c["manual_value"]) for c in q["conflicts"]] == [("ps_word_limit", "450", "600")]


def test_bridge_unreadable_rounds_are_pending_and_the_old_rounds_stay(env):
    env.resync()
    env.page["edit"] = lambda url, html: html.replace("(non-local)", "(nonlocal)") if "media-management" in url else html
    env.resync()
    q = env.detail(R07)["requirements"][0]
    assert [p["item"] for p in q["pending"]] == ["rounds"]
    assert [x["round_name"] for x in q["rounds"]] == ["non-local", "local"]
