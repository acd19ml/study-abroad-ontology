"""官网以 PDF 发布的要求（工单 20、Q-272）。"""
import httpx

from server.program_knowledge import extracted, fetch
from server.program_knowledge.extensions.site_parsers import eduhk


def pdf(*rows: str) -> bytes:
    text = "BT /F1 12 Tf 14 TL 40 800 Td " + " ".join(f"({r}) Tj T*" for r in rows) + " ET"
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 850] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(text)} >>\nstream\n{text}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objects, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(f"{n:010d} 00000 n \n".encode() for n in at)
    return out + f"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode()


def test_a_pdf_page_is_read_as_lines_of_text():
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=pdf("Supporting Documents", "A copy of <the> transcript")))
    assert extracted.page_lines(fetch.get("https://www.ln.edu.hk/x.pdf", transport)) == ["Supporting Documents", "A copy of <the> transcript"]


def test_a_broken_pdf_is_a_failed_page_not_an_empty_one():
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=b"%PDF-1.4 broken"))
    try:
        fetch.get("https://www.ln.edu.hk/x.pdf", transport)
    except fetch.FetchFailed as ex:
        assert ex.kind == "gone"
    else:
        raise AssertionError("坏文件应报取页失败")


ROWS = ["Additional Supporting Documents", "Master of Arts in Alpha [MAA]", "a copy of the certificate", "Master of Social Sciences in Beta [Schools and",
        "Community Settings] [MB]", "a portfolio", "Referee’s Reports and Study Statement", "you may upload a study statement"]


def test_only_the_part_about_the_programme_itself_is_taken_from_the_additional_documents():
    assert eduhk.own_part(ROWS, "Master of Arts in Alpha (Medium of Instruction: English)") == ROWS[1:3]
    assert eduhk.own_part(ROWS, "Master of Social Sciences in Beta (Schools and Community Settings)") == ROWS[3:6]
    assert eduhk.own_part(ROWS, "Master of Arts in Gamma") == []


def test_the_part_for_every_programme_goes_with_the_school_pages():
    assert eduhk.shared_part(ROWS) == ROWS[6:]


SUBMISSION = ["Submission of Supporting Documents", "Academic Documents", "Applicants from different backgrounds are required to upload various supporting documents:",
              "Final-year Students:", "• A scanned copy of the latest transcript; and", "• [For applicants studying in Universities in Chinese Mainland] Both Chinese and English versions",
              "of the Online Verification Report of Student Record.", "EdUHK/HKIEd Graduates:",
              "• You are not required to submit any copies of academic transcript(s) and certificate(s) issued by EdUHK/", "HKIEd.",
              "Graduates from Chinese Mainland Universities/Institutions:", "• A PDF scanned copy of the following documents:",
              "i) Degree certificate (學位證書)", "ii) Degree verification report [Sample] valid for 6 months", "Proof of English Proficiency",
              "• A scanned copy of a valid English language test report.", "Additional Supporting Documents", "• Assessment report from the Council, if necessary.",
              "• Some master’s degree programmes may stipulate additional requirements.", "Notes:", "The University reserves the right."]


def test_supporting_documents_keep_who_must_submit_them():
    got = {m["material"]: (m["necessity"], m["note"]) for m in eduhk.supporting_documents(SUBMISSION)}
    mainland = "Graduates from Chinese Mainland Universities/Institutions: "
    assert list(got) == ["Final-year Students: latest transcript",
                         "Final-year Students: [For applicants studying in Universities in Chinese Mainland] Both Chinese and English versions of the Online Verification Report of Student Record",
                         "EdUHK/HKIEd Graduates: You are not required to submit any copies of academic transcript(s) and certificate(s) issued by EdUHK/HKIEd",
                         mainland + "Degree certificate (學位證書)", mainland + "Degree verification report", "valid English language test report",
                         "Assessment report from the Council, if necessary"]
    assert got["Final-year Students: latest transcript"][0] == "required" and got[mainland + "Degree verification report"] == ("required", "valid for 6 months")
    assert [n for k, (n, _) in got.items() if "not required" in k or "if necessary" in k] == ["optional", None]


GENERAL = ["Home", "For Taught Master’s Programmes", "General Entrance Requirements", "Applicants should normally hold a recognised degree.",
           "The University may require a Report for Qualifications Assessment.", "Language Requirements", "IELTS 6.0", "Programme-specific Requirements",
           "Some programmes may have additional requirements.", "Tips: Documents Required", "See the list."]


def test_the_general_entrance_requirements_are_taken_whole():
    assert eduhk.general_requirements(GENERAL) == [GENERAL[3], GENERAL[4], GENERAL[8]]
    assert eduhk.general_requirements(["Home", "版式变了"]) == []
