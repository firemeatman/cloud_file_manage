"""编号生成、解析与标签推断。"""

from __future__ import annotations

import re
import secrets
import string
from collections.abc import Collection, Sequence
from datetime import date
from pathlib import Path
from typing import Protocol

from core.errors import CodeError

ALIAS_RE = re.compile(r"^[A-Za-z0-9\u4e00-\u9fa5_-]{1,12}$")
ARCHIVE_RE = re.compile(
    r"^(?:\[[^\[\]]{1,12}\])+(?:[a-z0-9]{6}|\d+)(?:_\d{8})?\.(?:7z|zip)$"
)
OLD_ARCHIVE_RE = re.compile(r"^V\d+(?:_\d{8})?\.(?:7z|zip)$")
MAX_TAGS = 8

ID_LENGTH = 6
ID_ALPHABET = string.ascii_lowercase + string.digits
ID_RE = re.compile(r"^[a-z0-9]{6}$")
LEGACY_SEQ_RE = re.compile(r"^[0-9]+$")


class _HasSeq(Protocol):
    seq: str


class _ManifestLike(Protocol):
    entries: Sequence[_HasSeq]


def validate_alias(alias: str) -> None:
    if not ALIAS_RE.match(alias):
        raise CodeError(f"非法加密标签: {alias!r}（1~12 位中英文/数字/下划线/连字符）")


def validate_name(name: str) -> None:
    if not name or name != name.strip() or "[" in name or "]" in name or len(name) > 24:
        raise CodeError(f"非法标签名: {name!r}（1~24 位，不能含中括号）")


def validate_tags(tags: Sequence[str]) -> None:
    """校验一组加密标签（编号中使用的部分）。"""
    if len(tags) > MAX_TAGS:
        raise CodeError(f"标签数量不能超过 {MAX_TAGS} 个")
    for tag in tags:
        validate_alias(tag)


def _is_valid_seq(text: str) -> bool:
    """新编号为 6 位小写字母/数字，同时兼容旧版的纯数字序号。"""
    if ID_RE.match(text):
        return True
    return bool(LEGACY_SEQ_RE.match(text)) and int(text) >= 1


def format_code(aliases: Sequence[str], seq: str | int) -> str:
    validate_tags(aliases)
    if not aliases:
        raise CodeError("至少需要一个标签")
    text = str(seq).strip()
    if not _is_valid_seq(text):
        raise CodeError(f"非法编号: {seq!r}（应为 6 位小写字母/数字）")
    return "".join(f"[{alias}]" for alias in aliases) + text


def parse_code(code: str) -> tuple[tuple[str, ...], str]:
    pos = 0
    aliases: list[str] = []
    while pos < len(code) and code[pos] == "[":
        end = code.find("]", pos + 1)
        if end < 0:
            raise CodeError(f"编号缺少右括号: {code!r}")
        alias = code[pos + 1 : end]
        validate_alias(alias)
        aliases.append(alias)
        pos = end + 1
    if not aliases:
        raise CodeError(f"编号必须以标签开头: {code!r}")
    seq_text = code[pos:]
    if not _is_valid_seq(seq_text):
        raise CodeError(f"编号格式非法: {code!r}")
    return tuple(aliases), seq_text


def build_archive_name(
    aliases: Sequence[str], seq: str | int, packed_on: date | None = None
) -> str:
    day = packed_on or date.today()
    return format_code(aliases, seq) + f"_{day.strftime('%Y%m%d')}" + ".7z"


def generate_id(taken: Collection[str] = ()) -> str:
    """生成一个不与 taken 冲突的 6 位随机编号（小写字母 + 数字）。"""
    used = set(taken)
    while True:
        candidate = "".join(secrets.choice(ID_ALPHABET) for _ in range(ID_LENGTH))
        if candidate not in used:
            return candidate


def allocate(manifest: _ManifestLike, count: int) -> list[str]:
    """为 count 个条目分配互不重复的 6 位随机编号。"""
    if count < 0:
        raise CodeError("count 不能为负数")
    used = {entry.seq for entry in manifest.entries}
    ids: list[str] = []
    for _ in range(count):
        new_id = generate_id(used)
        used.add(new_id)
        ids.append(new_id)
    return ids


def infer_tags(
    rel_path: Path | str,
    mapping: dict[str, tuple[str, ...]],
    default: Sequence[str],
) -> tuple[str, ...]:
    """根据目录前缀推断明文标签名。"""
    posix = Path(rel_path).as_posix()
    for prefix in sorted(mapping, key=len, reverse=True):
        normalized = prefix.replace("\\", "/").strip("/")
        if posix == normalized or posix.startswith(normalized + "/"):
            return tuple(mapping[prefix])
    return tuple(default)
