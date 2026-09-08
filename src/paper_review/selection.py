"""Deterministic multi-source candidate merging and quota selection."""

from dataclasses import dataclass
from datetime import date

from paper_review.identifiers import (
    IdentifierSets,
    normalized_identifiers,
    preferred_identifier,
)
from paper_review.models import (
    DateSource,
    PaperCandidate,
    PaperSource,
    ProcessedCatalog,
    SourceDiscovery,
)
from paper_review.weeks import IsoWeekWindow, parse_iso_week

SOURCE_PRIORITY = {
    PaperSource.HUGGINGFACE: 0,
    PaperSource.GOOGLE_RESEARCH: 1,
    PaperSource.GOOGLE_DEEPMIND: 2,
    PaperSource.ARXIV: 3,
}
_DATE_SOURCE_PRIORITY = {
    DateSource.OFFICIAL: 0,
    DateSource.ARXIV_SUBMITTED: 1,
    DateSource.DOI_ONLINE: 2,
}


@dataclass(frozen=True)
class MergedCandidate:
    """One paper plus every identifier found across its transitive duplicates."""

    candidate: PaperCandidate
    dois: frozenset[str]
    arxiv_ids: frozenset[str]
    urls: frozenset[str]

    @property
    def stable_identifier(self) -> str:
        """Return the preferred stable ID of the merged representative."""
        return preferred_identifier(
            doi=self.candidate.doi,
            arxiv_id=self.candidate.arxiv_id,
            url=self.candidate.source_url,
        )

    @property
    def sources(self) -> frozenset[PaperSource]:
        """Return every source preserved in discovery metadata."""
        return frozenset(item.source for item in self.candidate.discovered_from)


@dataclass(frozen=True)
class SelectionOutcome:
    """Selected merged papers, allocation sources, and source statistics."""

    selected: tuple[MergedCandidate, ...]
    selected_sources: tuple[PaperSource, ...]
    source_candidate_counts: dict[PaperSource, int]
    source_selection_counts: dict[PaperSource, int]


class _UnionFind:
    """Minimal disjoint-set implementation for transitive identifier matches."""

    def __init__(self, size: int) -> None:
        self.parents = list(range(size))

    def find(self, item: int) -> int:
        """Return a node's canonical root with path compression."""
        while self.parents[item] != item:
            self.parents[item] = self.parents[self.parents[item]]
            item = self.parents[item]
        return item

    def union(self, left: int, right: int) -> None:
        """Join two components using the lower root for deterministic output."""
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            low, high = sorted((left_root, right_root))
            self.parents[high] = low


def build_identifier_sets(catalog: ProcessedCatalog) -> IdentifierSets:
    """Build DOI, arXiv, and canonical URL sets in one catalog pass."""
    dois: set[str] = set()
    arxiv_ids: set[str] = set()
    urls: set[str] = set()
    for item in catalog.items:
        item_dois, item_arxiv_ids, item_urls = normalized_identifiers(
            doi=item.doi, arxiv_id=item.arxiv_id, url=item.source_url
        )
        dois.update(item_dois)
        arxiv_ids.update(item_arxiv_ids)
        urls.update(item_urls)
    return IdentifierSets(frozenset(dois), frozenset(arxiv_ids), frozenset(urls))


def filter_candidates_for_window(
    candidates: list[PaperCandidate], window: IsoWeekWindow
) -> list[PaperCandidate]:
    """Keep only candidates with an exact, sourced date inside the window."""
    return [
        candidate
        for candidate in candidates
        if candidate.published_date is not None
        and candidate.date_source is not None
        and window.start <= candidate.published_date <= window.end
    ]


def _candidate_seed_key(candidate: PaperCandidate) -> tuple[object, ...]:
    return (
        preferred_identifier(
            doi=candidate.doi, arxiv_id=candidate.arxiv_id, url=candidate.source_url
        ),
        SOURCE_PRIORITY[candidate.source],
        candidate.source_rank or candidate.trending_rank or 10**9,
        candidate.title,
        candidate.source_url,
    )


def _candidate_identifier_keys(candidate: PaperCandidate) -> tuple[str, ...]:
    dois, arxiv_ids, urls = normalized_identifiers(
        doi=candidate.doi, arxiv_id=candidate.arxiv_id, url=candidate.source_url
    )
    values = [
        *(f"doi:{value}" for value in dois),
        *(f"arxiv:{value}" for value in arxiv_ids),
        *(f"url:{value}" for value in urls),
    ]
    return tuple(sorted(values))


