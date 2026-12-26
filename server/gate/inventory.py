"""由代码生成各模块的清单（语义挖掘标准第 3、4 节）：入口、处理、数据、出口、配置五类，并核对有没有对不上的。B 类，不含业务内容。

能从代码得出的不另写；代码中看不出作用的（配置项、出口、文件与缓存），作用写在 config/technical.yaml，这里核对两边一致。
"""
from __future__ import annotations

import ast
import inspect
import re
from collections import defaultdict
from pathlib import Path

import yaml

from server.gate import structure

ENTRY, PROCESS, DATA, EXIT, CONFIG = "入口", "处理", "数据", "出口", "配置"
COLUMNS = {
    ENTRY: ("编号", "作用", "形式", "谁能触发", "输入", "位置"),
    PROCESS: ("编号", "作用", "形式", "由谁引起", "读", "写", "位置"),
    DATA: ("编号", "作用", "形式", "谁写", "谁读"),
    EXIT: ("位置", "作用", "发给谁", "失败怎样处理"),
    CONFIG: ("编号", "作用", "形式", "谁能改", "谁读"),
}
WRITTEN = re.compile(r'\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+"?([a-z_]+)"?')
SETTING = re.compile(r"[A-Z]{2,}(?:_[A-Z]+)+_?")
NETWORK = {"httpx", "requests", "openai", "langchain_deepseek", "smtplib", "socket"}
SYSTEM = "系统"


def _head(module: str) -> str:
    return module.removeprefix("server.").split(".")[0]


def _doc(text: str | None) -> str:
    return re.split(r"[。\n]", (text or "").strip())[0]


class Source:
    """server/ 的全部代码：每个函数读写哪些表，每个模块用到哪些配置、出口和缓存。"""

    def __init__(self, server: Path, tables: set[str]):
        self.server, self.known = server, tables
        self.trees = {name: ast.parse(f.read_text(encoding="utf-8")) for name, f in structure._modules(server).items()}
        self.constants: dict[str, dict[str, set[str]]] = {}
        for name, tree in self.trees.items():
            mine = self.constants[name] = {}
            for node in tree.body:
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                    mine[node.targets[0].id] = structure._tables(node.value, mine, tables)

    def _written(self, node) -> set[str]:
        return {t for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str) for t in WRITTEN.findall(n.value)} & self.known

    def tables(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        """表 -> 写它的模块、读它的模块。"""
        writes, reads = defaultdict(set), defaultdict(set)
        for name, tree in self.trees.items():
            for t in self._written(tree):
                writes[t].add(_head(name))
            for t in structure._tables(tree, {}, self.known):
                reads[t].add(_head(name))
        return writes, reads

    def function(self, fn) -> tuple[str, str, set[str], set[str]]:
        """函数 -> 所属模块、位置、读的表、写的表。"""
        fn = inspect.unwrap(getattr(fn, "func", fn))
        if not hasattr(fn, "__code__"):
            fn = type(fn).__call__
        module, line, name = fn.__module__.removeprefix("server."), fn.__code__.co_firstlineno, fn.__name__
        where = f"{module}.{fn.__qualname__}".replace(".<locals>", "")
        node = next((n for n in self.functions(module) if n.name == name and min([n.lineno, *(d.lineno for d in n.decorator_list)]) <= line <= n.lineno), None)
        read, written = self._reach(module, node, set()) if node else (set(), set())
        return module, where, read - written, written

    def functions(self, module: str) -> list:
        return [n for n in ast.walk(self.trees.get(module, ast.Module([], []))) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def _reach(self, module: str, node, seen: set) -> tuple[set[str], set[str]]:
        """函数连同它用到的本模块的其他函数，读写哪些表。"""
        seen.add((module, node.name, node.lineno))
        read, written = structure._tables(node, self.constants[module], self.known), self._written(node)
        local = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} | {a.arg for a in ast.walk(node) if isinstance(a, ast.arg)}
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id not in local:
                at, name = module, n.id
            elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                at, name = next((m for m in (f"{_head(module)}.{n.value.id}", _head(module)) if m in self.trees and m.split(".")[-1] == n.value.id), ""), n.attr
            else:
                continue
            for f in self.functions(at):
                if f.name == name and (at, name, f.lineno) not in seen:
                    r, w = self._reach(at, f, seen)
                    read, written = read | r, written | w
        return read, written

    def settings(self) -> dict[str, set[str]]:
        """环境变量 -> 读取它的模块：按名称取值时写的大写名称。"""
        out = defaultdict(set)
        for name, tree in self.trees.items():
            for n in ast.walk(tree):
                key = n.args[0] if isinstance(n, ast.Call) and n.args else n.slice if isinstance(n, ast.Subscript) else None
                if isinstance(key, ast.Constant) and isinstance(key.value, str) and SETTING.fullmatch(key.value):
                    out[key.value].add(_head(name))
        return out

    def network(self) -> set[str]:
        """直接使用网络库的模块；只在 except 中用到类型的 faults 之类归入同一个模块。"""
        out = set()
        for name, tree in self.trees.items():
            for n in ast.walk(tree):
                names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) and not n.level else []
                if any(x.split(".")[0] in NETWORK for x in names):
                    out.add(_head(name))
        return out

    def keys(self) -> dict[str, set[str]]:
        """缓存键的第一段 -> 使用它的模块。"""
        out = defaultdict(set)
        for name, tree in self.trees.items():
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "key" and n.args and isinstance(n.args[0], ast.Constant):
                    out[str(n.args[0].value)].add(_head(name))
        return out


