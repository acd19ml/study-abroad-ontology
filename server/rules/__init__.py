"""规则与事实（模块设计 rules.md）。B 类：不含业务内容，元素与成员都从投影取。

求值只有一套实现：直接用 model/expr.py（ADR 0004）。本模块只负责把表达式中的引用
“对象.成员”“对象.关联对象”“对象.业务事实”按投影翻译成数据库读取，组成情景交给求值器。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from model import expr as X
from server.projection import Projection, ProjectionError

ObjRef = tuple[str, object]  # (对象名称, 主键)


@dataclass(frozen=True)
class Verdict:
    result: str  # yes / no / missing
    failed: object | None = None  # 第一条不满足的子条件，原样取自表达式
    missing: list[str] = field(default_factory=list)
    unformalized: bool = False  # 只有文字、未求值
    model_version: str = ""


@dataclass(frozen=True)
class FactValue:
    fact_id: str
    value: str | None  # 取值编号；None 表示信息不足
    missing: list[str]
    model_version: str


class _Row(dict):
    """一个对象实例在表达式中的样子：按需读取“对象.成员”“对象.关联对象”，同一次求值内缓存。"""

    def __init__(self, ctx: "_Ctx", obj: str, pk):
        super().__init__()
        self.ctx, self.obj, self.pk = ctx, obj, pk

    def _resolve(self, ref: str):
        head, _, tail = ref.partition(".")
        if head != self.obj:
            return _NO
        spec = self.ctx.p.object(self.obj)
        if tail in spec.members:
            m = spec.members[tail]
            if m.list:
                vals = [v for v in self.ctx.list_values(m.list, self.pk) if v != ""]
                return vals or None  # 子表没有行即“未录入”；空字符串不是录入的值（如没有分支的项目的默认分支，数据表约定）
            return m.name_of(self.ctx.column(spec.table, m.column, self.pk))
        if tail in spec.relations:
            r = spec.relations[tail]
            if r.many:
                return [self.ctx.row(r.object, pk) for pk in self.ctx.children(r.object, r.column, self.pk)]
            if r.inverse:
                found = self.ctx.children(r.object, r.column, self.pk)
                return self.ctx.row(r.object, found[0]) if found else None
            fk = self.ctx.column(spec.table, r.column, self.pk)
            return None if fk is None else self.ctx.row(r.object, fk)
        f = self.ctx.facts.get(ref)
        if f is not None and f.retained:
            key = self.ctx.retained(f.retained, self.pk)
            return _NO if key is None else f.values.get(key, key)
        return _NO

    def __contains__(self, ref):
        if not isinstance(ref, str):
            return False
        if (ref, self.pk) not in self.ctx.cache:
            self.ctx.cache[ref, self.pk] = self._resolve(ref)
        return self.ctx.cache.get((ref, self.pk), _NO) is not _NO

    def __getitem__(self, ref):
        if ref not in self:
            raise KeyError(ref)
        return self.ctx.cache[ref, self.pk]


_NO = object()


class _Ctx:
    def __init__(self, p: Projection, conn, scope=None):
        self.p, self.conn, self.scope = p, conn, scope
        self.cache: dict = {}
        self.rows: dict = {}
        self.facts = p.facts()

    def row(self, obj, pk) -> _Row:
        key = (obj, pk)
        if key not in self.rows:
            self.rows[key] = _Row(self, obj, pk)
        return self.rows[key]

    def column(self, table, column, pk):
        r = self.conn.execute(f'SELECT "{column}" FROM "{table}" WHERE id = %s', (pk,)).fetchone()
        if r is None:
            raise ProjectionError(f"{table} 中没有 {pk}")
        return r[0]

    def children(self, obj, fk_column, pk):
        """指向 pk 的 obj 实例。给了数据范围（查询）时只取范围内的；执行业务活动时不限，规则按全部数据判断。"""
        table = self.p.object(obj).table
        cond, args = self.scope.where(obj, "x") if self.scope else ("true", [])
        return [r[0] for r in self.conn.execute(f'SELECT x.id FROM "{table}" x WHERE x."{fk_column}" = %s AND {cond} ORDER BY x.id', (pk, *args))]

    def list_values(self, spec, pk):
        sql = f'SELECT "{spec["column"]}" FROM "{spec["table"]}" WHERE "{spec["fk"]}" = %s ORDER BY 1'
        return [r[0] for r in self.conn.execute(sql, (pk,))]

    def retained(self, spec, pk):
        r = self.conn.execute(f'SELECT value FROM "{spec["table"]}" WHERE "{spec["column"]}" = %s', (pk,)).fetchone()
        return None if r is None else r[0]

    def to_one_path(self, start: _Row, target_obj: str):
        """从起点沿“到一”的关联找目标对象的实例。返回 (投影中有路径, 实例或 None)：
        有路径而实例不存在（如可选的一对一没有记录），按“未录入”处理，不算信息不足。"""
        seen, frontier, reachable = {start.obj}, [start], False
        while frontier:
            nxt = []
            for row in frontier:
                for r in self.p.object(row.obj).relations.values():
                    if r.many or r.object in seen:
                        continue
                    if r.object == target_obj:
                        reachable = True
                    other = row[f"{row.obj}.{r.name}"] if f"{row.obj}.{r.name}" in row else None
                    if other is None:
                        continue
                    if r.object == target_obj:
                        return True, other
                    seen.add(r.object)
                    nxt.append(other)
            frontier = nxt
        return reachable, None


class _Given(dict):
    """情景：目标实例、经“到一”关联可达的实例，以及调用方给出的输入和参数。"""

    def __init__(self, ctx: _Ctx, target: _Row, inputs: dict):
        super().__init__()
        self.ctx, self.target, self.inputs = ctx, target, inputs

    def _row_for(self, ref):
        """返回 (可达, 实例)。"""
        head = ref.partition(".")[0]
        if head == self.target.obj:
            return True, self.target
        if self.ctx.p.has_object(head):
            return self.ctx.to_one_path(self.target, head)
        return False, None

    def _system(self, ref):
        """系统参数：调用方没给时向登记的提供方要，按目标实例给值；给不出为信息不足。"""
        if isinstance(ref, str) and ref.startswith(PARAM) and ref not in self.inputs:
            fn = _SYSTEM_PARAMS.get(ref[len(PARAM):])
            if fn is not None:
                v = fn(self.ctx.p, (self.target.obj, self.target.pk), self.ctx.conn)
                if v is not None:
                    self.inputs[ref] = v

    def __contains__(self, ref):
        self._system(ref)
        if ref in self.inputs:
            return True
        if not isinstance(ref, str):
            return False
        if ref.startswith(EVENT):
            return True
        reachable, row = self._row_for(ref)
        if row is None:
            return reachable and self._is_member(ref)
        return ref in row

    def _is_member(self, ref):
        head, _, tail = ref.partition(".")
        spec = self.ctx.p.object(head)
        return tail in spec.members or tail in spec.relations

    def __getitem__(self, ref):
        self._system(ref)
        if ref in self.inputs:
            return self.inputs[ref]
        if ref.startswith(EVENT):
            return None
        reachable, row = self._row_for(ref)
        if row is None:
            if reachable and self._is_member(ref):
                return None
            raise KeyError(ref)
        if ref not in row:
            raise KeyError(ref)
        return row[ref]


PARAM = "参数."  # 表达式语言的保留前缀：活动的输入参数（受限表达式约定，非业务术语）
EVENT = "事件."  # 保留前缀：触发策略的事件携带的数据；事件没有带的按未录入
_SYSTEM_PARAMS: dict = {}


def register_system_param(name: str, provider) -> None:
    """登记系统参数的提供方 provider(projection, 目标实例, conn) -> 取值或 None；业务模块在导入时登记（如“今天”按
    目标所在地当地日期，rules.md 第 3 节）。provider 为 None 即撤销。"""
    if provider is None:
        _SYSTEM_PARAMS.pop(name, None)
    else:
        _SYSTEM_PARAMS[name] = provider


def system_param(name: str, p: Projection, target: ObjRef, conn):
    """取系统参数的当前值（如“今天”）；没有提供方或取不到时为 None。"""
    fn = _SYSTEM_PARAMS.get(name)
    return fn(p, target, conn) if fn else None


def _situation(p: Projection, target: ObjRef, inputs: dict, conn, event: dict | None = None, scope=None) -> X.Situation3:
    ctx = _Ctx(p, conn, scope)
    given = _Given(ctx, ctx.row(*target), {PARAM + k: v for k, v in (inputs or {}).items()} | {EVENT + k: v for k, v in (event or {}).items()})
    facts = {ref: {"expr": f.expr} for ref, f in ctx.facts.items() if f.expr is not None and not f.retained}
    return X.Situation3(given, facts)


def _first_failed(c, sit):
    """不满足时定位第一条不满足的子条件（只向 all 内展开）。"""
    if isinstance(c, dict) and "all" in c:
        for x in c["all"]:
            if X.holds3(x, sit) is False:
                return _first_failed(x, sit)
    return c


def reach(p: Projection, start: ObjRef, target_obj: str, conn, scope=None) -> list:
    """沿关联（双向，含一对多）从起点找目标对象的实例，取最近一层有实例的全部主键。"""
    ctx = _Ctx(p, conn, scope)
    if start[0] == target_obj:
        return [start[1]]
    seen, frontier = {start[0]}, [ctx.row(*start)]
    while frontier:
        found, nxt, objs = [], [], set()
        for row in frontier:
            for r in p.object(row.obj).relations.values():
                if r.object in seen:
                    continue
                ref = f"{row.obj}.{r.name}"
                val = row[ref] if ref in row else None
                others = val if isinstance(val, list) else ([val] if val is not None else [])
                if r.object != target_obj:  # 目标对象在这一层没有实例时继续往远处找（如新版本还没被清单项引用，经申请找）
                    objs.add(r.object)
                (found if r.object == target_obj else nxt).extend(others)
        if found:
            return list(dict.fromkeys(x.pk for x in found))
        seen |= objs
        frontier = list({(x.obj, x.pk): x for x in nxt}.values())
    return []


def read(p: Projection, refs: list[str], target: ObjRef, conn, scope=None) -> dict:
    """在目标实例上读一组“对象.成员”（含经“到一”关联可达的、业务事实），读不到的不列（问 AI 的排序取数）。"""
    sit = _situation(p, target, {}, conn, scope=scope)
    out = {}
    for ref in refs:
        try:
            out[ref] = sit.get3(ref, [])
        except X.Missing:
            pass
    return out


def holds(p: Projection, expr, target: ObjRef, inputs: dict, conn, event: dict | None = None, scope=None) -> bool | None:
    """对目标实例求一个条件（状态转换、策略、约束共用）。event：策略的条件另给触发它的事件携带的数据。None 表示信息不足。"""
    return X.holds3(expr, _situation(p, target, inputs, conn, event, scope))


def check_constraints(p: Projection, activity_id: str, subjects: list[ObjRef], inputs: dict, conn) -> list[tuple[str, str]]:
    """按当前（写入后）的数据求作用于本活动和写入对象的约束规则，返回违反的 (规则 ID, 结果)。
    subjects 第一个是活动作用的实例；信息不足的不算违反（由前置条件负责缺信息）。"""
    out = []
    for c in p.constraints():
        if c.get("check") is None or c.get("scope") == "item":
            continue
        if c["applies_to"] == activity_id:
            targets = subjects[:1]
        else:
            targets = [s for s in subjects if s[0] == c["applies_to"]]
        if any(holds(p, c["check"], t, inputs, conn) is True for t in targets):
            out.append((c["id"], c["result"]))
    return out


def check_item(p: Projection, activity_id: str, owner: ObjRef, item, inputs: dict, conn, writing: str | None = None) -> list[str]:
    """逐项约束（Q-232）：本活动写 owner 的 item 这一项时违反的规则 ID。入口据此不写该项；
    处理函数可先问同一函数，决定是否另写后置结果（另一种记录），不自己判断规则。
    writing：这一行写的表；规则写明保护的对象（Q-237）时，只对写该对象表的行生效。"""
    def guards(c):
        prot = c.get("protects")
        return prot is None or writing is None or p.object(prot).table == writing
    return [c["id"] for c in p.constraints()
            if c.get("scope") == "item" and c["applies_to"] == activity_id and guards(c)
            and holds(p, c["check"], owner, {**inputs, c["param"]: item}, conn) is True]


def check_pre(p: Projection, activity_id: str, target: ObjRef, inputs: dict, conn, scope=None) -> Verdict:
    a = p.activity(activity_id)
    if a.pre is None:
        return Verdict("yes", unformalized=bool(a.pre_text), model_version=p.version)
    sit = _situation(p, target, inputs, conn, scope=scope)
    v = X.holds3(a.pre, sit)
    if v is None:
        return Verdict("missing", missing=sorted(sit.missing), model_version=p.version)
    if v:
        return Verdict("yes", model_version=p.version)
    return Verdict("no", failed=_first_failed(a.pre, sit), model_version=p.version)


def predict(p: Projection, activity_id: str, target: ObjRef, inputs: dict, conn, scope=None) -> Verdict:
    """问 AI 的预判：与入口拦截同一组函数，只读。"""
    return check_pre(p, activity_id, target, inputs, conn, scope)


def compute(p: Projection, fact_id: str, target: ObjRef, conn, given: dict | None = None, scope=None) -> tuple[FactValue, dict]:
    """按口径现算事实（留存的事实也现算，供写事实表的活动用），返回 (取值, 依据)。依据是口径中的引用在目标实例上
    读到的值（量词元素自身的成员、未录入的、集合不列）。given：另给的“对象.成员”取值，优先于库中的数据（如上传前预览时还没有的版本）。"""
    f = p.fact_by_id(fact_id)
    ctx = _Ctx(p, conn, scope)
    sit = X.Situation3(_Given(ctx, ctx.row(*target), dict(given or {})),
                       {ref: {"expr": x.expr} for ref, x in ctx.facts.items() if x.expr is not None and not x.retained})
    name = X.value_of3(f.expr, sit)
    basis = {}
    for ref, _ in X.refs(f.expr):  # 量词内的引用：读得到的（不属于量词元素的，如上限）也列入
        if ref in basis:
            continue
        try:
            v = sit.get3(ref, [])
        except X.Missing:
            continue
        if v is not None and not isinstance(v, (list, dict)):
            basis[ref] = v
    return FactValue(fact_id, None if name is None else f.key_of(name), sorted(sit.missing), p.version), basis


def fact(p: Projection, fact_id: str, target: ObjRef, conn, scope=None) -> FactValue:
    f = p.fact_by_id(fact_id)
    sit = _situation(p, target, {}, conn, scope=scope)
    if f.retained:
        try:
            name = sit.get3(f.ref, [])
        except X.Missing:
            name = None
    else:
        name = X.value_of3(f.expr, sit)
    return FactValue(fact_id, None if name is None else f.key_of(name), sorted(sit.missing), p.version)
