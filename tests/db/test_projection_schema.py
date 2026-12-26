"""投影与迁移后的库一致（工单 04 测试边界 1）：投影生成的映射写错时（列名、外键方向、写入范围），这里失败。"""
import json
from pathlib import Path

import psycopg
import yaml

from server.db.migrate import migrate

ROOT = Path(__file__).resolve().parents[2]
PROJ = json.loads((ROOT / "server/projection/data/projection.json").read_text(encoding="utf-8"))


def columns(url):
    with psycopg.connect(url) as c:
        rows = c.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'").fetchall()
    out = {}
    for t, col in rows:
        out.setdefault(t, set()).add(col)
    return out


def test_every_mapped_table_and_column_exists(empty_db):
    migrate(empty_db)
    db = columns(empty_db)
    missing = []
    for name, o in PROJ["objects"].items():
        t = o["table"]
        if t not in db:
            missing.append(t)
            continue
        for m, spec in o["members"].items():
            if "list" in spec:
                lt = spec["list"]
                if not {lt["fk"], lt["column"]} <= db.get(lt["table"], set()):
                    missing.append(f"{name}.{m} -> {lt}")
            elif spec["column"] not in db[t]:
                missing.append(f"{name}.{m} -> {t}.{spec['column']}")
        for r, rel in o["relations"].items():
            other = PROJ["objects"][rel["object"]]["table"]
            on = other if rel["many"] or rel.get("inverse") else t
            if rel["column"] not in db.get(on, set()):
                missing.append(f"{name}.{r} -> {on}.{rel['column']}")
    for aid, a in PROJ["activities"].items():
        for t, cols in [*a.get("writes", {}).items(), *a.get("fixed", {}).items(), *a.get("creates", {}).items()]:
            if not set(cols) <= db.get(t, set()):
                missing.append(f"{aid} 写 {t}.{sorted(set(cols) - db.get(t, set()))}")
    for ref, f in PROJ["facts"].items():
        if "retained" in f and not {f["retained"]["column"], "value"} <= db.get(f["retained"]["table"], set()):
            missing.append(ref)
    assert missing == []


def test_every_post_attribute_of_a_stored_object_is_in_the_write_scope():
    acts = {a["id"]: a for a in yaml.safe_load((ROOT / "model/contexts/apply/activities.yaml").read_text(encoding="utf-8"))["activities"]}
    lost, checked = [], 0
    for aid, a in PROJ["activities"].items():
        post = acts[aid].get("post") or {}
        for x in post.get("writes", []):
            obj, _, member = x.partition(".")
            o = PROJ["objects"].get(obj)
            if o is None or member not in o["members"]:
                continue  # 不建表的对象，或不参与存储的成员（引用写成关联）
            spec = o["members"][member]
            table, col = (spec["list"]["table"], spec["list"]["column"]) if "list" in spec else (o["table"], spec["column"])
            if col not in a.get("writes", {}).get(table, []) + list(a.get("fixed", {}).get(table, {})):
                lost.append(f"{aid}: {x}")
            checked += 1
    assert lost == []
    assert checked > 50


def test_transitions_and_policies_carry_their_conditions():
    with_when = [t for o in PROJ["objects"].values() for t in (o.get("states") or {}).get("transitions", []) if t.get("when")]
    assert len(with_when) == 7  # 与活动的前置条件相同的不重复写（Q-284）
    assert all(t["to"] in PROJ["objects"][n]["members"]["状态"]["values"]
               for n, o in PROJ["objects"].items() for t in (o.get("states") or {}).get("transitions", []))
    assert sum(1 for p in PROJ["policies"] if p.get("when")) == 5  # 与活动的前置条件相同的不重复写（Q-328）
