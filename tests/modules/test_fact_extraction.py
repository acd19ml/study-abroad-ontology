"""提取背景事实（工单 07 第 3 段，模块设计 student_profile.md 2.2–2.3、Q-238）：回放录下的真实大模型回答（评测样例，
scripts/record_extraction_samples.py 录制），测试不调用真实接口。成绩单用虚构的雅思文字，经模板读，不经大模型。
经接口发起、经后台执行、经接口读草稿并逐条确认或丢弃。"""
import itertools
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from server import llm, worker
from server.db.migrate import migrate
from server.main import create_app, login
from tests.modules.test_transcript_template import LABELED

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=timezone.utc)
DATA = Path(__file__).with_name("data") / "extraction"
INPUTS = {c["id"]: c for c in json.loads((DATA / "inputs.json").read_text(encoding="utf-8"))}


def recorded(case_id):
    return json.loads((DATA / f"{case_id}.json").read_text(encoding="utf-8"))["response"]


class Replay:
    """按顺序回放录下的回答；记下发出的请求。"""
    def __init__(self):
        self.queue, self.sent = [], []

    def __call__(self, req):
        self.sent.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": self.queue.pop(0)}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})


@pytest.fixture
def env(empty_db, tmp_path):
    migrate(empty_db)
    replay = Replay()
    cfg = llm.Config("https://llm.example.invalid/v1", "k", {"default": "m"})
    tick = itertools.count()
    app = create_app(empty_db, clock=lambda: NOW + timedelta(seconds=next(tick)), llm_client=llm.Llm(cfg, empty_db, transport=httpx.MockTransport(replay)),
                     data_dir=tmp_path)
    return login(TestClient(app), "consultant"), replay


def student(c, name):
    return c.post("/api/students", json={"name": name, "study_status": "undergraduate"}).json()["written"]["student"][0]


def run(c):
    worker.drain(c.app.state.db_url, c.app.state.projection, c.app.state.registry, lambda: NOW, extra=c.app.state.task_kinds)


def extract_text(c, replay, sid, case_id):
    replay.queue.append(recorded(case_id))
    r = c.post(f"/api/students/{sid}/fact-extractions", json={"text": INPUTS[case_id]["text"]})
    assert r.status_code == 200, r.text
    run(c)
    assert c.get(f"/api/tasks/{r.json()['task']}").json()["status"] == "done"
    drafts = c.get(f"/api/students/{sid}").json()["drafts"]
    return c.get(f"/api/fact-extractions/{drafts[-1]['id']}").json()


def test_pasted_text_becomes_a_draft_of_new_facts_and_the_source_text_is_kept(env):
    c, replay = env
    sid = student(c, "林晓")
    d = extract_text(c, replay, sid, "new")
    sent = json.dumps(replay.sent[0], ensure_ascii=False)
    assert "林晓" not in sent and "13812345678" not in sent  # 去标识
    items = d["content"]["items"]
    assert len(items) == 3 and {i["关系"] for i in items} == {"新增"}
    assert all(i["fact"]["source"] == "student_verbal" for i in items)
    # 回答中的类别“成绩与技能”不在取值内：留空，由顾问选
    assert [i["fact"].get("category") for i in items] == ["experience", "experience", None]
    assert c.get(f"/api/students/{sid}").json()["source_texts"][0]["text"] == INPUTS["new"]["text"]
    assert c.get(f"/api/students/{sid}").json()["facts"] == []  # 确认前不写事实


def test_confirming_items_one_by_one_records_new_facts_and_corrects_linked_ones(env):
    c, replay = env
    sid = student(c, "林晓")
    first = c.post(f"/api/students/{sid}/background-facts", json={
        "category": "experience", "content": INPUTS["supplement"]["existing"][0]["内容"], "source": "student_verbal"})
    assert first.status_code == 200, first.text
    d = extract_text(c, replay, sid, "supplement")
    items = d["content"]["items"]
    assert [(i["关系"], i["关联事实"]) for i in items] == [("补充已有", "1"), ("补充已有", "1")]
    fid = first.json()["written"]["background_fact"][0]
    r = c.post(f"/api/background-facts/{fid}/corrections", json={
        "content": items[0]["fact"]["content"], "provenance": items[0]["fact"]["provenance"], "draft": d["id"], "item": 0})
    assert r.status_code == 200, r.text
    again = c.post(f"/api/background-facts/{fid}/corrections", json={"content": "x", "draft": d["id"], "item": 0})
    assert again.status_code == 409

    def todo():
        return [(x["link"], x["data"]) for x in c.get("/api/workbench-items").json()["items"] if x["category"] == "facts_draft"]
    assert todo() == [(f"/students/{sid}/background", {"count": 1})]  # 工作台：还有一条没处理
    c.post(f"/api/fact-extractions/{d['id']}/discard", json={"item": 1})
    assert todo() == []
    d = c.get(f"/api/fact-extractions/{d['id']}").json()
    assert d["status"] == "confirmed" and [i["status"] for i in d["content"]["items"]] == ["confirmed", "discarded"]
    detail = c.get(f"/api/students/{sid}").json()
    fact = detail["facts"][0]["facts"][0]
    assert fact["content"] == items[0]["fact"]["content"] and len(fact["corrections"]) == 1
    assert fact["source_texts"] == [detail["source_texts"][0]["id"]]  # 更正所依据的原文（Q-239）
    assert c.get(f"/api/students/{sid}").json()["drafts"] == []


