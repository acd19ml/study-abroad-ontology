#!/usr/bin/env python3
"""Take a read-only snapshot of an openGauss database for the job skills. See README.md.

Commands:
  fetch --config FILE --out DIR [--db DB-1 ...]   write DIR/<编号>-<指纹>/ for every configured database
                                                  exit 0 完整或未启用, 2 有缺口, 3 有数据库没取到, 1 配置有误
  find  --snapshot DIR NAME [NAME ...]            look up 过程, 包.过程 or schema.包.过程; exit 2 when any is missing
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import yaml

DB_KEYS = {"id", "app", "environment", "host", "port", "database", "user", "password_env", "schemas", "capabilities",
           "task_config", "run_summary", "sslmode", "timeout_seconds", "max_rows"}
REQUIRED = ("id", "app", "environment", "host", "port", "database", "user", "password_env")
CAPABILITIES = {"source": True, "task_config": True, "run_summary": False}
IDENT = re.compile(r"[A-Za-z_][\w$#]*")
FORBIDDEN_COLUMN = re.compile(r"(?i)passw|pwd|secret|token|phone|mobile|e?mail|id_?card|(created|updated?)_by$")

CATALOG_COLUMNS = """SELECT c.relname, a.attname FROM pg_catalog.pg_class c
  JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
  WHERE n.nspname = 'pg_catalog' AND c.relname IN ('pg_proc', 'gs_package', 'pg_job', 'pg_job_proc', 'pg_roles')
  AND a.attnum > 0 AND NOT a.attisdropped"""
SESSION = "SELECT version(), current_database()"
SCHEMAS = """SELECT n.nspname, has_schema_privilege(n.oid, 'USAGE') FROM pg_catalog.pg_namespace n
  WHERE n.nspname::text = ANY(%s)"""
WRITABLE = """SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%%'
  AND has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE')"""
DEFINITION = "SELECT * FROM pg_catalog.pg_get_functiondef(%s)"
TABLE_COLUMNS = """SELECT n.nspname, c.relname, a.attname FROM pg_catalog.pg_class c
  JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
  WHERE lower(n.nspname::text) = lower(%s) AND lower(c.relname::text) = lower(%s) AND a.attnum > 0 AND NOT a.attisdropped"""

MASKS = [  # (kind, pattern); group "v" is replaced. Rules can miss: README asks for a manual look on first use.
    ("口令", r"(?i)\w*(?:passw|pwd|secret|token|access_?key|密码|口令)\w*[^'\n;]{0,40}?(?::=|=>|=|:|\bdefault\b)\s*'(?P<v>[^'\n]+)'"),
    ("口令", r"(?i)\"\w*(?:passw|pwd|secret|token|access_?key)\w*\"\s*:\s*\"(?P<v>[^\"\n]+)\""),
    ("口令", r"(?i)(?:password|passwd|pwd|secret|token)=(?P<v>[^\s;&'\"|)]+)"),
    ("口令", r"(?i)identified\s+by\s+(?P<v>\S+?)(?=[\s;]|$)"),
    ("口令", r"(?i)(?:bearer|basic)\s+(?P<v>[A-Za-z0-9+/=._-]{16,})"),
    ("口令", r"://[^\s/:@']+:(?P<v>[^\s/@']+)@"),
    ("邮箱", r"(?P<v>[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)"),
    ("证件号", r"(?<!\d)(?P<v>[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:[0-2]\d|3[01])\d{3}[\dXx])(?!\d)"),
    ("手机号", r"(?<!\d)(?P<v>1[3-9]\d{9})(?!\d)"),
    ("地址", r"(?<![\d.])(?P<v>(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d))(?![\d.])"),
]
MASKS = [(kind, re.compile(p)) for kind, p in MASKS]


class ConfigError(Exception):
    pass


# ---------- configuration ----------

def load_config(path: Path) -> dict | None:
    """None means the connection is not configured or switched off; that is a normal way to run."""
    if not path.exists():
        return None
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(cfg, dict) or not isinstance(cfg.get("enabled", False), bool):
        raise ConfigError("enabled 只能是 true 或 false")
    if not cfg.get("enabled"):
        return None
    if set(cfg) - {"enabled", "databases"}:
        raise ConfigError(f"不认识的配置项：{sorted(set(cfg) - {'enabled', 'databases'})}")
    dbs = cfg.get("databases") or []
    if not dbs:
        raise ConfigError("已启用，但 databases 为空")
    for d in dbs:
        check_db(d)
    if len({d["id"] for d in dbs}) != len(dbs):
        raise ConfigError("数据库编号重复")
    return cfg


