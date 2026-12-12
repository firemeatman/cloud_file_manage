from __future__ import annotations

from pathlib import Path

import py7zr
import pytest
import pyzipper
from py7zr.exceptions import PasswordRequired

from core import packer
from core.errors import CryptoError, OperationCancelled
from core.models import SourceItem
from core.progress import CancellationToken


def _item(path: Path) -> SourceItem:
    return SourceItem(path=path, rel_path=Path(path.name), size=path.stat().st_size)


def test_pack_and_verify(tmp_path: Path, password: str) -> None:
    src = tmp_path / "a.txt"
    src.write_text("hello world", encoding="utf-8")
    archive = tmp_path / "V1.7z"

    outcome = packer.pack_one(_item(src), archive, password)
    assert archive.is_file()
    assert outcome.inner_name == "a.txt"
    assert outcome.archive_size == archive.stat().st_size
    assert outcome.sha256 == packer.sha256_file(archive)

    assert packer.verify_archive(archive, password, deep=True) == outcome.sha256

    outdir = tmp_path / "out"
    with py7zr.SevenZipFile(archive, "r", password=password) as zf:
        assert zf.getnames() == ["a.txt"]
        zf.extractall(path=outdir)
    assert (outdir / "a.txt").read_text(encoding="utf-8") == "hello world"


def test_store_mode_roundtrip(tmp_path: Path, password: str) -> None:
    src = tmp_path / "media.bin"
    data = bytes(range(256)) * 4096
    src.write_bytes(data)
    archive = tmp_path / "V1.7z"

    outcome = packer.pack_one(_item(src), archive, password, compress_level=-1)
    assert archive.stat().st_size >= len(data)
    assert packer.verify_archive(archive, password, deep=True) == outcome.sha256
    assert packer.verify_archive(archive, password, deep=False, digest=False) == ""

    outdir = tmp_path / "out"
    with py7zr.SevenZipFile(archive, "r", password=password) as zf:
        zf.extractall(path=outdir)
    assert (outdir / "media.bin").read_bytes() == data


def test_pack_reports_read_progress(tmp_path: Path, password: str) -> None:
    src = tmp_path / "big.bin"
    data = b"x" * (2 * 1024 * 1024 + 7)
    src.write_bytes(data)
    seen: list[int] = []

    packer.pack_one(
        _item(src),
        tmp_path / "V1.7z",
        password,
        compress_level=-1,
        on_bytes=seen.append,
    )

    assert seen
    assert seen == sorted(seen)
    assert seen[-1] == len(data)


def test_pack_directory_progress_totals(tmp_path: Path, password: str) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "a.txt").write_bytes(b"a" * 1000)
    (folder / "b.txt").write_bytes(b"b" * 2000)
    total = 3000
    item = SourceItem(
        path=folder, rel_path=Path(folder.name), size=total, is_dir=True
    )
    seen: list[int] = []

    packer.pack_one(
        item,
        tmp_path / "V1.7z",
        password,
        compress_level=-1,
        on_bytes=seen.append,
    )

    assert seen[-1] == total
    assert seen == sorted(seen)


def test_header_encryption(tmp_path: Path, password: str) -> None:
    src = tmp_path / "secret.txt"
    src.write_text("secret", encoding="utf-8")
    archive = tmp_path / "V1.7z"
    packer.pack_one(_item(src), archive, password)

    with pytest.raises(PasswordRequired):
        with py7zr.SevenZipFile(archive, "r") as zf:
            zf.getnames()


def test_original_inner_name_kept(tmp_path: Path, password: str) -> None:
    src = tmp_path / "报告.pdf"
    src.write_bytes(b"%PDF-1.4")
    archive = tmp_path / "V1.7z"
    packer.pack_one(_item(src), archive, password)
    outdir = tmp_path / "out"
    with py7zr.SevenZipFile(archive, "r", password=password) as zf:
        assert zf.getnames() == ["报告.pdf"]
        zf.extractall(path=outdir)
    assert (outdir / "报告.pdf").read_bytes() == b"%PDF-1.4"


def test_wrong_password(tmp_path: Path, password: str) -> None:
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")
    archive = tmp_path / "V1.7z"
    packer.pack_one(_item(src), archive, password)
    with pytest.raises(CryptoError):
        packer.verify_archive(archive, "wrong", deep=False)
    with pytest.raises(CryptoError):
        packer.unpack_one(archive, "wrong", tmp_path / "out.txt")


def test_unpack_with_restore_name(tmp_path: Path, password: str) -> None:
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")
    archive = tmp_path / "V1.7z"
    packer.pack_one(_item(src), archive, password)
    dest = packer.unpack_one(archive, password, tmp_path / "data.txt", restore_name="原名.txt")
    assert dest.name == "原名.txt"
    assert dest.read_text(encoding="utf-8") == "hello"


def test_cancel_removes_part(tmp_path: Path, password: str) -> None:
    src = tmp_path / "big.bin"
    src.write_bytes(b"x" * (8 * 1024 * 1024))
    archive = tmp_path / "V1.7z"
    token = CancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        packer.pack_one(_item(src), archive, password, cancel=token)
    assert not archive.exists()
    assert not archive.with_name("V1.7z.part").exists()


def test_legacy_zip_restore(tmp_path: Path, password: str) -> None:
    src = tmp_path / "legacy.txt"
    src.write_text("legacy", encoding="utf-8")
    archive = tmp_path / "V1.zip"
    with pyzipper.AESZipFile(archive, "w") as zf:
        zf.setpassword(password.encode("utf-8"))
        zf.setencryption(pyzipper.WZ_AES)
        zf.write(src, src.name)

    assert packer.verify_archive(archive, password, deep=True)
    dest = packer.unpack_one(archive, password, tmp_path / "restored.txt")
    assert dest.read_text(encoding="utf-8") == "legacy"
