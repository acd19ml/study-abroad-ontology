"""投影的加载与只读查询（模块设计 projection.md）。B 类：不含业务内容。

投影文件由 model/projection.py 从模型生成，随代码部署；服务启动时一次性载入，进程内只读。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


class ProjectionError(Exception):
    """投影缺失、损坏、版本不符，或查询了投影中没有的元素（程序错误或投影过期）。"""


@dataclass(frozen=True)
class Member:
    name: str
    column: str | None
    values: dict[str, str] = field(default_factory=dict)  # 取值编号 -> 名称
    list: dict | None = None  # 列表成员存在子表：{table, fk, column}
    type: str = "文本"  # 数值、日期、列表；其余按文字

    def name_of(self, key):
        if key is None or not self.values:
            return key
        return self.values.get(key, key)

    def key_of(self, name):
        for k, n in self.values.items():
            if n == name:
                return k
        return name


@dataclass(frozen=True)
class Relation:
    name: str
    object: str
    many: bool
    column: str  # many 或 inverse：对方表指向本对象的外键列；否则：本表指向对方的外键列
    inverse: bool = False  # 到一的关联，外键在对方表上（一对一的反向）


@dataclass(frozen=True)
class ObjectSpec:
    name: str
    table: str
    members: dict[str, Member]
    relations: dict[str, Relation]
    transitions: tuple = ()  # ({from, to, by, when}, ...)：状态编号；from 为 None 表示新建
    owner: tuple | None = None  # (所属对象名称, 本表指向它的外键列)：组合关系的上一级，一致性边界据此找根
    identity: tuple = ()  # 标识中的成员名称（所属对象另由 owner 给出）
    label: tuple = ()  # 完整的标识：成员、到一的关联、“关联.成员”路径（界面和问 AI 据此给实例起名称）
    id: str = ""  # 元素 ID：界面按它取名称

    def member(self, name) -> Member:
        try:
            return self.members[name]
        except KeyError:
            raise ProjectionError(f"对象 {self.name} 没有成员 {name}") from None

    def relation(self, name) -> Relation:
        try:
            return self.relations[name]
        except KeyError:
            raise ProjectionError(f"对象 {self.name} 没有关联 {name}") from None


@dataclass(frozen=True)
class FactSpec:
    ref: str
    id: str
    expr: dict | None
    values: dict[str, str]
    retained: dict | None  # {table, column}：留存的事实读事实表，不重算

    def key_of(self, name):
        for k, n in self.values.items():
            if n == name:
                return k
        return name


@dataclass(frozen=True)
class ActivitySpec:
    id: str
    pre: object | None
    pre_text: str | None
    raw: dict

    @property
    def target(self) -> str | None:
        """作用对象：执行时先选定它的一个实例。"""
        return self.raw.get("target", self.raw.get("object"))

    @property
    def object(self) -> str | None:
        """主体：事件与约束所属的对象。改变作用对象的活动即作用对象，只新建别的对象的为新建的对象。"""
        return self.raw.get("object")

    @property
    def targeted(self) -> bool:
        """主体就是作用对象的已有实例；否则主体是新建的。"""
        return bool(self.raw.get("targeted"))

    @property
    def executor(self) -> str:
        """执行方式：human 人工、ai、system 系统。"""
        return self.raw["executor"]

    @property
    def writes(self) -> dict[str, list[str]]:
        """允许写入的表和列（后置结果的属性、引用、要保存的事实、列表子表）。"""
        return self.raw.get("writes", {})

    @property
    def creates(self) -> dict[str, list[str]]:
        """只在插入时允许写的列：所属实例的外键。"""
        return self.raw.get("creates", {})

    @property
    def fixed(self) -> dict[str, dict]:
        """固定写入：表 -> {列: 取值编号}。"""
        return self.raw.get("fixed", {})

    @property
    def emits(self) -> list[str]:
        return self.raw.get("emits", [])

    @property
    def removes(self) -> list[str]:
        """后置结果声明可删除的对象所在的表。"""
        return self.raw.get("removes", [])


@dataclass(frozen=True)
class ExtensionSpec:
    id: str
    name: str
    serves: tuple
    input: dict  # 名称 -> {type, many}：type 为属性类型、对象名称或“对象.成员”
    output: dict


class Projection:
    def __init__(self, data: dict):
        self.version: str = data["version"]
        self._objects = {
            name: ObjectSpec(
                name=name,
                table=o["table"],
                members={m: Member(m, s.get("column"), s.get("values") or {}, s.get("list"), s.get("type", "文本")) for m, s in o.get("members", {}).items()},
                relations={r: Relation(r, s["object"], s["many"], s["column"], s.get("inverse", False))
                           for r, s in o.get("relations", {}).items()},
                transitions=tuple((o.get("states") or {}).get("transitions", ())),
                owner=(o["owner"]["object"], o["owner"]["column"]) if o.get("owner") else None,
                identity=tuple(o.get("identity", ())),
                label=tuple(o.get("label", ())),
                id=o.get("id", ""),
            )
            for name, o in data["objects"].items()
        }
        self._facts = {
            ref: FactSpec(ref, f["id"], f.get("expr"), f.get("values") or {}, f.get("retained"))
            for ref, f in data.get("facts", {}).items()
        }
        self._constraints = tuple(data.get("constraints", ()))
        self._entry_checks = tuple(data.get("entry_checks", ()))
        self._labels = data.get("labels", {"elements": {}, "members": {}})
        self._policies = tuple(data.get("policies", ()))
        self._events: dict[str, list[str]] | None = data.get("events")
        self._extensions = {
            xid: ExtensionSpec(xid, x["name"], tuple(x.get("serves", ())), x.get("input", {}), x.get("output", {}))
            for xid, x in data.get("extensions", {}).items()
        }
        self._associations = data.get("associations", {})
        self._semantic = data.get("semantic", {"nodes": {}, "edges": [], "dangling": []})
        self._tools = tuple(data.get("tools", ()))
        self._activities = {
            aid: ActivitySpec(aid, a.get("pre"), a.get("pre_text"), a) for aid, a in data.get("activities", {}).items()
        }

    @classmethod
    def load(cls, path: Path, expect_version: str) -> "Projection":
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ProjectionError(f"投影文件不存在：{path}") from None
        except json.JSONDecodeError as ex:
            raise ProjectionError(f"投影文件损坏：{path}（{ex}）") from None
        if data.get("version") != expect_version:
            raise ProjectionError(f"投影版本 {data.get('version')} 与代码期望的 {expect_version} 不一致")
        return cls(data)

    def object(self, name) -> ObjectSpec:
        try:
            return self._objects[name]
        except KeyError:
            raise ProjectionError(f"投影中没有对象 {name}") from None

    def semantic_index(self) -> dict:
        """语义服务索引（Q-245）：节点、边、指向索引外元素的引用。"""
        return self._semantic

    def tools(self) -> tuple:
        """查询类逻辑工具：{id, name, purpose, objects, needs[{name, meaning, values}], returns[{name, from, meaning}]}。"""
        return self._tools

    def orders(self) -> dict[str, tuple[str, dict]]:
        """排序规则：名称 -> (编号, {among, include, order, undefined_when})。"""
        return {n["name"]: (i, n["fields"]["check"]) for i, n in self._semantic["nodes"].items()
                if isinstance(n["fields"].get("check"), dict) and "among" in n["fields"]["check"]}

    def labels(self) -> dict:
        """界面名称与口径：元素 ID / 成员编号 -> 名称、含义、取值名称（/projection/labels）。"""
        return self._labels

    def objects(self) -> dict[str, ObjectSpec]:
        return dict(self._objects)

    def activities(self) -> dict[str, ActivitySpec]:
        return dict(self._activities)

    def policies(self) -> tuple:
        return self._policies

    def has_object(self, name) -> bool:
        return name in self._objects

    def association(self, table) -> dict | None:
        """关联表：{from, name, ends: {列: 对象名称}}；不是关联表时返回 None。"""
        return self._associations.get(table)

    def association_of(self, obj_name, relation_name) -> str:
        """对象出发的多对多引用关系 -> 关联表。"""
        for t, spec in self._associations.items():
            if spec["from"] == obj_name and spec["name"] == relation_name:
                return t
        raise ProjectionError(f"投影中没有 {obj_name} 的关系 {relation_name}")

    def object_of_table(self, table) -> ObjectSpec | None:
        return next((o for o in self._objects.values() if o.table == table), None)

    def fact(self, ref) -> FactSpec:
        try:
            return self._facts[ref]
        except KeyError:
            raise ProjectionError(f"投影中没有业务事实 {ref}") from None

    def entry_checks(self) -> tuple:
        """入口检查的跨表一致性中按条件必填的列：{table, column, required_when（同一行其他列的取值）}。"""
        return self._entry_checks

    def fact_by_id(self, fact_id) -> FactSpec:
        for f in self._facts.values():
            if f.id == fact_id:
                return f
        raise ProjectionError(f"投影中没有业务事实 {fact_id}")

    def facts(self) -> dict[str, FactSpec]:
        return dict(self._facts)

    def constraints(self) -> tuple:
        """约束规则：{id, applies_to（活动 ID 或对象名称）, result（deny/flag/escalate）, check（违反条件）}。"""
        return self._constraints

    def policies_for(self, event_id) -> list[dict]:
        """事件触发的策略：{id, trigger, when（受限表达式或 None）, then（目标活动 ID）}。"""
        return [x for x in self._policies if event_id in (x.get("trigger") or ())]

    def event_payload(self, event_id) -> list[str] | None:
        """事件携带的数据的名称；投影没有登记事件时为 None。"""
        return None if self._events is None else self._events.get(event_id, [])

    def scheduled_policies(self) -> list[dict]:
        return [x for x in self._policies if x.get("schedule")]

    def extension(self, ext_id) -> ExtensionSpec:
        try:
            return self._extensions[ext_id]
        except KeyError:
            raise ProjectionError(f"投影中没有扩展点 {ext_id}") from None

    def extensions(self) -> dict[str, ExtensionSpec]:
        return dict(self._extensions)

    def columns(self, obj_name: str, values: dict) -> dict:
        """按成员名称写成的值 -> 本表的列（扩展点输出用模型名称，Q-236）；取值名称换成取值编号。
        列表成员和关联不在本表，忽略；未知名称报错。"""
        spec = self.object(obj_name)
        out = {}
        for name, v in values.items():
            m = spec.members.get(name)
            if m is None:
                if name in spec.relations:
                    continue
                raise ProjectionError(f"对象 {obj_name} 没有成员 {name}")
            if m.column and not m.list:
                out[m.column] = m.key_of(v) if isinstance(v, str) else v
        return out

    def activity(self, activity_id) -> ActivitySpec:
        try:
            return self._activities[activity_id]
        except KeyError:
            raise ProjectionError(f"投影中没有业务活动 {activity_id}") from None
