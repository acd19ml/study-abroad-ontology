"""学校官网 HTTP 适配器对接。"""
import ssl

import certifi
import httpx
import pytest
import truststore

from server.program_knowledge import fetch


@pytest.mark.parametrize("explicit_bundle", [False, True])
def test_school_fetch_verifies_with_system_trust_or_the_configured_bundle(monkeypatch, explicit_bundle):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    if explicit_bundle:
        monkeypatch.setenv("SSL_CERT_FILE", "/deployment/authorized-ca.pem")

    real = httpx.Client

    def client(*, verify=True, **kwargs):
        if explicit_bundle:
            assert verify is True  # HTTPX 按环境路径读取部署指定的信任库
        else:
            assert isinstance(verify, truststore.SSLContext)
            assert verify.verify_mode == ssl.CERT_REQUIRED
            assert verify.check_hostname
        assert kwargs["follow_redirects"] is False
        page = httpx.MockTransport(lambda req: httpx.Response(200, text="<main>Course Structure</main>"))
        return real(transport=page, **kwargs)

    monkeypatch.setattr(httpx, "Client", client)
    assert fetch.get("https://example.org/programme") == "<main>Course Structure</main>"


@pytest.mark.parametrize("explicit_bundle", [False, True])
@pytest.mark.parametrize("url,legacy", [
    ("https://www.eduhk.hk/en/", True),
    ("https://aapsef.eduhk.hk/zht/", False),         # 同校的其他主机不放宽
    ("https://www.eduhk.hk.example.org/en/", False),
    ("https://example.org/?u=www.eduhk.hk", False),
])
def test_only_the_listed_host_may_use_the_old_handshake_and_its_certificate_is_still_checked(monkeypatch, url, legacy, explicit_bundle):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    if explicit_bundle:
        monkeypatch.setenv("SSL_CERT_FILE", certifi.where())
    real, seen = httpx.Client, []

    def client(*, verify=True, **kwargs):
        seen.append(verify)
        assert kwargs["follow_redirects"] is False  # 不会带着放宽的设置跳到别的主机
        return real(transport=httpx.MockTransport(lambda req: httpx.Response(200, text="ok")), **kwargs)

    monkeypatch.setattr(httpx, "Client", client)
    assert fetch.get(url) == "ok"
    [verify] = seen
    allowed = isinstance(verify, ssl.SSLContext) and bool(verify.options & ssl.OP_LEGACY_SERVER_CONNECT)
    assert allowed is legacy
    if legacy:
        assert verify.verify_mode == ssl.CERT_REQUIRED and verify.check_hostname
