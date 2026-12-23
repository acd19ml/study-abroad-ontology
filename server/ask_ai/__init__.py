"""问 AI（模块设计 ask_ai.md）。B 类。运行时在 runtime.py，工具在 tools.py，接口在 api.py。"""
from server.ask_ai.runtime import Ask, ToolSpec

__all__ = ["Ask", "ToolSpec"]
