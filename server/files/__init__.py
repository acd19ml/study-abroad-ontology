"""文件与解析（模块设计 files.md）。B 类：只把文件转成文字，不含业务内容。

兜底链（第 3 节）：文字层 → OCR → 能看图的大模型（上传时声明允许）→ 人工粘贴（任务进入“等待输入”）。
每一步的结果写进 stored_file 和运行记录（类型为文件解析）。
"""
from __future__ import annotations

import json
import os
import time
import uuid
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import psycopg

from server import notify, tasks
from server.files import reader

KIND = "file_parse"
TYPES = {"application/pdf": "pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
         "image/jpeg": "image", "image/png": "image", "text/plain": "text"}


def max_bytes() -> int:
    return int(os.environ.get("FILES_MAX_BYTES", 20 * 1024 * 1024))


def min_chars() -> int:
    return int(os.environ.get("FILES_MIN_CHARS", 200))


def max_garbled() -> float:
    return float(os.environ.get("FILES_MAX_GARBLED", 0.1))


def usable(text: str | None, least: int | None = None) -> bool:
    """文字层可用：非空白的字符个数达到阈值（least，缺省为配置的门槛），且乱码比例低于阈值（控制字符、替换符、私用区、未映射的字形编号）。"""
    if not text:
        return False
    chars = [ch for ch in text if not ch.isspace()]
    if len(chars) < (min_chars() if least is None else least):
        return False
    bad = sum(1 for ch in chars if ch == "\ufffd" or unicodedata.category(ch) in ("Cc", "Co", "Cs")) + text.count("(cid:") * 5
    return bad / len(chars) < max_garbled()


@dataclass
class Deps:
    data_dir: Path
    version: str  # 运行记录的模型版本
    vision: Any = None  # 有 vision_text(task, image, content_type, run_id) 的大模型出口；None 为没配置
    ocr: Callable[[bytes, str, float], str | None] | None = None  # ocr(bytes, content_type, 剩余秒数) -> 文字，读不准时 None；没配置为 None（server.files.ocr，Q-239）


