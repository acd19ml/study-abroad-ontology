"""问 AI 的工具（agent-tools.md）。B 类：不含业务内容，对象、属性、查询、组件的名称都取自投影和登记。

- 查定义：search_definition、read_definition、explore_relations，读语义服务。
- 查数据：run_query 执行登记的预定义查询，filter_objects 按条件查一类对象，evaluate_assumption 按假设的情况求值。
- 界面：offer_choices、show_component 往回答中加一段，由运行时推送和保存。
数据范围由登录身份定，不是工具参数。每个工具的参数按同一份结构校验，返回统一的结构（第 5 节）。
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import psycopg

from model import expr as X
from server import auth, rules, schema, views
from server.ask_ai.runtime import RULES, ToolSpec
from server.projection import ObjectSpec, Projection
from server.query import Queries
from server.rules import judge
from server.scope import NotVisible
from server.semantic import CLOSE, Semantic

STATEMENT_TIMEOUT = "20s"  # 与每次工具调用的时限一致（runtime.Ask.tool_timeout）：超时的查询在库里也停下
LONG = 200  # 列出多个对象时，超过这个字数的属性不列
NEAR = "没有精确匹配。相近的结果可能都不是要找的，核对含义后再用；都不是的，模型中可能没有这个定义。查具体的业务数据用 run_query"
EMPTY = views.UNFILLED
EQ, HAS, FROM, UNTIL = "等于", "包含", "不早于", "不晚于"
NAME, ID = "名称", "id"
FACT, ORDER, JUDGE = "事实", "排序", "判定"
RELEASED = {True: "是", False: "否"}


class Field:
    """条件或分组用的一项：从所列对象沿 path 走到的那个对象上的属性、业务事实、编号或名称。"""

    def __init__(self, path: list, o: ObjectSpec, name: str, member=None, fact=None, kind: str | None = None):
        self.path, self.o, self.name, self.member, self.fact, self.kind = path, o, name, member, fact, kind

    @property
    def in_sql(self) -> bool:
        return self.fact is None and self.name != NAME or self.member is not None


class Tools:
    """一次工具调用：连接、当前用户，经查询入口取数。"""

    def __init__(self, q: Queries, semantic: Semantic, subject, conn):
        self.q, self.p, self.s, self.conn = q, q.p, semantic, conn
        self.subject = subject
        self.ctx = q.context(subject, conn)

    # ---------- 本步涉及的元素 ----------

    def obj_node(self, name: str) -> str | None:
        o = self.p.object(name)
        return o.id or next((i for i, n in self.s.nodes.items() if n["kind"] == "业务对象" and n["name"] == name), None)

    def ref_nodes(self, refs) -> list[str | None]:
        """表达式中的“对象.成员”引用 -> 元素编号。"""
        out = []
        for ref in refs:
            head, _, tail = ref.partition(".")
            if ref in self.p.facts():
                out.append(self.p.fact(ref).id)
            elif self.p.has_object(head):
                o, oid = self.p.object(head), self.obj_node(head)
                if tail in o.relations:
                    out.append(self.obj_node(o.relations[tail].object))
                else:
                    out.append(next((m for m in self.s.members.get(oid or "", []) if self.s.nodes[m]["name"] == tail), None))
        return out

    def expr_nodes(self, expr) -> list[str | None]:
        return self.ref_nodes([r for r, _ in X.refs(expr)]) if expr is not None else []

    def label(self, i: str) -> dict:
        n = self.s.nodes.get(i)
        return {"编号": i, "名称": self.s.full_name(i), "类别": n["kind"]} if n else {"编号": i, "名称": i, "类别": None}

    # ---------- 查定义 ----------

    def search_definition(self, args, run):
        kinds = sorted({n["kind"] for n in self.s.nodes.values()})
        if bad := [k for k in args.get("类型") or [] if k not in kinds]:
            raise views.invalid([schema.error("类型", f"没有元素类型“{'、'.join(bad)}”", kinds)])
        got = self.s.locate(args["关键词"], args.get("类型"))
        if not (hits := got["candidates"]):
            raise views.absent(args)
        exact, near = ([c for c in hits if (c["why"] in CLOSE) is close] for close in (False, True))
        run.touch([c["id"] for c in exact or near])
        listed = [[{**self.label(c["id"]), **({"含义": c["text"]} if c["text"] else {})} for c in part] for part in (exact, near)]
        said = [] if exact else [NEAR]
        if got["named"] > (shown := sum(self.s.called(c["id"], args["关键词"].strip()) for c in hits)):
            said.append(f"名称中含“{args['关键词'].strip()}”的共 {got['named']} 个，这里列出 {shown} 个，可以用更具体的词或“类型”缩小范围")
        return {"精确匹配": listed[0], "相近的结果": listed[1]}, {"说明": "；".join(said)} if said else {}

    def read_definition(self, args, run):
        i = args.get("编号")
        if not i:
            def top(kind):
                return [{"编号": k, "名称": n["name"], **({"边界": n["fields"]["boundary"]} if n["fields"].get("boundary") else {})}
                        for k, n in self.s.nodes.items() if n["kind"] == kind]
            return {"价值流": top("价值流"), "业务能力": top("业务能力")}
        n = self.node(i)
        fields = {**n["fields"], **({"values": list(n["values"].values())} if n.get("values") else {}),
                  **({"members": [self.s.nodes[m]["name"] for m in self.s.members[i]]} if i in self.s.members else {})}
        text = next((fields.pop(k) for k in ("definition", "meaning", "description") if fields.get(k)), None)
        run.touch([i])
        near = dict.fromkeys([n["owner"], *(e[4] for e in self.s.out.get(i, []))])
        return {**self.label(i), "含义": text, "内容": fields, "来源": n["refs"],
                "相关元素": [{"编号": x, "名称": self.s.full_name(x)} for x in near if x in self.s.nodes],
                **({"已上线": RELEASED[i in self.s.released]} if n["kind"] == "业务活动" else {}),
                **({"能执行的系统角色": who} if (who := self.s.roles_for(i)) else {}),
                **({"操作页面": where} if (where := self.s.pages_for(i)) else {})}

    def explore_relations(self, args, run):
        i, way = args["编号"], args["方向"]
        self.node(i)
        found = []
        if way != "被引用":
            found += [(e[4], e[1], "引用了") for e in self.s.out.get(i, [])]
        if way != "引用了":
            found += [(e[0], e[3] or e[1], "被引用") for e in self.s.inc.get(i, [])]
        every = [{**self.label(x), "关系": said, "方向": d} for x, said, d in dict.fromkeys(found)]
        for key in ("关系", "类别"):
            have = dict.fromkeys(x[key] for x in every)
            if args.get(key) and args[key] not in have:
                raise views.invalid([schema.error(key, f"没有“{args[key]}”", have)])
        asked = [x for x in every if all(x[k] == args[k] for k in ("关系", "类别") if args.get(k))]
        if len(asked) > views.LIST_LIMIT and not (args.get("关系") or args.get("类别")):
            run.touch([i])
            groups = Counter((x["方向"], x["关系"], x["类别"]) for x in asked)
            return {**self.label(i), "按类": [{"方向": d, "关系": said, "类别": k, "数量": n} for (d, said, k), n in groups.items()]}, {
                "共": len(asked), "说明": "相连的元素较多，用“关系”“类别”指定要列哪一类"}
        start = args.get("从第几条") or 1
        shown = asked[start - 1:start - 1 + views.LIST_LIMIT]
        run.touch([i, *(x["编号"] for x in shown)])
        left = start - 1 + len(shown) < len(asked)
        return {**self.label(i), "关系": shown}, {"共": len(asked), "已列出": len(shown), **({"说明": f"还没有列完，接着从第 {start + len(shown)} 条开始列"} if left else {})}

    def node(self, i: str) -> dict:
        if i not in self.s.nodes:
            raise views.Stop(views.UNDEFINED, 说明=f"模型中没有编号“{i}”；先用 search_definition 查找编号")
        return self.s.nodes[i]

    # ---------- 预定义查询 ----------

    def run_query(self, args, run):
        view = self.q.catalogue()[args["查询"]]
        run.touch([view.tool["id"], *(self.obj_node(o) for o in view.tool["objects"])])
        return self.q.answer(view.name, args["参数"], self.subject, self.conn)

    # ---------- 条件查询 ----------

    def object(self, name: str) -> ObjectSpec:
        o = self.p.object(name) if self.p.has_object(name) else next((o for o in self.p.objects().values() if o.id and o.id == name), None)
        if o is not None:
            self.ctx.require(o.name)
            return o
        if any(n["kind"] == "业务对象" and name in (n["name"], i) for i, n in self.s.nodes.items()):
            raise views.Stop(views.NOT_RELEASED, 说明=f"“{name}”在模型中有定义，功能还没有上线，没有数据")
        raise views.invalid([schema.error("对象", f"没有业务对象“{name}”", self.p.objects())])

    def facts_of(self, obj: str) -> list:
        return [f for f in self.p.facts().values() if f.ref.partition(".")[0] == obj]

    def field(self, o: ObjectSpec, text: str, at: str) -> Field:
        """属性名、业务事实名，或“对象.属性”（对象写名称或关系名，可以逐层写）。"""
        way: list = []
        while True:
            head, _, tail = text.partition(".")
            if not tail or head == o.name:
                return self.own(o, tail or head, way, at)
            path = self.path(o, head)
            if path is None:
                near = sorted({x for r in o.relations.values() for x in (r.name, r.object)})
                raise views.invalid([schema.error(at, f"“{o.name}”没有相连的“{head}”", near)])
            way, o, text = [*way, *path], self.p.object(path[-1].object), tail

    def own(self, o: ObjectSpec, name: str, path: list, at: str) -> Field:
        self.ctx.require(o.name)
        if name in o.members:
            oid = self.obj_node(o.name)
            kind = next((self.s.nodes[m]["fields"].get("type") for m in self.s.members.get(oid or "", []) if self.s.nodes[m]["name"] == name), None)
            return Field(path, o, name, member=o.members[name], kind=kind)
        if f"{o.name}.{name}" in self.p.facts():
            return Field(path, o, name, fact=self.p.fact(f"{o.name}.{name}"))
        if name == ID or name == NAME and o.label:
            return Field(path, o, name)
        have = [*o.members, *(f.ref.partition(".")[2] for f in self.facts_of(o.name)), *(f"{r.object}.…" for r in o.relations.values())]
        raise views.invalid([schema.error(at, f"“{o.name}”没有属性或业务事实“{name}”", dict.fromkeys(have))])

    def path(self, o: ObjectSpec, target: str) -> list | None:
        """到另一个对象的关系：先看直接的关系名称、对象名称，再沿到一关系找最近的。"""
        if target in o.relations:
            return [o.relations[target]]
        level, seen = [(o, [])], {o.name}
        while level:
            for at, way in level:
                direct = [r for r in at.relations.values() if r.object == target and (not r.many or at is o)]
                if direct:
                    return [*way, min(direct, key=lambda r: r.many)]
            level = [(self.p.object(r.object), [*way, r]) for at, way in level for r in at.relations.values()
                     if not r.many and r.object not in seen and not seen.add(r.object)]
        return None

    def condition(self, o: ObjectSpec, c: dict, at: str):
        """一个条件 -> (SQL, 参数) 或逐个对象判断的函数。取值不对时给出可选值，不当作没有这个条件。"""
        f, op, value = self.field(o, c["字段"], f"{at}.字段"), c["比较"], c.get("值")
        if (value is None) != (op == EMPTY):
            raise views.invalid([schema.error(f"{at}.值", "比较为“未填写”时不填" if op == EMPTY else "没有填写")])
        if op in (FROM, UNTIL):
            if f.kind not in ("日期", "时间"):
                raise views.invalid([schema.error(f"{at}.比较", f"“{f.name}”不是日期，不能比较早晚", [EQ, HAS, EMPTY])])
        if f.kind in ("日期", "时间") and op in (EQ, FROM, UNTIL):
            try:
                date.fromisoformat(str(value))
            except ValueError:
                raise views.invalid([schema.error(f"{at}.值", "日期写 YYYY-MM-DD")]) from None
        choices = f.fact.values if f.fact else f.member.values if f.member else {}
        if choices and op == EQ and value not in choices.values():
            raise views.invalid([schema.error(f"{at}.值", f"没有取值“{value}”", choices.values())])
        if not f.in_sql:
            words = str(value).lower().split()

            def fits(v):
                return v is None if op == EMPTY else v is not None and (v == value if op == EQ else all(w in v.lower() for w in words))
            return lambda pk: any(fits(v) for v in self.values(o, pk, f, blank=[None]))
        return self.nest(o.name, f.path, "x", lambda alias: self.compare(f, op, value, choices, alias))

    def compare(self, f: Field, op: str, value, choices: dict, alias: str) -> tuple[str, list]:
        if f.member is None:
            return ("false", []) if op == EMPTY else (f"{alias}.id::text = %s", [value])
        if f.member.list:
            l = f.member.list
            some = f'EXISTS (SELECT 1 FROM "{l["table"]}" l WHERE l."{l["fk"]}" = {alias}.id AND l."{l["column"]}" <> \'\''
            return (f"NOT {some})", []) if op == EMPTY else (f'{some} AND l."{l["column"]}" ILIKE %s)', [value if op == EQ else f"%{value}%"])
        col = f'{alias}."{f.member.column}"'
        if op == EMPTY:
            return f"({col} IS NULL OR {col}::text = '')", []
        if choices:
            return f"{col}::text = ANY(%s)", [[k for k, n in choices.items() if (n == value if op == EQ else value in n)]]
        if f.kind in ("日期", "时间") and op != HAS:
            return f"{col}::date {({EQ: '=', FROM: '>=', UNTIL: '<='})[op]} %s::date", [value]
        if op == EQ and f.kind == "数值" and (n := _number(value)) is not None:
            return f"regexp_replace({col}::text, '[^0-9.]', '', 'g') = %s", [str(n)] if isinstance(n, int) else [str(value)]
        return f"{col}::text ILIKE %s", [value.replace("%", "\\%") if op == EQ else f"%{value}%"]

    def nest(self, obj: str, path: list, alias: str, leaf) -> tuple[str, list]:
        """沿关系套子查询；每一层都只取范围内的。"""
        if not path:
            return leaf(alias)
        r, inner = path[0], alias + "_"
        cond, args = self.nest(r.object, path[1:], inner, leaf)
        scoped, more = self.ctx.scope.where(r.object, inner)
        table = self.p.object(r.object).table
        if r.many or r.inverse:
            return f'{alias}.id IN (SELECT {inner}."{r.column}" FROM "{table}" {inner} WHERE {cond} AND {scoped})', [*args, *more]
        return f'{alias}."{r.column}" IN (SELECT {inner}.id FROM "{table}" {inner} WHERE {cond} AND {scoped})', [*args, *more]

    def reach(self, o: ObjectSpec, pk, path: list) -> list:
        """沿关系到达的实例主键，范围内的。"""
        now = [(o, pk)]
        for r in path:
            other, found = self.p.object(r.object), []
            scoped, args = self.ctx.scope.where(other.name, "y")
            for at, k in now:
                link = f'y."{r.column}" = %s' if r.many or r.inverse else f'y.id = (SELECT "{r.column}" FROM "{at.table}" WHERE id = %s)'
                found += [(other, x[0]) for x in self.conn.execute(f'SELECT y.id FROM "{other.table}" y WHERE {link} AND {scoped} ORDER BY y.id', (k, *args))]
            now = found
        return [k for _, k in now]

    def values(self, o: ObjectSpec, pk, f: Field, blank: list) -> list:
        """这个对象上（或沿关系到达的各个对象上）的取值名称；没有到达时为 blank。"""
        out: list = []
        for k in self.reach(o, pk, f.path):
            if f.fact:
                out.append(self.fact(f.fact, k))
            elif f.member and f.member.list:
                l = f.member.list
                out += [x[0] for x in self.conn.execute(f'SELECT "{l["column"]}" FROM "{l["table"]}" WHERE "{l["fk"]}" = %s AND "{l["column"]}" <> \'\'', (k,))]
            else:
                row = self.ctx.at.row(f.o.name, k)
                out.append(str(k) if f.name == ID and not f.member else self.ctx.at.name(f.o.name, row) if not f.member else f.member.name_of(row[f.member.column]))
        return out or blank

    def fact(self, f, pk) -> str | None:
        v = rules.fact(self.p, f.id, (f.ref.partition(".")[0], pk), self.conn, scope=self.ctx.scope).value
        return None if v is None else f.values.get(v, v)

    def filter_objects(self, args, run):
        o = self.object(args["对象"])
        tests = [self.condition(o, c, f"条件.{k}") for k, c in enumerate(args.get("条件") or [], 1)]
        group = self.field(o, args["分组"], "分组") if args.get("分组") else None
        asked = [self.field(o, c["字段"], "") for c in args.get("条件") or []] + ([group] if group else [])
        run.touch([self.obj_node(o.name), *(self.obj_node(f.o.name) for f in asked), *self.ref_nodes([f"{f.o.name}.{f.name}" for f in asked])])
        scoped, params = self.ctx.scope.where(o.name, "x")
        where = [scoped]
        for t in tests:
            if isinstance(t, tuple):
                where.append(t[0])
                params = [*params, *t[1]]
        pks = [r[0] for r in self.conn.execute(f'SELECT x.id FROM "{o.table}" x WHERE {" AND ".join(where)} ORDER BY x.id', params)]
        slow = [t for t in tests if not isinstance(t, tuple)]
        if slow:
            pks = [pk for k, pk in enumerate(pks, 1) if self.progress(run, k, len(pks)) and all(t(pk) for t in slow)]
        if not pks:
            raise views.absent(args)
        if group:
            counts = Counter(v for k, pk in enumerate(pks, 1) if self.progress(run, k, len(pks)) for v in dict.fromkeys(self.values(o, pk, group, [None])))
            return {"分组": [{"取值": EMPTY if v is None else str(v), "数量": n} for v, n in counts.most_common()]}, {"共": len(pks)}
        some = pks[:views.LIST_LIMIT]
        left: set[str] = set()
        rows = views.fitting([views.shown(self.show(o, pk, len(some) > 1, left)) for pk in some])
        run.touch([f.id for f in self.facts_of(o.name)])
        out = {"共": len(pks), "已列出": len(rows), **(views.partial(args, ["条件"]) if len(rows) < len(pks) else {})}
        notes = [out.pop("说明", None), f"内容较长、没有列出的属性：{'、'.join(sorted(left))}；按 id 只查一个对象时列出" if left else None]
        return {"列表": rows}, {**{k: v for k, v in out.items() if k not in ("状态", "数据")}, **({"说明": "；".join(x for x in notes if x)} if any(notes) else {})}

    @staticmethod
    def progress(run, done: int, total: int) -> bool:
        if done % 20 == 0:
            run.emit("progress", {"tool": "filter_objects", "done": done, "total": total})
        return True

    def show(self, o: ObjectSpec, pk, many: bool, left: set[str]) -> dict:
        row = self.ctx.at.row(o.name, pk)
        members = {n: x for n, x in self.ctx.at.values(o.name, row).items() if x != EMPTY}
        members |= {n: x for n, m in o.members.items() if m.list and (x := self.values(o, pk, Field([], o, n, member=m), []))}
        long = {n for n, x in members.items() if many and len(str(x)) > LONG}
        left |= long
        linked = {r.name: ref for r in o.relations.values() if not r.many and not r.inverse and self.ctx.reads(r.object)
                  and (ref := self.ctx.at.ref_or_none(r.object, row.get(r.column)))}
        facts = {f.ref.partition(".")[2]: self.fact(f, pk) or "信息不足" for f in self.facts_of(o.name)}
        return {"对象": self.ctx.at.ref(o.name, pk, row), "属性": {n: x for n, x in members.items() if n not in long},
                **({"相连的对象": linked} if linked else {}), **({"业务事实": facts} if facts else {})}

    # ---------- 假设判断 ----------

    def evaluate_assumption(self, args, run):
        orders = {i: (name, check) for name, (i, check) in self.p.orders().items()}
        named = {n["name"]: i for i, n in self.s.nodes.items() if i in orders or i in self.p.activities() or n["kind"] == "业务事实"}
        i = named.get(args["编号"], args["编号"])
        if args["编号"] in self.p.facts():
            i = self.p.fact(args["编号"]).id
        i = str(i)
        given = self.supposed(args["假设"], "假设")
        records = [(r["名称"], self.supposed(r["取值"], f"记录.{k}")) for k, r in enumerate(args.get("记录") or [], 1)]
        if i in orders:
            return self.assume_order(i, orders[i], records, run)
        for _, r in records:  # 相连的对象有几个的：按对象归到各个集合
            for obj in {ref.partition(".")[0] for ref in r}:
                for o in self.p.objects().values():
                    for rel in o.relations.values():
                        if rel.many and rel.object == obj:
                            given.setdefault(f"{o.name}.{rel.name}", []).append(r)
        if i in self.p.activities():
            return self.assume_activity(i, given, {x["名称"]: _typed(x["值"]) for x in args.get("输入") or []}, run)
        f = next((f for f in self.p.facts().values() if f.id == i), None)
        if f is None:
            self.node(i)
            raise views.invalid([schema.error("编号", "不是业务活动、业务事实或排序规则", [*named])])
        return self.assume_fact(f, given, run)

    def supposed(self, items: list[dict], at: str) -> dict:
        """字段与取值核对后组成情景：取值名称须是模型中的，数字、“未填写”换成对应的值。"""
        out, bad = {}, []
        for k, x in enumerate(items, 1):
            ref, value = x["字段"], x["值"]
            head, _, tail = ref.partition(".")
            if not self.p.has_object(head) or not tail:
                bad.append(schema.error(f"{at}.{k}.字段", "写成“对象.属性”或“对象.业务事实”", self.p.objects()))
                continue
            o = self.object(head)
            facts = {f.ref: f for f in self.facts_of(head)}
            if ref not in facts and tail not in o.members:
                have = [*(f"{head}.{m}" for m in o.members), *facts]
                bad.append(schema.error(f"{at}.{k}.字段", f"“{head}”没有属性或业务事实“{tail}”", have))
                continue
            choices = (facts[ref].values if ref in facts else o.members[tail].values).values()
            if choices and value not in (*choices, EMPTY):
                bad.append(schema.error(f"{at}.{k}.值", f"没有取值“{value}”", choices))
            out[ref] = value if choices and value != EMPTY else _typed(value)
        if bad:
            raise views.invalid(bad)
        return out

    def text_rules(self, element_id: str) -> list[dict]:
        """只有文字、没有表达式的规则：系统不求值，交给大模型按文字理解。"""
        return [{"编号": i, "名称": n["name"], "条件": f.get("condition"), "结果": f.get("result")} for i, n in self.s.nodes.items()
                if (f := n["fields"]) and n["kind"] == "规则" and f.get("check") is None and f.get("result") != "allow" and not f.get("enforced_by")
                and element_id in ([f.get("applies_to")] if isinstance(f.get("applies_to"), str) else f.get("applies_to") or [])]

    def assume_activity(self, i: str, given: dict, inputs: dict, run):
        a = self.p.activity(i)
        texts, checks = self.text_rules(i), [c for c in self.p.constraints() if c.get("applies_to") == i]
        run.touch([i, a.object and self.obj_node(a.object), *self.expr_nodes(a.pre), *(c["id"] for c in checks), *(r["编号"] for r in texts),
                   *(x for c in checks for x in self.expr_nodes(c.get("check")))])
        out = judge.judge(self.p, i, lambda: judge.supposed(self.p, given, inputs))
        return self.assumed(i, JUDGE, a.object, out.pop(JUDGE)) | out | {
            "只有文字的前置条件": a.pre_text if a.pre is None else None, "只有文字的规则": texts, "已上线": RELEASED[i in self.s.released]}

    def assumed(self, i: str, category: str, obj: str | None, result) -> dict:
        return {"编号": i, "名称": self.s.nodes[i]["name"] if i in self.s.nodes else i, "结果类别": category, "对象类型": obj, "结果": result}

    def assume_fact(self, f, given: dict, run):
        obj = f.ref.partition(".")[0]
        run.touch([f.id, self.obj_node(obj), *self.expr_nodes(f.expr)])
        head = self.assumed(f.id, FACT, obj, None)
        if f.expr is None:
            return head, {"说明": "这个业务事实只有文字口径，系统不能计算；用 read_definition 读取口径"}
        sit = judge.supposed(self.p, given)
        sit.facts.pop(f.ref, None)
        value = X.value_of3(f.expr, sit)
        return head | {"结果": value, "需要补充": sorted(sit.missing) if value is None else []}

    def assume_order(self, i: str, order: tuple, records: list, run):
        name, check = order
        run.touch([i, self.obj_node(check["among"]), *self.expr_nodes(check)])
        if len(records) < 2:
            raise views.invalid([schema.error("记录", "排序时每个参与排序的对象写一条，至少两条")])
        head = self.assumed(i, ORDER, check["among"], None)
        need = sorted({ref for ref, _ in X.refs(check)})
        if missing := [f"{n}：{ref}" for n, r in records for ref in need if ref not in r]:
            return head | {"需要补充": missing}
        try:
            return head | {"结果": judge.rank(check, [{"id": n, **r} for n, r in records])}
        except judge.CannotRank as ex:
            return head | {"结果": "未定义"}, {"说明": str(ex)}

    # ---------- 界面 ----------

    def offer_choices(self, args, run):
        return {"已显示": run.offer(args["对象"], args["选项"], args["说明"])}

    def show_component(self, args, run):
        c = self.q.components()[args.pop("组件")]
        only = schema.errors(views.params(c.takes, c.required), args)
        if only:
            raise views.invalid(only)
        data, summary = c.fn(self.ctx, args)
        run.touch([self.obj_node(o) for o in c.objects])
        run.show({"type": "component", "component": c.key, "name": c.name, "args": args, "data": data})
        return {"已显示": "是", "摘要": summary}


def _number(value):
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        return None
    return int(n) if n == n.to_integral_value() else float(n)


def _typed(value: str):
    if value == EMPTY:
        return None
    n = _number(value)
    return value if n is None else n


# ---------- 参数结构与说明（agent-tools.md 第 3、6 节） ----------

REF = views.text("“对象.属性”或“对象.业务事实”，用模型中的名称")
VALUE = views.text("取值名称；日期写 YYYY-MM-DD；没有填写的写“未填写”")


def _rows(properties: dict, required: tuple, description: str) -> dict:
    return {"type": "array", "items": views.params(properties, required), "description": description}


def build(q: Queries, semantic: Semantic, db_url: str) -> list[ToolSpec]:
    """各工具。查询、组件的名称和参数在这里由登记填入。"""
    def tool(name: str, description: str, properties: dict, required: tuple = (), **more) -> ToolSpec:
        params = views.params(properties, required)

        def call(args, run):
            args = schema.drop_empty(args)
            if bad := schema.errors(params, args):
                return views.invalid(bad).result
            with psycopg.connect(db_url, options=f"-c statement_timeout={STATEMENT_TIMEOUT}") as c:
                c.read_only = True
                try:
                    out = getattr(Tools(q, semantic, auth.Subject(run.actor[0], "", run.roles), c), name)(args, run)
                except views.Stop as s:
                    return s.result
                except NotVisible:
                    return views.absent(args).result
                except auth.Forbidden:
                    return views.denied().result
            data: dict
            data, extra = out if isinstance(out, tuple) else (out, {})
            return data if "状态" in data and name == "run_query" else {"状态": views.OK, "数据": data, **extra}
        return ToolSpec(name, description, params, call, **more)

    queries, components = q.catalogue(), q.components()
    takes: dict[str, Any] = {}
    for c in components.values():  # 几个组件合用一个工具：每个参数写明用于哪个组件
        for name, s in c.takes.items():
            said = f"“{c.name}”{'必填' if name in c.required else '可选'}：{s['description']}"
            takes[name] = {**s, "description": f"{takes[name]['description']}；{said}" if name in takes else said}
    out = [
        tool("search_definition", "按关键词查找业务语义模型中的名词、规则、活动等定义。不知道元素编号时用。查具体的业务数据时改用 run_query。"
             "返回元素编号、名称、类别和一句含义；没有列全时写明共有几个。相近的结果是按意思找的，要核对含义。",
             {"关键词": views.text("业务用语，例如规则或名词的名称；用提问人的说法，不确定叫什么时写一句话"),
              "类型": {"type": "array", "items": {"type": "string"}, "description": "可选。只查这些元素类型，例如 业务对象、规则、业务活动"}}, ("关键词",)),
        tool("read_definition", "读取一个元素的完整定义。已知元素编号、需要含义或规则内容时用。不知道编号时先用 search_definition。"
             "返回含义、内容、来源；业务活动另含是否已上线、哪些系统角色能执行、在哪个页面操作。", {"编号": views.text("可选。元素编号；属性写“对象编号/属性名”。不填时返回业务能力和价值流的目录")}),
        tool("explore_relations", "列出与一个元素相连的元素。问某条规则或属性影响哪些内容、某个活动依据什么时用。只说明定义之间的关系，"
             "不含业务数据。相连的元素超过 20 个时只返回各类的数量，再按关系和类别列出。返回相连元素的编号、名称和关系，以及总数。",
             {"编号": views.text("元素编号"), "方向": views.text("引用了：它引用的元素；被引用：引用它的元素", ("引用了", "被引用", "全部")),
              "关系": views.text("可选。只列这种关系，取自返回的“按类”"), "类别": views.text("可选。只列这类元素，取自返回的“按类”"),
              "从第几条": {"type": "integer", "minimum": 1, "description": "可选。一类超过 20 条时，从这一条开始列"}}, ("编号", "方向")),
        tool("filter_objects", "按条件列出一类对象，或分组计数。没有合适的预定义查询时用。有对应的预定义查询时改用 run_query。"
             "返回对象的名称、属性、相连的对象和业务事实，或各组的数量。",
             {"对象": views.text("业务对象名称，见系统提示"),
              "条件": _rows({"字段": views.text("属性名或业务事实名；相连对象的写“对象.属性”；也可以写 id 或 名称"),
                           "比较": views.text("比较方式", (EQ, HAS, FROM, UNTIL, EMPTY)),
                           "值": views.text("取值名称；日期写 YYYY-MM-DD。比较为“未填写”时不填")}, ("字段", "比较"), "可选。多个条件须同时满足"),
              "分组": views.text("可选。属性名、业务事实名或“对象.属性”；填写后只返回各组数量")}, ("对象",)),
        tool("evaluate_assumption", "按假设的情况判断能否执行某个活动、计算业务事实或排序。只在问题给出假设条件时用，例如“如果……能不能……”。"
             "问真实的业务对象时改用 run_query。返回结果、不满足的条件和需要补充的信息。",
             {"编号": views.text("业务活动、业务事实或排序规则的元素编号或名称"),
              "假设": _rows({"字段": REF, "值": VALUE}, ("字段", "值"), "问题中给出的条件；只写问题明确说到的，不推测。排序时填 []"),
              "输入": _rows({"名称": views.text("活动所需信息的名称"), "值": views.text("取值")}, ("名称", "值"), "可选。判断活动时，活动的所需信息"),
              "记录": _rows({"名称": views.text("这条记录的称呼，例如“甲”"), "取值": _rows({"字段": REF, "值": VALUE}, ("字段", "值"), "这条记录的条件")},
                          ("名称", "取值"), "可选。排序时每个参与排序的对象一条；相连的对象有几个时每个一条")}, ("编号", "假设"), card=True),
        tool("offer_choices", "显示几个对象供用户点选。问题所指的对象有多个候选时用；只有一个候选时直接使用，不询问。显示后结束本次回答，等待选择。",
             {"对象": views.text("业务对象名称"), "选项": {"type": "array", "items": {"type": "string"}, "description": "对象 id，须来自本次提问的返回", "minItems": 2},
              "说明": views.text("一句话，说明需要选择什么")}, ("对象", "选项", "说明")),
    ]
    if queries:
        out.insert(3, tool("run_query", "查询业务数据。问某个具体对象或列表的情况时先用它，可用的查询和参数见系统提示。没有合适的查询时用 filter_objects；"
                           "问规则或名词的含义时用 search_definition。返回业务名称和取值。",
                           {"查询": views.text("查询名称", queries),
                            "参数": {"type": "object", "description": "该查询的参数，见系统提示中的查询目录；没有参数时填 {}"}}, ("查询", "参数")))
    if components:
        out.append(tool("show_component", "在回答中显示业务组件。需要展示一个对象的完整情况或一组对象时用；只需说明一两个取值时直接写文字。"
                        "返回是否已显示和内容摘要。", {"组件": views.text("组件名称", components), **takes}, ("组件",)))
    return out


def catalogue(q: Queries) -> str:
    """查询目录：名称、用来做什么和参数（agent-tools.md 第 2 节）。"""
    lines = []
    for v in q.catalogue().values():
        lines.append(f"- {v.name}：{v.tool['purpose']}")
        for name, s in v.schema["properties"].items():
            choices = s.get("enum") or s.get("items", {}).get("enum")
            kind = {"array": "列表", "boolean": "true 或 false"}.get(s["type"], "")
            said = "必填。" + s["description"] if name in v.schema["required"] else s["description"]
            lines.append(f"  - {name}{f'（{kind}）' if kind else ''}：{said}" + (f"。可选值：{'、'.join(choices)}" if choices else ""))
    return "\n".join(lines)


def system_prompt(q: Queries, semantic: Semantic) -> str:
    """系统提示：回答规则、模型版本、能力边界、查询目录、对象名称；其余定义由大模型自取。全系统相同，才能共用缓存（ask-ai-run.md 第 2 节）。"""
    caps = [f"- {n['name']}：{n['fields']['boundary']}" for n in semantic.nodes.values()
            if n["kind"] == "业务能力" and n["fields"].get("boundary")]
    return "\n\n".join([RULES, f"业务语义模型版本：{q.p.version}。", "能力边界（超出的明确说明未覆盖）：\n" + "\n".join(caps),
                        "run_query 可用的查询：\n" + catalogue(q), "filter_objects 可用的对象：" + "、".join(q.p.objects())])


def describe_type(p: Projection, t: str) -> str | None:
    """对象类型的属性、关系和业务事实；某类对象在会话中首次作为焦点时附在问题后面。"""
    o = p.object(t) if p.has_object(t) else next((x for x in p.objects().values() if x.id == t), None)
    if o is None:
        return None
    members = "、".join(f"{m}（{'、'.join(s.values.values())}）" if s.values else m for m, s in o.members.items())
    facts = "、".join(f.ref.partition(".")[2] for f in p.facts().values() if f.ref.partition(".")[0] == o.name)
    return f"焦点对象类型“{o.name}”：属性 {members}；相连的对象 {'、'.join(o.relations)}" + (f"；业务事实 {facts}" if facts else "")
