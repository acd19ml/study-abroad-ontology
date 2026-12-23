"""问 AI 的只读工具（ask_ai.md 第 2 节“只读工具”；Q-245 第 6 项：沿用原型的工具形态）。

- 查模型：search、browse、get、explore，背后是语义服务。
- 判定与计算：check_action、compute_fact、rank；对真实实例由规则引擎读库求值，对假设情境只用模型中的表达式。
- 读业务数据：list_instances、get_instance、count；对象、成员、关系路径都按投影核对，模型不能给 SQL 或关联条件。
数据范围与页面相同：只读到归提问人负责的和共用的（Q-278）；范围由登录身份定，不是工具参数。
工具描述不含业务内容：业务说法由模型通过 search、get 读到。
"""
from __future__ import annotations

from typing import Any

import psycopg

from model import expr as X

from server.ask_ai.runtime import RULES, ToolSpec
from server.projection import Projection, ProjectionError
from server.scope import Scope
from server.semantic import Semantic

LIMIT = 50  # 列出实例时一次最多返回的条数
STATEMENT_TIMEOUT = "20s"  # 与每次工具调用的时限一致（runtime.Ask.tool_timeout）：超时的查询在库里也停下


class Bad(Exception):
    """模型给的输入在投影中找不到：作为工具返回的“错误”交回模型。"""


