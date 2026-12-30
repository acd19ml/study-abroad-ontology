"""项目知识库的查询给大模型的一面（agent-tools.md 第 4 节）：参数、返回都用业务名称，数据来自页面共用的查询。"""
from server import views as v
from server.program_knowledge.queries import item_name

SCHOOL, PROGRAM, REQ, ROUND = "学校", "申请项目", "项目要求", "申请批次"
# 内容 -> (项目要求上的成员, 子对象 -> 名称, 出处与待核对项归在这里的其他要求项)
SECTIONS = {
    "入学条件": (("最低申请条件", "全校一般入学要求", "预修课", "面试", "非本地生限制"), {"min_conditions": ("最低申请条件项", "各项最低成绩")}, ()),
    "语言要求": (("语言成绩是否需要", "语言要求", "语言豁免条件"), {"language_scores": ("语言成绩要求", "各考试")}, ()),
    "材料": ((), {"materials": ("材料要求", "各项材料"), "documents": ("文书要求", "PS 以外的文书")}, ()),
    "PS 要求": (("PS 作答方式", "PS 写作要点", "PS 词数上限", "每个回答的词数上限", "PS 字符数上限", "PS 长度要求确定程度", "PS 提交方式", "PS 附带要求"), {}, ()),
    "费用": (("学费", "申请费", "留位费", "奖学金"), {}, ()),
    "申请批次": ((), {"rounds": (ROUND, "各批次")}, ()),
    "项目概况": (("学制与修读方式", "授课语言", "学分", "课程", "项目特色与培养目标", "就业方向", "咨询邮箱"), {},
             ("program_name_en", "programme_code", "offering_unit")),
}
LIST_PARAMS = {"学校": v.text("可选。全称、英文名或简称"), "学院": v.text("可选。学院名称，包含匹配"),
               "名称": v.text("可选。项目中文或英文名称中的词，用空格分开，都出现才算"),
               "批次已截止": v.flag("可选。true 只列最新申请季各批次都已截止的，false 只列还有批次没截止的")}
FILTERS = {"学校": "school", "学院": "college", "名称": "name", "批次已截止": "closed"}  # 参数 -> 接口的参数名
SHOWN = 50  # 组件最多列出的项目数，其余到页面看
CONTENT = v.choose("可选，可多选。不填时返回各项目录和申请批次", SECTIONS)


def found(ctx, args: dict) -> list[dict]:
    """按条件找项目，每条带学校名称。学校写错时给出可选的学校，不返回未筛选的列表。"""
    out = ctx.query("program_list", **{key: args.get(name) for name, key in FILTERS.items()})
    rows = [{**p, "school_name": s["school_name"], "region": g["region"]} for g in out["groups"] for s in g["schools"] for p in s["programs"]]
    if not rows and args.get("学校") and not ctx.query("program_list", school=args["学校"])["groups"]:
        raise v.invalid([v.error("学校", f"没有学校“{args['学校']}”", [s["school_name"] for g in ctx.query("program_list")["groups"] for s in g["schools"]])])
    return rows


def program_of(ctx, args: dict) -> str:
    """项目参数（名称或 id）指的是哪一个。名称正好相同的优先。"""
    asked = args["项目"]
    if ctx.scope.visible(ctx.conn, PROGRAM, asked):
        return asked
    rows = found(ctx, {"名称": asked.replace("·", " "), "学校": args.get("学校")})
    same = [r for r in rows if asked in (r["program_name"], r["program_name_en"])]
    return ctx.only(PROGRAM, [r["id"] for r in same or rows], {k: args[k] for k in ("项目", "学校") if k in args})


def item_keys(p, section: str) -> set[str]:
    members, children, more = SECTIONS[section]
    return {p.object(REQ).members[m].column for m in members} | set(children) | set(more)


def content(ctx, d: dict, q: dict, section: str) -> dict:
    """一个分支的一项内容，附出处和待核对原因。"""
    members, children, _ = SECTIONS[section]
    out = ctx.at.values(REQ, q, members)
    for key, (obj, name) in children.items():
        out[name] = [ctx.at.values(obj, x) for x in q[key] if not (key == "materials" and x["category"] == "ps")]
    if section == "项目概况":
        out = ctx.at.values(PROGRAM, d, ("项目英文名称", "项目代码", "开设学院")) | out
    keys = item_keys(ctx.p, section)
    sources: dict[tuple, list[str]] = {}
    for x in q["sources"]:
        if x["item"].partition(":")[0] in keys:
            said = ctx.at.values("要求项出处", x, ("来源页面", "来源范围", "核实日期", "核实方式"))
            sources.setdefault(tuple(said.items()), []).append(item_name(ctx.p, x["item"]))
    cause = ctx.p.object("待核对项").members["原因类别"].name_of
    pending = [{"要求项": item_name(ctx.p, x["item"]), "原因": x["reason"], "原因类别": cause(x["cause"])} for x in q["pending"] if x["item"].partition(":")[0] in keys]
    who = ctx.p.object(ROUND).members["适用申请人"].name_of
    split = [{"要求项": item_name(ctx.p, x["item"]), "适用申请人": who(x["applicant_scope"]) if x["applicant_scope"] else "不限", "内容": x["content"] or "整项"}
             for x in q["by_applicant"] if x["item"].partition(":")[0] in keys]
    if split:
        out["按申请人身份"] = split
    return {**out, "出处": [{"要求项": names, **dict(said)} for said, names in sources.items()], "待核对原因": pending or None}