def merge_candidates(candidates: list[PaperCandidate]) -> list[MergedCandidate]:
    """Merge direct and transitive duplicates while preserving all discoveries."""
    ordered = sorted(candidates, key=_candidate_seed_key)
    union_find = _UnionFind(len(ordered))
    owners: dict[str, int] = {}
    for index, candidate in enumerate(ordered):
        for identifier in _candidate_identifier_keys(candidate):
            if identifier in owners:
                union_find.union(index, owners[identifier])
            else:
                owners[identifier] = index

    components: dict[int, list[PaperCandidate]] = {}
    for index, candidate in enumerate(ordered):
        components.setdefault(union_find.find(index), []).append(candidate)

    merged = [_merge_component(component) for component in components.values()]
    return sorted(merged, key=lambda item: item.stable_identifier)


def _merge_component(component: list[PaperCandidate]) -> MergedCandidate:
    dois: set[str] = set()
    arxiv_ids: set[str] = set()
    urls: set[str] = set()
    discoveries: dict[tuple[object, ...], SourceDiscovery] = {}
    appeared_weeks: set[str] = set()
    authors: set[str] = set()

    for item in component:
        item_dois, item_arxiv_ids, item_urls = normalized_identifiers(
            doi=item.doi, arxiv_id=item.arxiv_id, url=item.source_url
        )
        dois.update(item_dois)
        arxiv_ids.update(item_arxiv_ids)
        urls.update(item_urls)
        appeared_weeks.update(item.appeared_weeks)
        authors.update(item.authors)
        for discovery in item.discovered_from:
            key = (
                discovery.source,
                discovery.source_rank,
                discovery.appeared_week,
                discovery.source_url,
                discovery.doi,
                discovery.arxiv_id,
            )
            discoveries[key] = discovery
            if discovery.source == PaperSource.HUGGINGFACE and discovery.appeared_week:
                appeared_weeks.add(discovery.appeared_week)

    dated = [item for item in component if item.published_date is not None and item.date_source]
    metadata = min(
        dated or component,
        key=lambda item: (
            _DATE_SOURCE_PRIORITY[item.date_source] if item.date_source else 99,
            item.published_date or date.max,
            _candidate_seed_key(item),
        ),
    )
    source = min((item.source for item in component), key=SOURCE_PRIORITY.__getitem__)
    source_discoveries = [item for item in discoveries.values() if item.source == source]
    source_rank = min(
        (item.source_rank for item in source_discoveries if item.source_rank is not None),
        default=None,
    )
    hf_ranks = [
        item.source_rank
        for item in discoveries.values()
        if item.source == PaperSource.HUGGINGFACE and item.source_rank is not None
    ]
    normalized_discoveries = sorted(
        discoveries.values(),
        key=lambda item: (
            SOURCE_PRIORITY[item.source],
            -(parse_iso_week(item.appeared_week).toordinal() if item.appeared_week else 0),
            item.source_rank or 10**9,
        ),
    )
    merged_candidate = PaperCandidate(
        title=metadata.title,
        source_url=min(urls),
        doi=min(dois) if dois else None,
        arxiv_id=min(arxiv_ids) if arxiv_ids else None,
        abstract=metadata.abstract,
        authors=sorted(authors),
        published_date=metadata.published_date,
        date_source=metadata.date_source,
        source=source,
        source_rank=source_rank,
        trending_rank=min(hf_ranks) if hf_ranks else None,
        appeared_weeks=sorted(appeared_weeks),
        discovered_from=normalized_discoveries,
        project_url=metadata.project_url,
        research_areas=sorted({value for item in component for value in item.research_areas}),
        tags=sorted({value for item in component for value in item.tags}),
        source_published_at=metadata.source_published_at,
        openalex_id=next((item.openalex_id for item in component if item.openalex_id), None),
        cited_by_count=next(
            (item.cited_by_count for item in component if item.cited_by_count is not None), None
        ),
        primary_location=next(
            (item.primary_location for item in component if item.primary_location), None
        ),
        open_access_url=next(
            (item.open_access_url for item in component if item.open_access_url), None
        ),
        metadata_retrieved_at=next(
            (item.metadata_retrieved_at for item in component if item.metadata_retrieved_at), None
        ),
        one_sentence_summary=metadata.one_sentence_summary,
    )
    return MergedCandidate(
        candidate=merged_candidate,
        dois=frozenset(dois),
        arxiv_ids=frozenset(arxiv_ids),
        urls=frozenset(urls),
    )