def _inputs(op: dict, openapi: dict) -> str:
    out = [x["name"] for x in op.get("parameters", []) if x["in"] in ("path", "query")]
    for media in (op.get("requestBody") or {}).get("content", {}).values():
        shape = media.get("schema") or {}
        for ref in [shape, *shape.get("anyOf", [])]:
            if "$ref" in ref:
                ref = openapi["components"]["schemas"][ref["$ref"].rpartition("/")[2]]
            out += list(ref.get("properties", {}))
    return "、".join(dict.fromkeys(out))


def _endpoints(routes) -> dict[str, object]:
    out = {}
    for r in routes:
        if inner := getattr(r, "original_router", None):
            out |= _endpoints(inner.routes)
        elif getattr(r, "operation_id", None):
            out[r.operation_id] = r.endpoint
    return out


def build(app, openapi: dict, listed: dict, root: Path) -> tuple[dict[str, dict[str, list[tuple]]], list[str]]:
    """（模块 -> 类别 -> 条目，对不上的说明）。"""
    p, reg, q, grants = app.state.projection, app.state.registry, app.state.query, app.state.registry.grants
    tables = structure.all_tables(root / "migrations")
    src, out, wrong = Source(root / "server", tables), defaultdict(lambda: defaultdict(list)), []
    names = {k: v["name"] for k, v in p.labels()["elements"].items()}
    roles = {r: x["name"] for r, x in yaml.safe_load((root / "config/permissions.yaml").read_text(encoding="utf-8"))["roles"].items()}

    def declared(kind: str, found: set[str], what: str) -> dict:
        said = listed.get(kind) or {}
        wrong.extend(f"{what} {x} 没有写作用（config/technical.yaml 的 {kind}）" for x in sorted(found - said.keys()))
        wrong.extend(f"{what} {x} 在代码中已没有，从 config/technical.yaml 的 {kind} 中删掉" for x in sorted(said.keys() - found))
        return said

    def who(permission: str | None) -> str:
        return "、".join(roles[r] for r in grants.roles if permission and grants.allows((r,), permission)) or "所有人"

    # 入口：接口
    by_op = {a.rpartition(".")[2]: a for a in p.activities()}
    views = {t["id"].rpartition(".")[2]: t["name"] for t in p.tools()}
    ends = _endpoints(app.routes)
    for path, ops in openapi["paths"].items():
        for method, op in ops.items():
            i = op["operationId"]
            module, where, *_ = src.function(ends[i])
            purpose = names.get(by_op.get(i, ""), "") or views.get(i) or (listed.get("interfaces") or {}).get(i, "")
            out[_head(module)][ENTRY].append((i, purpose, f"{method.upper()} {path.removeprefix('/api')}", who(grants.interfaces.get(i)), _inputs(op, openapi), where))
    # 入口：定时、命令
    for x in p.policies():
        if x.get("schedule"):
            out[_head(src.function(reg.implementations()[x["then"]])[0]) if x["then"] in reg.implementations() else "tasks"][ENTRY].append(
                (x["id"], names.get(x["id"], ""), f"定时：{x['schedule']}", SYSTEM, "", "tasks.schedule_due"))
    for kind in sorted(app.state.daily_kinds):
        module, where, *_ = src.function(app.state.task_kinds[kind])
        out[_head(module)][ENTRY].append((kind, _doc(app.state.task_kinds[kind].__doc__) or (listed.get("tasks") or {}).get(kind, ""), "定时：每天", SYSTEM, "", where))
    for f in [*sorted((root / "server").rglob("*.py")), *sorted((root / "scripts").glob("*"))]:
        if not f.is_file() or f.suffix not in (".py", ""):
            continue
        text = f.read_text(encoding="utf-8")
        if f.suffix == ".py" and "\nif __name__ ==" not in text:
            continue
        said = _doc(ast.get_docstring(ast.parse(text))) if f.suffix == ".py" else _doc(next((line for line in text.splitlines()[1:] if line.startswith("# ")), "").removeprefix("# "))
        at = str(f.relative_to(root))
        if not said:
            wrong.append(f"命令 {at} 开头没有写作用")
        out[_head(at.removeprefix("server/").split("/")[0].removesuffix(".py")) if at.startswith("server/") else "scripts"][ENTRY].append((at, said, "命令", "部署和开发人员", "", at))

    # 处理：业务活动、扩展点、查询、后台任务
    policies = defaultdict(list)
    for x in p.policies():
        policies[x["then"]].append(x)
    calls = defaultdict(set)
    for name, tree in src.trees.items():
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in names:
                calls[n.value].add(name)
    for i, fn in sorted(reg.implementations().items()):
        module, where, reads, writes = src.function(fn)
        a = p.activity(i)
        cause = ([f"接口 {i.rpartition('.')[2]}"] if i.rpartition(".")[2] in ends else []) + [f"策略 {names.get(x['id'], x['id'])}" for x in policies[i]]
        cause += [f"由 {m} 发起" for m in sorted(calls[i] - {module, "main"})] if not cause else []
        if not cause:
            wrong.append(f"业务活动 {i} 有处理函数，没有入口能引起它")
        out[_head(module)][PROCESS].append((i, names.get(i, ""), "业务活动", "、".join(cause), _join(reads), _join({*a.writes, *writes}), where))
    for i in reg.extension_ids():
        spec = p.extension(i)
        fn = reg.extension(i)
        module, where, reads, _ = src.function(fn)
        out[_head(module)][PROCESS].append((i, spec.name, "扩展点", "、".join(names.get(a, a) for a in spec.serves), _join(reads), "", where))
    for name, v in sorted(q.all().items()):
        module, where, reads, writes = src.function(v.fn)
        cause = [f"接口 {name}"] if name in ends else [f"工作台：{v.workbench}"] if v.workbench else []
        cause += [f"{m} 使用" for m, tree in sorted(src.trees.items()) if _runs(tree, name)] if not cause else []
        if not cause:
            wrong.append(f"查询 {name} 没有接口或代码使用")
        out[_head(module)][PROCESS].append((name, views.get(name) or _doc(v.fn.__doc__) or (listed.get("interfaces") or {}).get(name, ""), "查询", "、".join(cause), _join(reads), _join(writes), where))
    said = declared("tasks", set(app.state.task_kinds), "后台任务")
    for kind, fn in sorted(app.state.task_kinds.items()):
        module, where, reads, writes = src.function(fn)
        out[_head(module)][PROCESS].append((kind, said.get(kind, ""), "后台任务", "每天" if kind in app.state.daily_kinds else "登记的任务", _join(reads), _join(writes), where))

    # 数据：表、文件和缓存
    writers, readers = src.tables()
    for m, mine in structure.owners(p, _activities()).items():
        for t in mine & tables:
            writers[t].add(m)
    by_table = {o.table: o.name for o in p.objects().values()}
    wrong += single(writers, tables)
    for t in sorted(tables):
        w = writers[t]
        out[min(w) if w else "db"][DATA].append((t, by_table.get(t) or (listed.get("tables") or {}).get(t) or "业务对象的列表或结论", "表", _join(w), _join(readers[t] - w)))
    keys = src.keys()
    said = declared("caches", set(keys), "缓存")
    for k, used in sorted(keys.items()):
        out[min(used)][DATA].append((k, said.get(k, ""), "Redis", _join(used), ""))
    for k, x in (listed.get("folders") or {}).items():
        out[x["module"]][DATA].append((k, x["what"], "数据盘目录", x["module"], ""))

    # 出口
    said = declared("exits", src.network(), "访问网络的模块")
    for m, x in said.items():
        out[m][EXIT].append((m, x["what"], x["to"], x["failure"]))

    # 配置：环境变量和文件
    settings = src.settings()
    said = declared("settings", set(settings), "环境变量")
    for k, used in sorted(settings.items()):
        out[min(used)][CONFIG].append((k, said.get(k, ""), "环境变量", "部署人员", _join(used)))
    files = {str(f.relative_to(root / "config")).split("/")[0] for f in (root / "config").rglob("*") if f.is_file()}
    said = declared("config", files, "配置文件")
    for f in sorted(files):
        used = {_head(m) for m, tree in src.trees.items() if _mentions(tree, f, part=True)}
        if not used and not any(f in s.read_text(encoding="utf-8") for s in (root / "scripts").glob("*.py")):
            wrong.append(f"配置文件 {f} 没有代码读取")
        out[min(used) if used else "scripts"][CONFIG].append((f"config/{f}", said.get(f, ""), "文件", "开发人员，随代码发布", _join(used) or "scripts"))
    wrong += [f"{m} 的{k} {r[0]} 没有写作用" for m, kinds in sorted(out.items()) for k, rows in kinds.items() for r in rows if not r[1]]
    return {m: {k: sorted(v) for k, v in kinds.items()} for m, kinds in sorted(out.items())}, wrong