def check_db(d: dict) -> None:
    who = d.get("id") or "未编号的数据库"
    extra = set(d) - DB_KEYS
    if any(re.search(r"(?i)passw|pwd", k) for k in extra):
        raise ConfigError(f"{who}：密码不能写进配置，用 password_env 写环境变量名")
    if extra:
        raise ConfigError(f"{who}：不认识的配置项 {sorted(extra)}")
    for k in REQUIRED:
        if not d.get(k):
            raise ConfigError(f"{who} 缺少 {k}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", str(d["id"])):
        raise ConfigError(f"{who}：编号只能用字母、数字、横线和下划线")
    if not IDENT.fullmatch(str(d["password_env"])):
        raise ConfigError(f"{who}：password_env 须是环境变量名")
    for k, default in (("timeout_seconds", 30), ("max_rows", 20000)):
        d.setdefault(k, default)
        if type(d[k]) is not int or d[k] <= 0:
            raise ConfigError(f"{who}：{k} 须是正整数")
    caps = d.get("capabilities") or {}
    if set(caps) - set(CAPABILITIES) or not all(isinstance(v, bool) for v in caps.values()):
        raise ConfigError(f"{who}：capabilities 只能是 {list(CAPABILITIES)}，取值 true 或 false")
    d["capabilities"] = caps = {**CAPABILITIES, **caps}
    if caps["run_summary"]:
        raise ConfigError(f"{who}：run_summary 尚未实现，请设为 false")
    if caps["source"]:
        if not isinstance(d.get("schemas"), list) or not d["schemas"]:
            raise ConfigError(f"{who}：取过程源码须写明 schemas")
        for s in d["schemas"]:
            if not IDENT.fullmatch(str(s)):
                raise ConfigError(f"{who}：schema 名不合法：{s}")
    if caps["task_config"]:
        t = d.get("task_config") or {}
        parts = str(t.get("table") or "").split(".")
        if len(parts) != 2 or not all(IDENT.fullmatch(p) for p in parts):
            raise ConfigError(f"{who}：task_config.table 须写成 schema.表名；不需要时把该能力设为 false")
        cols = t.get("columns")
        if not isinstance(cols, list) or not cols:
            raise ConfigError(f"{who}：task_config.columns 须逐个列出允许读取的列")
        for c in cols:
            if not IDENT.fullmatch(str(c)):
                raise ConfigError(f"{who}：列名不合法：{c}（不支持 * 和表达式）")
            if FORBIDDEN_COLUMN.search(c):
                raise ConfigError(f"{who}：列 {c} 可能含密码或个人信息，不允许读取")


def refuse_git(path: Path, what: str) -> None:
    """Company code and connection details must not end up in a commit."""
    path = path.resolve()
    base = path if path.is_dir() else path.parent
    while not base.exists():
        base = base.parent
    try:
        r = subprocess.run(["git", "-C", str(base), "check-ignore", "-q", str(path)], capture_output=True)
    except FileNotFoundError:
        return
    if r.returncode == 1:
        raise ConfigError(f"{what} {path} 在 Git 仓库中且没有被忽略，请换位置或先加入 .gitignore")


# ---------- database ----------

def connect(d: dict):
    try:
        import psycopg2
    except ImportError:
        raise RuntimeError("没有安装 psycopg2；openGauss 默认的 sha256 认证须用 openGauss 官方提供的 psycopg2") from None
    password = os.environ.get(d["password_env"])
    if not password:
        raise RuntimeError(f"环境变量 {d['password_env']} 没有设置")
    extra = {"sslmode": d["sslmode"]} if d.get("sslmode") else {}
    try:
        conn = psycopg2.connect(host=d["host"], port=d["port"], dbname=d["database"], user=d["user"], password=password,
                                connect_timeout=10, client_encoding="UTF8", **extra)
        conn.autocommit = True  # transactions are opened explicitly, see Reader
        return conn
    except Exception as e:
        raise RuntimeError(one_line(e).replace(password, "【已遮盖】")) from None


def one_line(e) -> str:
    return re.sub(r"\s+", " ", str(e)).strip()[:300] or type(e).__name__


