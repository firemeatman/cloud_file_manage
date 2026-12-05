"""测试公共配置。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import pytest  # noqa: E402

from core.config import AppConfig  # noqa: E402
from core.models import TagDef  # noqa: E402

PASSWORD = "test-pass-123456"


@pytest.fixture
def password() -> str:
    return PASSWORD


@pytest.fixture
def app_config() -> AppConfig:
    return AppConfig(
        tag_library=(
            TagDef("Misc", "Misc"),
            TagDef("Log", "Log"),
            TagDef("Game", "Gam"),
            TagDef("Doc", "Doc"),
        )
    )


@pytest.fixture
def source_tree(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    (source / "日志" / "游戏").mkdir(parents=True)
    (source / "资料").mkdir()
    (source / "readme.txt").write_text("hello world", encoding="utf-8")
    (source / "日志" / "游戏" / "MVP集锦.mp4").write_bytes(b"video-bytes" * 100)
    (source / "资料" / "说明.md").write_text("# 说明\n" + "内容" * 200, encoding="utf-8")
    return source
