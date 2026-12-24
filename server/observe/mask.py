"""隐去运行记录中的名称（observe.md 第 2 节；NFR-13）：要隐去的名称和代号由业务模块登记，这里按文字替换。

账号名由平台自己登记：它可能就是一个普通的英文单词，只在两侧都不挨着英文单词时替换（“· owner 负责”替换，“the owner of”不替换），
也不改结构字段。只在读取时替换，运行记录不改。名称的字之间夹了空白、拉丁字母大小写不同时也替换；简称、别名和写错的名称认不出来。
"""
from __future__ import annotations

import re


def _pattern(name: str) -> str:
    body = r"\s*".join(re.escape(ch) for ch in name if not ch.isspace())
    edge = r"[A-Za-z0-9]"  # 拉丁字母的名称按整词替换，不改其他词中的同样几个字母
    return (rf"(?<!{edge})" if re.match(edge, name) else "") + body + (rf"(?!{edge})" if re.search(edge + r"\Z", name) else "")


def _key(name: str) -> str:
    return re.sub(r"\s+", "", name).lower()


# 取值是程序内部代码的字段，不当作账号名
STRUCTURE = {"id", "kind", "type", "actor", "via", "outcome", "status", "tool", "label", "task", "model", "model_version", "source", "verdict"}


def _alone(text: str, start: int, end: int) -> bool:
    """这一处的两侧（跳过空白）都不是拉丁字母。"""
    return not re.search(r"[A-Za-z]\s*\Z", text[:start]) and not re.match(r"\s*[A-Za-z]", text[end:])


class Mask:
    def __init__(self, codes: dict[str, str], accounts: dict[str, str] | None = None):
        self.accounts = {k.lower(): v for k, v in (accounts or {}).items()}
        self.logins = re.compile("|".join(_pattern(n) for n in sorted(self.accounts, key=len, reverse=True)), re.IGNORECASE) if self.accounts else None
        names = sorted((n for n in codes if n.strip()), key=lambda n: -len(_key(n)))  # 长的先替换
        self.codes = {_key(n): codes[n] for n in names}
        self.find = re.compile("|".join(map(_pattern, names)), re.IGNORECASE) if names else None

    def _text(self, s: str, account: bool = True) -> str:
        if self.find is not None:
            s = self.find.sub(lambda m: self.codes[_key(m[0])], s)
        if account and self.logins is not None:
            s = self.logins.sub(lambda m: self.accounts.get(_key(m[0]), m[0]) if _alone(m.string, m.start(), m.end()) else m[0], s)
        return s

    def __call__(self, v):
        """替换任意 JSON 值中的名称；登记的名称连对象的键一起替换，账号名只替换值。"""
        if isinstance(v, str):
            return self._text(v)
        if isinstance(v, dict):
            return {self._text(k, False): self._text(x, False) if k in STRUCTURE and isinstance(x, str) else self(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self(x) for x in v]
        return v


def mask_of(registry, conn) -> Mask:
    accounts = {login: f"账号-{str(uid)[:6]}" for uid, login in conn.execute("SELECT id, login FROM app_user")}
    return Mask({name: code for fn in registry.hidden for name, code in fn(conn).items()}, accounts)
