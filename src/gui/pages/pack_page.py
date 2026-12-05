"""打包页：收集打包参数。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Sequence
from pathlib import Path
from tkinter import filedialog, ttk

from core.models import PackRequest, TagDef


class PackPage(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent, padding=16)
        self.columnconfigure(0, weight=1)

        self._tag_defs: list[TagDef] = []
        self._tag_names: list[str] = []

        form = ttk.Frame(self)
        form.grid(row=0, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        self.source_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.keep_source_var = tk.BooleanVar(value=True)
        self.workers_var = tk.IntVar(value=4)

        self._add_path_row(form, 0, "源目录", self.source_var)
        self._add_path_row(form, 1, "输出目录", self.output_var)

        ttk.Label(form, text="标签").grid(row=2, column=0, sticky="nw", pady=4)
        tag_frame = ttk.Frame(form)
        tag_frame.grid(row=2, column=1, columnspan=2, sticky="ew", pady=4)
        tag_frame.columnconfigure(0, weight=1)
        self.tag_list = tk.Listbox(
            tag_frame, height=5, selectmode="extended", exportselection=False
        )
        self.tag_list.grid(row=0, column=0, sticky="ew")
        scrollbar = ttk.Scrollbar(tag_frame, orient="vertical", command=self.tag_list.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tag_list.configure(yscrollcommand=scrollbar.set)
        ttk.Label(
            tag_frame,
            text="按住 Ctrl 多选；未选择时按目录映射/默认标签。标签需先在“设置 → 标签管理”中录入。",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        ttk.Label(form, text="主密码").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.password_var, show="*").grid(
            row=3, column=1, columnspan=2, sticky="ew", pady=4
        )
        ttk.Label(form, text="密码不会被保存，请自行备份").grid(
            row=4, column=1, columnspan=2, sticky="w"
        )

        ttk.Checkbutton(
            form, text="打包成功后保留源文件", variable=self.keep_source_var
        ).grid(row=5, column=1, columnspan=2, sticky="w", pady=4)

        ttk.Label(form, text="并发数").grid(row=6, column=0, sticky="w", pady=4)
        ttk.Spinbox(form, from_=1, to=16, textvariable=self.workers_var).grid(
            row=6, column=1, sticky="w", pady=4
        )

        tip = (
            "提示：归档名由“加密标签 + 序号”组成，如 [Gam]1437.zip；"
            "打包完成后会自动导入生成的 manifest.json 编号表。"
        )
        ttk.Label(self, text=tip, wraplength=820).grid(
            row=1, column=0, sticky="w", pady=(12, 8)
        )

        self.start_button = ttk.Button(self, text="开始打包")
        self.start_button.grid(row=2, column=0, sticky="ew", ipady=4)

    def _add_path_row(
        self, parent: ttk.Frame, row: int, label: str, var: tk.StringVar
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=var).grid(row=row, column=1, sticky="ew", pady=4)
        ttk.Button(
            parent, text="浏览…", command=lambda: self._pick_dir(var)
        ).grid(row=row, column=2, padx=(6, 0), pady=4)

    def _pick_dir(self, var: tk.StringVar) -> None:
        path = filedialog.askdirectory(parent=self)
        if path:
            var.set(path)

    def set_tag_choices(self, tags: Sequence[TagDef]) -> None:
        selected = {
            self._tag_names[index]
            for index in self.tag_list.curselection()
            if index < len(self._tag_names)
        }
        self._tag_defs = list(tags)
        self._tag_names = [tag.name for tag in self._tag_defs]
        self.tag_list.delete(0, "end")
        for tag in self._tag_defs:
            self.tag_list.insert("end", f"{tag.name}  →  {tag.alias}")
        for index, name in enumerate(self._tag_names):
            if name in selected:
                self.tag_list.selection_set(index)

    def selected_tags(self) -> tuple[str, ...]:
        return tuple(
            self._tag_names[index]
            for index in self.tag_list.curselection()
            if index < len(self._tag_names)
        )

    def build_request(self) -> PackRequest | None:
        source = self.source_var.get().strip()
        output = self.output_var.get().strip()
        password = self.password_var.get()
        if not source or not output or not password:
            return None
        try:
            workers = int(self.workers_var.get())
        except (TypeError, ValueError, tk.TclError):
            workers = 4
        return PackRequest(
            source_dir=Path(source),
            output_dir=Path(output),
            tags=self.selected_tags(),
            password=password,
            keep_source=bool(self.keep_source_var.get()),
            workers=workers,
        )

    def set_context(self, output_dir: Path, password: str) -> None:
        self.output_var.set(str(output_dir))
        if password:
            self.password_var.set(password)
