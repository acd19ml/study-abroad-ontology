"""学生的查询给大模型的一面（agent-tools.md 第 4 节）：参数、返回都用业务名称，数据来自页面共用的查询。"""
from server import views as v

STUDENT, FACT = "学生", "背景事实"


def register(q) -> None:
    kinds = q.p.object(FACT).members["类别"]

    def parts(out):
        return out[FACT]

    @q.view("student_detail", v.params({"学生": v.text("学生姓名或 id"),
                                        "背景类别": v.choose("可选，可多选。不填时返回全部类别", q.choices("student_detail", "背景类别"))}, ("学生",)),
            (STUDENT, "建档日期", "学业状态", "学生身份", "负责顾问", FACT, "申请", "活动判断"), maps={"学生": "id"}, own=("背景类别",), parts=parts)
    def detail(ctx, args):
        sid = ctx.one(STUDENT, args["学生"])
        d, asked = ctx.query("student_detail", id=sid), args.get("背景类别")
        facts = {kinds.name_of(g["category"]): [{k: x for k, x in ctx.at.values(FACT, f).items() if x != v.UNFILLED and k != "类别"} for f in g["facts"]]
                 for g in d["facts"]}
        return {STUDENT: ctx.at.ref(STUDENT, sid), **ctx.at.values(STUDENT, d, ("建档日期", "学业状态", "学生身份")), "负责顾问": d["responsible_consultant"] or v.UNFILLED,
                FACT: {k: x for k, x in facts.items() if not asked or k in asked},
                "申请": ctx.query("application_summaries", student=sid) if ctx.can("application_summaries") else v.DENIED,
                "活动判断": v.judgements(ctx, STUDENT, sid)}
