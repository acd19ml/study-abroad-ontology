"""需求文档的检查（需求标准第 5 节）：每种不合格各举一例。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import check_prd as prd  # noqa: E402

QUESTIONS = "## Q-001：一\n\n### Q-002 二\n\n| Q-003 | 三 |\n"
DOC = """## 5. 用户故事与验收标准
**US-0101 甲**
作为保管人，我想要存盒子，以便取用。
- AC1：能存（Q-001）。
- AC2：按 BR-01 存。
{more}
**US-0102 乙**
作为保管人，我想要取盒子，以便使用。
- AC1：能取。
- 出处：Q-002

## 6. 业务规则清单
| BR-01 | 先登记再存 | Q-003 | US-0101 |

## 8. 发布计划
| 发布 1 | US-0101、US-0102{plan} |

## 9. 未决问题
已关闭的编号不再使用：OQ-01。

| OQ-02 | 盒子多大（{refs}） | US-0101 |
"""


def check(more="", plan="", refs="OQ-01", doc=DOC):
    return prd.check(doc.format(more=more, plan=plan, refs=refs), QUESTIONS)


def test_a_document_that_follows_the_standard_passes():
    assert check() == ([], [])


def test_each_kind_of_mistake_is_reported():
    assert check("- AC1：又一条（Q-001）。")[0] == ["US-0101-AC1 编号重复"]
    assert check("- AC3：没说是谁提的。")[0] == ["US-0101-AC3 没有出处"]
    assert check(refs="Q-009、BR-07、US-0101-AC8")[0] == ["引用的 BR-07 不存在", "引用的 Q-009 不存在", "引用的 US-0101-AC8 不存在"]
    assert check("\n**US-0103 丙**\n作为保管人，我想要丢盒子。\n- AC1：能丢（Q-001）。")[0] == ["US-0103 没有排期，也没有写暂不做的理由"]


def test_long_items_and_technical_words_are_only_hinted():
    wrong, hints = check("- AC3：" + "长" * 201 + "（Q-001）。\n- AC4：写入 box_table（Q-001）。")
    assert wrong == [] and [h.split(" ")[0] for h in hints] == ["US-0101-AC3", "US-0101-AC4"]
