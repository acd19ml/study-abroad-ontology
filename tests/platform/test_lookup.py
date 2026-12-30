"""没有查到定义时的原因（模块设计 observe.md 3.4.1；US-1902-AC10）：逐个试改法，停在第一个能找到的。"""
import json

import psycopg
import pytest
from psycopg.types.json import Jsonb

from server.observe import export
from server.observe.lookup import DATA, cause
from server.semantic import Semantic
from tests.platform.test_evaluation import CAUSE, app, asked, case, make, people, put, wrong  # noqa: F401

NAMES = {"act.seal": ("封箱", "业务活动", []), "rule.max": ("最大重量", "规则", ["限重"]), **{f"act.box{i}": (f"箱子处理{i}", "业务活动", []) for i in range(9)},
         "act.zbox": ("箱子移走", "业务活动", [])}
SEM = Semantic({"nodes": {i: {"kind": k, "name": n, "aliases": a, "owner": None, "refs": [], "fields": {}} for i, (n, k, a) in NAMES.items()}, "edges": []}, "v")


def looked(keyword, *found, kinds=None):
    return {"keyword": keyword, "kinds": kinds, "found": list(found)}


@pytest.mark.parametrize("want, searches, read, question, why", [
    (DATA, [looked("箱子 3")], [], "箱子 3 在哪", "data"),
    (["act.seal"], [looked("封箱", "act.seal")], ["act.seal"], "", "read"),
    (["act.seal"], [looked("封", "act.seal")], ["rule.max"], "", "unread"),
    (["act.seal"], [], [], "怎么封箱", "unasked"),
    (["act.seal"], [looked("封箱")], [], "", "now"),  # 当时没有找到，现在的模型和方法能找到
    (["act.seal"], [looked("封箱", kinds=["规则"])], [], "", "kinds"),
    (["act.seal"], [looked("打包")], [], "封箱", "keyword"),
    (["act.zbox"], [looked("箱子")], [], "", "cut"),
    (["rule.max"], [looked("多重")], [], "太重怎么办", "alias"),
])
def test_the_first_change_that_would_have_found_it_is_the_cause(want, searches, read, question, why):
    assert cause(SEM, want, searches, set(read), question) == why


@pytest.mark.parametrize("others, why", [(3, "now"), (10, "cut"), (20, "wording")])  # 易碎品排在第 4、11、21
def test_a_definition_that_shares_words_is_ranked_too_low_or_not_written_clearly(others, why):
    nodes = {f"act.box{i}": ("箱子", "") for i in range(others)} | {"rule.fragile": ("易碎品", "箱子轻放"), "rule.other": ("天气", "")}
    sem = Semantic({"nodes": {i: {"kind": "规则", "name": n, "aliases": [], "owner": None, "refs": [], "fields": {"definition": d}} for i, (n, d) in nodes.items()}, "edges": []}, "v")
    assert cause(sem, ["rule.fragile"], [looked("箱子")], set(), None) == why


def lookup_app(db):
    app = make(db)
    app.state.semantic = SEM
    return app


def searched(app, rid, keyword, found, seq=1):
    text = json.dumps({"状态": "正常", "数据": {"精确匹配": [], "相近的结果": [{"编号": i, "名称": i} for i in found]}}, ensure_ascii=False)
    with psycopg.connect(app.state.db_url) as c:
        c.execute("INSERT INTO run_step (run_id, seq, kind, actor, name, input, output, status) VALUES (%s, %s, 'tool', '读取', 'search_definition', %s, %s, 'done')",
                  (rid, seq, Jsonb({"args": {"关键词": keyword}}), Jsonb({"tid": f"t{seq}", "status": "正常", "text": f"[t{seq}]\n{text}"})))


def test_the_cause_of_a_missed_definition_is_worked_out_from_the_record_and_kept(empty_db, tmp_path):
    app = lookup_app(empty_db)
    cons, op = people(app)
    rid, _ = asked(app, "太重怎么办")
    searched(app, rid, "多重", ["act.seal"])
    wrong(cons, rid)
    assert [x["id"] for x in op.get("/api/definitions", params={"q": "限重"}).json()["items"]][:1] == ["rule.max"]
    assert cons.get("/api/definitions", params={"q": "限重"}).status_code == 403
    got = op.get(f"/api/runs/{rid}/lookup", params={"want": "rule.max"}).json()
    assert (got["cause"], got["keywords"], "别名" in got["does"]) == ("alias", ["多重"], True)
    assert op.get(f"/api/runs/{rid}/lookup", params={"want": "rule.none"}).status_code == 422
    put(op, rid, "attribution", {**CAUSE, "want": None}, 422)
    put(op, rid, "attribution", {**CAUSE, "want": "rule.none"}, 422)
    put(op, rid, "attribution", {**CAUSE, "want": "rule.max"})
    missed = case(op, rid)["missed"]
    assert (missed["want"], missed["name"], missed["cause"], missed["keywords"]) == ("rule.max", "最大重量", "alias", ["多重"])
    [row] = op.get("/api/attributions").json()["items"]
    assert row["missed"]["cause"] == "alias"
    with psycopg.connect(app.state.db_url) as c:
        assert export.lookups(c, lambda v: False) == [{"q": "多重", "main": ["rule.max"], "related": [], "how": "paraphrase", "from": "feedback"}]
        assert export.lookups(c, lambda v: True) == []  # 还有代号的不导出
    put(op, rid, "attribution", {**CAUSE, "layer": "writing", "want": None})
    assert case(op, rid)["missed"] is None
