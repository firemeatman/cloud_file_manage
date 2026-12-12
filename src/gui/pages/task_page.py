"""任务页：进度、日志与取消。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from core.progress import ProgressEvent


class TaskPage(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent, padding=16)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, weight=1)

        self.status_var = tk.StringVar(value="空闲")
        ttk.Label(top, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        self.cancel_button = ttk.Button(top, text="取消", state="disabled")
        self.cancel_button.grid(row=0, column=1, sticky="e")

        self.progress = ttk.Progressbar(self, maximum=100, value=0)
        self.progress.grid(row=1, column=0, sticky="ew", pady=8)

        self.log_view = tk.Text(self, height=18, state="disabled", wrap="none")
        self.log_view.grid(row=2, column=0, sticky="nsew")

    def reset(self, total: int = 0) -> None:
        self.progress.configure(maximum=max(1, total), value=0)
        self.status_var.set(f"准备打包，共 {total} 项" if total else "准备打包…")
        self._clear_log()
        self.cancel_button.configure(state="normal")

    def set_running(self, running: bool) -> None:
        self.cancel_button.configure(state="normal" if running else "disabled")

    def update_progress(self, event: ProgressEvent) -> None:
        name = event.current or ""
        if event.bytes_total > 0:
            value = min(event.bytes_done, event.bytes_total)
            self.progress.configure(maximum=event.bytes_total, value=value)
            percent = int(value * 100 / event.bytes_total)
            size_text = (
                f"{value / 1024 / 1024:.1f}/{event.bytes_total / 1024 / 1024:.1f} MB"
            )
        else:
            self.progress.configure(maximum=max(1, event.total), value=event.done)
            percent = event.percent
            size_text = f"{event.done}/{event.total}"
        self.status_var.set(
            f"{percent}%  {size_text}  ({event.done}/{event.total})  {name}"
        )

    def append_log(self, text: str) -> None:
        self.log_view.configure(state="normal")
        self.log_view.insert("end", text + "\n")
        self.log_view.see("end")
        self.log_view.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_view.configure(state="normal")
        self.log_view.delete("1.0", "end")
        self.log_view.configure(state="disabled")
