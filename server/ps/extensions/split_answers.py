"""ext.apply.split_answers 回答切分（C 类扩展点，Q-201）：按“项目要求.PS 写作要点”各题的标题在正文中定位，切成各回答。
标题的措辞、大小写、标点略有差异仍算匹配；切不出时返回整段，由顾问手动分段（模型 on_failure）。不用大模型。"""
import difflib
import re

_NUMBERING = re.compile(r"^\s*(?:q(?:uestion)?\s*)?(?:\(?\d+[.)、:：]?\)?|\(?[a-z][.)]|[-*•])\s*", re.I)
_SIMILAR = 0.85  # 标题匹配的相似度下限：容得下个别词的时态、标点差异


def _norm(line: str) -> str:
    line = _NUMBERING.sub("", line)
    return " ".join(re.sub(r"[^\w\s]", " ", line.lower()).split())


def _titles(points: str) -> list[str]:
    return [t for t in (_norm(x) for x in (points or "").splitlines()) if t]


def split_answers(body: str, points: str) -> list[str]:
    titles, lines = _titles(points), body.splitlines()
    found, start = [], 0
    for t in titles:
        hit = next((i for i in range(start, len(lines))
                    if difflib.SequenceMatcher(None, _norm(lines[i]), t).ratio() >= _SIMILAR), None)
        if hit is None:
            return [body]
        found.append(hit)
        start = hit + 1
    if not found:
        return [body]
    ends = found[1:] + [len(lines)]
    return ["\n".join(lines[a + 1:b]).strip() for a, b in zip(found, ends)]
