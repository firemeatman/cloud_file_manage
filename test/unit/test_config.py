from __future__ import annotations

from pathlib import Path

import pytest

from core.config import AppConfig, PackConfig, load_config, resolve_tags, save_config
from core.errors import ConfigError
from core.models import TagDef


def test_defaults_when_no_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    config = load_config()
    assert config.default_tags == ("Misc",)
    assert config.pack.workers == 4
    assert config.pack.compress_level == -1
    assert config.pack.encrypt_manifest is True


def test_load_file(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
[general]
workers = 2
compress_level = 9
keep_source = false
encrypt_manifest = false

[tags]
default = ["Doc"]
known = ["Doc", "Game"]

[[tags.library]]
name = "Doc"
alias = "Doc"

[[tags.library]]
name = "Game"
alias = "Gam"

[tags.dir_map]
"资料" = ["Doc"]
""",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.pack.workers == 2
    assert config.pack.compress_level == 9
    assert config.pack.keep_source is False
    assert config.pack.encrypt_manifest is False
    assert config.default_tags == ("Doc",)
    assert config.dir_tag_map["资料"] == ("Doc",)
    assert config.tag_library == (TagDef("Doc", "Doc"), TagDef("Game", "Gam"))


def test_resolve_tags() -> None:
    library = (TagDef("游戏", "Gam"), TagDef("记录", "Log"))
    assert resolve_tags(("游戏", "记录"), library) == (("游戏", "记录"), ("Gam", "Log"))
    assert resolve_tags(("Gam",), library) == (("游戏",), ("Gam",))
    with pytest.raises(ConfigError):
        resolve_tags(("不存在",), library)


def test_missing_explicit_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path / "missing.toml")


@pytest.mark.parametrize("workers", [0, 17])
def test_invalid_workers(tmp_path: Path, workers: int) -> None:
    path = tmp_path / "config.toml"
    path.write_text(f"[general]\nworkers = {workers}\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


@pytest.mark.parametrize("level", [-2, 10])
def test_invalid_level_and_mode(tmp_path: Path, level: int) -> None:
    path = tmp_path / "config.toml"
    path.write_text(f"[general]\ncompress_level = {level}\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)

    path.write_text(
        '[[tags.library]]\nname = "游戏"\nalias = "bad tag"\n', encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        load_config(path)


def test_save_config_roundtrip(tmp_path: Path) -> None:
    config = AppConfig(
        default_tags=("Doc", "游戏"),
        known_tags=("Doc", "Game"),
        tag_library=(TagDef("Doc", "Doc"), TagDef("游戏", "Gam")),
        dir_tag_map={"资料/文档": ("Doc",)},
        pack=PackConfig(
            workers=2,
            encrypt_manifest=False,
        ),
    )
    path = tmp_path / "config.toml"
    save_config(config, path)
    assert load_config(path) == config
