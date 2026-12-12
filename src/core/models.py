"""数据模型：源文件、标签、清单条目、打包请求与结果。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class ItemStatus(StrEnum):
    PENDING = "pending"
    PACKING = "packing"
    PACKED = "packed"
    VERIFIED = "verified"
    FAILED = "failed"
    SKIPPED = "skipped"


class PackMode(StrEnum):
    """打包时对文件夹的处理方式。"""

    RECURSIVE = "recursive"
    SKIP_SUBDIRS = "skip_subdirs"
    PACK_SUBDIRS = "pack_subdirs"
    WHOLE = "whole"


@dataclass(frozen=True)
class TagDef:
    """标签定义：明文名称与用于编号/文件名的加密标签。"""

    name: str
    alias: str


@dataclass(frozen=True)
class SourceItem:
    """扫描得到的一个待打包文件或目录。"""

    path: Path
    rel_path: Path
    size: int
    is_dir: bool = False

    @property
    def rel_posix(self) -> str:
        return self.rel_path.as_posix()


@dataclass
class Entry:
    """清单中的一条“编号 ↔ 原文件”记录。"""

    seq: str  # 6 位随机编号；旧版清单为纯数字字符串
    tags: tuple[str, ...]
    archive_name: str
    original_name: str
    original_rel_path: str
    inner_name: str
    size: int
    aliases: tuple[str, ...] = ()
    archive_dir: str = ""
    archive_size: int = 0
    sha256: str = ""
    status: ItemStatus = ItemStatus.PENDING
    duplicate_of: str | None = None
    error: str = ""
    packed_at: datetime | None = None
    is_dir: bool = False

    @property
    def tag_aliases(self) -> tuple[str, ...]:
        return self.aliases or self.tags

    @property
    def code(self) -> str:
        return "".join(f"[{alias}]" for alias in self.tag_aliases) + str(self.seq)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "tags": list(self.tags),
            "aliases": list(self.tag_aliases),
            "code": self.code,
            "archive": self.archive_name,
            "archive_dir": self.archive_dir,
            "original_name": self.original_name,
            "original_rel_path": self.original_rel_path,
            "inner_name": self.inner_name,
            "size": self.size,
            "archive_size": self.archive_size,
            "sha256": self.sha256,
            "status": self.status.value,
            "duplicate_of": self.duplicate_of,
            "error": self.error,
            "packed_at": self.packed_at.isoformat() if self.packed_at else None,
            "is_dir": self.is_dir,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Entry:
        packed_at = data.get("packed_at")
        duplicate_of = data.get("duplicate_of")
        return cls(
            seq=str(data["seq"]),
            tags=tuple(data.get("tags") or ()),
            aliases=tuple(data.get("aliases") or ()),
            archive_name=str(data.get("archive") or f"V{data['seq']}.7z"),
            archive_dir=str(data.get("archive_dir") or ""),
            original_name=str(data.get("original_name") or ""),
            original_rel_path=str(data.get("original_rel_path") or ""),
            inner_name=str(data.get("inner_name") or ""),
            size=int(data.get("size") or 0),
            archive_size=int(data.get("archive_size") or 0),
            sha256=str(data.get("sha256") or ""),
            status=ItemStatus(data.get("status") or ItemStatus.PENDING.value),
            duplicate_of=str(duplicate_of) if duplicate_of is not None else None,
            error=str(data.get("error") or ""),
            packed_at=datetime.fromisoformat(packed_at) if packed_at else None,
            is_dir=bool(data.get("is_dir", False)),
        )


@dataclass
class PackRequest:
    source_dir: Path
    output_dir: Path
    mode: PackMode = PackMode.RECURSIVE
    source_files: tuple[Path, ...] = ()
    tags: tuple[str, ...] = ()
    password: str = ""
    keep_source: bool = True
    workers: int = 4
    compress_level: int = -1
    encrypt_manifest: bool = True
    batch_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_dir": str(self.source_dir),
            "output_dir": str(self.output_dir),
            "mode": self.mode.value,
            "source_files": [str(path) for path in self.source_files],
            "tags": list(self.tags),
            "keep_source": self.keep_source,
            "workers": self.workers,
            "compress_level": self.compress_level,
            "encrypt_manifest": self.encrypt_manifest,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], password: str = "", batch_id: str = "") -> PackRequest:
        return cls(
            source_dir=Path(data["source_dir"]),
            output_dir=Path(data["output_dir"]),
            mode=PackMode(data.get("mode", PackMode.RECURSIVE.value)),
            source_files=tuple(Path(path) for path in data.get("source_files") or ()),
            tags=tuple(data.get("tags") or ()),
            password=password,
            keep_source=bool(data.get("keep_source", True)),
            workers=int(data.get("workers") or 4),
            compress_level=int(data.get("compress_level", -1)),
            encrypt_manifest=bool(data.get("encrypt_manifest", True)),
            batch_id=batch_id,
        )


@dataclass
class PackResult:
    batch_id: str
    entries: list[Entry] = field(default_factory=list)
    failed: list[Entry] = field(default_factory=list)
    skipped: list[Entry] = field(default_factory=list)
    elapsed_seconds: float = 0.0

    @property
    def succeeded(self) -> int:
        return sum(1 for entry in self.entries if entry.status is ItemStatus.VERIFIED)


@dataclass
class VerifyReport:
    total: int = 0
    ok: int = 0
    missing: list[str] = field(default_factory=list)
    corrupted: list[str] = field(default_factory=list)

    @property
    def healthy(self) -> bool:
        return not self.missing and not self.corrupted
