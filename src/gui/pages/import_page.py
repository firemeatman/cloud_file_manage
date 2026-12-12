"""导入页：导入 manifest.json 编号表、浏览条目并支持多表合并。"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from core.manifest import Manifest


@dataclass
class ImportedCatalog:
    """当前已导入的编号表及打开它时使用的密码。"""

    manifest_path: Path
    password: str
    manifest: Manifest

    @property
    def catalog_dir(self) -> Path:
        return self.manifest_path.parent


class ImportPage(ttk.Frame):
    def __init__(self, parent, on_session_changed=None) -> None:
        super().__init__(parent, padding=16)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        self._on_session_changed = on_session_changed
        self._session: ImportedCatalog | None = None

        context = ttk.Frame(self)
        context.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        context.columnconfigure(1, weight=1)
        ttk.Label(context, text="编号表文件").grid(row=0, column=0, padx=(0, 6))
        self.path_var = tk.StringVar()
        path_entry = ttk.Entry(context, textvariable=self.path_var)
        path_entry.grid(row=0, column=1, sticky="ew")
        path_entry.bind("<Return>", lambda _event: self.import_manifest())
        ttk.Button(context, text="浏览…", command=self._pick_manifest).grid(
            row=0, column=2, padx=6
        )
        ttk.Label(context, text="密码").grid(row=0, column=3, padx=(6, 6))
        self.password_var = tk.StringVar()
        ttk.Entry(context, textvariable=self.password_var, width=18).grid(
            row=0, column=4
        )
        ttk.Button(context, text="导入", command=self.import_manifest).grid(
            row=0, column=5, padx=(6, 0)
        )

        self.file_status_var = tk.StringVar(value="尚未导入编号表")
        ttk.Label(self, textvariable=self.file_status_var).grid(
            row=1, column=0, sticky="w", pady=(0, 8)
        )

        toolbar = ttk.Frame(self)
        toolbar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        toolbar.columnconfigure(1, weight=1)
        ttk.Label(toolbar, text="过滤").grid(row=0, column=0, padx=(0, 6))
        self.filter_var = tk.StringVar()
        ttk.Entry(toolbar, textvariable=self.filter_var).grid(row=0, column=1, sticky="ew")
        self.filter_var.trace_add("write", lambda *_: self._populate())
        ttk.Button(toolbar, text="编号表合并…", command=self.merge_manifests).grid(
            row=0, column=2, padx=(6, 0)
        )
        ttk.Button(toolbar, text="删除选中", command=self.delete_selected).grid(
            row=0, column=3, padx=(6, 0)
        )
        ttk.Button(toolbar, text="导出 CSV", command=self.export_csv).grid(
            row=0, column=4, padx=(6, 0)
        )

        columns = ("code", "archive", "name", "tags", "size", "status")
        self.table = ttk.Treeview(self, columns=columns, show="headings")
        headings = {
            "code": ("编号", 190),
            "archive": ("归档", 190),
            "name": ("原文件名", 280),
            "tags": ("明文标签", 140),
            "size": ("大小", 100),
            "status": ("状态", 90),
        }
        for key, (title, width) in headings.items():
            self.table.heading(key, text=title)
            self.table.column(key, width=width, anchor="w")
        self.table.grid(row=3, column=0, sticky="nsew")
        self.table.bind("<Delete>", lambda _event: self.delete_selected())

        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.table.yview)
        scrollbar.grid(row=3, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scrollbar.set)

        self.status_var = tk.StringVar()
        ttk.Label(self, textvariable=self.status_var).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )

    @property
    def session(self) -> ImportedCatalog | None:
        return self._session

    def _pick_manifest(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="选择编号表",
            filetypes=[("编号表", "manifest.json"), ("JSON", "*.json"), ("所有文件", "*.*")],
        )
        if path:
            self.path_var.set(path)
            self.import_manifest()

    def import_manifest(self) -> bool:
        text = self.path_var.get().strip()
        if not text:
            messagebox.showinfo("导入编号表", "请先选择 manifest.json 文件", parent=self)
            return False
        return self.load_manifest(Path(text), self.password_var.get())

    def load_manifest(self, path: Path, password: str = "") -> bool:
        path = Path(path)
        if not path.is_file():
            messagebox.showerror("导入失败", f"文件不存在: {path}", parent=self)
            return False
        try:
            manifest = Manifest.open(path, password or None)
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc), parent=self)
            return False
        self.path_var.set(str(path))
        self.password_var.set(password)
        self._session = ImportedCatalog(path, password, manifest)
        self._populate()
        self._notify()
        return True

    def set_context(self, output_dir: Path, password: str) -> None:
        """打包完成后自动导入输出目录中的编号表。"""
        self.load_manifest(Path(output_dir) / "manifest.json", password)

    def merge_manifests(self) -> None:
        session = self._session
        if session is None:
            messagebox.showinfo(
                "编号表合并", "请先导入当前编号表，再合并其他编号表", parent=self
            )
            self._pick_manifest()
            return
        paths = filedialog.askopenfilenames(
            parent=self,
            title="选择要合并的编号表（可多选）",
            filetypes=[("编号表", "manifest.json"), ("JSON", "*.json"), ("所有文件", "*.*")],
        )
        if not paths:
            return
        current = session.manifest_path.resolve()
        sources = [Path(path) for path in paths if Path(path).resolve() != current]
        if not sources:
            messagebox.showinfo("编号表合并", "没有选择当前编号表以外的文件", parent=self)
            return

        loaded, errors = self._load_merge_sources(sources)
        added = duplicates = 0
        conflicts: list[str] = []
        for path, other in loaded:
            archive_dir = ""
            if path.parent.resolve() != session.manifest_path.parent.resolve():
                archive_dir = str(path.parent.resolve())
            result = session.manifest.merge_from(other, archive_dir=archive_dir)
            added += result.added
            duplicates += result.duplicates
            conflicts.extend(result.conflicts)

        if added or duplicates or conflicts:
            try:
                session.manifest.save(session.manifest_path)
            except Exception as exc:
                messagebox.showerror("保存失败", str(exc), parent=self)
                return
            self._populate()
            self._notify()

        lines = [
            f"新增 {added} 条",
            f"跳过重复 {duplicates} 条",
            f"冲突 {len(conflicts)} 条（保留当前编号表中的版本）",
        ]
        if conflicts:
            lines.append("冲突编号：" + "、".join(conflicts[:10]))
            if len(conflicts) > 10:
                lines.append("…")
        if errors:
            lines.append("")
            lines.append("未能合并：")
            lines.extend(errors)
        messagebox.showinfo("编号表合并完成", "\n".join(lines), parent=self)

    def _load_merge_sources(
        self, paths: list[Path]
    ) -> tuple[list[tuple[Path, Manifest]], list[str]]:
        password = self._session.password if self._session else self.password_var.get()
        loaded: list[tuple[Path, Manifest]] = []
        failed: list[Path] = []
        for path in paths:
            try:
                loaded.append((path.resolve(), Manifest.open(path, password or None)))
            except Exception:
                failed.append(path)

        errors: list[str] = []
        if failed:
            answer = simpledialog.askstring(
                "编号表合并",
                "以下编号表无法用当前密码打开，请输入这些编号表的主密码：\n"
                + "\n".join(path.name for path in failed),
                parent=self,
            )
            if answer is not None and answer != password:
                if not messagebox.askyesno(
                    "主密码不一致",
                    "所选编号表使用了不同的主密码，合并后这些编号表的归档将无法用"
                    "当前编号表的密码还原。\n是否继续合并？",
                    parent=self,
                ):
                    answer = None
            for path in failed:
                if answer is None:
                    errors.append(f"{path.name}: 已取消")
                    continue
                try:
                    loaded.append((path.resolve(), Manifest.open(path, answer or None)))
                except Exception as exc:
                    errors.append(f"{path.name}: {exc}")
        return loaded, errors

    def _notify(self) -> None:
        if self._on_session_changed is not None:
            self._on_session_changed(self._session)

    def _populate(self) -> None:
        self._clear()
        if self._session is None:
            self.file_status_var.set("尚未导入编号表")
            self.status_var.set("")
            return
        manifest = self._session.manifest
        encrypted = "已加密" if manifest.encrypted else "未加密"
        self.file_status_var.set(
            f"当前编号表: {self._session.manifest_path}（{encrypted}）"
        )
        entries = manifest.search(keyword=self.filter_var.get().strip())
        for entry in entries:
            self.table.insert(
                "",
                "end",
                values=(
                    entry.code,
                    entry.archive_name,
                    f"{entry.original_name}/" if entry.is_dir else entry.original_name,
                    "|".join(entry.tags),
                    f"{entry.size:,}",
                    entry.status.value,
                ),
            )
        self.status_var.set(f"共 {len(entries)} 条")

    def _clear(self) -> None:
        for item in self.table.get_children():
            self.table.delete(item)

    def delete_selected(self) -> None:
        session = self._session
        if session is None:
            messagebox.showinfo("删除记录", "请先导入编号表", parent=self)
            return
        codes = {
            str(self.table.item(item, "values")[0])
            for item in self.table.selection()
            if self.table.item(item, "values")
        }
        if not codes:
            messagebox.showinfo(
                "删除记录", "请先在表格中选择要删除的记录", parent=self
            )
            return
        if not messagebox.askyesno(
            "删除记录",
            f"确定从编号表中删除选中的 {len(codes)} 条记录吗？\n\n"
            "只会移除编号表记录，不会删除归档文件。",
            parent=self,
        ):
            return

        original = session.manifest.entries
        kept = [entry for entry in original if entry.code not in codes]
        removed = len(original) - len(kept)
        if not removed:
            messagebox.showinfo("删除记录", "选中的记录已不存在", parent=self)
            return
        session.manifest.entries = kept
        try:
            session.manifest.save(session.manifest_path)
        except Exception as exc:
            session.manifest.entries = original
            messagebox.showerror("删除失败", str(exc), parent=self)
            return
        self._populate()
        self._notify()
        messagebox.showinfo(
            "删除完成",
            f"已从编号表删除 {removed} 条记录，归档文件未删除。",
            parent=self,
        )

    def export_csv(self) -> None:
        if self._session is None:
            messagebox.showinfo("导出", "请先导入编号表", parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self,
            title="导出对照表",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        try:
            self._session.manifest.export_csv(Path(path))
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)
            return
        messagebox.showinfo(
            "导出完成",
            f"已导出到:\n{path}\n\n文件包含标签对照表和编号表；CSV 为明文，请勿上传网盘。",
            parent=self,
        )
