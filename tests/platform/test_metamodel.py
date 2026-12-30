"""元模型 model/metamodel.yaml 自身没有错误；写错时能发现。"""
import copy
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "model"))
import metamodel  # noqa: E402  # pyright: ignore[reportMissingImports]

M = yaml.safe_load((ROOT / "model/metamodel.yaml").read_text(encoding="utf-8"))


def test_metamodel_is_sound():
    assert metamodel.problems(M) == []


def test_relation_to_unknown_node_is_reported():
    m = copy.deepcopy(M)
    m["relations"][0]["from"] = ["nowhere"]
    assert any("nowhere" in p for p in metamodel.problems(m))


def test_unknown_field_type_is_reported():
    m = copy.deepcopy(M)
    m["nodes"]["event"]["fields"]["payload"]["type"] = "blob"
    assert any("event.payload" in p for p in metamodel.problems(m))


def test_missing_explanation_is_reported():
    m = copy.deepcopy(M)
    del m["nodes"]["activity"]["fields"]["post.effect"]["example"]
    assert any("activity.post.effect" in p for p in metamodel.problems(m))


def test_architecture_diagrams_show_every_relation():
    """语义模型架构 2.3 的图与元模型的关系一一对应；连到很多种节点的三种在正文说明。"""
    text = (ROOT / "docs/design/architecture/semantic-model.md").read_text(encoding="utf-8")
    drawn = set()
    for block in re.findall(r"```mermaid\n(.*?)```", text.split("### 2.3")[1].split("### 2.4")[0], re.S):
        label = dict(re.findall(r"(\w+)\[(.+?)\]", block))
        for a, names, b in re.findall(r"(\w+)(?:\[.+?\])? -->\|(.+?)\| (\w+)", block):
            drawn |= {(label[a], n, label[b]) for n in names.split("、")}
    name = {k: n["name"] for k, n in M["nodes"].items()}
    defined = {(name[a], r["name"], name[b]) for r in M["relations"] if r["to"] != "any_ba" and r["key"] != "refers"
               for a in r["from"] for b in r["to"]}
    assert drawn == defined


# ---------- 模型内容按元模型检查：多写字段、类型不对、指向错误类型的节点、数量不对都报错 ----------

REF = {"status": "active", "refs": ["Q-1"]}


def _model() -> dict:
    """一份符合元模型的最小模型，内容是假的。"""
    return {
        "capabilities": [{"id": "cap.t.one", "name": "管盒子", "boundary": "不管运输", **REF}],
        "terms": [{"id": "term.t.guest", "name": "访客", "definition": "GLOSSARY.md", **REF}],
        "objects": [{"id": "obj.t.box", "name": "盒子", "identity": ["编号"], **REF,
                     "attributes": [{"key": "no", "name": "编号", "type": "文本"},
                                    {"key": "color", "name": "颜色", "type": "枚举", "values": [{"key": "red", "name": "红"}]},
                                    {"key": "keeper", "name": "保管人", "type": "用户"}],
                     "states": {"key": "status", "values": [{"key": "open", "name": "开着"}, {"key": "shut", "name": "关了"}], "initial": "开着",
                                "transitions": [{"from": "开着", "to": "关了", "by": "act.t.shut", "refs": ["Q-1"]}]}}],
        "relations": [{"id": "rel.t.next", "name": "下一个盒子", "from": "obj.t.box", "to": "obj.t.box", "kind": "reference",
                       "cardinality": "n:0..1", **REF}],
        "activities": [{"id": "act.t.shut", "name": "关上盒子", "capability": "cap.t.one", "executor": "human", "confirmed_by": "term.t.guest", "acts_on": "obj.t.box",
                        "execution_level": "仅人工", "needs": [{"attribute": "盒子.颜色"}, {"name": "原因", "meaning": "为什么关"}],
                        "post": {"effect": "盒子关了", "writes": ["盒子.颜色", "盒子.保管人"], "emits": [{"event": "evt.t.shut", "when": "颜色变了"}]},
                        **REF}],
        "events": [{"id": "evt.t.shut", "name": "盒子已关", "payload": [{"attribute": "盒子.颜色"}], **REF}],
    }


