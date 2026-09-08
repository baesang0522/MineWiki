"""Collector interface shared by fixture and future network implementations."""

from dataclasses import dataclass, field
from typing import Protocol

from paper_review.models import PaperCandidate, PaperSource


class CollectorError(RuntimeError):
    """Raised when a source cannot be fetched or parsed safely."""


class ParserError(CollectorError):
    """Raised when a source page no longer satisfies its parser contract."""


@dataclass(frozen=True)
class CollectionResult:
    """Candidates and diagnostics returned by one source collector."""

    source: PaperSource
    candidates: tuple[PaperCandidate, ...]
    cache_used: bool
    exclusion_reasons: dict[str, int] = field(default_factory=dict)


class CandidateCollector(Protocol):
    """Return ranked candidates without deciding their relevance."""

    def collect(self) -> list[PaperCandidate]:
        """Collect candidates in source-provided ranking order."""
        ...
