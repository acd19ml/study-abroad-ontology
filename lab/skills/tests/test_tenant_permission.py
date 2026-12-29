"""End-to-end checks for metagraph-tenant-permission on an invented library system."""
import csv
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "metagraph-tenant-permission" / "scripts"
REPO = "acme-lib-dsl"
DIR = "acme-user-permission"

ROLE = "*角色名称,*角色编码,角色描述,角色绑定的维度组名称,角色绑定的维度组编码,*角色状态,责任人,*角色类型,*应用服务编码,*是否删除,*数据初始化类型".split(",")
FUNC = "*功能点编码,*功能点名称,功能点描述,*应用服务编码,*是否删除".split(",")
PERM = "资源名称,*资源编码,操作名称,*操作编码,服务编码,*部署单元编码,*权限点类型,*权限点是否删除,权限点URL请求方式,权限点URL,权限点URL描述,权限点下url是否删除,*权限点归属".split(",")
RF = "*角色编码,角色名称,角色描述,*功能点编码,功能点名称,功能点描述,*是否删除".split(",")
PF = "*功能点编码,功能点名称,功能点描述,*权限点资源编码,*权限点操作编码,*权限点类型,*权限点部署单元名称,*是否删除".split(",")


def perm(res, op, url="", name="", owner="租户", gone="否"):
    return [res, res, name or op, op, "S001", "lib-ext", "API", gone, "POST", url, "", "否", owner]


def data():
    return {
        "角色": [ROLE,
               ["", "借阅专员", "LIB_CLERK", "1. 借书\n2. 还|书", "东区分馆", "EAST", "Y", "王小明", "BUSINESS_ROLE_OPERATE", "LIB", ""],  # 整体右移
               ["馆长", "LIB_HEAD", "", "", "", "Y", "王小明", "SYSTEM_ROLE_EMERGENCY", "LIB", "否", "1"],
               ["", "说明文字", "不是编码 王小明", "", "", "", "", "", "", "", ""]],
        "功能点": [FUNC, ["LIB_LOAN", "借阅办理", "登记和归还", "LIB", "否"], ["LIB_FINE", "罚款", "", "LIB", "否"], ["LIB_OLD", "旧功能", "", "LIB", "是"]],
        "权限点": [PERM, perm("loan", "save", "/a", "保存借阅单"), perm("loan", "save", "/b", "保存借阅单"), perm("loan", "drop", "/c"), perm("loan", "vend", "/d", owner="厂商")],
        "角色功能关系": [RF, ["LIB_CLERK", "借阅专员", "x\ny", "LIB_LOAN", "借阅办理", "", "否"], ["LIB_CLERK", "借阅专员", "", "BOOK_QUERY", "图书查询", "", "否"],
                   ["LIB_CLERK", "借阅专员", "", "LIB_OLD", "旧功能", "", "否"], ["LIB_TEMP", "临时工", "", "LIB_LOAN", "借阅办理", "", "否"], ["LIB_HEAD", "馆长", "", "LIB_LOAN", "", "", "是"]],
        "功权关系": [PF, ["LIB_LOAN", "", "", "loan", "save", "API", "lib-ext", "否"], ["LIB_FINE", "", "", "loan", "save", "API", "lib-ext", "否"],  # 同一权限点，两个功能点
                 ["LIB_LOAN", "", "", "loan", "save", "API", "lib-ext", "否"], ["LIB_LOAN", "", "", "book", "query", "API", "lib-core", "否"]],
    }


def dump(rows, enc="utf-8"):
    s = io.StringIO(newline="")
    csv.writer(s, lineterminator="\n").writerows(rows)
    return s.getvalue().encode(enc)


