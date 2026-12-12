"""设置页：编辑常用配置并写回 config.toml。"""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from core.config import AppConfig, default_config_path, load_config, save_config


class SettingsPage(ttk.Frame):
    def __init__(self, parent, on_change=None, on_manage_tags=None) -> None:
        super().__init__(parent, padding=16)
        self.columnconfigure(0, weight=1)
        self._config = AppConfig()
        self._on_change = on_change
        self._on_manage_tags = on_manage_tags

        form = ttk.Frame(self)
        form.grid(row=0, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="配置文件").grid(row=0, column=0, sticky="w", pady=4)
        self.path_var = tk.StringVar(value=str(default_config_path()))
        ttk.Entry(form, textvariable=self.path_var).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(form, text="选择…", command=self._pick_path).grid(
            row=0, column=2, padx=(6, 0), pady=4
        )

        ttk.Label(form, text="并发数").grid(row=1, column=0, sticky="w", pady=4)
        self.workers_var = tk.IntVar(value=4)
        ttk.Spinbox(form, from_=1, to=16, textvariable=self.workers_var).grid(
            row=1, column=1, sticky="w", pady=4
        )

        self.encrypt_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(form, text="加密清单 manifest.json", variable=self.encrypt_var).grid(
            row=2, column=1, sticky="w", pady=4
        )

        ttk.Label(form, text="默认标签").grid(row=3, column=0, sticky="w", pady=4)
        self.tags_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.tags_var).grid(row=3, column=1, sticky="ew", pady=4)
        ttk.Label(form, text="逗号分隔，如 Misc；需已在标签库录入").grid(
            row=4, column=1, sticky="w"
        )

        ttk.Label(form, text="标签库").grid(row=5, column=0, sticky="w", pady=4)
        ttk.Button(form, text="标签管理…", command=self._manage_tags).grid(
            row=5, column=1, sticky="w", pady=4
        )

        note = (
            "标签库请点击“标签管理…”维护；目录标签映射、压缩级别等高级项请直接编辑 TOML 文件。"
        )
        ttk.Label(self, text=note, wraplength=820).grid(
            row=1, column=0, sticky="w", pady=(12, 8)
        )

        buttons = ttk.Frame(self)
        buttons.grid(row=2, column=0, sticky="e")
        ttk.Button(buttons, text="重新加载", command=self.reload).grid(row=0, column=0, padx=6)
        ttk.Button(buttons, text="保存", command=self.save).grid(row=0, column=1)

        self.reload()

    def _manage_tags(self) -> None:
        if self._on_manage_tags is not None:
            self._on_manage_tags()

    def _pick_path(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, title="选择配置文件", defaultextension=".toml",
            filetypes=[("TOML", "*.toml")],
        )
        if path:
            self.path_var.set(path)
            self.reload()

    def _path(self) -> Path:
        return Path(self.path_var.get().strip() or default_config_path())

    def reload(self) -> None:
        path = self._path()
        try:
            self._config = load_config(path) if path.is_file() else AppConfig()
        except Exception as exc:
            messagebox.showerror("配置读取失败", str(exc), parent=self)
            return
        self.workers_var.set(self._config.pack.workers)
        self.encrypt_var.set(self._config.pack.encrypt_manifest)
        self.tags_var.set(",".join(self._config.default_tags))

    def save(self) -> None:
        tags = tuple(part.strip() for part in self.tags_var.get().split(",") if part.strip())
        if not tags:
            messagebox.showwarning("配置非法", "默认标签不能为空", parent=self)
            return
        try:
            workers = int(self.workers_var.get())
        except (TypeError, ValueError, tk.TclError):
            workers = 4
        target = self._path()
        # 保存前重新读取磁盘配置，避免用旧快照覆盖标签管理等其他入口的改动。
        try:
            current = load_config(target) if target.is_file() else self._config
        except Exception as exc:
            messagebox.showerror("配置读取失败", str(exc), parent=self)
            return
        pack = replace(
            current.pack,
            workers=workers,
            encrypt_manifest=bool(self.encrypt_var.get()),
        )
        config = replace(current, default_tags=tags, pack=pack)
        try:
            saved = save_config(config, target)
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        self._config = config
        if self._on_change is not None:
            self._on_change()
        messagebox.showinfo("已保存", f"配置已写入:\n{saved}", parent=self)
