"""主窗口：打包、任务、导入、还原、设置页面的编排（tkinter / ttk）。"""

from __future__ import annotations

import queue
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from core.config import load_config
from core.models import PackResult
from gui.pages.import_page import ImportPage
from gui.pages.pack_page import PackPage
from gui.pages.restore_page import RestorePage
from gui.pages.settings_page import SettingsPage
from gui.pages.tag_page import TagDialog
from gui.pages.task_page import TaskPage
from gui.workers import PackWorker


class MainWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._worker: PackWorker | None = None
        self._active_request = None
        self._closed = False
        self._tag_dialog: TagDialog | None = None

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True)

        self.pack_page = PackPage(self.notebook)
        self.task_page = TaskPage(self.notebook)
        self.import_page = ImportPage(
            self.notebook, on_session_changed=self._on_catalog_changed
        )
        self.restore_page = RestorePage(
            self.notebook,
            get_session=lambda: self.import_page.session,
            on_request_import=self._goto_import,
        )
        self.settings_page = SettingsPage(
            self.notebook,
            on_change=self.refresh_tag_choices,
            on_manage_tags=self._open_tag_dialog,
        )

        self.notebook.add(self.pack_page, text="打包")
        self.notebook.add(self.task_page, text="任务")
        self.notebook.add(self.import_page, text="导入")
        self.notebook.add(self.restore_page, text="还原")
        self.notebook.add(self.settings_page, text="设置")

        self.pack_page.start_button.configure(command=self.start_pack)
        self.task_page.cancel_button.configure(command=self.cancel_pack)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh_tag_choices()
        self.restore_page.refresh_catalog_status()
        self.root.after(100, self._poll)

    def refresh_tag_choices(self) -> None:
        try:
            config = load_config()
        except Exception as exc:
            messagebox.showerror("配置错误", str(exc), parent=self.root)
            return
        self.pack_page.set_tag_choices(config.tag_library)

    def _on_catalog_changed(self, _session) -> None:
        self.restore_page.refresh_catalog_status()

    def _goto_import(self) -> None:
        self.notebook.select(self.import_page)

    def _open_tag_dialog(self) -> None:
        if self._tag_dialog is not None and self._tag_dialog.winfo_exists():
            self._tag_dialog.lift()
            self._tag_dialog.focus_set()
            return
        self._tag_dialog = TagDialog(self.root, on_change=self.refresh_tag_choices)

    def start_pack(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        try:
            config = load_config()
        except Exception as exc:
            messagebox.showerror("配置错误", str(exc), parent=self.root)
            return
        self.pack_page.set_tag_choices(config.tag_library)
        request = self.pack_page.build_request()
        if request is None:
            messagebox.showwarning(
                "参数不完整", "请选择源文件夹或文件，并填写输出目录和主密码", parent=self.root
            )
            return

        self.task_page.reset()
        self.notebook.select(self.task_page)
        self._active_request = request
        self._worker = PackWorker(request, config, self._events)
        self._worker.start()

    def cancel_pack(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.task_page.append_log("正在取消…")

    def _poll(self) -> None:
        if self._closed:
            return
        try:
            while True:
                kind, payload = self._events.get_nowait()
                if kind == "progress":
                    self.task_page.update_progress(payload)  # type: ignore[arg-type]
                elif kind == "completed":
                    self._on_completed(payload)  # type: ignore[arg-type]
                elif kind == "failed":
                    self._on_failed(str(payload))
                elif kind == "cancelled":
                    self._on_cancelled()
        except queue.Empty:
            pass
        try:
            self.root.after(100, self._poll)
        except tk.TclError:
            self._closed = True

    def _on_completed(self, result: PackResult) -> None:
        self._worker = None
        self.task_page.set_running(False)
        self.task_page.append_log(
            f"批次 {result.batch_id} 完成：成功 {result.succeeded}，"
            f"失败 {len(result.failed)}，跳过 {len(result.skipped)}，"
            f"耗时 {result.elapsed_seconds:.1f}s"
        )
        for entry in result.failed:
            self.task_page.append_log(
                f"失败 {entry.code} {entry.original_rel_path}: {entry.error}"
            )

        request = self._active_request
        if request is not None:
            self.import_page.set_context(Path(request.output_dir), request.password)
        self.notebook.select(self.import_page)

    def _on_failed(self, message: str) -> None:
        self._worker = None
        self.task_page.set_running(False)
        self.task_page.append_log(f"错误: {message}")
        messagebox.showerror("任务失败", message, parent=self.root)

    def _on_cancelled(self) -> None:
        self._worker = None
        self.task_page.set_running(False)
        self.task_page.append_log("任务已取消，可使用 `cfm resume` 继续该批次。")

    def on_close(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            answer = messagebox.askyesno(
                "任务进行中", "打包任务尚未完成，确定退出吗？", parent=self.root
            )
            if not answer:
                return
            self._worker.cancel()
        self._closed = True
        self.root.destroy()
