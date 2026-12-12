"""python -m gui 入口（tkinter + tkinterdnd2 拖拽支持）。"""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import font, ttk

from tkinterdnd2 import TkinterDnD

_SRC = Path(__file__).resolve().parents[1]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from gui.main_window import MainWindow  # noqa: E402


def main() -> int:
    root = TkinterDnD.Tk()
    root.title("Cloud File Manage")
    root.geometry("1000x700")
    root.minsize(820, 560)

    style = ttk.Style(root)
    for theme in ("vista", "clam"):
        if theme in style.theme_names():
            style.theme_use(theme)
            break

    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
        try:
            font.nametofont(name).configure(size=10)
        except tk.TclError:
            pass

    window = MainWindow(root)
    root.mainloop()
    del window
    return 0


if __name__ == "__main__":
    sys.exit(main())
