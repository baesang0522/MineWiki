"""Full-text acquisition with Hugging Face, arXiv HTML, then PDF fallback."""

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from huggingface_hub import HfApi

from paper_review.config import ExtractionSettings
from paper_review.extractors.parsing import (
    PARSER_VERSION,
    ExtractionError,
    parse_arxiv_html,
    parse_markdown,
    parse_pdf,
    validate_quality,
)
from paper_review.http import CachedHttpClient
from paper_review.identifiers import preferred_identifier
from paper_review.models import DocumentManifest, DocumentSource, PaperCandidate, PaperDocument
from paper_review.storage.document_store import DocumentStore


class PaperReader(Protocol):
    """Public Hugging Face paper-reading API boundary."""

    def read_paper(self, id: str) -> str:
        """Return a paper as Markdown."""
        ...


@dataclass(frozen=True)
class ExtractionResult:
    """One valid document and failed higher-priority source attempts."""

    document: PaperDocument
    document_path: str
    cache_used: bool
    failed_sources: tuple[str, ...]


class DocumentProcessor:
    """Acquire, validate, cache, and reparse one paper deterministically."""

    def __init__(
        self,
        settings: ExtractionSettings,
        http: CachedHttpClient,
        store: DocumentStore,
        hf: PaperReader | None = None,
        retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.http = http
        self.store = store
        self.hf = hf or HfApi(token=False)
        self.retries = retries
        self.sleep = sleep

    def extract(self, candidate: PaperCandidate) -> ExtractionResult:
        """Return the first source satisfying full-text quality requirements."""
        stable_id = preferred_identifier(
            doi=candidate.doi, arxiv_id=candidate.arxiv_id, url=candidate.source_url
        )
        cached = self.store.load(stable_id)
        if cached:
            manifest, raw, document = cached
            expected_url = self._source_url(candidate, manifest.source)
            if manifest.source_url != expected_url:
                cached = None
            elif (
                document
                and document.parser_version == PARSER_VERSION
                and document.source_sha256 == manifest.source_sha256
            ):
                return ExtractionResult(
                    document,
                    str(self.store.directory(stable_id) / "document.json"),
                    True,
                    (),
                )
            else:
                reparsed = self._parse(
                    stable_id, candidate.title, manifest.source, manifest.source_url, raw
                )
                validate_quality(reparsed, self.settings.min_body_characters)
                updated = manifest.model_copy(
                    update={
                        "parser_version": PARSER_VERSION,
                        "parser_name": reparsed.parser_name,
                        "extraction_warnings": reparsed.warnings,
                    }
                )
                path = self.store.save(updated, raw, reparsed)
                return ExtractionResult(reparsed, str(path), True, ())

        failures: list[str] = []
        if candidate.arxiv_id:
            try:
                raw = self._read_hf(candidate.arxiv_id).encode()
                return self._finish(
                    stable_id,
                    candidate.title,
                    DocumentSource.HUGGINGFACE_MARKDOWN,
                    f"https://huggingface.co/papers/{candidate.arxiv_id}",
                    raw,
                    "text/markdown; charset=utf-8",
                    200,
                    None,
                    None,
                    failures,
                )
            except Exception as exc:
                failures.append(f"huggingface_markdown: {exc}")
            try:
                response = self.http.get(
                    source="arxiv_document_html",
                    url=f"https://arxiv.org/html/{candidate.arxiv_id}",
                    expected_content_types=("text/html",),
                    suffix="html",
                    parser_version="arxiv-source-v1",
                    max_response_bytes=self.settings.max_document_bytes,
                )
                return self._finish(
                    stable_id,
                    candidate.title,
                    DocumentSource.ARXIV_HTML,
                    response.metadata.request_url,
                    response.body,
                    response.metadata.content_type,
                    response.metadata.status,
                    response.metadata.etag,
                    response.metadata.last_modified,
                    failures,
                )
            except Exception as exc:
                failures.append(f"arxiv_html: {exc}")
            try:
                response = self.http.get(
                    source="arxiv_document_pdf",
                    url=f"https://arxiv.org/pdf/{candidate.arxiv_id}",
                    expected_content_types=("application/pdf",),
                    suffix="pdf",
                    parser_version="arxiv-source-v1",
                    require_utf8=False,
                    max_response_bytes=self.settings.max_document_bytes,
                )
                return self._finish(
                    stable_id,
                    candidate.title,
                    DocumentSource.ARXIV_PDF,
                    response.metadata.request_url,
                    response.body,
                    response.metadata.content_type,
                    response.metadata.status,
                    response.metadata.etag,
                    response.metadata.last_modified,
                    failures,
                )
            except Exception as exc:
                failures.append(f"arxiv_pdf: {exc}")
        raise ExtractionError("; ".join(failures) or "candidate has no arXiv full-text source")

    @staticmethod
    def _source_url(candidate: PaperCandidate, source: DocumentSource) -> str:
        """Return the current canonical URL expected for a cached source kind."""
        if source == DocumentSource.HUGGINGFACE_MARKDOWN:
            return f"https://huggingface.co/papers/{candidate.arxiv_id}"
        if source == DocumentSource.ARXIV_HTML:
            return f"https://arxiv.org/html/{candidate.arxiv_id}"
        return f"https://arxiv.org/pdf/{candidate.arxiv_id}"

    def _read_hf(self, arxiv_id: str) -> str:
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                value = self.hf.read_paper(arxiv_id)
                if len(value.encode()) > self.settings.max_document_bytes:
                    raise ExtractionError("Hugging Face Markdown size limit exceeded")
                return value
            except Exception as exc:
                last_error = exc
                if attempt < self.retries:
                    self.sleep(min(0.5 * (2**attempt), 5.0))
        raise ExtractionError(f"Hugging Face Markdown request failed: {last_error}")

    def _finish(
        self,
        stable_id: str,
        title: str,
        source: DocumentSource,
        source_url: str,
        raw: bytes,
        content_type: str,
        status: int,
        etag: str | None,
        last_modified: str | None,
        failures: list[str],
    ) -> ExtractionResult:
        document = self._parse(stable_id, title, source, source_url, raw)
        validate_quality(document, self.settings.min_body_characters)
        manifest = DocumentManifest(
            stable_id=stable_id,
            source_url=source_url,
            source=source,
            retrieved_at=datetime.now(UTC),
            http_status=status,
            content_type=content_type,
            etag=etag,
            last_modified=last_modified,
            source_sha256=hashlib.sha256(raw).hexdigest(),
            source_bytes=len(raw),
            parser_name=document.parser_name,
            parser_version=document.parser_version,
            extraction_warnings=document.warnings,
        )
        path = self.store.save(manifest, raw, document)
        return ExtractionResult(document, str(path), False, tuple(failures))

    def _parse(
        self,
        stable_id: str,
        title: str,
        source: DocumentSource,
        source_url: str,
        raw: bytes,
    ) -> PaperDocument:
        if source == DocumentSource.HUGGINGFACE_MARKDOWN:
            return parse_markdown(stable_id, title, source_url, raw)
        if source == DocumentSource.ARXIV_HTML:
            return parse_arxiv_html(stable_id, title, source_url, raw)
        return parse_pdf(stable_id, title, source_url, raw, self.settings.max_pdf_pages)
