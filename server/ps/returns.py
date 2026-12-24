"""查询接口的返回结构：申请的 PS、PS 版本详情（server/shapes.py）。"""
from server import shapes as s

VERSION = "PS 版本"
COLUMNS = ("id", "version_no", "origin", "language", "status", "word_count", "char_count", "student_reviewed_on", "created_at")


def ps_of_application(p) -> dict:
    x = s.Shapes(p)
    return s.fields("申请的 PS", document=s.maybe(s.text("PS 文档 id")),
                    versions=s.rows("各版本，新的在前", x.of(VERSION, *COLUMNS, is_current=s.flag("是不是当前版本"), actions=s.ACTIONS)),
                    next=s.NEXT, editable=s.flag("由当前用户负责，可以修改"), actions=s.ACTIONS)


def ps_version_detail(p) -> dict:
    x = s.Shapes(p)
    return x.of(VERSION, *COLUMNS, "body", ps_document_id=s.text("PS 文档 id"), application_id=s.text("申请 id"),
                answers=s.rows("各回答", x.of("PS 回答", "seq", "answer_text", "word_count")),
                file=s.maybe(s.fields("来源文件", id=s.text("文件 id"), name=s.text("文件名"))),
                over_limit=s.maybe(s.fields("是否超长", value=s.text("判断结果"), basis=s.mapping("判断依据"), computed_at=s.text("判断时间"))))
