"""采集快照（模块设计 2.0 第 ③ 步，Q-251）：页面落在数据盘，库中只记索引；内容不变不重复存；失败也留记录。"""
from datetime import datetime, timezone

import pytest

from server.db.migrate import migrate
from server import page_store as snapshots
from server.program_knowledge import site
from server.program_knowledge.fetch import FetchFailed

from .test_site_contract import CFG, fake_parser

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def store(empty_db, tmp_path):
    migrate(empty_db)
    return snapshots.Store(tmp_path, empty_db, clock=lambda: NOW)


def parse(monkeypatch, store, fetch, cfg=None):
    fake_parser(monkeypatch, lambda html, url, out: out.set("ps_points", "x", url), ["ps_points"])
    return site.parse_program({**CFG, "code": "jia", **(cfg or {})}, "一号", "https://a.test/p/one", fetch, store=store)


def test_a_fetched_page_is_kept_on_the_data_disk_and_indexed(monkeypatch, store, tmp_path):
    parse(monkeypatch, store, lambda url: "<p>v1</p>")
    [rec] = store.history("https://a.test/p/one")
    assert rec["outcome"] == "ok" and rec["scope"] == "jia" and rec["fetched_at"] == NOW
    assert rec["path"].startswith("site-snapshots/jia/2026-12-21/")
    assert (tmp_path / rec["path"]).read_text() == "<p>v1</p>"


def test_unchanged_content_is_not_stored_twice(monkeypatch, store, tmp_path):
    parse(monkeypatch, store, lambda url: "<p>v1</p>")
    parse(monkeypatch, store, lambda url: "<p>v1</p>")
    parse(monkeypatch, store, lambda url: "<p>v2</p>")
    recs = store.history("https://a.test/p/one")
    assert len(recs) == 3 and recs[0]["path"] == recs[1]["path"] != recs[2]["path"]
    assert len(list((tmp_path / "site-snapshots").rglob("*.html"))) == 2


def test_failures_are_indexed_with_their_category(monkeypatch, store):
    def down(url):
        raise FetchFailed(url, "network", "ConnectTimeout")
    parse(monkeypatch, store, down)
    parse(monkeypatch, store, lambda url: '<script src="/_guard"></script>', {"verification_markers": ["/_guard"]})
    first, second = store.history("https://a.test/p/one")
    assert (first["outcome"], first["detail"], first["path"]) == ("network", "ConnectTimeout", None)
    assert second["outcome"] == "verification" and second["path"]  # 验证页本身留作证据
