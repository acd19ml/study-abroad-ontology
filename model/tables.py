"""从 BA-L1 推出发布 1 的数据表明细与物理 ER 图（实现设计第 1 节的映射规则，Q-200～Q-204）。

用法：
    python3 model/tables.py          # 重新生成 docs/design/generated/data-tables.md
    python3 model/tables.py --check  # 只核对生成结果与仓库中的文件一致

模型成员的类型、可空、取值约束都从 objects.yaml 读出；本文件只写表的范围、
外键与唯一约束、拆出的子表等表设计决定，每处注明出处。不手改生成的文件。
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
OBJECTS = ROOT / "model/contexts/apply/objects.yaml"
OUT = ROOT / "docs/design/generated/data-tables.md"

# ---------- 类型映射（实现设计第 1 节） ----------
SCALAR = {"文本": "text", "日期": "date", "时间": "timestamptz", "枚举": "text"}
REF_TYPES = {"引用", "角色", "文件"}
INT_HINTS = ("count", "limit", "seq", "version_no")

# ---------- 表设计决定 ----------
# 发布 1 建表的对象（Q-200），按 ER 图分组的顺序排列
TABLES = [
    "school", "school_source_policy", "program", "program_requirement", "application_round",
    "min_condition_item", "language_score_requirement", "document_requirement", "requirement_item_source", "pending_requirement_item", "manual_correction", "requirement_conflict", "requirement_change",
    "student", "background_source_text", "background_fact",
    "application", "material_checklist", "checklist_item", "ps_document", "ps_version", "ps_answer",
]

# 由子表承载、不在本表建列的成员（第一范式，Q-204）
SPLIT = {
    ("program", "streams"): "program_stream",
    ("program_requirement", "required_materials"): "requirement_material",
    ("background_fact", "corrections"): "background_fact_correction",
    ("application", "submit_corrections"): "application_submit_correction",
}
# 发布 1 不建列的成员（所属功能不在发布 1）
SKIP = {("application", "progress"): "申请进展属后续发布"}
# 改由外键表达的成员（Q-202、Q-204）
REPLACED = {
    ("school_source_policy", "school"): "school_id",
}

# 外键：表 -> [(列, 目标表, 目标列, 可空, 关系或说明, 删除时)]
FKS = {
    "school_source_policy": [("school_id", "school", "id", False, "rel.apply.school_has_source_policy", "CASCADE")],
    "program": [("school_id", "school", "id", False, "rel.apply.program_of_school", "RESTRICT")],
    "program_requirement": [("program_id", "program", "id", False, "rel.apply.program_has_requirements", "CASCADE")],
    "application_round": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_rounds", "CASCADE")],
    "min_condition_item": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_min_conditions", "CASCADE")],
    "language_score_requirement": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_language_scores", "CASCADE")],
    "document_requirement": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_documents", "CASCADE")],
    "requirement_item_source": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_item_sources", "CASCADE")],
    "pending_requirement_item": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_pending_items", "CASCADE")],
    "manual_correction": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_corrections", "CASCADE")],
    "requirement_conflict": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_conflicts", "CASCADE")],
    "requirement_change": [("program_requirement_id", "program_requirement", "id", False, "rel.apply.requirement_has_changes", "CASCADE")],
    "background_source_text": [("student_id", "student", "id", False, "rel.apply.student_has_source_texts", "CASCADE")],
    "background_fact": [("student_id", "student", "id", False, "rel.apply.student_has_facts", "CASCADE")],
    "application": [
        ("student_id", "student", "id", False, "rel.apply.application_of_student", "RESTRICT"),
        ("program_id", "program", "id", False, "申请项目（申请的身份，Q-202）", "RESTRICT"),
        ("program_requirement_id", "program_requirement", "id", False, "rel.apply.application_uses_requirement", "RESTRICT"),
    ],
    "material_checklist": [("application_id", "application", "id", False, "rel.apply.application_has_checklist", "CASCADE")],
    "checklist_item": [("material_checklist_id", "material_checklist", "id", False, "rel.apply.checklist_has_items", "CASCADE")],
    "ps_document": [("application_id", "application", "id", False, "rel.apply.application_has_ps", "RESTRICT")],
    "ps_version": [("ps_document_id", "ps_document", "id", False, "rel.apply.document_has_versions", "CASCADE")],
    "ps_answer": [("ps_version_id", "ps_version", "id", False, "rel.apply.version_has_answers", "CASCADE")],
}
# 引用、角色、文件类型成员的外键目标
REF_TARGET = {
    ("manual_correction", "corrected_by"): ("app_user", "RESTRICT"),
    ("student", "responsible_consultant"): ("app_user", "RESTRICT"),
    ("background_source_text", "file"): ("stored_file", "RESTRICT"),
    ("application", "target_round"): ("application_round", "RESTRICT"),
    ("checklist_item", "final_version"): ("ps_version", "RESTRICT"),
    ("ps_version", "source_file"): ("stored_file", "RESTRICT"),
}
REF_REL = {
    ("application", "target_round"): "rel.apply.application_targets_round",
    ("checklist_item", "final_version"): "rel.apply.item_refers_version",
}

# 唯一约束：模型身份，或身份的物理表达
UNIQUE = {
    "school": [("school_name",)],
    "school_source_policy": [("school_id",)],
    "program": [("school_id", "program_name")],
    "program_requirement": [("program_id", "season", "stream"), ("id", "program_id", "season", "stream")],
    "application_round": [("program_requirement_id", "round_name"), ("id", "program_requirement_id")],
    "min_condition_item": [("program_requirement_id", "score_item")],
    "language_score_requirement": [("program_requirement_id", "exam")],
    "document_requirement": [("program_requirement_id", "document_name")],
    "requirement_item_source": [("program_requirement_id", "item")],
    "pending_requirement_item": [("program_requirement_id", "item")],  # 每项最多一条当前待核对（Q-215）
    "manual_correction": [("program_requirement_id", "corrected_item", "corrected_at")],
    "requirement_conflict": [("program_requirement_id", "item", "found_at")],
    "requirement_change": [("program_requirement_id", "item", "synced_at")],
    "student": [("name", "created_on")],
    "background_source_text": [("student_id", "pasted_at")],
    "background_fact": [("student_id", "fact_no")],
    "application": [("student_id", "program_id", "season")],
    "material_checklist": [("application_id",)],
    "checklist_item": [("material_checklist_id", "material")],
    "ps_document": [("application_id",)],
    "ps_version": [("ps_document_id", "version_no")],
    "ps_answer": [("ps_version_id", "seq")],
}
# 复合外键：跨表一致性由数据库保证（Q-202、Q-204）
COMPOSITE_FK = {
    "program_requirement": [(("program_id", "stream"), "program_stream", ("program_id", "stream"),
                             "分支必须是该项目的分支选项之一")],
    "application": [
        (("program_requirement_id", "program_id", "season", "selected_stream"), "program_requirement",
         ("id", "program_id", "season", "stream"), "适用的要求与项目、申请季、所选分支一致；一个项目只选一个分支"),
        (("target_round_id", "program_requirement_id"), "application_round", ("id", "program_requirement_id"),
         "目标批次属于该申请适用的要求"),
    ],
}
# 不是模型成员、为身份或复合外键加的列
EXTRA_COLS = {
    "application": [("season", "text", False, "申请季（申请的身份，Q-202）")],
}
# 按查询需要另建的索引（Q-204）
EXTRA_INDEX = {
    "application": ["(status)"],
    "program_requirement": ["(program_id) WHERE obtained_by = 'ai_unverified'  -- 复核列表"],
}
# 入口检查的跨表一致性（复合外键做不到）
# (列, 说明, 必填的条件)：必填的条件是同一行其他列的取值，投影带上，基于模型的测试构造数据时据此补上该列
ENTRY_CHECKS = [
    ("checklist_item.final_version_id", "PS 一项必须有最终版本，且属于同一申请的 PS 稿件（跨申请材料清单、申请、PS 稿件三张表，Q-241）",
     {"kind": "ps"}),
]

# 子表（第一范式，Q-204）
CHILD = {
    "program_stream": dict(
        source="obj.apply.program 分支选项",
        cols=[("program_id", "uuid", False, "FK → program.id ON DELETE CASCADE", "申请项目"),
              ("stream", "text", False, "", "分支；没有分支的项目记一行空字符串，作为唯一的默认分支")],
        unique=[("program_id", "stream")]),
    "requirement_material": dict(
        source="obj.apply.program_requirement 材料要求",
        cols=[("program_requirement_id", "uuid", False, "FK → program_requirement.id ON DELETE CASCADE", "项目要求"),
              ("material", "text", False, "", "材料，官网原文"),
              ("category", "text", False, "CHECK (category IN ('ps', 'document', 'other'))", "类别：PS、其他文书、其他；由该校解析规则标出（Q-241、Q-266）"),
              ("copies", "integer", True, "", "份数；官网没写为空"),
              ("necessity", "text", True, "CHECK (necessity IN ('required', 'optional'))", "是否必交；官网没写为空"),
              ("note", "text", True, "", "说明，如开具时间、附带证明")],
        unique=[("program_requirement_id", "material")]),
    "background_fact_correction": dict(
        source="obj.apply.background_fact 更正记录",
        cols=[("background_fact_id", "uuid", False, "FK → background_fact.id ON DELETE CASCADE", "背景事实"),
              ("corrected_at", "timestamptz", False, "", "更正时间"),
              ("old_content", "text", True, "", "旧内容（补充时为空）"),
              ("new_content", "text", False, "", "新内容；学生对真实性的说明按原话记")],
        unique=[("background_fact_id", "corrected_at")]),
    "application_submit_correction": dict(
        source="obj.apply.application 递交记录改正",
        cols=[("application_id", "uuid", False, "FK → application.id ON DELETE CASCADE", "申请"),
              ("corrected_at", "timestamptz", False, "", "改正时间"),
              ("reason", "text", False, "", "原因（必填）")],
        unique=[("application_id", "corrected_at")]),
}
ASSOC = {
    "background_fact__background_source_text": dict(
        source="rel.apply.fact_from_source_text",
        cols=[("background_fact_id", "uuid", False, "FK → background_fact.id ON DELETE CASCADE", "背景事实"),
              ("background_source_text_id", "uuid", False, "FK → background_source_text.id ON DELETE CASCADE", "背景原文")],
        pk=("background_fact_id", "background_source_text_id")),
}
FACT_TABLES = {
    "fact_ps_over_limit": dict(
        source="fact.apply.ps_over_limit（留存）",
        cols=[("ps_version_id", "uuid", False, "FK → ps_version.id ON DELETE CASCADE", "PS 版本"),
              ("value", "text", False, "CHECK (value IN ({fact_values}))", "取值编号"),
              ("basis", "jsonb", False, "", "依据：检查时的上限与计数"),
              ("computed_at", "timestamptz", False, "", "计算时间"),
              ("model_version", "text", False, "", "模型版本")],
        unique=[("ps_version_id",)]),
}
COMMON = "`id uuid PK`、`created_at`、`updated_at`、`updated_by`、`row_version`（乐观锁）、`model_version`"

GROUPS = [
    ("项目知识库", ["school", "school_source_policy", "program", "program_stream", "program_requirement",
                "requirement_item_source", "pending_requirement_item", "requirement_material",
                "application_round", "min_condition_item", "language_score_requirement", "document_requirement", "manual_correction",
                "requirement_conflict", "requirement_change", "app_user"]),
    ("学生与背景事实", ["app_user", "student", "background_source_text", "background_fact",
                   "background_fact_correction", "background_fact__background_source_text", "stored_file"]),
    ("申请、申请材料清单与 PS", ["student", "program_requirement", "requirement_material", "application_round",
                         "application", "application_submit_correction", "material_checklist", "checklist_item",
                         "ps_document", "ps_version", "ps_answer", "fact_ps_over_limit", "stored_file"]),
]


REL_NAMES: dict[str, str] = {}
FACTS: dict[str, dict] = {}
FACT_OF = {"fact_ps_over_limit": "fact.apply.ps_over_limit"}


def load():
    data = yaml.safe_load(OBJECTS.read_text())
    REL_NAMES.update({r["id"]: r["name"] for r in data["relations"]})
    FACTS.update({f["id"]: f for f in data["facts"]})
    return {o["id"].split(".")[-1]: o for o in data["objects"]}


def label(why):
    """ER 图上用关系名称，不用 ID。"""
    for rid, rname in REL_NAMES.items():
        if rid in why:
            return rname
    return why.split("（")[0]


def col_type(attr):
    t = attr.get("type")
    if t == "数值":
        return "integer" if any(h in attr["key"] for h in INT_HINTS) else "numeric"
    if t in REF_TYPES:
        return "uuid"
    if t == "列表":
        return "text[]"
    return SCALAR[t]


def build(objs):
    """返回 {表: dict(cols=[(列, 类型, 可空, 约束, 说明)], unique, fks, checks, source)}。"""
    out = {}
    for name in TABLES:
        o = objs[name]
        identity = set(o.get("identity") or [])
        cols = [("id", "uuid", False, "PK", "")]
        fk_list = []
        for c, tgt, tcol, nullable, why, on_del in FKS.get(name, []):
            cols.append((c, "uuid", nullable, f"FK → {tgt}.{tcol} ON DELETE {on_del}", why))
            fk_list.append(c)
        for c, t, nullable, why in EXTRA_COLS.get(name, []):
            cols.append((c, t, nullable, "", why))
        for a in o.get("attributes", []):
            key = a["key"]
            if (name, key) in SPLIT or (name, key) in SKIP:
                continue
            nullable = ("when_empty" in a) and (a["name"] not in identity)
            if (name, key) in REPLACED:
                col = REPLACED[(name, key)]
                if col in fk_list:
                    continue
                tgt = "requirement_material" if col == "requirement_material_id" else "school"
                cols.append((col, "uuid", False, f"FK → {tgt}.id ON DELETE RESTRICT", f"{a['name']}（改由外键表达）"))
                continue
            if a.get("type") in REF_TYPES:
                tgt, on_del = REF_TARGET[(name, key)]
                rel = REF_REL.get((name, key), "")
                cols.append((key + "_id", "uuid", nullable, f"FK → {tgt}.id ON DELETE {on_del}",
                             a["name"] + (f"（{rel}）" if rel else "")))
                continue
            cons = ""
            if a.get("values"):
                vals = ", ".join(f"'{v['key']}'" for v in a["values"])
                cons = f"CHECK ({key} IN ({vals}))"
            cols.append((key, col_type(a), nullable, cons, a["name"]))
        st = o.get("states")
        if st:
            vals = ", ".join(f"'{v['key']}'" for v in st["values"])
            cols.append(("status", "text", False, f"CHECK (status IN ({vals}))", "状态"))
        out[name] = dict(cols=cols, unique=UNIQUE.get(name, []), source=o["id"])
    for name, spec in {**CHILD, **FACT_TABLES}.items():
        cols = spec["cols"]
        if name in FACT_TABLES:  # 取值约束从模型的事实取值编号生成
            vals = ", ".join(f"'{v['key']}'" for v in FACTS[FACT_OF[name]]["values"])
            cols = [(c, t, n, cons.replace("{fact_values}", vals), w) for c, t, n, cons, w in cols]
        out[name] = dict(cols=[("id", "uuid", False, "PK", "")] + cols, unique=spec["unique"],
                         source=spec["source"])
    for name, spec in ASSOC.items():
        out[name] = dict(cols=spec["cols"], unique=[], source=spec["source"], pk=spec["pk"])
    return out


def indexes(name, t):
    """外键列建索引，已是主键或某个唯一约束首列的不重复建；另加按查询需要的索引。"""
    leading = {u[0] for u in t["unique"]}
    if t.get("pk"):
        leading.add(t["pk"][0])
    idx = [f"({c})" for c, _, _, cons, _ in t["cols"] if cons.startswith("FK") and c not in leading]
    return idx + EXTRA_INDEX.get(name, [])


def mermaid(tables, group):
    rels = []
    def add(a, card, b, label):
        if a in group and b in group:
            rels.append(f'  {a} {card} {b} : "{label}"')
    for name in group:
        if name not in tables:
            continue
        for c, _, nullable, cons, why in tables[name]["cols"]:
            if not cons.startswith("FK"):
                continue
            tgt = cons.split("→ ")[1].split(".")[0]
            one = "|o" if nullable else "||"
            uniq = any(u == (c,) for u in tables[name]["unique"])
            many = "o|" if uniq else "o{"
            add(tgt, f"{one}--{many}", name, label(why) or tgt)
        for cols, tgt, _, why in COMPOSITE_FK.get(name, []):
            pass
    lines = ["erDiagram"] + sorted(set(rels), key=rels.index)
    for name in group:
        if name in tables:
            t = tables[name]
            lines.append(f"  {name} {{")
            uk_cols = {c for u in t["unique"] for c in u if c != "id"}
            for c, typ, nullable, cons, why in t["cols"]:
                keys = []
                if cons == "PK" or (t.get("pk") and c in t["pk"]):
                    keys.append("PK")
                if cons.startswith("FK") or any(c in fk[0] for fk in COMPOSITE_FK.get(name, [])):
                    keys.append("FK")
                if c in uk_cols:
                    keys.append("UK")
                note = label(why) if why else ""
                if nullable:
                    note = (note + " 可空").strip()
                lines.append(f"    {typ} {c}" + (f" {','.join(keys)}" if keys else "") + (f' "{note}"' if note else ""))
            lines.append("  }")
        elif name == "app_user":
            lines += ["  app_user {", "    uuid id PK", '    text login UK "登录名"', '    text role "角色"', "  }"]
        elif name == "stored_file":
            lines += ["  stored_file {", "    uuid id PK", '    text path "数据盘路径"', '    text sha256 "哈希"', "  }"]
    return "\n".join(lines)


def render(tables):
    out = ["# 数据表明细（发布 1）", "",
           "> 本文件由 `python3 model/tables.py` 从 BA-L1 生成，不手改。映射规则、模型之外的表、偏离与待确认见[实现设计](../implementation.md)第 1 节。", "",
           f"- 每张业务表另有通用列：{COMMON}；子表、事实表同样带通用列，关联表只有两侧外键。",
           "- 可空：身份成员和外键不可空；模型写了“为空时”的成员可空；其余不可空（Q-204）。",
           "- 枚举列和状态列带 CHECK 约束，取值为模型的取值编号。",
           "- 索引：外键列都建索引，已是主键或唯一约束首列的不重复建；另按查询需要建的在各表末尾列出。", ""]
    out += ["## ER 图", "",
            "鸦脚记法：`||` 恰好一个，`|o` 零或一个，`o{` 零或多个，`o|` 零或一个（被引用方唯一）；外键不可空的一端画 `||`，可空的画 `|o`。连线上的文字是 BA-L1 关系或外键的说明。复合外键见各表明细。", ""]
    for title, group in GROUPS:
        out += [f"### {title}", "", "```mermaid", mermaid(tables, group), "```", ""]
    out += ["## 表明细", ""]
    for name, t in tables.items():
        out += [f"### `{name}`", "", f"对应：{t['source']}", "",
                "| 列 | 类型 | 可空 | 约束 | 说明 |", "|---|---|---|---|---|"]
        for c, typ, nullable, cons, why in t["cols"]:
            out.append(f"| `{c}` | {typ} | {'是' if nullable else '否'} | {cons} | {why} |")
        out.append("")
        if t.get("pk"):
            out.append(f"- 主键：`({', '.join(t['pk'])})`")
        for u in t["unique"]:
            out.append(f"- 唯一：`({', '.join(u)})`")
        for cols, tgt, tcols, why in COMPOSITE_FK.get(name, []):
            out.append(f"- 复合外键：`({', '.join(cols)})` → `{tgt} ({', '.join(tcols)})`：{why}")
        for i in indexes(name, t):
            out.append(f"- 索引：`{i}`")
        out.append("")
    out += ["## 入口检查的跨表一致性", "", "复合外键做不到的，由业务活动入口检查：", ""]
    out += [f"- `{c}`：{why}" for c, why, _ in ENTRY_CHECKS]
    out += ["", "## 发布 1 不建列的成员", ""]
    out += [f"- `{t}.{k}`：{why}" for (t, k), why in SKIP.items()]
    out.append("")
    return "\n".join(out)


def main():
    text = render(build(load()))
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text() != text:
            print(f"{OUT.relative_to(ROOT)} 与模型不一致，请运行 python3 model/tables.py")
            sys.exit(1)
        print("数据表明细与模型一致")
        return
    OUT.write_text(text)
    print(f"已生成 {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
