"""业务活动入口（模块设计 activity.md）。B 类：不含业务内容，活动、状态机、规则、策略都从投影取。

固定顺序：锁 → 权限 → 前置条件 → 处理函数 → 写入范围 → 固定写入 → 写入 → 状态转换 → 约束 → 事件与策略 → 运行记录 → 提交。
一个业务活动在一个数据库事务内完成；被拦截时整个回滚，另写一条拦截的运行记录。
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Callable

import psycopg
from psycopg import sql

from server import files, notify, rules, tasks
from server.observe import runs
from server.projection import Projection
from server.registration import (ADAPTER, COMPUTE, MODEL, ActivityRequest, Actor, HandlerContext, InputError, Registry, RegistryError, Row,  # noqa: F401
                                 ScopeError, Writes)
from server.scope import Scope

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Receipt:
    activity_id: str
    transition: tuple | None
    written: dict
    events: list[str]
    tasks: list[str]
    model_version: str
    run_id: str
    flags: list[str] = field(default_factory=list)  # 违反但不拦截的规则（提示、交人工）
    withheld: list[tuple] = field(default_factory=list)  # 逐项约束不让写的项：(规则 ID, 项)
    removed: dict = field(default_factory=dict)  # 表 -> [主键]：移除的组合成员


class Rejection(tasks.Blocked):
    """业务拦截。作为任务执行时不重试，任务记规则 ID（前置条件、权限、缺信息时记活动 ID）。"""

    def __init__(self, kind, activity_id, rule_id=None, failed=None, missing=None):
        super().__init__(f"{kind}: {activity_id} {rule_id or failed or missing or ''}")
        self.kind, self.activity_id, self.failed, self.missing = kind, activity_id, failed, missing
        self.rule_id = rule_id

    @property
    def blocked_by(self):
        return self.rule_id or self.activity_id


def check_registry(p: Projection, registry: "Registry", declared) -> None:
    """启动核对：已上线模块声明的业务活动都有处理函数；处理函数都挂在投影中存在的活动上（改名即发现）。"""
    known = set(p.activities())
    missing = sorted(set(declared) - set(registry.ids()))
    unknown = sorted(set(registry.ids()) - known)
    undeclared = sorted(set(declared) - known)
    exts = sorted(set(registry.extension_ids()) - set(p.extensions()))
    if missing or unknown or undeclared or exts:
        raise RegistryError(f"缺处理函数：{missing}；投影中没有的活动：{unknown + undeclared}；投影中没有的扩展点：{exts}")


def _q(name):
    return sql.Identifier(name)


def _write(conn, row: Row, actor: Actor, version: str):
    cols = dict(row.values)
    if row.pk is None:
        cols["model_version"] = version
        names = list(cols)
        stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING id").format(
            _q(row.table), sql.SQL(", ").join(map(_q, names)), sql.SQL(", ").join(sql.Placeholder() * len(names)))
        return conn.execute(stmt, [cols[n] for n in names]).fetchone()[0]
    sets = [sql.SQL("{} = %s").format(_q(c)) for c in cols]
    sets += [sql.SQL("updated_at = now(), row_version = row_version + 1, model_version = %s, updated_by = %s")]
    stmt = sql.SQL("UPDATE {} SET {} WHERE id = %s").format(_q(row.table), sql.SQL(", ").join(sets))
    conn.execute(stmt, [*cols.values(), version, actor[0], row.pk])
    return row.pk


def _record(conn, p, req, outcome, detail, started, rid):
    """运行记录：actor 存角色，actor_id 存用户 ID（Q-246 第 4 项）；运行 ID 在执行前分配，处理函数里的大模型调用据此关联。
    记录在结束时写，开始时间按耗时倒推。"""
    ms = int((time.monotonic() - started) * 1000)
    runs.finished(conn, rid, "activity", {"target": req.target and [req.target[0], str(req.target[1])], "inputs": req.inputs}, outcome, detail, p.version, ms,
                  activity=req.activity_id, actor=req.actor, via=req.via, parent=req.run_id, initiator=req.initiator)
    return rid


SYSTEM: Actor = (None, "system")


def task_handler(p: Projection, registry: Registry):
    """任务类型 activity 的处理函数：以系统身份执行策略或定时登记的业务活动。"""
    def children_of(conn, params):
        split = None if params.get("target") else registry.splitter(params["activity_id"])
        return split(conn, p, params.get("inputs", {})) if split else None

    def request(params):
        target = params.get("target")
        return ActivityRequest(params["activity_id"], tuple(target) if target else None, params.get("inputs", {}),
                               SYSTEM, "policy" if params.get("event") else "schedule", initiator=params.get(tasks.INITIATOR))

    def gather_first(conn, params):
        """任务的取数步骤（tasks.run_one）：要拆分的任务没有。"""
        return None if children_of(conn, params) is not None else gather(p, registry, request(params), conn)

    def run(conn, params, gathered=None):
        children = children_of(conn, params)
        if children is not None:
            parent = params.get("event") or params.get("batch") or params.get("split") or ""
            ids = []
            for t, inputs, *other in children:
                activity_id = other[0] if other else params["activity_id"]
                key = f"split:{activity_id}:{parent}:{json.dumps([t, inputs], ensure_ascii=False, sort_keys=True, default=str)}"
                obj = (p.object(t[0]).table, t[1]) if t else None
                ids.append(tasks.enqueue(conn, "activity", {"activity_id": activity_id, "target": list(t) if t else None,
                                                            "inputs": inputs, "split": parent}, key, obj=obj))
            return {"split": ids}
        r = invoke(p, registry, request(params), conn, gathered)
        return {"run_id": r.run_id, "transition": r.transition, "events": r.events, "tasks": r.tasks,
                "withheld": [list(w) for w in r.withheld], "flags": r.flags}
    run.gather = gather_first
    return run


@dataclass(frozen=True)
class Gathered:
    """取数步骤的结果；运行 ID 和起点随它带到写入，两步记成一次运行。"""
    run_id: str
    started: float
    data: object = None


def gather(p: Projection, registry: Registry, req: ActivityRequest, conn) -> Gathered | None:
    """执行活动的取数步骤；没有登记的返回 None。先查一遍权限和前置条件，注定不能执行的不去取；
    写入时（invoke）按最新数据再查一遍，以那次为准。"""
    fn = registry.gatherer(req.activity_id)
    if fn is None:
        return None
    g = Gathered(str(uuid.uuid4()), time.monotonic())
    with _recorded(p, req, conn, g):
        _allowed(conn, p, registry, req, _scope(p, registry, req))
        return replace(g, data=fn(HandlerContext(req, conn, p, registry)))


def invoke(p: Projection, registry: Registry, req: ActivityRequest, conn, gathered: Gathered | None = None) -> Receipt:
    """gathered：调用方已在事务外取好的结果（任务）；没给而活动登记了取数步骤的，在这里先取。"""
    g = gathered or gather(p, registry, req, conn) or Gathered(str(uuid.uuid4()), time.monotonic())
    with _recorded(p, req, conn, g):
        try:
            return _invoke(p, registry, req, conn, g)
        except (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure):
            return _invoke(p, registry, req, conn, g)  # 事务已回滚，重试 1 次，仍失败上抛


def refuse(p: Projection, req: ActivityRequest, conn, kind: str = "not_found") -> None:
    """目标不存在、不在数据范围内或归别人负责，没有进入 invoke 就拒绝的：同样留下运行记录。"""
    try:
        with _recorded(p, req, conn, Gathered(str(uuid.uuid4()), time.monotonic())):
            raise Rejection(kind, req.activity_id)
    except Rejection:
        pass


@contextmanager
def _recorded(p, req, conn, g: Gathered):
    """其间的大模型调用记到这次运行上；没有成功的，留下运行记录再上抛。"""
    from server import llm
    try:
        with llm.run_scope(g.run_id):
            yield
    except Exception as ex:
        if isinstance(ex, Rejection):
            outcome, detail = "rejected", {"kind": ex.kind, "rule_id": ex.rule_id, "failed": ex.failed, "missing": ex.missing}
        elif isinstance(ex, InputError):
            outcome, detail = "rejected", {"kind": "input", "message": str(ex)[:500]}
        else:
            outcome, detail = "error", {"error": type(ex).__name__, "message": str(ex)[:500]}

        def record(c):
            """留下运行记录；可重复执行。调用方的外层事务若回滚，回滚后再调一次（任务、页面命令）。"""
            with c.transaction():
                _record(c, p, req, outcome, detail, g.started, g.run_id)
        setattr(ex, "record", record)
        record(conn)
        raise


def available(p: Projection, registry: Registry, conn, activity_id: str, target, subject, inputs: dict | None = None) -> dict:
    """页面上的按钮能否点击（界面约定 Q-138）：只判断授权和前置条件，不执行、不写库、不留运行记录。
    约束要看写入的值，提交后才知道；页面按回执显示拦下的规则。"""
    a = p.activity(activity_id)
    if not registry.grants.allows(subject.roles, registry.grants.activity(a.id)):
        return {"ok": False, "kind": "permission"}
    if target is not None and registry.grants.sees_all(subject.roles) and not registry.grants.any_owner(subject.roles, a.id) \
            and not Scope(p, registry.anchor, subject.user_id).visible(conn, *target):
        return {"ok": False, "kind": "permission"}  # 能查看全部的人看到的，归别人负责的不能改
    if a.pre is not None and target is not None:
        v = rules.check_pre(p, a.id, target, inputs or {}, conn)
        if v.result == "no":
            return {"ok": False, "kind": "precondition", "failed": v.failed}
        if v.result == "missing":
            return {"ok": False, "kind": "missing_info", "missing": v.missing}
    return {"ok": True}


def _check_scope(a, rows):
    for row in rows:
        allowed = set(a.writes.get(row.table, ()))
        if row.pk is None:
            allowed |= set(a.creates.get(row.table, ()))
        if row.table not in a.writes and row.table not in a.fixed and row.table not in a.creates:
            raise ScopeError(f"{a.id} 不写表 {row.table}")
        extra = set(row.values) - allowed - ({"id"} if row.pk is None else set())
        if extra:
            raise ScopeError(f"{a.id} 不写 {row.table} 的 {sorted(extra)}")


def _check_references(conn, p, a, rows, scope):
    """要关联的实例和文件须是当前用户能看到的。写入之前查：否则唯一约束等的报错会透露别人的数据。"""
    file_columns, new = set(files.links(conn)), {str(r.values["id"]) for r in rows if "id" in r.values}
    for row in rows:
        obj = p.object_of_table(row.table)
        refs = {r.column: r.object for r in obj.relations.values() if not r.many and not r.inverse} if obj else {}
        for col, v in row.values.items():
            if v is None or str(v) in new:
                continue
            if (row.table, col) in file_columns and not files.visible(conn, scope, v) or (
                    col in refs and not scope.visible(conn, refs[col], v)):
                raise Rejection("not_found", a.id)


def _with_fixed(a, row):
    fixed = a.fixed.get(row.table)
    return Row(row.table, row.pk, {**row.values, **fixed}) if fixed else row


def _root(conn, p, ref):
    """沿组合关系找一致性边界的根对象实例；实例不存在时返回 None。"""
    while True:
        spec = p.object(ref[0])
        if spec.owner is None:
            return ref
        row = conn.execute(sql.SQL("SELECT {} FROM {} WHERE id = %s").format(_q(spec.owner[1]), _q(spec.table)),
                           (ref[1],)).fetchone()
        if row is None:
            return None
        ref = (spec.owner[0], row[0])


def _exists(conn, p, ref) -> bool:
    return conn.execute(sql.SQL("SELECT 1 FROM {} WHERE id = %s").format(_q(p.object(ref[0]).table)), (ref[1],)).fetchone() is not None


def _lock(conn, p, target):
    """锁一致性边界的根对象行：同一边界内的活动串行执行。返回根。"""
    if target is None:
        return None
    root = _root(conn, p, target)
    if root is not None:
        conn.execute(sql.SQL("SELECT 1 FROM {} WHERE id = %s FOR UPDATE").format(_q(p.object(root[0]).table)), (root[1],))
    return root


def _differs(a, b) -> bool:
    """两个实例引用是否不同（主键可能一边是文本、一边是库中类型）。"""
    return a is None or (a[0], str(a[1])) != (b[0], str(b[1]))


def _check_link(conn, p, a, root, table, ends: dict):
    """关联的两端都须在当前根对象下（Q-239）。"""
    spec = p.association(table)
    if set(ends) != set(spec["ends"]):
        raise ScopeError(f"{a.id} 写 {table} 须给出两端 {sorted(spec['ends'])}")
    for col, obj in spec["ends"].items():
        if root is None or _differs(_root(conn, p, (obj, ends[col])), root):
            raise ScopeError(f"{a.id} 关联的 {obj} {ends[col]} 不在当前根对象下")


def _link(conn, p, a, root, row: Row):
    _check_link(conn, p, a, root, row.table, row.values)
    names = list(row.values)
    conn.execute(sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
        _q(row.table), sql.SQL(", ").join(map(_q, names)), sql.SQL(", ").join(sql.Placeholder() * len(names))),
        [row.values[n] for n in names])
    return dict(row.values)


def _remove(conn, p, a, root, removes) -> dict:
    """逐个移除组合成员：表须是本活动写的或后置结果声明删除的、成员须在当前根对象下（Q-215、Q-239）。
    关联表的一条关联按两端解除。"""
    out = {}
    for table, pk in removes:
        if p.association(table) is not None:
            if table not in a.writes or not isinstance(pk, dict):
                raise ScopeError(f"{a.id} 不能解除 {table} 的关联")
            _check_link(conn, p, a, root, table, pk)
            conn.execute(sql.SQL("DELETE FROM {} WHERE {}").format(
                _q(table), sql.SQL(" AND ").join(sql.SQL("{} = %s").format(_q(c)) for c in pk)), list(pk.values()))
            out.setdefault(table, []).append(dict(pk))
            continue
        spec = p.object_of_table(table)
        if (table not in a.writes and table not in a.removes) or spec is None or spec.owner is None:
            raise ScopeError(f"{a.id} 不能移除 {table} 的成员")
        if root is None or _differs(_root(conn, p, (spec.name, pk)), root):
            raise ScopeError(f"{a.id} 要移除的 {table} {pk} 不在当前根对象下")
        conn.execute(sql.SQL("DELETE FROM {} WHERE id = %s").format(_q(table)), (pk,))
        out.setdefault(table, []).append(pk)
    return out


def _remove_owned(conn, p, registry, a, target, removes) -> dict:
    """删除归属对象和归它所有的全部数据（activity.md“删除归属对象”）。处理函数按引用的先后列出要删的行，被引用的在后；
    漏掉的由外键拦下。各模块的清理与删除同一事务，任何一步失败都不删。"""
    owned = Scope(p, registry.anchor, None).under(conn, target[1])
    after = [fn(conn, owned) for fn in registry.forgotten]
    out: dict = {}
    for table, pk in removes:
        spec = p.object_of_table(table)
        while spec is not None and spec.table not in a.removes:  # 组合成员随所属对象删除
            spec = p.object(spec.owner[0]) if spec.owner else None
        if spec is None:
            raise ScopeError(f"{a.id} 不能删除 {table}")
        if str(pk) not in map(str, owned.get(table, ())):
            raise ScopeError(f"{a.id} 要删除的 {table} {pk} 不归目标所有")
        conn.execute(sql.SQL("DELETE FROM {} WHERE id = %s").format(_q(table)), (pk,))
        out.setdefault(table, []).append(pk)
    for step in after:
        if step is not None:
            step()
    log.warning("已删除归属对象 table=%s id=%s", p.object(target[0]).table, target[1])  # 从备份恢复后据此再删一次；没有配置日志，低于 WARNING 的不输出
    return out


def _scope(p, registry, req) -> Scope | None:
    """执行者的数据范围；用户发起、后台执行的按发起人；策略和定时触发的不限。授权表放宽的活动不按归属（auth.md 第 4 节）。
    停用的也在范围内：能不能做由业务规则判断，才能说明原因。"""
    user = req.actor[0] or req.initiator
    anyone = bool(req.actor[0]) and registry.grants.any_owner((req.actor[1],), req.activity_id)
    return Scope(p, registry.anchor, user, everything=anyone) if user else None


def _may(registry, actor: Actor, activity_id: str) -> bool:
    """用户凭角色的权限；后台进程只能执行授权表中列出的活动。"""
    g = registry.grants
    return g.allows((actor[1],), g.activity(activity_id)) if actor[0] else activity_id in g.system


def _allowed(conn, p, registry, req, scope):
    """目标存在且在数据范围内、角色可执行、前置条件满足；否则抛 Rejection。"""
    a = p.activity(req.activity_id)
    if req.target is not None and not (scope.visible(conn, *req.target) if scope else _exists(conn, p, req.target)):
        raise Rejection("not_found", a.id)
    if not _may(registry, req.actor, a.id):
        raise Rejection("permission", a.id)
    if a.pre is not None and req.target is None:
        raise ValueError(f"{a.id} 有前置条件，请求必须给出前置条件所指的实例")
    if req.target is not None:
        v = rules.check_pre(p, a.id, req.target, req.inputs, conn)
        if v.result == "no":
            raise Rejection("precondition", a.id, failed=v.failed)
        if v.result == "missing":
            raise Rejection("missing_info", a.id, missing=v.missing)


def _invoke(p, registry, req, conn, g: Gathered) -> Receipt:
    a = p.activity(req.activity_id)
    with conn.transaction():
        root = _lock(conn, p, req.target)
        scope = _scope(p, registry, req)
        _allowed(conn, p, registry, req, scope)
        handler = registry.get(a.id)
        writes = handler(HandlerContext(req, conn, p, registry, g.data))
        _check_scope(a, writes.rows)
        if scope:
            _check_references(conn, p, a, writes.rows, scope)
        written, transition = {}, None
        obj = p.object(a.object) if a.object else None
        # 事件与约束的主体：活动作用对象的实例；新建类活动的请求目标是所属实例，主体是新插入的行
        subject = req.target[1] if obj and req.target and req.target[0] == obj.name else None
        withheld = []
        for row in writes.rows:
            if row.item is not None:
                hit = rules.check_item(p, a.id, row.item[0], row.item[1], req.inputs, conn, writing=row.table)
                if hit:
                    withheld += [(rid, row.item[1]) for rid in hit if (rid, row.item[1]) not in withheld]
                    continue
            if p.association(row.table) is not None:  # 多对多引用关系的一条关联（Q-239）
                written.setdefault(row.table, []).append(_link(conn, p, a, root, row))
                continue
            row = _with_fixed(a, row)
            spec = p.object_of_table(row.table)
            candidates = [t for t in (spec.transitions if spec else ()) if t["by"] == a.id]
            if row.pk is None and candidates:
                # 新建：先以第一个候选的目标状态插入（状态列非空），下面再按条件取第一个成立的
                row = Row(row.table, None, {**row.values, "status": next(t["to"] for t in candidates if t["from"] is None)})
            pk = _write(conn, row, req.actor, p.version)
            if obj and subject is None and row.table == obj.table:
                subject = pk
            written.setdefault(row.table, []).append(pk)
            if candidates:
                cur = None if row.pk is None else conn.execute(
                    sql.SQL("SELECT status FROM {} WHERE id = %s").format(_q(row.table)), (pk,)).fetchone()[0]
                for t in candidates:
                    if t["from"] == cur and (t.get("when") is None
                                             or rules.holds(p, t["when"], (spec.name, pk), req.inputs, conn) is True):
                        conn.execute(sql.SQL("UPDATE {} SET status = %s WHERE id = %s").format(_q(row.table)), (t["to"], pk))
                        transition = (cur, t["to"])
                        break
        gone = registry.anchor is not None and obj is not None and obj.name == registry.anchor[0] and obj.table in a.removes
        removed = _remove_owned(conn, p, registry, a, req.target, writes.removes) if gone else _remove(conn, p, a, root, writes.removes)
        if gone:
            subject = None  # 已经没有这个实例：不再求约束、不做状态转换
        own = (obj.table, subject) if obj else None
        subjects = ([(obj.name, subject)] if obj and subject is not None else []) + [(p.object_of_table(t).name, pk) for t, pks in written.items()
                                                            for pk in pks if p.object_of_table(t) and (t, pk) != own]
        if scope and not all(scope.visible(conn, *x) for x in subjects):
            raise Rejection("not_found", a.id)  # 写到了别人负责的数据下（如给别人的学生建申请）
        violated = rules.check_constraints(p, a.id, subjects, req.inputs, conn)
        deny = [rid for rid, result in violated if result == "deny"]
        if deny:
            raise Rejection("constraint", a.id, rule_id=deny[0])
        flags = [rid for rid, result in violated if result != "deny"]
        events = a.emits if writes.events is None else writes.events
        task_ids, disabled = [], []
        declared = [p.event_payload(e) for e in events]
        extra = set() if None in declared or not events else set(writes.payload) - {k for names in declared for k in names or ()}
        if extra:
            raise ScopeError(f"{a.id} 写了事件没有登记的数据 {sorted(extra)}")
        for e in events:
            names = p.event_payload(e)
            payload = {k: v for k, v in writes.payload.items() if names is None or k in names}
            eid = conn.execute(
                "INSERT INTO event (event_id, object_table, object_pk, payload, model_version) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (e, obj.table if obj and subject is not None else None, str(subject) if subject is not None else None,
                 json.dumps(payload, ensure_ascii=False, default=str), p.version)).fetchone()[0]
            for pol in p.policies_for(e):
                if pol["then"] not in registry:
                    disabled.append(pol["id"])  # 目标活动不在本发布：只记“策略未启用”
                    continue
                if subject is None or obj is None:
                    # 事件没有所属实例：登记不带目标的任务，事件内容作为输入；由目标活动的拆分函数或入口处理（Q-233）
                    task_ids.append(tasks.enqueue(
                        conn, "activity", {"activity_id": pol["then"], "target": None, "inputs": payload,
                                           "policy": pol["id"], "event": str(eid)}, f"{pol['id']}:{eid}"))
                    continue
                then_obj = p.object(p.activity(pol["then"]).object)
                for pk in rules.reach(p, (obj.name, subject), then_obj.name, conn):
                    if pol.get("when") is not None and rules.holds(p, pol["when"], (then_obj.name, pk), {}, conn, event=payload) is False:
                        continue  # 条件不成立；信息不足的照样登记，由目标活动入口拦截
                    task_ids.append(tasks.enqueue(
                        conn, "activity", {"activity_id": pol["then"], "target": [then_obj.name, pk], "policy": pol["id"],
                                           "event": str(eid)},
                        f"{pol['id']}:{eid}:{pk}", obj=(then_obj.table, pk)))
        run_id = _record(conn, p, req, "ok", {"transition": transition, "events": events, "tasks": task_ids,
                                              "written": {t: pks for t, pks in written.items() if p.association(t) is None},
                                              "policies_disabled": disabled, "withheld": withheld,
                                              "removed": removed}, g.started, g.run_id)
    changed = {**{t: list(x) for t, x in written.items()}, **{t: [*written.get(t, []), *x] for t, x in removed.items()}}
    notify.note(conn, [(t, str(pk)) for t, pks in changed.items() for pk in pks if not isinstance(pk, dict)])
    return Receipt(a.id, transition, written, list(events), task_ids, p.version, run_id, flags, withheld, removed)
