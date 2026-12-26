"""覆盖报告（模块设计 2.0 观测，Q-251）：由同步自己的数据算出，实网验收用同一份报告判定。"""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from server import worker
from server.db.migrate import migrate
from server.main import create_app, login
from server.program_knowledge import coverage

CATALOG = "https://ar.hkbu.edu.hk/tpg-admissions/programmes"
FIN = ("Master of Science (MSc) in Mathematical Finance", "master-of-science-msc-in-mathematical-finance", "mfin")
GONE = "Master of Arts (MA) in Communication"


def test_report_counts_page_outcomes_item_verdicts_and_pending_reasons(empty_db, tmp_path):
    entry = f"{CATALOG}/{FIN[1]}"
    pages = {
        CATALOG: f'<a href="{entry}">{FIN[0]}</a><a href="{CATALOG}/master-of-arts-ma-in-communication">{GONE}</a>',
        entry: """<main><div class="rte-field-row">
          <p><span class="rte-field-row__title">Year of Entry</span>2027 September</p>
          <p><span class="rte-field-row__title">Application Deadline</span>7 Jun 2027</p></div></main>""",
    }
    from server.program_knowledge.fetch import FetchFailed

    def fetch(url):
        if url not in pages:
            raise FetchFailed(url, "gone", "HTTP 404")
        return pages[url]
    migrate(empty_db)
    start = datetime.now(timezone.utc) - timedelta(seconds=1)
    app = create_app(empty_db, fetch=fetch, data_dir=tmp_path)
    login(TestClient(app), "consultant").post("/api/programs/resync").raise_for_status()
    worker.drain(empty_db, app.state.projection, app.state.registry, lambda: datetime.now(timezone.utc) + timedelta(minutes=1))  # 数据库时钟可能略快于本机

    r = coverage.report(empty_db, since=start)["香港浸会大学"]
    # 列表页、入口页；读不到的三个全校共用页，以及传播学入口页和它在配置中的项目网站页；声明要渲染的数学课程表
    assert r["pages"] == {"ok": 2, "gone": 5, "render": 1}
    assert r["programs"] == 1                                       # 读不到入口的项目认不出申请季，没有入库
    assert "season" not in r["items"]                             # 申请季、分支是身份，不是要求项
    assert r["items"]["rounds"] == {"有出处": 1, "待核对": 0}
    assert r["items"]["curriculum"] == {"有出处": 0, "待核对": 1}
    assert r["items"]["credits"] == {"有出处": 0, "待核对": 0, "官网没写": 1}  # 页面读到了，没有这一项
    assert r["pending"]["unreadable：页面需浏览器渲染，人工核对"] == 1
    assert (f"{CATALOG}/master-of-arts-ma-in-communication", "gone", "HTTP 404") in r["failed_pages"]
