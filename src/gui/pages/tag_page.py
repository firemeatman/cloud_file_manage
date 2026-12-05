"""标签管理：维护明文标签与加密标签的对应关系。"""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from tkinter import messagebox, ttk

from core import idgen
from core.config import AppConfig, default_config_path, load_config, save_config
from core.models import TagDef


class TagPage(ttk.Frame):
    def __init__(self, parent, on_change=None) -> None:
        super().__init__(parent, padding=16)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._on_change = on_change
        self._config = AppConfig()

        ttk.Label(
            self,
            text=f"标签库保存在: {default_config_path()}",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        columns = ("name", "alias")
        self.table = ttk.Treeview(self, columns=columns, show="headings")
        self.table.heading("name", text="明文标签")
        self.table.heading("alias", text="加密标签（用于编号和文件名）")
        self.table.column("name", width=240, anchor="w")
        self.table.column("alias", width=240, anchor="w")
        self.table.grid(row=1, column=0, sticky="nsew")

        form = ttk.Frame(self)
        form.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        ttk.Label(form, text="明文标签").grid(row=0, column=0, padx=(0, 6))
        self.name_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.name_var, width=18).grid(row=0, column=1)
        ttk.Label(form, text="加密标签").grid(row=0, column=2, padx=(12, 6))
        self.alias_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.alias_var, width=14).grid(row=0, column=3)
        ttk.Button(form, text="添加", command=self.add_tag).grid(row=0, column=4, padx=(12, 0))
        ttk.Button(form, text="删除选中", command=self.delete_selected).grid(
            row=0, column=5, padx=(6, 0)
        )

        self.status_var = tk.StringVar()
        ttk.Label(self, textvariable=self.status_var).grid(row=3, column=0, sticky="w", pady=(6, 0))

        self.reload()

    def reload(self) -> None:
        path = default_config_path()
        try:
            self._config = load_config(path) if path.is_file() else AppConfig()
        except Exception as exc:
            messagebox.showerror("配置读取失败", str(exc), parent=self)
            return
        self._populate()

    def _populate(self) -> None:
        for item in self.table.get_children():
            self.table.delete(item)
        for tag in self._config.tag_library:
            self.table.insert("", "end", values=(tag.name, tag.alias))
        self.status_var.set(f"共 {len(self._config.tag_library)} 个标签")

    def _save_library(self, library: list[TagDef]) -> None:
        config = replace(self._config, tag_library=tuple(library))
        save_config(config)
        self._config = config
        self._populate()
        if self._on_change is not None:
            self._on_change()

    def add_tag(self) -> None:
        name = self.name_var.get().strip()
        alias = self.alias_var.get().strip()
        try:
            idgen.validate_name(name)
            idgen.validate_alias(alias)
        except Exception as exc:
            messagebox.showwarning("标签非法", str(exc), parent=self)
            return
        if any(tag.name == name for tag in self._config.tag_library):
            messagebox.showwarning("标签重复", f"明文标签已存在: {name}", parent=self)
            return
        if any(tag.alias == alias for tag in self._config.tag_library):
            messagebox.showwarning("标签重复", f"加密标签已存在: {alias}", parent=self)
            return
        library = list(self._config.tag_library) + [TagDef(name, alias)]
        try:
            self._save_library(library)
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        self.name_var.set("")
        self.alias_var.set("")

    def delete_selected(self) -> None:
        names = {
            self.table.item(item, "values")[0]
            for item in self.table.selection()
            if self.table.item(item, "values")
        }
        if not names:
            messagebox.showinfo("删除标签", "请先在表格中选择要删除的标签", parent=self)
            return
        library = [tag for tag in self._config.tag_library if tag.name not in names]
        try:
            self._save_library(library)
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)


class TagDialog(tk.Toplevel):
    """从“设置”页唤出的标签管理对话框。"""

    def __init__(self, parent, on_change=None) -> None:
        super().__init__(parent)
        self.title("标签管理")
        self.geometry("720x520")
        self.minsize(600, 420)
        self.transient(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.page = TagPage(self, on_change=on_change)
        self.page.grid(row=0, column=0, sticky="nsew")

        buttons = ttk.Frame(self, padding=(16, 0, 16, 12))
        buttons.grid(row=1, column=0, sticky="e")
        ttk.Button(buttons, text="关闭", command=self.destroy).pack()

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.grab_set()
        self.focus_set()
