from __future__ import annotations

from pathlib import Path

from core import scanner
from core.models import PackMode


def test_scan_ignores_noise(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_text("a", encoding="utf-8")
    (source / "b.txt.part").write_text("b", encoding="utf-8")
    (source / "V1.zip").write_bytes(b"zip")
    (source / "V2.7z").write_bytes(b"7z")
    (source / "[Misc]9_20261205.7z").write_bytes(b"7z")
    (source / ".hidden").write_text("h", encoding="utf-8")
    (source / "empty.txt").write_text("", encoding="utf-8")
    (source / ".git").mkdir()
    (source / ".git" / "config").write_text("x", encoding="utf-8")

    items = scanner.scan(source)
    assert [item.rel_path.as_posix() for item in items] == ["a.txt"]


def test_scan_excludes_output_dir(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_text("a", encoding="utf-8")
    output = source / "out"
    output.mkdir()
    (output / "V2.zip").write_bytes(b"zip")
    (output / "manifest.json").write_text("{}", encoding="utf-8")

    items = scanner.scan(source, exclude_dirs=[output])
    assert [item.rel_path.as_posix() for item in items] == ["a.txt"]


def test_scan_sorted(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "b").mkdir(parents=True)
    (source / "a").mkdir()
    (source / "b" / "2.txt").write_text("2", encoding="utf-8")
    (source / "a" / "1.txt").write_text("1", encoding="utf-8")
    (source / "0.txt").write_text("0", encoding="utf-8")

    items = scanner.scan(source)
    assert [item.rel_path.as_posix() for item in items] == ["0.txt", "a/1.txt", "b/2.txt"]


def test_scan_folder_skip_subdirs(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "sub").mkdir(parents=True)
    (source / "a.txt").write_text("a", encoding="utf-8")
    (source / "sub" / "b.txt").write_text("b", encoding="utf-8")

    items = scanner.scan_folder(source, PackMode.SKIP_SUBDIRS)
    assert [item.rel_path.as_posix() for item in items] == ["a.txt"]
    assert not items[0].is_dir


def test_scan_folder_pack_subdirs(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "sub").mkdir(parents=True)
    (source / "empty").mkdir()
    (source / "a.txt").write_text("a", encoding="utf-8")
    (source / "sub" / "b.txt").write_text("b", encoding="utf-8")

    items = scanner.scan_folder(source, PackMode.PACK_SUBDIRS)
    assert [(item.rel_path.as_posix(), item.is_dir) for item in items] == [
        ("a.txt", False),
        ("sub", True),
    ]
    assert items[1].size == 1


def test_scan_folder_whole(tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / "sub").mkdir(parents=True)
    (source / "a.txt").write_text("a", encoding="utf-8")
    (source / "sub" / "b.txt").write_text("bb", encoding="utf-8")

    items = scanner.scan_folder(source, PackMode.WHOLE)
    assert len(items) == 1
    assert items[0].is_dir
    assert items[0].path == source.resolve()
    assert items[0].size == 3


def test_scan_files_multiple(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    first = source / "a.txt"
    second = source / "b.txt"
    first.write_text("a", encoding="utf-8")
    second.write_text("b", encoding="utf-8")

    items = scanner.scan_files([second, first], source)
    assert [item.rel_path.as_posix() for item in items] == ["a.txt", "b.txt"]
