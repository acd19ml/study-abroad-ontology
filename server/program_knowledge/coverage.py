"""覆盖报告（模块设计 2.0 观测，Q-251）：一次同步之后，按学校统计取页结果、各要求项的结论、待核对原因。
只读：取页结果来自 page_store 的索引（scope 为学校编号），结论来自项目要求的出处与待核对项。
实网验收与日常同步用同一份报告。命令行：uv run python -m server.program_knowledge.coverage [--since ISO时间]"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime

import psycopg

from . import site


def report(db_url: str, since: datetime, schools: dict | None = None) -> dict:
    schools = site.load_schools() if schools is None else schools
    by_code = {cfg["code"]: name for name, cfg in schools.items()}
    out = defaultdict(lambda: {"pages": Counter(), "failed_pages": [], "programs": 0,
                               "items": defaultdict(lambda: {"有出处": 0, "待核对": 0}), "pending": Counter()})
    with psycopg.connect(db_url) as c:
        # 每个网址取这段时间内最后一次的结果
        for scope, url, outcome, detail in c.execute(
                "SELECT DISTINCT ON (url) scope, url, outcome, detail FROM site_snapshot WHERE fetched_at >= %s"
                " ORDER BY url, id DESC", (since,)):
            r = out[by_code.get(scope, scope)]
            r["pages"][outcome] += 1
            if outcome != "ok":
                r["failed_pages"].append((url, outcome, detail))
        for name, n in c.execute("SELECT s.school_name, count(*) FROM program p JOIN school s ON s.id = p.school_id"
                                 " GROUP BY s.school_name"):
            out[name]["programs"] = n
        for name, item, kind, n in c.execute(
                "SELECT s.school_name, x.item, x.kind, count(*) FROM ("  # 有出处而值为空：页面读到了，官网没写（Q-266）
                "  SELECT o.program_requirement_id, o.item, CASE WHEN to_jsonb(v) ? o.item AND to_jsonb(v) ->> o.item IS NULL"
                "    THEN '官网没写' ELSE '有出处' END AS kind"
                "  FROM requirement_item_source o JOIN program_requirement v ON v.id = o.program_requirement_id"
                "  UNION ALL SELECT program_requirement_id, item, '待核对' FROM pending_requirement_item) x"
                " JOIN program_requirement q ON q.id = x.program_requirement_id JOIN program p ON p.id = q.program_id"
                " JOIN school s ON s.id = p.school_id GROUP BY 1, 2, 3"):
            out[name]["items"][item][kind] = n
        for name, reason, n in c.execute(
                "SELECT s.school_name, x.reason, count(*) FROM pending_requirement_item x"
                " JOIN program_requirement q ON q.id = x.program_requirement_id JOIN program p ON p.id = q.program_id"
                " JOIN school s ON s.id = p.school_id GROUP BY 1, 2"):
            out[name]["pending"][reason] = n
    return {name: {**r, "pages": dict(r["pages"]), "failed_pages": sorted(r["failed_pages"]),
                   "items": {k: dict(v) for k, v in r["items"].items()}, "pending": dict(r["pending"])}
            for name, r in out.items()}


def main() -> None:
    import os
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--since", default="1970-01-01T00:00:00+00:00", help="只统计这之后的取页（ISO 时间，带时区）")
    args = ap.parse_args()
    db = os.environ.get("DATABASE_URL", "postgresql://apply:apply-local@127.0.0.1:54329/apply")
    print(json.dumps(report(db, datetime.fromisoformat(args.since)), ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
