from __future__ import annotations

from pathlib import Path

import pytest
import pyzipper

from core import packer
from core.errors import CryptoError, OperationCancelled
from core.models import SourceItem
from core.progress import CancellationToken


def _item(path: Path) -> SourceItem:
    return SourceItem(path=path, rel_path=Path(path.name), size=path.stat().st_size)


def test_pack_and_verify(tmp_path: Path, password: str) -> None:
    src = tmp_path / "a.txt"
    src.write_text("hello world", encoding="utf-8")
    archive = tmp_path / "V1.zip"

    outcome = packer.pack_one(_item(src), archive, password)
    assert archive.is_file()
    assert outcome.inner_name == "a.txt"
    assert outcome.archive_size == archive.stat().st_size
    assert outcome.sha256 == packer.sha256_file(archive)

    assert packer.verify_archive(archive, password, deep=True) == outcome.sha256

    with pyzipper.AESZipFile(archive) as zf:
        zf.setpassword(password.encode())
        assert zf.read("a.txt") == b"hello world"


def test_original_inner_name_kept(tmp_path: Path, password: str) -> None:
    src = tmp_path / "报告.pdf"
    src.write_bytes(b"%PDF-1.4")
    archive = tmp_path / "V1.zip"
    packer.pack_one(_item(src), archive, password)
    with pyzipper.AESZipFile(archive) as zf:
        zf.setpassword(password.encode())
        assert zf.namelist() == ["报告.pdf"]


def test_wrong_password(tmp_path: Path, password: str) -> None:
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")
    archive = tmp_path / "V1.zip"
    packer.pack_one(_item(src), archive, password)
    with pytest.raises(CryptoError):
        packer.verify_archive(archive, "wrong", deep=False)
    with pytest.raises(CryptoError):
        packer.unpack_one(archive, "wrong", tmp_path / "out.txt")


def test_unpack_with_restore_name(tmp_path: Path, password: str) -> None:
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")
    archive = tmp_path / "V1.zip"
    packer.pack_one(_item(src), archive, password)
    dest = packer.unpack_one(archive, password, tmp_path / "data.txt", restore_name="原名.txt")
    assert dest.name == "原名.txt"
    assert dest.read_text(encoding="utf-8") == "hello"


def test_cancel_removes_part(tmp_path: Path, password: str) -> None:
    src = tmp_path / "big.bin"
    src.write_bytes(b"x" * (8 * 1024 * 1024))
    archive = tmp_path / "V1.zip"
    token = CancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        packer.pack_one(_item(src), archive, password, cancel=token)
    assert not archive.exists()
    assert not archive.with_name("V1.zip.part").exists()