def filled(part: dict) -> bool:
    return any(x not in (None, "", [], v.UNFILLED) for k, x in part.items() if k not in ("出处", "待核对原因", "按申请人身份"))


def seasons(ctx, d: dict, season: str | None) -> list[dict]:
    """要看的申请季的各分支要求，缺省为最新一季。"""
    have = sorted({q["season"] for q in d["requirements"]}, reverse=True)
    if season and season not in have:
        raise v.invalid([v.error("申请季", f"没有申请季 {season} 的要求", have)])
    return [q for q in d["requirements"] if q["season"] == (season or have[0])] if have else []


def register(q) -> None:
    @q.view("program_list", v.params(LIST_PARAMS), ("项目", "英文名称", "学校", "学院", "申请季", "最近截止日期", "批次已截止", "待核对项数"),
            maps=FILTERS)
    def programs(ctx, args):
        return v.Listing(found(ctx, args), lambda r: {
            "项目": ctx.at.ref(PROGRAM, r["id"]), "英文名称": r["program_name_en"] or v.UNFILLED, "学校": r["school_name"], "学院": r["college"] or v.UNFILLED,
            "申请季": r["season"], "最近截止日期": r["next_deadline"] or (None if r["all_closed"] else v.UNFILLED), "批次已截止": r["all_closed"] if r["has_rounds"] else v.UNFILLED,
            "待核对项数": r["pending"]})

    def parts(out):
        return {k: [b.get(k) for b in out["按分支"]] for k in SECTIONS if any(k in b for b in out["按分支"])}

    @q.view("program_detail", v.params({"项目": v.text("项目名称或 id"), "学校": v.text("可选。项目名称对应多所学校时用"),
                                        "申请季": v.text("可选。YYYY-MM，默认最新一季"), "内容": CONTENT}, ("项目",)),
            ("项目", "学校", "申请季", "申请批次", "目录", "按分支"), maps={"项目": "id"}, own=("学校", "申请季", "内容"), parts=parts)
    def detail(ctx, args):
        d = ctx.query("program_detail", id=program_of(ctx, args))
        branches, asked = seasons(ctx, d, args.get("申请季")), args.get("内容")
        out = {"项目": ctx.at.ref(PROGRAM, d["id"]), "学校": ctx.at.ref(SCHOOL, d["school_id"]), "申请季": branches[0]["season"] if branches else v.UNFILLED}
        if not asked:
            rounds = [{**({"分支": q["stream"]} if q["stream"] else {}), **ctx.at.values(ROUND, r)} for q in branches for r in q["rounds"]]
            return out | {"申请批次": rounds, "目录": [{"内容": s, "有内容": any(filled(content(ctx, d, q, s)) for q in branches),
                                              "待核对": any(content(ctx, d, q, s)["待核对原因"] for q in branches)} for s in SECTIONS]}
        return out | {"按分支": [{"分支": q["stream"] or None, **{s: content(ctx, d, q, s) for s in asked}} for q in branches]}

    @q.component("项目要求", "requirement", {"id": v.text("项目 id"), "内容": v.choose("要显示的内容，不填时全部显示", SECTIONS)}, (PROGRAM, REQ), ("id",))
    def requirement(ctx, args):
        d = ctx.query("program_detail", id=ctx.one(PROGRAM, args["id"]))
        latest, shown = seasons(ctx, d, None), args.get("内容") or list(SECTIONS)
        keep = {"requirements": latest, "sections": [{"name": s, "items": sorted(item_keys(ctx.p, s))} for s in shown]}
        return {**d, **keep}, f"{ctx.at.ref(PROGRAM, d['id'])['名称']}，{latest[0]['season'] if latest else '还没有要求'}：{'、'.join(shown)}"

    @q.component("项目列表", "programs", {"筛选": {**v.params(LIST_PARAMS), "description": "与查询“项目列表”的参数相同"}}, (PROGRAM,), filters=FILTERS)
    def table(ctx, args):
        asked = args.get("筛选") or {}
        rows = found(ctx, asked)
        if not rows:
            raise v.absent(asked)
        said = "，".join(f"{k}：{'是' if x is True else '否' if x is False else x}" for k, x in asked.items())
        filters = {FILTERS[k]: x for k, x in asked.items()}
        return {"programs": rows[:SHOWN], "total": len(rows), "filters": filters}, f"{len(rows)} 个项目" + (f"（{said}）" if said else "")
