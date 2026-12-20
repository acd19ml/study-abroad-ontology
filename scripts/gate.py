"""合入门禁（白皮书 7.3、9.7；工单 04）。一条命令跑完全部检查，任一拦截即退出非零；提醒照常显示、不拦截。

本项目没有持续集成服务：由本地运行和提交前钩子（scripts/install-hooks）调用。未启用的检查报“未启用”，不报通过。
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASELINE = ROOT / "var/gate/collection.json"  # 上次通过门禁时的采集结果（只在本地，不提交）
blocked = False


def report(name, ok, detail=""):
    global blocked
    print(f"{'通过  ' if ok else '拦截  '} {name}")
    if not ok:
        blocked = True
        for line in detail.strip().splitlines()[-25:]:
            print(f"        {line}")


def sh(name, *cmd):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    report(name, r.returncode == 0, r.stdout + r.stderr)


def main():
    py = sys.executable
    r = subprocess.run([py, "model/validate.py"], cwd=ROOT, capture_output=True, text=True)
    report("模型校验", "错误 0 条" in r.stdout, r.stdout + r.stderr)
    for gen in ("tables", "states", "projection"):
        sh(f"生成物与模型一致（{gen}）", py, f"model/{gen}.py", "--check")
    sh("测试（平台、迁移与数据表明细、投影与库结构）", py, "-m", "pytest", "-q")
    if (ROOT / "web/node_modules").exists():
        sh("前端类型检查", "npx", "--prefix", "web", "tsc", "-b", "web")
        r = subprocess.run(["npx", "vitest", "run"], cwd=ROOT / "web", capture_output=True, text=True)
        report("前端测试（微组件）", r.returncode == 0, r.stdout + r.stderr)
    else:
        print("未启用  前端检查（web/ 未安装依赖：cd web && npm install）")

    from server.gate import text
    hits = text.business(text.platform_paths(ROOT / "server") + text.web_platform_paths(ROOT / "web/src"))
    report("平台代码无业务内容", not hits, "\n".join(hits))
    hits = text.bypass(text.business_paths(ROOT / "server"))
    report("业务模块无旁路写入", not hits, "\n".join(hits))
    targets = [ROOT / "server", ROOT / "docker-compose.yml"] + [ROOT / p for p in ("web/src", "deploy") if (ROOT / p).exists()]
    hits = text.outbound(targets, text.registered_hosts())
    report("外发地址已登记", not hits, "\n".join(hits))
    sh("泄题", py, "scripts/check_leak.py")

    if importlib.util.find_spec("server.main") is None:
        print("未启用  AA、IA 采集与基于模型的测试（server/main.py 在工单 05 建立后启用）")
    else:
        app_checks()
    return 1 if blocked else 0


def app_checks():
    """采集 AA、IA，与上次比较分档；在空的测试库上运行基于模型的测试。应用约定见 server/main.py 的 create_app、login。"""
    import uuid

    import psycopg
    from fastapi.testclient import TestClient

    from server import main as app_main
    from server import mbt
    from server.db.migrate import migrate
    from server.gate import classify, collect

    admin = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql://apply:apply-local@127.0.0.1:54329/apply")
    name = "gate_" + uuid.uuid4().hex[:12]
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    url = admin.rsplit("/", 1)[0] + "/" + name
    try:
        migrate(url)
        app = app_main.create_app(url)
        p = app.state.projection
        cur = collect(p, app.openapi(), app.state.registry.ids(), url)
        base = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else None
        findings = classify(cur, base, p)
        blocks = [f.text for f in findings if f.tier == "block"]
        report("AA、IA 采集：实现边", not blocks, "\n".join(blocks))
        for f in findings:
            if f.tier == "remind":
                print(f"提醒    {f.text}")
        changes = [f.text for f in findings if f.tier == "auto"]
        print(f"自动    节点变化 {len(changes)} 项" + ("：" + "；".join(changes[:10]) if changes else ""))
        client = TestClient(app)
        res = mbt.run(p, app.openapi(), url, lambda role, method, path, body: app_main.login(client, role).request(method, path, json=body),
                      registry=app.state.registry)
        fails = [f"{k}：{'；'.join(v['details'])}" for k, v in sorted(res.items()) if v["status"] == "fail"]
        counts = {s: sum(1 for v in res.values() if v["status"] == s) for s in ("pass", "fail", "untestable")}
        report(f"基于模型的测试（通过 {counts['pass']}，失败 {counts['fail']}，无法测试 {counts['untestable']}）", not fails, "\n".join(fails))
        if not blocked:
            BASELINE.parent.mkdir(parents=True, exist_ok=True)
            BASELINE.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


if __name__ == "__main__":
    sys.exit(main())
