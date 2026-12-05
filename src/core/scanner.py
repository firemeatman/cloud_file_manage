"""源目录扫描。"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from core.idgen import ARCHIVE_RE, OLD_ARCHIVE_RE
from core.models import SourceItem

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