class Reader:
    """Runs the fixed queries, each group inside its own explicit read-only transaction."""

    def __init__(self, conn, timeout: int, max_rows: int):
        self.conn, self.timeout, self.max_rows, self.log = conn, timeout, max_rows, []

    def begin(self, cur) -> None:
        cur.execute("START TRANSACTION READ ONLY")
        cur.execute(f"SET LOCAL statement_timeout = {int(self.timeout) * 1000}")
        cur.execute("SHOW transaction_read_only")
        if cur.fetchone()[0] != "on":
            raise RuntimeError("事务不是只读的，已停止")

    def rollback(self, cur) -> None:
        try:
            cur.execute("ROLLBACK")
        except Exception:
            pass  # connection lost; the next query reports it

    def query(self, name: str, sql: str, params=None) -> tuple[list, bool]:
        """Rows, and whether the row limit cut the result."""
        start = time.monotonic()
        with self.conn.cursor() as cur:
            try:
                self.begin(cur)
                cur.execute(f"{sql} LIMIT {self.max_rows + 1}", params)
                rows = cur.fetchall()
            finally:
                self.rollback(cur)
        self.log.append({"query": name, "sql": re.sub(r"\s+", " ", sql), "rows": min(len(rows), self.max_rows),
                         "seconds": round(time.monotonic() - start, 2)})
        return rows[:self.max_rows], len(rows) > self.max_rows

    def definitions(self, oids: list[int]) -> dict:
        """oid -> definition text or the exception. One failure must not lose the others."""
        out, start = {}, time.monotonic()
        with self.conn.cursor() as cur:
            opened = False
            for oid in oids:
                try:
                    if not opened:
                        self.begin(cur)
                        opened = True
                    cur.execute(DEFINITION, (oid,))
                    row = cur.fetchone()
                    out[oid] = row[-1] if row else None  # openGauss returns (headerlines, definition)
                except Exception as e:
                    out[oid] = e
                    self.rollback(cur)
                    opened = False
                    if getattr(self.conn, "closed", 0):
                        out.update({o: e for o in oids if o not in out})
                        break
            self.rollback(cur)
        self.log.append({"query": "过程定义", "sql": DEFINITION, "rows": sum(isinstance(v, str) for v in out.values()),
                         "seconds": round(time.monotonic() - start, 2)})
        return out


# ---------- snapshot ----------

class Snapshot:
    def __init__(self):
        self.files: dict[str, str] = {}
        self.objects, self.gaps, self.redactions, self.warnings = [], [], [], []

    def gap(self, capability: str, what: str, why: str) -> None:
        self.gaps.append({"capability": capability, "what": what, "why": why})

    def mask(self, where: str, line: int, text: str) -> str:
        for kind, pattern in MASKS:
            def repl(m):
                if "【已遮盖" in m["v"]:
                    return m[0]
                self.redactions.append({"file": where, "line": line, "kind": kind})
                a, b = m.start("v") - m.start(), m.end("v") - m.start()
                return f"{m[0][:a]}【已遮盖:{kind}】{m[0][b:]}"
            text = pattern.sub(repl, text)
        return text

    def add_text(self, path: str, text: str) -> None:
        lines = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n").split("\n")
        self.files[path] = "\n".join(self.mask(path, n, x) for n, x in enumerate(lines, 1)) + "\n"

    def add_csv(self, path: str, header: list[str], rows: list) -> None:
        """Line numbers in redactions are record numbers, with the header as line 1."""
        text_rows = sorted(["" if v is None else str(v) for v in r] for r in rows)
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(header)
        w.writerows([self.mask(path, n, v) for v in r] for n, r in enumerate(text_rows, 2))
        self.files[path] = buf.getvalue()


def safe(name: str) -> str:
    return re.sub(r"[^\w$#-]", "_", name)


