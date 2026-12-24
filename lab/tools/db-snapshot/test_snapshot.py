"""Run: python -m unittest discover -s lab/tools/db-snapshot. Uses a fake connection, no database."""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

import yaml

import snapshot as S

COLS = {"pg_proc": ["prokind", "propackageid"], "gs_package": ["pkgname", "pkgspecsrc", "pkgbodydeclsrc", "pkgbodyinitsrc"],
        "pg_job": ["job_id", "interval", "job_status", "dbname", "nspname", "start_date"], "pg_job_proc": ["job_id", "what"],
        "pg_roles": ["rolsuper", "rolsystemadmin"]}
DB = {"id": "DB-1", "app": "library", "environment": "测试", "host": "h", "port": 5432, "database": "d", "user": "u",
      "password_env": "X_PW", "schemas": ["lib"], "task_config": {"table": "lib.task", "columns": ["TASK_ID", "handler"]}}


class Fake:
    """Answers the tool's queries from data; an Exception as data is raised. Records every statement."""

    def __init__(self, **change):
        self.closed, self.seen, self.opened = 0, [], False
        self.data = {
            "FROM pg_catalog.pg_class c\n  JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid\n  WHERE n.nspname = 'pg_catalog'":
                [(t, c) for t, cs in COLS.items() for c in cs],
            "SELECT version()": [("openGauss 3.1.1", "d")], "has_schema_privilege": [("lib", True)], "pg_roles WHERE": [(False, False)],
            "has_table_privilege": [(0,)],
            "gs_package g": [(9, "lib", "shelf_pkg", "PACKAGE shelf_pkg", "PROCEDURE close_all IS\nv_pwd varchar(20) := 'abc123';\nBEGIN END", None)],
            "pg_proc p": [(1, "lib", "run_task", "task_id text", "p", 0), (2, "lib", "calc", "a int", "f", 0),
                          (3, "lib", "calc", "a text", "f", 0), (4, "lib", "close_all", "", "p", 9)],
            "pg_get_functiondef": lambda p: [(4, f"CREATE PROCEDURE body_{p[0]}")],
            "pg_job j": [(7, None, "lib", "interval '1 day'", None, None, "s", None, "call lib.run_task('001')"),
                         (8, None, "lib", "interval '1 hour'", None, None, "d", None, "call lib.old()")],
            "lower(n.nspname": [("lib", "task", "task_id"), ("lib", "task", "handler"), ("lib", "task", "note")],
            'FROM "lib"."task"': [("002", "b"), ("001", "a")], **change}

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def close(self):
        self.closed = 1

    def execute(self, sql, params=None):
        self.seen.append(sql)
        if sql.startswith("START"):
            assert sql == "START TRANSACTION READ ONLY" and not self.opened
            self.opened = True
        elif sql == "ROLLBACK":
            self.opened = False
        elif sql.startswith("SHOW"):
            self.rows = [("on",)]
        elif not sql.startswith("SET LOCAL statement_timeout"):
            assert self.opened, f"outside a read-only transaction: {sql}"
            assert sql.startswith("SELECT"), sql
            hit, = [v for k, v in self.data.items() if k in sql]
            if isinstance(hit, Exception):
                raise hit
            self.rows = hit(params) if callable(hit) else hit

    def fetchall(self):
        return list(self.rows)

    def fetchone(self):
        return self.rows[0]


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def go(self, conn=None, enabled=True, code=0, **change):
        cfg = {"enabled": enabled, "databases": [{**copy.deepcopy(DB), **change}]}
        p = self.root / "c.yaml"
        p.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")

        def connector(d):
            if isinstance(conn, Exception):
                raise conn
            return conn or Fake()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            got = S.fetch(p, self.root / "out", [], connector)
        self.assertEqual(got, code, buf.getvalue())
        return buf.getvalue()

    def snap(self):
        d, = [p for p in (self.root / "out").iterdir() if p.is_dir()]
        return d, yaml.safe_load((d / "manifest.yaml").read_text(encoding="utf-8"))

    def test_complete(self):
        conn = Fake()
        self.go(conn)
        d, m = self.snap()
        self.assertEqual(m["capabilities"], {"source": "完成", "task_config": "完成", "run_summary": "未开启"})
        self.assertEqual(len(list(d.glob("source/lib/calc~*.sql"))), 2)  # overloads kept apart
        self.assertIn("body_1", (d / "source/lib/run_task.sql").read_text(encoding="utf-8"))
        self.assertEqual((d / "task_config.csv").read_text(encoding="utf-8"), "TASK_ID,handler\n001,a\n002,b\n")
        jobs = (d / "jobs.csv").read_text(encoding="utf-8")
        self.assertIn("7,,lib,interval '1 day',,,true,call lib.run_task('001')", jobs)
        self.assertIn("8,,lib,interval '1 hour',,,false,", jobs)
        body = (d / "source/lib/shelf_pkg.body.sql").read_text(encoding="utf-8")
        self.assertNotIn("abc123", body)
        self.assertEqual(m["redactions"], [{"file": "source/lib/shelf_pkg.body.sql", "line": 2, "kind": "口令"}])
        self.assertFalse(conn.opened)
        self.assertEqual(conn.closed, 1)
        self.assertNotIn("DB-1-", "".join(p.name for p in (self.root / "out").glob(".writing*")))

    def test_same_content_same_snapshot(self):
        self.go()
        self.go(Fake(**{'FROM "lib"."task"': [("001", "a"), ("002", "b")]}))  # only the row order differs
        self.snap()
        self.assertEqual(len((self.root / "out/runs.jsonl").read_text(encoding="utf-8").splitlines()), 2)
        self.go(Fake(**{'FROM "lib"."task"': [("001", "changed")]}))
        self.assertEqual(len([p for p in (self.root / "out").iterdir() if p.is_dir()]), 2)

    def test_find(self):
        self.go()
        d, _ = self.snap()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(S.find(d, ["SHELF_PKG.close_all", "lib.run_task"]), 0)
            self.assertEqual(S.find(d, ["other"]), 2)
        self.assertIn("source/lib/shelf_pkg.body.sql", buf.getvalue())
        self.assertIn("other\t没有取到", buf.getvalue())

    def test_not_enabled(self):
        self.assertIn("未启用", self.go(enabled=False))
        self.assertEqual(S.fetch(self.root / "none.yaml", self.root / "out", []), 0)

    def test_connection_failure_is_not_disabled(self):
        out = self.go(RuntimeError("timeout"), code=3)
        self.assertIn("已启用，但没有取到：timeout", out)
        self.assertFalse((self.root / "out").exists())

    def test_partial(self):
        def one_fails(p):
            if p[0] == 2:
                raise RuntimeError("permission denied")
            return [("x",)]
        out = self.go(Fake(**{"pg_get_functiondef": one_fails, "pg_job j": RuntimeError("denied for pg_job"), "has_table_privilege": [(3,)]}), code=2)
        _, m = self.snap()
        self.assertEqual(m["capabilities"]["source"], "有缺口")
        self.assertEqual(m["capabilities"]["task_config"], "完成")
        self.assertEqual({g["what"] for g in m["gaps"]}, {"lib.calc(a int)", "库内定时作业"})
        self.assertEqual(m["counts"]["函数"], 1)
        self.assertIn("3 张表有写权限", out)

    def test_row_limit_is_reported(self):
        self.go(code=2, max_rows=1)
        self.assertIn("超过 1 行", json.dumps(self.snap()[1]["gaps"], ensure_ascii=False))

    def test_config_is_refused(self):
        def bad(text, **change):
            with self.assertRaisesRegex(S.ConfigError, text):
                self.go(**change)
        bad("密码不能写进配置", password="x")
        bad("不支持 \\*", task_config={"table": "lib.task", "columns": ["*"]})
        bad("个人信息", task_config={"table": "lib.task", "columns": ["user_phone"]})
        bad("列名不合法", task_config={"table": "lib.task", "columns": ["a; drop table x"]})
        bad("尚未实现", capabilities={"run_summary": True})
        bad("schema 名不合法", schemas=["a'b"])

    def test_missing_column_fails_only_that_capability(self):
        self.go(code=2, task_config={"table": "lib.task", "columns": ["nope"]})
        self.assertEqual(self.snap()[1]["capabilities"], {"source": "完成", "task_config": "失败", "run_summary": "未开启"})

    def test_masks(self):
        s = S.Snapshot()
        for text, secret in [("p_password => 'Ab#1'", "Ab#1"), ("'host=x password=Zz9 port=1'", "Zz9"), ("http://u:p4ss@h/x", "p4ss"),
                             ("identified by Qq1;", "Qq1"), ("电话13812345678。", "13812345678"), ("a.b@example.com", "a.b@"),
                             ("地址10.1.2.3:80", "10.1.2.3"), ("{\"token\": \"t0k\"}", "t0k")]:
            self.assertNotIn(secret, s.mask("f", 1, text), text)
        keep = "IF v_status = 'OPEN' AND days > 30 AND amount = 10.25 THEN"
        self.assertEqual(s.mask("f", 1, keep), keep)

    def test_output_inside_git_must_be_ignored(self):
        import subprocess
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        with self.assertRaisesRegex(S.ConfigError, "没有被忽略"):
            self.go()
        (self.root / ".gitignore").write_text("*\n")
        self.go()


if __name__ == "__main__":
    unittest.main()