def single(writers: dict[str, set[str]], tables: set[str]) -> list[str]:
    """一张表只由一个模块写入。"""
    return [f"表 {t} " + (f"由几个模块写入：{_join(writers[t])}" if writers.get(t) else "没有模块写入") for t in sorted(tables) if len(writers.get(t, ())) != 1]


def _activities() -> dict[str, list[str]]:
    import importlib
    return {m: importlib.import_module(f"server.{m}").ACTIVITIES for m in sorted(structure.BUSINESS_MODULES)}


def _mentions(tree, name: str, part: bool = False) -> bool:
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and (n.value == name or part and name in n.value.split("/")) for n in ast.walk(tree))


def _runs(tree, name: str) -> bool:
    """用名称执行一个登记的查询：调用的参数中写了它的名称，登记本身（装饰器）除外。"""
    marks = {id(d) for n in ast.walk(tree) for d in getattr(n, "decorator_list", [])}
    return any(isinstance(n, ast.Call) and id(n) not in marks and any(isinstance(a, ast.Constant) and a.value == name for a in n.args) for n in ast.walk(tree))


def _join(xs) -> str:
    return "、".join(sorted(xs))


def render(found: dict[str, dict[str, list[tuple]]]) -> str:
    out = ["# 各模块的清单", "",
           "由 `scripts/inventory.py` 从代码生成，不手改；提交检查核对它与代码一致。类别和核对方法见[语义挖掘标准](../../../standards/semantic-mining.md)第 3、4 节。", "",
           "- 位置写到函数，版本即本文件所在的提交。只列已上线的。",
           "- 业务活动写的表由业务语义模型的后置结果得出；读的表是函数自己的 SQL 读到的，由规则模块按模型读取的不在内。",
           "- 数据中实际出现的取值没有核对：需要读取生产数据。", "",
           "| 模块 | " + " | ".join(COLUMNS) + " |", "|---" * (len(COLUMNS) + 1) + "|"]
    out += [f"| [{m}](#{m}) | " + " | ".join(str(len(kinds.get(k, []))) for k in COLUMNS) + " |" for m, kinds in found.items()]
    for m, kinds in found.items():
        out += ["", f"## {m}"]
        for k, columns in COLUMNS.items():
            if rows := kinds.get(k):
                out += ["", f"### {m} 的{k}", "", "| " + " | ".join(columns) + " |", "|---" * len(columns) + "|"]
                out += ["| " + " | ".join(_cell(x, i == 0) for i, x in enumerate(r)) + " |" for r in rows]
    return "\n".join(out) + "\n"


