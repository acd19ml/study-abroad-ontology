"""基于模型的测试执行器（工单 04 测试边界 2）：假 BA + 故意出错的假应用，报告要按元素 ID 分出通过、失败、无法测试。
对真实模型展开得全不全，要等业务接口接入（工单 06 起）才看得到。"""
import psycopg
import pytest
from fastapi.testclient import TestClient

from server import mbt
from server.db.migrate import migrate

from . import fake_app

SCHEMA = """
CREATE TABLE box (id serial PRIMARY KEY, color text, capacity int, status text NOT NULL CHECK (status IN ('open', 'sealed')),
  note text, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), updated_by uuid,
  row_version int NOT NULL DEFAULT 1, model_version text NOT NULL DEFAULT '');
CREATE TABLE item (id serial PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), weight int, label text,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), updated_by uuid,
  row_version int NOT NULL DEFAULT 1, model_version text NOT NULL DEFAULT '');
CREATE TABLE lid (id serial PRIMARY KEY, box_id int NOT NULL UNIQUE REFERENCES box(id), material text);
CREATE TABLE box_tag (id serial PRIMARY KEY, box_id int NOT NULL REFERENCES box(id), tag text NOT NULL);
CREATE TABLE fact_box_inspected (box_id int PRIMARY KEY REFERENCES box(id), value text NOT NULL);
"""


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    import uuid
    from tests.conftest import ADMIN_URL
    name = "test_" + uuid.uuid4().hex[:12]
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    url = ADMIN_URL.rsplit("/", 1)[0] + "/" + name
    try:
        migrate(url)
        with psycopg.connect(url, autocommit=True) as c:
            c.execute(SCHEMA)
        client = TestClient(fake_app.build(url))
        yield mbt.run(fake_app.P, client.app.openapi(), url,
                      lambda role, method, path, body: client.request(method, path, json=body, headers={"x-role": role}),
                      registry=client.app.state.registry)
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


def status(report, element):
    return report[element]["status"]


@pytest.mark.parametrize("element", ["act.t.seal", "act.t.resize", "act.t.make_box", "act.t.add_item"])
def test_correct_implementations_pass(report, element):
    assert status(report, element) == "pass", report[element]


@pytest.mark.parametrize("element,why", [
    ("act.t.relabel", "反例应拦下（409），接口返回 200"),  # 绕过入口：反例没被拦下
    ("act.t.relabel", "授权：operator"),  # 绕过入口：没查权限
    ("act.t.paint", "color"),  # 写了后置结果以外的列
    ("act.t.shout", "evt.t.extra"),  # 多发事件
    ("act.t.flip", "状态"),  # 状态转换不对
    ("act.t.dump", "删除了后置结果以外的 item 行"),  # 删了没有声明的行（Q-239）
])
def test_faulty_implementations_fail_with_the_reason(report, element, why):
    assert status(report, element) == "fail"
    assert any(why in d for d in report[element]["details"]), report[element]


def test_an_optional_value_that_is_accepted_but_not_stored_fails(report):
    assert status(report, "act.t.restyle") == "fail"
    assert any("“备注”" in d and "box.note" in d for d in report["act.t.restyle"]["details"]), report["act.t.restyle"]


def test_a_declared_write_that_no_case_reaches_is_listed(report):
    assert status(report, "act.t.refit") == "pass", report["act.t.refit"]
    assert report["act.t.refit"]["unwritten"] == ["盒子.备注"] and report["act.t.resize"]["unwritten"] == []


def test_activity_without_an_implementation_edge_is_untestable(report):
    assert status(report, "act.t.ghost") == "untestable"
    assert "实现边" in report["act.t.ghost"]["details"][0]


@pytest.mark.parametrize("rule", ["rule.t.max_capacity", "rule.t.odd_note"])
def test_constraints_are_exercised_through_the_interface(report, rule):
    assert status(report, rule) == "pass", report[rule]


def test_constraint_not_enforced_by_one_implementation_fails_both(report):
    # 绕过入口的实现不执行约束：规则与该活动都记失败；经入口的封箱照常拒绝
    assert status(report, "rule.t.small_sealed") == "fail"
    assert all("act.t.relabel" in d for d in report["rule.t.small_sealed"]["details"] if "应拒绝" in d)
    assert any("rule.t.small_sealed" in d for d in report["act.t.relabel"]["details"])


def test_object_constraint_on_a_new_instance_is_exercised_through_the_request_body(report):
    """新建实例的活动（如录入一条事实）：约束读到的新实例成员由请求体给出，不预先建库中的行（Q-238）。"""
    assert status(report, "rule.t.no_banned_label") == "pass", report["rule.t.no_banned_label"]
    assert not any("走不到" in d for d in report["act.t.name_item"]["details"]), report["act.t.name_item"]


def test_policy_registration_is_exercised(report):
    assert status(report, "pol.t.label_on_seal") == "pass", report["pol.t.label_on_seal"]


def test_policy_whose_target_is_not_implemented_is_untestable(report):
    assert status(report, "pol.t.not_built") == "untestable"


def test_item_scope_constraint_expects_the_item_withheld_not_a_rejection(report):
    """逐项约束（Q-232）：违反时活动照常成功，回执列出不写的项；漏标逐项的实现记失败。"""
    assert status(report, "rule.t.keep_named") == "pass", report["rule.t.keep_named"]
    assert status(report, "rule.t.keep_named_raw") == "fail"
    assert any("不写" in d for d in report["rule.t.keep_named_raw"]["details"]), report["rule.t.keep_named_raw"]


def test_system_activity_runs_through_the_task_handler_with_a_generated_extension(report):
    """由系统执行的活动（Q-236）：经任务处理函数执行，扩展点按签名生成假实现；写出后置结果以外的列记失败。"""
    assert status(report, "act.t.measure_sys") == "pass", report["act.t.measure_sys"]
    assert status(report, "act.t.measure_bad") == "fail"
    assert any("color" in d for d in report["act.t.measure_bad"]["details"]), report["act.t.measure_bad"]


def test_activity_requested_by_a_person_and_run_by_the_system_goes_through_the_task_handler(report):
    """顾问发起、系统执行（Q-238）：经任务入口执行；目标为新实例的所属实例，输入按接口请求体字段的 title 给样例值。"""
    assert status(report, "act.t.queue_item") == "pass", report["act.t.queue_item"]
    assert report["act.t.queue_item"]["details"] == [], report["act.t.queue_item"]


def test_system_activity_without_a_handler_is_untestable(report):
    assert status(report, "act.t.not_built") == "untestable"
