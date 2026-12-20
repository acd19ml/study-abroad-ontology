"""录下的官网页面片段（只含解析规则用到的部分；整页留在本地，不入库）。按网址取，未录的网址当作抓取失败。"""
import json
from pathlib import Path

PAGES = Path(__file__).with_name("pages")


class NotRecorded(Exception):
    pass


def fetcher(school: str, edit=None):
    """edit(url, html) -> html：模拟官网改版。"""
    manifest = json.loads((PAGES / school / "pages.json").read_text(encoding="utf-8"))
    calls = []

    def fetch(url: str) -> str:
        calls.append(url)
        if url not in manifest:
            raise NotRecorded(url)
        html = (PAGES / school / manifest[url]).read_text(encoding="utf-8")
        return edit(url, html) if edit else html
    fetch.calls = calls
    return fetch
