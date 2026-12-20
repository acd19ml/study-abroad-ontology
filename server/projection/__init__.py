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
    def object(self) -> str | None:
        """活动作用的对象（新建类活动为输出对象）。"""
        return self.raw.get("object")

    @property
    def roles(self) -> list[str]:
        return self.raw.get("roles", [])

    @property
    def writes(self) -> dict[str, list[str]]:
        """允许写入的表和列（后置结果的成员、输出对象的外键、留存事实表、列表子表）。"""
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


class Projection:
    def __init__(self, data: dict):
        self.version: str = data["version"]
        self._objects = {
            name: ObjectSpec(
                name=name,
                table=o["table"],
                members={m: Member(m, s.get("column"), s.get("values") or {}, s.get("list")) for m, s in o.get("members", {}).items()},
                relations={r: Relation(r, s["object"], s["many"], s["column"], s.get("inverse", False))
                           for r, s in o.get("relations", {}).items()},
                transitions=tuple((o.get("states") or {}).get("transitions", ())),
                owner=(o["owner"]["object"], o["owner"]["column"]) if o.get("owner") else None,
            )
            for name, o in data["objects"].items()
        }
        self._facts = {
            ref: FactSpec(ref, f["id"], f.get("expr"), f.get("values") or {}, f.get("retained"))
            for ref, f in data.get("facts", {}).items()
        }
        self._constraints = tuple(data.get("constraints", ()))
        self._labels = data.get("labels", {"elements": {}, "members": {}})
        self._policies = tuple(data.get("policies", ()))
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

    def object_of_table(self, table) -> ObjectSpec | None:
        return next((o for o in self._objects.values() if o.table == table), None)

    def fact(self, ref) -> FactSpec:
        try:
            return self._facts[ref]
        except KeyError:
            raise ProjectionError(f"投影中没有业务事实 {ref}") from None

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

    def scheduled_policies(self) -> list[dict]:
        return [x for x in self._policies if x.get("schedule")]

    def activity(self, activity_id) -> ActivitySpec:
        try:
            return self._activities[activity_id]
        except KeyError:
            raise ProjectionError(f"投影中没有业务活动 {activity_id}") from None
