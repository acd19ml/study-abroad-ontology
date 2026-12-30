"""用代号代替学生姓名和登录名（数据保护设计第 3、4 节）：发给大模型之前和观测台显示时用同一份。要代替的名称和代号由业务模块登记，
这里按文字替换和还原，不含业务内容。

登录名可能就是一个普通的英文单词，只在两侧都不挨着英文单词时替换（“· owner 负责”替换，“the owner of”不替换），也不改结构字段。
名称的字之间夹了空白、拉丁字母大小写不同时也替换；简称、别名和写错的名称认不出来。
名称也可以登记成（姓，名）两部分，先后不同、名分成几段都能认出；两部分的首字母须大写，免得误伤普通单词。
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

Names = Mapping[str | tuple[str, str], str]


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
STRUCTURE = {"id", "kind", "type", "actor", "via", "outcome", "status", "tool", "label", "task", "model", "model_version", "source", "layer", "drafted", "impact", "behavior", "state", "clue", "topic"}


def _alone(text: str, start: int, end: int) -> bool:
    """这一处的两侧（跳过空白）都不是拉丁字母。"""
    return not re.search(r"[A-Za-z]\s*\Z", text[:start]) and not re.match(r"\s*[A-Za-z]", text[end:])


class Mask:
    """不可变，可以同时用于多个线程。"""

    def __init__(self, codes: Names, accounts: dict[str, str] | None = None):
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

    def _text(self, s: str, seen: dict[str, str], account: bool = True) -> str:
        def put(code: str, said: str) -> str:
            seen.setdefault(code, said)
            return code
        if (part := self.parts.get(_letters(s))) and len(s) < 100:  # 整个字段就是登记的姓或名
            return put(part, s)
        if self.find is not None:
            s = self.find.sub(lambda m: put(self.codes.get(_key(m[0])) or self.pairs[_letters(m[0])], m[0]), s)
        if account and self.logins is not None:
            s = self.logins.sub(lambda m: put(self.accounts.get(_key(m[0]), m[0]), m[0]) if _alone(m.string, m.start(), m.end()) else m[0], s)
        return s

    def __call__(self, v, seen: dict[str, str] | None = None) -> Any:
        """替换任意 JSON 值中的名称；登记的名称连对象的键一起替换，登录名只替换值。seen：收集用到的 代号 -> 原文，供还原。"""
        seen = {} if seen is None else seen
        if isinstance(v, str):
            return self._text(v, seen)
        if isinstance(v, dict):
            return {self._text(k, seen, False) if isinstance(k, str) else k:
                    self._text(x, seen, False) if k in STRUCTURE and isinstance(x, str) else self(x, seen) for k, x in v.items()}
        if isinstance(v, list):
            return [self(x, seen) for x in v]
        return v


def restore(v, names: Mapping[str, str]) -> Any:
    """把代号换回名称；names 中没有的代号不动。"""
    if not names:
        return v
    find = re.compile("|".join(re.escape(c) for c in sorted(names, key=len, reverse=True)))

    def walk(x):
        if isinstance(x, str):
            return find.sub(lambda m: names[m[0]], x)
        if isinstance(x, dict):
            return {walk(k): walk(y) for k, y in x.items()}
        return [walk(y) for y in x] if isinstance(x, list) else x
    return walk(v)


SHORT = 6  # 代号去掉前缀后至少这么长才认，免得误换普通的取值


def restore_args(args, names: Mapping[str, str]) -> Any:
    """工具参数中的代号换回名称。大模型常把代号的前缀去掉或改写，当作编号来查：整个取值只是“-”后面那一段，或前面只多一个词的，同样换回。"""
    short = {tail: name for code, name in names.items() if len(tail := code.rpartition("-")[2]) >= SHORT}

    def walk(x):
        if isinstance(x, str):
            word, _, tail = x.strip().rpartition("-")
            return short.get(tail, x) if not word or word.isalpha() else x
        if isinstance(x, dict):
            return {k: walk(y) for k, y in x.items()}
        return [walk(y) for y in x] if isinstance(x, list) else x
    return restore(walk(args), names)


def mask_of(registry, conn) -> Mask:
    accounts = {login: f"账号-{str(uid)[:6]}" for uid, login in conn.execute("SELECT id, login FROM app_user")}
    return Mask(registry.hidden_names(conn), accounts)


def visible(registry, conn, scope) -> dict[str, str]:
    """代号 -> 名称：只有 scope 范围内的，回答显示给提问人时用。"""
    return {code: name for _, fn in registry.hidden for code, name in fn(conn, scope).items()}
