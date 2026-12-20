"""基于模型的测试：由系统执行的业务活动（Q-236，白皮书修订候选 C79）。B 类：不含业务内容。

系统活动没有接口，经任务处理函数执行（与后台任务同一条路径）。它服务的扩展点换成假实现，输出按投影中的签名生成：
输出对象按标识对上目标下已有的实例（目标的组合成员没有实例时先建一个），其余成员取与现值不同的值，使活动产生写入；
多个的输出另加一个新实例。逐项约束的“项”取活动在规则所属对象上写的列。
"""
from __future__ import annotations

import itertools

from model import expr as X
from server.activity import Rejection, task_handler

STATUS = {"permission": 403, "precondition": 409, "missing_info": 409, "constraint": 422, "not_found": 404}
_N = itertools.count(1)
DRAIN_LIMIT = 50


class Resp:
    def __init__(self, status_code: int, body: dict):
        self.status_code, self._body = status_code, body

    def json(self):
        return self._body

    @property
    def text(self):
        return str(self._body)


def run_task(p, registry, conn, activity_id, target, inputs, fakes) -> Resp:
    """以系统身份经任务处理函数执行一次（带目标的不拆分）；结果换成与接口相同的状态码。"""
    handler = task_handler(p, registry.with_extensions(fakes))
    params = {"activity_id": activity_id, "target": list(target) if target else None, "inputs": inputs}
    try:
        with conn.transaction():
            return Resp(200, handler(conn, params))
    except Rejection as ex:
        return Resp(STATUS[ex.kind], {"kind": ex.kind, "activity_id": ex.activity_id, "rule_id": ex.rule_id,
                                      "failed": ex.failed, "missing": ex.missing})
    except Exception as ex:  # 处理函数或扩展点出错：实现问题
        return Resp(500, {"error": f"{type(ex).__name__}: {str(ex).splitlines()[0] if str(ex) else ''}"})


def drain(p, registry, conn, fakes, limit=DRAIN_LIMIT) -> int:
    """把本次登记的任务（含拆分出的子任务）执行完，用同一组假实现；每次取当前时刻，后登记的子任务也到点。"""
    from datetime import datetime, timezone

    from server import tasks
    h = {"activity": task_handler(p, registry.with_extensions(fakes))}
    n = 0
    while n < limit and tasks.run_one(conn, h, datetime.now(timezone.utc)) is not None:
        n += 1
    return n


# ---------- 假实现：按签名生成输出 ----------

def _rows_under(conn, p, obj_name, target):
    """目标下已有的 obj_name 实例：目标本身、目标的组合成员、目标所属的上级。"""
    if target is None:
        return []
    spec, tspec = p.object(obj_name), p.object(target[0])
    if obj_name == target[0]:
        sql, arg = f'SELECT to_jsonb(x) FROM "{spec.table}" x WHERE id = %s', target[1]
    elif spec.owner and spec.owner[0] == target[0]:
        sql, arg = f'SELECT to_jsonb(x) FROM "{spec.table}" x WHERE "{spec.owner[1]}" = %s ORDER BY id', target[1]
    else:
        rel = next((r for r in tspec.relations.values() if r.object == obj_name and not r.many and not r.inverse), None)
        if rel is None:
            return []
        sql = (f'SELECT to_jsonb(x) FROM "{spec.table}" x WHERE id = '
               f'(SELECT "{rel.column}" FROM "{tspec.table}" WHERE id = %s)')
        arg = target[1]
    return [r[0] for r in conn.execute(sql, (arg,)).fetchall()]


def _new_value(schema, table, m, current):
    if m.values:
        names = [n for k, n in m.values.items() if k != current]
        return names[0] if names else None
    typ = schema.cols[table][m.column][0]
    n = next(_N)
    if typ in ("integer", "bigint"):
        return (current or 0) + 100 + n
    if typ == "numeric":
        return float(current or 0) + 1 + n
    if typ == "date":
        return f"2027-{1 + n % 12:02d}-{1 + n % 28:02d}"
    if typ == "timestamp with time zone":
        return f"2027-{1 + n % 12:02d}-{1 + n % 28:02d}T00:00:00Z"
    if typ == "ARRAY":
        return [f"generated-{n}"]
    if typ == "boolean":
        return not current
    return f"生成{n}"


def _instance(p, schema, obj_name, row, skip=()):
    """一个输出实例（成员名称 -> 值）：有已有行的，标识成员照抄，其余取不同的值。
    skip：活动固定写入的列，由入口填写，扩展点不输出（Q-146）。"""
    spec = p.object(obj_name)
    vals = {}
    for name, m in spec.members.items():
        if m.list or not m.column or m.column not in schema.cols[spec.table] or m.column in skip:
            continue
        cur = row.get(m.column) if row else None
        if row and name in spec.identity:
            vals[name] = m.name_of(cur) if isinstance(cur, str) else cur
        else:
            vals[name] = _new_value(schema, spec.table, m, cur)
    return vals


def fakes_for(p, schema, builder, conn, activity, target, protect=None):
    """服务本活动的扩展点的假实现。protect=(对象名称, 项)：逐项约束写明保护的对象时（Q-237），
    输出中加一个该对象的实例，其标识成员取这一项，让活动确实要写被保护的那一项。"""
    out = {}
    for xid, x in p.extensions().items():
        if activity.id not in x.serves:
            continue
        result = {}
        for key, sig in x.output.items():
            t = sig["type"]
            if "." in t or not p.has_object(t):
                result[key] = [] if sig["many"] else None
                continue
            spec = p.object(t)
            skip = {col for aid in x.serves for col in p.activity(aid).fixed.get(spec.table, {})}
            rows = _rows_under(conn, p, t, target)
            if not rows and target is not None and spec.owner and spec.owner[0] == target[0]:
                builder.insert(spec.table, {spec.owner[1]: target[1]})  # 目标的组合成员没有实例：先建一个，让输出对得上
                rows = _rows_under(conn, p, t, target)
            insts = [_instance(p, schema, t, r, skip) for r in rows[:1]]
            if sig["many"]:
                insts.append(_instance(p, schema, t, None, skip))
            elif not insts:
                insts = [_instance(p, schema, t, None, skip)]
            if protect and protect[0] == t and sig["many"]:
                ident = [n for n in spec.identity if n in spec.members]
                if len(ident) == 1:
                    insts.append({**_instance(p, schema, t, None, skip), ident[0]: protect[1]})
            result[key] = insts if sig["many"] else insts[0]
        out[xid] = (lambda r: (lambda inputs: r))(result)
    return out


def item_domain(p, activity, rule) -> list[str]:
    """逐项约束的“项”：活动在规则所属对象上写的列。"""
    head = next((ref.partition(".")[0] for ref, _ in X.refs(rule["check"])
                 if p.has_object(ref.partition(".")[0])), None)
    if head is None:
        return []
    return sorted(activity.writes.get(p.object(head).table, ()))


