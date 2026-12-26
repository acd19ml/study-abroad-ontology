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
