"""在一次性本地 PostgreSQL 库上验收官网同步（模块设计 2.0，Q-251）：走生产同一条管线（只用 HTTP），
结果用同步自己产生的覆盖报告判定。项目根目录运行（先 docker compose up -d db）：

    uv run python -m scripts.audit_official_sync --output local-private/ticket12/live
    uv run python -m scripts.audit_official_sync --output local-private/ticket12/live --school hkbu --repeat

输出：coverage.json（覆盖报告与任务状态）、pending.tsv（待核对逐条）、data/site-snapshots/（页面快照）。
输出含官网整页，放在 local-private/ 下，不入库。--repeat 再同步一次，核对没有产生差异。
"""
import argparse
import csv
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql

from server import worker
from server.db.migrate import migrate
from server.main import create_app, login
from server.program_knowledge import coverage, site

ADMIN = "postgresql://apply:apply-local@127.0.0.1:54329/apply"
PENDING_COLS = ("school_name", "program_name", "season", "stream", "item", "reason", "source_page")


@contextmanager
def audit_database():
    name = f"sync_audit_{uuid4().hex}"
    ident = sql.Identifier(name)
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        url = f"{ADMIN.rsplit('/', 1)[0]}/{name}"
        try:
            migrate(url)
            yield url
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(ident))


def sync(client, db_url, app):
    began = datetime.now(timezone.utc)
    client.post("/api/programs/resync").raise_for_status()
    worker.drain(db_url, app.state.projection, app.state.registry, lambda: datetime.now(timezone.utc))
    with psycopg.connect(db_url) as conn:
        tasks = dict(conn.execute("SELECT status, count(*) FROM task WHERE created_at >= %s GROUP BY status", (began,)).fetchall())
    details = [client.get(f"/api/programs/{p['id']}").raise_for_status().json()
               for g in client.get("/api/programs").raise_for_status().json()["groups"]
               for s in g["schools"] for p in s["programs"]]
    return began, tasks, details


def pending_rows(details):
    for p in details:
        for req in p["requirements"]:
            for issue in req["pending"]:
                yield {**issue, "school_name": p.get("school_name"), "program_name": p["program_name"],
                       "season": req["season"], "stream": req["stream"],
                       "source_page": issue["source_page"] or (p["program_page"] or [None])[0]}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--school", action="append", help="只验收这些学校（学校编号，可重复），默认全部")
    cli.add_argument("--repeat", action="store_true", help="再同步一次，核对没有产生差异")
    args = cli.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    schools = {n: c for n, c in site.load_schools().items() if not args.school or c["code"] in args.school}
    with audit_database() as db_url:
        app = create_app(db_url, schools=schools, llm_client=None, ocr=None, data_dir=args.output / "data")
        client = login(TestClient(app), "consultant")
        began, tasks, details = sync(client, db_url, app)
        result = {"tasks": tasks, "schools": coverage.report(db_url, began, schools)}
        if args.repeat:
            began, tasks, again = sync(client, db_url, app)
            changed = [p["program_name"] for p in again for r in p["requirements"] if r["changes"]]
            result["repeat"] = {"tasks": tasks, "programs_with_changes": changed}
            details = again
    with (args.output / "pending.tsv").open("w", encoding="utf-8", newline="") as f:
        table = csv.DictWriter(f, fieldnames=PENDING_COLS, delimiter="\t", extrasaction="ignore")
        table.writeheader()
        table.writerows(pending_rows(details))
    (args.output / "coverage.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    brief = {n: {k: r[k] for k in ("programs", "pages", "pending")} for n, r in result["schools"].items()}
    print(json.dumps({"tasks": result["tasks"], "schools": brief, "repeat": result.get("repeat")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
