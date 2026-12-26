"""文字中的具体值有没有依据（ask-ai-run.md 第 2.4 节，ask-ai-compaction.md 第 5.3 节）。B 类，纯函数。

只看日期、带货币的金额和带单位的数：在依据的文字中出现过才算有依据，写法不同按同一个值比较。
只能发现编造的数值，不能发现张冠李戴。
"""
from __future__ import annotations

import re
from typing import Iterable

_MONTHS = {m: k for k, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH = r"(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_L, _R = r"(?<![\d.,\-/])", r"(?!\d)"
_YMD = re.compile(_L + r"(?P<y>\d{4})\s*[-/.年]\s*(?P<m>\d{1,2})\s*[-/.月]\s*(?P<d>\d{1,2})\s*日?" + _R)
_MD = re.compile(_L + r"(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*[日号]")
_DMY = re.compile(r"\b(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH + r",?\s+(?P<y>\d{4})\b", re.I)
_MDY = re.compile(r"\b" + _MONTH + r"\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y>\d{4})\b", re.I)
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_CURRENCY = r"HK\$|US\$|A\$|S\$|\$|¥|￥|£|€|HKD|USD|RMB|CNY|GBP"
_MONEY = re.compile(rf"(?:{_CURRENCY})\s*(?P<n>{_NUM})\s*(?P<w>万)?", re.I)
_UNIT = re.compile(rf"{_L}(?P<n>{_NUM})\s*(?P<w>万)?\s*(?P<u>港元|港币|美元|人民币|英镑|欧元|元|字符|字|词|天|%|％|[^\W\d_a-zA-Z部十]?分(?!钟|之|别|类|组|为|成))")
_ANY = re.compile(_NUM)


def _dates(text: str) -> list[tuple[str, tuple[int, int]]]:
    """(归一的日期, 在文字中的位置)；没写年份的只有月日。"""
    out, taken = [], []
    for pat in (_YMD, _DMY, _MDY, _MD):
        for m in pat.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            g = m.groupdict()
            month, day = _MONTHS[g["mon"][:3].lower()] if g.get("mon") else int(g["m"]), int(g["d"])
            if not (1 <= month <= 12 and 1 <= day <= 31):
                continue
            taken.append(m.span())
            out.append((f"{int(g['y'])}-{month:02}-{day:02}" if g.get("y") else f"{month:02}-{day:02}", m.span()))
    return out


def _number(n: str, wan: str | None = None) -> float:
    return round(float(n.replace(",", "")) * (10_000 if wan else 1), 4)


class Known:
    """依据的文字中出现过的日期和数。"""

    def __init__(self, texts: Iterable[str]):
        self.dates: set[str] = set()
        self.numbers: set[float] = set()
        for text in texts:
            for d, _ in _dates(text):
                self.dates |= {d, d[-5:]}
            self.numbers |= {_number(n) for n in _ANY.findall(text)}
            self.numbers |= {_number(m["n"], m["w"]) for p in (_MONEY, _UNIT) for m in p.finditer(text)}

    def missing(self, text: str) -> list[tuple[str, tuple[int, int]]]:
        """text 中没有依据的值和它的位置，按先后。"""
        found = _dates(text)
        out = [(text[a:b], (a, b)) for d, (a, b) in found if d not in self.dates]
        spans = [s for _, s in found]
        for p in (_MONEY, _UNIT):
            for m in p.finditer(text):
                if any(a < m.end() and m.start() < b for a, b in spans) or text[:m.start()].rstrip().endswith("第"):
                    continue
                spans.append(m.span())
                if _number(m["n"], m["w"]) not in self.numbers:
                    out.append((m[0].strip(), m.span()))
        return sorted(out, key=lambda x: x[1])
