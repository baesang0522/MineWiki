"""Deterministic Markdown, arXiv HTML, and PDF section extraction."""

import io
import re
from datetime import UTC, datetime

from bs4 import BeautifulSoup, Tag
from pypdf import PdfReader

from paper_review.models import (
    DocumentSection,
    DocumentSectionType,
    DocumentSource,
    PaperDocument,
)

PARSER_VERSION = "document-sections-v4"
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s<>\]\[\)\(]+", re.I)
_ARXIV = re.compile(r"(?:arXiv:\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})", re.I)
_ALIASES: tuple[tuple[DocumentSectionType, tuple[str, ...]], ...] = (
    (DocumentSectionType.ABSTRACT, ("abstract",)),
    (DocumentSectionType.INTRODUCTION, ("introduction", "intro")),
    (DocumentSectionType.RELATED_WORK, ("related work", "related works", "prior work")),
    (DocumentSectionType.BACKGROUND, ("background", "preliminaries")),
    (DocumentSectionType.METHOD, ("method", "methods", "methodology", "approach", "model")),
    (DocumentSectionType.EXPERIMENTS, ("experiment", "experiments", "experimental setup")),
    (DocumentSectionType.RESULTS, ("results", "evaluation")),
    (DocumentSectionType.DISCUSSION, ("discussion",)),
    (DocumentSectionType.LIMITATIONS, ("limitations", "limitation")),
    (DocumentSectionType.CONCLUSION, ("conclusion", "conclusions")),
    (DocumentSectionType.REFERENCES, ("references", "bibliography")),
    (DocumentSectionType.APPENDIX, ("appendix", "appendices")),
)


class ExtractionError(RuntimeError):
    """Raised when a source is invalid or fails minimum full-text quality."""


def normalize_section_type(title: str) -> DocumentSectionType:
    """Map an original heading through a fixed alias dictionary."""
    normalized = (
        re.sub(
            r"^\s*(?:(?:\d+(?:\.\d+)*)|(?:[IVXivx]+)|(?:[A-Z]))[.):-]*\s+",
            "",
            title,
        )
        .strip()
        .casefold()
    )
    if re.match(r"^appendi(?:x|ces)(?:\s|:|$)", normalized):
        return DocumentSectionType.APPENDIX
    for section_type, aliases in _ALIASES:
        if normalized in aliases or any(normalized.startswith(f"{alias}:") for alias in aliases):
            return section_type
    return DocumentSectionType.OTHER


def parse_markdown(stable_id: str, title: str, source_url: str, body: bytes) -> PaperDocument:
    """Extract Markdown headings with exact one-based source line ranges."""
    text = body.decode("utf-8")
    lines = text.splitlines()
    headings = [
        (index + 1, len(match.group(1)), match.group(2).strip())
        for index, line in enumerate(lines)
        if (match := _HEADING.match(line))
    ]
    sections: list[DocumentSection] = []
    for position, (line_no, level, heading) in enumerate(headings):
        if position == 0 and level == 1 and heading.casefold() == title.casefold():
            continue
        end = headings[position + 1][0] - 1 if position + 1 < len(headings) else len(lines)
        section_text = "\n".join(lines[line_no:end]).strip()
        sections.append(
            DocumentSection(
                title=heading,
                section_type=normalize_section_type(heading),
                heading_level=level,
                order=len(sections),
                line_start=line_no,
                line_end=end,
                is_subsection=level > 2,
                text=section_text,
            )
        )
    return _document(
        stable_id, title, DocumentSource.HUGGINGFACE_MARKDOWN, source_url, body, sections
    )


