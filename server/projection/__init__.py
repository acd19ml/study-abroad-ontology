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
            )
            for name, o in data["objects"].items()
        }
        self._facts = {
            ref: FactSpec(ref, f["id"], f.get("expr"), f.get("values") or {}, f.get("retained"))
            for ref, f in data.get("facts", {}).items()
        }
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

    def has_object(self, name) -> bool:
        return name in self._objects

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

    def activity(self, activity_id) -> ActivitySpec:
        try:
            return self._activities[activity_id]
        except KeyError:
            raise ProjectionError(f"投影中没有业务活动 {activity_id}") from None
