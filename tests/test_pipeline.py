import json
import shutil
from pathlib import Path

from paper_review.config import SourceQuotas, load_settings
from paper_review.pipeline import run_dry_run

PROJECT_ROOT = Path(__file__).parents[1]


def prepare_workspace(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "src/paper_review/rendering").mkdir(parents=True)
    shutil.copy(PROJECT_ROOT / "config/settings.yaml", tmp_path / "config/settings.yaml")
    shutil.copytree(PROJECT_ROOT / "tests/fixtures", tmp_path / "tests/fixtures")
    shutil.copytree(
        PROJECT_ROOT / "src/paper_review/rendering/templates",
        tmp_path / "src/paper_review/rendering/templates",
    )
    live_catalog = tmp_path / "data/processed_items.json"
    live_catalog.write_text('{"items": []}\n', encoding="utf-8")
    return live_catalog


def test_dry_run_is_isolated_reproducible_and_escaped(tmp_path: Path) -> None:
    live_catalog = prepare_workspace(tmp_path)
    settings = load_settings(tmp_path / "config/settings.yaml")
    # This fixture exercises the historical five-paper allocation.
    settings.source_quotas = SourceQuotas(huggingface=3)
    original_catalog = live_catalog.read_bytes()

    first = run_dry_run(tmp_path, settings, "2026-W35", 5, 4)
    first_html = first.index_path.read_text(encoding="utf-8")
    second = run_dry_run(tmp_path, settings, "2026-W35", 5, 4)

    assert first.selected_count == 5
    assert first.index_path == tmp_path / "wiki/weeks/dry-run/2026-W35/index.html"
    assert first.run_path == tmp_path / ".local/jobs/dry-run/2026-W35.json"
    assert first.index_path != tmp_path / "wiki/weeks/2026-W35/index.html"
    assert first.run_path != tmp_path / ".local/jobs/2026-W35.json"
    assert live_catalog.read_bytes() == original_catalog
    assert first_html == second.index_path.read_text(encoding="utf-8")
    assert "<script>alert" not in first_html
    assert "&lt;script&gt;alert" in first_html
    assert "2026-08-03–2026-08-30" in first_html
    assert "google_research" in first_html

    record = json.loads(first.run_path.read_text(encoding="utf-8"))
    assert record["reference_week"] == "2026-W35"
    assert record["window_weeks"] == ["2026-W32", "2026-W33", "2026-W34", "2026-W35"]
    assert record["source_selection_counts"] == {
        "huggingface": 3,
        "google_research": 1,
        "google_deepmind": 1,
        "arxiv": 0,
    }
    bridge = next(
        item
        for item in record["selected_papers"]
        if item["identifier"] == "doi:10.1234/bridge.primary"
    )
    assert bridge["discovered_from"] == [
        "google_deepmind",
        "google_research",
        "huggingface",
    ]
    assert all(stage["status"] == "succeeded" for stage in record["stages"])
