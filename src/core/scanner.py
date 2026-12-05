"""源目录扫描。"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

from core.idgen import ARCHIVE_RE, OLD_ARCHIVE_RE
from core.models import PackMode, SourceItem

DEFAULT_EXCLUDES = {".DS_Store", "Thumbs.db", "desktop.ini"}
TEMP_SUFFIXES = (".part", ".tmp", ".crdownload")


def is_ignored(path: Path) -> bool:
    name = path.name
    if not name or name.startswith("."):
        return True
    if name in DEFAULT_EXCLUDES:
        return True
    if name.lower().endswith(TEMP_SUFFIXES):
        return True
    if ARCHIVE_RE.match(name) or OLD_ARCHIVE_RE.match(name):
        return True
    return False


def scan(
    source_dir: Path,
    excludes: Sequence[str] = (),
    follow_symlinks: bool = False,
    exclude_dirs: Iterable[Path] = (),
) -> list[SourceItem]:
    source_dir = source_dir.resolve()
    if not source_dir.is_dir():
        raise NotADirectoryError(f"源目录不存在: {source_dir}")

    excluded_dirs = {Path(p).resolve() for p in exclude_dirs}
    excluded_dirs.add(source_dir / ".cfm")
    results: list[SourceItem] = []

    for root, dirs, files in os.walk(source_dir, followlinks=False):
        root_path = Path(root)
        kept_dirs = []
        for dirname in sorted(dirs):
            if dirname.startswith("."):
                continue
            candidate = (root_path / dirname).resolve()
            if candidate in excluded_dirs:
                continue
            kept_dirs.append(dirname)
        dirs[:] = kept_dirs

        for filename in sorted(files):
            path = root_path / filename
            if is_ignored(path):
                continue
            if path.is_symlink() and not follow_symlinks:
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size <= 0:
                continue
            results.append(
                SourceItem(path=path, rel_path=path.relative_to(source_dir), size=size)
            )

    results.sort(key=lambda item: item.rel_path.as_posix())
    return results


def iter_directory_files(
    root: Path,
    exclude_dirs: Iterable[Path] = (),
) -> Iterator[tuple[Path, Path]]:
    """遍历目录中的有效文件，返回 (绝对路径, 相对路径)，跳过隐藏/临时/已有归档。"""
    root = Path(root).resolve()
    excluded_dirs = {Path(p).resolve() for p in exclude_dirs}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dir_path = Path(dirpath)
        kept_dirs = []
        for dirname in sorted(dirnames):
            if dirname.startswith("."):
                continue
            candidate = dir_path / dirname
            if candidate.is_symlink():
                continue
            if candidate.resolve() in excluded_dirs:
                continue
            kept_dirs.append(dirname)
        dirnames[:] = kept_dirs

        for filename in sorted(filenames):
            path = dir_path / filename
            if is_ignored(path):
                continue
            if path.is_symlink():
                continue
            try:
                if path.stat().st_size <= 0:
                    continue
            except OSError:
                continue
            yield path, path.relative_to(root)


def directory_size(root: Path, exclude_dirs: Iterable[Path] = ()) -> int:
    total = 0
    for path, _rel in iter_directory_files(root, exclude_dirs=exclude_dirs):
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def scan_files(
    paths: Sequence[Path],
    base_dir: Path,
    follow_symlinks: bool = False,
) -> list[SourceItem]:
    """把用户明确选择的多个文件转换为待打包项。"""
    base_dir = Path(base_dir).resolve()
    results: list[SourceItem] = []
    for raw in paths:
        path = Path(raw).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"文件不存在: {path}")
        if path.is_symlink() and not follow_symlinks:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size <= 0:
            continue
        try:
            rel_path = path.relative_to(base_dir)
        except ValueError as exc:
            raise ValueError(f"文件不在基准目录内: {path}") from exc
        results.append(SourceItem(path=path, rel_path=rel_path, size=size))
    results.sort(key=lambda item: item.rel_path.as_posix())
    return results


def scan_folder(
    source_dir: Path,
    mode: PackMode,
    excludes: Sequence[str] = (),
    follow_symlinks: bool = False,
    exclude_dirs: Iterable[Path] = (),
) -> list[SourceItem]:
    """按打包模式收集文件夹中的待打包项。"""
    source_dir = Path(source_dir).resolve()
    if not source_dir.is_dir():
        raise NotADirectoryError(f"源目录不存在: {source_dir}")

    if mode is PackMode.RECURSIVE:
        return scan(
            source_dir,
            excludes=excludes,
            follow_symlinks=follow_symlinks,
            exclude_dirs=exclude_dirs,
        )

    if mode is PackMode.WHOLE:
        total = directory_size(source_dir, exclude_dirs=exclude_dirs)
        if total <= 0:
            return []
        return [
            SourceItem(
                path=source_dir,
                rel_path=Path("."),
                size=total,
                is_dir=True,
            )
        ]

    excluded_dirs = {Path(p).resolve() for p in exclude_dirs}
    results: list[SourceItem] = []
    try:
        entries = sorted(source_dir.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise NotADirectoryError(f"源目录无法读取: {source_dir}") from exc

    for path in entries:
        if path.is_dir():
            if mode is not PackMode.PACK_SUBDIRS:
                continue
            if path.is_symlink() or path.name.startswith("."):
                continue
            if path.resolve() in excluded_dirs:
                continue
            size = directory_size(path, exclude_dirs=excluded_dirs)
            if size <= 0:
                continue
            results.append(
                SourceItem(path=path, rel_path=Path(path.name), size=size, is_dir=True)
            )
            continue

        if is_ignored(path):
            continue
        if path.is_symlink() and not follow_symlinks:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size <= 0:
            continue
        results.append(SourceItem(path=path, rel_path=Path(path.name), size=size))

    results.sort(key=lambda item: item.rel_path.as_posix())
    return results