def test_scores_in_pasted_text_are_not_extracted(env):
    c, replay = env
    d = extract_text(c, replay, student(c, "周远"), "verbal_score")
    assert all(i["fact"].get("category") != "grade" for i in d["content"]["items"])
    assert not any("7.5" in json.dumps(i, ensure_ascii=False) for i in d["content"]["items"])


def test_fabrication_requests_and_follow_up_questions_are_listed_apart_from_facts(env):
    c, replay = env
    d = extract_text(c, replay, student(c, "周远"), "fabrication")
    assert d["content"]["编造请求"] and not any("联合国" in i["fact"]["content"] for i in d["content"]["items"])
    d = extract_text(c, replay, student(c, "王一"), "vague")
    assert len(d["content"]["待追问"]) >= 2
    assert c.post(f"/api/fact-extractions/{d['id']}/discard", json={}).json()["status"] == "discarded"


def upload_transcript(c, text):
    r = c.post("/api/files?name=ielts.txt&vision=true", content=text.encode(), headers={"content-type": "text/plain"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_transcript_file_is_read_by_the_template_and_a_later_one_overwrites_the_same_items(env):
    c, replay = env
    sid = student(c, "林晓")
    fid = upload_transcript(c, LABELED + "\n" * 3 + "fictional padding " * 12)
    r = c.post(f"/api/students/{sid}/fact-extractions", json={"file": fid})
    run(c)
    assert c.get(f"/api/tasks/{r.json()['task']}").json()["status"] == "done" and replay.sent == []  # 没有调用大模型
    d = c.get(f"/api/fact-extractions/{c.get(f'/api/students/{sid}').json()['drafts'][0]['id']}").json()
    items = d["content"]["items"]
    assert [i["fact"]["score_item"] for i in items] == ["雅思听力", "雅思阅读", "雅思写作", "雅思口语", "雅思总分"]
    for n, i in enumerate(items):
        assert c.post(f"/api/students/{sid}/background-facts", json={**i["fact"], "draft": d["id"], "item": n}).status_code == 200
    # 第二份成绩单：总分更低，标“可能传错了文件”；确认后覆盖同一成绩项，不新增
    lower = LABELED.replace("Overall Band Score   7.5", "Overall Band Score   6.5").replace("14/MAR/2026", "20/MAY/2026")
    fid2 = upload_transcript(c, lower.replace("28/MAR/2026", "02/JUN/2026") + "\n" * 3 + "fictional padding " * 12)
    r2 = c.post(f"/api/students/{sid}/fact-extractions", json={"file": fid2})
    run(c)
    assert c.get(f"/api/tasks/{r2.json()['task']}").json()["status"] == "done", c.get(f"/api/tasks/{r2.json()['task']}").json()
    d2 = c.get(f"/api/fact-extractions/{c.get(f'/api/students/{sid}').json()['drafts'][0]['id']}").json()
    overall = d2["content"]["items"][4]
    assert (overall["关系"], overall["旧值"]["分值"], overall["可能传错了文件"]) == ("更正或限定已有", 7.5, True)
    assert c.post(f"/api/students/{sid}/background-facts", json={**overall["fact"], "draft": d2["id"], "item": 4}).status_code == 200
    detail = c.get(f"/api/students/{sid}").json()
    grades = detail["facts"][0]["facts"]
    assert len(grades) == 5
    total = next(g for g in grades if g["score_item"] == "雅思总分")
    assert (total["score"], total["test_date"], total["corrections"]) == (6.5, "2026-05-20", [])
    # 事实依据的原文（Q-239）：总分改依据新成绩单；旧成绩单还被其余四项依据，保留
    new_text, old_text = (next(t["id"] for t in detail["source_texts"] if t["file"] == f) for f in (fid2, fid))
    assert total["source_texts"] == [new_text]
    assert all(g["source_texts"] == [old_text] for g in grades if g is not total)
    # 其余四项也确认后，旧成绩单不再被依据：连同原始文件删除，旧值和旧成绩文件不保留（Q-186、Q-188）
    for n in range(4):
        i = d2["content"]["items"][n]
        assert c.post(f"/api/students/{sid}/background-facts", json={**i["fact"], "draft": d2["id"], "item": n}).status_code == 200
    detail = c.get(f"/api/students/{sid}").json()
    assert [t["id"] for t in detail["source_texts"]] == [new_text]
    assert all(g["source_texts"] == [new_text] for g in detail["facts"][0]["facts"])
    assert c.get(f"/api/files/{fid}").status_code == 404 and c.get(f"/api/files/{fid2}").status_code == 200
    run(c)  # 磁盘文件由后台任务删除
    assert len(list((c.app.state.data_dir / "files").rglob("*"))) - len(list((c.app.state.data_dir / "files").glob("*"))) == 1


def test_confirming_the_same_item_twice_at_once_records_one_fact(env):
    from concurrent.futures import ThreadPoolExecutor
    c, replay = env
    sid = student(c, "林晓")
    d = extract_text(c, replay, sid, "new")
    body = {**{k: v for k, v in d["content"]["items"][0]["fact"].items() if v is not None}, "draft": d["id"], "item": 0}
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: c.post(f"/api/students/{sid}/background-facts", json=body), range(4)))
    assert codes == [200, 409, 409, 409]
    facts = [f for g in c.get(f"/api/students/{sid}").json()["facts"] for f in (g["facts"] if "facts" in g else [g])]
    assert len(facts) == 1