def _cell(x: str, code: bool) -> str:
    x = str(x).replace("|", "\\|").replace("\n", " ")
    return f"`{x}`" if code and x else x or "—"


def modules(doc: str, found: dict[str, dict[str, list[tuple]]], server: Path) -> list[str]:
    """后端架构的模块表与代码核对：模块目录、写入的表。"""
    section = re.search(r"^## 5\. .*?(?=^## |\Z)", doc, re.M | re.S)
    said = {}
    for line in (section.group(0) if section else "").splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) >= 3 and (m := re.match(r"`([a-z_]+)`", cells[0])):
            said[m.group(1)] = set(re.findall(r"`([a-z_]+)`", cells[2]))
    real = {f.name for f in server.iterdir() if (f / "__init__.py").is_file()} | {"scope", "registration"}
    support = {"gate", "mbt", "db"}  # 检查、测试和数据库连接，不是运行时的模块
    out = [f"模块表没有 {m}" for m in sorted(real - support - said.keys())] + [f"模块表的 {m} 在代码中没有" for m in sorted(said.keys() - real)]
    for m in sorted(said.keys() & real):
        mine = {r[0] for r in found.get(m, {}).get(DATA, []) if r[2] == "表"}
        if mine != said[m]:
            out.append(f"{m} 写入的表与模块表不同：{'、'.join(sorted(mine ^ said[m]))}")
    return out
