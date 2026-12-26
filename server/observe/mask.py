"""隐去运行记录中的名称（observe.md 第 2 节；NFR-13）：要隐去的名称和代号由业务模块登记，这里按文字替换。

账号名由平台自己登记：它可能就是一个普通的英文单词，只在两侧都不挨着英文单词时替换（“· owner 负责”替换，“the owner of”不替换），
也不改结构字段。只在读取时替换，运行记录不改。名称的字之间夹了空白、拉丁字母大小写不同时也替换；简称、别名和写错的名称认不出来。
名称也可以登记成（姓，名）两部分，先后不同、名分成几段都能认出；两部分的首字母须大写，免得误伤普通单词。
"""
from __future__ import annotations

import re
from collections.abc import Mapping


def _pattern(name: str) -> str:
    body = r"\s*".join(re.escape(ch) for ch in name if not ch.isspace())
    edge = r"[A-Za-z0-9]"  # 拉丁字母的名称按整词替换，不改其他词中的同样几个字母
    return (rf"(?<!{edge})" if re.match(edge, name) else "") + body + (rf"(?!{edge})" if re.search(edge + r"\Z", name) else "")


def _key(name: str) -> str:
    return re.sub(r"\s+", "", name).lower()


def _letters(name: str) -> str:
    """只留字母和数字，小写：比较两部分名称时用。"""
    return re.sub(r"[\W_]+", "", name).lower()


def _part(name: str) -> str:
    """名称的一部分：首字母须大写，其余不分大小写，中间可以夹一个空格、连字符或撇号。"""
    first, *rest = _letters(name)
    return f"(?-i:{re.escape(first.upper())})" + "".join(r"[\s\-'’]?" + re.escape(ch) for ch in rest)


def _both(surname: str, given: str) -> str:
    a, b, gap = _part(surname), _part(given), r"[\s,，.\-]{0,3}"
    return rf"(?<![A-Za-z0-9])(?:{a}{gap}{b}|{b}{gap}{a})(?![A-Za-z0-9])"


# 取值是程序内部代码的字段，不当作账号名
STRUCTURE = {"id", "kind", "type", "actor", "via", "outcome", "status", "tool", "label", "task", "model", "model_version", "source", "verdict"}


def _alone(text: str, start: int, end: int) -> bool:
    """这一处的两侧（跳过空白）都不是拉丁字母。"""
    return not re.search(r"[A-Za-z]\s*\Z", text[:start]) and not re.match(r"\s*[A-Za-z]", text[end:])


class Mask:
    def __init__(self, codes: Mapping[str | tuple[str, str], str], accounts: dict[str, str] | None = None):
        self.accounts = {k.lower(): v for k, v in (accounts or {}).items()}
        self.logins = re.compile("|".join(_pattern(n) for n in sorted(self.accounts, key=len, reverse=True)), re.IGNORECASE) if self.accounts else None
        whole = {n: c for n, c in codes.items() if isinstance(n, str) and n.strip()}
        pairs = {n: c for n, c in codes.items() if not isinstance(n, str) and all(map(_letters, n))}
        self.codes = {_key(n): c for n, c in whole.items()}
        self.pairs = {_letters(x + y): c for (a, b), c in pairs.items() for x, y in ((a, b), (b, a))}
        self.parts = {_letters(x): c for n, c in pairs.items() for x in n}
        patterns = [(len(_key(n)), _pattern(n)) for n in whole] + [(len(_letters(a + b)), _both(a, b)) for a, b in pairs]
        patterns.sort(key=lambda x: -x[0])  # 长的先替换
        self.find = re.compile("|".join(x for _, x in patterns), re.IGNORECASE) if patterns else None

    def _text(self, s: str, account: bool = True) -> str:
        if (part := self.parts.get(_letters(s))) and len(s) < 100:  # 整个字段就是登记的姓或名
            return part
        if self.find is not None:
            s = self.find.sub(lambda m: self.codes.get(_key(m[0])) or self.pairs[_letters(m[0])], s)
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
