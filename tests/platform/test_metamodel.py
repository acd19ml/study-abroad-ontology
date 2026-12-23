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
