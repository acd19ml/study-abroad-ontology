"""转写：读取一个租户仓的 5 张表，写成 <产出目录>/<仓名>/Permission.md。"""
import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import tables

SOURCES = {"角色": "S1", "功能点": "S2", "权限点": "S3", "角色功能关系": "S4", "功权关系": "S5"}
LABELS = {"角色": "角色", "功能点": "功能点", "权限点": "权限点", "角色功能关系": "角色 → 功能点", "功权关系": "功能点 → 权限点"}
OVERVIEW = "【概述待写】"


def category(raw):
    if raw in ("BUSINESS_ROLE", "BUSINESS_ROLE_OPERATE"):
        return "业务角色"
    if raw == "BUSINESS_ROLE_QUERY":
        return "业务查看角色"
    return "系统角色" if raw.startswith("SYSTEM_ROLE") else None


def text(v):
    return re.sub(r"\s+", " ", str(v)).strip().replace("|", "\\|") or "—"


def code(v):
    return f"`{text(v)}`" if v else "—"


def joined(values):
    return "、".join(dict.fromkeys(v for v in values if v))


def grid(head, rows, empty="无", right=()):
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---:" if h in right else "---" for h in head) + "|"]
    lines += ["| " + " | ".join(map(str, r)) + " |" for r in rows]
    return "\n".join(lines + ([] if rows else ["", empty]))


