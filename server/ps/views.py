"""PS 稿件的查询给大模型的一面（agent-tools.md 第 4 节）：参数、返回都用业务名称，数据来自页面共用的查询。"""
from server import views as v

APP, VERSION = "申请", "PS 版本"
MEMBERS = ("版本号", "来源", "语言", "状态", "词数", "字符数")


def register(q) -> None:
    @q.view("ps_of_application", v.params({"申请": v.text("申请 id，来自本次提问的返回或当前对象")}, ("申请",)), ("申请", "版本"), maps={"申请": "id"})
    def drafts(ctx, args):
        found = ctx.query("ps_of_application", id=args["申请"])["versions"]
        return {"申请": ctx.at.ref(APP, args["申请"]), "版本": [
            {"版本": ctx.at.ref(VERSION, x["id"]), **ctx.at.values(VERSION, x, (*MEMBERS, "学生核对确认")),
             "是否当前版本": "是" if x["is_current"] else "否", "创建时间": x["created_at"]} for x in found]}

    @q.view("ps_version_detail", v.params({"版本": v.text("PS 版本 id，来自“申请的 PS”"),
                                           "含正文": v.flag("可选，默认 false。只有回答需要稿件原文时填 true")}, ("版本",)),
            ("版本", "申请", *MEMBERS, "是否超长", "各回答", "正文", "活动判断"), maps={"版本": "id"}, own=("含正文",))
    def detail(ctx, args):
        d, whole = ctx.query("ps_version_detail", id=args["版本"]), args.get("含正文")
        over = d["over_limit"]
        return {"版本": ctx.at.ref(VERSION, d["id"]), "申请": ctx.at.ref(APP, d["application_id"]), **ctx.at.values(VERSION, d, MEMBERS),
                "是否超长": over and {"结果": over["value"], "依据": over["basis"]},
                "各回答": [ctx.at.values("PS 回答", x, ("序号", "词数", *(["回答正文"] if whole else []))) for x in d["answers"]],
                **({"正文": d["body"]} if whole else {}), "活动判断": v.judgements(ctx, VERSION, d["id"])}
