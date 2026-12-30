"""按投影读单个实例：取一行、起名称、按名称找、沿关系走。B 类。都只读数据范围内的。"""
from __future__ import annotations

import psycopg

from server.answer_text import UNFILLED
from server.projection import ObjectSpec, Projection
from server.scope import NotVisible, Scope

NAME_DEPTH = 6  # 起名称时最多沿几层关系


class Instances:
    def __init__(self, p: Projection, scope: Scope, conn, naming: dict | None = None):
        self.p, self.scope, self.conn, self.naming = p, scope, conn, naming or {}

    def row(self, obj: str, pk) -> dict:
        """一行的全部列；不存在、不在范围内、编号格式不对的，都是 NotVisible。"""
        cond, args = self.scope.where(obj, "x")
        try:
            with self.conn.transaction():
                cur = self.conn.execute(f'SELECT * FROM "{self.p.object(obj).table}" x WHERE id = %s AND {cond}', (pk, *args))
                r = cur.fetchone()
        except psycopg.errors.InvalidTextRepresentation:
            r = None
        if r is None:
            raise NotVisible()
        return dict(zip([d.name for d in cur.description], r))

    def values(self, obj: str, row: dict, names=None) -> dict:
        """row（以列名为键）中属于这个对象的成员，换成业务名称和取值名称，空值写明是还没填写；names 限定只要哪些、按什么次序。"""
        members = self.p.object(obj).members
        out = {n: UNFILLED if (v := row[m.column]) is None or v == "" else m.name_of(v) for n, m in members.items() if m.column in row}
        return {n: out[n] for n in names if n in out} if names is not None else out

    # ---------- 名称 ----------

    def name(self, obj: str, row: dict, depth: int = 0) -> str | None:
        """按模型中的标识起名称：成员取值、到一关联的对方名称、“关联.成员”路径，依次用“ · ”连接。
        业务模块登记了名称写法的对象按登记的写。"""
        if obj in self.naming:
            return self.naming[obj](self.conn, row, self.scope.everything)
        return " · ".join(self._parts(self.p.object(obj), row, depth)) or None

    def _parts(self, o: ObjectSpec, row: dict, depth: int = 0) -> list[str]:
        return [x for x in (self._part(o, row, ref, depth) for ref in o.label) if x]

    def _part(self, o: ObjectSpec, row: dict, ref: str, depth: int) -> str | None:
        head, _, rest = ref.partition(".")
        if head in o.members and o.members[head].column:
            v = row.get(o.members[head].column)
            return None if v is None else str(o.members[head].name_of(v))
        if head not in o.relations or depth >= NAME_DEPTH:
            return None
        found = self.related(o, head, row)
        if found is None:
            return None
        other = self.p.object(o.relations[head].object)
        try:
            theirs = self.row(other.name, found)
        except NotVisible:
            return None
        return self._part(other, theirs, rest, depth + 1) if rest else self.name(other.name, theirs, depth + 1)

    def related(self, o: ObjectSpec, relation: str, row: dict):
        """到一关联的对方主键。"""
        r = o.relations[relation]
        if r.many:
            return None
        if r.inverse:
            x = self.conn.execute(f'SELECT id FROM "{self.p.object(r.object).table}" WHERE "{r.column}" = %s LIMIT 1', (row["id"],)).fetchone()
            return x and x[0]
        return row.get(r.column)

    def ref(self, obj: str, pk, row: dict | None = None) -> dict:
        """{类型, id, 名称}：给大模型和对话中的对象。没有标识的对象没有名称。"""
        name = self.name(obj, row or self.row(obj, pk)) if self.p.object(obj).label or obj in self.naming else None
        return {"类型": obj, "id": str(pk), **({"名称": name} if name else {})}

    def ref_or_none(self, obj: str, pk) -> dict | None:
        try:
            return None if pk is None else self.ref(obj, pk)
        except NotVisible:
            return None

    # ---------- 查找 ----------

    def all(self, obj: str) -> list[dict]:
        cond, args = self.scope.where(obj, "x")
        cur = self.conn.execute(f'SELECT * FROM "{self.p.object(obj).table}" x WHERE {cond} ORDER BY id', args)
        names = [d.name for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def find(self, obj: str, text: str) -> list:
        """按 id 或名称找，返回主键：名称中有一段正好相同的优先，否则取各词都出现在名称里的。"""
        if self.scope.visible(self.conn, obj, text):
            return [text]
        words, o = text.lower().split(), self.p.object(obj)
        parts = {r["id"]: self._parts(o, r) + ([self.naming[obj](self.conn, r, self.scope.everything)] if obj in self.naming else []) for r in self.all(obj)}
        same = [pk for pk, xs in parts.items() if text in xs]
        return same or [pk for pk, xs in parts.items() if words and all(w in " ".join(xs).lower() for w in words)]

    def home(self, obj: str, pk, pages: set[str]) -> dict | None:
        """沿到一关联找最近的、属于 pages（对象名称或编号）的实例，没有时为 None。"""
        level, seen = [(obj, pk)], set()
        while level:
            rows = []
            for name, k in level:
                try:
                    rows.append((self.p.object(name), k, self.row(name, k)))
                except NotVisible:
                    continue
            for o, k, _ in rows:
                if o.name in pages or o.id in pages:
                    return {"类型": o.id or o.name, "id": str(k)}
            seen |= {name for name, _ in level}
            level = [(r.object, row[r.column]) for o, _, row in rows for r in o.relations.values()
                     if not r.many and not r.inverse and r.object not in seen and row.get(r.column) is not None]
        return None
