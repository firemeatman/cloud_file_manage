from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from core.errors import CryptoError, ManifestError
from core.manifest import Manifest
from core.models import Entry, ItemStatus, TagDef


def _entry(
    seq: str = "a1b2c3",
    tags: tuple[str, ...] = ("记录", "游戏"),
    aliases: tuple[str, ...] = ("Log", "Gam"),
) -> Entry:
    archive = "".join(f"[{alias}]" for alias in aliases) + f"{seq}.7z"
    return Entry(
        seq=seq,
        tags=tags,
        aliases=aliases,
        archive_name=archive,
        original_name="MVP集锦.mp4",
        original_rel_path="日志/游戏/MVP集锦.mp4",
        inner_name="MVP集锦.mp4",
        size=123,
        status=ItemStatus.VERIFIED,
        packed_at=datetime(2026, 12, 5, 19, 30),
    )


def test_encrypted_roundtrip(tmp_path: Path, password: str) -> None:
    path = tmp_path / "manifest.json"
    manifest = Manifest.create(password, encrypt=True)
    manifest.merge_tags((TagDef("记录", "Log"), TagDef("游戏", "Gam")))
    manifest.add(_entry("a1b2c3"))
    manifest.add(_entry("b2c3d4", ("文档",), ("Doc",)))
    manifest.save(path)

    loaded = Manifest.open(path, password)
    assert len(loaded.entries) == 2
    assert loaded.entries[0].code == "[Log][Gam]a1b2c3"
    assert loaded.entries[0].tags == ("记录", "游戏")
    assert loaded.tag_defs == [TagDef("记录", "Log"), TagDef("游戏", "Gam")]
    assert loaded._encrypted is True


def test_wrong_password(tmp_path: Path, password: str) -> None:
    path = tmp_path / "manifest.json"
    Manifest.create(password).save(path)
    with pytest.raises(CryptoError):
        Manifest.open(path, "bad-password")


def test_plaintext_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    manifest = Manifest.create(encrypt=False)
    manifest.add(_entry("7"))
    manifest.save(path)
    loaded = Manifest.open(path)
    assert loaded.entries[0].seq == "7"
    assert loaded._encrypted is False


def test_load_legacy_numeric_payload(tmp_path: Path) -> None:
    entry = _entry("7").to_dict()
    entry["seq"] = 7
    entry["archive"] = "[Log][Gam]7.7z"
    payload = {
        "version": 1,
        "created_at": "2026-12-05T19:30:00+08:00",
        "updated_at": "2026-12-05T19:30:00+08:00",
        "next_seq": 8,
        "tags": [],
        "entries": [entry],
    }
    path = tmp_path / "manifest.json"
    path.write_text(
        json.dumps(
            {
                "format": "cfm-manifest",
                "version": 1,
                "encrypted": False,
                "payload": payload,
            }
        ),
        encoding="utf-8",
    )
    loaded = Manifest.open(path)
    assert loaded.entries[0].seq == "7"
    assert loaded.entries[0].code == "[Log][Gam]7"


def test_search_and_export(tmp_path: Path, password: str) -> None:
    manifest = Manifest.create(password)
    manifest.merge_tags((TagDef("记录", "Log"), TagDef("游戏", "Gam"), TagDef("文档", "Doc")))
    manifest.add(_entry("1"))
    manifest.add(_entry("2", ("文档",), ("Doc",)))
    manifest.entries[1].original_name = "说明.md"
    manifest.entries[1].original_rel_path = "资料/说明.md"

    assert [e.seq for e in manifest.search("集锦")] == ["1"]
    assert [e.seq for e in manifest.search(tags=("文档",))] == ["2"]
    assert len(manifest.search("资料", tags=("文档",))) == 1

    csv_path = tmp_path / "对照表.csv"
    manifest.export_csv(csv_path)
    text = csv_path.read_text(encoding="utf-8-sig")
    assert "[Log][Gam]1" in text
    assert "[Doc]2.7z" in text
    assert "游戏,Gam" in text
    assert "明文标签" in text


def test_invalid_file(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ManifestError):
        Manifest.open(path)
