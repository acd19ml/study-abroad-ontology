"""读取 PDF、Word 的文字层和扫描图（files.md 第 3 节）。在单独的子进程中执行，超时或超过内存就结束，只影响这一个文件。

配置（环境变量）：FILES_PARSE_SECONDS（一个文件读取与识别合计的时限，默认 120）、FILES_PARSE_MEMORY_MB（默认 1024）。
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys

OVER_MEMORY = 77  # 子进程因超过内存上限而退出的状态码


class Unreadable(Exception):
    """读不了：原因为 timeout、memory，或解析库报的错误类型。"""


def seconds() -> float:
    return float(os.environ.get("FILES_PARSE_SECONDS", 120))


def memory_mb() -> int:
    return int(os.environ.get("FILES_PARSE_MEMORY_MB", 1024))


def run_child(module: str, args: list[str], data: bytes, timeout: float) -> bytes:
    """在子进程中执行 python -m module 上限 参数…，标准输入给 data，返回标准输出；到时强制结束。"""
    try:
        r = subprocess.run([sys.executable, "-m", module, str(memory_mb()), *args], input=data, capture_output=True, timeout=max(timeout, 0.001))
    except subprocess.TimeoutExpired:
        raise Unreadable("timeout") from None
    if r.returncode == OVER_MEMORY or r.returncode == -9:  # -9：系统内存不足时被操作系统结束
        raise Unreadable("memory")
    if r.returncode:
        raise RuntimeError(f"子进程 {module} 失败：{r.stderr.decode(errors='replace')[-500:]}")
    return r.stdout


def limit_memory(mb: int) -> None:
    """子进程开头调用：每 50 毫秒看一次内存峰值，超过即退出。
    不用 setrlimit：macOS 不执行，Linux 上按地址空间计，识别引擎预留的地址空间远大于实际使用。"""
    import resource
    import threading
    import time
    unit = 1 if sys.platform == "darwin" else 1024  # ru_maxrss 的单位：macOS 为字节，Linux 为千字节

    def check():
        if resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit > mb * 1024 * 1024:
            os._exit(OVER_MEMORY)

    def watch():
        while True:
            check()
            time.sleep(0.05)
    check()
    threading.Thread(target=watch, daemon=True).start()


def read(kind: str, data: bytes, timeout: float) -> tuple[str | None, bool, list[bytes]]:
    """(文字, 是否本来就是文字, 扫描图)。kind：pdf、docx。没有图的 Word 本来就是文字，字数再少也可用。"""
    out = json.loads(run_child("server.files.reader", [kind], data, timeout))
    if "error" in out:
        raise Unreadable(out["error"])
    return out["text"], out["plain"], [base64.b64decode(x) for x in out["images"]]


# ---------- 子进程 ----------

def _docx_lines(part):
    """段落与表格按文档中的顺序；表格一行一行读，单元格以制表符隔开，合并的单元格只读一次。"""
    for block in part.iter_inner_content():
        if hasattr(block, "rows"):
            for row in block.rows:
                cells = list({id(c._tc): c for c in row.cells}.values())
                yield "\t".join(" ".join(x for x in _docx_lines(c) if x) for c in cells)
        else:
            yield block.text


def _jpegs(reader) -> list[bytes]:
    """扫描件每页嵌的 JPEG 原始字节（DCTDecode 不需解码即可送大模型）；其他编码的图像不取（没有装图像库，files.md 第 3 节）。"""
    out = []
    for page in reader.pages:
        xo = (page.get("/Resources") or {}).get("/XObject") or {}
        for ref in xo.values():
            o = ref.get_object()
            filters = o.get("/Filter")
            filters = filters if isinstance(filters, list) else [filters]
            if o.get("/Subtype") == "/Image" and filters == ["/DCTDecode"]:
                out.append(o._data)
    return out


def _read(kind: str, data: bytes) -> dict:
    if kind == "docx":
        import docx
        doc = docx.Document(io.BytesIO(data))
        return {"text": "\n".join(_docx_lines(doc)), "plain": not doc.inline_shapes, "images": []}
    import pypdf
    reader = pypdf.PdfReader(io.BytesIO(data))
    try:
        text, error = "\n".join(page.extract_text() or "" for page in reader.pages), None
    except Exception as ex:  # 文字层坏了，图可能还取得出
        text, error = None, type(ex).__name__
    images = [base64.b64encode(x).decode() for x in _jpegs(reader)]
    if error and not images:
        return {"error": error}
    return {"text": text, "plain": False, "images": images}


if __name__ == "__main__":
    limit_memory(int(sys.argv[1]))
    try:
        result = _read(sys.argv[2], sys.stdin.buffer.read())
    except Exception as ex:  # 损坏或加密的文件：各解析库抛各自的异常
        result = {"error": type(ex).__name__}
    sys.stdout.write(json.dumps(result))
