"""程序版本：构建时写入的提交号（APP_VERSION）；本地运行时取当前提交号，有未提交的改动时加 -dirty。A 类。"""
from __future__ import annotations

import os
import subprocess
from functools import cache
from pathlib import Path


@cache
def app_version() -> str:
    if v := os.environ.get("APP_VERSION"):
        return v
    try:
        out = subprocess.run(["git", "describe", "--always", "--dirty", "--exclude", "*"], cwd=Path(__file__).parent, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"
