"""还原页：使用已导入的编号表检索编号并解包到目标目录。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from core import pipeline
from gui.pages.import_page import ImportedCatalog


class RestorePage(ttk.Frame):
    def __init__(self, parent, get_session=None, on_request_import=None) -> None:
        super().__init__(parent, padding=16)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        self._get_session = get_session
        self._on_request_import = on_request_import
        self._events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._busy = False

        status_row = ttk.Frame(self)
        status_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        status_row.columnconfigure(0, weight=1)
        self.file_status_var = tk.StringVar(value="尚未导入编号表")
        ttk.Label(status_row, textvariable=self.file_status_var).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Button(status_row, text="前往导入", command=self._request_import).grid(
            row=0, column=1, sticky="e"
        )

        search_row = ttk.Frame(self)
        search_row.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        search_row.columnconfigure(1, weight=1)
        ttk.Label(search_row, text="检索").grid(row=0, column=0, padx=(0, 6))
        self.keyword_var = tk.StringVar()
        entry = ttk.Entry(search_row, textvariable=self.keyword_var)
        entry.grid(row=0, column=1, sticky="ew")
        entry.bind("<Return>", lambda _event: self.search())
        ttk.Button(search_row, text="检索", command=self.search).grid(row=0, column=2, padx=6)

        columns = ("code", "archive", "name", "size")
        self.table = ttk.Treeview(
            self, columns=columns, show="headings", selectmode="extended"
        )
        headings = {
            "code": ("编号", 190),
            "archive": ("归档", 200),
            "name": ("原文件名", 320),
            "size": ("大小", 110),
        }
        for key, (title, width) in headings.items():
            self.table.heading(key, text=title)
            self.table.column(key, width=width, anchor="w")
        self.table.grid(row=2, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.table.yview)
        scrollbar.grid(row=2, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scrollbar.set)

        bottom = ttk.Frame(self)
        bottom.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        bottom.columnconfigure(1, weight=1)
        ttk.Label(bottom, text="目标目录").grid(row=0, column=0, padx=(0, 6))
        self.dest_var = tk.StringVar()
        ttk.Entry(bottom, textvariable=self.dest_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(bottom, text="浏览…", command=self._pick_dest).grid(row=0, column=2, padx=6)
        self.restore_button = ttk.Button(
            bottom, text="还原选中", command=self.restore_selected
        )
        self.restore_button.grid(row=0, column=3)

        self.status_var = tk.StringVar()
        ttk.Label(self, textvariable=self.status_var).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )

    def _session(self) -> ImportedCatalog | None:
        return self._get_session() if self._get_session is not None else None

    def refresh_catalog_status(self) -> None:
        session = self._session()
        for item in self.table.get_children():
            self.table.delete(item)
        if session is None:
            self.file_status_var.set("尚未导入编号表，请先到“导入”页导入 manifest.json")
            self.status_var.set("")
            return
        manifest = session.manifest
        self.file_status_var.set(
            f"当前编号表: {session.manifest_path}（{len(manifest.entries)} 条）"
        )
        self.search()

    def _request_import(self) -> None:
        if self._on_request_import is not None:
            self._on_request_import()

    def _require_session(self) -> ImportedCatalog | None:
        session = self._session()
        if session is None:
            messagebox.showinfo(
                "还原", "请先在“导入”页导入 manifest.json 编号表", parent=self
            )
            self._request_import()
            return None
        return session

    def _pick_dest(self) -> None:
        path = filedialog.askdirectory(parent=self)
        if path:
            self.dest_var.set(path)

    def search(self) -> None:
        session = self._require_session()
        if session is None:
            return
        entries = session.manifest.search(keyword=self.keyword_var.get().strip())
        for item in self.table.get_children():
            self.table.delete(item)
        for entry in entries:
            name = f"{entry.original_name}/" if entry.is_dir else entry.original_name
            self.table.insert(
                "",
                "end",
                values=(entry.code, entry.archive_name, name, f"{entry.size:,}"),
            )
        self.status_var.set(f"共 {len(entries)} 条")

    def _selected_codes(self) -> list[str]:
        items = list(self.table.selection())
        if not items:
            items = list(self.table.get_children())
        return [
            str(self.table.item(item, "values")[0])
            for item in items
            if self.table.item(item, "values")
        ]

    def restore_selected(self) -> None:
        if self._busy:
            return
        session = self._require_session()
        if session is None:
            return
        dest = self.dest_var.get().strip()
        if not dest:
            messagebox.showinfo("还原", "请选择目标目录", parent=self)
            return
        codes = self._selected_codes()
        if not codes:
            messagebox.showinfo("还原", "没有可还原的条目", parent=self)
            return

        password = session.password
        if not password:
            password = simpledialog.askstring(
                "主密码", "请输入归档主密码：", show="*", parent=self
            )
            if not password:
                return

        self._busy = True
        self.restore_button.configure(state="disabled")
        self.status_var.set(f"正在还原 {len(codes)} 个文件…")
        self._thread = threading.Thread(
            target=self._run_restore,
            args=(session.catalog_dir, codes, Path(dest), password),
            daemon=True,
        )
        self._thread.start()
        self.after(100, self._poll)

    def _run_restore(self, catalog: Path, codes: list[str], dest: Path, password: str) -> None:
        try:
            paths = pipeline.restore(catalog, codes, dest, password)
            self._events.put(("done", paths))
        except Exception as exc:
            self._events.put(("error", str(exc)))

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self._events.get_nowait()
                if kind == "done":
                    self._finish()
                    messagebox.showinfo(
                        "还原完成",
                        f"已还原 {len(payload)} 个文件到:\n{self.dest_var.get()}",
                        parent=self,
                    )
                elif kind == "error":
                    self._finish()
                    messagebox.showerror("还原失败", str(payload), parent=self)
        except queue.Empty:
            pass
        if self._busy:
            try:
                self.after(100, self._poll)
            except tk.TclError:
                pass

    def _finish(self) -> None:
        self._busy = False
        self.restore_button.configure(state="normal")
        session = self._session()
        if session is not None:
            self.status_var.set(
                f"当前编号表共 {len(session.manifest.entries)} 条"
            )
        else:
            self.status_var.set("")
