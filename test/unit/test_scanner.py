from __future__ import annotations

from pathlib import Path

from core import scanner


def test_scan_ignores_noise(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_text("a", encoding="utf-8")
    (source / "b.txt.part").write_text("b", encoding="utf-8")
    (source / "V1.zip").write_bytes(b"zip")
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
