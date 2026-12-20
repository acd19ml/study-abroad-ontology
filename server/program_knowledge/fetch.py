"""抓取学校官网页面（模块设计 2.2 第 1 步）：超时 30 秒、重试 2 次、固定 User-Agent，不带任何身份信息。
能访问哪些页面由学校配置决定（site.allowed），这里不再判断。"""
import httpx

UA = "Mozilla/5.0 (compatible; semantic-apply-sync/0.1)"
TIMEOUT = 30
RETRIES = 2


def get(url: str) -> str:
    last = None
    for _ in range(1 + RETRIES):
        try:
            r = httpx.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT, follow_redirects=False)
            r.raise_for_status()
            return r.text
        except httpx.HTTPError as ex:
            last = ex
    raise last
