"""单文件打包 / 校验 / 解包（ZIP + AES-256）。"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pyzipper

from core.errors import CryptoError, IntegrityError, OperationCancelled, PackError
from core.models import SourceItem
from core.progress import CancellationToken


@dataclass
class PackOutcome:
    inner_name: str
    archive_size: int
    sha256: str           # 归档文件 sha256
    source_sha256: str    # 源文件 sha256
    elapsed: float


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
) -> PackOutcome:
    if not password:
        raise CryptoError("密码不能为空")
    if not item.path.is_file():
        raise PackError(f"源文件不存在: {item.path}")

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = archive_path.with_name(f"{archive_path.name}.part")
    part_path.unlink(missing_ok=True)

    inner_name = item.path.name
    pwd = password.encode("utf-8")
    started = time.monotonic()
    source_digest = hashlib.sha256()
    written = 0

    try:
        with item.path.open("rb") as src, pyzipper.AESZipFile(
            part_path,
            "w",
            compression=pyzipper.ZIP_DEFLATED,
            compresslevel=compress_level,
        ) as archive:
            archive.setpassword(pwd)
            archive.setencryption(pyzipper.WZ_AES)
            with archive.open(inner_name, "w") as dst:
                while True:
                    if cancel is not None and cancel.cancelled:
                        raise OperationCancelled("用户已取消")
                    chunk = src.read(chunk_size)
                    if not chunk:
                        break
                    source_digest.update(chunk)
                    dst.write(chunk)
                    written += len(chunk)
                    if callable(on_bytes):
                        on_bytes(written)
        os.replace(part_path, archive_path)
    except OperationCancelled:
        part_path.unlink(missing_ok=True)
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        part_path.unlink(missing_ok=True)
        raise PackError(f"打包失败: {exc}") from exc

    return PackOutcome(
        inner_name=inner_name,
        archive_size=archive_path.stat().st_size,
        sha256=sha256_file(archive_path),
        source_sha256=source_digest.hexdigest(),
        elapsed=time.monotonic() - started,
    )


def verify_archive(archive_path: Path, password: str, deep: bool = True) -> str:
    """校验归档可读、密码正确（deep 时逐条 CRC），返回归档 sha256。"""
    if not archive_path.is_file():
        raise PackError(f"归档不存在: {archive_path}")
    if not password:
        raise CryptoError("密码不能为空")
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
    return sha256_file(archive_path)


def unpack_one(
    archive_path: Path,
    password: str,
    dest: Path,
    restore_name: str | None = None,
) -> Path:
    if not password:
        raise CryptoError("密码不能为空")
    if not archive_path.is_file():
        raise PackError(f"归档不存在: {archive_path}")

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
