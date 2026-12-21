"""在一次性本地 PostgreSQL 库验收官网同步。项目根目录运行：

    uv run --with playwright python -m scripts.audit_official_sync pilot --output local-private/ticket12
    uv run --with playwright python -m scripts.audit_official_sync full --output local-private/ticket12

默认使用 Chromium。首次使用可运行 uv run --with playwright playwright install chromium。
本机已有 Chrome 时可加 --channel chrome。先启动 docker compose up -d db。
"""
import argparse
import csv
import json
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import sync_playwright
from psycopg import sql

from server import worker
from server.db.migrate import migrate
from server.main import create_app, login
from server.program_knowledge import fetch, site

ADMIN = "postgresql://apply:apply-local@127.0.0.1:54329/apply"
COURSE_PAGES = frozenset(f"https://www.math.hkbu.edu.hk/{path}/course-offerings" for path in ("mfin", "orbs"))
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


def rendered_page(browser, url):
    page = browser.new_page(accept_downloads=False)
    try:
        response = page.goto(url, wait_until="commit", timeout=30_000)
        if response is None or not response.ok or page.url != url:
            raise RuntimeError(f"课程页返回异常（{response.status if response else '无响应'}）")
        page.wait_for_function("""() => Array.from(document.querySelectorAll('main table')).some(table =>
            table.rows.length > 3 && table.innerText.includes('Core Courses') && table.innerText.includes('Elective Courses'))
        """, timeout=45_000)
        if page.url != url:
            raise RuntimeError("课程页跳离已配置的网址")
        return page.content()
    finally:
        page.context.close()


def read_course_table(browser, url):
    for attempt in range(2):
        try:
            return rendered_page(browser, url)
        except BrowserTimeout:
            if attempt:
                raise
            print(f"课程页加载超时，重试一次 · {url}", flush=True)


class LivePages:
    """单次同步内复用公共页面和项目页的响应，下次同步重新请求。"""

    def __init__(self, browser):
        self.browser = browser
        self.responses = {}
        self.requests = {}

    def __call__(self, url):
        if url not in self.responses:
            method = "browser" if url in COURSE_PAGES else "http"
            try:
                result = read_course_table(self.browser, url) if method == "browser" else fetch.get(url)
                error = None
            except Exception as exc:
                result = exc
                error = str(exc)
            self.responses[url] = result
            self.requests[url] = {"method": method, "error": error}
            if error or method == "browser" or len(self.requests) % 10 == 0:
                print(f"已访问 {len(self.requests)} 个页面 · {method} · {url} · {error or '已返回'}", flush=True)
        result = self.responses[url]
        if isinstance(result, Exception):
            raise result
        return result


def sync(client, db_url, app, schools, pages):
    pages.responses.clear()
    pages.requests.clear()
    began = datetime.now(timezone.utc)
    client.post("/api/programs/resync").raise_for_status()
    worker.drain(db_url, app.state.projection, app.state.registry, lambda: datetime.now(timezone.utc))
    programs = {name: [] for name in schools}
    response = client.get("/api/programs").raise_for_status().json()
    for group in response["groups"]:
        for school in group["schools"]:
            programs[school["school_name"]] = [client.get(f"/api/programs/{p['id']}").raise_for_status().json()
                                               for p in school["programs"]]
    with psycopg.connect(db_url) as conn:
        tasks = dict(conn.execute("SELECT status, count(*) FROM task WHERE created_at >= %s GROUP BY status", (began,)).fetchall())
    return programs, tasks


def summarize(schools, programs, pages, tasks):
    pending_rows = []
    summary = {}
    for name, config in schools.items():
        try:
            catalog = site.list_programs(config, pages)
        except Exception as exc:
            catalog, catalog_error = {}, str(exc)
        else:
            catalog_error = None
        details = programs[name]
        imported = {url for p in details for url in p["program_page"]}
        pending, verified = Counter(), Counter()
        for p in details:
            for req in p["requirements"]:
                verified.update(s["item"] for s in req["sources"])
                for issue in req["pending"]:
                    pending[issue["item"]] += 1
                    pending_rows.append({**issue, "school_name": name, "program_name": p["program_name"],
                                         "season": req["season"], "stream": req["stream"],
                                         "source_page": issue["source_page"] or p["program_page"][0]})
        summary[name] = {"catalog_projects": len(catalog), "catalog_error": catalog_error,
                         "projects_written": len(details),
                         "catalog_projects_missing": {p: url for p, url in catalog.items() if url not in imported},
                         "intakes": sum(len({r["season"] for r in p["requirements"]}) for p in details),
                         "projects_with_curriculum": sum(any(r["curriculum"] for r in p["requirements"]) for p in details),
                         "pending_by_field": dict(pending), "sources_by_field": dict(verified)}
    return {"schools": summary, "tasks": tasks, "requests": dict(pages.requests)}, pending_rows


def pilot_config(schools):
    name, original = next((name, cfg) for name, cfg in schools.items() if cfg["code"] == "hkbu")
    programs = [p for p in original["programs"] if any(pg["url"] in COURSE_PAGES for pg in p["pages"])]
    return {name: {**original, "programs": programs, "follow": []}}


def pilot_check(programs):
    observations = {}
    for details in programs.values():
        for program in details:
            for req in program["requirements"]:
                sources = [s["source_page"] for s in req["sources"] if s["item"] == "curriculum"]
                if (len(sources) != 1 or sources[0] not in COURSE_PAGES or not req["curriculum"]
                        or any(p["item"] == "curriculum" for p in req["pending"])):
                    raise RuntimeError(f"{program['program_name']} 未取得有出处的课程：{req['pending']}")
                observations[sources[0]] = {"program_id": program["id"], "requirement_id": req["id"],
                                            "curriculum": req["curriculum"], "changes": req["changes"]}
    if set(observations) != COURSE_PAGES or sum(map(len, programs.values())) != len(COURSE_PAGES):
        raise RuntimeError(f"试点应入库 {len(COURSE_PAGES)} 个项目")
    return observations


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("pilot", "full"))
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--channel", help="本地 Playwright 浏览器通道，例如 chrome")
    args = cli.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    all_schools = site.load_schools()
    schools = pilot_config(all_schools) if args.mode == "pilot" else all_schools
    with audit_database() as db_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel)
        pages = LivePages(browser)
        app = create_app(db_url, schools=schools, fetch=pages, llm_client=None, ocr=None)
        client = login(TestClient(app), "consultant")
        programs, tasks = sync(client, db_url, app, schools, pages)
        report, pending_rows = summarize(schools, programs, pages, tasks)
        if args.mode == "pilot":
            first = pilot_check(programs)
            programs, tasks = sync(client, db_url, app, schools, pages)
            repeated = pilot_check(programs)
            if first != repeated or any(p["changes"] for p in repeated.values()):
                raise RuntimeError("重复同步改变了项目、申请季要求或课程")
            report["repeat"], pending_rows = summarize(schools, programs, pages, tasks)
            report["curricula"] = repeated
        browser.close()
    with (args.output / f"live-{args.mode}-pending.tsv").open("w", encoding="utf-8", newline="") as f:
        table = csv.DictWriter(f, fieldnames=PENDING_COLS, delimiter="\t", extrasaction="ignore")
        table.writeheader()
        table.writerows(pending_rows)
    (args.output / f"live-{args.mode}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"schools": report["schools"], "tasks": report["tasks"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
