import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from paper_review.cli import main
from paper_review.config import AppSettings
from paper_review.models import PaperSource
from paper_review.pipeline import PreviewDependencies
from paper_review.storage.http_cache import HttpResponseCache, cache_cutoff
from paper_review.wiki_pipeline import discard_unreferenced_staged_snapshots


def approved_args(output: str) -> list[str]:
    token = output.split("--plan ", 1)[1].strip()
    return ["clean-cache", "--apply", "--plan", token]


def test_cache_cutoff_crosses_iso_year() -> None:
    assert cache_cutoff(datetime(2026, 1, 5, 12, tzinfo=UTC)) == datetime(2025, 11, 10, tzinfo=UTC)


def test_clean_cache_plans_and_protects_pending_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("config").mkdir()
    Path("config/settings.yaml").write_text("{}")
    cache = HttpResponseCache(Path(".local/cache/http"))

    def entry(name: str) -> Path:
        url = f"https://example.test/{name}"
        cache.store("example", url, "v1", "json", b"{}", 200, "application/json", None, None)
        return cache.root / "example" / cache.request_key("example", url, "v1")

    expired = entry("stale")
    fresh = entry("fresh")
    boundary = entry("boundary")
    unknown = entry("unknown")
    (unknown / "work.json").write_text("{}")
    backup = entry("backup")
    (backup / "body.backup").write_bytes(b"backup fixture")
    backup_only = entry("backup-only")
    (backup_only / "body.json").rename(backup_only / "body.backup")
    for directory in (expired, boundary, unknown, backup, backup_only):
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

    preserved = Path(".local/sources/paper/source.txt")
    preserved.parent.mkdir(parents=True)
    preserved.write_text("fixture")
    outside_cache = Path("outside-cache")
    outside_cache.mkdir()
    (cache.root / "linked").symlink_to(outside_cache.resolve(), target_is_directory=True)

    assert main(["clean-cache"]) == 0
    output = capsys.readouterr().out
    assert "삭제 후보 1건" in output
    assert str(expired / "body.json") in output and str(expired / "metadata.json") in output
    apply = approved_args(output)
    assert expired.is_dir()

    pending = Path(".local/jobs/pending/2026-W01.json")
    pending.parent.mkdir(parents=True)
    pending.write_text("{}")
    assert main(apply) == 0
    assert "보류" in capsys.readouterr().out
    assert expired.is_dir()
    pending.unlink()

    assert main(apply) == 0
    assert "삭제 1건" in capsys.readouterr().out
    assert not expired.exists()
    assert (backup / "body.json").read_bytes() == b"{}"
    assert (backup / "body.backup").read_bytes() == b"backup fixture"
    assert (backup_only / "body.backup").read_bytes() == b"{}"
    assert all(path.is_dir() for path in (fresh, boundary, unknown, outside_cache))
    assert preserved.read_text() == "fixture"
    assert main(apply) == 0
    assert "삭제 0건" in capsys.readouterr().out


