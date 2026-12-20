"""投影加载（工单 02 测试边界 1）：用不含业务内容的假投影。"""
import json
from pathlib import Path

import pytest

from server.projection import Projection, ProjectionError

FAKE = Path(__file__).with_name("fake_projection.json")


def test_lookup_members_relations_facts_and_activities():
    p = Projection.load(FAKE, expect_version="fake-1")
    box = p.object("盒子")
    assert box.table == "box"
    assert box.member("颜色").column == "color"
    assert box.member("颜色").name_of("red") == "红"
    assert box.relation("物品").object == "物品" and box.relation("物品").many
    assert p.fact("盒子.超重").id == "fact.t.overweight"
    assert p.fact("盒子.超重").key_of("是") == "yes"
    assert p.activity("act.t.seal").pre is not None


def test_unknown_element_is_an_error():
    p = Projection.load(FAKE, expect_version="fake-1")
    with pytest.raises(ProjectionError):
        p.object("不存在")
    with pytest.raises(ProjectionError):
        p.object("盒子").member("不存在")
    with pytest.raises(ProjectionError):
        p.activity("act.t.none")


def test_refuses_version_mismatch_and_broken_file(tmp_path):
    with pytest.raises(ProjectionError, match="fake-1.*other"):
        Projection.load(FAKE, expect_version="other")
    bad = tmp_path / "p.json"
    bad.write_text("{not json")
    with pytest.raises(ProjectionError):
        Projection.load(bad, expect_version="fake-1")
    with pytest.raises(ProjectionError):
        Projection.load(tmp_path / "missing.json", expect_version="fake-1")


def test_generated_projection_loads():
    real = Path(__file__).resolve().parents[2] / "server/projection/data/projection.json"
    version = json.loads(real.read_text(encoding="utf-8"))["version"]
    p = Projection.load(real, expect_version=version)
    assert p.version.startswith("model-v")