class Tools:
    def __init__(self, p: Projection, semantic: Semantic, db_url: str, scope: Scope):
        self.p, self.s, self.db_url, self.scope = p, semantic, db_url, scope
        self.by_id = {o.id: o for o in p.objects().values() if o.id}

    def conn(self):
        c = psycopg.connect(self.db_url, options=f"-c statement_timeout={STATEMENT_TIMEOUT}")
        c.read_only = True
        return c

    # ---------- 推理图：本步涉及的元素 ----------

    def obj_node(self, o) -> str | None:
        if o is None:
            return None
        if o.id:
            return o.id
        return next((i for i, n in self.s.nodes.items() if n["kind"] == "业务对象" and n["name"] == o.name), None)

    def ref_nodes(self, refs) -> list[str]:
        """受限表达式中的“对象.成员”引用 -> 元素编号：业务事实取事实编号，成员取成员节点，关联取对方对象。"""
        out = []
        for ref in refs:
            if not isinstance(ref, str) or "." not in ref:
                continue
            if ref in self.p.facts():
                out.append(self.p.fact(ref).id)
                continue
            head, _, tail = ref.partition(".")
            if not self.p.has_object(head):
                continue
            o = self.p.object(head)
            oid = self.obj_node(o)
            if tail in o.relations:
                out.append(self.obj_node(self.p.object(o.relations[tail].object)))
            elif oid:
                out.append(next((m for m in self.s.members.get(oid, []) if self.s.nodes[m]["name"] == tail), None))
        return [x for x in out if x]

    def expr_nodes(self, expr) -> list[str]:
        return self.ref_nodes([r for r, _ in X.refs(expr)]) if expr is not None else []

    # ---------- 核对输入 ----------

    def obj(self, name):
        if self.p.has_object(name):
            return self.p.object(name)
        if name in self.by_id:
            return self.by_id[name]
        raise Bad(f"模型中没有对象“{name}”；先用 search 找到对象名称")

    def member(self, o, name):
        if name not in o.members:
            raise Bad(f"对象“{o.name}”没有成员“{name}”；可用的成员：{'、'.join(o.members)}")
        return o.members[name]

    def stored(self, m, value):
        """取值名称 -> 库中的取值编号；枚举成员的取值必须是模型中的取值。"""
        if value is None or not m.values:
            return value
        if value in m.values.values():
            return m.key_of(value)
        if value in m.values:
            return value
        raise Bad(f"成员“{m.name}”没有取值“{value}”；可用的取值：{'、'.join(m.values.values())}")

    # ---------- 在页面中打开 ----------

    def home(self, kind: str, pk: str, pages: set[str]) -> dict | None:
        """从一个实例沿到一关联走，找到最近的、属于 pages（对象名称或编号）的实例；找不到返回 None。"""
        try:
            level, seen = [(self.obj(kind), pk)], set()
            with self.conn() as c:
                while level:
                    for o, k in level:
                        if (o.name in pages or o.id in pages) and self.row(c, o, k):
                            return {"类型": o.id or o.name, "id": str(k)}
                    seen |= {o.name for o, _ in level}
                    level = [(self.p.object(r.object), v) for o, k in level for row in [self.row(c, o, k)] for r in o.relations.values()
                             if not r.many and not r.inverse and r.object not in seen and (v := row.get(r.column)) is not None]
        except (Bad, psycopg.errors.InvalidTextRepresentation):
            return None
        return None

    # ---------- 读业务数据 ----------

    def related_pk(self, c, o, rel, row):
        r = o.relations[rel]
        if r.many:
            return None
        if r.inverse:
            x = c.execute(f'SELECT id FROM "{self.p.object(r.object).table}" WHERE "{r.column}" = %s LIMIT 1', (row["id"],)).fetchone()
            return x and x[0]
        return row.get(r.column)

    def part(self, c, o, row, ref, depth) -> str | None:
        head, _, rest = ref.partition(".")
        if head in o.members and o.members[head].column:
            v = row.get(o.members[head].column)
            return None if v is None else str(o.members[head].name_of(v))
        if head in o.relations and depth < 3:
            pk = self.related_pk(c, o, head, row)
            if pk is None:
                return None
            other = self.p.object(o.relations[head].object)
            orow = self.row(c, other, pk)
            return self.part(c, other, orow, rest, depth + 1) if rest else self.name(c, other, orow, depth + 1)
        return None

    def name(self, c, o, row, depth=0) -> str | None:
        """按模型中的标识给实例起名称：成员取值、到一关联的对方名称、“关联.成员”路径，依次用“ · ”连接。"""
        parts = [self.part(c, o, row, ref, depth) for ref in o.label]
        text = " · ".join(x for x in parts if x)
        return text or None

    def brief(self, o, row: dict, c=None) -> dict:
        """列表中的一条：id、名称（按标识）、标识成员和枚举成员的取值名称。"""
        out = {"类型": o.name, "id": str(row["id"])}
        if c is not None and o.label:
            n = self.name(c, o, row)
            if n:
                out["名称"] = n
        for name, m in o.members.items():
            if m.column and (name in o.identity or m.values):
                out[name] = m.name_of(row.get(m.column))
        return out

    def where(self, o, cond) -> tuple[list, list]:
        scoped, params = self.scope.where(o.name, "x")
        where = [scoped]
        for name, value in (cond or {}).items():
            m = self.member(o, name)
            if not m.column:
                raise Bad(f"成员“{name}”是列表，不能作为条件")
            v = self.stored(m, value)
            if v is None:
                where.append(f'"{m.column}" IS NULL')
            else:
                where.append(f'"{m.column}" = %s')
                params.append(v)
        return where, params

    def count(self, args, run):
        """汇总只用已有口径：按成员取值或业务事实分组计数；按事实分组时逐个实例计算，并报告进度。"""
        o, by = self.obj(args.get("对象")), args.get("按")
        run.touch([self.obj_node(o), *self.ref_nodes([f"{o.name}.{by}", *[f"{o.name}.{m}" for m in args.get("条件") or {}]])])
        where, params = self.where(o, args.get("条件"))
        cond = " WHERE " + " AND ".join(where)
        groups: dict = {}
        with self.conn() as c:
            if by in o.members and o.members[by].column:
                m = o.members[by]
                for v, n in c.execute(f'SELECT "{m.column}", count(*) FROM "{o.table}" x{cond} GROUP BY 1 ORDER BY 2 DESC, 1', params):  # pyright: ignore[reportArgumentType, reportCallIssue]
                    groups[m.name_of(v) if v is not None else "未录入"] = n
            elif f"{o.name}.{by}" in self.p.facts():
                f = self.p.fact(f"{o.name}.{by}")
                pks = [r[0] for r in c.execute(f'SELECT id FROM "{o.table}" x{cond} ORDER BY id', params)]  # pyright: ignore[reportArgumentType, reportCallIssue]
                for k, pk in enumerate(pks, 1):
                    v = self.fact_value(f, o, pk, c)
                    groups[v] = groups.get(v, 0) + 1
                    if k % 20 == 0 or k == len(pks):
                        run.emit("progress", {"tool": "count", "done": k, "total": len(pks)})
            else:
                raise Bad(f"对象“{o.name}”没有可分组的成员或业务事实“{by}”")
        return {"对象": o.name, "按": by, "范围": args.get("条件") or {}, "分组": groups, "共": sum(groups.values())}

    def list_instances(self, args, run):
        o = self.obj(args.get("对象"))
        where, params = self.where(o, args.get("条件"))
        run.touch([self.obj_node(o), *self.ref_nodes([f"{o.name}.{m}" for m in args.get("条件") or {}])])
        with self.conn() as c:
            rel = args.get("关联")
            if rel:
                from server import rules
                start = self.obj(rel.get("对象"))
                pks = rules.reach(self.p, (start.name, self.row(c, start, rel.get("id"))["id"]), o.name, c, self.scope)
                if not pks:
                    return {"实例": [], "共": 0}
                where.append("id = ANY(%s)")
                params.append(pks)
            cond = " WHERE " + " AND ".join(where)
            words = str(args.get("名称包含") or "").lower().split()
            if words and not o.label:
                raise Bad(f"对象“{o.name}”没有名称，不能按名称找；用“条件”或“关联”")
            # 名称由标识和关联拼成，不是一列：按名称找时逐个生成再比较
            cur = c.execute(f'SELECT * FROM "{o.table}" x{cond} ORDER BY id{"" if words else f" LIMIT {LIMIT}"}', params)  # pyright: ignore[reportArgumentType, reportCallIssue]
            cols = [d.name for d in cur.description or ()]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            if words:
                rows = [r for r in rows if all(w in (self.name(c, o, r) or "").lower() for w in words)]
                total = len(rows)
            else:
                total = c.execute(f'SELECT count(*) FROM "{o.table}" x{cond}', params).fetchone()[0]  # pyright: ignore[reportArgumentType, reportCallIssue, reportOptionalSubscript]
            rows = rows[:LIMIT]
            out = {"实例": [self.brief(o, r, c) for r in rows], "共": total}
            facts = self.facts_of(o)
            if facts:  # 有的现状是算出来的，不在存储的状态里：与单个实例一样带上
                run.touch([f.id for f in facts])
                for x, r in zip(out["实例"], rows):
                    x["事实"] = {f.ref.partition(".")[2]: self.fact_value(f, o, r["id"], c) for f in facts}
        if total > len(rows):
            out["说明"] = f"共 {total} 条，只列出前 {LIMIT} 条；要看其余的，加条件缩小范围"
        return out

    def row(self, c, o, pk) -> dict:
        cond, params = self.scope.where(o.name, "x")
        cur = c.execute(f'SELECT * FROM "{o.table}" x WHERE id = %s AND {cond}', (pk, *params))  # pyright: ignore[reportArgumentType, reportCallIssue]
        r = cur.fetchone()
        if r is None:
            raise Bad(f"没有 id 为 {pk} 的{o.name}")
        return dict(zip([d.name for d in cur.description or ()], r))

    def facts_of(self, o) -> list:
        return [f for f in self.p.facts().values() if f.ref.partition(".")[0] == o.name]

    def fact_value(self, f, o, pk, c):
        from server import rules
        try:
            v = rules.fact(self.p, f.id, (o.name, pk), c, self.scope).value
        except Exception as ex:  # noqa: BLE001 —— 一个事实算不出不影响其他内容
            return f"无法计算：{ex}"
        return f.values.get(v, v) if v is not None else "信息不足"

    def ref(self, c, o, pk) -> dict:
        out = {"类型": o.name, "id": str(pk)}
        if o.label:
            n = self.name(c, o, self.row(c, o, pk))
            if n:
                out["名称"] = n
        return out

    def get_instance(self, args, run):
        o, pk = self.obj(args.get("对象")), args.get("id")
        run.touch([self.obj_node(o), *[f.id for f in self.facts_of(o)]])
        with self.conn() as c:
            row = self.row(c, o, pk)
            members = {}
            for name, m in o.members.items():
                if m.list:
                    l = m.list
                    members[name] = [m.name_of(x[0]) for x in c.execute(
                        f'SELECT "{l["column"]}" FROM "{l["table"]}" WHERE "{l["fk"]}" = %s ORDER BY 1', (pk,))]  # pyright: ignore[reportArgumentType, reportCallIssue]
                elif m.column:
                    members[name] = m.name_of(row.get(m.column))
            related = {}
            for name, r in o.relations.items():
                other = self.p.object(r.object)
                if r.many or r.inverse:
                    cond, params = self.scope.where(other.name, "x")
                    found = [str(x[0]) for x in c.execute(
                        f'SELECT id FROM "{other.table}" x WHERE "{r.column}" = %s AND {cond} ORDER BY id LIMIT {LIMIT}', (pk, *params))]  # pyright: ignore[reportArgumentType, reportCallIssue]
                    refs = [self.ref(c, other, x) for x in found]
                    related[name] = refs if r.many else (refs[0] if refs else None)
                else:
                    v = row.get(r.column)
                    related[name] = None if v is None else self.ref(c, other, v)
            facts = {f.ref.partition(".")[2]: self.fact_value(f, o, pk, c) for f in self.facts_of(o)}
            me = self.ref(c, o, pk)
        return {"对象": me, "成员": members, "关联": related, "事实": facts}

    # ---------- 查模型 ----------

    def label(self, i) -> dict:
        n = self.s.nodes.get(i, {})
        return {"id": i, "名称": self.s.full_name(i) if n else i, "类型": n.get("kind")}

    def search(self, args, run):
        r = self.s.locate(args.get("关键词") or "", args.get("类型"))
        run.touch([c["id"] for c in r.get("candidates", [])])
        return r

    def get(self, args, run):
        r = self.s.describe([args.get("id")])
        if r["missing"]:
            raise Bad(f"模型中没有“{args.get('id')}”；先用 search 找到编号")
        item = r["items"][args["id"]]
        run.touch([args["id"]])
        if item["kind"] == "业务活动":
            item["已上线"] = args["id"] in self.s.released
        return item

    def browse(self, args, run):
        i = args.get("id")
        if not i:
            def top(kind):
                return [{"id": k, "名称": n["name"], **({"边界": n["fields"]["boundary"]} if n["fields"].get("boundary") else {})}
                        for k, n in self.s.nodes.items() if n["kind"] == kind]
            return {"价值流": top("价值流"), "业务能力": top("业务能力")}
        if i not in self.s.nodes:
            raise Bad(f"模型中没有“{i}”")
        kids = [e[4] for e in self.s.out.get(i, []) if e[1] == "包含"] + [e[0] for e in self.s.inc.get(i, []) if e[2] in ("capability", "of", "acts_on", "main_object")]
        out = {**self.label(i), "包含": [self.label(k) for k in dict.fromkeys(kids)]}
        run.touch([i, *kids])
        if i in self.s.members:
            out["成员"] = [self.label(m) for m in self.s.members[i]]
        return out

    def explore(self, args, run):
        i, way = args.get("id"), args.get("方向") or "both"
        if i not in self.s.nodes:
            raise Bad(f"模型中没有“{i}”")
        kinds, depth = set(args.get("类别") or []), min(int(args.get("深度") or 1), 2)
        seen, frontier, rel = {i}, [i], []
        for _ in range(depth):
            nxt = []
            for x in frontier:
                edges = ([(e, e[4]) for e in self.s.out.get(x, [])] if way in ("out", "both") else []) + \
                        ([(e, e[0]) for e in self.s.inc.get(x, [])] if way in ("in", "both") else [])
                for e, other in edges:
                    if kinds and e[1] not in kinds or other in seen:
                        continue
                    seen.add(other)
                    nxt.append(other)
                    lab = self.label(other)
                    rel.append({"类别": e[1], "含义": e[2] if other == e[4] else e[3], "id": other, "名称": lab["名称"], "类型": lab["类型"]})
            frontier = nxt
        run.touch([i, *[x["id"] for x in rel]])
        return {**self.label(i), "关系": rel}

    # ---------- 判定与计算 ----------

    def target(self, args, default_obj) -> tuple[Any, Any]:
        """真实实例 (对象, id)，或假设情境（返回 None）。两者都没给时报错。"""
        t = args.get("对象")
        if t and t.get("id") is not None:
            o = self.obj(t.get("类型") or default_obj)
            return o, str(t["id"])
        if args.get("情境") is None:
            raise Bad("给出对象实例 {类型, id}，或给出假设情境")
        return self.obj((t or {}).get("类型") or default_obj) if (t or {}).get("类型") or default_obj else None, None

    def supposed(self, situation: dict, params: dict) -> X.Situation3:
        given = {**(situation or {}), **{X_PARAM + k: v for k, v in (params or {}).items()}}
        facts = {ref: {"expr": f.expr} for ref, f in self.p.facts().items() if f.expr is not None}
        return X.Situation3(given, facts)

    def text_rules(self, element_id):
        """只有文字、没有受限表达式的规则：系统不求值，交给模型按文字理解。"""
        out = []
        for i, n in self.s.nodes.items():
            f = n["fields"]
            if n["kind"] == "规则" and element_id in ([a] if isinstance(a := f.get("applies_to"), str) else a or []) and f.get("check") is None and f.get("result") != "allow":
                out.append({"id": i, "名称": n["name"], "条件": f.get("condition"), "结果": f.get("result")})
        return out

    def check_action(self, args, run):
        from server import rules
        aid, params = args.get("活动"), args.get("参数") or {}
        a = self.p.activity(aid)
        o, pk = self.target(args, a.object)
        if pk is not None and a.object and o.name != a.object:
            raise Bad(f"活动 {aid} 作用于“{a.object}”，给的是“{o.name}”；先用 list_instances 找到{a.object}的实例")
        run.touch([aid, self.obj_node(o), *self.expr_nodes(a.pre),
                   *[c["id"] for c in self.p.constraints() if c.get("applies_to") == aid],
                   *[c for cst in self.p.constraints() if cst.get("applies_to") == aid for c in self.expr_nodes(cst["check"])],
                   *[r["id"] for r in self.text_rules(aid)]])
        conn = self.conn() if pk is not None else None
        try:
            if conn is not None:
                self.row(conn, o, pk)
            missing: set = set()
            # 前置条件
            if a.pre is None:
                pre: dict[str, Any] = {"结果": "没有受限表达式" if a.pre_text else "无"}
            elif pk is not None:
                v = rules.predict(self.p, aid, (o.name, pk), params, conn, self.scope)
                pre = {"结果": {"yes": "满足", "no": "不满足", "missing": "缺信息"}[v.result]}
                if v.failed is not None:
                    pre["不满足的条件"] = v.failed
                missing |= set(v.missing)
            else:
                sit = self.supposed(args.get("情境"), params)
                v = X.holds3(a.pre, sit)
                pre = {"结果": "缺信息" if v is None else ("满足" if v else "不满足")}
                if v is False:
                    pre["不满足的条件"] = _first_failed(a.pre, sit)
                missing |= sit.missing
            if a.pre_text:
                pre["条件"] = a.pre_text
            verdict = "拒绝" if pre["结果"] == "不满足" else "允许"
            # 作用于本活动的约束规则
            hits = []
            for c in self.p.constraints():
                if c.get("applies_to") != aid:
                    continue
                if pk is not None:
                    fired = rules.holds(self.p, c["check"], (o.name, pk), params, conn, scope=self.scope)
                else:
                    sit = self.supposed(args.get("情境"), params)
                    fired = X.holds3(c["check"], sit)
                    missing |= sit.missing
                label = str({"deny": "拒绝", "escalate": "转人工", "flag": "提示"}.get(c["result"], c["result"]))
                hits.append({"规则": c["id"], "结果": "缺信息" if fired is None else (f"命中：{label}" if fired else "未命中")})
                if fired and RANK.get(label, 0) > RANK[verdict]:
                    verdict = label
            me = self.ref(conn, o, pk) if pk is not None else None
        finally:
            if conn is not None:
                conn.close()
        if missing and verdict in ("允许", "提示"):
            verdict = "需要补充信息"
        obj = me if pk is not None else {"类型": o.name if o else None, "假设": True}
        out = {"指标": aid, "对象": obj, "判定": verdict, "前置条件": pre, "规则": hits,
               "只能由 AI 理解的规则": self.text_rules(aid), "执行角色": a.roles, "已上线": aid in self.s.released}
        if missing:
            out["需要补充"] = sorted(missing)
        return out

    def fact_spec(self, ref) -> Any:
        if ref in self.p.facts():
            return self.p.fact(ref)
        return self.p.fact_by_id(ref)

    def compute_fact(self, args, run):
        from server import rules
        f = self.fact_spec(args.get("事实"))
        o, pk = self.target(args, f.ref.partition(".")[0])
        o = o or self.obj(f.ref.partition(".")[0])
        if o.name != f.ref.partition(".")[0]:
            raise Bad(f"事实 {f.ref} 属于“{f.ref.partition('.')[0]}”，给的是“{o.name}”")
        run.touch([f.id, self.obj_node(o), *self.expr_nodes(f.expr)])
        out: dict[str, Any] = {"指标": f.id}
        if pk is not None:
            with self.conn() as c:
                me = self.ref(c, o, self.row(c, o, pk)["id"])
                if f.retained or f.expr is None:
                    v, basis = rules.fact(self.p, f.id, (o.name, pk), c, self.scope), {}
                else:
                    v, basis = rules.compute(self.p, f.id, (o.name, pk), c, scope=self.scope)
            out |= {"对象": me, "取值": None if v.value is None else f.values.get(v.value, v.value),
                    "依据": basis}
            missing = v.missing
        else:
            if f.expr is None:
                return out | {"对象": {"类型": o.name, "假设": True}, "取值": None, "说明": "这个事实没有受限表达式，系统不能按题设计算"}
            sit = self.supposed(args.get("情境"), {})
            sit.facts.pop(f.ref, None)
            out |= {"对象": {"类型": o.name, "假设": True}, "取值": X.value_of3(f.expr, sit)}
            missing = sorted(sit.missing)
        if missing and out["取值"] is None:  # 算出了取值时，口径中没走到的分支缺的信息不列，免得误导
            out["需要补充"] = list(missing)
        return out

    def rank(self, args, run):
        from server import rules
        rid = args.get("规则")
        node = self.s.nodes.get(rid)
        check = (node or {}).get("fields", {}).get("check")
        if node is None or not isinstance(check, dict) or "among" not in check:
            raise Bad(f"“{rid}”不是模型中的排序规则")
        o = self.obj(check["among"])
        run.touch([rid, self.obj_node(o), *self.expr_nodes(check)])
        if args.get("记录") is not None:
            records, obj = args["记录"], {"类型": o.name, "假设": True}
        else:
            refs = sorted({r for r, _ in X.refs(check)})
            with self.conn() as c:
                records = [{"id": str(i), **rules.read(self.p, refs, (o.name, self.row(c, o, i)["id"]), c, self.scope)} for i in args.get("实例") or []]
            obj = {"类型": o.name, "实例": [r["id"] for r in records]}
        try:
            result = X.order_of(check, records, X.Situation({}, {}))
        except Exception as ex:  # noqa: BLE001 —— 记录缺少排序需要的取值
            raise Bad(f"排序需要的取值不全：{ex}") from None
        return {"指标": rid, "对象": obj, "结果": result, "规则": node["name"], "数据": records}


