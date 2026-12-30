"""回答保存成文字时，引用换成的值要读得懂（ask-ai-answer.md 第 3 节）。"""
from server.answer_text import answer_text


def test_a_yes_or_no_says_what_it_is_about_unless_the_text_already_does():
    def ref(n, name, value="是"):
        return {"n": n, "ref": f"t1.{name}", "ok": True, "source": "tool", "value": value}
    refs = [ref(1, "材料齐了"), ref(2, "已发出", "否"), ref(3, "是否超长"), ref(4, "已上线"), ref(5, "齐了"), ref(6, "材料齐了", "否")]
    said = "[[1]]，[[2]]，都办了。第 1 稿[[3]]。已经上线：[[4]]，齐了（[[5]]），材料齐了[[6]]。"
    assert answer_text([{"type": "text", "para": 1, "markdown": said, "refs": refs}]) == (
        "材料齐了：是，已发出：否，都办了。第 1 稿是否超长：是。已经上线：是，齐了（是），材料齐了：否。")
