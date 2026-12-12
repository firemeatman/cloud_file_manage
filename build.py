#!/usr/bin/env python
"""把项目打包为 Windows 可执行程序（基于 PyInstaller）。

用法：
    python build.py                    # 交互式选择构建目标与打包形式
    python build.py --gui              # 仅构建图形界面 CloudFileManage.exe
    python build.py --cli              # 仅构建命令行 cfm.exe
    python build.py --all              # 同时构建两者
    python build.py --gui --onedir     # 目录形式（启动更快，文件较多）

产物位于 dist/ 目录，可直接分发给没有 Python 环境的用户。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC_DIR = ROOT / "src"
BUILD_DIR = ROOT / "build" / "pyinstaller"
ENTRY_DIR = BUILD_DIR / "entries"
DIST_DIR = ROOT / "dist"
EXAMPLE_CONFIG = ROOT / "config.example.toml"

TARGETS = {
    "gui": {"name": "CloudFileManage", "module": "gui.app", "console": False},
    "cli": {"name": "cfm", "module": "cli.commands", "console": True},
}

ENTRY_TEMPLATE = """\
import sys

from {module} import main

if __name__ == "__main__":
    sys.exit(main())
"""


def ensure_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("未检测到 PyInstaller，请先安装：")
        print("    pip install pyinstaller")
        print("或安装开发依赖：pip install -e .[dev]")
        raise SystemExit(1) from None


def ask_choice(title: str, options: list[tuple[str, str]], default: str) -> str:
    """在终端中让用户选择，返回选项键。"""
    print(title)
    keys = [key for key, _ in options]
    for index, (_key, label) in enumerate(options, start=1):
        print(f"  {index}) {label}")
    default_index = str(keys.index(default) + 1)
    while True:
        try:
            answer = input(f"请输入序号 [默认 {default_index}]: ").strip()
        except EOFError:
            return default
        if not answer:
            return default
        if answer in keys:
            return answer
        if answer.isdigit() and 1 <= int(answer) <= len(keys):
            return keys[int(answer) - 1]
        print("输入无效，请重新选择。")


def write_entry(target: str) -> Path:
    ENTRY_DIR.mkdir(parents=True, exist_ok=True)
    entry = ENTRY_DIR / f"{target}_entry.py"
    entry.write_text(ENTRY_TEMPLATE.format(module=TARGETS[target]["module"]), encoding="utf-8")
    return entry


def build(target: str, onefile: bool, clean: bool, icon: Path | None) -> Path:
    spec = TARGETS[target]
    entry = write_entry(target)
    mode = "--onefile" if onefile else "--onedir"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(entry),
        "--name",
        spec["name"],
        mode,
        "--noconfirm",
        "--paths",
        str(SRC_DIR),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR / target),
        "--specpath",
        str(BUILD_DIR),
    ]
    if clean:
        cmd.append("--clean")
    if spec["console"]:
        cmd.append("--console")
    else:
        cmd.append("--windowed")
    if icon is not None:
        cmd.extend(["--icon", str(icon)])

    print(f"\n开始构建 {spec['name']}（{'单文件' if onefile else '目录'}）…")
    subprocess.run(cmd, check=True, cwd=ROOT)

    exe = (
        DIST_DIR / f"{spec['name']}.exe"
        if onefile
        else DIST_DIR / spec["name"] / f"{spec['name']}.exe"
    )
    output_dir = exe.parent
    if EXAMPLE_CONFIG.is_file():
        shutil.copy2(EXAMPLE_CONFIG, output_dir / EXAMPLE_CONFIG.name)
    return exe


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="构建 Cloud File Manage 可执行程序")
    target_group = parser.add_argument_group("构建目标")
    target_group.add_argument("--gui", action="store_true", help="构建图形界面程序")
    target_group.add_argument("--cli", action="store_true", help="构建命令行程序")
    target_group.add_argument("--all", action="store_true", help="同时构建图形界面与命令行")

    form_group = parser.add_argument_group("打包形式")
    form_group.add_argument(
        "--onefile", action="store_true", help="单文件（默认，分发方便，启动稍慢）"
    )
    form_group.add_argument("--onedir", action="store_true", help="目录（启动快，生成多个文件）")

    parser.add_argument("--icon", type=Path, help="可执行程序图标（.ico）")
    parser.add_argument(
        "--no-clean", action="store_true", help="不清理 PyInstaller 缓存，加快重复构建"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.onefile and args.onedir:
        print("--onefile 与 --onedir 只能选择其一")
        return 2

    ensure_pyinstaller()

    selected: list[str] = []
    if args.all:
        selected = ["gui", "cli"]
    else:
        if args.gui:
            selected.append("gui")
        if args.cli:
            selected.append("cli")

    if not selected:
        choice = ask_choice(
            "请选择构建目标：",
            [
                ("gui", "图形界面 CloudFileManage.exe"),
                ("cli", "命令行 cfm.exe"),
                ("all", "两者都构建"),
                ("none", "退出"),
            ],
            default="gui",
        )
        if choice == "none":
            print("已取消构建。")
            return 0
        selected = ["gui", "cli"] if choice == "all" else [choice]

    if args.onefile:
        onefile = True
    elif args.onedir:
        onefile = False
    else:
        onefile = (
            ask_choice(
                "请选择打包形式：",
                [
                    ("onefile", "单文件（分发方便，启动稍慢）"),
                    ("onedir", "目录（启动快，生成多个文件）"),
                ],
                default="onefile",
            )
            == "onefile"
        )

    icon = args.icon.resolve() if args.icon is not None else None
    if icon is not None and not icon.is_file():
        print(f"图标文件不存在: {icon}")
        return 2

    built: list[Path] = []
    for target in selected:
        try:
            built.append(build(target, onefile, not args.no_clean, icon))
        except subprocess.CalledProcessError as exc:
            print(f"\n构建 {TARGETS[target]['name']} 失败（退出码 {exc.returncode}）。")
            return exc.returncode or 1

    print("\n构建完成，产物如下：")
    for path in built:
        print(f"  {path}")
    print(f"\n分发时请把产物目录中的 {EXAMPLE_CONFIG.name} 一并复制给用户，")
    print("用户可将其改名为 config.toml 后按需修改标签与并发配置。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
