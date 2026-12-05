"""后台线程封装：打包任务与事件队列（不依赖 UI 框架）。"""

from __future__ import annotations

import queue
import threading

from core import pipeline
from core.config import AppConfig
from core.errors import OperationCancelled
from core.models import PackRequest
from core.progress import CancellationToken


class PackWorker:
    """在后台线程执行打包，通过 queue 把事件交给主线程处理。"""

    def __init__(
        self,
        request: PackRequest,
        config: AppConfig,
        events: queue.Queue[tuple[str, object]],
    ) -> None:
        self._request = request
        self._config = config
        self._events = events
        self._token = CancellationToken()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self._token.cancel()

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def _run(self) -> None:
        try:
            result = pipeline.pack(
                self._request,
                config=self._config,
                cancel=self._token,
                on_progress=lambda event: self._events.put(("progress", event)),
            )
            self._events.put(("completed", result))
        except OperationCancelled:
            self._events.put(("cancelled", None))
        except Exception as exc:  # 交给界面提示
            self._events.put(("failed", str(exc)))
