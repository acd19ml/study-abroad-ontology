"""问题类型的耗时和费用标准（US-1907-AC2）：键必须是业务语义模型中的业务能力，写错的不会生效也不会报错，因此在这里核对。"""
import json
from pathlib import Path

import yaml


def test_the_limits_are_written_for_business_capabilities_that_exist():
    limits = yaml.safe_load(Path("config/ask-limits.yaml").read_text(encoding="utf-8"))
    assert set(limits.pop("default")) == {"ms", "cost"}
    known = json.loads(Path("server/projection/data/projection.json").read_text(encoding="utf-8"))["labels"]["elements"]
    assert limits and all(k.startswith("cap.") and k in known for k in limits)
    assert all(set(v) == {"ms", "cost"} for v in limits.values())
