"""外部页面快照（平台，运行层观测数据）：每次取页的结果记一条索引，页面落在数据盘，内容不变的复用上次的文件。
scope 由调用方给出，用于分目录和统计。用独立的自动提交连接写索引：取页不在业务事务里，任务回滚也留下记录。
使用方：program_knowledge 的官网采集（模块设计 2.0 第 ③ 步，Q-251）。"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

import psycopg

ROOT = "site-snapshots"


class Store:
    def __init__(self, data_dir: Path, db_url: str, clock=None):
        self.data_dir, self.db_url = Path(data_dir), db_url
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def record(self, scope: str, url: str, outcome: str, html: str | None = None, detail: str | None = None) -> None:
        now, digest, rel = self.clock(), None, None
        with psycopg.connect(self.db_url, autocommit=True) as c:
            if html is not None:
                digest = hashlib.sha256(html.encode()).hexdigest()
                same = c.execute("SELECT path FROM site_snapshot WHERE url = %s AND sha256 = %s AND path IS NOT NULL"
                                 " ORDER BY id DESC LIMIT 1", (url, digest)).fetchone()
                if same:
                    rel = same[0]
                else:
                    key = hashlib.sha256(url.encode()).hexdigest()[:16]
                    rel = f"{ROOT}/{scope}/{now.date().isoformat()}/{key}-{digest[:12]}.html"
                    path = self.data_dir / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(html, encoding="utf-8")
            c.execute("INSERT INTO site_snapshot (url, scope, fetched_at, outcome, detail, sha256, path)"
                      " VALUES (%s, %s, %s, %s, %s, %s, %s)", (url, scope, now, outcome, detail, digest, rel))

    def history(self, url: str) -> list[dict]:
        with psycopg.connect(self.db_url) as c:
            cur = c.execute("SELECT url, scope, fetched_at, outcome, detail, sha256, path FROM site_snapshot"
                            " WHERE url = %s ORDER BY id", (url,))
            cols = [d.name for d in cur.description or ()]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
