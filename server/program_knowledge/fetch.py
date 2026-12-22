"""抓取学校官网页面（模块设计 2.0 第 ③ 步、2.2 第 1 步）：超时 30 秒、临时故障重试 2 次、固定 User-Agent，不带任何身份信息。
能访问哪些页面由学校配置决定（site.allowed），这里不再判断。失败按类别给出（FetchFailed.kind）：
  network      超时、连接失败、站点 5xx（运维）
  certificate  证书或 TLS 校验失败（运维）
  gone         4xx 或跳转（维护人员：官网可能改版）
  verification 返回站点验证页（运维；按学校配置的特征识别，见 site）
  render       页面要浏览器渲染，生产不取（人工核对；按学校配置声明，见 site）
"""
import html
import io
import os
import ssl
from pathlib import Path
from typing import Any

import httpx
import pypdf
import truststore

from server.tasks import Explained

UA = "Mozilla/5.0 (compatible; semantic-apply-sync/0.1)"
TIMEOUT = 30
RETRIES = 2
_LEGACY = Path(__file__).resolve().parents[2] / "config" / "legacy-tls-hosts.txt"
LEGACY_TLS_HOSTS = frozenset(h for line in _LEGACY.read_text(encoding="utf-8").splitlines() if (h := line.split("#")[0].strip()))


class FetchFailed(Explained):
    def __init__(self, url: str, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {url} {detail}".strip())
        self.url, self.kind, self.detail = url, kind, detail


def _certificate(ex: BaseException) -> bool:
    seen = ex
    while seen is not None:
        if isinstance(seen, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(seen):
            return True
        seen = seen.__cause__ or seen.__context__
    return False


def _verify(url: str):
    # 由操作系统验证学校网站的证书链。部署显式配置的 CA 仍由 HTTPX 读取。
    cafile, capath = os.environ.get("SSL_CERT_FILE"), os.environ.get("SSL_CERT_DIR")
    legacy = httpx.URL(url).host in LEGACY_TLS_HOSTS
    if (cafile or capath) and not legacy:
        return True
    context = ssl.create_default_context(cafile=cafile, capath=capath) if cafile or capath else truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if legacy:  # 只放宽握手，证书和主机名仍核验（Q-269）
        context.options |= ssl.OP_LEGACY_SERVER_CONNECT
    return context


def _pdf(url: str, content: bytes) -> str:
    """PDF 转成每行一段的网页，之后与网页同样处理。读不出文字的算取不到，不当作空页。"""
    try:
        rows = [t for p in pypdf.PdfReader(io.BytesIO(content)).pages for row in p.extract_text().split("\n") if (t := " ".join(row.split()))]
    except Exception as ex:  # 坏文件的错误种类很多
        raise FetchFailed(url, "gone", f"PDF 读不出：{type(ex).__name__}") from ex
    if not rows:
        raise FetchFailed(url, "gone", "PDF 里没有文字")
    return "<html><body>" + "".join(f"<p>{html.escape(t)}</p>" for t in rows) + "</body></html>"


def get(url: str, transport: httpx.BaseTransport | None = None) -> str:
    """取一页的文本；失败抛 FetchFailed。transport 供测试替换网络层。"""
    kw: dict[str, Any] = {"transport": transport} if transport else {"verify": _verify(url)}
    last = FetchFailed(url, "network")
    with httpx.Client(headers={"User-Agent": UA}, timeout=TIMEOUT, follow_redirects=False, **kw) as client:
        for _ in range(1 + RETRIES):
            try:
                r = client.get(url)
            except httpx.HTTPError as ex:
                if _certificate(ex):
                    raise FetchFailed(url, "certificate", type(ex).__name__) from ex
                last = FetchFailed(url, "network", type(ex).__name__)
                continue
            if r.status_code >= 500:
                last = FetchFailed(url, "network", f"HTTP {r.status_code}")
                continue
            if r.status_code >= 300:
                raise FetchFailed(url, "gone", f"HTTP {r.status_code}")
            return _pdf(url, r.content) if r.content.startswith(b"%PDF") else r.text
    raise last
