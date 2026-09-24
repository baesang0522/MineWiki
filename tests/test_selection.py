from datetime import date
from pathlib import Path

from paper_review.collectors.fixture import FixtureCollector
from paper_review.identifiers import IdentifierSets
from paper_review.models import DateSource, PaperCandidate, PaperSource, ProcessedCatalog
from paper_review.selection import (
    build_identifier_sets,
    filter_candidates_for_window,
    merge_candidates,
    select_with_quotas,
)
from paper_review.storage.json_store import load_model
from paper_review.weeks import build_week_window

FIXTURES = Path(__file__).parent / "fixtures"
EMPTY_IDENTIFIERS = IdentifierSets(frozenset(), frozenset(), frozenset())
DEFAULT_QUOTAS = {
    PaperSource.HUGGINGFACE: 3,
    PaperSource.GOOGLE_RESEARCH: 1,
    PaperSource.GOOGLE_DEEPMIND: 1,
}


def fixture_candidates() -> list[PaperCandidate]:
    candidates = FixtureCollector(FIXTURES / "candidates.json").collect()
    return filter_candidates_for_window(candidates, build_week_window("2026-W35", 4))


def fixture_processed() -> IdentifierSets:
    catalog = load_model(FIXTURES / "processed_items.json", ProcessedCatalog)
    return build_identifier_sets(catalog)


def candidate(
    title: str,
    *,
    source: PaperSource,
    source_rank: int,
    doi: str | None = None,
    arxiv_id: str | None = None,
    url: str | None = None,
) -> PaperCandidate:
    return PaperCandidate(
        title=title,
        source_url=url or f"https://example.test/{title.lower().replace(' ', '-')}",
        doi=doi,
        arxiv_id=arxiv_id,
        published_date=date(2026, 8, 20),
        date_source=DateSource.OFFICIAL,
        source=source,
        source_rank=source_rank,
        trending_rank=source_rank if source == PaperSource.HUGGINGFACE else None,
        appeared_weeks=["2026-W35"] if source == PaperSource.HUGGINGFACE else [],
    )


def test_hf_four_week_merge_uses_best_rank_then_latest_week() -> None:
    merged = merge_candidates(fixture_candidates())
    tool_calling = next(item for item in merged if item.candidate.doi == "10.1234/fixture.002")

    assert tool_calling.candidate.trending_rank == 2
    assert tool_calling.candidate.appeared_weeks == ["2026-W33", "2026-W35"]


def test_seven_paper_allocation_skips_cross_source_duplicates() -> None:
    from paper_review.config import load_settings

    settings = load_settings(Path("config/settings.yaml"))
    items = [
        candidate(f"HF {rank}", source=PaperSource.HUGGINGFACE, source_rank=rank)
        for rank in range(1, 6)
    ]
    for source in (PaperSource.GOOGLE_RESEARCH, PaperSource.GOOGLE_DEEPMIND):
        items.append(candidate("Shared", source=source, source_rank=1, url=items[0].source_url))
        items.append(candidate(source.value, source=source, source_rank=2))
    outcome = select_with_quotas(
        items, EMPTY_IDENTIFIERS, settings.default_limit, settings.source_quotas.as_dict()
    )
    assert len({item.stable_identifier for item in outcome.selected}) == 7
    assert outcome.selected_sources == (
        *((PaperSource.HUGGINGFACE,) * 5),
        PaperSource.GOOGLE_RESEARCH,
        PaperSource.GOOGLE_DEEPMIND,
    )


