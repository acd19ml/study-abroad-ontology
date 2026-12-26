"""ext.apply.split_by_applicant 按申请人身份区分（C 类扩展点），实现 rule.apply.by_applicant（US-0401-AC12、Q-331）。
输入一项要求的官网原文，输出 [(适用申请人, 内容)]：两类各一条；只对一类提出的一条，内容为空，表示整项；不限的一条，适用申请人为空。
提到了身份但写法认不出的，输出空，页面照常显示原文。"""
from __future__ import annotations

import re

Split = list[tuple[str | None, str | None]]
LOCAL, NON_LOCAL = "local", "non_local"
PEOPLE = r"(?:students?|applicants?|candidates?)"
WHO = {NON_LOCAL: rf"(?:non[- ]?local(?:\s+{PEOPLE})?|chinese mainland and overseas {PEOPLE}|非(?:香港)?本地(?:[學学申請请]*[生者員员]))",
       LOCAL: rf"(?:(?<!non-)(?<!non )(?<!nonlocal)\blocal(?:\s+{PEOPLE})?|(?<!非)(?<!非香港)(?:香港)?本地(?:[學学申請请]*[生者員员]))"}
MONEY = r"(?:HK\s?\$|HKD\s?\$?|\$|港[幣币])\s?[\d,]+"
ANY = rf"(?:{WHO[NON_LOCAL]}|{WHO[LOCAL]})"
IN_TURN = re.compile(rf"local(?:\s+{PEOPLE})?\s+and\s+non-local\s+{PEOPLE}\s+(?:is|are)\s+({MONEY})\s+and\s+({MONEY})", re.I)
SAME = re.compile(rf"(?:both\s+)?local(?:\s+{PEOPLE})?\s+(?:and|&)\s+non-local|本地(?:生)?(?:[及和與与])非本地", re.I)
LABEL = re.compile(rf"(?P<who>{ANY})\s*(?:[:：︰]|\s[-–]\s|(?=[^\s\d:：︰]{{1,6}}[為为]))\s*", re.I)  # 本地生：…、Local students - …、本地生申请费用为…
AFTER = re.compile(rf"(?P<fee>{MONEY}[^\n;；,，]*?)\s*(?:for\s+|\()(?P<who>{ANY})", re.I)  # HK$… for local students、HK$… (Local)
MENTIONS = re.compile(rf"non-?local\s+{PEOPLE}|(?<!recognised )(?<!recognized )\blocal\s+{PEOPLE}|\((?:non-)?local\)|本地[學学申]?生", re.I)
ONLY = re.compile(rf"^(?:{WHO[NON_LOCAL]})(?=\s+(?:whose|from|who|must|are))|\bfor {WHO[NON_LOCAL]}(?=\s+(?:only|who|whose)\b)", re.I)


DEFINES = re.compile(r"\b(?:classified|regarded|defined) as\b", re.I)  # 说明哪些人算本地，不是要求


def _scope(who: str) -> str:
    return NON_LOCAL if re.fullmatch(WHO[NON_LOCAL], who.strip(), re.I) else LOCAL


def _both(found: list[tuple[str, str]]) -> Split:
    """两类都有才算区分，相同的为不限；同一类有几段的合在一起。"""
    out = {k: "\n".join(dict.fromkeys(x for who, x in found if who == k and x)) for k in (LOCAL, NON_LOCAL)}
    if not all(out.values()):
        return []
    return [*out.items()] if out[LOCAL] != out[NON_LOCAL] else [(None, None)]


def _headed(lines: list[str]) -> Split:
    """标题各占一行：先后各一段，或相邻两行标题后每行一个名称、两个金额的表。"""
    at = [(i, _scope(x)) for i, x in enumerate(lines) if re.fullmatch(rf"(?:for\s+)?{ANY}\s*[:：]?", x, re.I)
          for x in [re.sub(r"^for\s+|\s*[:：]$", "", x, flags=re.I)]]
    if len(at) != 2 or at[0][1] == at[1][1] or any(DEFINES.search(x) for x in lines[at[0][0] + 1:]):
        return []
    (a, first), (b, second) = at
    if b > a + 1:
        size = b - a - 1  # 后一段之后常接着对两类都适用的说明，金额项只取同样多的行
        rest = lines[b + 1:]
        return _both([(first, "\n".join(lines[a + 1:b])), (second, "\n".join(rest[:size] if re.search(MONEY, "".join(lines[a + 1:b])) else rest))])
    found, rows = [], lines[b + 1:]
    money = [bool(re.fullmatch(MONEY, x, re.I)) for x in rows]
    for i in range(len(rows) - 1):
        if money[i] and money[i + 1] and (i == 0 or not money[i - 1]):
            name = f"{rows[i - 1]}：" if i else ""
            found += [(first, name + rows[i]), (second, name + rows[i + 1])]
    return _both(found)


def split(text: str) -> Split:
    if pair := IN_TURN.search(text):
        return [(LOCAL, pair[1]), (NON_LOCAL, pair[2])]
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if out := _headed(lines):
        return out
    plain, found = SAME.sub("", text), []
    marks = list(LABEL.finditer(plain))
    for m, after in zip(marks, [*marks[1:], None]):
        end = plain.find("\n", m.end())
        stop = min(x for x in (end if end >= 0 else len(plain), after.start() if after else len(plain)))
        found.append((_scope(m["who"]), plain[m.end():stop].strip(" ,，;；。")))
    if out := _both([(k, x) for k, x in found if re.search(r"[\d十百千萬万]", x)]):
        return out
    if out := _both([(_scope(m["who"]), m["fee"].strip()) for m in AFTER.finditer(plain)]):
        return out
    if ONLY.search(plain.strip()):
        return [(NON_LOCAL, None)]
    return [] if MENTIONS.search(plain) else [(None, None)]
