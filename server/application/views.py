"""申请的查询给大模型的一面（agent-tools.md 第 4 节）：参数、返回都用业务名称，数据来自页面共用的查询。"""
from server import views as v
from server.registration import Within
from server.rules import judge

APP, STUDENT, PROGRAM, ROUND = "申请", "学生", "申请项目", "申请批次"
SUMMARY = ("申请", "学生", "项目", "状态", "目标批次", "目标批次窗口", "剩余天数", "达标判断", "下一步")
APPLICATION_ID = v.text("申请 id，来自本次提问的返回或当前对象")


def summary(ctx, a: dict) -> dict:
    """一份申请在列表、详情和学生详情中相同的内容。"""
    r = a["target_round"]
    return {"申请": ctx.at.ref(APP, a["id"]), "学生": ctx.at.ref(STUDENT, a["student_id"]), "项目": ctx.at.ref(PROGRAM, a["program_id"]),
            **ctx.at.values(APP, a, ("状态",)),
            "目标批次": {**ctx.at.ref(ROUND, r["id"]), **ctx.at.values(ROUND, r, ("截止日期",))} if r else None,
            "目标批次窗口": a["round_window"], "剩余天数": a["days_left"], "达标判断": a["eligibility"],
            "下一步": a["next"] and a["next"]["text"]}


def judgements(ctx, aid: str) -> list[dict]:
    """每个已上线、作用于申请的活动现在能不能执行（当前用户有权限做的）。"""
    out: list[dict] = []
    if not ctx.mine(APP, aid):
        return out  # 归别人负责，只能查看
    for a in ctx.p.activities().values():
        if a.object == APP and a.targeted and ctx.released(a.id) and ctx.may(a.id):
            said = judge.judge(ctx.p, a.id, lambda a=a: judge.real(ctx.p, (APP, aid), ctx.conn, scope=ctx.scope))
            out.append({"编号": a.id, "名称": ctx.p.labels()["elements"][a.id]["name"], **{k: x for k, x in said.items() if x}})
    return out


def register(q) -> None:
    orders = [name for name, (_, check) in q.p.orders().items() if check["among"] == APP]
    states = q.p.object(APP).members["状态"]

    @q.view("application_list", v.params({"学生": v.text("可选。学生姓名或 id"), "状态": v.text("可选。申请状态", q.choices("application_list", "状态")),
                                          "排序": v.text("可选。按模型中的排序规则排列；使用时必须填学生", orders)}),
            (*SUMMARY, "排序结果"), maps={"学生": "student", "状态": "status"}, own=("排序",))
    def applications(ctx, args):
        if args.get("排序") and not args.get("学生"):
            raise v.invalid([v.error("学生", "按规则排序时须填写学生")])
        student = ctx.one(STUDENT, args["学生"]) if "学生" in args else None
        rows = ctx.query("application_list", student=student, status=states.key_of(args["状态"]) if "状态" in args else None)["applications"]
        more = {}
        if rows and args.get("排序"):
            try:
                ids = judge.rank_real(ctx.p, args["排序"], [a["id"] for a in rows], ctx.conn, ctx.scope)
                left = [ctx.at.ref(APP, a["id"]) for a in rows if a["id"] not in ids]
                rows = sorted(rows, key=lambda a: ids.index(a["id"]) if a["id"] in ids else len(ids))
                more = {"排序结果": {"结果": "已确定", "规则": args["排序"], **({"不参与排序": left} if left else {})}}
            except judge.CannotRank as ex:
                more = {"排序结果": {"结果": "未定义", "规则": args["排序"], "原因": str(ex)}}
        return v.Listing(rows, lambda a: summary(ctx, a), more)

    @q.view("application_detail", v.params({"申请": APPLICATION_ID}, ("申请",)),
            (*SUMMARY, "所选分支", "未达标原因", "可选批次", "材料清单", "清单是否已发出", "要求变化", "活动判断"), maps={"申请": "id"})
    def detail(ctx, args):
        d = ctx.query("application_detail", id=args["申请"])
        changes = d["requirement_changes"] if ctx.can("requirement_item_names") else []
        names = ctx.query("requirement_item_names", items=[x["item"] for x in changes]) if changes else {}
        return {**summary(ctx, d), "所选分支": d["selected_stream"] or None, "未达标原因": d["ineligible_reason"],
                "可选批次": [ctx.at.values(ROUND, r, ("批次名称", "适用申请人", "开放日期", "截止日期", "滚动录取")) for r in d["rounds"]],
                "材料清单": [{**ctx.at.values("清单项", i, ("材料", "清单项类型")), "最终版本": ctx.at.ref_or_none("PS 版本", i["final_version"]),
                          "客户确认日期": i["confirmed_on"]} for i in d["checklist"]],
                "清单是否已发出": "是" if d["checklist_sent"] else "否",
                "要求变化": [{"要求项": names[x["item"]], "原值": x["old_value"], "新值": x["new_value"], "日期": x["synced_at"]}
                         for x in changes],
                "活动判断": judgements(ctx, d["id"])}

    @q.query("application_summaries", Within(APP))
    def summaries(ctx, student):
        """学生详情中的申请，每条与申请列表相同。"""
        return [summary(ctx, a) for a in ctx.query("application_list", student=student)["applications"]]

    @q.component("申请", "application", {"id": v.text("申请 id")}, (APP,), ("id",))
    def card(ctx, args):
        a = ctx.query("application_card", id=ctx.one(APP, args["id"]))
        return a, "，".join(x for x in (ctx.at.ref(APP, a["id"])["名称"], states.name_of(a["status"]), a["next"] and f"下一步：{a['next']['text']}") if x)
