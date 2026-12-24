"""隐去运行记录中的名称（observe.md 第 2 节；NFR-13）：要隐去的名称和代号由业务模块登记，这里按文字替换。

只在读取时替换，运行记录不改。名称的字之间夹了空白、拉丁字母大小写不同时也替换；简称、别名和写错的名称认不出来。
"""
from __future__ import annotations

import re


def _pattern(name: str) -> str:
    body = r"\s*".join(re.escape(ch) for ch in name if not ch.isspace())
    edge = r"[A-Za-z0-9]"  # 拉丁字母的名称按整词替换，不改其他词中的同样几个字母
    return (rf"(?<!{edge})" if re.match(edge, name) else "") + body + (rf"(?!{edge})" if re.search(edge + r"\Z", name) else "")


def _key(name: str) -> str:
    return re.sub(r"\s+", "", name).lower()


class Mask:
    def __init__(self, codes: dict[str, str]):
        names = sorted((n for n in codes if n.strip()), key=lambda n: -len(_key(n)))  # 长的先替换
        self.codes = {_key(n): codes[n] for n in names}
        self.find = re.compile("|".join(map(_pattern, names)), re.IGNORECASE) if names else None

    def __call__(self, v):
        """替换任意 JSON 值中的名称，含对象的键。"""
        if self.find is None:
            return v
        if isinstance(v, str):
            return self.find.sub(lambda m: self.codes[_key(m[0])], v)
        if isinstance(v, dict):
            return {self(k): self(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self(x) for x in v]
        return v


def mask_of(registry, conn) -> Mask:
    return Mask({name: code for fn in registry.hidden for name, code in fn(conn).items()})
