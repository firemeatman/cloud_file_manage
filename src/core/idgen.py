"""编号生成、解析与标签推断。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from core.errors import CodeError

ALIAS_RE = re.compile(r"^[A-Za-z0-9\u4e00-\u9fa5_-]{1,12}$")
ARCHIVE_RE = re.compile(r"^(?:\[[^\[\]]{1,12}\])+\d+(?:_\d{8})?\.(?:7z|zip)$")
OLD_ARCHIVE_RE = re.compile(r"^V\d+(?:_\d{8})?\.(?:7z|zip)$")
MAX_TAGS = 8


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


def format_code(aliases: Sequence[str], seq: int) -> str:
    validate_tags(aliases)
    if not aliases:
        raise CodeError("至少需要一个标签")
    if seq < 1:
        raise CodeError("序号必须从 1 开始")
    return "".join(f"[{alias}]" for alias in aliases) + str(seq)


def parse_code(code: str) -> tuple[tuple[str, ...], int]:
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
    if not seq_text.isdigit():
        raise CodeError(f"编号格式非法: {code!r}")
    seq = int(seq_text)
    if seq < 1:
        raise CodeError(f"编号序号非法: {code!r}")
    return tuple(aliases), seq


def build_archive_name(
    aliases: Sequence[str], seq: int, packed_on: date | None = None
) -> str:
    day = packed_on or date.today()
    return format_code(aliases, seq) + f"_{day.strftime('%Y%m%d')}" + ".7z"


def allocate(manifest: object, count: int) -> list[int]:
    """从 manifest.next_seq 起分配 count 个连续序号，并推进游标。"""
    if count < 0:
        raise CodeError("count 不能为负数")
    start = int(manifest.next_seq)
    manifest.next_seq = start + count
    return list(range(start, start + count))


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
