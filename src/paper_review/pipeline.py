"""Offline fixture and Phase 1 metadata-preview pipeline orchestration."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

import httpx
from huggingface_hub import set_client_factory

from paper_review.collectors.arxiv import ArxivMetadataClient
from paper_review.collectors.base import CollectionResult
from paper_review.collectors.enrichment import CandidateEnricher
from paper_review.collectors.fixture import FixtureCollector
from paper_review.collectors.google_deepmind import GoogleDeepMindCollector
from paper_review.collectors.google_research import GoogleResearchCollector
from paper_review.collectors.huggingface import HuggingFaceCollector
from paper_review.collectors.openalex import OpenAlexMetadataClient
from paper_review.config import AppSettings
from paper_review.http import CachedHttpClient
from paper_review.models import (
    PaperCandidate,
    PaperSource,
    ProcessedCatalog,
    RunRecord,
    RunStage,
    RunStageStatus,
    SelectedPaperRecord,
    SourceRunStatus,
    WeeklyDigest,
)
from paper_review.rendering.html import HtmlRenderer
from paper_review.resources import templates as template_directory
from paper_review.selection import (
    SelectionOutcome,
    build_identifier_sets,
    filter_candidates_for_window,
    merge_candidates,
    select_with_quotas,
)
from paper_review.storage.http_cache import HttpResponseCache
from paper_review.storage.json_store import atomic_write_model, load_model, resolve_in_workspace
from paper_review.weeks import IsoWeekWindow, build_week_window


class PipelineError(RuntimeError):
    """Raised when a pipeline cannot safely produce an output."""


class WindowCollector(Protocol):
    """Source collector operating over an exact ISO-week window."""

    source: PaperSource

    def collect(self, window: IsoWeekWindow) -> CollectionResult:
        """Return source candidates and diagnostics."""
        ...


@dataclass(frozen=True)
class PipelineResult:
    """Useful output paths and deterministic selections from one run."""

    index_path: Path
    run_path: Path
    selected_count: int
    selected_titles: tuple[str, ...]
    selected_sources: tuple[PaperSource, ...]
    complete: bool = True
    candidates: tuple[PaperCandidate, ...] = ()


DryRunResult = PipelineResult


@dataclass(frozen=True)
class PreviewDependencies:
    """Injectable remote boundaries for network-free pipeline tests."""

    collectors: tuple[WindowCollector, ...]
    arxiv: ArxivMetadataClient
    openalex: OpenAlexMetadataClient


def _run_record(
    *,
    window: IsoWeekWindow,
    mode: Literal["dry-run", "preview", "live"],
    started_at: datetime,
    completed_at: datetime,
    stages: list[RunStage],
    outcome: SelectionOutcome | None = None,
    source_statuses: list[SourceRunStatus] | None = None,
    exclusion_reasons: dict[str, int] | None = None,
) -> RunRecord:
    selected = outcome.selected if outcome else ()
    selected_sources = outcome.selected_sources if outcome else ()
    selected_papers = [
        SelectedPaperRecord(
            identifier=item.stable_identifier,
            selected_from=selected_from,
            discovered_from=sorted(item.sources, key=lambda source: source.value),
        )
        for item, selected_from in zip(selected, selected_sources, strict=True)
    ]
    return RunRecord(
        week=window.reference_week,
        reference_week=window.reference_week,
        window_start=window.start,
        window_end=window.end,
        window_weeks=list(window.weeks),
        mode=mode,
        started_at=started_at,
        completed_at=completed_at,
        selected_identifiers=[item.stable_identifier for item in selected],
        source_candidate_counts=outcome.source_candidate_counts if outcome else {},
        source_selection_counts=outcome.source_selection_counts if outcome else {},
        selected_papers=selected_papers,
        source_statuses=source_statuses or [],
        exclusion_reasons=exclusion_reasons or {},
        stages=stages,
    )


def _validate_limit(settings: AppSettings, limit: int) -> None:
    quota_total = sum(settings.source_quotas.as_dict().values())
    if limit < quota_total:
        raise PipelineError(
            f"limit({limit})은 source_quotas 합계({quota_total}) 이상이어야 합니다. "
            "--limit을 늘리거나 config/settings.yaml의 할당량을 줄이세요."
        )


def run_dry_run(
    root: Path,
    settings: AppSettings,
    week: str,
    limit: int,
    window_weeks: int = 4,
) -> DryRunResult:
    """Run the isolated, local-fixture pipeline without touching live state."""
    _validate_limit(settings, limit)
    started_at = datetime.now(UTC)
    stages: list[RunStage] = []
    window = build_week_window(week, window_weeks)
    run_path = resolve_in_workspace(
        root, settings.paths.runs / "dry-run" / f"{window.reference_week}.json"
    )
    outcome: SelectionOutcome | None = None

    try:
        candidates_path = resolve_in_workspace(root, settings.paths.fixture_candidates)
        fixture_candidates = FixtureCollector(candidates_path).collect()
        candidates = filter_candidates_for_window(fixture_candidates, window)
        stages.append(RunStage(name="collect_fixture", status=RunStageStatus.SUCCEEDED))
        processed_path = resolve_in_workspace(root, settings.paths.fixture_processed_items)
        processed_catalog = load_model(processed_path, ProcessedCatalog)
        outcome = select_with_quotas(
            candidates,
            build_identifier_sets(processed_catalog),
            limit,
            settings.source_quotas.as_dict(),
        )
        if len(outcome.selected) < limit:
            raise PipelineError(
                f"중복 제외 후 후보가 부족합니다: 요청 {limit}건, 선택 {len(outcome.selected)}건"
            )
        stages.append(RunStage(name="select_candidates", status=RunStageStatus.SUCCEEDED))
        digest = _digest(window, outcome, "dry-run", [], {})
        report_directory = resolve_in_workspace(
            root, settings.paths.reports / "dry-run" / window.reference_week
        )
        index_path = HtmlRenderer(template_directory(root, settings.paths.templates)).render(
            digest, report_directory
        )
        stages.append(
            RunStage(
                name="render_html",
                status=RunStageStatus.SUCCEEDED,
                cache_path=str(index_path.relative_to(root.resolve())),
            )
        )
    except Exception as exc:
        stages.append(RunStage(name="dry_run", status=RunStageStatus.FAILED, error=str(exc)))
        atomic_write_model(
            run_path,
            _run_record(
                window=window,
                mode="dry-run",
                started_at=started_at,
                completed_at=datetime.now(UTC),
                stages=stages,
                outcome=outcome,
            ),
        )
        raise

    atomic_write_model(
        run_path,
        _run_record(
            window=window,
            mode="dry-run",
            started_at=started_at,
            completed_at=datetime.now(UTC),
            stages=stages,
            outcome=outcome,
        ),
    )
    return _result(index_path, run_path, outcome)


def _default_preview_dependencies(root: Path, settings: AppSettings) -> PreviewDependencies:
    cache = HttpResponseCache(resolve_in_workspace(root, settings.paths.http_cache))
    http = CachedHttpClient(settings.http, cache)
    metadata = settings.collectors.metadata
    timeout = httpx.Timeout(
        connect=settings.http.connect_timeout_seconds,
        read=settings.http.read_timeout_seconds,
        write=settings.http.read_timeout_seconds,
        pool=settings.http.connect_timeout_seconds,
    )
    set_client_factory(
        lambda: httpx.Client(
            follow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": settings.http.user_agent},
        )
    )
    return PreviewDependencies(
        collectors=(
            HuggingFaceCollector(
                settings.collectors.huggingface,
                cache,
                user_agent=settings.http.user_agent,
                retries=settings.http.retries,
            ),
            GoogleResearchCollector(settings.collectors.google_research, http),
            GoogleDeepMindCollector(settings.collectors.google_deepmind, http),
        ),
        arxiv=ArxivMetadataClient(metadata, http),
        openalex=OpenAlexMetadataClient(metadata, http),
    )


def run_preview(
    root: Path,
    settings: AppSettings,
    week: str,
    limit: int,
    window_weeks: int = 4,
    dependencies: PreviewDependencies | None = None,
) -> PipelineResult:
    """Collect and enrich real metadata, then write a non-analysis preview."""
    _validate_limit(settings, limit)
    started_at = datetime.now(UTC)
    window = build_week_window(week, window_weeks)
    run_path = resolve_in_workspace(
        root, settings.paths.runs / "preview" / f"{window.reference_week}.json"
    )
    report_directory = resolve_in_workspace(
        root, settings.paths.reports / "preview" / window.reference_week
    )
    deps = dependencies or _default_preview_dependencies(root, settings)
    statuses: list[SourceRunStatus] = []
    stages: list[RunStage] = []
    exclusions: dict[str, int] = {}
    candidates: list[PaperCandidate] = []

    for collector in deps.collectors:
        source_name = collector.source.value
        try:
            result = collector.collect(window)
            candidates.extend(result.candidates)
            for reason, count in result.exclusion_reasons.items():
                exclusions[f"{result.source.value}:{reason}"] = count
            statuses.append(
                SourceRunStatus(
                    source=result.source.value,
                    status=RunStageStatus.SUCCEEDED,
                    cache_used=result.cache_used,
                    candidate_count=len(result.candidates),
                    excluded_count=sum(result.exclusion_reasons.values()),
                )
            )
        except Exception as exc:
            statuses.append(
                SourceRunStatus(
                    source=source_name,
                    status=RunStageStatus.FAILED,
                    error=str(exc),
                )
            )
    stages.append(RunStage(name="collect_sources", status=RunStageStatus.SUCCEEDED))

    enricher = CandidateEnricher(deps.arxiv, deps.openalex)
    try:
        candidates, cache_used = enricher.enrich_arxiv(candidates)
        statuses.append(
            SourceRunStatus(
                source="arxiv_metadata",
                status=RunStageStatus.SUCCEEDED,
                cache_used=cache_used,
                candidate_count=len(candidates),
            )
        )
    except Exception as exc:
        statuses.append(
            SourceRunStatus(source="arxiv_metadata", status=RunStageStatus.FAILED, error=str(exc))
        )
    try:
        candidates, cache_used = enricher.enrich_openalex(candidates)
        statuses.append(
            SourceRunStatus(
                source="openalex",
                status=RunStageStatus.SUCCEEDED,
                cache_used=cache_used,
                candidate_count=len(candidates),
            )
        )
    except Exception as exc:
        statuses.append(
            SourceRunStatus(source="openalex", status=RunStageStatus.FAILED, error=str(exc))
        )
    stages.append(RunStage(name="enrich_metadata", status=RunStageStatus.SUCCEEDED))

    exact = filter_candidates_for_window(candidates, window)
    missing_date = sum(item.published_date is None for item in candidates)
    outside_window = len(candidates) - missing_date - len(exact)
    if missing_date:
        exclusions["missing_exact_date"] = missing_date
    if outside_window:
        exclusions["outside_window"] = outside_window

    processed = load_model(
        resolve_in_workspace(root, settings.paths.processed_items), ProcessedCatalog
    )
    identifiers = build_identifier_sets(processed)
    attempt_limit = max(limit, settings.collectors.extraction.max_attempts)
    outcome = select_with_quotas(exact, identifiers, limit, settings.source_quotas.as_dict())
    pool_outcome = select_with_quotas(
        exact, identifiers, attempt_limit, settings.source_quotas.as_dict()
    )
    if len(pool_outcome.selected) < attempt_limit:
        try:
            fallback_result = deps.arxiv.fallback(window)
            fallback = deps.arxiv.to_candidates(fallback_result)
            candidates.extend(fallback)
            statuses.append(
                SourceRunStatus(
                    source="arxiv_fallback",
                    status=RunStageStatus.SUCCEEDED,
                    cache_used=fallback_result.cache_used,
                    candidate_count=len(fallback),
                )
            )
            try:
                candidates, openalex_cache_used = enricher.enrich_openalex(candidates)
                statuses.append(
                    SourceRunStatus(
                        source="openalex_fallback",
                        status=RunStageStatus.SUCCEEDED,
                        cache_used=openalex_cache_used,
                        candidate_count=len(fallback),
                    )
                )
            except Exception as enrich_exc:
                statuses.append(
                    SourceRunStatus(
                        source="openalex_fallback",
                        status=RunStageStatus.FAILED,
                        error=str(enrich_exc),
                    )
                )
            exact = filter_candidates_for_window(candidates, window)
            outcome = select_with_quotas(
                exact, identifiers, limit, settings.source_quotas.as_dict()
            )
            pool_outcome = select_with_quotas(
                exact, identifiers, attempt_limit, settings.source_quotas.as_dict()
            )
        except Exception as exc:
            statuses.append(
                SourceRunStatus(
                    source="arxiv_fallback", status=RunStageStatus.FAILED, error=str(exc)
                )
            )

    exclusions["duplicates_merged"] = len(exact) - len(merge_candidates(exact))
    complete = len(outcome.selected) == limit
    stages.append(
        RunStage(
            name="select_candidates",
            status=RunStageStatus.SUCCEEDED if complete else RunStageStatus.FAILED,
            error=None
            if complete
            else f"요청 {limit}건 중 {len(outcome.selected)}건만 선정했습니다.",
        )
    )
    digest = _digest(window, outcome, "preview", statuses, exclusions)
    index_path = HtmlRenderer(template_directory(root, settings.paths.templates)).render(
        digest, report_directory
    )
    stages.append(RunStage(name="render_preview", status=RunStageStatus.SUCCEEDED))
    atomic_write_model(
        run_path,
        _run_record(
            window=window,
            mode="preview",
            started_at=started_at,
            completed_at=datetime.now(UTC),
            stages=stages,
            outcome=outcome,
            source_statuses=statuses,
            exclusion_reasons=exclusions,
        ),
    )
    return _result(
        index_path,
        run_path,
        outcome,
        complete,
        tuple(item.candidate for item in pool_outcome.selected),
    )


def _digest(
    window: IsoWeekWindow,
    outcome: SelectionOutcome,
    mode: Literal["dry-run", "preview"],
    statuses: list[SourceRunStatus],
    exclusions: dict[str, int],
) -> WeeklyDigest:
    selected_items = [item.candidate for item in outcome.selected]
    return WeeklyDigest(
        week=window.reference_week,
        window_start=window.start,
        window_end=window.end,
        window_weeks=list(window.weeks),
        source_candidate_counts=outcome.source_candidate_counts,
        source_selection_counts=outcome.source_selection_counts,
        selected_items=selected_items,
        selected_sources=list(outcome.selected_sources),
        reading_order=list(range(1, len(selected_items) + 1)),
        common_thread=(
            "아직 분석·번역되지 않은 Phase 1 후보 프리뷰입니다."
            if mode == "preview"
            else "4주·다중 소스 fixture의 병합, 할당, 보충 흐름을 검증했습니다."
        ),
        mode=mode,
        source_statuses=statuses,
        exclusion_reasons=exclusions,
        uncertainties=[status.error for status in statuses if status.error],
    )


def _result(
    index_path: Path,
    run_path: Path,
    outcome: SelectionOutcome,
    complete: bool = True,
    candidates: tuple[PaperCandidate, ...] | None = None,
) -> PipelineResult:
    return PipelineResult(
        index_path=index_path,
        run_path=run_path,
        selected_count=len(outcome.selected),
        selected_titles=tuple(item.candidate.title for item in outcome.selected),
        selected_sources=outcome.selected_sources,
        candidates=candidates or tuple(item.candidate for item in outcome.selected),
        complete=complete,
    )
