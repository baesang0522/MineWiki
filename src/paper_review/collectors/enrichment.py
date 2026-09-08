"""Metadata enrichment kept separate from discovery, merging, and selection."""

from dataclasses import dataclass

from paper_review.collectors.arxiv import ArxivMetadataClient
from paper_review.collectors.openalex import OpenAlexMetadataClient
from paper_review.identifiers import normalize_arxiv_id, normalize_doi
from paper_review.models import DateSource, PaperCandidate


@dataclass(frozen=True)
class EnrichmentResult:
    """Enriched candidates plus metadata-source cache provenance."""

    candidates: tuple[PaperCandidate, ...]
    arxiv_cache_used: bool
    openalex_cache_used: bool


class CandidateEnricher:
    """Batch-fill missing identifiers, dates, abstracts, and OpenAlex fields."""

    def __init__(self, arxiv: ArxivMetadataClient, openalex: OpenAlexMetadataClient) -> None:
        self.arxiv = arxiv
        self.openalex = openalex

    def enrich(self, candidates: list[PaperCandidate]) -> EnrichmentResult:
        """Apply official date priority without changing source ranking metadata."""
        arxiv_enriched, arxiv_cache_used = self.enrich_arxiv(candidates)
        enriched, openalex_cache_used = self.enrich_openalex(arxiv_enriched)
        return EnrichmentResult(
            candidates=tuple(enriched),
            arxiv_cache_used=arxiv_cache_used,
            openalex_cache_used=openalex_cache_used,
        )

    def enrich_arxiv(self, candidates: list[PaperCandidate]) -> tuple[list[PaperCandidate], bool]:
        """Batch-enrich arXiv-backed fields while preserving official exact dates."""
        arxiv_result = self.arxiv.fetch_by_ids(
            [item.arxiv_id for item in candidates if item.arxiv_id]
        )
        arxiv_by_id = {item.arxiv_id: item for item in arxiv_result.records}
        arxiv_enriched: list[PaperCandidate] = []
        for candidate in candidates:
            arxiv_record = arxiv_by_id.get(normalize_arxiv_id(candidate.arxiv_id) or "")
            updates: dict[str, object] = {}
            if arxiv_record:
                if candidate.doi is None and arxiv_record.doi:
                    updates["doi"] = arxiv_record.doi
                if not candidate.abstract:
                    updates["abstract"] = arxiv_record.summary
                if not candidate.authors:
                    updates["authors"] = list(arxiv_record.authors)
                if candidate.published_date is None:
                    updates["published_date"] = arxiv_record.published_at.date()
                    updates["date_source"] = DateSource.ARXIV_SUBMITTED
                    updates["source_published_at"] = arxiv_record.published_at
            arxiv_enriched.append(_validated_update(candidate, updates))
        return arxiv_enriched, arxiv_result.cache_used

    def enrich_openalex(
        self, candidates: list[PaperCandidate]
    ) -> tuple[list[PaperCandidate], bool]:
        """Batch-attach OpenAlex metadata without using citation counts for ranking."""
        openalex_result = self.openalex.fetch_by_dois([item.doi for item in candidates if item.doi])
        enriched: list[PaperCandidate] = []
        for candidate in candidates:
            openalex_record = openalex_result.records.get(normalize_doi(candidate.doi) or "")
            updates: dict[str, object] = {}
            if openalex_record:
                updates.update(
                    {
                        "openalex_id": openalex_record.openalex_id,
                        "cited_by_count": openalex_record.cited_by_count,
                        "primary_location": openalex_record.primary_location,
                        "open_access_url": openalex_record.open_access_url,
                        "metadata_retrieved_at": openalex_record.retrieved_at,
                    }
                )
                if candidate.published_date is None and openalex_record.publication_date:
                    updates["published_date"] = openalex_record.publication_date
                    updates["date_source"] = DateSource.DOI_ONLINE
            enriched.append(_validated_update(candidate, updates))
        return enriched, openalex_result.cache_used


def _validated_update(candidate: PaperCandidate, updates: dict[str, object]) -> PaperCandidate:
    payload = candidate.model_dump()
    payload.update(updates)
    return PaperCandidate.model_validate(payload)