def _overlaps(left: MergedCandidate, right: IdentifierSets) -> bool:
    return bool(
        left.dois & right.dois or left.arxiv_ids & right.arxiv_ids or left.urls & right.urls
    )


def _source_rank(item: MergedCandidate, source: PaperSource) -> int:
    return min(
        (
            discovery.source_rank
            for discovery in item.candidate.discovered_from
            if discovery.source == source and discovery.source_rank is not None
        ),
        default=10**9,
    )


def _source_sort_key(item: MergedCandidate, source: PaperSource) -> tuple[object, ...]:
    if source == PaperSource.HUGGINGFACE:
        weeks = [
            discovery.appeared_week
            for discovery in item.candidate.discovered_from
            if discovery.source == source and discovery.appeared_week
        ]
        most_recent = max((parse_iso_week(week).toordinal() for week in weeks), default=0)
        return (_source_rank(item, source), -most_recent, item.stable_identifier)
    published = item.candidate.published_date
    return (
        -(published.toordinal() if published else 0),
        _source_rank(item, source),
        item.stable_identifier,
    )


def _backfill_sort_key(item: MergedCandidate) -> tuple[object, ...]:
    source = min(item.sources, key=SOURCE_PRIORITY.__getitem__)
    published = item.candidate.published_date
    return (
        -(published.toordinal() if published else 0),
        SOURCE_PRIORITY[source],
        _source_rank(item, source),
        item.stable_identifier,
    )


def select_with_quotas(
    candidates: list[PaperCandidate],
    processed: IdentifierSets,
    limit: int,
    quotas: dict[PaperSource, int],
) -> SelectionOutcome:
    """Merge candidates, apply source quotas, then fill remaining slots deterministically."""
    merged = merge_candidates(candidates)
    candidate_counts = {
        source: sum(source in item.sources for item in merged) for source in PaperSource
    }
    eligible = [item for item in merged if not _overlaps(item, processed)]
    selected: list[MergedCandidate] = []
    selected_sources: list[PaperSource] = []
    selected_ids = IdentifierSets(frozenset(), frozenset(), frozenset())

    def add(item: MergedCandidate, selected_from: PaperSource) -> bool:
        nonlocal selected_ids
        if item in selected or _overlaps(item, selected_ids) or len(selected) >= limit:
            return False
        selected.append(item)
        selected_sources.append(selected_from)
        selected_ids = IdentifierSets(
            selected_ids.dois | item.dois,
            selected_ids.arxiv_ids | item.arxiv_ids,
            selected_ids.urls | item.urls,
        )
        return True

    quota_sources = (
        PaperSource.HUGGINGFACE,
        PaperSource.GOOGLE_RESEARCH,
        PaperSource.GOOGLE_DEEPMIND,
    )
    for source in quota_sources:
        if quotas.get(source, 0) == 0:
            continue
        source_items = sorted(
            (item for item in eligible if source in item.sources),
            key=lambda item: _source_sort_key(item, source),
        )
        filled = 0
        for item in source_items:
            if add(item, source):
                filled += 1
            if filled >= quotas.get(source, 0) or len(selected) >= limit:
                break

    for item in sorted(eligible, key=_backfill_sort_key):
        if len(selected) >= limit:
            break
        source = min(item.sources, key=SOURCE_PRIORITY.__getitem__)
        add(item, source)

    selection_counts = {source: selected_sources.count(source) for source in PaperSource}
    return SelectionOutcome(
        selected=tuple(selected),
        selected_sources=tuple(selected_sources),
        source_candidate_counts=candidate_counts,
        source_selection_counts=selection_counts,
    )


def select_candidates(
    candidates: list[PaperCandidate], processed: IdentifierSets, limit: int
) -> list[PaperCandidate]:
    """Compatibility helper that selects from a single Hugging Face quota."""
    outcome = select_with_quotas(
        candidates,
        processed,
        limit,
        {PaperSource.HUGGINGFACE: limit},
    )
    return [item.candidate for item in outcome.selected]
