"""单文件 / 目录打包、校验、解包（7z 头加密，兼容旧 ZIP 归档）。"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Protocol

import py7zr
import pyzipper

from core import scanner
from core.errors import CryptoError, IntegrityError, OperationCancelled, PackError
from core.models import SourceItem
from core.progress import CancellationToken


@dataclass
class PackOutcome:
    inner_name: str
    archive_size: int
    sha256: str           # 归档文件 sha256
    source_sha256: str    # 源文件/目录内容 sha256
    elapsed: float


class _Digest(Protocol):
    def update(self, data: bytes) -> None: ...


class _DigestReader(io.BufferedIOBase):
    """供 py7zr 读取的包装流：统计源内容摘要、上报进度，并响应取消。"""

    def __init__(
        self,
        handle: BinaryIO,
        digest: _Digest,
        cancel: CancellationToken | None,
        on_bytes: Callable[[int], None] | None = None,
    ) -> None:
        super().__init__()
        self._handle = handle
        self._digest = digest
        self._cancel = cancel
        self._on_bytes = on_bytes

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if self._cancel is not None and self._cancel.cancelled:
            raise OperationCancelled("用户已取消")
        data = self._handle.read(size)
        if data:
            self._digest.update(data)
            if self._on_bytes is not None:
                self._on_bytes(len(data))
        return data

    def readinto(self, buffer: Any) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        return self._handle.seek(offset, whence)

    def tell(self) -> int:
        return self._handle.tell()

    def close(self) -> None:
        try:
            self._handle.close()
        finally:
            super().close()


def sha256_file(path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pack_one(
    item: SourceItem,
    archive_path: Path,
    password: str,
    compress_level: int = 6,
    chunk_size: int = 4 * 1024 * 1024,
    cancel: CancellationToken | None = None,
    on_bytes: Callable[[int], None] | None = None,
    exclude_dirs: Iterable[Path] = (),
) -> PackOutcome:
    """把单个文件或整个目录打包成 7z（文件名与内容均加密）。"""
    if not password:
        raise CryptoError("密码不能为空")
    if not item.path.exists():
        raise PackError(f"源文件不存在: {item.path}")
    if not _is_7z(archive_path):
        raise PackError(f"当前版本仅生成 .7z 归档: {archive_path.name}")

    if item.path.is_dir():
        entries = [
            (path, rel.as_posix())
            for path, rel in scanner.iter_directory_files(
                item.path, exclude_dirs=exclude_dirs
            )
        ]
        digest_names = True
    else:
        if not item.path.is_file():
            raise PackError(f"源文件不存在: {item.path}")
        entries = [(item.path, item.path.name)]
        digest_names = False
    if not entries:
        raise PackError(f"目录中没有可打包的文件: {item.path}")

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = archive_path.with_name(f"{archive_path.name}.part")
    part_path.unlink(missing_ok=True)

    preset = min(9, int(compress_level))
    if preset < 0:
        filters = [{"id": py7zr.FILTER_COPY}]
    else:
        filters = [{"id": py7zr.FILTER_LZMA2, "preset": preset}]
    source_digest = hashlib.sha256()
    started = time.monotonic()
    read_bytes = 0

    def _report(size: int) -> None:
        nonlocal read_bytes
        read_bytes += size
        if on_bytes is not None:
            on_bytes(read_bytes)

    try:
        with py7zr.SevenZipFile(
            part_path,
            "w",
            password=password,
            header_encryption=True,
            filters=filters,
        ) as archive:
            for source, arcname in entries:
                if cancel is not None and cancel.cancelled:
                    raise OperationCancelled("用户已取消")
                if digest_names:
                    source_digest.update(arcname.encode("utf-8") + b"\0")
                with source.open("rb") as handle:
                    archive.writef(
                        _DigestReader(handle, source_digest, cancel, _report), arcname
                    )
        os.replace(part_path, archive_path)
    except OperationCancelled:
        part_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        part_path.unlink(missing_ok=True)
        raise PackError(f"打包失败: {exc}") from exc

    return PackOutcome(
        inner_name=item.path.name,
        archive_size=archive_path.stat().st_size,
        sha256=sha256_file(archive_path),
        source_sha256=source_digest.hexdigest(),
        elapsed=time.monotonic() - started,
    )


def _is_7z(path: Path) -> bool:
    return path.suffix.lower() == ".7z"


def verify_archive(
    archive_path: Path, password: str, deep: bool = True, digest: bool = True
) -> str:
    """校验归档可读、密码正确（deep 时逐条 CRC），digest 时返回归档 sha256。"""
    if not archive_path.is_file():
        raise PackError(f"归档不存在: {archive_path}")
    if not password:
        raise CryptoError("密码不能为空")
    if _is_7z(archive_path):
        return _verify_7z(archive_path, password, deep, digest)
    return _verify_zip(archive_path, password, deep, digest)


def _verify_7z(archive_path: Path, password: str, deep: bool, digest: bool) -> str:
    try:
        with py7zr.SevenZipFile(archive_path, "r", password=password) as archive:
            names = archive.getnames()
            if not names:
                raise PackError(f"归档为空: {archive_path.name}")
            if deep:
                bad = archive.testzip()
                if bad:
                    raise IntegrityError(f"归档 CRC 校验失败: {bad}")
    except (IntegrityError, PackError):
        raise
    except Exception as exc:
        raise CryptoError(f"归档校验失败（密码错误或文件损坏）: {exc}") from exc
    return sha256_file(archive_path) if digest else ""


def _verify_zip(archive_path: Path, password: str, deep: bool, digest: bool) -> str:
    try:
        with pyzipper.AESZipFile(archive_path, "r") as archive:
            archive.setpassword(password.encode("utf-8"))
            names = archive.namelist()
            if not names:
                raise PackError(f"归档为空: {archive_path.name}")
            if deep:
                bad = archive.testzip()
                if bad:
                    raise IntegrityError(f"归档 CRC 校验失败: {bad}")
            else:
                with archive.open(names[0], "r") as handle:
                    handle.read(1)
    except IntegrityError:
        raise
    except (RuntimeError, ValueError, OSError) as exc:
        raise CryptoError(f"归档校验失败（密码错误或文件损坏）: {exc}") from exc
    return sha256_file(archive_path) if digest else ""


def unpack_one(
    archive_path: Path,
    password: str,
    dest: Path,
    restore_name: str | None = None,
    as_dir: bool = False,
) -> Path:
    if not password:
        raise CryptoError("密码不能为空")
    if not archive_path.is_file():
        raise PackError(f"归档不存在: {archive_path}")
    if _is_7z(archive_path):
        return _unpack_7z(archive_path, password, dest, restore_name, as_dir)
    return _unpack_zip(archive_path, password, dest, restore_name, as_dir)


def _unpack_7z(
    archive_path: Path,
    password: str,
    dest: Path,
    restore_name: str | None,
    as_dir: bool,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_dir = dest.with_name(f"{dest.name}.part")
    _remove_path(part_dir)
    part_dir.mkdir(parents=True, exist_ok=True)

    try:
        with py7zr.SevenZipFile(archive_path, "r", password=password) as archive:
            names = [name for name in archive.getnames() if not name.endswith("/")]
            if not names:
                raise PackError(f"归档为空: {archive_path.name}")
            for member in names:
                _validated_parts(member)
            archive.extractall(path=part_dir)

        if as_dir:
            os.replace(part_dir, dest)
        else:
            files = [path for path in part_dir.rglob("*") if path.is_file()]
            if len(files) != 1:
                raise PackError(f"文件归档中应只有一个文件: {archive_path.name}")
            if restore_name:
                dest = dest.with_name(restore_name)
                dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(files[0], dest)
            _remove_path(part_dir)
    except (PackError, CryptoError):
        _remove_path(part_dir)
        raise
    except OSError as exc:
        _remove_path(part_dir)
        raise PackError(f"解包失败: {exc}") from exc
    except Exception as exc:
        _remove_path(part_dir)
        raise CryptoError(f"解包失败（密码错误或文件损坏）: {exc}") from exc
    return dest


def _unpack_zip(
    archive_path: Path,
    password: str,
    dest: Path,
    restore_name: str | None,
    as_dir: bool,
) -> Path:
    if as_dir:
        return _unpack_zip_directory(archive_path, password, dest)

    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_name(f"{dest.name}.part")
    part_path.unlink(missing_ok=True)

    try:
        with pyzipper.AESZipFile(archive_path, "r") as archive:
            archive.setpassword(password.encode("utf-8"))
            names = archive.namelist()
            if not names:
                raise PackError(f"归档为空: {archive_path.name}")
            member = names[0]
            if member.startswith("/") or ".." in Path(member).parts:
                raise PackError(f"归档条目路径非法: {member!r}")
            with archive.open(member, "r") as src, part_path.open("wb") as dst:
                while True:
                    chunk = src.read(4 * 1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
        if restore_name:
            dest = dest.with_name(restore_name)
        os.replace(part_path, dest)
    except (RuntimeError, ValueError, OSError) as exc:
        part_path.unlink(missing_ok=True)
        if isinstance(exc, OSError):
            raise PackError(f"解包失败: {exc}") from exc
        raise CryptoError(f"解包失败（密码错误或文件损坏）: {exc}") from exc
    return dest


def _unpack_zip_directory(archive_path: Path, password: str, dest: Path) -> Path:
    """把旧版 ZIP 目录归档解包到目标目录，保留归档内的相对路径。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_name(f"{dest.name}.part")
    _remove_path(part_path)
    part_path.mkdir(parents=True, exist_ok=True)

    try:
        with pyzipper.AESZipFile(archive_path, "r") as archive:
            archive.setpassword(password.encode("utf-8"))
            names = [name for name in archive.namelist() if not name.endswith("/")]
            if not names:
                raise PackError(f"归档为空: {archive_path.name}")
            for member in names:
                rel_parts = _validated_parts(member)
                target = part_path.joinpath(*rel_parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member, "r") as src, target.open("wb") as dst:
                    while True:
                        chunk = src.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        dst.write(chunk)
        os.replace(part_path, dest)
    except (PackError, CryptoError):
        _remove_path(part_path)
        raise
    except OSError as exc:
        _remove_path(part_path)
        raise PackError(f"解包失败: {exc}") from exc
    except Exception as exc:
        _remove_path(part_path)
        raise CryptoError(f"解包失败（密码错误或文件损坏）: {exc}") from exc
    return dest


def _validated_parts(member: str) -> tuple[str, ...]:
    rel = PurePosixPath(member.replace("\\", "/"))
    if (
        rel.is_absolute()
        or ".." in rel.parts
        or not rel.parts
        or any(":" in part for part in rel.parts)
    ):
        raise PackError(f"归档条目路径非法: {member!r}")
    return rel.parts


def _remove_path(path: Path) -> None:
    if not path.exists():
        return
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)
