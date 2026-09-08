"""Deterministic, location-preserving section batching for Phase 3."""

from dataclasses import dataclass

from paper_review.models import DocumentSection, DocumentSectionType, PaperDocument

BATCHING_VERSION = "section-batches-v1"


class BatchingError(ValueError):
    """Raised when a section cannot be split without losing paragraph provenance."""


@dataclass(frozen=True)
class SectionChunk:
    """Whole section or paragraph-bound fragment with original section identity."""

    section_order: int
    section_title: str
    section_type: DocumentSectionType
    chunk_index: int
    text: str
    line_start: int | None
    line_end: int | None
    page_start: int | None
    page_end: int | None

    @property
    def characters(self) -> int:
        """Return the actual model-input text size for accounting."""
        return len(self.text)


@dataclass(frozen=True)
class SectionBatch:
    """Ordered chunks submitted in one independent section-analysis call."""

    index: int
    chunks: tuple[SectionChunk, ...]

    @property
    def characters(self) -> int:
        """Return aggregate source characters in this batch."""
        return sum(chunk.characters for chunk in self.chunks)


def _truncate_at_paragraph(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
    kept: list[str] = []
    size = 0
    for paragraph in paragraphs:
        added = len(paragraph) + (2 if kept else 0)
        if size + added > limit:
            break
        kept.append(paragraph)
        size += added
    return "\n\n".join(kept)


def _truncate_references(text: str, limit: int) -> str:
    """Bound flattened reference lists at an entry-like sentence boundary."""
    truncated = _truncate_at_paragraph(text, limit)
    if truncated or not text or limit == 0:
        return truncated
    boundary = text.rfind(". ", max(0, limit // 2), limit)
    return text[: boundary + 1 if boundary >= 0 else limit].strip()


def _section_chunks(section: DocumentSection, limit: int) -> list[SectionChunk]:
    text = section.text.strip()
    if len(text) <= limit:
        parts = [text]
    else:
        paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
        if any(len(part) > limit for part in paragraphs):
            raise BatchingError(
                f"section {section.order} has a paragraph larger than the batch limit"
            )
        parts = []
        current: list[str] = []
        current_size = 0
        for paragraph in paragraphs:
            added = len(paragraph) + (2 if current else 0)
            if current and current_size + added > limit:
                parts.append("\n\n".join(current))
                current = []
                current_size = 0
                added = len(paragraph)
            current.append(paragraph)
            current_size += added
        if current:
            parts.append("\n\n".join(current))
    return [
        SectionChunk(
            section_order=section.order,
            section_title=section.title,
            section_type=section.section_type,
            chunk_index=index,
            text=part,
            line_start=section.line_start,
            line_end=section.line_end,
            page_start=section.page_start,
            page_end=section.page_end,
        )
        for index, part in enumerate(parts)
    ]


def build_section_batches(
    document: PaperDocument,
    character_limit: int,
    reference_limit: int,
    appendix_limit: int,
) -> tuple[SectionBatch, ...]:
    """Build stable priority batches while isolating references and bounding appendices."""
    sections: list[DocumentSection] = []
    for section in document.sections:
        text = section.text
        if section.section_type == DocumentSectionType.REFERENCES:
            text = _truncate_references(text, reference_limit)
        elif section.section_type == DocumentSectionType.APPENDIX:
            text = _truncate_at_paragraph(text, appendix_limit)
        if text.strip():
            sections.append(section.model_copy(update={"text": text}))
    # Preserve the paper's narrative order. References alone move to the end so they are
    # isolated from summary batches and cannot crowd out the core sections.
    sections.sort(
        key=lambda item: (item.section_type == DocumentSectionType.REFERENCES, item.order)
    )

    groups: list[list[SectionChunk]] = []
    current: list[SectionChunk] = []
    current_size = 0
    current_kind: DocumentSectionType | None = None
    for section in sections:
        for chunk in _section_chunks(section, character_limit):
            isolated = chunk.section_type == DocumentSectionType.REFERENCES
            if current and (
                current_size + chunk.characters > character_limit
                or isolated
                or current_kind == DocumentSectionType.REFERENCES
            ):
                groups.append(current)
                current = []
                current_size = 0
            current.append(chunk)
            current_size += chunk.characters
            current_kind = chunk.section_type
            if isolated:
                groups.append(current)
                current = []
                current_size = 0
                current_kind = None
    if current:
        groups.append(current)
    return tuple(SectionBatch(index, tuple(chunks)) for index, chunks in enumerate(groups))


def source_character_count(batches: tuple[SectionBatch, ...]) -> int:
    """Return source characters included in model calls for pre-call estimates."""
    return sum(batch.characters for batch in batches)
