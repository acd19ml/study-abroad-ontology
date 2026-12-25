"""迁移后的数据库结构与 BA-L1 推出的数据表明细一致（工单 01，Q-230）。

期望来自 model/tables.py（由 BA-L1 推出，即 docs/design/implementation/generated/data-tables.md 的来源），
实际从数据库的系统目录读出；两边都不读迁移 SQL。
"""
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "model"))
import tables as model_tables  # noqa: E402

from server.db.migrate import migrate  # noqa: E402


# 通用列（data-tables.md 开头、实现设计第 1 节）；类型见实现设计 1.5。关联表只有两侧外键。
COMMON = {"created_at": ("timestamptz", False), "updated_at": ("timestamptz", False),
          "updated_by": ("uuid", True), "row_version": ("integer", False), "model_version": ("text", False)}


def expected():
    out = {}
    for name, t in model_tables.build(model_tables.load()).items():
        cols = {c: (typ, nullable) for c, typ, nullable, _, _ in t["cols"]}
        if not t.get("pk"):
            for c, spec in COMMON.items():
                cols.setdefault(c, spec)
        fks = set()
        for c, _, _, cons, _ in t["cols"]:
            if cons.startswith("FK"):
                target_table, target_col = cons.split("→")[1].split()[0].split(".")
                fks.add(((c,), target_table, (target_col,)))
        for cols_, tgt, tcols, _ in model_tables.COMPOSITE_FK.get(name, []):
            fks.add((tuple(cols_), tgt, tuple(tcols)))
        uniques = {tuple(u) for u in t["unique"]}
        out[name] = dict(cols=cols, fks=fks, uniques=uniques)
    return out


def actual(url):
    with psycopg.connect(url) as c:
        cols = c.execute("""
            SELECT table_name, column_name,
                   CASE WHEN data_type = 'ARRAY' THEN udt_name ELSE data_type END,
                   is_nullable = 'YES'
            FROM information_schema.columns WHERE table_schema = 'public'""").fetchall()
        fks = c.execute("""
            SELECT src.relname,
                   array(SELECT a.attname::text FROM unnest(con.conkey) WITH ORDINALITY k(n, i)
                         JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.n ORDER BY k.i),
                   dst.relname,
                   array(SELECT a.attname::text FROM unnest(con.confkey) WITH ORDINALITY k(n, i)
                         JOIN pg_attribute a ON a.attrelid = con.confrelid AND a.attnum = k.n ORDER BY k.i)
            FROM pg_constraint con
            JOIN pg_class src ON src.oid = con.conrelid
            JOIN pg_class dst ON dst.oid = con.confrelid
            JOIN pg_namespace ns ON ns.oid = src.relnamespace
            WHERE con.contype = 'f' AND ns.nspname = 'public'""").fetchall()
        uniq = c.execute("""
            SELECT tc.table_name, array_agg(kcu.column_name::text ORDER BY kcu.ordinal_position)
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu USING (constraint_schema, constraint_name)
            WHERE tc.constraint_type = 'UNIQUE' AND tc.table_schema = 'public'
            GROUP BY tc.table_name, tc.constraint_name""").fetchall()
    out = {}
    for t, col, typ, nullable in cols:
        out.setdefault(t, dict(cols={}, fks=set(), uniques=set()))["cols"][col] = (typ, nullable)
    for t, cols_, tgt, tcols in fks:
        out[t]["fks"].add((tuple(cols_), tgt, tuple(tcols)))
    for t, colnames in uniq:
        out[t]["uniques"].add(tuple(colnames))
    return out


PG_TYPE = {"uuid": "uuid", "text": "text", "date": "date", "timestamptz": "timestamp with time zone",
           "integer": "integer", "numeric": "numeric", "text[]": "_text", "jsonb": "jsonb", "boolean": "boolean"}


def test_migrated_schema_matches_model_tables(empty_db):
    migrate(empty_db)
    want, got = expected(), actual(empty_db)
    problems = []
    for table, w in want.items():
        g = got.get(table)
        if g is None:
            problems.append(f"缺表 {table}")
            continue
        for col, (typ, nullable) in w["cols"].items():
            if col not in g["cols"]:
                problems.append(f"{table}.{col} 缺列")
            elif g["cols"][col] != (PG_TYPE.get(typ, typ), nullable):
                problems.append(f"{table}.{col} 应为 {typ}{' 可空' if nullable else ' 非空'}，实际 {g['cols'][col]}")
        for col in g["cols"].keys() - w["cols"].keys():
            problems.append(f"{table}.{col} 多出的列")
        if g["fks"] != w["fks"]:
            problems.append(f"{table} 外键缺 {sorted(w['fks'] - g['fks'])}，多出 {sorted(g['fks'] - w['fks'])}")
        if g["uniques"] != w["uniques"]:
            problems.append(f"{table} 唯一约束应为 {sorted(w['uniques'])}，实际 {sorted(g['uniques'])}")
    assert not problems, "\n".join(problems)


def test_migrate_twice_is_harmless(empty_db):
    migrate(empty_db)
    first = actual(empty_db)
    migrate(empty_db)
    assert actual(empty_db) == first