def fetch_source(r: Reader, d: dict, cols: dict, snap: Snapshot) -> None:
    wanted = [str(s) for s in d["schemas"]]
    rows, _ = r.query("schema", SCHEMAS, (sorted({*wanted, *(s.lower() for s in wanted)}),))
    usable = {n: ok for n, ok in rows}
    schemas = []
    for s in wanted:
        real = s if s in usable else s.lower()
        if real not in usable:
            snap.gap("source", f"schema {s}", "不存在")
            continue
        if not usable[real]:
            snap.gap("source", f"schema {real}", "账号没有 USAGE 权限，可能读不全")
        schemas.append(real)
    if not schemas:
        return
    packages = {}
    if {"pkgname", "pkgspecsrc", "pkgbodydeclsrc"} <= cols.get("gs_package", set()):
        init = "g.pkgbodyinitsrc" if "pkgbodyinitsrc" in cols["gs_package"] else "NULL"
        try:
            rows, cut = r.query("包源码", f"""SELECT g.oid, n.nspname, g.pkgname, g.pkgspecsrc, g.pkgbodydeclsrc, {init}
  FROM pg_catalog.gs_package g JOIN pg_catalog.pg_namespace n ON n.oid = g.pkgnamespace WHERE n.nspname::text = ANY(%s)""", (schemas,))
            if cut:
                snap.gap("source", "包", f"超过 {r.max_rows} 行，没有取完")
            taken = Counter(f"{s}.{n}".lower() for _, s, n, *_ in rows)
            for oid, schema, name, spec, body, start in sorted(rows, key=lambda x: (x[1], x[2])):
                same = taken[f"{schema}.{name}".lower()] > 1
                base = f"source/{safe(schema)}/{safe(name)}" + (f"~{short(name)}" if same else "")
                packages[oid] = (schema, name, f"{base}.body.sql" if body else None)
                for part, text, label in (("spec", spec, "包头"), ("body", body, "包体"), ("init", start, "包初始化")):
                    if text and text.strip():
                        snap.add_text(f"{base}.{part}.sql", text)
                        snap.objects.append({"kind": label, "name": f"{schema}.{name}", "file": f"{base}.{part}.sql"})
                    elif part != "init":
                        snap.gap("source", f"{schema}.{name} 的{label}", "内容为空：可能本来就没有，也可能账号看不到")
        except Exception as e:
            snap.gap("source", "包", one_line(e))
    else:
        snap.gap("source", "包", "这个版本没有可识别的 GS_PACKAGE，包内过程的源码没有取到")

    pc = cols.get("pg_proc", set())
    package = "p.propackageid" if "propackageid" in pc else "0"
    kind = "p.prokind" if "prokind" in pc else "'?'"
    real = "p.prokind IN ('f', 'p')" if "prokind" in pc else "NOT p.proisagg" if "proisagg" in pc else "true"
    rows, cut = r.query("过程目录", f"""SELECT p.oid, n.nspname, p.proname, pg_get_function_identity_arguments(p.oid), {kind}, {package}
  FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
  WHERE n.nspname::text = ANY(%s) AND {real}""", (schemas,))
    if cut:
        snap.gap("source", "过程", f"超过 {r.max_rows} 行，没有取完")
    rows = sorted(rows, key=lambda x: (x[1], x[2], x[3] or ""))
    alone = [x for x in rows if not x[5]]
    for _, schema, name, args, _, pkg in rows:
        if pkg:
            s, p, file = packages.get(pkg, (schema, "未知包", None))
            snap.objects.append({"kind": "包内过程", "name": f"{s}.{p}.{name}", "args": args or "", "file": file})
    texts = r.definitions([x[0] for x in alone])
    taken = Counter(f"{x[1]}.{x[2]}".lower() for x in alone)
    for oid, schema, name, args, k, _ in alone:
        text, full = texts[oid], f"{schema}.{name}"
        if not isinstance(text, str) or not text.strip():
            snap.gap("source", f"{full}({args or ''})", one_line(text) if isinstance(text, Exception) else "没有返回定义，可能没有权限")
            continue
        overloaded = taken[full.lower()] > 1
        path = f"source/{safe(schema)}/{safe(name)}" + (f"~{short(f'{name}({args})')}" if overloaded else "") + ".sql"
        snap.add_text(path, text)
        snap.objects.append({"kind": {"p": "过程", "f": "函数"}.get(k, "过程或函数"), "name": full, "args": args or "", "file": path})
    for s in schemas:
        if not any(x[1] == s for x in rows) and not any(p[0] == s for p in packages.values()):
            snap.gap("source", f"schema {s}", "没有读到任何过程或包：可能本来就没有，也可能账号看不到")


def short(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:8]


