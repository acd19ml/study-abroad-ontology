"""各校解析规则共用的英文写法识别：语言考试、面试、文书篇幅、是否必交。只截取官网原句，不改写、不推算。"""
import re

NUMBERS = {"one": 1, "two": 2, "three": 3}


def clean(text) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u200b", "").replace("&nbsp;", " ")).strip()


BLOCKS = ["p", "li", "td", "h2", "h3", "h4", "h5", "div"]


def lines(node) -> list[str]:
    """按段落、列表项取文字；段内的换行算两行，上标的脚注符号去掉。"""
    if node is None:
        return []
    out = []
    for block in node.find_all(BLOCKS):
        if block.find(BLOCKS):  # 只取最内层；外层直接写的文字另取
            text = " ".join(str(x) for x in block.find_all(string=True, recursive=False))
        else:
            for br in block.find_all("br"):
                br.replace_with("\n")
            text = block.get_text(" ")
        out += [x for x in (clean(y) for y in text.split("\n")) if x]
    out = out or [x for x in (clean(node.get_text(" ")),) if x]
    return [x for x in (re.sub(r"^(?:[·•▪]\s*)+", "", y) for y in out) if x]


def sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z‘'“(])", text) if x.strip()]


def picked(rows, pattern, skip=None) -> str | None:
    """含有某类说法的原句，按出现顺序，去重；只有几个词的是标题，不算。"""
    out = []
    for row in rows:
        for s in sentences(row):
            if re.search(pattern, s, re.I) and len(s.split()) > 4 and not (skip and re.search(skip, s, re.I)) and s not in out:
                out.append(s)
    return "\n".join(out) or None


EXAMS = [("TOEFL", r"TOEFL|Test of English as a Foreign Language"),
         ("IELTS", r"IELTS|International English Language Testing System"),
         ("CET-6", r"CET[- ]?6|College English Test")]
RULE = r"considered valid|not (?:be )?(?:accept|consider)|will not be|institution code|interview|exempt|sent|enhancement course|within two years"


def language_scores(rows: list[str]) -> list[dict]:
    """每种考试一条：最低分保留官网原句（同一考试新旧分制写在一起），有效期和不接受的形式取所在的句子。"""
    text = "\n".join(rows)
    found: dict[str, str] = {}
    clauses = [c for row in rows for s in sentences(row) if not re.search(RULE, s, re.I)
               for c in re.split(r";|\bOR\b", s)]
    pieces = []
    for c in clauses:  # 一句里并列几种考试：在下一种考试前断开
        named = [m for _, p in EXAMS for m in [re.search(p, c)] if m]
        pieces += [c] if len(named) < 2 else re.split(r",?\s+or\s+(?=(?:an?\s|at least|band|IELTS|TOEFL|CET|minimum|\d))", c)
    for i, piece in enumerate(pieces):
        for exam, pattern in EXAMS:
            if exam not in found and re.search(pattern, piece) and re.search(r"\d", re.sub(r"CET[- ]?6", "", piece)):
                found[exam] = re.sub(r"^(?:or|and|\(?[ivx]+\))\s+", "", clean(re.sub(r"[@#^*†]+", " ", piece)).strip(" ,.;•:"))
                follow = pieces[i + 1] if i + 1 < len(pieces) else ""
                if re.match(r"\s*(?:or\s+)?\d(?:\.\d)?\s*\(For tests", follow, re.I):  # 新分制另起一行
                    found[exam] += " or " + clean(follow).strip(" ,.;")
    validity = picked(rows, r"(?:valid for|within) (?:the )?(?:two|2|five|5) years")
    refused = picked(rows, r"(?:TOEFL|IELTS).*not (?:be )?(?:accept|consider)|not accept.*(?:TOEFL|IELTS)")
    if text and not found:
        return []
    return [{"exam": e, "min_score": v, "validity": validity if e in ("TOEFL", "IELTS") or "test result" in (validity or "").lower() else None,
             "not_accepted": refused if e in ("TOEFL", "IELTS") else None} for e, v in found.items()]


NEED = r"medium of instruction (?:is|was|for the whole programme is) not|native speaker of English|not native English|did not study in an English|where English (?:is|was) (?:not )?the medium|awarded by institutions where the medium of instruction is English"


def exemption(rows) -> str | None:
    """官网说明哪些申请人要交（因而哪些不必交）语言成绩的原句。"""
    return picked(rows, NEED)


def between(rows: list[str], start: str, end: str) -> str | None:
    """两个小标题之间的各段；缺一个标题就不取。"""
    if start not in rows or end not in rows[rows.index(start):]:
        return None
    i = rows.index(start) + 1
    return "\n".join(rows[i:rows.index(end, i)]) or None


def necessity(text: str) -> str | None:
    if re.search(r"\boptional\b|not (?:compulsory|required|mandatory)|\bif (?:any|applicable|available)\b", text, re.I):
        return "optional"
    if re.search(r"\b(?:required|compulsory|mandatory|must|should|have to)\b", text, re.I):
        return "required"
    return None


def word_limit(text: str) -> int | None:
    m = re.search(r"(?:no more than|not more than|not exceeding|within|up to|maximum(?: of)?|word limit\s*:?)\s*([\d,]{3,6})\s*(?:words)?"
                  r"|([\d,]{3,6}) words or less", text, re.I)
    return int((m[1] or m[2]).replace(",", "")) if m and ("word" in text.lower()) else None


def length(text: str) -> str | None:
    m = re.search(r"(?:(?:no more than|not more than|maximum(?: of)?)\s+)?(?:\b[\d,]+(?:-\d+)?|\bone|\btwo)(?:\s+to\s+two)?[- ]?(?:pages?|words?)\b(?: A4 size| A4)?", text, re.I)
    return clean(m[0]) if m else None


def copies(text: str) -> int | None:
    m = re.search(r"\b(one|two|three|\d)\s+(?:\w+\s+){0,2}(?:letters?|references?|referees?)\b", text, re.I)
    return (NUMBERS.get(m[1].lower()) or int(m[1])) if m else None
