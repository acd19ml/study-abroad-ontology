"""门禁核对接口文档：提到的接口都在代码中；没有提到的不报，完整的清单由代码生成。"""
from server.gate import docs

SPEC = {"paths": {"/api/boxes": {"get": {}, "post": {}}, "/api/boxes/{box_id}": {"get": {}}, "/api/boxes/{id}/close": {"post": {}}}}
DOC = """## 1. 别的
`GET /not-an-interface`
## 2. 接口
| `GET /boxes?color=&size=`；`GET /boxes/{id}`（说明） | x |
| `POST /boxes`、`POST /boxes/{id}/close` | y |
### 2.1 小节
## 3. 迁移
`GET /neither`
"""


def test_a_matching_list_reports_nothing_whatever_the_parameters_are_called():
    assert docs.interfaces(DOC, SPEC) == []


def test_an_interface_the_code_does_not_have_is_reported():
    assert docs.interfaces(DOC.replace("`GET /boxes/{id}`", "`GET /lids/{id}`"), SPEC) == ["代码没有：GET /lids/{}"]


def test_broken_links_are_reported_and_progress_is_hinted(tmp_path):
    (tmp_path / "proposal").mkdir()
    a, b = tmp_path / "a.md", tmp_path / "proposal/b.md"
    a.write_text("见 [b](proposal/b.md#x)、[没有](c.md)、[网页](https://localhost/x)\n```\n[代码](d.md) 工单 7\n```\n工单 12 做完", encoding="utf-8")
    b.write_text("写入 box_table，见 `GET /boxes`", encoding="utf-8")
    assert docs.links([a, b], tmp_path) == ["a.md:1: 链接无效 c.md"]
    assert docs.hints([a, b], tmp_path) == ["a.md:5: 工单 12", "proposal/b.md:1: box_table", "proposal/b.md:1: `GET /"]
