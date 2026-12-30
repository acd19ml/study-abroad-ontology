"""查询接口的返回结构：学生详情（server/shapes.py）。"""
from server import shapes as s

FACT, SOURCE = "背景事实", "背景原文"


def student_detail(p, columns: tuple) -> dict:
    x = s.Shapes(p)
    fact = x.of(FACT, *columns, corrections=s.rows("更正记录", x.of("更正记录", "corrected_at", "old_content", "new_content")),
                source_texts=s.rows("依据的原文 id", {"type": "string"}))
    return x.of("学生", "id", "name", "distinction", "created_on", "study_status", "applicant_type", "surname_en", "given_name_en", "status", "archived_at", "archive_mode", "row_version", shown_name=s.text("显示的名称：有同名学生时带区分说明或建档日期"), responsible_consultant=s.text("负责顾问的登录名"),
                facts=s.rows("按类别分组的背景事实", s.fields(category=x.member(FACT, "category"), facts=s.rows(FACT, fact))),
                source_texts=s.rows(SOURCE, x.of(SOURCE, "id", "pasted_at", "text", "source", file=s.maybe(s.text("上传文件的 id")))),
                editable=s.flag("由当前用户负责，可以修改"),
                drafts=s.rows("还没确认的提取草稿", s.mapping("提取草稿")))
