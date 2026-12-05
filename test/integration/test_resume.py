from __future__ import annotations

from pathlib import Path

from core import packer, pipeline
from core.config import AppConfig
from core.errors import PackError
from core.models import ItemStatus, PackRequest


def test_resume_after_failure(monkeypatch, tmp_path: Path, password: str) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_text("aaa", encoding="utf-8")
    (source / "b.txt").write_text("bbb", encoding="utf-8")
    output = tmp_path / "out"

    real_pack = packer.pack_one
    calls = {"b": 0}

    def flaky(item, *args, **kwargs):
        if item.path.name == "b.txt" and calls["b"] < 2:
            calls["b"] += 1
            raise PackError("模拟写盘失败")
        return real_pack(item, *args, **kwargs)

    monkeypatch.setattr(pipeline.packer, "pack_one", flaky)

    request = PackRequest(
        source_dir=source,
        output_dir=output,
        tags=("Misc",),
        password=password,
        workers=1,
        batch_id="20261205-193000",
    )
    first = pipeline.pack(request, AppConfig())
    assert len(first.failed) == 1
    assert first.failed[0].original_name == "b.txt"
    assert pipeline.state_path(output, request.batch_id).is_file()

    second = pipeline.pack(request, AppConfig())
    assert second.failed == []
    assert all(entry.status is ItemStatus.VERIFIED for entry in second.entries)
    assert not pipeline.state_path(output, request.batch_id).exists()

    from core.manifest import Manifest

    manifest = Manifest.open(output / "manifest.json", password)
    assert len(manifest.entries) == 2
    assert len({entry.seq for entry in manifest.entries}) == 2
    assert manifest.next_seq == 102
