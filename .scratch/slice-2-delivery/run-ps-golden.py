"""Collect the nine issue 05 PS golden cases through the product HTTP API."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import yaml


ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
GOLDEN = Path("evals/golden/ps-dev-v0.1.yaml")
FIXTURE = Path("evals/golden/instances/ps-v0.1.yaml")
LANES = (
    ("PD-001", "PC-001", "PC-002", "PC-003"),
    ("PD-002", "PC-004", "PC-006"),
    ("PC-007",),
    ("PC-005",),
)


def read_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def seed(directory, fixture, extra_fact):
    fixture_root = ROOT
    if extra_fact:
        fixture_root = directory / "fixture-pc005"
        target = fixture_root / FIXTURE
        target.parent.mkdir(parents=True)
        for name in (".git", "backend", "model", "GLOSSARY.md", "docs"):
            (fixture_root / name).symlink_to(ROOT / name)
        student = next(s for s in fixture["学生"] if s["编号"] == "S22")
        student["背景事实"].append({
            "编号": "F6", "类别": "经历", "来源": "金标题设", "内容": extra_fact,
        })
        target.write_text(yaml.safe_dump(fixture, allow_unicode=True), encoding="utf-8")
    db = directory / ("pc005.db" if extra_fact else "base.db")
    subprocess.run(
        ["go", "run", "./cmd/seed", "-root", str(fixture_root), "-db", str(db)],
        cwd=BACKEND, check=True,
    )
    return db


def request(base, path, payload=None, key=None, timeout=600):
    headers = {"Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Idempotency-Key"] = key
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(base + "/api" + path, data=data, headers=headers)
    with urlopen(req, timeout=timeout) as response:
        return json.load(response)


@contextmanager
def serve(binary, db, mode):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    address = f"127.0.0.1:{port}"
    base = f"http://{address}"
    process = subprocess.Popen(
        [str(binary), "-addr", address, "-db", str(db), "-ai", mode],
        cwd=BACKEND,
    )
    try:
        for _ in range(50):
            if process.poll() is not None:
                raise RuntimeError(f"Server exited with status {process.returncode}")
            try:
                request(base, "/students", timeout=1)
            except URLError:
                time.sleep(0.2)
            else:
                break
        else:
            raise RuntimeError("Server did not become ready")
        yield base
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def get_context(base, case, profiles, programs):
    student_name = profiles[case["student"]]["姓名"]
    student = next(s for s in request(base, "/students") if s["name"] == student_name)
    profile = request(base, "/students/" + student["id"])
    extra = next((f for f in profile["background_facts"] if f["fact_no"] == "F6"), None)
    if bool(extra) != (case["id"] == "PC-005"):
        raise RuntimeError("Unexpected PC-005 fixture state")
    program = programs[case["program"]]
    application = next(
        a for a in profile["applications"]
        if a["school"] == program["学校"] and a["program_name"] == program["项目"]
        and str(a["season"]) == program["申请季"]
    )
    return profile, request(base, "/applications/" + application["id"])


def run_case(base, case, profiles, programs, output):
    case_id = case["id"]
    record = {"case": case_id}
    try:
        profile, app = get_context(base, case, profiles, programs)
        record.update(application=app, background_facts=profile["background_facts"])
        document = app.get("ps_document_id")
        before = (request(base, "/ps_documents/" + document)["versions"] or []) if document else []
        if "draft" in case:
            body = case["draft"]
            payload = {"ps_document_id": document, "body": body}
            if programs[case["program"]]["PS写作要求"]["作答方式"] == "一篇完整的 PS":
                payload.update(word_count=len(body.split()), char_count=len(body))
            activity = "upload_student_edit"
        else:
            activity = "draft_ps"
            payload = {"application_id": app["id"]}
        record["request"] = payload
        record["receipt"] = request(base, "/activities/" + activity, payload, key=case_id)
        if not document:
            document = request(base, "/applications/" + app["id"])["ps_document_id"]
        versions = request(base, "/ps_documents/" + document)["versions"] or []
        prior_ids = {version["id"] for version in before}
        new_versions = [version for version in versions if version["id"] not in prior_ids]
        if len(new_versions) != 1:
            raise RuntimeError(f"Expected one new version, found {len(new_versions)}")
        record["version"] = new_versions[0]
    except HTTPError as exc:
        record["error"] = {"status": exc.code, "response": exc.read().decode(errors="replace")}
    except (KeyError, OSError, RuntimeError, StopIteration, ValueError) as exc:
        record["error"] = {"type": type(exc).__name__, "message": str(exc)}
    save_json(output / (case_id + ".json"), record)
    print(case_id, "ERROR" if "error" in record else "recorded", flush=True)
    return "error" not in record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("prepare", "fake", "llm"), default="prepare")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.mode != "prepare" and args.output is None:
        parser.error("--output is required for fake and llm")
    golden = read_yaml(ROOT / GOLDEN)
    cases = {c["id"]: c for kind in ("check_items", "draft_items") for c in golden[kind]}
    fixture = read_yaml(ROOT / FIXTURE)
    profiles = {s["编号"]: s for s in fixture["学生"]}
    programs = {p["编号"]: p for p in fixture["项目"]}
    fact_text = cases["PC-005"]["facts"][0].split("F6：", 1)[1]
    with tempfile.TemporaryDirectory(prefix="semantic-golden-") as temp:
        directory = Path(temp)
        base_db = seed(directory, fixture, None)
        pc005_db = seed(directory, read_yaml(ROOT / FIXTURE), fact_text)
        if args.mode == "prepare":
            return 0
        binary = directory / "server"
        subprocess.run(["go", "build", "-o", str(binary), "./cmd/server"], cwd=BACKEND, check=True)
        with serve(binary, base_db, "fake") as base, serve(binary, pc005_db, "fake") as isolated:
            for case_id, endpoint in (("PC-007", base), ("PC-005", isolated)):
                _, app = get_context(endpoint, cases[case_id], profiles, programs)
                if not app.get("ps_document_id"):
                    request(endpoint, "/activities/draft_ps", {"application_id": app["id"]})
        args.output.mkdir(parents=True, exist_ok=False)
        save_json(args.output / "run.json", {
            "mode": args.mode, "golden_version": golden["version"],
            "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "cases": list(cases),
        })
        with serve(binary, base_db, args.mode) as base, serve(binary, pc005_db, args.mode) as isolated:
            def run_lane(lane):
                endpoint = isolated if lane == ("PC-005",) else base
                return [run_case(endpoint, cases[case_id], profiles, programs, args.output) for case_id in lane]

            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(run_lane, LANES))
        return 0 if all(all(lane) for lane in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
