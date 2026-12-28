"""合入检查：业务活动的执行方式与授权表一致（工单 34）。"""
def test_the_way_an_activity_is_carried_out_agrees_with_the_grants():
    """人工活动至少有一个角色能执行；AI、系统执行的列在允许系统执行的活动中（auth.md 第 7 节）。"""
    from server.auth.grants import Grants
    from server.gate import executors

    from .fake_app import P
    acts = P.activities()
    human = next(i for i, a in acts.items() if a.raw.get("executor") == "human")
    system = next(i for i, a in acts.items() if a.raw.get("executor") == "system")
    raw = {"permissions": {"box:do": {"name": "做", "interfaces": [human.rpartition(".")[2]]}},
           "roles": {"keeper": {"name": "保管", "permissions": ["box:do"]}}, "public": [], "signed_in": [], "system": [system]}
    assert executors(P, Grants.of(raw), {human, system}) == []
    assert [human in x for x in executors(P, Grants.of({**raw, "permissions": {"box:do": {"name": "做"}}}), {human, system})] == [True]
    assert [system in x for x in executors(P, Grants.of({**raw, "system": []}), {human, system})] == [True]


def test_only_a_commit_wholly_inside_lab_skips_the_product_checks():
    from scripts.gate import lab_only
    assert lab_only(["lab/skills/a.py", "lab/designs/方案.md"])
    assert not lab_only(["lab/skills/a.py", "server/main.py"])
    assert not lab_only(["laboratory/a.py"])
    assert not lab_only([])  # 没有文件（如只改提交信息）时跑全部
