#!/usr/bin/env python3
"""List what the code read for one task does, and check that the ledger (代码登记表) accounts for every item.

The points are calls, conditions, loops, exception handling, calculations and Chinese comments, taken from the whole
method or SQL statement around each piece of evidence, so a narrow fragment does not hide the rest of the method.
Run it before writing the task document: only the evidence file with its front matter and ledger is needed.

Usage:
  python code_points.py <草稿目录>/evidence/X.md --repos repo-a=/path [repo-b=/path ...] [--skipped]
Prints ready-made ledger rows for the points not registered yet, then the problems; exit code 1 while any is left.
--skipped also lists the calls left out as routine (getters, null checks, logging), for the reviewer.

Text based: reflection, SQL joined at run time and lambdas over several lines can be missed; whether a row is
right is for the reviewer.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from common import LEDGER_HEADER, RECORD_HEADINGS, evidence_ids, read_doc, section, split_list, table_rows
from contract import HUMAN_NOTE, is_git, md_row, parse_repo_args, read_source, tree_files

TYPES = ("调用", "条件", "循环", "异常", "计算", "注释")
CODE_KINDS = ("代码", "过程源码")
SIDE = "旁证"  # evidence outside the call chain: where a meaning is stated, another writer of the same table
FOLLOWED = re.compile(r"继续读：\s*(E-[A-Za-z0-9]+)")
ENDINGS = ("继续读", "缺来源", "别的应用", "终点", "无关")  # 终点: a library call or a write with no code of its own below it
CITED = re.compile(r"(E-[A-Za-z0-9]+):(\d+)(?:-(\d+))?")
SQL_FILES = (".xml", ".sql", ".pkb", ".pks", ".prc", ".fnc", ".pck")

# a message leaves here and is worked on by whoever consumes it
SENDER = re.compile(r"(?i)(?<!mail)(?<!sms)(?:sender|producer|publisher|bridge|(?:kafka|rabbit|jms|rocketmq|mq)\w*template)$")
SENDING = re.compile(r"(?i)(?:send|publish|convertAndSend|syncSend|asyncSend)\w*$")
SQL_CALL, SQL_PART = "<call>", "<include>"  # who of the calls written in SQL
BUILT_IN = re.compile(r"(?i)(?:dbms|utl|pg|sys)_\w+\.")
# quoted, these say nothing: brackets, tags, bound parameters, the head of a method or statement
EMPTY = re.compile(r"\W*|</\w+>\W*|<(?:select|insert|update|delete|sql|mapper|where|set|trim)\b[^>]*>|#\{[^}]*\}|(?:public|protected|private)\s[^;=]*\)\s*(?:throws[^{;]*)?\{?", re.S)

KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "new", "throw", "else", "do", "try", "synchronized", "super", "this", "assert", "case"}
LOGGER = re.compile(r"(?i)log(?:ger)?$")
# a receiver that does work of its own: even get, put and add on it are calls worth following
WORKER = re.compile(r"(?i)(?:service|dao|mapper|repository|client|facade|manager|api|gateway|sender|producer|template|cache|redis\w*|handler|processor|engine)$")
LIBRARY = re.compile(r"(?:String|Long|Integer|Double|Boolean|BigDecimal|Math|Arrays|Collections|Objects|Optional|Collectors|Thread|System|List|Map|Set|"
                     r"(?:String|Collection|List|Map|Object|Number|Array|Bean)s?Utils?)$")
ROUTINE = {"equals", "equalsIgnoreCase", "trim", "split", "add", "addAll", "size", "isEmpty", "contains", "containsKey", "put", "putAll", "get", "getOrDefault",
           "valueOf", "toString", "append", "length", "substring", "format", "stream", "map", "collect", "forEach", "iterator", "hasNext", "next", "printStackTrace",
           "remove", "join", "asList", "compareTo", "startsWith", "endsWith", "indexOf", "replace", "replaceAll", "intValue", "longValue", "doubleValue",
           "hashCode", "keySet", "values", "entrySet", "clear", "toArray", "matches", "toUpperCase", "toLowerCase", "charAt", "sort", "sorted", "distinct", "toList"}
CJK = re.compile(r"[\u4e00-\u9fff]")
HEAD = re.compile(r"^([ \t]*)(?:@\w+(?:\([^)\n]*\))?\s+)*(?:(?:public|protected|private|static|final|synchronized|default)\s+)*(?!(?:return|new|else|throw)\b)"
                  r"(?:<[^>\n]+>\s*)?[\w.]+(?:<[^;{}()]*>)?(?:\[\])*\s+(\w+)\s*\([^;{}]*\)\s*(?:throws\s+[\w.,\s]+)?\{", re.M)
STATEMENT = re.compile(r"<(select|insert|update|delete|sql|procedure)\b[^>]*?\bid\s*=\s*[\"']([^\"']+)[\"'][^>]*>.*?</\1>", re.S)
SQL_TEXT = re.compile(r"\b(?:select|insert\s+into|update|delete\s+from|merge\s+into)\b", re.I)
FIXED = r"(?:'[^']*'|\"[^\"]*\"|\d+)"
# a field held against a fixed value: the value has a business meaning that must be found somewhere
CODED = re.compile(rf"(?<![\w)])(?!rownum\b)[a-z_][\w.]*\s*(?:===?|=|!=|<>|\bnot\s+in\b|\bin\b)\s*\(?\s*{FIXED}|\)\s*(?:==?|!=|<>|\bnot\s+in\b|\bin\b)\s*\(?\s*(?:'[^']+'|\"[^\"]+\")|\.set\w+\(\s*{FIXED}\s*\)|\bequals\(\s*\"[^\"]+\"", re.I)
TABLE_NAME = re.compile(r"\b(?:from|join|into|update)\s+([a-z_][\w.]*(?:\s+(?:as\s+)?(?!where\b|set\b|on\b|left\b|right\b|inner\b|join\b|order\b|group\b)\w+)?(?:\s*,\s*[a-z_][\w.]*(?:\s+\w+)?)*)", re.I)


class Point(NamedTuple):
    line: int
    kind: str
    raw: str
    key: str  # what the ledger row has to quote, blanks removed
    alone: bool = False  # inside a loop with nothing around it that catches
    who: str = ""  # what a call is made on


class Span(NamedTuple):
    path: tuple[str, str]  # source, file
    first: int
    last: int
    name: str


def squeeze(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


def blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m[0])


def closing(text: str, i: int, pair: str = "()") -> int:
    """Index of the bracket that closes the one at i, or the end of the text."""
    depth = 0
    for j in range(i, len(text)):
        depth += (text[j] == pair[0]) - (text[j] == pair[1])
        if depth == 0:
            return j
    return len(text) - 1


def layers(text: str) -> tuple[str, str, str]:
    """Java text split by role, every character kept in place: code only, comments only, string contents only."""
    code, notes, strings = list(text), [], []
    notes = [c if c == "\n" else " " for c in text]
    strings = notes[:]
    for m in re.finditer(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|//[^\n]*|/\*.*?\*/', text, re.S):
        to = notes if m[0][0] == "/" else strings
        a, b = (m.start(), m.end()) if to is notes else (m.start() + 1, m.end() - 1)
        for i in range(a, b):
            if text[i] != "\n":
                to[i], code[i] = text[i], " "
    return "".join(code), "".join(notes), "".join(strings)


def comments(notes: str, first: int) -> list[Point]:
    """Neighbouring comment lines are one point."""
    out, last = [], -9
    for n, l in enumerate(notes.splitlines(), first):
        if CJK.search(l):
            if n == last + 1:
                out[-1] = out[-1]._replace(raw=out[-1].raw + " " + l.strip())
            else:
                out.append(Point(n, "注释", l.strip(), ""))
            last = n
    return out


def java_points(text: str, first: int) -> tuple[list[Point], list[str]]:
    code, notes, strings = layers(text)
    at = lambda i: first + code.count("\n", 0, i)
    line = lambda i: " ".join(text[text.rfind("\n", 0, i) + 1:(text.find("\n", i) + 1 or len(text) + 1) - 1].split())
    out, skipped, loops, guarded = comments(notes, first), [], [], []
    for m in re.finditer(r"\b(if|while|for|switch|catch)\s*\(", code):
        end = closing(code, m.end() - 1)
        raw = " ".join(text[m.start():end + 1].split())
        out.append(Point(at(m.start()), {"if": "条件", "switch": "条件", "catch": "异常"}.get(m[1], "循环"), raw, squeeze(raw)))
        body = code.find("{", end)
        if m[1] in ("for", "while"):
            braces = body >= 0 and not code[end + 1:body].strip()
            tail = code.find(";", end)
            loops.append((end, closing(code, body, "{}") if braces else tail if tail >= 0 else len(code)))
    loops += [(m.end(), closing(code, m.end() - 1, "{}")) for m in re.finditer(r"\bdo\s*\{", code)]
    for m in re.finditer(r"\btry\b[^{]*\{", code):
        end = closing(code, m.end() - 1, "{}")
        if re.match(r"\s*catch\b", code[end + 1:]):
            guarded.append((m.end(), end))
    for m in re.finditer(r"\bthrow\s+[^;]+|\bcase\s+[^:;]+:|\.(?:filter|removeIf)\s*\(", code):
        raw = line(m.start())
        out.append(Point(at(m.start()), "异常" if m[0].startswith("throw") else "条件", raw, squeeze(m[0].split("(")[0])))
    for m in re.finditer(r"[^\n]*\s\?\s[^\n]*", code):
        out.append(Point(at(m.start()), "条件", line(m.start()), "?"))
    declared = {m.start(2) for m in HEAD.finditer(code)}
    for m in re.finditer(r"(?:(\b\w+|\))\s*\.\s*)?(?<![\w@])([a-z]\w*)\s*\(", code):
        who, name = m[1] or "", m[2]
        if name in KEYWORDS or m.start(2) in declared:
            continue
        if not who and name in ROUTINE and code[:m.start(2)].rstrip().endswith("."):  # called on a literal
            continue
        args = code[m.end():closing(code, m.end() - 1)].strip() or strings[m.end():closing(code, m.end() - 1)].strip()
        works = bool(WORKER.search(who))
        if name in ("filter", "removeIf") and who:
            continue  # listed as a condition
        if who and (LOGGER.search(who) or (not works and (LIBRARY.match(who) or name in ROUTINE or name in ("subtract", "multiply", "divide", "setScale")
                    or re.match(r"set[A-Z]", name) or (re.match(r"(?:get|is|has)[A-Z]", name) and not args)))):
            if not LOGGER.search(who):
                skipped.append(f"{at(m.start(2))} {who}.{name}")
            continue
        i = m.start(2)
        alone = any(a <= i <= b for a, b in loops) and not any(a <= i <= b for a, b in guarded)
        out.append(Point(at(i), "调用", line(i), name.lower(), alone, who))
    for m in re.finditer(r"[^;{}\n]*?(?<![=!<>])=(?!=)[^;]*;|[^;{}\n]*[+\-*/]=[^;]*;|[^;{}\n]*\.(?:subtract|multiply|divide|setScale)\([^;]*;|[^;{}\n]*\.set[A-Z]\w*\(([^;]*)\)\s*;", code):
        i = m.start() + len(m[0]) - len(m[0].lstrip())
        full = " ".join(text[i:m.end()].split())
        value = m[0].partition("=")[2]
        fixed = re.fullmatch(r"\s*(?:\d[\w.]*|(?:[A-Z]\w*\.)?[A-Z][A-Z0-9_]+(?:\.\w+\(\s*\))?)\s*", m[1]) if m[1] is not None else None
        if m[1] is not None and not fixed and re.search(r"\.set\w+\(\s*\"[^\"]+\"\s*\)", full):
            fixed = True
        sums = re.search(r"\.(?:subtract|multiply|divide|setScale)\(", m[0]) or (m[1] is None and '"' not in full
                         and re.search(r"[\w)]\s*[+\-*/]\s*[\w(]|[+\-*/]=", re.sub(r"\w+\s*=\s*", "", m[0], count=1) if value and "for" not in m[0] else m[0]))
        start = m[1] is None and re.fullmatch(r"\s*-?\d[\w.]*\s*;", value) and not re.match(r"\w+\s+\w+\s*=\s*0\s*;", full)
        if (fixed or sums or start) and not re.match(r"(?:.*\bstatic\s+final\b|for\b)", full):
            out.append(Point(at(i), "计算", full, squeeze(full)))
    if SQL_TEXT.search(strings):
        out += sql_points(strings, first)
    return sorted(set(out)), skipped


def sql_points(text: str, first: int, procedure: bool = False) -> list[Point]:
    """Conditions, assignments and calls of SQL, MyBatis XML and stored procedures."""
    notes, end = [], 0
    for m in re.finditer(r"<!--.*?-->|/\*(?!\+).*?\*/|--[^\n]*", text, re.S):
        notes += [re.sub(r"[^\n]", " ", text[end:m.start()]), m[0]]
        end = m.end()
    out = comments("".join(notes), first)
    text = re.sub(r"<!--.*?-->|/\*.*?\*/|--[^\n]*", blank, text, flags=re.S)
    at = lambda i: first + text.count("\n", 0, i)
    for m in re.finditer(r"<(?:if|when)\s+test\s*=\s*(\"[^\"]*\"|'[^']*')[^>]*>|<foreach\b[^>]*>|<include\s+refid\s*=\s*[\"']([\w.]+)[\"']|\bcall\s+([\w.$]+)|^[ \t]*(?:perform\s+)?([a-z_]\w*(?:\.\w+)+)\s*\(", text, re.M | re.I):
        if m[4] and not procedure:
            continue
        if m[0].startswith("<foreach") and re.search(r"\bin\s*$", text[:m.start()], re.I):
            continue  # only binds the values of the condition before it
        i = m.start() + len(m[0]) - len(m[0].lstrip(" \t\n{"))
        who = SQL_PART if m[2] else "" if not (m[3] or m[4]) or BUILT_IN.match(m[3] or m[4]) else SQL_CALL
        name = m[2] or m[3] or m[4]
        raw = " ".join(m[0].split()).lstrip("{ ").rstrip("(")
        out.append(Point(at(i), "调用" if name else "循环" if raw.startswith("<foreach") else "条件", raw, name.split(".")[-1].lower() if name else squeeze(raw), False, who))
    # marks inside the text keep every character in place: NUL nothing, 01 a tag ends the condition, 02 a tag opens one, 03 the and of a between
    plain = re.sub(r"<!\[CDATA\[|\]\]>", blank, text)

    def tag(m: re.Match) -> str:
        name = m[1].lower()
        inside_set = plain.rfind("<set", 0, m.start()) > plain.rfind("</set", 0, m.start())
        mark = " where" if name == "where" or (name == "trim" and re.search(r"prefix\s*=\s*[\"']\s*where", m[0], re.I)) else " set" if name == "set" else "\x02" if name in ("if", "when", "otherwise") and not inside_set else "\x01"
        rest = blank(m)
        return mark + rest[len(mark):] if "\n" not in rest[:len(mark)] else rest
    plain = re.sub(r"<(/?[a-zA-Z]+)[^>]*>", tag, plain)
    for entity, sign in (("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&")):
        plain = plain.replace(entity, sign.ljust(len(entity), "\x00"))
    if procedure:
        for m in re.finditer(r"(?<!end )\b(?:els)?if\b[^;]+?\bthen\b|\b(?:while|for)\b[^;]+?\bloop\b|\bwhen\s+\w+\s+then\b|\braise\w*[^;]*|\bexit\s+when\b[^;]*", plain, re.S | re.I):
            raw, word = " ".join(m[0].split()), m[0].split()[0].lower()
            kind = "条件" if word in ("if", "elsif", "elseif", "exit") else "循环" if word in ("while", "for") else "异常"
            if word != "when" or re.search(r"\bexception\b", plain[:m.start()], re.I):
                out.append(Point(at(m.start()), kind, raw, squeeze(raw)))
        for m in re.finditer(r"[\w.]+\s*:=\s*[^;]*[^;\s]", plain):
            if re.search(r"[+\-*/]|:=\s*(?:\d|')", m[0]):
                out.append(Point(at(m.start()), "计算", " ".join(m[0].split()), squeeze(m[0])))
    plain = re.sub(r"\bbetween\b(.{1,120}?)\band\b", lambda m: "between" + m[1] + "\x03\x03\x03", plain, flags=re.S | re.I)

    def tidy(s: str) -> str:
        s = " ".join(re.sub(r"[\x00\x01\x02]", "", s.replace("\x03\x03\x03", "and")).split())
        while s.count(")") > s.count("(") and s.endswith(")"):
            s = s[:-1].rstrip()
        while s.count("(") > s.count(")") and s.startswith("("):
            s = s[1:].lstrip()
        return s
    stop = re.compile(r"[\x01\x02]|\b(?:where|and|or|on|having|when|then|else|end|set|group\s+by|order\s+by|union|from|left|right|inner|join|limit|select|if|loop)\b|;", re.I)
    for m in re.finditer(r"\x02|\b(?:where|and|or|on|having|when)\b", plain, re.I):
        n = stop.search(plain, m.end())
        part = plain[m.end():n.start() if n else len(plain)]
        bare = len(part) - len(part.lstrip(" \t\r\n("))
        if part[bare:].count("(") > part[bare:].count(")"):  # a subquery belongs to the condition that opened it
            part = plain[m.end():closing(plain, plain.find("(", m.end() + bare)) + 1]
        head = re.match(r"[\s(]*(not\s+)?exists\b", part, re.I)
        field = re.search(r"(?:\b\w+\.)?\b([a-z_]\w*)\s*(?:\)|,[^()]*\))*\s*(?:[<>=!]|\b(?:in|is|like|between|not)\b)", part, re.I)
        if head or field:
            i = m.end() + len(part) - len(part.lstrip())
            raw = tidy(plain[i:closing(plain, plain.find("(", i)) + 1] if head and "(" in plain[i:] else part)
            out.append(Point(at(i), "条件", raw, "exists" if head else squeeze(raw)))
    for m in re.finditer(r"\b(?:select\s+distinct|group\s+by|order\s+by|row_number|limit|fetch\s+first)\b[^\n]*", plain, re.I):
        raw = tidy(m[0])
        out.append(Point(at(m.start()), "条件", raw, squeeze(re.match(r"select\s+distinct|(?:group|order)\s+by|\w+", raw, re.I)[0])))
    for m in re.finditer(r"\bupdate\s+[\w.]+(?:\s+\w+)?\s+set\b(.*?)(?=\bwhere\b|;|\Z)", plain, re.S | re.I):
        for a in re.finditer(r"(?:^|,)[\s\x01\x02]*((?:\w+\.)?(\w+)\s*=\s*(?:\([^()]*\)|[^,()]|\((?:[^()]|\([^()]*\))*\))+)", m[1]):
            out.append(Point(at(m.start(1) + a.start(1)), "计算", tidy(a[1]), squeeze(tidy(a[1]))))
    for m in re.finditer(r"\b(?:insert\s+into|delete\s+from|merge\s+into)\s+([\w.]+)", plain, re.I):  # a write may set fixed values
        out.append(Point(at(m.start()), "计算", tidy(m[0]), squeeze(m[0])))
    return out


def spans(text: str, path: str, lines: str | None) -> list[Span]:
    """The methods or SQL statements the fragment touches."""
    total = len(text.splitlines())
    a, _, b = str(lines or f"1-{total}").partition("-")
    a, b = int(a), int(b or a)
    found = []
    if path.endswith(".java"):
        code = layers(text)[0]
        marks = [(m.start(2), closing(code, m.end() - 1, "{}"), m[2]) for m in HEAD.finditer(code) if m[2] not in KEYWORDS]
        marks = [x for x in marks if not any(y[0] < x[0] and x[1] < y[1] for y in marks)]  # methods of an anonymous class belong to the outer one
    else:
        marks = [(m.start(), m.end(), m[2]) for m in STATEMENT.finditer(text)]
    for i, j, name in marks:
        x, y = text.count("\n", 0, i) + 1, text.count("\n", 0, j) + 1
        if x <= b and a <= y:
            found.append(Span(("", path), x, y, name))
    return found


class Reading:
    """What was read for one task: every fragment on the call chain, widened to its method or statement."""

    def __init__(self, fm: dict, repos: dict):
        self.evidence = {str(e.get("id")): e for e in fm.get("evidence") or []}
        self.entry = re.split(r"[#.]", str(fm.get("entry") or ""))[-1]
        self.text, self.at, self.skipped = {}, {}, []
        sources = (fm.get("run") or {}).get("sources") or {}
        points: dict[Span, list[Point]] = {}
        for i, e in self.evidence.items():
            src, path = e.get("source"), str(e.get("path"))
            if src not in repos or e.get("kind") not in CODE_KINDS or not path.lower().endswith((".java", *SQL_FILES)):
                continue
            text = read_source(repos[src][0], path, sources.get(src))
            if text is None:
                continue
            rows = text.splitlines()
            a, _, b = str(e.get("lines") or f"1-{len(rows)}").partition("-")
            self.text[i] = "\n".join(rows[int(a) - 1:int(b or a)])
            if e.get("role") == SIDE:
                continue
            found = [s._replace(path=(src, path)) for s in spans(text, path, e.get("lines"))]
            self.at[i] = found or [Span((src, path), int(a), int(b or a), "")]
            for s in self.at[i]:
                if s not in points:
                    body = "\n".join(rows[s.first - 1:s.last])
                    if path.endswith(".java"):
                        points[s], left = java_points(body, s.first)
                        self.skipped += [f"{path.rsplit('/', 1)[-1]}:{x}" for x in left]
                    else:
                        points[s] = sorted(set(sql_points(body, s.first, not path.endswith(".xml"))))
        self.points = points

    def owner(self, span: Span, line: int) -> str | None:
        """The evidence whose fragment holds this line."""
        for i, found in self.at.items():
            a, _, b = str(self.evidence[i].get("lines") or "1-9999999").partition("-")
            if span in found and int(a) <= line <= int(b or a):
                return i
        return None

    def tables(self) -> dict[str, str]:
        """Table names in the SQL that was read -> where."""
        out = {}
        for i in self.at:
            text = self.text[i]
            sql = layers(text)[2] if self.evidence[i]["path"].endswith(".java") else re.sub(r"<!--.*?-->|--[^\n]*|/\*.*?\*/", " ", text, flags=re.S)
            if not SQL_TEXT.search(sql) and not re.search(r"\b(?:from|join)\b", sql, re.I):
                continue
            sql = re.sub(r"<!\[CDATA\[|\]\]>|<[^>]*>", " ", sql)
            named = {x.lower() for x in re.findall(r"(?:\bwith\s+|,\s*)(\w+)\s+as\s*\(", sql, re.I)}
            for m in TABLE_NAME.finditer(sql):
                if re.search(r"\b(?:extract|trim|substring)\s*\([^()]*$", sql[:m.start()], re.I):
                    continue
                for name in (x.split()[0].lower() for x in m[1].split(",")):
                    if name not in named | {"dual", "select", "set", "table", "where"}:
                        out.setdefault(name, i)
        return out


class Definitions:
    """Where a called method is written, so that a call is not said to end while its code is at hand."""

    def __init__(self, repos: dict, snapshots: dict):
        self.repos, self.snapshots, self.files, self.texts = repos, snapshots, None, {}

    def named(self, stem: str) -> list[tuple[str, str]]:
        if self.files is None:
            self.files = {}
            for src, (root, _) in self.repos.items():
                commit = self.snapshots.get(src)
                if commit and is_git(root):
                    r = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", "--name-only", commit], capture_output=True)
                    paths = [x.decode("utf-8", "replace") for x in r.stdout.split(b"\0")]
                else:
                    paths = [p.relative_to(root).as_posix() for p in tree_files(root)]
                for p in paths:
                    if p.endswith((".java", ".xml")):
                        self.files.setdefault(Path(p).stem.lower(), []).append((src, p))
        return self.files.get(stem.lower(), [])

    def text(self, src: str, path: str) -> str:
        if (src, path) not in self.texts:
            t = read_source(self.repos[src][0], path, self.snapshots.get(src)) or ""
            self.texts[src, path] = layers(t)[0] if path.endswith(".java") else t
        return self.texts[src, path]

    def within(self, src: str, path: str, name: str) -> tuple[str, str] | None:
        """(file, what it does to the database or an empty string) when the file holds the method or statement."""
        text = self.text(src, path)
        if path.endswith(".xml"):
            m = next((m for m in STATEMENT.finditer(text) if m[2].lower() == name), None)
            return m and (path, "call" if re.search(r"\{\s*call\b", m[0], re.I) else m[1].lower())
        for m in re.finditer(rf"([\w>\]]+)\s+{re.escape(name)}\s*\([^;{{}}]*\)\s*(?:throws[^;{{]+)?[;{{]", text, re.I):
            if m[1] not in KEYWORDS:
                return path, ""
        return None

    def find(self, src: str, path: str, who: str, name: str) -> tuple[str, str] | None:
        if not path.endswith(".java") or who in (")", "super"):
            return None
        here = self.text(src, path)
        if who in ("", "this"):
            if found := self.within(src, path, name):
                return found
            types = re.findall(r"\bclass\s+\w+[^{]*?\bextends\s+(\w+)", here)
        else:
            types = [who] if who[0].isupper() else re.findall(rf"\b([A-Z]\w*)(?:<[^;(){{}}]*>)?\s+{re.escape(who)}\s*[;=,):]", here) or [who[0].upper() + who[1:]]
        found = []
        for t in dict.fromkeys(types):
            bare = t[1:] if re.match(r"I[A-Z]", t) else t
            for stem in dict.fromkeys((t, bare, "I" + bare, bare + "Impl", t + "Impl")):
                found += [x for s, p in self.named(stem) if (x := self.within(s, p, name))]
        return max(found, key=lambda x: (x[1] != "", x[0].endswith("Impl.java"))) if found else None


def cut_short(p: Point, to: list[str], followed: set[str], place: tuple[str, str], code: Definitions) -> str | None:
    """Why a call may not end where the ledger says it ends."""
    if p.key in followed:
        return None
    ends, idle = any(x.startswith("终点：") for x in to), any(x.startswith("无关：") for x in to)
    if SENDER.search(p.who) and SENDING.match(p.key):
        away = any(x.startswith(("继续读：", "别的应用：")) for x in to)
        if away or any(x.startswith("缺来源：") and "查过" in x for x in to):
            return None
        return "发送消息不是终点；按消息类型查绑定配置，找到消费者写“继续读”，给别的应用的写“别的应用”，找不到的写“缺来源：缺什么，查过哪里”"
    if not (ends or idle):
        return None
    if p.who == SQL_PART:
        return "引用的 SQL 片段要继续读"
    if p.who == SQL_CALL:
        return "调用了存储过程；有源码的继续读，没有的写“缺来源”"
    if ends and any(x.startswith("relatedConfigurations.") for x in to):
        return None  # reads a setting: how settings are fetched is not part of the task
    found = code.find(*place, p.who, p.key)
    if found and (ends or found[1] in ("insert", "update", "delete", "call")):
        return f"{p.key} 的代码在 {found[0]}，{'不是终点' if ends else '会写数据，不能写无关'}；继续读"
    return None


def ledger(body: str) -> list[dict]:
    """Rows of the ledger, with the evidence, the first and the last line each one quotes."""
    out = []
    for n, row in table_rows(section(body, RECORD_HEADINGS[2]), LEDGER_HEADER):
        m = CITED.fullmatch(row["证据"])
        out.append({**row, "n": n, "id": m[1] if m else None, "first": int(m[2]) if m else 0, "last": int(m[3] or m[2]) if m else 0})
    return out


def check_ledger(fm: dict, body: str, repos: dict) -> dict:
    """{errors, warnings, missing: [(evidence id, Point)], reading}. Positions in the task document are checked by validate_doc.py."""
    errors, warnings, missing = [], [], []
    evidence = {str(e.get("id")): e for e in fm.get("evidence") or []}
    rows, reading = ledger(body), Reading(fm, repos)
    if not rows:
        errors.append("第 3 节缺少代码登记表（表头为“" + " | ".join(LEDGER_HEADER) + "”）；用 code_points.py 列出要登记的行")
    followed, empty = {}, []
    for r in rows:
        where = f"登记“{r['证据']} {r['代码原文'][:40]}”"
        if not r["id"]:
            errors.append(f"{where}：证据写成“证据编号:行号”，如 E-03:41，行号是文件中的行号")
            continue
        if lost := [h for h in LEDGER_HEADER if r[h] in ("", "—", "-")]:
            errors.append(f"{where}：缺少{'、'.join(lost)}")
            continue
        if EMPTY.fullmatch(r["代码原文"].strip("` ")):
            empty.append(r)
            continue
        if r["类型"] not in TYPES:
            errors.append(f"{where}：类型只能是 {'、'.join(TYPES)}")
        if "…" in r["代码原文"] or "..." in r["代码原文"]:
            errors.append(f"{where}：代码原文不能用省略号；被省略的部分正是容易漏掉的")
        e = evidence.get(r["id"])
        if not e:
            errors.append(f"{where}：证据 {r['id']} 不在文件头 evidence 中")
            continue
        a, _, b = str(e.get("lines") or "1-9999999").partition("-")
        if not int(a) <= r["first"] <= r["last"] <= int(b or a):
            errors.append(f"{where}：行号不在 {r['id']} 的片段 {e.get('lines')} 内")
        to = split_list(r["去向"])
        if r["类型"] == "调用" and not any(re.match(rf"(?:{'|'.join(ENDINGS)})：\s*\S", x) for x in to):
            errors.append(f"{where}：调用要写下落：继续读：证据编号、缺来源：仓或文件、别的应用：名称和用途、终点：说明、无关：理由")
        for x in to:
            if x.startswith("继续读"):
                m = FOLLOWED.fullmatch(x)
                target = evidence.get(m[1]) if m else None
                if not target:
                    errors.append(f"{where}：继续读须指向文件头中的一条证据，如“继续读：E-04”")
                    continue
                followed.setdefault(m[1], r)
                if target.get("role") == SIDE:
                    errors.append(f"{where}：{m[1]} 标为旁证，不能同时在调用链上")
                name = re.split(r"[#.]", str(target.get("symbol") or ""))[-1]
                if name and squeeze(name) not in squeeze(r["代码原文"]):
                    warnings.append(f"{where}：继续读的 {m[1]} 是 {name}，与调用的名称不同；分发和消息可以不同，其余核对是否接错")
        meaning, source = r["业务含义"], r["含义来源"]
        cited = [x for x in evidence_ids(source) if x not in evidence]
        errors += [f"{where}：含义来源 {x} 不在文件头 evidence 中" for x in cited]
        if (source == "待核实") != meaning.startswith("待核实："):
            errors.append(f"{where}：含义查不到时，业务含义写“待核实：待核项”，含义来源写“待核实”，两列一致")
        elif source != "待核实" and not evidence_ids(source) and not re.match(rf"原文自明(?:：\S|$)|{HUMAN_NOTE} \S+:\d+$", source):
            errors.append(f"{where}：含义来源写证据编号（加行号）、“原文自明”、“人工说明 材料:行”或“待核实”")
        elif r["类型"] in ("条件", "计算") and CODED.search(r["代码原文"]) and source != "待核实":
            same = [m for m in CITED.finditer(source) if m[1] == r["id"] and int(m[2]) <= r["last"] and r["first"] <= int(m[3] or m[2])]
            said = "\n".join(reading.text.get(r["id"], "").splitlines()[r["first"] - int(a):r["last"] - int(a) + 1])
            if source == "原文自明":
                errors.append(f"{where}：有固定取值，写明它的含义出自哪里；确实不用查的写“原文自明：理由”，查不到的写“待核实”")
            elif source.startswith("原文自明"):
                warnings.append(f"{where}：有固定取值却写“{source}”；确认不是只翻译了字段名")
            elif (same or source == r["id"]) and not CJK.search(said):
                errors.append(f"{where}：不能用这一行自己证明取值的含义；指向枚举、快码、字段注释等，查不到写“待核实”")
        if r["类型"] == "循环" and any(x.startswith("不是规则") for x in to):
            warnings.append(f"{where}：循环写成不是规则；去掉它，处理的数据会不会变？会变就是规则")

    for i, found in reading.at.items():
        java = [s for s in found if s.name and s.path[1].endswith(".java")]
        if len(java) > 1:
            errors.append(f"证据 {i} 包含 {len(java)} 个方法（{'、'.join(s.name for s in java)}）；一个方法一条证据")
        named = [s for s in found if s.name]
        reached = {s for x in followed for s in reading.at.get(x, [])}
        if named and not any(s in reached or s.name == reading.entry for s in named):
            errors.append(f"证据 {i} 的 {named[0].name} 没有写明谁调用它；在调用它的那一行登记“继续读：{i}”，不在调用链上的在文件头写 role: {SIDE}")
    code, used = Definitions(repos, (fm.get("run") or {}).get("sources") or {}), set()
    by_id = {}
    for r in rows:
        by_id.setdefault(r["id"], []).append(r)
    for span, points in reading.points.items():
        for p in points:
            owner = reading.owner(span, p.line)
            holders = [i for i, s in reading.at.items() if span in s]
            hit = [r for i in holders for r in by_id.get(i, []) if r["类型"] == p.kind and r["first"] <= p.line <= r["last"] + (3 if p.kind == "注释" else 0) and p.key in squeeze(r["代码原文"])]
            used.update(r["n"] for r in hit)
            if p.kind == "调用":
                for r in hit:
                    to = split_list(r["去向"])
                    names = {re.split(r"[#.]", str((evidence.get(m[1]) or {}).get("symbol") or ""))[-1].lower() for x in to if (m := FOLLOWED.fullmatch(x))}
                    if why := cut_short(p, to, names, span.path, code):
                        errors.append(f"登记“{r['证据']} {r['代码原文'][:40]}”：{why}")
            if not hit:
                missing.append((owner or f"{holders[0]}?", p))
            elif p.alone and not any("无关：" in r["去向"] for r in hit):
                warnings.append(f"{hit[0]['证据']} 的 {p.key} 在循环中，本方法内没有捕获异常：它抛错时剩下的循环是否还执行，核对 RE-SCOPE 和问题一览")
    # a row nobody asked for, that supports nothing, only hides the rows that matter
    idle = [r for r in rows if r["id"] in reading.at and r["n"] not in used and r not in empty and split_list(r["去向"])
            and all(re.match(r"(?:终点|无关|不是规则)：", x) for x in split_list(r["去向"]))]
    if empty or idle:
        errors.append("这些行不用登记，删去：" + "；".join(f"{r['证据']} {r['代码原文'][:30]}" for r in sorted(empty + idle, key=lambda r: r["n"])))
    return {"errors": list(dict.fromkeys(errors)), "warnings": list(dict.fromkeys(warnings)), "missing": missing, "reading": reading, "rows": rows}


def describe(i: str, p: Point) -> str:
    return f"{i}:{p.line} {p.kind} {p.raw[:60]}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("record")
    ap.add_argument("--repos", nargs="+", required=True, help="<来源名>=<本地路径>")
    ap.add_argument("--skipped", action="store_true")
    a = ap.parse_args()
    fm, body = read_doc(a.record)
    if not fm.get("evidence"):
        sys.exit("证据文件的文件头还没有 evidence；先登记读到的片段")
    report = check_ledger(fm, body, parse_repo_args(a.repos))
    if report["missing"]:
        print(f"还有 {len(report['missing'])} 处没有登记。补全后两列和去向，放进第 3 节的代码登记表；编号带 ? 的，这一行还没有证据片段包住：\n")
        print(md_row(LEDGER_HEADER) + "\n" + md_row(["---"] * len(LEDGER_HEADER)))
        for i, p in report["missing"]:
            print(md_row([f"{i}:{p.line}", p.kind, f"`{p.raw}`"]) + "  |  |  |")
    for title, items in (("错误", report["errors"]), ("警告", report["warnings"])):
        if items:
            print(f"\n{title}：", *items, sep="\n- ")
    if a.skipped:
        print("\n自动略过的调用：", *(report["reading"].skipped or ["无"]), sep="\n- ")
    if not report["missing"] and not report["errors"]:
        print("登记完整，可以写标准文档")
    sys.exit(1 if report["missing"] or report["errors"] else 0)


if __name__ == "__main__":
    main()
