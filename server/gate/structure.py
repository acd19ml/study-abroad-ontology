"""合入门禁的两项结构检查（工单 24、架构设计 backend.md 第 2、4 节）：下层不引用上层、业务模块之间不引用；
业务模块读取其他模块的表只写在 queries.py，并用 reads 登记。"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from server.gate.text import BUSINESS_MODULES, ROOT

PLATFORM, BUSINESS, APPLICATION, INTERFACE, ASSEMBLY = range(5)
NAMES = ("平台能力", "业务模块", "应用层", "接口层", "组装")
LAYERS = {"activity": APPLICATION, "query": APPLICATION, "web": INTERFACE, "ask_ai": INTERFACE,
          "main": ASSEMBLY, "worker": ASSEMBLY, "gate": ASSEMBLY, "mbt": ASSEMBLY, "web.app": ASSEMBLY}  # 其余的是平台能力
CHANGES_TABLE = re.compile(r'CREATE TABLE (?:IF NOT EXISTS )?"?([a-z_]+)|ALTER TABLE "?([a-z_]+)"? RENAME TO "?([a-z_]+)|DROP TABLE (?:IF EXISTS )?"?([a-z_]+)')
TABLE_IN_SQL = re.compile(r'\b(?:FROM|JOIN)\s+"?([a-z_]+)"?')


def layer(module: str) -> int:
    """module：server 之下的模块名，如 ps.api。"""
    head, *rest = module.split(".")
    if head in BUSINESS_MODULES:
        return INTERFACE if rest[:1] == ["api"] else BUSINESS
    if rest[:1] == ["api"]:
        return INTERFACE
    return LAYERS.get(module, LAYERS.get(head, PLATFORM))


def _modules(server: Path) -> dict[str, Path]:
    out = {}
    for f in sorted(server.rglob("*.py")):
        parts = f.relative_to(server).with_suffix("").parts
        out[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = f
    out.pop("", None)
    return out


def _imports(tree, known) -> set[tuple[int, str]]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [f"{node.module}.{a.name}" for a in node.names]
        else:
            continue
        for n in names:
            m = n.removeprefix("server.") if n.startswith("server.") else None
            if m is not None:
                out.add((node.lineno, m if m in known else m.rpartition(".")[0] or m))
    return out


def imports(server: Path) -> list[str]:
    out, modules = [], _modules(server)
    for name, f in modules.items():
        for line, other in sorted(_imports(ast.parse(f.read_text(encoding="utf-8")), modules)):
            mine, theirs = name.split(".")[0], other.split(".")[0]
            if layer(other) > layer(name):
                out.append(f"{f}:{line}: {NAMES[layer(name)]} {name} 引用了{NAMES[layer(other)]} {other}")
            elif mine != theirs and {mine, theirs} <= BUSINESS_MODULES:
                out.append(f"{f}:{line}: 业务模块 {name} 引用了业务模块 {other}")
    return out


def all_tables(migrations: Path = ROOT / "migrations") -> set[str]:
    """执行全部迁移之后还在的表：改过名的按现在的名称，删掉的不算。"""
    out: set[str] = set()
    for f in sorted(migrations.glob("*.sql")):
        for made, old, new, gone in CHANGES_TABLE.findall(f.read_text(encoding="utf-8")):
            out = out - {old, gone} | ({made} if made else set()) | ({new} if new else set())
    return out


def owners(p, activities: dict[str, list[str]]) -> dict[str, set[str]]:
    """业务模块 -> 它拥有的表：模块的业务活动写入的表；这些对象所属的整体没有模块写入列时，随部分归同一模块。"""
    out = {m: {t for a in acts for t in p.activity(a).writes} for m, acts in activities.items()}
    taken = set().union(*out.values())
    for mine in out.values():
        for o in [p.object_of_table(t) for t in mine]:
            while o and o.owner and (o := p.object(o.owner[0])).table not in taken:
                mine.add(o.table)
    return out


def _tables(node, constants, tables) -> set[str]:
    found = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            found |= set(TABLE_IN_SQL.findall(n.value)) & tables
        elif isinstance(n, ast.Name) and n.id in constants:
            found |= constants[n.id]
    return found


def reads(server: Path, owned: dict[str, set[str]], tables: set[str]) -> list[str]:
    """跨模块读取：不在 queries.py 的、没有登记的、登记了但没读的。"""
    out = []
    for name, f in _modules(server).items():
        mine = name.split(".")[0]
        if mine not in BUSINESS_MODULES:
            continue
        tree, constants, foreign = ast.parse(f.read_text(encoding="utf-8")), {}, tables - owned[mine]
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                constants[node.targets[0].id] = _tables(node.value, constants, tables)
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom, ast.Assign)):
                continue
            found = _tables(node, constants, tables) & foreign
            if name != f"{mine}.queries":
                out += [f"{f}:{node.lineno}: 读取其他模块的表 {t}，应写在 {mine}/queries.py" for t in sorted(found)]
                continue
            declared = {a.value for d in getattr(node, "decorator_list", []) if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "reads"
                        for a in d.args if isinstance(a, ast.Constant) and isinstance(a.value, str)}
            what = getattr(node, "name", "")
            out += [f"{f}:{node.lineno}: {what} 读取了 {t}，没有登记" for t in sorted(found - declared)]
            out += [f"{f}:{node.lineno}: {what} 登记了 {t}，没有读取" for t in sorted(declared - found)]
    return out


def check(server: Path, p) -> list[str]:
    import importlib
    activities = {m: importlib.import_module(f"server.{m}").ACTIVITIES for m in sorted(BUSINESS_MODULES)}
    return imports(server) + reads(server, owners(p, activities), all_tables())
