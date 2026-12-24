"""文件与解析（模块设计 files.md 第 4 节）：兜底链每一步用虚构样本，阈值边界，大模型失败转下一步，粘贴后完成；类型与大小限制。
经接口上传、经后台执行解析、经接口读结果；大模型用假实现。"""
import io
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from server import llm, worker
from server.db.migrate import migrate
from server.main import create_app, login

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=timezone.utc)
PROSE = "This is a fictional reference letter for a made-up applicant who studied media in a made-up college. "


def pdf(content: bytes, xobject: bytes | None = None) -> bytes:
    """手写的最小 PDF：一页，Helvetica 文字流；可带一张 JPEG 图像（扫描件）。"""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >>"
            + (b" /XObject << /Im1 6 0 R >>" if xobject else b"") + b" >> >>",
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    if xobject:
        objs.append(b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8"
                    b" /Filter /DCTDecode /Length %d >>\nstream\n" % len(xobject) + xobject + b"\nendstream")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % x for x in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def text_pdf(text: str) -> bytes:
    return pdf(b"BT /F1 10 Tf 20 700 Td (" + text.encode("latin-1") + b") Tj ET")


def docx(text: str) -> bytes:
    import docx as d
    doc, buf = d.Document(), io.BytesIO()
    doc.add_paragraph(text)
    doc.save(buf)
    return buf.getvalue()


class FakeVision:
    def __init__(self, text="扫描件上读出的文字", fail=False):
        self.text, self.fail, self.calls = text, fail, []

    def vision_text(self, task, image, content_type, run_id, **kw):
        self.calls.append(content_type)
        self.runs = getattr(self, "runs", []) + [run_id or llm.current_run()]
        if self.fail:
            raise llm.LlmError("HTTP 503")
        return self.text, llm.Usage("m-v", 10, 10, 1, 0.0, 0)


@pytest.fixture
def make(empty_db, tmp_path):
    migrate(empty_db)

    def _make(vision=None, ocr=None):
        app = create_app(empty_db, clock=lambda: NOW, llm_client=vision, data_dir=tmp_path, ocr=ocr)
        return login(TestClient(app), "consultant")
    return _make


def upload(c, data, name, ctype, vision=False):
    return c.post(f"/api/files?name={name}&vision={'true' if vision else 'false'}", content=data, headers={"content-type": ctype})


def parsed(c, fid):
    worker.drain(c.app.state.db_url, c.app.state.projection, c.app.state.registry, lambda: NOW, extra=c.app.state.task_kinds)
    return c.get(f"/api/files/{fid}").json()


def test_pdf_with_a_text_layer_is_parsed_by_the_text_layer(make):
    c = make(FakeVision())
    r = upload(c, text_pdf(PROSE * 3), "letter.pdf", "application/pdf")
    assert r.status_code == 200, r.text
    f = parsed(c, r.json()["id"])
    assert (f["status"], f["step"], f["via_llm"]) == ("parsed", "text_layer", False)
    assert "fictional reference letter" in f["text"]
    assert c.get(f"/api/files/{r.json()['id']}/content").content == text_pdf(PROSE * 3)


