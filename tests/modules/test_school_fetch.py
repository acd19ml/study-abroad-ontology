"""学校官网 HTTP 适配器对接。"""
import ssl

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

    def get(url, *, verify=True, **kwargs):
        if explicit_bundle:
            assert verify is True  # HTTPX 按环境路径读取部署指定的信任库
        else:
            assert isinstance(verify, truststore.SSLContext)
            assert verify.verify_mode == ssl.CERT_REQUIRED
            assert verify.check_hostname
        assert kwargs["follow_redirects"] is False
        return httpx.Response(200, text="<main>Course Structure</main>", request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    assert fetch.get("https://example.org/programme") == "<main>Course Structure</main>"
