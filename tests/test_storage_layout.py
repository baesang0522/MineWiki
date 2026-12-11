"""Contracts for an installed MineWiki running without the retired root directories."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from archive_workspace import weekly_workspace

from paper_review import news_pipeline, wiki_pipeline
from paper_review.cli import main
from paper_review.config import AppSettings, SettingsError, load_settings
from paper_review.storage.archive import verify_data
from paper_review.storage.weekly_lock import weekly_lock


def test_runtime_paths_and_packaged_inputs() -> None:
    defaults = AppSettings().paths
    assert load_settings(Path("config/settings.yaml")).paths == defaults
    assert defaults.processed_items == Path("data/processed_items.json")
    assert defaults.document_cache.is_relative_to(".local/sources")
    assert defaults.http_cache.is_relative_to(".local/cache")
    assert defaults.runs.is_relative_to(".local/jobs")
    import paper_review

    resources = Path(paper_review.__file__).parent / "resources"
    assert (resources / "prompts/paper_analysis.txt").read_text().strip()
    assert json.loads((resources / "schemas/weekly_paper.json").read_bytes())["properties"]


@pytest.mark.parametrize(
    ("key", "old"), [("runs", "runs"), ("papers", "catalog/papers"), ("http_cache", "cache/http")]
)
def test_old_runtime_overrides_fail_before_writing(tmp_path: Path, key: str, old: str) -> None:
    config = tmp_path / "settings.yaml"
    config.write_text(f"paths:\n  {key}: {old}\n")
    with pytest.raises(SettingsError):
        load_settings(config)
    assert list(tmp_path.iterdir()) == [config]


@pytest.mark.parametrize("mode", [["--build-news"], ["--build-wiki", "2608.09888"]])
def test_standalone_publication_refuses_held_weekly_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: list[str],
) -> None:
    root = weekly_workspace(tmp_path)
    news = root / ".local/jobs/analysis/weeks/2026-W35/news.json"
    news.write_text('{"reference_week":"2026-W35","items":[],"search_summary_ko":"fixture"}')
    monkeypatch.chdir(root)
    with weekly_lock(root) as locked:
        assert locked
        assert main([*mode, "--week", "2026-W35"]) == 1
    assert "다른 발행 또는 HTTP 캐시 정리가 진행 중입니다" in capsys.readouterr().err
    assert not (root / "data/manifest.json").exists()

    publisher = news_pipeline if mode[0] == "--build-news" else wiki_pipeline
    commit = publisher.commit_staged

    def commit_while_locked(stage: Path, workspace: Path, files: list[Path]) -> None:
        with weekly_lock(workspace) as locked:
            assert not locked
        commit(stage, workspace, files)

    monkeypatch.setattr(publisher, "commit_staged", commit_while_locked)
    assert main([*mode, "--week", "2026-W35"]) == 0
    assert (root / "data/manifest.json").is_file()


def test_offline_publication_uses_only_canonical_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = weekly_workspace(tmp_path / "job")
    monkeypatch.chdir(root)
    args = ["update", "--week", "2026-W35", "--no-open"]
    assert main(args) == 2
    pending = root / ".local/jobs/pending/2026-W35.json"
    (task,) = json.loads(pending.read_bytes())["artifacts"]
    assert task["artifact_type"] == "news"
    Path(task["artifact_path"]).write_text(
        json.dumps(
            {
                "reference_week": "2026-W35",
                "items": [],
                "search_summary_ko": "오프라인 조사 fixture",
            }
        )
    )
    private = (
        next(Path(".local/jobs/analysis").glob("*/paper-analysis.json")).parent / "scratch.json"
    )
    private.write_text('{"private": "fixture"}')
    assert main(args) == 0
    assert not pending.exists()
    manifest = verify_data(root)
    assert not any(name.endswith("scratch.json") for name in manifest.files)
    before = Path("data/manifest.json").read_bytes()
    assert main(args) == 0
    assert Path("data/manifest.json").read_bytes() == before
    clean = tmp_path / "offline"
    for folder in ("config", "data"):
        shutil.copytree(root / folder, clean / folder)
    monkeypatch.chdir(clean)
    assert main(["build"]) == main(["clean-cache"]) == 0
    cover = Path("wiki/weeks/2026-W35/index.html")
    assert (
        hashlib.sha256(cover.read_bytes()).digest()
        == hashlib.sha256((root / cover).read_bytes()).digest()
    )
    assert Path("wiki/research-map.html").is_file()
    assert "wiki/weeks/2026-W35/" in Path("index.html").read_text()
    for workspace in (root, clean):
        assert not (
            {"analysis", "catalog", "cache", "runs", "knowledge", "reports", "prompts", "schemas"}
            & {p.name for p in workspace.iterdir()}
        )