X_PARAM = "参数."  # 受限表达式的保留前缀（与规则引擎一致）
RANK = {"允许": 0, "提示": 1, "转人工": 2, "拒绝": 3}


def _first_failed(c, sit):
    if isinstance(c, dict) and "all" in c:
        for x in c["all"]:
            if X.holds3(x, sit) is False:
                return _first_failed(x, sit)
    return c


def _guard(method, make):
    """make(提问人) -> 按他的数据范围取数的 Tools。"""
    def call(args, run):
        try:
            return method(make(run.actor), args, run)
        except (Bad, ProjectionError) as ex:
            return {"错误": str(ex)}
        except psycopg.DataError:  # 如抄错的 id：交回模型改正，不中断回答（Q-276）
            return {"错误": "id 或取值的格式不对，可能是抄错了；从前面工具的返回中原样取 id 再试"}
    return call


OBJ = {"type": "string", "description": "对象名称或对象编号"}
INSTANCE = {"type": "object", "description": "可选：真实实例 {\"类型\": 对象名称, \"id\": 实例 id}",
            "properties": {"类型": {"type": "string"}, "id": {"type": "string"}}}
SITUATION = {"type": "object", "description": "可选：假设情境，键为“对象名.成员名”（成员可以是业务事实），取值用模型中的名称；"
             "题设说未录入的传 null，不知道的不要传。关联对象的集合传记录列表，每条用“关联对象名.成员名”作键。"}