def test_cache_apply_respects_preview_versions_and_week_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("config").mkdir()
    Path("config/settings.yaml").write_text("{}")
    clock = datetime(2026, 12, 6, 23, 59, tzinfo=UTC)

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock

    monkeypatch.setattr("paper_review.cli.datetime", FixedClock)
    cache = HttpResponseCache(Path(".local/cache/http"))

    def entry(label: str, retrieved_at: str) -> Path:
        url = f"https://example.test/{label}"
        cache.store("example", url, "v1", "json", b"{}", 200, "application/json", None, None)
        directory = cache.root / "example" / cache.request_key("example", url, "v1")
        meta = directory / "metadata.json"
        meta.write_text(json.dumps({**json.loads(meta.read_bytes()), "retrieved_at": retrieved_at}))
        return directory

    expired = entry("expired", "2026-10-04T23:59:00Z")
    boundary = entry("boundary", "2026-10-05T00:00:00Z")
    replaced = entry("replaced", "2026-10-04T23:59:00Z")
    recreated = entry("recreated", "2026-10-04T23:59:00Z")
    assert main(["clean-cache"]) == 0
    output = capsys.readouterr().out
    assert "삭제 후보 3건" in output
    apply = approved_args(output)
    body = replaced / "body.json"
    body.write_bytes(b"[]")
    replacement = recreated / "replacement"
    replacement.write_bytes(b"{}")
    replacement.replace(recreated / "body.json")
    clock = datetime(2026, 12, 7, 0, 1, tzinfo=UTC)
    assert main(apply) == 0
    assert "삭제 1건" in capsys.readouterr().out
    assert not expired.exists()
    assert (boundary / "body.json").read_bytes() == b"{}"
    assert body.read_bytes() == b"[]"
    assert (recreated / "body.json").read_bytes() == b"{}"
    assert main(["clean-cache"]) == 0
    assert approved_args(capsys.readouterr().out) != apply
    assert main(apply) == 1
    assert "삭제 목록 확인값이 달라" in capsys.readouterr().err
    assert boundary.is_dir()


def test_cache_cleanup_defers_during_collection_before_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("config").mkdir()
    Path("config/settings.yaml").write_text("{}")
    cache = HttpResponseCache(Path(".local/cache/http"))
    url = "https://example.test/stale"
    cache.store("example", url, "v1", "json", b"{}", 200, "application/json", None, None)
    expired = cache.root / "example" / cache.request_key("example", url, "v1")
    meta = expired / "metadata.json"
    meta.write_text(
        json.dumps({**json.loads(meta.read_bytes()), "retrieved_at": "2000-01-01T00:00:00Z"})
    )
    assert main(["clean-cache"]) == 0
    apply = approved_args(capsys.readouterr().out)
    attempts = []

    class CollectionStopped(BaseException):
        pass

    class PausedCollector:
        source = PaperSource.HUGGINGFACE

        def collect(self, window: object) -> None:
            attempts.append((Path(".local/jobs/preview").exists(), main(apply)))
            raise CollectionStopped

    monkeypatch.setattr(
        "paper_review.pipeline._default_preview_dependencies",
        lambda *_: PreviewDependencies((PausedCollector(),), None, None),
    )
    with pytest.raises(CollectionStopped):
        main(["update", "--week", "2026-W35", "--no-open"])
    assert attempts == [(False, 0)]
    assert "보류" in capsys.readouterr().out
    assert (expired / "body.json").read_bytes() == b"{}"

    prune = HttpResponseCache.prune

    def start_weekly_while_cleaning(self, cutoff, *, approved_plan):
        assert main(["update", "--week", "2026-W35", "--no-open"]) == 1
        assert "HTTP 캐시 정리가 진행 중" in capsys.readouterr().err
        return prune(self, cutoff, approved_plan=approved_plan)

    monkeypatch.setattr(HttpResponseCache, "prune", start_weekly_while_cleaning)
    assert main(apply) == 0
    assert "삭제 1건" in capsys.readouterr().out
    assert not expired.exists()


def test_only_unreferenced_staged_catalog_versions_are_discarded(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    staged = tmp_path / "stage"
    snapshots = staged / "data/snapshots"
    snapshots.mkdir(parents=True)
    pinned, obsolete = (snapshots / f"{c * 64}.json" for c in ("a", "b"))
    for path in (pinned, obsolete):
        path.write_text("{}")
    old = root / "data/snapshots" / obsolete.name
    old.parent.mkdir(parents=True)
    old.write_text("previously preserved bytes")
    manifest = root / ".local/jobs/pending/2026-W01.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps(
            {
                "reference_week": "2026-W01",
                "artifacts": [
                    {
                        "stable_id": "arxiv:1234.5678",
                        "document_path": ".local/sources/paper/document.json",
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
    discard_unreferenced_staged_snapshots(root, AppSettings(), staged)
    assert pinned.is_file()
    assert not obsolete.exists()
    assert old.read_text() == "previously preserved bytes"