def _violations(change=None) -> str:
    data = _model()
    if change:
        change(data)
    return "\n".join(metamodel.violations(M, data))


def test_content_that_follows_the_metamodel_has_no_violation():
    assert _violations() == ""


def test_a_field_the_metamodel_does_not_define_is_reported():
    assert "act.t.shut" in (out := _violations(lambda d: d["activities"][0].update(inputs=["盒子"]))) and "inputs" in out
    assert "post.outcome" in _violations(lambda d: d["activities"][0]["post"].update(outcome="x"))
    assert "颜色" in (out := _violations(lambda d: d["objects"][0]["attributes"][1].update(note="x"))) and "note" in out
    assert "required" in _violations(lambda d: d["activities"][0]["needs"][1].update(required=True))


def test_a_source_number_written_in_the_text_is_reported():
    """出处只写在 refs（Q-334）。"""
    assert "act.t.shut 的 post.effect" in _violations(lambda d: d["activities"][0]["post"].update(effect="盒子关了（Q-1）"))
    assert "obj.t.box/颜色 的 meaning" in _violations(lambda d: d["objects"][0]["attributes"][1].update(meaning="颜色，见 US-1103-AC2"))
    assert "rel.t.next 的 description" in _violations(lambda d: d["relations"][0].update(description="OQ-3 未定"))


def test_a_value_of_the_wrong_type_is_reported():
    assert "type" in _violations(lambda d: d["objects"][0]["attributes"][0].update(type="引用"))
    assert "execution_level" in _violations(lambda d: d["activities"][0].update(execution_level="随便"))
    assert "pre_check" in _violations(lambda d: d["activities"][0].update(pre="有颜色", pre_check="盒子.颜色 已录入"))
    assert "needs" in _violations(lambda d: d["activities"][0].update(needs="颜色"))


def test_a_missing_field_is_reported_also_when_it_is_only_required_under_a_condition():
    assert "boundary" in _violations(lambda d: d["capabilities"][0].pop("boundary"))
    assert "values" in _violations(lambda d: d["objects"][0]["attributes"][1].pop("values"))
    assert "execution_level" in _violations(lambda d: d["activities"][0].pop("execution_level"))  # 人工活动必填
    assert "executor" in _violations(lambda d: d["activities"][0].pop("executor"))


def test_a_relation_to_the_wrong_kind_of_node_is_reported():
    assert "acts_on" in _violations(lambda d: d["activities"][0].update(acts_on="cap.t.one"))
    assert "盒子.重量" in _violations(lambda d: d["activities"][0]["post"]["writes"].append("盒子.重量"))
    assert "盒子.重量" in _violations(lambda d: d["activities"][0]["needs"].append({"attribute": "盒子.重量"}))
    assert "rel.t.next" in _violations(lambda d: d["relations"][0].update(to="term.t.guest"))
    assert "confirmed_by" in _violations(lambda d: d["activities"][0].update(confirmed_by="obj.t.box"))  # 确认的人是业务术语


def test_a_relation_with_too_few_or_too_many_targets_is_reported():
    assert "acts_on" in _violations(lambda d: d["activities"][0].pop("acts_on"))
    assert "confirmed_by" in _violations(lambda d: d["activities"][0].update(confirmed_by=["term.t.guest", "term.t.guest"]))


def test_the_model_follows_the_metamodel():
    assert metamodel.violations(M, metamodel.load_model()) == []


def test_a_query_declares_what_it_returns_and_what_it_returns_exists():
    query = {"id": "tool.t.box", "name": "盒子详情", "kind": "query", "purpose": "看一个盒子", "queries": ["obj.t.box"],
             "needs": [{"name": "盒子"}], "returns": [{"name": "颜色", "from": "盒子.颜色"}, {"name": "剩余容量", "meaning": "临时计算"}], **REF}

    def with_query(**changes):
        return lambda d: d.update(queries=[{k: v for k, v in {**query, **changes}.items() if v is not None}])
    assert _violations(with_query()) == ""
    assert "tool.t.box 缺少 returns" in _violations(with_query(returns=None))
    assert "queries" in _violations(with_query(queries=None))
    assert "盒子.不存在" in _violations(with_query(returns=[{"name": "颜色", "from": "盒子.不存在"}]))
