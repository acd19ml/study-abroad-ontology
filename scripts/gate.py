"""合入门禁。一条命令跑完全部检查，任一拦截即退出非零。

本项目没有持续集成服务：由本地运行和提交前钩子（scripts/install-hooks）调用。未启用的检查报“未启用”，不报通过。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASELINE = ROOT / "var/gate/collection.json"  # 上次通过门禁时的采集结果（只在本地，不提交）
TEST_SHARES = 5
blocked = False


def report(name, ok, detail=""):
    global blocked
    print(f"{'通过  ' if ok else '拦截  '} {name}")
    if not ok:
        blocked = True
        for line in detail.strip().splitlines()[-25:]:
            print(f"        {line}")


def run_together(checks, meanwhile):
    """互不依赖的检查同时跑，按登记的顺序报告；等待期间在本进程执行 meanwhile，返回它的结果。
    checks：(名称, 命令, 目录, 判定函数或 None)。"""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = [(name, passed, pool.submit(subprocess.run, cmd, cwd=cwd, capture_output=True, text=True))
                for name, cmd, cwd, passed in checks]
        out = meanwhile()
        for name, passed, job in jobs:
            r = job.result()
            report(name, passed(r) if passed else r.returncode == 0, r.stdout + r.stderr)
    return out


def main():
    py = sys.executable
    checks = [("模型校验", [py, "model/validate.py"], ROOT, lambda r: "错误 0 条" in r.stdout)]
    checks += [(f"生成物与模型一致（{gen}）", [py, f"model/{gen}.py", "--check"], ROOT, None) for gen in ("tables", "states", "projection", "metamodel")]
    # 每个测试各建自己的库，按文件大小分成几份同时跑；各份合起来是 pyproject.toml 的 testpaths 下的全部测试文件
    shares = [[] for _ in range(TEST_SHARES)]
    for f in sorted((ROOT / "tests").rglob("test_*.py"), key=lambda f: -f.stat().st_size):
        min(shares, key=lambda s: sum(x.stat().st_size for x in s)).append(f)
    checks += [(f"测试（第 {i} 份，{len(s)} 个文件）", [py, "-m", "pytest", "-q", *(str(f.relative_to(ROOT)) for f in s)], ROOT, None)
               for i, s in enumerate(shares, 1)]
    if (ROOT / "web/node_modules").exists():
        checks += [("前端类型检查", ["npx", "--prefix", "web", "tsc", "-b", "web"], ROOT, None),
                   ("前端测试（微组件）", ["npx", "vitest", "run"], ROOT / "web", None),
                   ("前端接口类型与后端一致", [py, "scripts/openapi.py", "--check"], ROOT, None)]
    else:
        print("未启用  前端检查（web/ 未安装依赖：cd web && npm install）")
    checks.append(("Python 类型检查", [py, "-m", "pyright"], ROOT, None))
    checks.append(("泄题", [py, "scripts/check_leak.py"], ROOT, None))
    cur = run_together(checks, app_checks)

    from server.gate import text
    hits = text.business(text.platform_paths(ROOT / "server") + text.web_platform_paths(ROOT / "web/src"))
    report("平台代码无业务内容", not hits, "\n".join(hits))
    hits = text.bypass(text.business_paths(ROOT / "server"))
    report("业务模块无旁路写入", not hits, "\n".join(hits))
    from server.gate import structure
    from server.main import PROJECTION
    from server.projection import Projection
    hits = structure.check(ROOT / "server", Projection.load(PROJECTION, expect_version=json.loads(PROJECTION.read_text(encoding="utf-8"))["version"]))
    report("分层依赖与跨模块读取", not hits, "\n".join(hits))
    targets = [ROOT / "server", ROOT / "docker-compose.yml"] + [ROOT / p for p in ("web/src", "deploy") if (ROOT / p).exists()]
    hits = text.outbound(targets, text.registered_hosts())
    report("外发地址已登记", not hits, "\n".join(hits))

    documents()

    if cur is not None and not blocked:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if blocked else 0


def documents():
    """需求和设计文档（docs/standards/ 各标准的“检查方式”）。提示不拦截，由人判断。"""
    import check_prd
    from server.gate import docs
    written = sorted([*(ROOT / "docs").rglob("*.md"), *ROOT.glob("*.md"), *(ROOT / "model").glob("*.md")])
    broken = docs.links(written, ROOT)
    report("文档的相对链接有效", not broken, "\n".join(broken))
    asked = ROOT / "docs/scenarios/first-scenario"
    wrong, long = check_prd.check((ROOT / "docs/requirements/product-requirements-v0.1.md").read_text(encoding="utf-8"),
                            "\n".join((asked / f).read_text(encoding="utf-8") for f in ("questions.md", "questions-archive.md")))
    report("需求的编号、出处、排期和引用", not wrong, "\n".join(wrong))
    hints = long + docs.hints([f for f in written if "docs/design/" in f.as_posix() and "/generated/" not in f.as_posix()], ROOT)
    if hints:
        print(f"提示    文档 {len(hints)} 处，由人判断\n        " + "\n        ".join(hints[:20]))


def app_checks():
    """采集 AA、IA，与上次比较分档；在空的测试库上运行基于模型的测试。应用约定见 server/main.py 的 create_app、login。"""
    import uuid

    import psycopg
    import yaml
    from fastapi.testclient import TestClient

    from server import main as app_main
    from server import mbt
    from server.db.migrate import migrate
    from server.gate import classify, collect, docs, executors, queries, unexplained, untestable

    admin = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql://apply:apply-local@127.0.0.1:54329/apply")
    name = "gate_" + uuid.uuid4().hex[:12]
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')  # pyright: ignore[reportArgumentType, reportCallIssue]
    url = admin.rsplit("/", 1)[0] + "/" + name
    try:
        migrate(url)
        app = app_main.create_app(url)
        gaps = docs.interfaces((ROOT / "docs/design/implementation/api.md").read_text(encoding="utf-8"), app.openapi())
        report("接口文档提到的接口都在代码中", not gaps, "\n".join(gaps))
        from scripts.inventory import gaps as inventory_gaps
        gaps = inventory_gaps(app, check=True)
        report("各模块的清单与代码一致，没有对不上的", not gaps, "\n".join(gaps))
        p = app.state.projection
        cur = collect(p, app.openapi(), app.state.registry.ids(), url)
        base = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else None
        findings = classify(cur, base, p)
        blocks = [f.text for f in findings if f.tier == "block"]
        report("AA、IA 采集：实现边", not blocks, "\n".join(blocks))
        gaps = unexplained(cur, yaml.safe_load((ROOT / "config/technical.yaml").read_text(encoding="utf-8")), p)
        report("没有业务元素对应的接口、表、列都写明原因（config/technical.yaml）", not gaps, "\n".join(gaps))
        gaps = queries(cur, app.state.query.catalogue(), p)
        report("模型中的查询与代码一致", not gaps, "\n".join(gaps))
        gaps = executors(p, app.state.registry.grants, app.state.registry.ids())
        report("业务活动的执行方式与授权表一致", not gaps, "\n".join(gaps))
        changes = [f.text for f in findings if f.tier == "auto"]
        print(f"自动    节点变化 {len(changes)} 项" + ("：" + "；".join(changes[:10]) if changes else ""))
        client = TestClient(app)
        res = mbt.run(p, app.openapi(), url, lambda role, method, path, body: app_main.login(client, role).request(method, path, json=body),
                      registry=app.state.registry)
        fails = [f"{k}：{'；'.join(v['details'])}" for k, v in sorted(res.items()) if v["status"] == "fail"]
        counts = {s: sum(1 for v in res.values() if v["status"] == s) for s in ("pass", "fail", "untestable")}
        report(f"基于模型的测试（通过 {counts['pass']}，失败 {counts['fail']}，无法测试 {counts['untestable']}）", not fails, "\n".join(fails))
        listed = yaml.safe_load((ROOT / "config/untestable.yaml").read_text(encoding="utf-8"))
        gaps = untestable(res, listed, p, set(app.state.registry.ids()))
        report("无法测试的元素都有交代（config/untestable.yaml）", not gaps, "\n".join(gaps))
        return cur
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')  # pyright: ignore[reportArgumentType, reportCallIssue]


if __name__ == "__main__":
    sys.exit(main())