class Extract:
    def __init__(self, files):
        self.t = {k: tables.Table(p) for k, p in files.items()}
        self.count = {k: Counter() for k in SOURCES}
        self.gone, self.open = [], []  # 6.1、6.2
        self.dead = {k: set() for k in ("角色", "功能点", "权限点")}
        self.restored = 0
        self.objects = {k: self.load(k) for k in ("角色", "功能点", "权限点")}
        self.edges = {k: self.connect(k, *ends) for k, ends in {"角色功能关系": ("角色", "功能点"), "功权关系": ("功能点", "权限点")}.items()}

    def doubt(self, where, what, checked, need):
        self.open.append([where, text(what), text(checked), text(need)])

    def usable(self, kind):
        """逐行给出（来源, 行），已排除列数不对的；同时计来源行数。"""
        t = self.t.get(kind)
        for no, row in t.rows if t else []:
            self.count[kind]["来源"] += 1
            where = f"{SOURCES[kind]}:{no}"
            if len(row) != len(t.columns):
                self.reject(kind, where, f"有 {len(row)} 列，表头是 {len(t.columns)} 列")
                continue
            yield where, row

    def reject(self, kind, where, why):
        self.count[kind]["未收录"] += 1
        self.doubt(where, f"{LABELS[kind]}没有收录：{why}", "本行和表头", "由权限管理员核对这一行")

    def is_deleted(self, kind, where, row, name):
        flag = tables.deleted(self.t[kind].get(row, name))
        if isinstance(flag, str):
            self.doubt(where, f"“{name}”的取值是“{flag}”，按没有删除处理", "只认识是、否、Y、N", "说明这个取值的含义")
        if flag is None:
            self.count[kind]["删除标记为空"] += 1
        return flag is True

    def load(self, kind):
        t, live, removed = self.t.get(kind), defaultdict(list), defaultdict(list)
        for where, row in self.usable(kind):
            if kind == "角色":
                row, moved = tables.restore_role(t, row)
                if row is None:
                    self.reject(kind, where, moved)
                    continue
                self.restored += moved
            key = tables.permission_code(t, row) if kind == "权限点" else t.get(row, f"{kind}编码")
            if not key:
                self.reject(kind, where, "编码为空或缺少其中一段")
                continue
            if kind == "权限点" and "权限点归属" in t.columns and t.get(row, "权限点归属") != "租户":
                self.reject(kind, where, f"归属是“{t.get(row, '权限点归属') or '空'}”，不是“租户”")
                continue
            flag = self.is_deleted(kind, where, row, "权限点是否删除" if kind == "权限点" else "是否删除")
            (removed if flag else live)[key].append((where, row))
        for key, rows in removed.items():
            self.count[kind]["删除"] += len(rows)
            self.gone.append([kind, code(key), "标记删除" + ("；另有未删除的记录，已收录" if key in live else ""), joined(w for w, _ in rows)])
        self.dead[kind] = set(removed) - set(live)
        for key, rows in live.items():
            self.count[kind]["合并"] += len(rows) - 1
            self.count[kind]["收录"] += 1
            if kind != "权限点" and len({tuple(self.fields(kind, r).values()) for _, r in rows}) > 1:
                self.doubt(joined(w for w, _ in rows), f"{kind} {key} 有多条内容不同的记录，正文采用第一条", "各条记录的全部输出字段", "由权限管理员确认以哪条为准")
        return dict(live)

    def fields(self, kind, row):
        names = {"角色": ["角色名称", "角色类型", "角色绑定的维度组名称", "角色绑定的维度组编码", "角色状态", "应用服务编码", "角色描述"],
                 "功能点": ["功能点名称", "应用服务编码", "功能点描述"]}[kind]
        return {n: self.t[kind].get(row, n) for n in names}

    def connect(self, kind, left, right):
        t, live, removed = self.t.get(kind), defaultdict(list), defaultdict(list)
        for where, row in self.usable(kind):
            a = t.get(row, f"{left}编码")
            b = tables.permission_code(t, row) if right == "权限点" else t.get(row, f"{right}编码")
            if not a or not b:
                self.reject(kind, where, "编码为空或缺少其中一段")
                continue
            (removed if self.is_deleted(kind, where, row, "是否删除") else live)[a, b].append((where, row))
        for pair, rows in removed.items():
            self.count[kind]["删除"] += len(rows)
            both = pair in live
            self.gone.append([LABELS[kind], code(" → ".join(pair)), "标记删除" + ("；另有未删除的记录，已收录" if both else ""), joined(w for w, _ in rows)])
            if both:
                self.doubt(joined(w for w, _ in rows + live[pair]), f"{' → '.join(pair)} 既有标记删除的记录，又有未删除的记录", "两端编码相同的全部记录", "由权限管理员确认这条关系是否有效")
        kept = {}
        for pair, rows in live.items():
            self.count[kind]["合并"] += len(rows) - 1
            ends = [f"{k} {c}" for k, c in zip((left, right), pair) if c in self.dead[k]]
            if ends:
                self.count[kind]["删除"] += 1
                self.gone.append([LABELS[kind], code(" → ".join(pair)), text(f"关系没有标记删除，但{'、'.join(ends)} 已标记删除"), joined(w for w, _ in rows)])
                continue
            self.count[kind]["收录"] += 1
            kept[pair] = rows
        missing = defaultdict(list)
        for (a, _), rows in kept.items():
            if a not in self.objects[left]:
                missing[a] += [w for w, _ in rows]
        for a, where in missing.items():
            self.doubt(where[0] + (f" 等 {len(where)} 处" if len(where) > 1 else ""), f"{left}编码 {a} 不在{left}表中",
                       f"{left}表的全部编码" if left in self.t else f"没有找到{left}表", f"由权限管理员确认该{left}在哪里定义")
        return kept

    def defined(self, kind, key):
        return "无法判断" if kind not in self.t else "是" if key in self.objects[kind] else "否"

    def name(self, kind, key, edge_rows=(), edge_kind=None):
        """租户表中的名称；没有时取关系表自带的名称。"""
        if key in self.objects[kind]:
            col = "操作名称" if kind == "权限点" else f"{kind}名称"
            rows, t = self.objects[kind][key], self.t[kind]
            if kind != "权限点":
                return self.fields(kind, rows[0][1])[col]
            return joined(t.get(r, col) for _, r in rows)
        return joined(self.t[edge_kind].get(r, f"{kind}名称") for _, r in edge_rows)

    def render(self, repo, tenant, overview):
        rf, pf = self.edges["角色功能关系"], self.edges["功权关系"]
        rf_l, rf_r = Counter(a for a, _ in rf), Counter(b for _, b in rf)
        pf_l, pf_r = Counter(a for a, _ in pf), Counter(b for _, b in pf)

        def src(rows):
            return joined(w for w, _ in rows)

        def number(edge, counter, key):
            return counter[key] if edge in self.t else "—"

        def missing(kind):
            return "无。" if kind in self.t else f"仓中没有找到{LABELS[kind]}表。"

        roles = []
        for key, rows in self.objects["角色"].items():
            f = self.fields("角色", rows[0][1])
            raw, cat = f["角色类型"], category(f["角色类型"])
            if not cat:
                self.doubt(rows[0][0], f"角色类型 {raw} 不在已知的对应关系中", "元模型的四种角色分类", "说明它属于哪一种")
            dim, dim_code = f["角色绑定的维度组名称"], f["角色绑定的维度组编码"]
            roles.append([code(key), text(f["角色名称"]), f"{cat}（{code(raw)}）" if cat else code(raw),
                          (f"{text(dim)}（{code(dim_code)}）" if dim and dim_code else text(dim) if dim else code(dim_code)),
                          code(f["角色状态"]), code(f["应用服务编码"]), text(f["角色描述"]), number("角色功能关系", rf_l, key), src(rows)])
        functions = [[code(k), text(f["功能点名称"]), code(f["应用服务编码"]), text(f["功能点描述"]), number("功权关系", pf_l, k), number("角色功能关系", rf_r, k), src(rows)]
                     for k, rows in self.objects["功能点"].items() for f in [self.fields("功能点", rows[0][1])]]
        permissions = []
        for key, rows in self.objects["权限点"].items():
            t = self.t["权限点"]
            urls = {(t.get(r, "权限点URL请求方式"), t.get(r, "权限点URL")) for _, r in rows
                    if t.get(r, "权限点URL") and tables.deleted(t.get(r, "权限点下url是否删除")) is not True}
            permissions.append([code(key), text(self.name("权限点", key)), text(joined(t.get(r, "资源名称") for _, r in rows)), text(t.get(rows[0][1], "权限点类型")),
                                code(joined(t.get(r, "服务编码") for _, r in rows)), len(urls), number("功权关系", pf_r, key), src(rows)])
        rel = {kind: [[code(a), text(self.name(left, a, rows, kind)), code(b), text(self.name(right, b, rows, kind)), self.defined(right, b), src(rows)]
                      for (a, b), rows in edges.items()]
               for kind, left, right, edges in (("角色功能关系", "角色", "功能点", rf), ("功权关系", "功能点", "权限点", pf))}

        totals = []
        for kind, s in SOURCES.items():
            c = self.count[kind]
            totals.append([LABELS[kind], f"{s} {code(repo['files'][kind])}", c["来源"], c["合并"], c["删除"], c["未收录"], c["收录"]] if kind in self.t
                          else [LABELS[kind], "未发现", *["—"] * 5])
        notes = []
        for kind, right, edge in (("角色功能关系", "功能点", rf), ("功权关系", "权限点", pf)):
            if kind in self.t and right in self.t:
                used = {b for _, b in edge}
                notes.append(f"“{LABELS[kind]}”用到 {len(used)} 个{right}，其中 {len(used - set(self.objects[right]))} 个非租户定义。")
        if "功权关系" in self.t and self.objects["权限点"]:
            notes.append(f"租户定义的权限点中，{sum(not pf_r[k] for k in self.objects['权限点'])} 个没有被功能点用到。")
        if self.restored:
            notes.append(f"角色表有 {self.restored} 行内容整体右移一格，已还原。")
        blank = [f"{LABELS[k]} {self.count[k]['删除标记为空']} 行" for k in SOURCES if self.count[k]["删除标记为空"]]
        if blank:
            notes.append(f"“是否删除”为空，按没有删除处理：{'、'.join(blank)}。")

        parts = [
            f"# {text(tenant)}权限语义", "## 1. 范围与结果", overview,
            grid(["项", "值"], [["来源仓", f"{code(repo['name'])}，{text(repo['version'])}"], ["判断为租户仓的依据", text("；".join(repo["evidence"]))], ["提取日期", date.today().isoformat()]]),
            grid(["内容", "来源文件", "来源行数", "合并", "标记删除", "待核实未收录", "收录"], totals, right=("来源行数", "合并", "标记删除", "待核实未收录", "收录")),
            "\n".join(f"- {n}" for n in notes),
            "数据是代码仓中登记的内容，与线上是否一致没有核实。\nCSV 没有提供：英文名称、别名、标签、角色的审批模式、权限点的描述和所属应用。",
            "## 2. 租户定义的角色",
            grid(["编码", "名称", "分类", "数据范围", "状态", "应用", "描述", "功能点数", "来源"], roles, missing("角色"), ("功能点数",)),
            "## 3. 租户定义的功能点",
            grid(["编码", "名称", "应用", "描述", "权限点数", "使用它的角色数", "来源"], functions, missing("功能点"), ("权限点数", "使用它的角色数")),
            "## 4. 租户定义的权限点",
            grid(["权限编码", "名称", "资源", "分类", "服务编码", "接口数", "使用它的功能点数", "来源"], permissions, missing("权限点"), ("接口数", "使用它的功能点数")),
            "使用它的功能点数为 0，表示功权关系表中没有功能点用到它，不表示它无效。",
            "## 5. 关系",
            "“是否租户定义”为“否”，表示编码不在本租户的功能点表或权限点表中；它可能来自标品或其他系统。",
            "### 5.1 角色 → 功能点（Role-ASSOCIATION-Function）",
            grid(["角色编码", "角色名称", "功能点编码", "功能点名称", "功能点是否租户定义", "来源"], rel["角色功能关系"], missing("角色功能关系")),
            "### 5.2 功能点 → 权限点（Function-BINDS-Permission）",
            grid(["功能点编码", "功能点名称", "权限编码", "权限点名称", "权限点是否租户定义", "来源"], rel["功权关系"], missing("功权关系")),
            "### 5.3 角色 → 权限点（Role-BINDS-Permission）",
            "5 张表中没有角色直接绑定权限点的数据。角色通过功能点得到的权限由 5.1 和 5.2 连接得出，不写在这里。",
            "## 6. 标记删除与待核实", "### 6.1 标记删除", grid(["类型", "编码", "情况", "来源"], self.gone, "无。"),
            "### 6.2 待核实", grid(["位置", "具体情况", "已查过", "需要什么"], self.open, "无。"),
        ]
        return "\n\n".join(p for p in parts if p) + "\n"


