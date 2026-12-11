import json
import shutil
from datetime import date
from pathlib import Path

from archive_workspace import assert_project_roots

from paper_review.collectors.arxiv import ArxivResult
from paper_review.collectors.base import CollectionResult
from paper_review.collectors.openalex import OpenAlexResult
from paper_review.config import load_settings
from paper_review.models import DateSource, PaperCandidate, PaperSource
from paper_review.pipeline import PreviewDependencies, run_preview

PROJECT_ROOT = Path(__file__).parents[1]


def prepare_workspace(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "src/paper_review/rendering").mkdir(parents=True)
    # Keep this five-paper fixture independent of the live weekly allocation.
    (tmp_path / "config/settings.yaml").write_text(
        "default_limit: 5\nsource_quotas:\n  huggingface: 3\n", encoding="utf-8"
    )
    shutil.copytree(
        PROJECT_ROOT / "src/paper_review/rendering/templates",
        tmp_path / "src/paper_review/rendering/templates",
    )
    (tmp_path / "data/processed_items.json").write_text('{"items": []}\n')


def candidate(source: PaperSource, rank: int, title: str) -> PaperCandidate:
    return PaperCandidate(
        title=title,
        source_url=f"https://example.org/{source.value}/{rank}",
        arxiv_id=f"2608.{rank:05d}",
        published_date=date(2026, 8, 20 + rank % 5),
        date_source=DateSource.OFFICIAL,
        source=source,
        source_rank=rank,
        trending_rank=rank if source == PaperSource.HUGGINGFACE else None,
        appeared_weeks=["2026-W34"] if source == PaperSource.HUGGINGFACE else [],
    )


class StaticCollector:
    def __init__(self, source: PaperSource, candidates: list[PaperCandidate]) -> None:
        self.source = source
        self.candidates = candidates

    def collect(self, window: object) -> CollectionResult:
        del window
        return CollectionResult(self.source, tuple(self.candidates), False)


class FailingCollector:
    source = PaperSource.GOOGLE_DEEPMIND

    def collect(self, window: object) -> CollectionResult:
        del window
        raise RuntimeError("site unavailable")


class FakeArxiv:
    def fetch_by_ids(self, ids: list[str]) -> ArxivResult:
        del ids
        return ArxivResult((), False)

    def fallback(self, window: object) -> ArxivResult:
        del window
        return ArxivResult((), False)

    @staticmethod
    def to_candidates(result: ArxivResult) -> list[PaperCandidate]:
        del result
        return []


class FakeOpenAlex:
    def fetch_by_dois(self, dois: list[str]) -> OpenAlexResult:
        del dois
        return OpenAlexResult({}, False)


def dependencies(count: int) -> PreviewDependencies:
    hf = [
        candidate(PaperSource.HUGGINGFACE, index, f"HF <unsafe> {index}")
        for index in range(1, count + 1)
    ]
    research = [candidate(PaperSource.GOOGLE_RESEARCH, 100, "Research")]
    return PreviewDependencies(
        collectors=(
            StaticCollector(PaperSource.HUGGINGFACE, hf),  # type: ignore[arg-type]
            StaticCollector(PaperSource.GOOGLE_RESEARCH, research),  # type: ignore[arg-type]
            FailingCollector(),  # type: ignore[arg-type]
        ),
        arxiv=FakeArxiv(),  # type: ignore[arg-type]
        openalex=FakeOpenAlex(),  # type: ignore[arg-type]
    )


def test_preview_survives_one_source_failure_and_never_changes_catalog(tmp_path: Path) -> None:
    prepare_workspace(tmp_path)
    settings = load_settings(tmp_path / "config/settings.yaml")
    catalog = tmp_path / "data/processed_items.json"
    before = catalog.read_bytes()
    result = run_preview(tmp_path, settings, "2026-W35", 5, 4, dependencies(4))
    assert_project_roots(tmp_path)
    assert result.complete and result.selected_count == 5
    assert catalog.read_bytes() == before
    assert result.index_path == tmp_path / "wiki/weeks/preview/2026-W35/index.html"
    html = result.index_path.read_text()
    assert "아직 분석·번역되지 않은 Phase 1 후보 프리뷰" in html
    assert "HF &lt;unsafe&gt;" in html
    record = json.loads(result.run_path.read_text())
    assert record["mode"] == "preview"
    assert any(item["status"] == "failed" for item in record["source_statuses"])


def test_incomplete_preview_is_recorded_and_catalog_is_unchanged(tmp_path: Path) -> None:
    prepare_workspace(tmp_path)
    settings = load_settings(tmp_path / "config/settings.yaml")
    catalog = tmp_path / "data/processed_items.json"
    before = catalog.read_bytes()
    result = run_preview(tmp_path, settings, "2026-W35", 5, 4, dependencies(1))
    assert not result.complete
    assert result.selected_count == 2
    assert catalog.read_bytes() == before
    record = json.loads(result.run_path.read_text())
    assert (
        next(item for item in record["stages"] if item["name"] == "select_candidates")["status"]
        == "failed"
    )
