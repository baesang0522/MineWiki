"""Phase 2 candidate replacement, document extraction, and diagnostics."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from paper_review.config import AppSettings
from paper_review.extractors.documents import DocumentProcessor, ExtractionResult
from paper_review.http import CachedHttpClient
from paper_review.identifiers import preferred_identifier
from paper_review.models import (
    ExtractedPaperRecord,
    ExtractionFailureRecord,
    ExtractionRunRecord,
    PaperCandidate,
)
from paper_review.pipeline import PreviewDependencies, run_preview
from paper_review.rendering.extraction import ExtractionRenderer
from paper_review.resources import templates as template_directory
from paper_review.storage.document_store import DocumentStore
from paper_review.storage.http_cache import HttpResponseCache
from paper_review.storage.json_store import atomic_write_model, resolve_in_workspace
from paper_review.weeks import build_week_window


class PaperProcessor(Protocol):
    """Injectable single-paper extraction boundary."""

    def extract(self, candidate: PaperCandidate) -> ExtractionResult:
        """Return a valid document or raise a diagnostic error."""
        ...


@dataclass(frozen=True)
class ExtractionPipelineResult:
    """CLI-facing Phase 2 paths and outcome."""

    index_path: Path
    run_path: Path
    selected_count: int
    complete: bool


def run_extraction(
    root: Path,
    settings: AppSettings,
    week: str,
    limit: int,
    window_weeks: int,
    preview_dependencies: PreviewDependencies | None = None,
    processor: PaperProcessor | None = None,
) -> ExtractionPipelineResult:
    """Extract full text, replacing failures with the next deterministic candidate."""
    started_at = datetime.now(UTC)
    preview = run_preview(
        root,
        settings,
        week,
        limit,
        window_weeks,
        dependencies=preview_dependencies,
    )
    extraction_settings = settings.collectors.extraction
    if processor is None:
        cache = HttpResponseCache(resolve_in_workspace(root, settings.paths.http_cache))
        http = CachedHttpClient(settings.http, cache)
        processor = DocumentProcessor(
            extraction_settings,
            http,
            DocumentStore(root, settings.paths.document_cache),
            retries=settings.http.retries,
        )
    successes: list[ExtractedPaperRecord] = []
    failures: list[ExtractionFailureRecord] = []
    replacement_order = 0
    for attempt_order, candidate in enumerate(
        preview.candidates[: extraction_settings.max_attempts], start=1
    ):
        if len(successes) >= limit:
            break
        try:
            result = processor.extract(candidate)
        except Exception as exc:
            failures.append(
                ExtractionFailureRecord(
                    attempt_order=attempt_order,
                    stable_id=preferred_identifier(
                        doi=candidate.doi,
                        arxiv_id=candidate.arxiv_id,
                        url=candidate.source_url,
                    ),
                    title=candidate.title,
                    error=str(exc),
                )
            )
            continue
        original_rank = attempt_order if attempt_order <= limit else None
        if original_rank is None:
            replacement_order += 1
        successes.append(
            ExtractedPaperRecord(
                attempt_order=attempt_order,
                original_selection_rank=original_rank,
                replacement_order=replacement_order if original_rank is None else None,
                candidate=candidate,
                document=result.document,
                document_path=str(
                    resolve_in_workspace(root, Path(result.document_path)).relative_to(root)
                ),
                cache_used=result.cache_used,
                failed_sources=list(result.failed_sources),
            )
        )
    window = build_week_window(week, window_weeks)
    record = ExtractionRunRecord(
        reference_week=window.reference_week,
        window_start=window.start,
        window_end=window.end,
        window_weeks=list(window.weeks),
        started_at=started_at,
        completed_at=datetime.now(UTC),
        requested_count=limit,
        max_attempts=extraction_settings.max_attempts,
        successful=successes,
        failures=failures,
        complete=len(successes) == limit,
    )
    run_path = resolve_in_workspace(
        root, settings.paths.runs / "extraction" / f"{window.reference_week}.json"
    )
    atomic_write_model(run_path, record)
    report_directory = resolve_in_workspace(
        root, settings.paths.reports / "extraction" / window.reference_week
    )
    index_path = ExtractionRenderer(
        template_directory(root, settings.paths.templates),
        extraction_settings.preview_characters_per_section,
    ).render(record, report_directory)
    return ExtractionPipelineResult(index_path, run_path, len(successes), record.complete)
