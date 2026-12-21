"""采集（模块设计 2.0 第 ③ 步）：取页面，失败按类别给出。用假的网络层，不访问外网。"""
import ssl

import httpx
import pytest

from server.program_knowledge import fetch

URL = "https://a.test/p/one"


def transport(handler):
    return httpx.MockTransport(handler)


def test_a_page_is_returned_as_text():
    assert fetch.get(URL, transport=transport(lambda req: httpx.Response(200, text="<html>ok</html>"))) == "<html>ok</html>"


def raise_(ex):
    def handler(req):
        raise ex
    return handler


@pytest.mark.parametrize(("handler", "kind"), [
    (raise_(httpx.ConnectTimeout("timed out")), "network"),
    (raise_(httpx.ConnectError("connection refused")), "network"),
    (lambda req: httpx.Response(503), "network"),
    (raise_(httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")), "certificate"),
    (lambda req: httpx.Response(404), "gone"),
    (lambda req: httpx.Response(301, headers={"Location": "https://a.test/new"}), "gone"),
])
def test_failures_are_classified(handler, kind):
    with pytest.raises(fetch.FetchFailed) as ex:
        fetch.get(URL, transport=transport(handler))
    assert ex.value.kind == kind and ex.value.url == URL


def test_transient_failures_are_retried_but_a_missing_page_is_not():
    calls = []

    def flaky(req):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, text="ok")
    assert fetch.get(URL, transport=transport(flaky)) == "ok" and len(calls) == 3

    calls.clear()

    def missing(req):
        calls.append(1)
        return httpx.Response(404)
    with pytest.raises(fetch.FetchFailed):
        fetch.get(URL, transport=transport(missing))
    assert len(calls) == 1