def fetch_jobs(r: Reader, cols: dict, snap: Snapshot) -> None:
    jc, pc = cols.get("pg_job", set()), cols.get("pg_job_proc", set())
    if not {"job_id", "interval", "job_status", "dbname"} <= jc or not {"job_id", "what"} <= pc:
        snap.gap("source", "库内定时作业", "这个版本没有可识别的 PG_JOB、PG_JOB_PROC")
        return
    col = lambda c: f'j."{c}"' if c in jc else "NULL"
    rows, cut = r.query("库内定时作业", f"""SELECT j.job_id, {col('job_name')}, {col('nspname')}, j."interval", {col('start_date')},
  {col('end_date')}, j.job_status, {col('enable')}, p.what
  FROM pg_catalog.pg_job j LEFT JOIN pg_catalog.pg_job_proc p ON p.job_id = j.job_id WHERE j.dbname = current_database()""")
    if cut:
        snap.gap("source", "库内定时作业", f"超过 {r.max_rows} 行，没有取完")
    out = []
    for job, name, schema, interval, start, end, status, enable, what in rows:
        status = status.decode() if isinstance(status, bytes) else status
        # r, s and f only tell how the last run went, so they are not kept: they would change the fingerprint every day
        out.append([job, name, schema, interval, start, end, "false" if status == "d" or enable is False else "true", what])
        if not what:
            snap.gap("source", f"库内定时作业 {job}", "读不到它执行的语句")
    snap.add_csv("jobs.csv", ["job_id", "job_name", "schema", "interval", "start_date", "end_date", "enabled", "what"], out)


def fetch_task_config(r: Reader, d: dict, snap: Snapshot) -> None:
    schema, name = d["task_config"]["table"].split(".")
    rows, _ = r.query("任务配置表的列", TABLE_COLUMNS, (schema, name))
    tables = {(s, t) for s, t, _ in rows}
    if len(tables) != 1:
        raise RuntimeError(f"找不到表 {schema}.{name}，或账号看不到" if not tables else f"大小写不同的同名表有 {len(tables)} 张，无法确定")
    (schema, name), have = tables.pop(), {}
    for _, _, c in rows:
        have.setdefault(c.lower(), []).append(c)
    cols = [c if c in have.get(c.lower(), []) else (have.get(c.lower()) or [None])[0] for c in d["task_config"]["columns"]]
    missing = [c for c, x in zip(d["task_config"]["columns"], cols) if x is None]
    if missing:
        raise RuntimeError(f"表中没有这些列：{missing}")
    quoted = ", ".join(f'"{c}"' for c in cols)
    rows, cut = r.query("任务配置", f'SELECT {quoted} FROM "{schema}"."{name}"')
    if cut:
        snap.gap("task_config", f"{schema}.{name}", f"超过 {r.max_rows} 行，没有取完")
    if not rows:
        snap.gap("task_config", f"{schema}.{name}", "没有读到任何行：可能是空表，也可能有行级权限")
    snap.add_csv("task_config.csv", d["task_config"]["columns"], rows)


def check_rights(r: Reader, cols: dict, snap: Snapshot) -> None:
    try:
        flags = [c for c in ("rolsuper", "rolsystemadmin") if c in cols.get("pg_roles", set())]
        if flags:
            rows, _ = r.query("账号角色", f"SELECT {', '.join(flags)} FROM pg_catalog.pg_roles WHERE rolname = current_user")
            if rows and any(rows[0]):
                snap.warnings.append("账号是管理员，请换成只有读取权限的专用账号")
        rows, _ = r.query("写权限", WRITABLE)
        if rows[0][0]:
            snap.warnings.append(f"账号对 {rows[0][0]} 张表有写权限，请换成只有读取权限的专用账号")
    except Exception as e:
        snap.warnings.append(f"没有查清账号是否有写权限：{one_line(e)}")


def fetch_db(d: dict, conn) -> tuple[Snapshot, dict, list]:
    r, snap = Reader(conn, d["timeout_seconds"], d["max_rows"]), Snapshot()
    (version, database), = r.query("版本", SESSION)[0]
    cols: dict[str, set] = {}
    for table, column in r.query("系统表的列", CATALOG_COLUMNS)[0]:
        cols.setdefault(table, set()).add(column)
    check_rights(r, cols, snap)
    caps, status = d["capabilities"], {}
    steps = {"source": (lambda: fetch_source(r, d, cols, snap), lambda: fetch_jobs(r, cols, snap)),
             "task_config": (lambda: fetch_task_config(r, d, snap),)}
    for name, parts in steps.items():
        if not caps[name]:
            status[name] = "未开启"
            continue
        failed = 0
        for part in parts:
            try:
                part()
            except Exception as e:
                failed += 1
                snap.gap(name, "库内定时作业" if part is steps["source"][1] else "过程源码" if name == "source" else "任务配置表", one_line(e))
        status[name] = "失败" if failed == len(parts) else "有缺口" if any(g["capability"] == name for g in snap.gaps) else "完成"
    status["run_summary"] = "未开启"
    manifest = {"id": d["id"], "app": d["app"], "environment": d["environment"], "database": database, "version": version,
                "schemas": d.get("schemas") or [], "capabilities": status,
                "counts": dict(Counter(o["kind"] for o in snap.objects)), "warnings": snap.warnings, "gaps": snap.gaps,
                "redactions": sorted(snap.redactions, key=lambda x: (x["file"], x["line"], x["kind"])), "objects": snap.objects}
    return snap, manifest, r.log


