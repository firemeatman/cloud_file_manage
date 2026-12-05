"""清单（manifest.json）：单文件、头明文、内容可加密。"""

from __future__ import annotations

import base64
import csv
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from core import crypto
from core.errors import CryptoError, ManifestError
from core.models import Entry, TagDef

FORMAT = "cfm-manifest"
SCHEMA_VERSION = 1
INITIAL_SEQ = 100


@dataclass
class MergeResult:
    """合并编号表的结果统计。"""

    added: int = 0
    duplicates: int = 0
    conflicts: list[str] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now().astimezone()


def _same_entry(left: Entry, right: Entry) -> bool:
    """判断两条编号是否指向同一个归档（用于合并时跳过重复项）。"""
    return (
        left.archive_name == right.archive_name
        and left.original_rel_path == right.original_rel_path
        and left.inner_name == right.inner_name
        and left.size == right.size
        and left.sha256 == right.sha256
        and left.status is right.status
        and left.duplicate_of == right.duplicate_of
        and left.is_dir == right.is_dir
    )


class Manifest:
    def __init__(
        self,
        entries: list[Entry] | None = None,
        next_seq: int = INITIAL_SEQ,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        tag_defs: list[TagDef] | None = None,
    ) -> None:
        self.entries: list[Entry] = entries or []
        self.tag_defs: list[TagDef] = tag_defs or []
        self.next_seq = max(1, next_seq)
        self.created_at = created_at or _now()
        self.updated_at = updated_at or self.created_at
        self._encrypted = False
        self._key: bytes | None = None
        self._header: dict[str, Any] = {}

    @property
    def encrypted(self) -> bool:
        return self._encrypted

    # ---------- 构造与读取 ----------

    @classmethod
    def create(cls, password: str | None = None, encrypt: bool = True) -> Manifest:
        manifest = cls()
        if encrypt:
            if not password:
                raise CryptoError("加密清单需要设置主密码")
            header, key = crypto.make_header_and_key(password)
            manifest._encrypted = True
            manifest._key = key
            manifest._header = header
        return manifest

    @classmethod
    def open(cls, path: Path, password: str | None = None) -> Manifest:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ManifestError(f"清单不存在: {path}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ManifestError(f"清单读取失败: {exc}") from exc

        if not isinstance(raw, dict) or raw.get("format") != FORMAT:
            raise ManifestError("不是有效的清单文件")
        version = int(raw.get("version", 0))
        if version > SCHEMA_VERSION:
            raise ManifestError(f"清单版本 {version} 高于当前支持的 {SCHEMA_VERSION}，请升级工具")

        encrypted = bool(raw.get("encrypted", False))
        if encrypted:
            if not password:
                raise CryptoError("清单已加密，需要提供主密码")
            key = crypto.unlock_header(raw, password)
            try:
                blob = base64.b64decode(raw["payload"])
                payload = json.loads(crypto.open_sealed(key, blob).decode("utf-8"))
            except CryptoError:
                raise
            except (KeyError, ValueError, json.JSONDecodeError) as exc:
                raise ManifestError(f"清单内容损坏: {exc}") from exc
        else:
            key = None
            payload = raw.get("payload")
            if not isinstance(payload, dict):
                raise ManifestError("清单 payload 格式非法")

        manifest = cls.from_payload(payload)
        manifest._encrypted = encrypted
        manifest._key = key
        manifest._header = {
            key_name: raw[key_name]
            for key_name in ("kdf", "verifier")
            if key_name in raw
        }
        return manifest

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> Manifest:
        try:
            entries = [Entry.from_dict(item) for item in payload.get("entries", [])]
            tag_defs = [
                TagDef(str(item["name"]), str(item["alias"]))
                for item in payload.get("tags", [])
            ]
            created_at = payload.get("created_at")
            updated_at = payload.get("updated_at")
            manifest = cls(
                entries=entries,
                next_seq=int(payload.get("next_seq", INITIAL_SEQ)),
                created_at=datetime.fromisoformat(created_at) if created_at else None,
                updated_at=datetime.fromisoformat(updated_at) if updated_at else None,
                tag_defs=tag_defs,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ManifestError(f"清单数据非法: {exc}") from exc
        highest = max((entry.seq for entry in entries), default=0)
        manifest.next_seq = max(manifest.next_seq, highest + 1)
        return manifest

    # ---------- 写盘 ----------

    def to_payload(self) -> dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "next_seq": self.next_seq,
            "tags": [{"name": tag.name, "alias": tag.alias} for tag in self.tag_defs],
            "entries": [entry.to_dict() for entry in self.entries],
        }

    def save(self, path: Path) -> None:
        self.updated_at = _now()
        payload = self.to_payload()
        data: dict[str, Any] = {
            "format": FORMAT,
            "version": SCHEMA_VERSION,
            "encrypted": self._encrypted,
        }
        if self._encrypted:
            if self._key is None:
                raise CryptoError("清单密钥缺失")
            blob = crypto.seal(
                self._key,
                json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            )
            data.update(self._header)
            data["payload"] = base64.b64encode(blob).decode("ascii")
        else:
            data["payload"] = payload

        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(f"{path.name}.tmp")
        try:
            temp_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temp_path, path)
        except OSError as exc:
            temp_path.unlink(missing_ok=True)
            raise ManifestError(f"清单写入失败: {exc}") from exc

    # ---------- 查询 ----------

    def add(self, entry: Entry) -> None:
        self.entries.append(entry)
        self.next_seq = max(self.next_seq, entry.seq + 1)

    def merge_tags(self, tags: Sequence[TagDef]) -> None:
        """合并标签库：同名标签更新别名，新标签追加，保留历史标签。"""
        merged = {tag.name: tag for tag in self.tag_defs}
        for tag in tags:
            merged[tag.name] = tag
        self.tag_defs = list(merged.values())

    def merge_from(self, other: Manifest, archive_dir: str = "") -> MergeResult:
        """把另一份编号表的条目合并进当前表。

        编号相同且元数据一致的视为重复项跳过；编号相同但内容不同的记为冲突，
        保留当前表中的版本，不覆盖也不重新编号。``archive_dir`` 用于记录
        来源归档所在目录，便于合并后仍能还原。
        """
        result = MergeResult()
        self.merge_tags(other.tag_defs)
        existing = {entry.code: entry for entry in self.entries}
        for source in other.entries:
            current = existing.get(source.code)
            if current is not None:
                if _same_entry(current, source):
                    result.duplicates += 1
                else:
                    result.conflicts.append(source.code)
                continue
            entry = replace(source, archive_dir=source.archive_dir or archive_dir)
            self.entries.append(entry)
            existing[entry.code] = entry
            result.added += 1
        self.next_seq = max(
            self.next_seq,
            other.next_seq,
            max((entry.seq for entry in other.entries), default=0) + 1,
        )
        return result

    def find_by_code(self, code: str) -> Entry | None:
        normalized = code.strip()
        for entry in self.entries:
            if entry.code == normalized:
                return entry
        return None

    def search(self, keyword: str = "", tags: Sequence[str] = ()) -> list[Entry]:
        text = keyword.strip().lower()
        wanted = set(tags)
        results = []
        for entry in self.entries:
            if wanted and not wanted.issubset(entry.tags):
                continue
            if text:
                haystack = " ".join(
                    (entry.code, entry.original_name, entry.original_rel_path)
                ).lower()
                if text not in haystack:
                    continue
            results.append(entry)
        results.sort(key=lambda item: item.seq, reverse=True)
        return results

    # ---------- 导出 ----------

    def export_csv(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["标签对照表"])
            writer.writerow(["明文标签", "加密标签"])
            for tag in self.tag_defs:
                writer.writerow([tag.name, tag.alias])
            writer.writerow([])
            writer.writerow(
                ["编号", "归档文件名", "原文件名", "原相对路径", "大小(字节)",
                 "SHA256", "明文标签", "加密标签", "打包时间", "状态"]
            )
            for entry in sorted(self.entries, key=lambda item: item.seq):
                writer.writerow(
                    [
                        entry.code,
                        entry.archive_name,
                        entry.original_name,
                        entry.original_rel_path,
                        entry.size,
                        entry.sha256,
                        "|".join(entry.tags),
                        "|".join(entry.tag_aliases),
                        entry.packed_at.strftime("%Y-%m-%d %H:%M:%S") if entry.packed_at else "",
                        entry.status.value,
                    ]
                )
