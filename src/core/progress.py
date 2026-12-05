"""进度上报与取消令牌。"""

from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass(frozen=True)
class ProgressEvent:
    total: int
    done: int
    current: str = ""
    bytes_done: int = 0
    bytes_total: int = 0
    stage: str = "packing"

    @property
    def percent(self) -> int:
        return int(self.done * 100 / self.total) if self.total else 100


class CancellationToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()
