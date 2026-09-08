"""Document extractor interface reserved for Phase 2."""

from typing import Protocol

from paper_review.models import DocumentSection, PaperCandidate


class DocumentExtractor(Protocol):
    """Extract ordered, location-preserving sections from one selected paper."""

    def extract(self, candidate: PaperCandidate) -> list[DocumentSection]:
        """Return validated document sections or raise on incomplete extraction."""
        ...
