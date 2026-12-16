"""读业务数据（US-1805，Q-135）：按模型找实例、读实例、算业务事实。只读。

读模型运行的代码（ADR 0003 第 1 节）：不含业务内容。对象、成员、关系、标识、事实都从模型取；
落到存储按实现设计（docs/design/implementation.md）第 1 节的约定：表名取对象编号的名称部分，列名取成员编号，状态列为 status，
枚举和状态存取值编号；关系落为外键列“<对方表名>_id”或关联表“<表>__<表>”（找不到的关系不读）。
事实按模型的受限表达式计算（与 compute_fact 同一个求值器），不在这里另写口径。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from semantic import M, ROOT, V

DB = ROOT / "var/app.db"
LIMIT = 30
TEXT = 4000  # 长文本（如正文）在工具结果中截断的长度


class Instances:
    def __init__(self, db: Path = DB):
        self.db_path = db
        self.els = V.load()
        self.objs = {i: e for i, e in self.els.items() if e["_type"] == "object"}
        self.by_name = {e["name"]: i for i, e in self.objs.items()}
        self.rels = [e for e in self.els.values() if e["_type"] == "relation" and e.get("status") != "deprecated"]
        self.facts = {i: e for i, e in self.els.items() if e["_type"] == "fact"}

    # ---------- 存储 ----------

    def _con(self):
        con = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        return con

    def available(self) -> bool:
        return self.db_path.exists()

    @staticmethod
    def table(oid: str) -> str:
        return oid.split(".")[-1]

    def _cols(self, con, t: str) -> set[str]:
        return {r["name"] for r in con.execute(f'PRAGMA table_info("{t}")')}

    def _has(self, con, t: str) -> bool:
        return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone() is not None

    def obj_id(self, ref: str) -> str | None:
        if ref in self.objs:
            return ref
        if ref in self.by_name:
            return self.by_name[ref]
        return next((i for n, i in self.by_name.items() if n.replace(" ", "") == ref.replace(" ", "")), None)

    def _row(self, con, oid: str, rid: str):
        t = self.table(oid)
        if not self._has(con, t):
            return None
        return con.execute(f'SELECT * FROM "{t}" WHERE id = ?', (rid,)).fetchone()

    # ---------- 关系 ----------

    def neighbours(self, oid: str):
        """与对象相连的关系：(关系, 对方对象, 读法)。读法：("fk", 列) 本表外键→单条；("back", 列) 对方表外键→多条；("join", 表, 本侧列, 对方列)。"""
        out = []
        for r in self.rels:
            for a, b in ((r["from"], r["to"]), (r["to"], r["from"])):
                if a == oid and b in self.objs and a != b:
                    out.append((r, b))
        return out

    def _how(self, con, a: str, b: str):
        ta, tb = self.table(a), self.table(b)
        if not (self._has(con, ta) and self._has(con, tb)):
            return None
        if f"{tb}_id" in self._cols(con, ta):
            return ("fk", f"{tb}_id")
        if f"{ta}_id" in self._cols(con, tb):
            return ("back", f"{ta}_id")
        for j in (f"{ta}__{tb}", f"{tb}__{ta}"):
            if self._has(con, j):
                return ("join", j, f"{ta}_id", f"{tb}_id")
        return None

    def related(self, con, a: str, row, b: str) -> tuple[list, bool]:
        """row（对象 a）经关系到达的对象 b 的记录；第二项为是否单条。"""
        how = self._how(con, a, b)
        if not how:
            return [], False
        tb = self.table(b)
        if how[0] == "fk":
            v = row[how[1]]
            r = con.execute(f'SELECT * FROM "{tb}" WHERE id = ?', (v,)).fetchone() if v else None
            return ([r] if r else []), True
        if how[0] == "back":
            order = " ORDER BY seq" if "seq" in self._cols(con, tb) else (" ORDER BY version_no" if "version_no" in self._cols(con, tb) else "")
            return con.execute(f'SELECT * FROM "{tb}" WHERE "{how[1]}" = ?{order}', (row["id"],)).fetchall(), False
        _, j, mine, other = how
        return con.execute(f'SELECT t.* FROM "{tb}" t JOIN "{j}" x ON x."{other}" = t.id WHERE x."{mine}" = ?',
                           (row["id"],)).fetchall(), False

    # ---------- 取值 ----------

    def members(self, oid: str, row) -> dict:
        """记录属性和状态，按“对象名.成员名”给出取值名称；没有录入的为 None。"""
        o, out = self.objs[oid], {}
        keys = row.keys()
        if o.get("states") and "status" in keys:
            inv = {k: n for n, k in (o["states"].get("_keys") or {}).items()}
            out[f"{o['name']}.状态"] = inv.get(row["status"], row["status"])
        for a in o.get("attributes") or []:
            k = a.get("key")
            if k in keys:
                v = row[k]
                if a.get("type") == "枚举" and v is not None:
                    v = {kk: n for n, kk in (a.get("_keys") or {}).items()}.get(v, v)
                out[f"{o['name']}.{a['name']}"] = v
        return out

    def label(self, con, oid: str, row, depth: int = 6) -> str:
        """按模型的标识组成可读的名称（Q-158）。"""
        o, parts = self.objs[oid], []
        ident = o.get("identity") or []
        if ident and all(isinstance(x, list) for x in ident):
            ident = ident[0]
        mem = self.members(oid, row)
        for p in ident:
            head, dot, tail = p.partition(".")
            if not dot and f"{o['name']}.{p}" in mem:
                v = mem[f"{o['name']}.{p}"]
                if v not in (None, ""):
                    parts.append(str(v))
                continue
            t = self._reach(con, oid, row, head)
            if not t or depth <= 0:
                continue
            tid, trow = t
            if not dot:
                parts.append(self.label(con, tid, trow, depth - 1))
            else:
                tm = self.members(tid, trow)
                if f"{self.objs[tid]['name']}.{tail}" in tm and tm[f"{self.objs[tid]['name']}.{tail}"] not in (None, ""):
                    parts.append(str(tm[f"{self.objs[tid]['name']}.{tail}"]))
                elif self.obj_id(tail):
                    u = self._reach(con, tid, trow, tail)
                    if u:
                        parts.append(self.label(con, u[0], u[1], depth - 1))
        return " · ".join(x for x in parts if x) or row["id"]

    def _reach(self, con, oid: str, row, ref: str):
        """经一条关系到达的单条对象；ref 是对象名称或关系名称。"""
        for r, b in self.neighbours(oid):
            if ref in (self.objs[b]["name"], r["name"]):
                rows, single = self.related(con, oid, row, b)
                if single and rows:
                    return b, rows[0]
        return None

    def brief(self, con, oid: str, row) -> dict:
        out = {"对象": self.objs[oid]["name"], "id": row["id"], "标识": self.label(con, oid, row)}
        st = self.members(oid, row).get(f"{self.objs[oid]['name']}.状态")
        if st:
            out["状态"] = st
        return out

    # ---------- 事实 ----------

    def _needs(self, fid: str, seen=None) -> tuple[set[str], set[str]]:
        """事实口径需要的成员和集合；引用其他事实时展开其口径（由求值器按数据算出）。"""
        seen = seen or set()
        tops, colls = set(), set()
        f = self.facts[fid]
        if fid in seen or f.get("expr") is None:
            return tops, colls
        seen.add(fid)
        for n in M.needs(f["expr"]):
            ref, _, rest = n.partition("（集合")
            if rest:
                colls.add(ref)
            elif ref in M.facts_by_ref:
                t, c = self._needs(M.facts_by_ref[ref]["id"], seen)
                tops |= t
                colls |= c
            else:
                tops.add(ref)
        return tops, colls

    def _situation(self, con, oid: str, row, tops: set[str], colls: set[str]) -> dict:
        """从实例出发，经单条关系找到口径需要的对象（最多三步），组成情境。"""
        found = {self.objs[oid]["name"]: (oid, row)}
        frontier = [(oid, row)]
        for _ in range(3):
            nxt = []
            for a, ar in frontier:
                for r, b in self.neighbours(a):
                    if self.objs[b]["name"] in found:
                        continue
                    rows, single = self.related(con, a, ar, b)
                    if single and rows:
                        found[self.objs[b]["name"]] = (b, rows[0])
                        nxt.append((b, rows[0]))
            frontier = nxt
        sit = {}
        for ref in tops:
            o = ref.split(".")[0]
            if o in found:
                m = self.members(*found[o])
                if ref in m:
                    sit[ref] = m[ref]
        for ref in colls:
            o, _, c = ref.partition(".")
            if o in found and self.obj_id(c):
                a, ar = found[o]
                rows, _ = self.related(con, a, ar, self.obj_id(c))
                sit[ref] = [self.members(self.obj_id(c), x) for x in rows]
        return sit

    def facts_of(self, con, oid: str, row) -> dict:
        out = {}
        for fid, f in self.facts.items():
            if f.get("of") != oid or f.get("expr") is None:
                continue
            tops, colls = self._needs(fid)
            r = M.compute_fact(fid, self._situation(con, oid, row, tops, colls))
            out[f["name"]] = r.get("结果") if r.get("结果") != "缺少信息，无法计算" else {"结果": "缺少信息", "需要补充": r.get("需要补充")}
        return out

    # ---------- 查询 ----------

    def list(self, obj: str, related_to: dict | None = None, text: str | None = None) -> dict:
        oid = self.obj_id(obj)
        if not oid:
            return {"错误": f"“{obj}”不是模型中的业务对象"}
        if not self.available():
            return {"错误": "没有业务数据（本地数据库不存在）"}
        with self._con() as con:
            t = self.table(oid)
            if not self._has(con, t):
                return {"对象": self.objs[oid]["name"], "结果": [], "说明": "这类对象还没有存储，系统中没有它的数据"}
            if related_to:
                src = self.obj_id(related_to.get("object", ""))
                srow = self._row(con, src, related_to.get("id", "")) if src else None
                if not srow:
                    return {"错误": "related_to 指的对象找不到"}
                if not self._how(con, src, oid):
                    return {"错误": f"模型中“{self.objs[src]['name']}”与“{self.objs[oid]['name']}”没有可读的关系"}
                rows, _ = self.related(con, src, srow, oid)
            else:
                rows = con.execute(f'SELECT * FROM "{t}" ORDER BY created_at').fetchall()
            items = [self.brief(con, oid, r) for r in rows]
            if text:
                items = [x for x in items if text in x["标识"]]
            out = {"对象": self.objs[oid]["name"], "对象编号": oid, "共": len(items), "结果": items[:LIMIT]}
            if len(items) > LIMIT:
                out["说明"] = f"只列前 {LIMIT} 条，可用 text 缩小范围"
            return out

    def get(self, obj: str, id: str) -> dict:
        oid = self.obj_id(obj)
        if not oid:
            return {"错误": f"“{obj}”不是模型中的业务对象"}
        if not self.available():
            return {"错误": "没有业务数据（本地数据库不存在）"}
        with self._con() as con:
            row = self._row(con, oid, id)
            if not row:
                return {"错误": f"没有这个{self.objs[oid]['name']}：{id}"}
            out = self.brief(con, oid, row)
            out["对象编号"] = oid
            out["成员"] = {k.split(".", 1)[1]: (v[:TEXT] + f"…（共 {len(v)} 字，已截断）" if isinstance(v, str) and len(v) > TEXT else v)
                         for k, v in self.members(oid, row).items()}
            rel = {}
            for r, b in self.neighbours(oid):
                rows, single = self.related(con, oid, row, b)
                if self._how(con, oid, b) is None:
                    continue
                name = f"{r['name']}（{self.objs[b]['name']}）"
                rel[name] = [self.brief(con, b, x) for x in rows[:LIMIT]]
            out["关系"] = rel
            out["业务事实"] = self.facts_of(con, oid, row)
            return out

    def briefs(self, obj: str, ids: list[str]) -> list[dict]:
        oid = self.obj_id(obj)
        if not oid or not self.available():
            return []
        with self._con() as con:
            return [self.brief(con, oid, r) | {"对象编号": oid} for i in ids if (r := self._row(con, oid, i))]


I = Instances()
