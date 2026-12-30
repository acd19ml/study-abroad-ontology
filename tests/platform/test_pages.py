"""页面的采集（semantic.md 第 2 节，Q-340）：从前端的页面清单和代码得出页面提供哪些业务活动，对不上的报出来。用假的页面测。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "model"))
import pages as P  # noqa: E402

LIST = [{"path": "/boxes/:id/:tab?", "name": "盒子详情", "needs": "box:read", "files": ["Box", "../components/lid"]},
        {"path": "/", "name": "首页", "menu": "首页", "needs": "box:read", "files": ["Home"], "also": ["/home"]}]
FILES = {"pages/Box.tsx": 'const SEAL = "act.t.seal";', "components/lid.tsx": 'x("act.t.open_lid")', "pages/Home.tsx": "", "pages/Box.test.tsx": '"act.t.gone"'}


def web(tmp_path, listed=LIST, files=FILES):
    for name, text in {**files, "pages/pages.json": json.dumps(listed)}.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_a_page_offers_the_activities_written_in_its_files(tmp_path):
    found, wrong = P.collect(web(tmp_path), {"act.t.seal", "act.t.open_lid"}, {"box:read"})
    assert wrong == []
    assert found == [
        {"address": "/boxes/:id", "name": "盒子详情", "needs": "box:read", "activities": ["act.t.open_lid", "act.t.seal"]},
        {"address": "/", "name": "首页", "menu": "首页", "needs": "box:read", "activities": []}]


def test_what_does_not_agree_is_reported(tmp_path):
    listed = [{**LIST[0], "needs": "box:gone", "files": ["Box", "Missing"]}, {**LIST[1], "name": ""}]
    _, wrong = P.collect(web(tmp_path, listed), {"act.t.seal", "act.t.burn"}, {"box:read"})
    assert wrong == ["页面 /boxes/:id 需要的权限点 box:gone 不在授权表中", "页面 /boxes/:id 的文件 Missing 不存在", "页面 / 没有名称",
                     "components/lid.tsx 写了业务活动，没有登记在任何页面中", "业务活动 act.t.burn 有接口，没有页面提供它"]


def test_an_activity_without_a_page_is_accepted_only_with_a_reason_that_still_holds(tmp_path):
    need = {"act.t.seal", "act.t.open_lid", "act.t.burn"}
    assert P.collect(web(tmp_path), need, {"box:read"}, {"act.t.burn": "只供外部系统调用"})[1] == []
    assert P.collect(web(tmp_path), need - {"act.t.burn"}, {"box:read"}, {"act.t.seal": "旧"})[1] == ["业务活动 act.t.seal 已有页面或没有接口，删掉没有页面的说明"]
