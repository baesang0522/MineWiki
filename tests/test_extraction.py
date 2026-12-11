import io
import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject

from paper_review.config import ExtractionSettings, load_settings
from paper_review.extraction_pipeline import run_extraction
from paper_review.extractors.documents import DocumentProcessor, ExtractionResult
from paper_review.extractors.parsing import (
    ExtractionError,
    parse_arxiv_html,
    parse_markdown,
    parse_pdf,
    validate_quality,
)
from paper_review.http import RetrievedResponse
from paper_review.llm.batching import build_section_batches
from paper_review.models import DateSource, DocumentSectionType, PaperCandidate, PaperSource
from paper_review.pipeline import PipelineResult
from paper_review.storage.document_store import DocumentStore, stable_path_slug
from paper_review.storage.http_cache import HttpCacheMetadata

PROJECT_ROOT = Path(__file__).parents[1]
FIXTURES = Path(__file__).parent / "fixtures/documents"


def raw(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def make_pdf(page_count: int = 1) -> bytes:
    writer = PdfWriter()
    for number in range(page_count):
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
        stream = StreamObject()
        text = (
            f"Introduction page {number + 1} with method experiments results and "
            "sufficient extracted text for location validation. " * 4
        )
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def candidate(index: int = 1, title: str = "Fixture Paper") -> PaperCandidate:
    return PaperCandidate(
        title=title,
        source_url=f"https://arxiv.org/abs/2608.{index:05d}",
        arxiv_id=f"2608.{index:05d}",
        published_date=date(2026, 8, 20),
        date_source=DateSource.ARXIV_SUBMITTED,
        source=PaperSource.HUGGINGFACE,
        source_rank=index,
        appeared_weeks=["2026-W34"],
    )


def test_markdown_and_html_preserve_sections_locations_and_references() -> None:
    markdown = parse_markdown(
        "arxiv:fixture", "Fixture Paper", "https://example.org", raw("paper.md")
    )
    validate_quality(markdown, 100)
    assert [item.section_type for item in markdown.sections][:4] == [
        DocumentSectionType.ABSTRACT,
        DocumentSectionType.INTRODUCTION,
        DocumentSectionType.BACKGROUND,
        DocumentSectionType.METHOD,
    ]
    assert markdown.sections[2].heading_level == 3 and markdown.sections[2].is_subsection
    assert all(item.line_start and item.line_end for item in markdown.sections)
    assert markdown.reference_dois == ["10.5555/reference"]
    assert markdown.reference_arxiv_ids == ["2501.12345"]

    html = parse_arxiv_html(
        "arxiv:fixture", "Fixture Paper", "https://example.org", raw("paper.html")
    )
    validate_quality(html, 100)
    assert any(item.anchor == "S2.SS1" for item in html.sections)
    assert html.reference_dois == ["10.5555/reference"]


@pytest.mark.parametrize("source", ["markdown", "html"])
def test_named_appendix_and_children_are_excluded_from_default_batches(source: str) -> None:
    long_code = "x" * 25_000
    if source == "markdown":
        document = parse_markdown(
            "arxiv:fixture",
            "Fixture",
            "https://example.org",
            f"## Method\nBody\n## Appendix C Programs\nCode\n### C.1 Method\n{long_code}"
            "\n## References\nReference entry.".encode(),
        )
    else:
        document = parse_arxiv_html(
            "arxiv:fixture",
            "Fixture",
            "https://example.org",
            f"<article><section><h2>Method</h2><p>Body</p></section>"
            f"<section><h2>Appendix C Programs</h2><p>Code</p>"
            f"<section><h3>C.1 Method</h3><p>{long_code}</p></section></section>"
            "<section><h2>References</h2><p>Reference entry.</p></section></article>".encode(),
        )
    assert [section.section_type for section in document.sections] == [
        DocumentSectionType.METHOD,
        DocumentSectionType.APPENDIX,
        DocumentSectionType.APPENDIX,
        DocumentSectionType.REFERENCES,
    ]
    batches = build_section_batches(document, 24_000, 6_000, 0)
    assert [chunk.section_order for batch in batches for chunk in batch.chunks] == [0, 3]


def test_incomplete_and_challenge_html_are_rejected() -> None:
    incomplete = parse_arxiv_html(
        "arxiv:short", "Short", "https://example.org", raw("abstract_only.html")
    )
    with pytest.raises(ExtractionError):
        validate_quality(incomplete, 100)
    with pytest.raises(ExtractionError, match="challenge"):
        parse_arxiv_html("arxiv:blocked", "Blocked", "https://example.org", raw("challenge.html"))


def test_styled_document_title_does_not_duplicate_entire_article() -> None:
    body = b"""<article><h1 class="ltx_title_document"><span>Show</span>-Harness</h1>
<section><h2>Abstract</h2><p>Summary.</p></section>
<section><h2>Method</h2><p>Unique method text.</p></section></article>"""
    document = parse_arxiv_html("arxiv:fixture", "Show-Harness", "https://example.org", body)
    assert [section.title for section in document.sections] == ["Abstract", "Method"]
    assert sum(section.text.count("Unique method text.") for section in document.sections) == 1


def test_pdf_magic_page_locations_and_page_limit() -> None:
    document = parse_pdf(
        "arxiv:pdf", "PDF", "https://example.org/paper.pdf", make_pdf(), max_pages=2
    )
    validate_quality(document, 100)
    assert document.page_count == 1
    assert document.sections[0].page_start == document.sections[0].page_end == 1
    with pytest.raises(ExtractionError, match="magic"):
        parse_pdf("arxiv:bad", "Bad", "https://example.org", b"not pdf", 2)
    with pytest.raises(ExtractionError, match="page limit"):
        parse_pdf("arxiv:long", "Long", "https://example.org", make_pdf(2), 1)


class FakeHf:
    def __init__(self, value: str | Exception) -> None:
        self.value = value
        self.calls = 0

    def read_paper(self, id: str) -> str:
        del id
        self.calls += 1
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class FakeHttp:
    def __init__(self, values: list[RetrievedResponse | Exception]) -> None:
        self.values = values
        self.calls = 0

    def get(self, **kwargs: object) -> RetrievedResponse:
        del kwargs
        value = self.values[self.calls]
        self.calls += 1
        if isinstance(value, Exception):
            raise value
        return value


def retrieved(body: bytes, content_type: str) -> RetrievedResponse:
    return RetrievedResponse(
        body,
        HttpCacheMetadata(
            request_url="https://arxiv.org/source",
            status=200,
            retrieved_at="2026-08-30T00:00:00Z",
            content_type=content_type,
            parser_version="source-v1",
        ),
        False,
    )


def processor(tmp_path: Path, hf: FakeHf, http: FakeHttp) -> DocumentProcessor:
    return DocumentProcessor(
        ExtractionSettings(min_body_characters=100),
        http,  # type: ignore[arg-type]
        DocumentStore(tmp_path, Path(".local/sources")),
        hf,
        retries=0,
        sleep=lambda _: None,
    )


def test_source_fallback_order_and_document_cache(tmp_path: Path) -> None:
    hf = FakeHf(raw("paper.md").decode())
    http = FakeHttp([])
    extractor = processor(tmp_path, hf, http)
    first = extractor.extract(candidate())
    second = extractor.extract(candidate())
    assert first.document.source.value == "huggingface_markdown"
    assert second.cache_used and hf.calls == 1 and http.calls == 0
    manifest = json.loads((Path(first.document_path).parent / "manifest.json").read_text())
    assert manifest["source_sha256"] == first.document.source_sha256
    assert stable_path_slug("../../unsafe").find("/") == -1
    document_path = Path(first.document_path)
    stale = json.loads(document_path.read_text())
    stale["parser_version"] = "old-parser"
    document_path.write_text(json.dumps(stale))
    reparsed = extractor.extract(candidate())
    assert reparsed.document.parser_version != "old-parser" and hf.calls == 1

    html_processor = processor(
        tmp_path / "html",
        FakeHf(RuntimeError("missing")),
        FakeHttp([retrieved(raw("paper.html"), "text/html")]),
    )
    html = html_processor.extract(candidate(2))
    assert html.document.source.value == "arxiv_html"
    assert html.failed_sources[0].startswith("huggingface_markdown")

    pdf_processor = processor(
        tmp_path / "pdf",
        FakeHf(RuntimeError("missing")),
        FakeHttp([RuntimeError("html missing"), retrieved(make_pdf(), "application/pdf")]),
    )
    pdf = pdf_processor.extract(candidate(3))
    assert pdf.document.source.value == "arxiv_pdf"
    assert len(pdf.failed_sources) == 2


class ReplacementProcessor:
    def extract(self, item: PaperCandidate) -> ExtractionResult:
        if item.source_rank == 1:
            raise ExtractionError("all sources failed")
        document = parse_markdown(
            f"arxiv:{item.arxiv_id}", item.title, item.source_url, raw("paper.md")
        )
        return ExtractionResult(document, ".local/sources/fixture/document.json", False, ())


def test_pipeline_replaces_failed_candidate_and_escapes_html(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "src/paper_review/rendering").mkdir(parents=True)
    shutil.copy(PROJECT_ROOT / "config/settings.yaml", tmp_path / "config/settings.yaml")
    shutil.copytree(
        PROJECT_ROOT / "src/paper_review/rendering/templates",
        tmp_path / "src/paper_review/rendering/templates",
    )
    catalog = tmp_path / "data/processed_items.json"
    catalog.write_text('{"items": []}\n')
    before = catalog.read_bytes()
    candidates = tuple(candidate(index, f"Paper <unsafe> {index}") for index in range(1, 7))

    def fake_preview(*args: object, **kwargs: object) -> PipelineResult:
        del args, kwargs
        return PipelineResult(Path("preview"), Path("run"), 5, (), (), True, candidates)

    monkeypatch.setattr("paper_review.extraction_pipeline.run_preview", fake_preview)
    settings = load_settings(tmp_path / "config/settings.yaml")
    result = run_extraction(tmp_path, settings, "2026-W35", 5, 4, processor=ReplacementProcessor())
    assert result.complete and result.selected_count == 5
    assert catalog.read_bytes() == before
    html = result.index_path.read_text()
    assert "&lt;unsafe&gt;" in html
    run = json.loads(result.run_path.read_text())
    assert len(run["failures"]) == 1
    assert run["successful"][-1]["replacement_order"] == 1
