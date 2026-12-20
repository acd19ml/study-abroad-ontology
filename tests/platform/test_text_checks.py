"""两项文本检查（工单 04 测试边界 4）：平台代码无业务内容；代码与部署配置无未登记的外发地址。用违规样例自测。"""
from pathlib import Path

from server.gate import text


def write(root: Path, rel: str, body: str) -> Path:
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(body, encoding="utf-8")
    return f


def test_platform_paths_exclude_business_modules_and_extensions(tmp_path):
    for m in ("rules", "activity", "ps", "ps/extensions", "program_knowledge", "web"):
        write(tmp_path, f"server/{m}/__init__.py", "")
    got = {p.name for p in text.platform_paths(tmp_path / "server")}
    assert got == {"rules", "activity", "web"}


def test_business_content_in_platform_code_is_found(tmp_path):
    bad = write(tmp_path, "server/rules/x.py", 'A = "act.apply.record_submitted"\nB = "申请批次"\n# 注释里的申请批次不算\n')
    good = write(tmp_path, "server/rules/y.py", 'C = "参数."\n')
    hits = text.business([bad, good])
    assert any("act.apply.record_submitted" in h for h in hits) and any("申请批次" in h for h in hits)
    assert not any("y.py" in h for h in hits) and not any(":3:" in h for h in hits)


def test_unregistered_outbound_addresses_and_tracing_switches_are_found(tmp_path):
    write(tmp_path, "server/llm/c.py", 'URL = "https://api.smith.langchain.com/v1"\nDB = "postgresql://a@127.0.0.1:54329/x"\n')
    write(tmp_path, "docker-compose.yml", "environment:\n  LANGSMITH_TRACING: 'true'\n  X: http://localhost:8000\n")
    hits = text.outbound([tmp_path / "server", tmp_path / "docker-compose.yml"], {"localhost", "127.0.0.1"})
    assert any("api.smith.langchain.com" in h for h in hits)
    assert any("LANGSMITH_TRACING" in h for h in hits)
    assert not any("127.0.0.1" in h or "localhost" in h for h in hits)


def test_registered_hosts_are_read_from_the_config_file():
    assert {"localhost", "127.0.0.1"} <= text.registered_hosts()


def test_write_statements_in_business_modules_are_bypasses(tmp_path):
    write(tmp_path, "server/ps/a.py", 'conn.execute("UPDATE ps_version SET body = %s WHERE id = %s")\n')
    write(tmp_path, "server/ps/extensions/b.py", "stmt = table.insert().values(x=1)\n")
    write(tmp_path, "server/ps/c.py", 'rows = conn.execute("SELECT id FROM ps_version")\nreturn Writes(rows=[Row("ps_version", None, {})])\n')
    write(tmp_path, "server/rules/d.py", 'conn.execute("INSERT INTO task ...")\n')  # 平台模块写平台表，不在此查
    hits = text.bypass(text.business_paths(tmp_path / "server"))
    assert sorted(h.split(":")[0].rsplit("/", 1)[1] for h in hits) == ["a.py", "b.py"]
