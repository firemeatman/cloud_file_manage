from __future__ import annotations

import re
from pathlib import Path

from cli.commands import main
from core.config import AppConfig, save_config
from core.manifest import Manifest
from core.models import TagDef


def _run(monkeypatch, password: str, argv: list[str]) -> int:
    monkeypatch.setenv("CFM_PWD", password)
    return main(argv)


def _prepare_config(tmp_path: Path, monkeypatch) -> None:
    save_config(
        AppConfig(
            tag_library=(
                TagDef("Misc", "Misc"),
                TagDef("Log", "Log"),
                TagDef("Game", "Gam"),
            )
        ),
        tmp_path / "config.toml",
    )
    monkeypatch.chdir(tmp_path)


def test_cli_password_argument(
    monkeypatch, tmp_path: Path, source_tree: Path, password: str
) -> None:
    monkeypatch.delenv("CFM_PWD", raising=False)
    _prepare_config(tmp_path, monkeypatch)
    output = tmp_path / "out"
    assert (
        main(
            [
                "pack",
                str(source_tree),
                "-o",
                str(output),
                "--tags",
                "Log",
                "--password",
                password,
            ]
        )
        == 0
    )
    assert main(["list", str(output), "--password", password]) == 0


def test_cli_flow(monkeypatch, tmp_path: Path, source_tree: Path, password: str) -> None:
    _prepare_config(tmp_path, monkeypatch)
    output = tmp_path / "out"

    assert _run(monkeypatch, password, ["init", str(output)]) == 0
    assert (output / "manifest.json").is_file()

    assert _run(
        monkeypatch,
        password,
        ["pack", str(source_tree), "-o", str(output), "--tags", "Log,Game", "--workers", "2"],
    ) == 0

    assert _run(monkeypatch, password, ["list", str(output)]) == 0
    assert _run(monkeypatch, password, ["search", str(output), "集锦"]) == 0

    csv_path = tmp_path / "table.csv"
    assert _run(monkeypatch, password, ["export", str(output), "-o", str(csv_path)]) == 0
    assert csv_path.is_file()

    assert _run(monkeypatch, password, ["verify", str(output), "--deep"]) == 0

    manifest = Manifest.open(output / "manifest.json", password)
    code = next(e.code for e in manifest.entries if e.original_name == "MVP集锦.mp4")
    dest = tmp_path / "restore"
    assert _run(monkeypatch, password, ["restore", str(output), code, "-d", str(dest)]) == 0
    assert len(list(dest.iterdir())) == 1


def test_cli_init_plaintext(monkeypatch, tmp_path: Path) -> None:
    _prepare_config(tmp_path, monkeypatch)
    monkeypatch.delenv("CFM_PWD", raising=False)
    output = tmp_path / "plain"
    assert main(["init", str(output), "--no-encrypt"]) == 0
    data = (output / "manifest.json").read_text(encoding="utf-8")
    assert '"encrypted": false' in data


def test_cli_pack_multiple_files(
    monkeypatch, tmp_path: Path, password: str
) -> None:
    _prepare_config(tmp_path, monkeypatch)
    files_dir = tmp_path / "files"
    files_dir.mkdir()
    first = files_dir / "a.txt"
    second = files_dir / "b.txt"
    first.write_text("aaa", encoding="utf-8")
    second.write_text("bbb", encoding="utf-8")
    output = tmp_path / "out"

    assert _run(
        monkeypatch,
        password,
        ["pack", str(first), str(second), "-o", str(output), "--tags", "Log"],
    ) == 0

    manifest = Manifest.open(output / "manifest.json", password)
    assert {entry.original_name for entry in manifest.entries} == {"a.txt", "b.txt"}
    assert all(re.fullmatch(r"[a-z0-9]{6}", entry.seq) for entry in manifest.entries)
