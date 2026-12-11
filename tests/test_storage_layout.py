"""Contracts for an installed MineWiki running without the retired root directories."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from archive_workspace import weekly_workspace

from paper_review.cli import main
from paper_review.config import AppSettings, SettingsError, load_settings
from paper_review.storage.archive import verify_data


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
