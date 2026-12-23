"""合入门禁的两项文本检查（工单 04）：平台代码无业务内容（ADR 0003 第 1 节、实现设计 5.3）；
代码与部署配置中没有未登记的外发地址（架构设计 QS-5，ADR 0006）。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# 按设计编写的业务模块（A 类，实现设计 5.3、各模块详细设计）；其扩展点（C 类）在其下的 extensions/
BUSINESS_MODULES = {"application", "program_knowledge", "ps", "student_profile"}
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".yml", ".yaml", ".toml", ".json", ".env", ".sh", ".txt", ".conf"}
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://(?:[^@/\s'\"]+@)?([A-Za-z0-9.-]+)")
TRACING = re.compile(r"\bLANGSMITH_[A-Z_]+|\bLANGCHAIN_TRACING[A-Z_0-9]*")


def platform_paths(server: Path) -> list[Path]:
    """server/ 下的平台模块（B 类）目录。"""
    return sorted(p for p in server.iterdir() if p.is_dir() and p.name not in BUSINESS_MODULES and not p.name.startswith(("_", ".")))


def web_platform_paths(src: Path) -> list[Path]:
    """web/src 中的平台部分（微组件等，B 类）：除按设计编写的页面 pages/、业务组件 components/ 和生成的类型 gen/。"""
    if not src.is_dir():
        return []
    return sorted(p for p in src.iterdir() if p.name not in ("pages", "components", "gen") and (p.is_dir() or p.suffix in (".ts", ".tsx")))


def business(paths) -> list[str]:
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_no_business as C  # pyright: ignore[reportMissingImports]  # 词表从模型读出（scripts/check_no_business.py）
    out = []
    for p in paths:
        for h in C.scan([Path(p).resolve()]) if Path(p).resolve().is_relative_to(ROOT) else _scan_outside(C, Path(p)):
            out.append(h)
    return out


def _scan_outside(C, p):
    """仓库之外的文件（自测样例）：按同一词表逐行检查。"""
    ids_re = re.compile(r"\b%s\.(?:%s)\b(?:\.[a-z0-9_]+)?" % (C.V.PREFIX, "|".join(
        sorted({i.split(".")[1] for i in C.V.load() if i.count(".") >= 1 and "/" not in i}))))
    _, words = C.vocabulary()
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        s = line.lstrip()
        line = "" if s.startswith(("#", "//")) else line.split("  # ")[0].split(" // ")[0]
        for w in sorted({m.group(0) for m in ids_re.finditer(line)} | {w for w in words if w in line}):
            yield f"{p}:{n}: {w}"


def registered_hosts(path: Path = ROOT / "config/outbound-hosts.txt") -> set[str]:
    return {line.split("#")[0].strip() for line in path.read_text(encoding="utf-8").splitlines() if line.split("#")[0].strip()}


def _files(paths):
    for p in map(Path, paths):
        if p.is_file():
            yield p
        elif p.is_dir():
            yield from (f for f in sorted(p.rglob("*")) if f.is_file() and f.suffix in SOURCE_SUFFIXES
                        and "node_modules" not in f.parts and "__pycache__" not in f.parts)


def outbound(paths, allowed: set[str]) -> list[str]:
    out = []
    for f in _files(paths):
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(lines, 1):
            for m in URL.finditer(line):
                if m.group(1) not in allowed:
                    out.append(f"{f}:{n}: 未登记的外发地址 {m.group(1)}")
            for m in TRACING.finditer(line):
                out.append(f"{f}:{n}: 不得设置 {m.group(0)}（ADR 0006）")
    return out


WRITE = re.compile(r"\b(INSERT\s+INTO|UPDATE\s+\"?\w+\"?\s+SET|DELETE\s+FROM)\b|\.(insert|update|delete)\(\)", re.I)


def business_paths(server: Path) -> list[Path]:
    """server/ 下的业务模块（A 类）目录，含其扩展点（C 类）。"""
    return sorted(server / m for m in BUSINESS_MODULES if (server / m).is_dir())


def bypass(paths) -> list[str]:
    """业务模块中的写库语句：业务写入只能作为处理函数返回的 Writes 交给业务活动入口（架构设计第 13 节“无旁路写入”，QS-2）。"""
    out = []
    for f in _files(paths):
        if f.suffix != ".py":
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if not line.lstrip().startswith("#") and (hit := WRITE.search(line)):
                out.append(f"{f}:{n}: 旁路写入 {hit.group(0)}")
    return out