def parse_arxiv_html(stable_id: str, title: str, source_url: str, body: bytes) -> PaperDocument:
    """Extract arXiv article sections while removing executable/navigation content."""
    text = body.decode("utf-8")
    lowered = text[:20_000].casefold()
    if any(
        value in lowered for value in ("captcha", "cloudflare", "access denied", "challenge-form")
    ):
        raise ExtractionError("arXiv challenge/error HTML")
    soup = BeautifulSoup(text, "html.parser")
    for unwanted in soup.select("script, style, nav, header, footer, form"):
        unwanted.decompose()
    article = soup.select_one("article") or soup.select_one(".ltx_document")
    if not isinstance(article, Tag):
        raise ExtractionError("arXiv article container missing")
    heading_nodes = article.find_all(re.compile(r"^h[1-6]$"))
    sections: list[DocumentSection] = []
    source_lines = text.splitlines()
    for heading_index, heading in enumerate(heading_nodes):
        original = heading.get_text(" ", strip=True)
        if not original:
            continue
        level = int(heading.name[1])
        if level == 1 and (
            original.casefold() == title.casefold()
            or "ltx_title_document" in (heading.get("class") or ())
        ):
            continue
        container = heading.find_parent("section")
        if isinstance(container, Tag):
            clone = BeautifulSoup(str(container), "html.parser")
            for nested in clone.select("section section"):
                nested.decompose()
            section_text = clone.get_text(" ", strip=True)
        else:
            section_text = heading.parent.get_text(" ", strip=True) if heading.parent else ""
        anchor = heading.get("id") or (container.get("id") if isinstance(container, Tag) else None)
        line_start = heading.sourceline or 1
        next_line = (
            heading_nodes[heading_index + 1].sourceline
            if heading_index + 1 < len(heading_nodes)
            else None
        )
        line_end = max(line_start, (next_line - 1) if next_line else len(source_lines))
        sections.append(
            DocumentSection(
                title=original,
                section_type=normalize_section_type(original),
                heading_level=level,
                order=len(sections),
                anchor=str(anchor) if anchor else None,
                line_start=line_start,
                line_end=line_end,
                is_subsection=level > 2,
                text=section_text,
            )
        )
    return _document(
        stable_id,
        title,
        DocumentSource.ARXIV_HTML,
        source_url,
        body,
        sections,
        ["수식·표 구조는 텍스트와 대체 텍스트 중심으로 보존됩니다."],
    )


def parse_pdf(
    stable_id: str,
    title: str,
    source_url: str,
    body: bytes,
    max_pages: int,
) -> PaperDocument:
    """Extract page-positioned PDF text, rejecting invalid or scan-like files."""
    if not body.startswith(b"%PDF-"):
        raise ExtractionError("PDF magic bytes missing")
    try:
        reader = PdfReader(io.BytesIO(body))
    except Exception as exc:
        raise ExtractionError(f"PDF damaged: {exc}") from exc
    if reader.is_encrypted:
        raise ExtractionError("encrypted PDF unsupported")
    if len(reader.pages) > max_pages:
        raise ExtractionError(f"PDF page limit exceeded: {len(reader.pages)}")
    sections: list[DocumentSection] = []
    for page_number, page in enumerate(reader.pages, start=1):
        page_text = (page.extract_text() or "").strip()
        if page_text:
            first_line = next((line.strip() for line in page_text.splitlines() if line.strip()), "")
            sections.append(
                DocumentSection(
                    title=first_line[:160] or f"Page {page_number}",
                    section_type=normalize_section_type(first_line),
                    heading_level=1,
                    order=len(sections),
                    page_start=page_number,
                    page_end=page_number,
                    text=page_text,
                )
            )
    return _document(
        stable_id,
        title,
        DocumentSource.ARXIV_PDF,
        source_url,
        body,
        sections,
        ["PDF 다단 편집의 읽기 순서는 완벽하지 않을 수 있습니다."],
        len(reader.pages),
    )


def validate_quality(document: PaperDocument, min_characters: int) -> None:
    """Reject abstract-only and provenance-poor extraction results."""
    if document.body_characters < min_characters:
        raise ExtractionError(
            f"body too short: {document.body_characters} < {min_characters} characters"
        )
    substantive = [
        section
        for section in document.sections
        if section.section_type
        not in {DocumentSectionType.ABSTRACT, DocumentSectionType.REFERENCES}
        and section.text.strip()
    ]
    if not substantive:
        raise ExtractionError("abstract-only document")
    if not all(
        (section.line_start and section.line_end) or (section.page_start and section.page_end)
        for section in document.sections
    ):
        raise ExtractionError("section location provenance missing")


def _document(
    stable_id: str,
    title: str,
    source: DocumentSource,
    source_url: str,
    body: bytes,
    sections: list[DocumentSection],
    warnings: list[str] | None = None,
    page_count: int | None = None,
) -> PaperDocument:
    import hashlib

    appendix_level: int | None = None
    for section in sections:
        if section.section_type == DocumentSectionType.APPENDIX:
            appendix_level = section.heading_level
        elif appendix_level is not None:
            if section.heading_level > appendix_level:
                section.section_type = DocumentSectionType.APPENDIX
            else:
                appendix_level = None
    text = "\n".join(section.text for section in sections)
    return PaperDocument(
        stable_id=stable_id,
        title=title,
        source=source,
        source_url=source_url,
        source_sha256=hashlib.sha256(body).hexdigest(),
        extracted_at=datetime.now(UTC),
        parser_name=f"{source.value}_parser",
        parser_version=PARSER_VERSION,
        sections=sections,
        reference_dois=sorted({item.rstrip(".,;)").lower() for item in _DOI.findall(text)}),
        reference_arxiv_ids=sorted(set(_ARXIV.findall(text))),
        warnings=warnings or [],
        page_count=page_count,
        body_characters=len(text),
    )
