"""各模块的清单（工单 43）：由代码得出，对不上的报出来。用一小段假代码测，不依赖业务内容。"""
from server.gate import inventory as I
from server.gate import structure

from .test_structure import write


def source(tmp_path, files, tables):
    return I.Source(write(tmp_path / "server", files), tables)


def test_tables_go_by_their_present_name_and_dropped_ones_are_gone(tmp_path):
    write(tmp_path, {"0001_a.sql": 'CREATE TABLE one (id int);\nCREATE TABLE "two" (id int);', "0002_b.sql": "ALTER TABLE one RENAME TO three;\nDROP TABLE two;"})
    assert structure.all_tables(tmp_path) == {"three"}


def test_a_table_is_written_by_exactly_one_module(tmp_path):
    src = source(tmp_path, {
        "box/__init__.py": 'def put(c):\n    c.execute("INSERT INTO box (id) VALUES (1)")\n',
        "lid/__init__.py": 'def open_(c):\n    c.execute("UPDATE box SET open = true")\n    c.execute("SELECT 1 FROM lid")\n'}, {"box", "lid"})
    writers, readers = src.tables()
    assert writers["box"] == {"box", "lid"} and readers["lid"] == {"lid"}
    assert I.single(writers, {"box", "lid"}) == ["表 box 由几个模块写入：box、lid", "表 lid 没有模块写入"]


def test_settings_exits_and_caches_are_found_in_the_code(tmp_path):
    src = source(tmp_path, {
        "box/__init__.py": 'import os\nimport httpx\n\ndef f(store):\n    return os.environ["BOX_SIZE"], store.key("box", "1")\n',
        "lid/__init__.py": 'import os\nSIZE = os.environ.get("BOX_SIZE")\nWORD = "SHOUTING"\n'}, set())
    assert src.settings() == {"BOX_SIZE": {"box", "lid"}} and src.network() == {"box"} and src.keys() == {"box": {"box"}}


def test_the_module_table_agrees_with_the_folders_and_the_tables_written(tmp_path):
    root = write(tmp_path, {"box/__init__.py": "", "lid/__init__.py": "", "gate/__init__.py": "", "scope.py": "", "registration.py": ""})
    row = lambda t: ("表", t)  # noqa: E731
    found = {"box": {I.DATA: [("box", "", *row("box")[:1], "box", "")]}, "lid": {}}
    doc = "## 5. 模块划分\n\n| 模块 | 职责 | 写入的表 |\n|---|---|---|\n| `box` 盒 | 存 | `box`、`old` |\n| `cup` 杯 | 装 | — |\n| `scope` | 看 | — |\n| `registration` | 记 | — |\n\n## 6. 其他\n"
    assert I.modules(doc, found, root) == ["模块表没有 lid", "模块表的 cup 在代码中没有", "box 写入的表与模块表不同：old"]
