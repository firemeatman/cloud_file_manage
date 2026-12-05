from __future__ import annotations

from collections import namedtuple
from pathlib import Path

import pytest

from core import pipeline
from core.config import AppConfig
from core.errors import ConfigError, CryptoError, ManifestError
from core.models import PackRequest


def test_pack_rejects_same_directory(tmp_path: Path, password: str) -> None:
    request = PackRequest(source_dir=tmp_path, output_dir=tmp_path, password=password)
    with pytest.raises(ConfigError):
        pipeline.pack(request, AppConfig())


def test_pack_requires_password(source_tree: Path, tmp_path: Path) -> None:
    request = PackRequest(source_dir=source_tree, output_dir=tmp_path / "out", password="")
    with pytest.raises(CryptoError):
        pipeline.pack(request, AppConfig())


def test_load_batch_request_missing(tmp_path: Path) -> None:
    with pytest.raises(ManifestError):
        pipeline.load_batch_request(tmp_path, "not-exist")


def test_disk_space_check(
    monkeypatch, source_tree: Path, tmp_path: Path, password: str, app_config: AppConfig
) -> None:
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(pipeline.shutil, "disk_usage", lambda _path: usage(10, 9, 1))
    request = PackRequest(
        source_dir=source_tree,
        output_dir=tmp_path / "out",
        tags=("Misc",),
        password=password,
    )
    with pytest.raises(ConfigError):
        pipeline.pack(request, app_config)


def test_restore_unknown_code(
    source_tree: Path, tmp_path: Path, password: str, app_config: AppConfig
) -> None:
    output = tmp_path / "out"
    pipeline.pack(
        PackRequest(source_dir=source_tree, output_dir=output, password=password, workers=1),
        app_config,
    )
    with pytest.raises(ManifestError):
        pipeline.restore(output, ["[Log]999"], tmp_path / "restore", password)


def test_verify_detects_missing_and_corrupted(
    source_tree: Path, tmp_path: Path, password: str, app_config: AppConfig
) -> None:
    output = tmp_path / "out"
    result = pipeline.pack(
        PackRequest(source_dir=source_tree, output_dir=output, password=password, workers=1),
        app_config,
    )
    assert len(result.entries) == 3

    archives = sorted(output / entry.archive_name for entry in result.entries)
    archives[0].unlink()
    data = bytearray(archives[1].read_bytes())
    data[-1] ^= 0xFF
    archives[1].write_bytes(bytes(data))

    report = pipeline.verify_catalog(output, password, deep=False)
    assert report.missing == [archives[0].name]
    assert report.corrupted == [archives[1].name]
    assert not report.healthy
