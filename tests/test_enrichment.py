from datetime import UTC, date, datetime

from paper_review.collectors.arxiv import ArxivRecord, ArxivResult
from paper_review.collectors.enrichment import CandidateEnricher
from paper_review.collectors.openalex import OpenAlexRecord, OpenAlexResult
from paper_review.models import DateSource, PaperCandidate, PaperSource
from paper_review.selection import merge_candidates

ARXIV_TIME = datetime(2026, 8, 18, tzinfo=UTC)
OPENALEX_TIME = datetime(2026, 8, 30, tzinfo=UTC)


class ArxivFixtureClient:
    def fetch_by_ids(self, ids: list[str]) -> ArxivResult:
        del ids
        return ArxivResult(
            (
                ArxivRecord(
                    "2608.12345",
                    "Shared",
                    ("Author",),
                    "Abstract",
                    ARXIV_TIME,
                    "10.5555/shared",
                ),
            ),
            False,
        )


class OpenAlexFixtureClient:
    def fetch_by_dois(self, dois: list[str]) -> OpenAlexResult:
        del dois
        return OpenAlexResult(
            {
                "10.5555/shared": OpenAlexRecord(
                    "10.5555/shared",
                    "https://openalex.org/W1",
                    date(2026, 8, 17),
                    12,
                    "https://example.org/work",
                    "https://example.org/work.pdf",
                    OPENALEX_TIME,
                )
            },
            False,
        )


def test_enrichment_preserves_date_priority_and_enables_remerge() -> None:
    hf = PaperCandidate(
        title="Shared",
        source_url="https://arxiv.org/abs/2608.12345v2",
        arxiv_id="2608.12345v2",
        source=PaperSource.HUGGINGFACE,
        source_rank=1,
        appeared_weeks=["2026-W34"],
    )
    official = PaperCandidate(
        title="Shared official",
        source_url="https://research.google/pubs/shared/",
        doi="10.5555/shared",
        published_date=date(2026, 8, 20),
        date_source=DateSource.OFFICIAL,
        source=PaperSource.GOOGLE_RESEARCH,
        source_rank=1,
    )
    enricher = CandidateEnricher(
        ArxivFixtureClient(),
        OpenAlexFixtureClient(),  # type: ignore[arg-type]
    )
    result = enricher.enrich([official, hf])
    merged = merge_candidates(list(result.candidates))
    assert len(merged) == 1
    assert merged[0].sources == {
        PaperSource.HUGGINGFACE,
        PaperSource.GOOGLE_RESEARCH,
    }
    assert merged[0].candidate.published_date == date(2026, 8, 20)
    assert merged[0].candidate.date_source == DateSource.OFFICIAL
    assert merged[0].candidate.cited_by_count == 12
