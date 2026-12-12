"""打包页：选择文件夹或多个文件，并收集打包参数。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Sequence
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES

from core.models import PackMode, PackRequest, TagDef

COMPRESS_LEVELS: dict[str, int] = {
    "仅加密不压缩（最快，推荐）": -1,
    "快速压缩（LZMA2 级别 1）": 1,
    "标准压缩（LZMA2 级别 6）": 6,
    "高压缩（LZMA2 级别 9）": 9,
}


class _ScrollableFrame(ttk.Frame):
    """带垂直滚动条的容器，内容放在 .body 中。"""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview
        )
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        background = ttk.Style(self).lookup("TFrame", "background")
        if background:
            self.canvas.configure(background=background)

        self.body = ttk.Frame(self.canvas, padding=16)
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.bind_all("<MouseWheel>", self._on_mouse_wheel, add="+")

    def _on_body_configure(self, _event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_mouse_wheel(self, event) -> None:
        widget = self.winfo_containing(event.x_root, event.y_root)
        if widget is None:
            return
        if widget.winfo_class() in ("Listbox", "Text"):
            return
        path = str(widget)
        if path != str(self) and not path.startswith(f"{self}."):
            return
        steps = int(-event.delta / 120)
        if steps == 0:
            steps = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(steps, "units")


class PackPage(ttk.Frame):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self._tag_defs: list[TagDef] = []
        self._tag_names: list[str] = []
        self._folder: Path | None = None
        self._files: list[Path] = []

        scroller = _ScrollableFrame(self)
        scroller.grid(row=0, column=0, sticky="nsew")
        body = scroller.body
        body.columnconfigure(0, weight=1)

        form = ttk.Frame(body)
        form.grid(row=0, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        self.output_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.keep_source_var = tk.BooleanVar(value=True)
        self.workers_var = tk.IntVar(value=4)
        self.mode_var = tk.StringVar(value=PackMode.SKIP_SUBDIRS.value)
        self.mode_hint_var = tk.StringVar()

        ttk.Label(form, text="源").grid(row=0, column=0, sticky="nw", pady=4)
        source_frame = ttk.Frame(form)
        source_frame.grid(row=0, column=1, columnspan=2, sticky="ew", pady=4)
        source_frame.columnconfigure(0, weight=1)
        self.source_list = tk.Listbox(source_frame, height=4, exportselection=False)
        self.source_list.grid(row=0, column=0, sticky="ew")
        scrollbar = ttk.Scrollbar(
            source_frame, orient="vertical", command=self.source_list.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.source_list.configure(yscrollcommand=scrollbar.set)

        source_buttons = ttk.Frame(source_frame)
        source_buttons.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Button(source_buttons, text="选择文件夹…", command=self._pick_folder).grid(
            row=0, column=0
        )
        ttk.Button(source_buttons, text="选择文件…（可多选）", command=self._pick_files).grid(
            row=0, column=1, padx=6
        )
        ttk.Button(source_buttons, text="清空", command=self._clear_sources).grid(
            row=0, column=2
        )

        ttk.Label(form, text="文件夹处理").grid(row=1, column=0, sticky="nw", pady=4)
        mode_frame = ttk.Frame(form)
        mode_frame.grid(row=1, column=1, columnspan=2, sticky="ew", pady=4)
        self._mode_buttons: list[ttk.Radiobutton] = []
        modes = (
            (PackMode.SKIP_SUBDIRS, "跳过子目录（只打包当前层文件）"),
            (PackMode.PACK_SUBDIRS, "子目录直接打包（每个子目录各打成一个包）"),
            (PackMode.WHOLE, "整体打包（所选文件夹打成一个包）"),
        )
        for index, (mode, text) in enumerate(modes):
            button = ttk.Radiobutton(
                mode_frame, text=text, value=mode.value, variable=self.mode_var
            )
            button.grid(row=index, column=0, sticky="w")
            self._mode_buttons.append(button)
        ttk.Label(mode_frame, textvariable=self.mode_hint_var).grid(
            row=len(modes), column=0, sticky="w", pady=(4, 0)
        )

        self.output_entry = self._add_path_row(form, 2, "输出目录（可拖入）", self.output_var)

        ttk.Label(form, text="标签").grid(row=3, column=0, sticky="nw", pady=4)
        tag_frame = ttk.Frame(form)
        tag_frame.grid(row=3, column=1, columnspan=2, sticky="ew", pady=4)
        tag_frame.columnconfigure(0, weight=1)
        self.tag_list = tk.Listbox(
            tag_frame, height=4, selectmode="extended", exportselection=False
        )
        self.tag_list.grid(row=0, column=0, sticky="ew")
        tag_scrollbar = ttk.Scrollbar(
            tag_frame, orient="vertical", command=self.tag_list.yview
        )
        tag_scrollbar.grid(row=0, column=1, sticky="ns")
        self.tag_list.configure(yscrollcommand=tag_scrollbar.set)
        ttk.Label(
            tag_frame,
            text="按住 Ctrl 多选；未选择时按目录映射/默认标签。标签需先在“设置 → 标签管理”中录入。",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        ttk.Label(form, text="主密码").grid(row=4, column=0, sticky="w", pady=4)
        ttk.Entry(form, textvariable=self.password_var, show="*").grid(
            row=4, column=1, columnspan=2, sticky="ew", pady=4
        )
        ttk.Label(form, text="密码不会被保存，请自行备份").grid(
            row=5, column=1, columnspan=2, sticky="w"
        )

        ttk.Checkbutton(
            form, text="打包成功后保留源文件", variable=self.keep_source_var
        ).grid(row=6, column=1, columnspan=2, sticky="w", pady=4)

        ttk.Label(form, text="并发数").grid(row=7, column=0, sticky="w", pady=4)
        options = ttk.Frame(form)
        options.grid(row=7, column=1, columnspan=2, sticky="w", pady=4)
        ttk.Spinbox(
            options, from_=1, to=16, width=5, textvariable=self.workers_var
        ).grid(row=0, column=0)
        ttk.Label(options, text="压缩方式").grid(row=0, column=1, padx=(20, 6))
        self.compress_var = tk.StringVar(value=next(iter(COMPRESS_LEVELS)))
        self.compress_box = ttk.Combobox(
            options,
            textvariable=self.compress_var,
            values=list(COMPRESS_LEVELS),
            state="readonly",
            width=26,
        )
        self.compress_box.grid(row=0, column=2)
        ttk.Label(
            form, text="视频等已压缩文件建议“仅加密”；单个大文件无法靠多线程加速。"
        ).grid(row=8, column=1, columnspan=2, sticky="w")

        tip = (
            "提示：归档名由“加密标签 + 6 位随机编号 + 打包日期”组成，如 [Gam]a3f9k2_20261212.7z；"
            "打包完成后会自动导入生成的 manifest.json 编号表。"
        )
        self._tip_label = ttk.Label(body, text=tip, wraplength=760)
        self._tip_label.grid(row=1, column=0, sticky="w", pady=(12, 8))
        body.bind("<Configure>", self._resize_tip, add="+")

        self.start_button = ttk.Button(self, text="开始打包")
        self.start_button.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 16), ipady=4)

        self._enable_drag_drop()
        self._refresh_sources()

    def _resize_tip(self, event) -> None:
        self._tip_label.configure(wraplength=max(360, event.width - 8))

    def _enable_drag_drop(self) -> None:
        self.source_list.drop_target_register(DND_FILES)
        self.source_list.dnd_bind("<<Drop>>", self._on_source_drop)
        self.output_entry.drop_target_register(DND_FILES)
        self.output_entry.dnd_bind("<<Drop>>", self._on_output_drop)

    def _dropped_paths(self, event) -> list[Path]:
        try:
            items = self.tk.splitlist(event.data)
        except tk.TclError:
            items = [event.data]
        return [Path(item) for item in items if item]

    def _on_source_drop(self, event):
        paths = self._dropped_paths(event)
        if len(paths) == 1 and paths[0].is_dir():
            self._folder = paths[0].resolve()
            self._files = []
        elif paths and all(path.is_file() for path in paths):
            if len({path.parent.resolve() for path in paths}) != 1:
                messagebox.showwarning("拖入文件", "请选择同一文件夹下的多个文件", parent=self)
                return event.action
            self._files = [path.resolve() for path in paths]
            self._folder = None
        elif paths:
            messagebox.showwarning(
                "拖入内容", "请拖入一个文件夹，或同一文件夹下的多个文件", parent=self
            )
            return event.action
        else:
            return event.action
        self._refresh_sources()
        return event.action

    def _on_output_drop(self, event):
        paths = self._dropped_paths(event)
        if not paths:
            return event.action
        target = paths[0].resolve()
        self.output_var.set(str(target if target.is_dir() else target.parent))
        return event.action

    def _add_path_row(
        self, parent: ttk.Frame, row: int, label: str, var: tk.StringVar
    ) -> ttk.Entry:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        entry = ttk.Entry(parent, textvariable=var)
        entry.grid(row=row, column=1, sticky="ew", pady=4)
        ttk.Button(parent, text="浏览…", command=lambda: self._pick_dir(var)).grid(
            row=row, column=2, padx=(6, 0), pady=4
        )
        return entry

    def _pick_dir(self, var: tk.StringVar) -> None:
        path = filedialog.askdirectory(parent=self)
        if path:
            var.set(path)

    def _pick_folder(self) -> None:
        path = filedialog.askdirectory(parent=self)
        if not path:
            return
        self._folder = Path(path)
        self._files = []
        self._refresh_sources()

    def _pick_files(self) -> None:
        paths = filedialog.askopenfilenames(parent=self, title="选择要打包的文件")
        if not paths:
            return
        files = [Path(path).resolve() for path in paths]
        if len({path.parent for path in files}) != 1:
            messagebox.showwarning(
                "选择文件", "请选择同一文件夹下的多个文件", parent=self
            )
            return
        self._files = files
        self._folder = None
        self._refresh_sources()

    def _clear_sources(self) -> None:
        self._folder = None
        self._files = []
        self._refresh_sources()

    def _refresh_sources(self) -> None:
        self.source_list.delete(0, "end")
        if self._folder is not None:
            self.source_list.insert("end", f"文件夹  {self._folder}")
        for path in self._files:
            self.source_list.insert("end", f"文件    {path}")
        has_folder = self._folder is not None
        for button in self._mode_buttons:
            button.configure(state="normal" if has_folder else "disabled")
        if has_folder:
            self.mode_hint_var.set("将按所选方式处理文件夹中的内容。")
        elif self._files:
            self.mode_hint_var.set("已选择多个文件：逐个文件打包，文件夹处理方式不生效。")
        else:
            self.mode_hint_var.set(
                "请选择文件夹，或选择同一文件夹下的多个文件；也可直接把文件夹/文件拖到上方列表。"
            )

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

    def compress_level(self) -> int:
        return COMPRESS_LEVELS.get(self.compress_var.get(), -1)

    def build_request(self) -> PackRequest | None:
        if self._folder is not None:
            source_dir = self._folder
            source_files: tuple[Path, ...] = ()
            mode = PackMode(self.mode_var.get())
        elif self._files:
            source_dir = self._files[0].parent
            source_files = tuple(self._files)
            mode = PackMode.RECURSIVE
        else:
            return None
        output = self.output_var.get().strip()
        password = self.password_var.get()
        if not output or not password:
            return None
        try:
            workers = int(self.workers_var.get())
        except (TypeError, ValueError, tk.TclError):
            workers = 4
        return PackRequest(
            source_dir=source_dir,
            output_dir=Path(output),
            mode=mode,
            source_files=source_files,
            tags=self.selected_tags(),
            password=password,
            keep_source=bool(self.keep_source_var.get()),
            workers=workers,
            compress_level=self.compress_level(),
        )