def build(p: Projection, semantic: Semantic, db_url: str, anchor: tuple[str, str] | None) -> list[ToolSpec]:
    """anchor：数据归属（Registry.anchor）。"""
    def make(actor):
        return Tools(p, semantic, db_url, Scope(p, anchor, actor[0]))

    return [
        ToolSpec("search", "在业务语义模型中按文字定位元素（名称、术语、别名、说明）。通常是第一步。",
                 {"关键词": {"type": "string", "description": "用业务说法"},
                  "类型": {"type": "array", "items": {"type": "string"}, "description": "可选，只找这些元素类型"}},
                 _guard(Tools.search, make), required=["关键词"]),
        ToolSpec("browse", "目录导航：不给 id 时列出价值流和业务能力（含边界）；给 id 时列出它包含的元素和成员。search 找不到时用。",
                 {"id": {"type": "string"}}, _guard(Tools.browse, make), required=[]),
        ToolSpec("get", "按编号读取一个元素的全部内容和来源编号；成员的编号形如 对象编号/成员名。关联元素只给编号，需要时再 get。",
                 {"id": {"type": "string"}}, _guard(Tools.get, make)),
        ToolSpec("explore", "关系探索：列出与某元素相连的元素。方向 in 为“谁引用了它”（找影响范围），out 为“它引用了谁”。"
                 "只说明类型之间的关系，不含业务数据。",
                 {"id": {"type": "string"}, "方向": {"type": "string", "enum": ["in", "out", "both"]},
                  "类别": {"type": "array", "items": {"type": "string"}, "description": "可选，只看这些关系类别"},
                  "深度": {"type": "integer", "description": "1 或 2，默认 1"}}, _guard(Tools.explore, make), required=["id"]),
        ToolSpec("list_instances", "读业务数据：列出某类对象的实例（id、标识、枚举成员的取值，以及按模型口径算出的业务事实）。说现状时状态和业务事实一起看。可按名称的一部分找，可按成员取值过滤，"
                 "或只列与某个实例经模型中的关系相连的实例。指代要落到具体实例时先用它找候选。“共”是符合条件的总数。",
                 {"对象": OBJ, "条件": {"type": "object", "description": "可选：{成员名: 取值名称}，取值用模型中的名称，须完全相同"},
                  "名称包含": {"type": "string", "description": "可选：实例名称中的几个词，用空格分开，都出现才算；只记得部分名称时用"},
                  "关联": {"type": "object", "description": "可选：{\"对象\": 对象名称, \"id\": 实例 id}",
                         "properties": {"对象": {"type": "string"}, "id": {"type": "string"}}}},
                 _guard(Tools.list_instances, make), instances=True, required=["对象"]),
        ToolSpec("get_instance", "读业务数据：读一个实例的全部成员、经关系相连的实例，以及按模型口径算出的业务事实。"
                 "回答“现在怎样、还差什么”时用；数据中的取值就是业务现状，不要自己推测。",
                 {"对象": OBJ, "id": {"type": "string"}}, _guard(Tools.get_instance, make), instances=True),
        ToolSpec("count", "汇总业务数据：按成员取值或业务事实分组计数，可先按成员取值过滤。只能用模型中已有的成员和事实，"
                 "不能自定口径。", {"对象": OBJ, "按": {"type": "string", "description": "成员名或业务事实名"},
                                 "条件": {"type": "object", "description": "可选：{成员名: 取值名称}"}},
                 _guard(Tools.count, make), required=["对象", "按"]),
        ToolSpec("check_action", "判定一个业务活动能不能做：系统按模型中的前置条件和规则求值，返回 允许 / 拒绝 / 转人工 / 提示 / "
                 "需要补充信息，以及不满足的条件和命中的规则。凡是“能不能做、该不该拦”的结论都必须来自它。"
                 "对真实实例给“对象”；对题设给“情境”。",
                 {"活动": {"type": "string", "description": "业务活动编号"}, "对象": INSTANCE, "情境": SITUATION,
                  "参数": {"type": "object", "description": "可选：活动的输入参数 {名称: 取值}"}},
                 _guard(Tools.check_action, make), card="判定", required=["活动"]),
        ToolSpec("compute_fact", "按模型口径计算一个业务事实的取值。对真实实例给“对象”，系统读库计算并列出依据；"
                 "对题设给“情境”。信息不足时返回需要补充的概念。",
                 {"事实": {"type": "string", "description": "业务事实编号，或“对象名.事实名”"}, "对象": INSTANCE, "情境": SITUATION},
                 _guard(Tools.compute_fact, make), card="事实", required=["事实"]),
        ToolSpec("rank", "按模型中的排序规则排序。对真实实例给“实例”（id 列表）；对题设给“记录”（每条带 id，"
                 "键为“对象名.成员名”）。不能唯一排序时结果为“未定义”。",
                 {"规则": {"type": "string", "description": "排序规则编号"},
                  "实例": {"type": "array", "items": {"type": "string"}}, "记录": {"type": "array", "items": {"type": "object"}}},
                 _guard(Tools.rank, make), card="排序", required=["规则"]),
    ]


