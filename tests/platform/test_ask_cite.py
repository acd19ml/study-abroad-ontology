"""行内引用解析（回答协议第 3 节）：一段文字中的 [[…]] 按本问的工具返回、焦点对象、模型元素解析；解析不到的标“无依据”。"""
from server.ask_ai.cite import resolve

RETURNS = {
    "t1": {"判定": "不能执行", "对象": {"类型": "甲单", "id": "o1"}, "结果": [{"名称": "第一"}, {"名称": "第二"}]},
    "t2": {"取值": 12},
}
FOCUS = {"f1": {"类型": "甲单", "id": "o1", "名称": "一号甲单"}}
ELEMENTS = {"act.t.close": "关闭甲单", "obj.t.order/amount": "甲单.金额"}


def describe(ids):
    return {i: ELEMENTS[i] for i in ids if i in ELEMENTS}


def run(text):
    return resolve(text, RETURNS, FOCUS, describe)


def test_a_top_level_item_of_a_tool_return_resolves_to_its_value():
    r = run("系统判定为[[t1.判定]]。")
    assert r["markdown"] == "系统判定为[[1]]。"
    assert r["refs"] == [{"n": 1, "ref": "t1.判定", "ok": True, "source": "tool", "return": "t1", "value": "不能执行"}]


def test_deeper_paths_go_by_key_or_by_position_counted_from_one():
    r = run("第二项是[[t1.结果.2.名称]]，对象是[[t1.对象.id]]。")
    assert [x["value"] for x in r["refs"]] == ["第二", "o1"]


def test_focus_objects_and_model_elements_resolve_with_their_names():
    r = run("[[f1]]现在不能[[act.t.close]]，看[[obj.t.order/amount]]。")
    assert [(x["source"], x["value"]) for x in r["refs"]] == [
        ("focus", {"类型": "甲单", "id": "o1", "名称": "一号甲单"}), ("element", "关闭甲单"), ("element", "甲单.金额")]


def test_made_up_paths_and_unknown_ids_are_marked_unsupported_in_place():
    r = run("取值[[t2.取值]]，另有[[t1.结果.5]]、[[t9.判定]]、[[act.t.nope]]。")
    assert [x["ok"] for x in r["refs"]] == [True, False, False, False]
    assert r["unsupported"] == 3
    assert all(x["value"] is None for x in r["refs"][1:])


def test_a_path_missing_one_level_resolves_only_when_there_is_a_single_place_it_can_mean():
    returns = {"t1": {"数据": {"甲": {"要求": {"分数": [{"最低": 6}], "备注": "x"}, "费用": {"备注": "y"}}}}}
    r = resolve("[[t1.甲.分数.1.最低]]，[[t1.甲.备注]]，[[t1.甲.最低]]", returns, {}, describe)
    assert [(x["ok"], x["value"]) for x in r["refs"]] == [(True, 6), (False, None), (False, None)]
