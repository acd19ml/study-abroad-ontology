"""元模型 model/metamodel.yaml 自身没有错误；写错时能发现。"""
import copy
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
