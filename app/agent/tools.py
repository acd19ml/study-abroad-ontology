"""把 semantic.py 的 6 个查询包成函数调用（OpenAI 兼容的 tools 定义）。

读模型运行的代码（ADR 0003）：描述的骨架是通用的，示例在加载时从模型取，不参照金标题目（Q-106）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from semantic import M  # noqa: E402
from instances import I  # noqa: E402

EX = M.examples()

S = {"type": "string"}
TOOLS = [
    {"name": "search",
     "description": "按文字在业务语义模型中定位元素，匹配名称、术语、别名和说明。通常是第一步。查不到时返回最接近的业务能力及其边界。",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string", "description": "关键词，用业务说法，如" + "".join(f"“{w}”" for w in EX["terms"])},
         "types": {"type": "array", "items": S,
                   "description": "可选，只找这些类型：业务活动、规则、业务事实、业务对象、记录属性、状态、决策场景、方案、业务能力、业务术语、策略、事件、角色"}},
         "required": ["query"]}},
    {"name": "browse",
     "description": "目录导航：不给 id 时列出价值流和全部业务能力（含边界）；给业务能力 id 列出其业务活动；给业务流 id 列出活动顺序；给业务对象 id 列出成员和关系。search 找不到时用。",
     "parameters": {"type": "object", "properties": {"id": S}}},
    {"name": "get",
     "description": "按编号读取一个元素的全部内容和出处（PRD 编号、事实源编号）。规则、业务事实、业务活动会注明判定方式和判定需要的概念。关联元素只给编号和名称，需要时再 get。",
     "parameters": {"type": "object", "properties": {
         "id": {"type": "string", "description": f"元素编号，如 {EX['act']}；成员形如 对象编号/成员名，如 {EX['obj']}/状态"}},
         "required": ["id"]}},
    {"name": "explore",
     "description": "关系探索：列出与某元素相连的元素。direction=in 表示“谁引用了它”（找某类变化影响哪些规则、活动、事实时用），out 表示“它引用了谁”。模型只说明类型之间的关系，不含具体的业务数据。",
     "parameters": {"type": "object", "properties": {
         "id": S, "direction": {"type": "string", "enum": ["in", "out", "both"]},
         "kinds": {"type": "array", "items": S,
                   "description": "可选，只看这些关系类别：组合、引用、关联、约束、触发、所属、输入输出、状态转换、条件引用、角色、包含、术语"},
         "depth": {"type": "integer", "description": "1 或 2，默认 1"}},
         "required": ["id"]}},
    {"name": "check_action",
     "description": "动作判定：在给定的假设情境下，某个业务活动（或对某个业务对象的修改）能不能做。系统按模型中写成受限表达式的前置条件和规则判定，返回 允许 / 拒绝 / 转人工 / 提示 / 需要补充信息，以及命中的规则、出处、只能由 AI 理解的规则和命中的决策场景。凡是“能不能做、该不该拦”的结论都必须来自它。",
     "parameters": {"type": "object", "properties": {
         "target": {"type": "string", "description": "业务活动编号；修改业务对象本身时给业务对象编号"},
         "situation": {"type": "object",
                       "description": "情境：键是“对象名.成员名”（成员可以是状态、记录属性、业务事实），或规则要求的“参数.名称”；题目说明未录入的记录属性传 null，不知道的概念不要传；取值要用模型中的取值（如“是”“否”）。业务事实可以直接给出，也可以给出其口径需要的数据由系统计算。关联对象的集合（get 的“判定需要的概念”中标为“集合”的）传记录列表，每条记录用“关联对象名.成员名”作键，如 {\"对象名.关联对象名\": [{\"关联对象名.成员名\": null}]}；没有记录传 []。"}},
         "required": ["target"]}},
    {"name": "compute_fact",
     "description": "事实计算：在给定的假设情境下，按模型口径计算一个业务事实的取值（如 " + EX["fact"] + "）；也可计算计算规则（如排序规则），此时 fact 传规则编号，situation 传该规则要排序的对象的记录列表，每条带 id。返回结果、口径和出处；信息不足时返回需要补充的概念。",
     "parameters": {"type": "object", "properties": {
         "fact": {"type": "string", "description": "业务事实编号，或“对象名.事实名”"},
         "situation": {"type": "object", "description": "情境，写法同 check_action"}},
         "required": ["fact"]}},
    {"name": "list_instances",
     "description": "读业务数据：列出某类业务对象的实例（每条给 id、标识、关键状态）。给 related_to 时只列与该实例经模型中的对象关系相连的实例（关系名见 browse 对象）。指代要落到具体实例时先用它找候选。",
     "parameters": {"type": "object", "properties": {
         "object": {"type": "string", "description": f"业务对象名称或编号，如 {EX['obj']}"},
         "related_to": {"type": "object", "description": "可选：{\"object\": 业务对象名称或编号, \"id\": 实例 id}",
                        "properties": {"object": S, "id": S}},
         "text": {"type": "string", "description": "可选：按标识中的文字过滤"}},
         "required": ["object"]}},
    {"name": "get_instance",
     "description": "读业务数据：读一个实例的全部记录属性和状态、经对象关系相连的实例，以及按模型口径算出的业务事实。回答“这一稿现在怎样、还差什么”这类问题时用；数据中的取值就是业务现状，不要自己推测。",
     "parameters": {"type": "object", "properties": {"object": S, "id": S}, "required": ["object", "id"]}},
    {"name": "offer_choices",
     "description": "给使用者显示可点选的实例组件（如某实例经关系相连的一组实例），使用者点选后该实例成为对话焦点。指代有多个候选、或使用者要选对象时用它，不用文字反问。",
     "parameters": {"type": "object", "properties": {
         "object": {"type": "string", "description": "业务对象名称或编号"},
         "ids": {"type": "array", "items": S, "description": "要显示的实例 id（来自 list_instances）"},
         "note": {"type": "string", "description": "可选：一句话说明请选什么"}},
         "required": ["object", "ids"]}},
]


def call(name: str, args: dict) -> str:
    try:
        if name == "search":
            r = M.search(args["query"], args.get("types"))
        elif name == "browse":
            r = M.browse(args.get("id"))
        elif name == "get":
            r = M.get(args["id"])
        elif name == "explore":
            r = M.explore(args["id"], args.get("direction", "both"), args.get("kinds"), args.get("depth", 1))
        elif name == "check_action":
            r = M.check_action(args["target"], args.get("situation"))
        elif name == "compute_fact":
            r = M.compute_fact(args["fact"], args.get("situation"))
        elif name == "list_instances":
            r = I.list(args["object"], args.get("related_to"), args.get("text"))
        elif name == "get_instance":
            r = I.get(args["object"], args["id"])
        elif name == "offer_choices":
            items = I.briefs(args["object"], args.get("ids") or [])
            r = {"已显示": len(items), "说明": "组件已显示给使用者，等使用者点选；回答中简短说明请选哪一个即可"} if items else {"错误": "没有找到这些实例"}
        else:
            r = {"错误": f"没有工具 {name}"}
    except Exception as e:  # 参数格式错误等，原样告诉调用方
        r = {"错误": f"{type(e).__name__}: {e}"}
    return json.dumps(r, ensure_ascii=False, indent=1, default=str)


def openai_tools() -> list[dict]:
    return [{"type": "function", "function": t} for t in TOOLS]
