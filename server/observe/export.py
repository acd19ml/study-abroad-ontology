"""把确认过的考题导出为评测样本文件（模块设计 observe.md 3.4）：命令在 scripts/export_exams.py。每题一个文件；导出后又修改的，再次导出。
"""
from __future__ import annotations

from pathlib import Path

import yaml

from server.observe.cases import BEHAVIORS
from server.observe.topics import JOIN, TOPIC, Topics

NAMES = {x["key"]: x["name"] for x in BEHAVIORS}


def write(conn, folder: Path, topics: Topics) -> list[Path]:
    """导出还没有导出、或导出后改过的，返回写出的文件。反馈不成立的和归入同类的不导出。"""
    cur = conn.execute(f"""
        SELECT x.run_id::text, x.question, x.behavior, x.conclusion, x.must, x.must_not, x.variants, x.basis, x.confirmed_at, {TOPIC} AS topic
        FROM exam_case x JOIN run r ON r.id = x.run_id {JOIN}
        WHERE a.layer <> 'invalid' AND (x.exported_at IS NULL OR x.exported_at < x.confirmed_at) ORDER BY x.confirmed_at""", topics.args())
    out = []
    for row in cur.fetchall():
        x = dict(zip([d.name for d in cur.description], row))
        exam = {"status": "confirmed", "question": x["question"], "variants": x["variants"], "expected_behavior": NAMES[x["behavior"]], "conclusion": x["conclusion"],
                "must_include": x["must"], "must_not": x["must_not"], "capability": x["topic"], "basis": x["basis"], "source": f"线上反馈，{x['confirmed_at']:%Y-%m-%d} 确认"}
        path = Path(folder) / f"exam-{x['run_id'][:8]}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(exam, allow_unicode=True, sort_keys=False), encoding="utf-8")
        conn.execute("UPDATE exam_case SET exported_at = clock_timestamp() WHERE run_id = %s", (x["run_id"],))
        out.append(path)
    return out