def store(conn, data_dir: Path, data: bytes, name: str, content_type: str, user_id, vision: bool, permission: str) -> tuple[str, str]:
    """存上传的文件（路径按内容哈希）、写 stored_file、登记解析任务。返回 (文件 ID, 任务 ID)。"""
    import hashlib
    sha = hashlib.sha256(data).hexdigest()
    rel = Path("files") / sha[:2] / sha
    path = Path(data_dir) / rel
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    fid = str(conn.execute("INSERT INTO stored_file (path, file_name, content_type, size_bytes, sha256, uploaded_by)"
                           " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                           (str(rel), name, content_type, len(data), sha, user_id)).fetchone()[0])
    tid = tasks.enqueue(conn, KIND, {"file": fid, "vision": vision}, f"{KIND}:{fid}", obj=("stored_file", fid), initiator=(user_id, permission))
    return fid, tid


def links(conn) -> list[tuple[str, str]]:
    """引用文件的业务表和列（从外键读出）。"""
    return conn.execute("""SELECT cl.relname, a.attname FROM pg_constraint k JOIN pg_class cl ON cl.oid = k.conrelid
        JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1]
        WHERE k.contype = 'f' AND k.confrelid = 'stored_file'::regclass ORDER BY 1, 2""").fetchall()


def visible(conn, scope, file_id, reads=lambda obj: True) -> bool:
    """reads(对象)：有没有这类对象的查看权限。能否看到这个文件（第 4 节）：关联到业务数据后随该数据的范围，关联之前只有上传人。"""
    linked = False
    for table, col in links(conn):
        obj = scope.p.object_of_table(table)
        pks = [r[0] for r in conn.execute(f'SELECT id FROM "{table}" WHERE "{col}" = %s', (file_id,))]
        linked = linked or bool(pks)
        if obj and reads(obj.name) and any(scope.visible(conn, obj.name, pk) for pk in pks):
            return True
    if linked:
        return False
    return conn.execute("SELECT 1 FROM stored_file WHERE id = %s AND uploaded_by = %s", (file_id, scope.user_id)).fetchone() is not None


def discard(conn, data_dir: Path, file_ids) -> list[str]:
    """删除不再使用的文件：库中仍被引用的保留（外键拒绝即保留）；同一内容（同一路径）没有别的记录时删磁盘文件。
    返回删掉的文件 ID。调用方在业务数据删除后调用（Q-239）。"""
    out = []
    for fid in file_ids:
        try:
            with conn.transaction():
                row = conn.execute("DELETE FROM stored_file WHERE id = %s RETURNING path", (fid,)).fetchone()
        except psycopg.errors.ForeignKeyViolation:
            continue
        if row is None:
            continue
        out.append(str(fid))
        if conn.execute("SELECT 1 FROM stored_file WHERE path = %s", (row[0],)).fetchone() is None:
            (Path(data_dir) / row[0]).unlink(missing_ok=True)
    return out


def handler(deps: Deps):
    """任务处理函数：识别和看图耗时，在取数步骤做（事务外）；写结果在事务内。"""
    def finish(conn, params, found):
        _finish(conn, deps.version, params["file"], *found)
        return {"file": params["file"], "step": found[0], "run_id": found[-1]}

    def parse(conn, params):
        from server import llm
        rid = str(uuid.uuid4())  # 解析运行的 ID：其间的大模型调用记到它上面；转粘贴时随等待内容带到续办（Q-246）
        with llm.run_scope(rid):
            return _parse(conn, params, rid)

    def _parse(conn, params, rid):
        started = time.monotonic()
        row = conn.execute("SELECT path, content_type FROM stored_file WHERE id = %s", (params["file"],)).fetchone()
        data, kind = (Path(deps.data_dir) / row[0]).read_bytes(), TYPES[row[1]]
        tried = []

        def done(step, text):
            return step, text, tried, started, rid

        deadline = started + reader.seconds()  # 读取与识别合计的时限；大模型调用另有自己的时限
        text, plain, broken, images = None, kind == "text", None, [(data, row[1])] if kind == "image" else []
        if kind == "text":
            text = data.decode("utf-8", errors="replace")
        elif kind != "image":
            try:
                text, plain, pages = reader.read(kind, data, deadline - time.monotonic())
                images = [(b, "image/jpeg") for b in pages]
            except reader.Unreadable as ex:
                broken = str(ex)
        # 字数门槛用来识别扫描件；纯文本和没有图的 Word 本来就是文字，有字即可
        tried.append({"step": "text_layer", "ok": usable(text, 1 if plain else None), "chars": len((text or "").strip()),
                      **({"reason": f"unreadable: {broken}"} if broken else {})})
        if tried[-1]["ok"]:
            return done("text_layer", text)
        if deps.ocr is None or not images:
            tried.append({"step": "ocr", "ok": False, "reason": "not_configured" if deps.ocr is None else "no_image"})
        else:
            try:
                pages = [deps.ocr(b, ct, deadline - time.monotonic()) for b, ct in images]
                text = None if None in pages else "\n".join(t for t in pages if t is not None)
                tried.append({"step": "ocr", "ok": usable(text), **({"reason": "unreliable"} if text is None else {})})  # 引擎判定有一页读不准（Q-239）
            except reader.Unreadable as ex:
                tried.append({"step": "ocr", "ok": False, "reason": str(ex)})
            if tried[-1]["ok"]:
                return done("ocr", text)
        if not params.get("vision") or deps.vision is None or not images:
            reason = "not_allowed" if not params.get("vision") else "not_configured" if deps.vision is None else "no_image"
            tried.append({"step": "vision", "ok": False, "reason": reason})
        else:
            from server.llm import LlmError
            try:
                text = "\n".join(deps.vision.vision_text("vision_parse", b, ct, None)[0] for b, ct in images)
                tried.append({"step": "vision", "ok": bool(text.strip())})
                if tried[-1]["ok"]:
                    return done("vision", text)
            except LlmError as ex:
                tried.append({"step": "vision", "ok": False, "reason": str(ex)[:200]})
        raise tasks.NeedsInput({"file": params["file"], "tried": tried, "run": rid})
    finish.gather = parse
    return finish


def resumer(deps: Deps):
    def resume(conn, params, text, waiting):
        """用户粘贴文字后完成解析。"""
        rid = waiting.get("run") or str(uuid.uuid4())
        _finish(conn, deps.version, params["file"], "pasted", text, waiting.get("tried", []), None, rid)
        return {"file": params["file"], "step": "pasted", "run_id": rid}
    return resume


def _finish(conn, version, fid, step, text, tried, started, rid):
    ms = None if started is None else int((time.monotonic() - started) * 1000)
    notify.note(conn, [("stored_file", fid)])
    conn.execute("UPDATE stored_file SET parse_status = 'parsed', parsed_by_step = %s, parsed_text = %s WHERE id = %s",
                 (step, text, fid))
    conn.execute("INSERT INTO run (id, kind, request, outcome, detail, model_version, duration_ms, started_at)"
                 " VALUES (%s, 'file_parse', %s, 'ok', %s, %s, %s, clock_timestamp() - %s * interval '1 ms')",
                 (rid, json.dumps({"file": fid}), json.dumps({"step": step, "tried": tried}, ensure_ascii=False), version,
                  ms, ms or 0))