def system_prompt(p: Projection, semantic: Semantic):
    """系统提示（偏离 ask_ai.md 第 2 节，用户认可于工单 09 第 3 段）：回答规则、模型版本、各业务能力的边界，
    以及焦点对象类型的成员与关系；其余业务定义由模型调用 search、get 自取，不预先按问题分类组装。"""
    caps = [f"- {n['name']}：{n['fields']['boundary']}" for n in semantic.nodes.values()
            if n["kind"] == "业务能力" and n["fields"].get("boundary")]

    def build(focus: list) -> str:
        parts = [RULES, f"业务语义模型版本：{p.version}。", "能力边界（超出的明确说明未覆盖）：\n" + "\n".join(caps)]
        by_id = {o.id: o for o in p.objects().values() if o.id}
        for t in dict.fromkeys(f.get("类型") for f in focus or []):
            o = p.object(t) if t and p.has_object(t) else by_id.get(t)
            if o is None:
                continue
            name = o.name
            members = "、".join(f"{m}（{'、'.join(s.values.values())}）" if s.values else m for m, s in o.members.items())
            facts = "、".join(f.ref.partition(".")[2] for f in p.facts().values() if f.ref.partition(".")[0] == name)
            parts.append(f"焦点对象类型“{name}”：成员 {members}；关系 {'、'.join(o.relations)}" + (f"；业务事实 {facts}" if facts else ""))
        return "\n\n".join(parts)
    return build