class TenantPermission(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.work, self.out = self.root / "work", self.root / "out"
        for d in (f"{REPO}/src/custom", "lib-service/src", "odd-dsl/src"):
            (self.work / d).mkdir(parents=True)
        (self.work / REPO / "dsl.json").write_text("{}")
        for r in ("lib-service", "odd-dsl"):
            (self.work / r / "pom.xml").write_text("<project><modules><module>a</module></modules></project>")
        self.tables(data())

    def tables(self, d, enc="utf-8"):
        base = self.work / REPO / DIR
        shutil.rmtree(base, ignore_errors=True)
        base.mkdir()
        for k, rows in d.items():
            (base / f"{k}.csv").write_bytes(dump(rows, enc))

    def run_(self, script, *args, code=0):
        r = subprocess.run([sys.executable, str(SCRIPTS / script), "--out", str(self.out), *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def scan(self, *args):
        return self.run_("scan.py", "--repos", str(self.work), "--dsl-marker", "dsl.json", *args)

    def extract(self, *args, code=0):
        return self.run_("extract.py", "--repo", REPO, "--tenant", "东城图书馆", *args, code=code)

    def check(self, code=0):
        return self.run_("check.py", "--repo", REPO, code=code)

    @property
    def doc(self):
        return self.out / REPO / "Permission.md"

    def edit(self, old, new):
        text = self.doc.read_text("utf-8")
        self.assertIn(old, text)
        self.doc.write_text(text.replace(old, new, 1), encoding="utf-8")

    def ready(self):
        self.scan()
        self.extract()
        self.edit("【概述待写】", "东城图书馆定义了借阅相关的角色。")
        return self.doc.read_text("utf-8")

    def test_repo_layer_needs_name_and_structure_to_agree(self):
        out = self.scan()
        self.assertIn(f"{REPO}：租户", out)
        self.assertIn("lib-service：标品", out)
        self.assertIn("odd-dsl：待定", out)
        self.assertIn("用户指定（脚本判断为待定）", self.scan("--layer", "odd-dsl=租户"))

    def test_only_tenant_repos_are_extracted(self):
        self.scan()
        self.assertIn("只提取租户仓", self.run_("extract.py", "--repo", "odd-dsl", "--tenant", "x", code=1))
        self.scan("--layer", "odd-dsl=租户")
        self.assertIn("没有找到 5 张权限表", self.run_("extract.py", "--repo", "odd-dsl", "--tenant", "x", code=1))

    def test_tables_are_found_by_header_not_by_name(self):
        base = self.work / REPO / DIR
        (base / "角色.csv").rename(base / "a.csv")
        (base / "模板.csv").write_bytes(b"PK\x03\x04excel")
        (base / "普通.csv").write_bytes(dump([["书名", "作者"]]))
        (base / "残缺.csv").write_bytes(dump([["角色名称", "角色类型"]]))
        out = self.scan()
        self.assertIn(f"角色：{DIR}/a.csv", out)
        self.assertIn("其他 CSV：1 个；不是文本的 CSV：1 个", out)
        self.assertIn("残缺.csv，像角色表，但缺少关键列", out)

    def test_document(self):
        text = self.ready()
        self.check()
        for line in (
            "| `LIB_CLERK` | 借阅专员 | 业务角色（`BUSINESS_ROLE_OPERATE`） | 东区分馆（`EAST`） | `Y` | `LIB` | 1. 借书 2. 还\\|书 | 2 | S1:2 |",
            "| `LIB_HEAD` | 馆长 | 系统角色（`SYSTEM_ROLE_EMERGENCY`） | — | `Y` | `LIB` | — | 0 | S1:3 |",
            "| `LIB_LOAN` | 借阅办理 | `LIB` | 登记和归还 | 2 | 2 | S2:2 |",
            "| `lib-ext$API$loan$save` | 保存借阅单 | loan | API | `S001` | 2 | 2 | S3:2、S3:3 |",
            "| `LIB_CLERK` | 借阅专员 | `BOOK_QUERY` | 图书查询 | 否 | S4:3 |",
            "| `LIB_FINE` | 罚款 | `lib-ext$API$loan$save` | 保存借阅单 | 是 | S5:3 |",
            "| `LIB_LOAN` | 借阅办理 | `lib-ext$API$loan$save` | 保存借阅单 | 是 | S5:2、S5:4 |",
            "| `LIB_LOAN` | 借阅办理 | `lib-core$API$book$query` | — | 否 | S5:5 |",
            "| 功能点 | `LIB_OLD` | 标记删除 | S2:4 |",
            "| 角色 → 功能点 | `LIB_CLERK → LIB_OLD` | 关系没有标记删除，但功能点 LIB_OLD 已标记删除 | S4:4 |",
            "- “功能点 → 权限点”用到 2 个权限点，其中 1 个非租户定义。",
        ):
            self.assertIn(line, text)
        self.assertIn("角色编码 LIB_TEMP 不在角色表中", text)
        self.assertIn("归属是“厂商”，不是“租户”", text)
        self.assertNotIn("王小明", text)

    def test_overview_survives_a_rerun(self):
        self.ready()
        self.extract()
        self.assertIn("东城图书馆定义了借阅相关的角色。", self.doc.read_text("utf-8"))

    def test_gb18030_gives_the_same_document(self):
        want = self.ready()
        self.tables(data(), "gb18030")
        self.assertEqual(self.ready_again(), want)

    def ready_again(self):
        self.scan()
        self.extract()
        return self.doc.read_text("utf-8")

    def test_missing_table_is_reported_not_guessed(self):
        d = data()
        del d["权限点"]
        self.tables(d)
        text = self.ready()
        self.check()
        self.assertIn("仓中没有找到权限点表。", text)
        self.assertIn("| `LIB_LOAN` | 借阅办理 | `lib-ext$API$loan$save` | — | 无法判断 |", text)

    def test_several_copies_of_a_table_need_a_choice(self):
        (self.work / REPO / "old").mkdir()
        shutil.copy(self.work / REPO / DIR / "角色.csv", self.work / REPO / "old/角色.csv")
        self.scan()
        self.assertIn("同一张表找到多份", self.extract(code=1))
        self.extract("--table", f"角色={DIR}/角色.csv")

    def test_check_finds_damage(self):
        self.scan()
        self.extract()
        self.assertIn("概述还没有写", self.check(code=1))
        self.edit("【概述待写】", "概述")
        self.check()
        good = self.doc.read_text("utf-8")
        for old, new, message in (
            ("| `LIB_FINE` | 罚款 | `lib-ext$API$loan$save` | 保存借阅单 | 是 | S5:3 |\n", "", "缺少 CSV 中的关系：LIB_FINE"),
            ("| 图书查询 | 否 |", "| 图书查询 | 是 |", "是否租户定义应为“否”"),
            ("概述", "由王小明维护", "出现了责任人列中的内容"),
            ("| 2 | 2 | S2:2 |", "| 3 | 2 | S2:2 |", "“权限点数”与第 5 章不一致"),
        ):
            self.doc.write_text(good, encoding="utf-8")
            self.edit(old, new)
            self.assertIn(message, self.check(code=1))

    def test_output_inside_a_repo_is_refused(self):
        self.out = self.work / REPO / "out"
        self.assertIn("不能放在代码仓内", self.run_("scan.py", "--repos", str(self.work), code=1))


if __name__ == "__main__":
    unittest.main()
