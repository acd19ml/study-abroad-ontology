"""门禁核对接口清单（工单 18）：实现设计列出的接口与代码生成的 OpenAPI 一致，两边多出的都报出来。"""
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


def test_differences_are_reported_on_both_sides():
    got = docs.interfaces(DOC.replace("`GET /boxes/{id}`", "`GET /lids/{id}`"), SPEC)
    assert any("文档没有" in x and "GET /boxes/{}" in x for x in got) and any("代码没有" in x and "GET /lids/{}" in x for x in got)