def test_docx_and_plain_text_use_the_text_layer(make):
    c = make()
    f = parsed(c, upload(c, docx("虚构的经历描述。" * 30), "cv.docx",
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document").json()["id"])
    assert (f["status"], f["step"]) == ("parsed", "text_layer") and f["text"].startswith("虚构的经历描述。")
    f = parsed(c, upload(c, ("虚构的口述记录" * 40).encode(), "notes.txt", "text/plain").json()["id"])
    assert (f["status"], f["step"]) == ("parsed", "text_layer")


def test_text_layer_threshold_counts_non_whitespace_characters(make):
    c = make()
    at = parsed(c, upload(c, text_pdf("a b " * 100), "at.pdf", "application/pdf").json()["id"])  # 200 个非空白字符
    below = parsed(c, upload(c, text_pdf("a b " * 99 + "a"), "below.pdf", "application/pdf").json()["id"])  # 199 个
    assert at["status"] == "parsed" and below["status"] == "pending" and below["task"]["status"] == "waiting_input"


def test_garbled_text_layer_falls_through_to_the_next_step(make):
    v = FakeVision()
    c = make(v)
    junk = "".join(chr(1 + i % 20) for i in range(400))  # 控制字符：字体没有编码映射时常见
    f = parsed(c, upload(c, pdf(b"BT /F1 10 Tf 20 700 Td (" + junk.encode("latin-1") + b") Tj ET", b"\xff\xd8fakejpeg\xff\xd9"),
                         "scan.pdf", "application/pdf", vision=True).json()["id"])
    assert (f["status"], f["step"], f["via_llm"]) == ("parsed", "vision", True) and v.calls == ["image/jpeg"]


def test_ocr_text_is_used_when_the_engine_finds_it_usable(make):
    v = FakeVision()
    c = make(v, ocr=lambda data, ctype, seconds: PROSE * 3)
    f = parsed(c, upload(c, b"\x89PNG\r\n\x1a\nocr-ok", "photo.png", "image/png", vision=True).json()["id"])
    assert (f["status"], f["step"], v.calls) == ("parsed", "ocr", [])


def test_ocr_judged_unreliable_moves_on_to_the_vision_model(make):
    """OCR 引擎判定读不准（分辨率不够或有行置信度低，Q-239）返回 None：这一步不算成功。"""
    v = FakeVision()
    c = make(v, ocr=lambda data, ctype, seconds: None)
    scan = pdf(b"q Q", b"\xff\xd8page\xff\xd9")
    f = parsed(c, upload(c, scan, "scan.pdf", "application/pdf", vision=True).json()["id"])
    assert (f["step"], v.calls) == ("vision", ["image/jpeg"])
    f = parsed(c, upload(c, b"\x89PNG\r\n\x1a\nlow", "photo.png", "image/png", vision=False).json()["id"])
    assert f["task"]["status"] == "waiting_input"
    assert [(s["step"], s.get("reason")) for s in f["task"]["result"]["tried"]][1] == ("ocr", "unreliable")


def test_scanned_pdf_and_image_go_to_the_vision_model_when_allowed(make):
    v = FakeVision()
    c = make(v)
    f = parsed(c, upload(c, pdf(b"q Q", b"\xff\xd8fakejpeg\xff\xd9"), "scan.pdf", "application/pdf", vision=True).json()["id"])
    assert (f["status"], f["step"], f["text"]) == ("parsed", "vision", "扫描件上读出的文字")
    f = parsed(c, upload(c, b"\x89PNG\r\n\x1a\nfake", "photo.png", "image/png", vision=True).json()["id"])
    assert (f["step"], v.calls) == ("vision", ["image/jpeg", "image/png"])


def test_vision_is_skipped_when_not_allowed(make):
    v = FakeVision()
    c = make(v)
    f = parsed(c, upload(c, b"\x89PNG\r\n\x1a\nfake", "photo.png", "image/png", vision=False).json()["id"])
    assert f["task"]["status"] == "waiting_input" and v.calls == []


def test_vision_failure_moves_on_to_pasting(make):
    c = make(FakeVision(fail=True))
    f = parsed(c, upload(c, b"\x89PNG\r\n\x1a\nfake2", "photo.png", "image/png", vision=True).json()["id"])
    assert f["status"] == "pending" and f["task"]["status"] == "waiting_input"
    assert [s["step"] for s in f["task"]["result"]["tried"]] == ["text_layer", "ocr", "vision"]


def test_pasted_text_completes_the_parse(make):
    c = make()
    fid = upload(c, b"\x89PNG\r\n\x1a\nfake", "photo.png", "image/png").json()["id"]
    f = parsed(c, fid)
    r = c.post(f"/api/tasks/{f['task']['id']}/pasted-text", json={"text": "顾问粘贴的正文"})
    assert r.status_code == 200, r.text
    f = c.get(f"/api/files/{fid}").json()
    assert (f["status"], f["step"], f["text"], f["task"]["status"]) == ("parsed", "pasted", "顾问粘贴的正文", "done")
    assert c.post(f"/api/tasks/{f['task']['id']}/pasted-text", json={"text": "再贴一次"}).status_code == 409


def test_unsupported_type_and_oversized_files_are_refused(make, monkeypatch):
    c = make()
    assert upload(c, b"MZ...", "a.exe", "application/octet-stream").status_code == 422
    monkeypatch.setenv("FILES_MAX_BYTES", "100")
    assert upload(c, b"x" * 101, "big.txt", "text/plain").status_code == 422


def test_model_calls_while_parsing_belong_to_the_parse_run_even_when_finished_by_pasting(make):
    import psycopg
    v = FakeVision(fail=True)
    c = make(v)
    f = parsed(c, upload(c, b"\x89PNG\r\n\x1a\nfake3", "photo.png", "image/png", vision=True).json()["id"])
    c.post(f"/api/tasks/{f['task']['id']}/pasted-text", json={"text": "顾问粘贴的正文"})
    with psycopg.connect(c.app.state.db_url) as conn:
        runs = [str(r[0]) for r in conn.execute("SELECT id FROM run WHERE kind = 'file_parse'")]
    assert v.runs[0] is not None and runs == [v.runs[0]]
    assert c.get(f"/api/tasks/{f['task']['id']}").json()["run_id"] == runs[0]  # 后台结果可跳到对应的运行


def test_a_parse_run_starts_before_the_model_reads_the_page(make):
    import psycopg
    seen = []

    class Slow(FakeVision):
        def vision_text(self, *a, **kw):
            with psycopg.connect(c.app.state.db_url) as conn:
                seen.append(conn.execute("SELECT clock_timestamp() FROM pg_sleep(0.05)").fetchone()[0])
            return super().vision_text(*a, **kw)
    c = make(Slow())
    parsed(c, upload(c, b"\x89PNG\r\n\x1a\nfake4", "photo.png", "image/png", vision=True).json()["id"])
    with psycopg.connect(c.app.state.db_url) as conn:
        assert conn.execute("SELECT started_at FROM run WHERE kind = 'file_parse'").fetchone()[0] < seen[0]


@pytest.mark.parametrize("name, ctype", [("a.pdf", "application/pdf"),
                                         ("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")])
def test_a_damaged_file_asks_for_pasted_text_instead_of_failing(make, name, ctype):
    c = make()
    f = parsed(c, upload(c, b"not really a document", name, ctype).json()["id"])
    assert f["task"]["status"] == "waiting_input"
    r = c.post(f"/api/tasks/{f['task']['id']}/pasted-text", json={"text": "顾问粘贴的正文"})
    assert r.status_code == 200 and c.get(f"/api/files/{f['id']}").json()["text"] == "顾问粘贴的正文"


def test_text_inside_word_tables_is_read_in_document_order(make):
    import docx as d
    doc, buf = d.Document(), io.BytesIO()
    doc.add_paragraph("教育经历")
    t = doc.add_table(rows=2, cols=2)
    for cell, text in zip([c for r in t.rows for c in r.cells], ["学校", "虚构大学", "专业", "金融"]):
        cell.text = text
    doc.add_paragraph("以上属实")
    doc.save(buf)
    c = make()
    f = parsed(c, upload(c, buf.getvalue(), "cv.docx",
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document").json()["id"])
    assert f["text"] == "教育经历\n学校\t虚构大学\n专业\t金融\n以上属实"


@pytest.mark.parametrize("data, name, ctype", [
    ("做过一段实习。".encode(), "note.txt", "text/plain"),
    (docx("做过一段实习。"), "note.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")])
def test_a_short_text_or_word_file_is_taken_as_it_is(make, data, name, ctype):
    """字数门槛用来识别扫描件；纯文本和没有图的 Word 本来就是文字，短也照收。"""
    c = make()
    f = parsed(c, upload(c, data, name, ctype).json()["id"])
    assert (f["status"], f["text"]) == ("parsed", "做过一段实习。")


@pytest.mark.parametrize("limit, value, reason", [("FILES_PARSE_SECONDS", "0.01", "timeout"), ("FILES_PARSE_MEMORY_MB", "1", "memory")])
def test_a_file_that_takes_too_long_or_too_much_memory_only_affects_itself(make, monkeypatch, limit, value, reason):
    c = make()
    monkeypatch.setenv(limit, value)
    f = parsed(c, upload(c, text_pdf(PROSE * 3), "heavy.pdf", "application/pdf").json()["id"])
    assert f["task"]["status"] == "waiting_input"  # 转为请顾问粘贴
    assert f["task"]["result"]["tried"][0]["reason"] == f"unreadable: {reason}"
    monkeypatch.delenv(limit)
    f = parsed(c, upload(c, text_pdf(PROSE * 4), "next.pdf", "application/pdf").json()["id"])
    assert f["status"] == "parsed"


def test_memory_taken_while_reading_ends_only_the_child(tmp_path, monkeypatch):
    """开始时没超、读的过程中才超：子进程自己退出。"""
    from server.files import reader
    (tmp_path / "hungry.py").write_text("import sys, time\nfrom server.files import reader\nreader.limit_memory(int(sys.argv[1]))\n"
                                        "kept = []\nwhile True:\n    kept.append(bytearray(b'x' * 10_000_000))\n    time.sleep(0.005)\n")
    monkeypatch.setenv("PYTHONPATH", f"{tmp_path}:.")
    monkeypatch.setenv("FILES_PARSE_MEMORY_MB", "300")
    with pytest.raises(reader.Unreadable, match="memory"):
        reader.run_child("hungry", [], b"", 30)
