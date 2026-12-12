"""配置加载：TOML → AppConfig。"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from core import idgen
from core.errors import CodeError, ConfigError
from core.models import TagDef


def default_tag_library() -> tuple[TagDef, ...]:
    return (TagDef("Misc", "Misc"),)


@dataclass(frozen=True)
class PackConfig:
    workers: int = 4
    chunk_size: int = 4 * 1024 * 1024
    compress_level: int = -1
    encrypt_manifest: bool = True
    keep_source: bool = True


@dataclass(frozen=True)
class AppConfig:
    default_tags: tuple[str, ...] = ("Misc",)
    tag_library: tuple[TagDef, ...] = field(default_factory=default_tag_library)
    known_tags: tuple[str, ...] = ()
    dir_tag_map: dict[str, tuple[str, ...]] = field(default_factory=dict)
    pack: PackConfig = field(default_factory=PackConfig)


def default_config_path() -> Path:
    return Path.cwd() / "config.toml"


def _validate_library(library: Sequence[TagDef]) -> None:
    names: set[str] = set()
    aliases: set[str] = set()
    for tag in library:
        try:
            idgen.validate_name(tag.name)
            idgen.validate_alias(tag.alias)
        except CodeError as exc:
            raise ConfigError(str(exc)) from exc
        if tag.name in names:
            raise ConfigError(f"标签名重复: {tag.name!r}")
        if tag.alias in aliases:
            raise ConfigError(f"加密标签重复: {tag.alias!r}")
        names.add(tag.name)
        aliases.add(tag.alias)


def load_config(path: Path | None = None) -> AppConfig:
    """加载配置。未显式指定 path 时，仅当当前目录存在 config.toml 才读取。"""
    candidate = path or default_config_path()
    if path is None and not candidate.is_file():
        return AppConfig()
    if not candidate.is_file():
        raise ConfigError(f"配置文件不存在: {candidate}")
    try:
        raw = tomllib.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"读取配置失败: {exc}") from exc

    general = raw.get("general", {})
    tags = raw.get("tags", {})
    tag_map_raw = tags.get("dir_map", {})
    library_raw = tags.get("library", [])
    if (
        not isinstance(general, dict)
        or not isinstance(tags, dict)
        or not isinstance(tag_map_raw, dict)
        or not isinstance(library_raw, list)
    ):
        raise ConfigError("配置结构非法")

    try:
        pack = PackConfig(
            workers=int(general.get("workers", 4)),
            chunk_size=int(general.get("chunk_size", 4 * 1024 * 1024)),
            compress_level=int(general.get("compress_level", -1)),
            encrypt_manifest=bool(general.get("encrypt_manifest", True)),
            keep_source=bool(general.get("keep_source", True)),
        )
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"配置项非法: {exc}") from exc

    if pack.workers < 1 or pack.workers > 16:
        raise ConfigError("workers 必须在 1~16 之间")
    if not -1 <= pack.compress_level <= 9:
        raise ConfigError("compress_level 必须在 -1~9 之间（-1 表示仅加密不压缩）")

    if library_raw:
        library: list[TagDef] = []
        for item in library_raw:
            if not isinstance(item, dict) or "name" not in item or "alias" not in item:
                raise ConfigError("tags.library 条目非法")
            library.append(TagDef(str(item["name"]), str(item["alias"])))
        tag_library = tuple(library)
    else:
        tag_library = default_tag_library()
    _validate_library(tag_library)

    dir_tag_map = {
        str(prefix).replace("\\", "/"): tuple(str(tag) for tag in values)
        for prefix, values in tag_map_raw.items()
    }
    return AppConfig(
        default_tags=tuple(str(tag) for tag in tags.get("default", ["Misc"])),
        tag_library=tag_library,
        known_tags=tuple(str(tag) for tag in tags.get("known", [])),
        dir_tag_map=dir_tag_map,
        pack=pack,
    )


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    """把配置写回 TOML（用于 GUI 设置页与标签管理）。"""
    target = path or default_config_path()

    def array(values: Sequence[str]) -> str:
        return "[" + ", ".join(json.dumps(v, ensure_ascii=False) for v in values) + "]"

    lines = [
        "[general]",
        f"workers = {config.pack.workers}",
        f"chunk_size = {config.pack.chunk_size}",
        f"compress_level = {config.pack.compress_level}",
        f"keep_source = {str(config.pack.keep_source).lower()}",
        f"encrypt_manifest = {str(config.pack.encrypt_manifest).lower()}",
        "",
        "[tags]",
        f"default = {array(config.default_tags)}",
        f"known = {array(config.known_tags)}",
        "",
    ]
    for tag in config.tag_library:
        lines.extend(
            [
                "[[tags.library]]",
                f"name = {json.dumps(tag.name, ensure_ascii=False)}",
                f"alias = {json.dumps(tag.alias, ensure_ascii=False)}",
                "",
            ]
        )
    lines.append("[tags.dir_map]")
    for prefix, tags in config.dir_tag_map.items():
        lines.append(f"{json.dumps(prefix, ensure_ascii=False)} = {array(tags)}")

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"配置写入失败: {exc}") from exc
    return target


def resolve_tags(
    names: Sequence[str], library: Sequence[TagDef]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """把明文标签（也兼容直接写加密标签）解析为 (明文名, 加密标签)。

    未录入的标签会抛出 ConfigError。
    """
    by_name = {tag.name: tag.alias for tag in library}
    by_alias = {tag.alias: tag.name for tag in library}
    resolved_names: list[str] = []
    aliases: list[str] = []
    for raw in names:
        text = raw.strip()
        if not text:
            continue
        if text in by_name:
            name, alias = text, by_name[text]
        elif text in by_alias:
            name, alias = by_alias[text], text
        else:
            raise ConfigError(f"标签未录入: {text!r}，请先在标签库中添加")
        if name not in resolved_names:
            resolved_names.append(name)
            aliases.append(alias)
    if not aliases:
        raise ConfigError("至少需要一个标签")
    return tuple(resolved_names), tuple(aliases)