def save(out: Path, snap: Snapshot, manifest: dict, log: list) -> Path:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    body = json.dumps([manifest, snap.files], ensure_ascii=False, sort_keys=True)
    fp = hashlib.sha1(body.encode()).hexdigest()[:12]
    target = out / f"{manifest['id']}-{fp}"
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not target.exists():
        tmp = out / f".writing-{manifest['id']}-{os.getpid()}"
        try:
            for path, text in {**snap.files, "manifest.yaml": yaml.safe_dump({"fingerprint": fp, "fetched_at": now, **manifest},
                                                                          allow_unicode=True, sort_keys=False)}.items():
                p = tmp / path
                p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                p.write_text(text, encoding="utf-8")
            os.replace(tmp, target)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    with (out / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now, "id": manifest["id"], "snapshot": target.name, "queries": log}, ensure_ascii=False) + "\n")
    return target


def fetch(config: Path, out: Path, only: list[str], connector=connect) -> int:
    cfg = load_config(config)
    if cfg is None:
        print("数据库连接未启用，跳过。两个 skill 照常运行，走存储过程的任务标为部分完成。")
        return 0
    refuse_git(config, "配置文件")
    refuse_git(out / "x", "快照目录")
    unknown = set(only) - {d["id"] for d in cfg["databases"]}
    if unknown:
        raise ConfigError(f"配置中没有 {sorted(unknown)}")
    code = 0
    for d in cfg["databases"]:
        if only and d["id"] not in only:
            continue
        conn = None
        try:
            conn = connector(d)
            snap, manifest, log = fetch_db(d, conn)
        except Exception as e:
            print(f"{d['id']}：已启用，但没有取到：{one_line(e)}")
            code = 3
            continue
        finally:
            if conn is not None:
                conn.close()
        target = save(out, snap, manifest, log)
        print(f"{d['id']}：{target}")
        print("  " + "，".join(f"{k} {v}" for k, v in manifest["capabilities"].items()) + "；" + "，".join(f"{k} {v}" for k, v in manifest["counts"].items()))
        for w in manifest["warnings"]:
            print(f"  警告：{w}")
        for g in manifest["gaps"][:20]:
            print(f"  缺口：{g['what']}：{g['why']}")
        if len(manifest["gaps"]) > 20:
            print(f"  …共 {len(manifest['gaps'])} 个缺口，见 manifest.yaml")
        if manifest["redactions"]:
            print(f"  遮盖 {len(manifest['redactions'])} 处，位置见 manifest.yaml；规则可能有遗漏，首次使用请抽看")
        if manifest["gaps"]:
            code = max(code, 2)
    return code


def find(snapshot: Path, names: list[str]) -> int:
    objects = yaml.safe_load((snapshot / "manifest.yaml").read_text(encoding="utf-8"))["objects"]
    code = 0
    for name in names:
        parts = name.lower().split(".")
        got = [o for o in objects if o["name"].lower().split(".")[-len(parts):] == parts]
        if not got:
            code = 2
            print(f"{name}\t没有取到")
        for o in got:
            print(f"{name}\t{o['kind']}\t{o['name']}" + (f"({o['args']})" if "args" in o else "") + f"\t{o['file'] or '源码没有取到'}")
            code = code if o["file"] else 2
    return code


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--config", type=Path, required=True)
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--db", nargs="*", default=[])
    q = sub.add_parser("find")
    q.add_argument("--snapshot", type=Path, required=True)
    q.add_argument("names", nargs="+")
    a = ap.parse_args()
    try:
        sys.exit(fetch(a.config, a.out, a.db) if a.cmd == "fetch" else find(a.snapshot, a.names))
    except (ConfigError, yaml.YAMLError) as e:
        print(f"配置有误：{e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