def test_default_quotas_select_three_one_one_and_skip_processed() -> None:
    outcome = select_with_quotas(fixture_candidates(), fixture_processed(), 5, DEFAULT_QUOTAS)

    assert [item.candidate.title for item in outcome.selected] == [
        "Efficient Context Caching",
        "Deterministic Tool Calling",
        "Transitive Research Bridge",
        "Sparse <script>alert('fixture')</script> Serving",
        "DeepMind Planning Evaluator",
    ]
    assert outcome.selected_sources == (
        PaperSource.HUGGINGFACE,
        PaperSource.HUGGINGFACE,
        PaperSource.HUGGINGFACE,
        PaperSource.GOOGLE_RESEARCH,
        PaperSource.GOOGLE_DEEPMIND,
    )
    assert outcome.source_selection_counts == {
        PaperSource.HUGGINGFACE: 3,
        PaperSource.GOOGLE_RESEARCH: 1,
        PaperSource.GOOGLE_DEEPMIND: 1,
        PaperSource.ARXIV: 0,
    }
    assert all("already" not in item.stable_identifier for item in outcome.selected)
    assert all("2608.00003" not in item.stable_identifier for item in outcome.selected)


def test_source_shortage_uses_global_backfill_to_reach_limit() -> None:
    outcome = select_with_quotas(
        fixture_candidates(),
        fixture_processed(),
        5,
        {
            PaperSource.HUGGINGFACE: 1,
            PaperSource.GOOGLE_RESEARCH: 3,
            PaperSource.GOOGLE_DEEPMIND: 1,
        },
    )

    assert len(outcome.selected) == 5
    assert outcome.source_selection_counts[PaperSource.GOOGLE_RESEARCH] == 2
    assert outcome.source_selection_counts[PaperSource.HUGGINGFACE] == 2


def test_quota_sum_mismatch_stops_at_limit_or_backfills() -> None:
    candidates = fixture_candidates()
    over = select_with_quotas(candidates, fixture_processed(), 2, DEFAULT_QUOTAS)
    under = select_with_quotas(
        candidates,
        fixture_processed(),
        5,
        {PaperSource.HUGGINGFACE: 1},
    )

    assert len(over.selected) == 2
    assert over.selected_sources == (
        PaperSource.HUGGINGFACE,
        PaperSource.HUGGINGFACE,
    )
    assert len(under.selected) == 5


def test_doi_and_arxiv_candidate_merges_with_arxiv_only_candidate() -> None:
    first = candidate(
        "Both IDs",
        source=PaperSource.HUGGINGFACE,
        source_rank=1,
        doi="10.1234/both",
        arxiv_id="2608.12345",
    )
    second = candidate(
        "arXiv only",
        source=PaperSource.GOOGLE_RESEARCH,
        source_rank=1,
        arxiv_id="2608.12345v2",
    )

    merged = merge_candidates([first, second])

    assert len(merged) == 1
    assert merged[0].sources == {
        PaperSource.HUGGINGFACE,
        PaperSource.GOOGLE_RESEARCH,
    }


def test_cross_source_transitive_duplicates_preserve_sources_and_identifiers() -> None:
    bridge = next(
        item
        for item in merge_candidates(fixture_candidates())
        if item.candidate.title == "Transitive Research Bridge"
    )

    assert bridge.sources == {
        PaperSource.HUGGINGFACE,
        PaperSource.GOOGLE_RESEARCH,
        PaperSource.GOOGLE_DEEPMIND,
    }
    assert bridge.dois == {
        "10.1234/bridge.primary",
        "10.1234/bridge.secondary",
    }
    assert bridge.arxiv_ids == {"2608.00100"}


def test_missing_or_out_of_window_exact_date_is_excluded() -> None:
    all_candidates = FixtureCollector(FIXTURES / "candidates.json").collect()
    filtered = filter_candidates_for_window(all_candidates, build_week_window("2026-W35", 4))

    titles = {item.title for item in filtered}
    assert "Year-only Publication" not in titles
    assert "Out of Window Archive" not in titles


def test_selection_is_reproducible_when_input_order_is_reversed() -> None:
    candidates = fixture_candidates()
    first = select_with_quotas(candidates, fixture_processed(), 5, DEFAULT_QUOTAS)
    second = select_with_quotas(list(reversed(candidates)), fixture_processed(), 5, DEFAULT_QUOTAS)

    assert [item.stable_identifier for item in first.selected] == [
        item.stable_identifier for item in second.selected
    ]
    assert first.selected_sources == second.selected_sources
