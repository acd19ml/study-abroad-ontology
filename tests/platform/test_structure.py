"""门禁的结构检查（工单 24）：下层引用上层、业务模块互相引用、跨模块读取没写在 queries.py 或没登记，都要报出来。"""
from server.gate import structure as G

TABLES = {"application", "student", "ps_version"}
OWNED = {"ps": {"ps_version"}, "application": {"application"}, "student_profile": {"student"}, "program_knowledge": set()}


def write(root, files):
    for name, text in files.items():
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    return root


def test_a_lower_layer_may_not_import_an_upper_one_nor_one_business_module_another(tmp_path):
    root = write(tmp_path, {
        "rules/__init__.py": "from server.activity import invoke\n",  # 平台能力引用应用层
        "activity/__init__.py": "from server import rules\n",
        "web/__init__.py": "from server.activity import invoke\n",
        "web/app.py": "",
        "ps/__init__.py": "def f():\n    from server.query import Queries\n",  # 函数内的引用也算
        "ps/api.py": "from server import web\nfrom server.application.api import mount\n",  # 接口之间也不能跨业务模块
        "application/__init__.py": "import server.web\n",
        "application/api.py": "from server.web import app\n",  # 接口层引用组装
        "main.py": "from server.web import app\nfrom server import ps\n"})
    hits = [h.partition("/")[2] and h.replace(str(root) + "/", "") for h in G.imports(root)]
    assert [h.split(": ")[0] for h in hits] == ["application/__init__.py:1", "application/api.py:1", "ps/__init__.py:2", "ps/api.py:2",
                                                "rules/__init__.py:1"]


def test_reading_another_modules_table_belongs_in_queries_and_is_declared(tmp_path):
    root = write(tmp_path, {
        "ps/__init__.py": 'def f(c):\n    c.execute("SELECT 1 FROM application")\n    c.execute("SELECT 1 FROM ps_version")\n',
        "ps/queries.py": 'SQL = "SELECT 1 FROM ps_version v JOIN student s ON true"\n\n'
                         'def undeclared(c):\n    c.execute(SQL)\n\n'
                         '@reads("student")\ndef declared(c):\n    c.execute(SQL)\n\n'
                         '@reads("application")\ndef stale(c):\n    c.execute("SELECT 1 FROM ps_version")\n'})
    hits = [h.replace(str(root) + "/", "") for h in G.reads(root, OWNED, TABLES)]
    assert hits == ["ps/__init__.py:1: 读取其他模块的表 application，应写在 ps/queries.py", "ps/queries.py:3: undeclared 读取了 student，没有登记",
                    "ps/queries.py:11: stale 登记了 application，没有读取"]