def kept_overview(doc):
    """重新转写时保留已写好的概述。"""
    m = re.search(r"^## 1\. 范围与结果\n\n(.*?)\n\n\| 项 \| 值 \|", doc.read_text("utf-8"), re.S | re.M) if doc.exists() else None
    return m[1] if m else OVERVIEW


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, type=Path, help="与 scan.py 相同的产出目录")
    ap.add_argument("--repo", required=True, help="仓名")
    ap.add_argument("--tenant", required=True, help="租户名称，用作文档标题")
    ap.add_argument("--table", action="append", default=[], metavar="表名=仓内路径", help="同一张表有多份时指定用哪一份")
    a = ap.parse_args()
    repo = next((r for r in json.loads((a.out / "_state/scan.json").read_text("utf-8")) if r["name"] == a.repo), None)
    if repo is None:
        raise SystemExit(f"scan.json 中没有这个仓：{a.repo}")
    if repo["layer"] != "租户":
        raise SystemExit(f"{a.repo} 的判断是“{repo['layer']}”，只提取租户仓。用户确认是租户仓后，用 --layer {a.repo}=租户 重新扫描")
    chosen = dict(x.partition("=")[::2] for x in a.table)
    for k, p in chosen.items():
        if p not in repo["tables"].get(k, []):
            raise SystemExit(f"扫描结果中没有：{k}={p}")
    files = {k: [chosen[k]] if k in chosen else v for k, v in repo["tables"].items()}
    many = {k: v for k, v in files.items() if len(v) > 1}
    if many:
        raise SystemExit("同一张表找到多份，请用户用 --table 指定：\n" + "\n".join(f"  {k}={p}" for k, v in many.items() for p in v))
    if not files:
        raise SystemExit(f"{a.repo} 中没有找到 5 张权限表，不生成文档")
    repo["files"] = {k: v[0] for k, v in files.items()}

    doc = a.out / a.repo / "Permission.md"
    ex = Extract({k: Path(repo["path"]) / p for k, p in repo["files"].items()})
    content = ex.render(repo, a.tenant, kept_overview(doc))
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(content, encoding="utf-8")
    (a.out / "_state" / f"{a.repo}.json").write_text(json.dumps({"path": repo["path"], "files": repo["files"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已写出 {doc}")
    for k in SOURCES:
        c = ex.count[k]
        print(f"  {LABELS[k]}：" + (f"来源 {c['来源']}，合并 {c['合并']}，标记删除 {c['删除']}，未收录 {c['未收录']}，收录 {c['收录']}" if k in ex.t else "未发现"))
    print(f"  待核实 {len(ex.open)} 项")


if __name__ == "__main__":
    main()
