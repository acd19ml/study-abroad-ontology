"""交付前检查：重新读取 CSV，与 Permission.md 逐项核对。不通过时退出码为 1。"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

import tables
from extract import LABELS, OVERVIEW

HEADS = {
    "2": ["编码", "名称", "分类", "数据范围", "状态", "应用", "描述", "功能点数", "来源"],
    "3": ["编码", "名称", "应用", "描述", "权限点数", "使用它的角色数", "来源"],
    "4": ["权限编码", "名称", "资源", "分类", "服务编码", "接口数", "使用它的功能点数", "来源"],
    "5.1": ["角色编码", "角色名称", "功能点编码", "功能点名称", "功能点是否租户定义", "来源"],
    "5.2": ["功能点编码", "功能点名称", "权限编码", "权限点名称", "权限点是否租户定义", "来源"],
    "6.1": ["类型", "编码", "情况", "来源"],
    "6.2": ["位置", "具体情况", "已查过", "需要什么"],
}
SECTION = {"角色": "2", "功能点": "3", "权限点": "4", "角色功能关系": "5.1", "功权关系": "5.2"}


def cells(line):
    return [c.strip().strip("`").replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)[1:-1]]


def read(doc):
    """章节号 → 该节全部表格行（第一行是表头）。"""
    found, now = {}, None
    for line in doc.splitlines():
        m = re.match(r"#{2,3} (\d(?:\.\d)?)\.? ", line)
        if m:
            now = found.setdefault(m[1], [])
        elif now is not None and line.startswith("|") and not re.fullmatch(r"[|\-: ]+", line):
            now.append(cells(line))
    return found


def owners(t):
    """责任人；角色行右移时在下一列。只用于确认文档中没有出现。"""
    if "责任人" not in t.columns:
        return set()
    i, n = t.columns.index("责任人"), t.columns.index("角色名称")
    return {v for _, r in t.rows if len(r) == len(t.columns) for v in [r[i + (not r[n].strip())].strip()] if len(v) > 1}


def check(doc, src):
    bad, s = [], read(doc)
    if OVERVIEW in doc:
        bad.append("第 1 章的概述还没有写")
    for n, head in HEADS.items():
        if not s.get(n) or s[n][0] != head:
            return bad + [f"第 {n} 节缺失或表头不对"]
        if any(len(r) != len(head) for r in s[n]):
            return bad + [f"第 {n} 节有列数不对的行"]
    body = {n: s[n][1:] for n in HEADS}
    t = {k: tables.Table(Path(src["path"]) / p) for k, p in src["files"].items()}
    open_text = "\n".join(r[1] for r in body["6.2"])
    gone = {r[1] for r in body["6.1"]}

    # 数量守恒，并与 CSV 的行数、正文的行数一致
    totals = {r[0]: r[2:] for r in s["1"] if r[0] in LABELS.values()}
    for kind, table in t.items():
        label = LABELS[kind]
        rows, merged, removed, doubtful, kept = map(int, totals[label])
        if rows != len(table.rows):
            bad.append(f"{label}：来源行数写 {rows}，CSV 有 {len(table.rows)} 行")
        if rows != merged + removed + doubtful + kept:
            bad.append(f"{label}：来源行数与各项之和不等")
        if kept != len(body[SECTION[kind]]):
            bad.append(f"{label}：收录写 {kept}，正文有 {len(body[SECTION[kind]])} 行")

    known = {k: {r[0] for r in body[SECTION[k]]} for k in ("角色", "功能点", "权限点")}
    for k, codes in known.items():
        bad += [f"第 {SECTION[k]} 章编码重复：{c}" for c, n in Counter(r[0] for r in body[SECTION[k]]).items() if n > 1]
        if k == "权限点":
            bad += [f"权限编码不足四段：{c}" for c in codes if len([p for p in c.split("$") if p]) < 4]

    # 关系：不多、不漏、标记正确
    used = {}
    for kind, left, right in (("角色功能关系", "角色", "功能点"), ("功权关系", "功能点", "权限点")):
        rows, n = body[SECTION[kind]], SECTION[kind]
        pairs = [(r[0], r[2]) for r in rows]
        used[kind] = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
        bad += [f"{n} 关系重复：{a} → {b}" for (a, b), c in Counter(pairs).items() if c > 1]
        bad += [f"{n} 的{left}不在正文，也不在 6.2：{a}" for a in sorted({a for a, _ in pairs} - known[left]) if a not in open_text]
        for r in rows:
            want = "无法判断" if right not in t else "是" if r[2] in known[right] else "否"
            if r[4] != want:
                bad.append(f"{n} 是否租户定义应为“{want}”：{r[0]} → {r[2]}")
        if kind in t:
            c = t[kind]
            raw = set()
            for _, r in c.rows:
                if len(r) == len(c.columns) and tables.deleted(c.get(r, "是否删除")) is not True:
                    b = tables.permission_code(c, r) if right == "权限点" else c.get(r, f"{right}编码")
                    if c.get(r, f"{left}编码") and b:
                        raw.add((c.get(r, f"{left}编码"), b))
            bad += [f"{n} 缺少 CSV 中的关系：{a} → {b}" for a, b in sorted(raw - set(pairs)) if f"{a} → {b}" not in gone]
            bad += [f"{n} 有 CSV 中没有的关系：{a} → {b}" for a, b in sorted(set(pairs) - raw)]

    for n, col, kind, side in (("2", 7, "角色功能关系", 0), ("3", 4, "功权关系", 0), ("3", 5, "角色功能关系", 1), ("4", 6, "功权关系", 1)):
        if kind in t:
            bad += [f"第 {n} 章“{HEADS[n][col]}”与第 5 章不一致：{r[0]}" for r in body[n] if r[col] != str(used[kind][side][r[0]])]

    if "角色" in t:
        names = owners(t["角色"])
        bad += [f"第 {i} 行出现了责任人列中的内容，请删去或改写" for i, line in enumerate(doc.splitlines(), 1) if any(v in line for v in names)]
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--repo", required=True)
    a = ap.parse_args()
    bad = check((a.out / a.repo / "Permission.md").read_text("utf-8"), json.loads((a.out / "_state" / f"{a.repo}.json").read_text("utf-8")))
    print("\n".join(f"- {b}" for b in bad[:50]) if bad else "检查通过")
    if len(bad) > 50:
        print(f"…… 另有 {len(bad) - 50} 项")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
