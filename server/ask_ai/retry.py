"""一个步骤中向大模型重复发送的规则（ask-ai-run.md 第 4.1 节）。B 类。"""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field

from server.llm import faults
from server.llm.faults import Fault

TWICE = {faults.LIMITED, faults.SERVER, faults.UNREACHABLE}  # 重试 2 次的；其余能重试的 1 次
COUNTED = TWICE | {faults.TIMEOUT}  # 计入暂停调用的


@dataclass
class Retries:
    """各种失败合计最多 2 次。等待随机增减 20%；服务方要求等更久的按它，超过 longest 就不再发送。"""
    waits: tuple[float, float] = (1.0, 3.0)
    longest: float = 15
    done: Counter = field(default_factory=Counter)
    wait: float | None = None  # 最近一次失败后等多久再发；不再发送的为空

    @property
    def count(self) -> int:
        return self.done.total()

    def plan(self, fault: Fault, left: float = float("inf")) -> float | None:
        """left：剩余的时间。"""
        self.wait, n = None, self.count
        if fault.retriable and n < 2 and self.done[fault.kind] < (2 if fault.kind in TWICE else 1):
            wait = max((self.waits[n] if fault.kind in TWICE else self.waits[0]) * random.uniform(0.8, 1.2), fault.wait or 0.0)
            if wait <= self.longest and wait < left:
                self.wait = wait
                self.done[fault.kind] += 1
        return self.wait
