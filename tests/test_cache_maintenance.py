import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from paper_review.cli import main
from paper_review.config import AppSettings
from paper_review.storage.http_cache import HttpResponseCache, cache_cutoff
from paper_review.weekly_pipeline import _discard_unreferenced_staged_snapshots


def test_cache_cutoff_crosses_iso_year() -> None:
    assert cache_cutoff(datetime(2026, 1, 5, 12, tzinfo=UTC)) == datetime(2025, 11, 10, tzinfo=UTC)


def test_clean_cache_plans_and_protects_pending_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("config").mkdir()
    Path("config/settings.yaml").write_text("{}")
    cache = HttpResponseCache(Path(".local/http"))

    def entry(name: str) -> Path:
        url = f"https://example.test/{name}"
        cache.store("example", url, "v1", "json", b"{}", 200, "application/json", None, None)
        return cache.root / "example" / cache.request_key("example", url, "v1")

    expired = entry("stale")
    fresh = entry("fresh")
    boundary = entry("boundary")
    unknown = entry("unknown")
    (unknown / "work.json").write_text("{}")
    for directory in (expired, boundary, unknown):
        metadata = directory / "metadata.json"
        payload = json.loads(metadata.read_bytes())
        payload["retrieved_at"] = (
            cache_cutoff(datetime.now(UTC)).isoformat()
            if directory == boundary
            else "2000-01-01T00:00:00Z"
        )
        metadata.write_text(json.dumps(payload))
    assert cache.load("example", "https://example.test/stale", "v1", "json") is None
    assert cache.load("example", "https://example.test/fresh", "v1", "json") is not None
    assert cache.load("example", "https://example.test/boundary", "v1", "json") is not None

    preserved = Path("cache/documents/paper/source.txt")
    preserved.parent.mkdir(parents=True)
    preserved.write_text("fixture")
    outside_cache = Path("outside-cache")
    outside_cache.mkdir()
    (cache.root / "linked").symlink_to(outside_cache.resolve(), target_is_directory=True)

    assert main(["clean-cache"]) == 0
    assert "삭제 후보 1건" in capsys.readouterr().out
    assert expired.is_dir()

    pending = Path("runs/pending/2026-W01.json")
    pending.parent.mkdir(parents=True)
    pending.write_text("{}")
    assert main(["clean-cache", "--apply"]) == 0
    assert "보류" in capsys.readouterr().out
    assert expired.is_dir()
    pending.unlink()

    assert main(["clean-cache", "--apply"]) == 0
    assert "삭제 1건" in capsys.readouterr().out
    assert not expired.exists()
    assert all(path.is_dir() for path in (fresh, boundary, unknown, outside_cache))
    assert preserved.read_text() == "fixture"
    assert main(["clean-cache", "--apply"]) == 0
    assert "삭제 0건" in capsys.readouterr().out


def test_only_unreferenced_staged_catalog_versions_are_discarded(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    staged = tmp_path / "stage"
    snapshots = staged / "catalog/snapshots"
    snapshots.mkdir(parents=True)
    pinned, obsolete = (snapshots / f"{c * 64}.json" for c in ("a", "b"))
    for path in (pinned, obsolete):
        path.write_text("{}")
    old = root / "catalog/snapshots" / obsolete.name
    old.parent.mkdir(parents=True)
    old.write_text("previously preserved bytes")
    manifest = root / "runs/pending/2026-W01.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps(
            {
                "reference_week": "2026-W01",
                "artifacts": [
                    {
                        "stable_id": "arxiv:1234.5678",
                        "document_path": "cache/documents/paper/document.json",
                        "artifact_path": "analysis/paper/study-guide.json",
                        "prompt_version": "test-v1",
                        "schema_version": "test-v1",
                        "artifact_type": "study_guide",
                        "status": "missing",
                        "inputs": {"concept_catalog_sha256": pinned.stem},
                    }
                ],
            }
        )
    )
    _discard_unreferenced_staged_snapshots(root, AppSettings(), staged)
    assert pinned.is_file()
    assert not obsolete.exists()
    assert old.read_text() == "previously preserved bytes"
