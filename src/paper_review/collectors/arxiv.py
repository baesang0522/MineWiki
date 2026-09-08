"""Batched arXiv Atom metadata lookup and bounded fallback discovery."""

import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from paper_review.collectors.base import ParserError
from paper_review.config import MetadataSettings
from paper_review.http import CachedHttpClient
from paper_review.identifiers import normalize_arxiv_id, normalize_doi
from paper_review.models import DateSource, PaperCandidate, PaperSource
from paper_review.weeks import IsoWeekWindow

API_URL = "https://export.arxiv.org/api/query"
PARSER_VERSION = "arxiv-atom-v1"
_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = "{http://arxiv.org/schemas/atom}"


@dataclass(frozen=True)
class ArxivRecord:
    """Metadata fields used to enrich or create a candidate."""

    arxiv_id: str
    title: str
    authors: tuple[str, ...]
    summary: str
    published_at: datetime
    doi: str | None


@dataclass(frozen=True)
class ArxivResult:
    """Parsed records and whether every request came from cache."""

    records: tuple[ArxivRecord, ...]
    cache_used: bool


def parse_arxiv_atom(xml: str) -> list[ArxivRecord]:
    """Parse official Atom entries and reject malformed response XML."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ParserError("arXiv Atom XML 파싱 실패") from exc
    records: list[ArxivRecord] = []
    for entry in root.findall(f"{_ATOM}entry"):
        id_text = entry.findtext(f"{_ATOM}id", "")
        arxiv_id = normalize_arxiv_id(id_text)
        title = " ".join(entry.findtext(f"{_ATOM}title", "").split())
        published_text = entry.findtext(f"{_ATOM}published", "")
        if not arxiv_id or not title or not published_text:
            raise ParserError("arXiv Atom entry 필수 필드 누락")
        try:
            published_at = datetime.fromisoformat(published_text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ParserError(f"arXiv published 날짜 오류: {arxiv_id}") from exc
        if published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=UTC)
        authors = tuple(
            name
            for author in entry.findall(f"{_ATOM}author")
            if (name := " ".join(author.findtext(f"{_ATOM}name", "").split()))
        )
        doi = normalize_doi(entry.findtext(f"{_ARXIV}doi"))
        records.append(
            ArxivRecord(
                arxiv_id=arxiv_id,
                title=title,
                authors=authors,
                summary=" ".join(entry.findtext(f"{_ATOM}summary", "").split()),
                published_at=published_at,
                doi=doi,
            )
        )
    return records


class ArxivMetadataClient:
    """Batch arXiv IDs, cache Atom responses, and respect inter-request spacing."""

    def __init__(
        self,
        settings: MetadataSettings,
        http: CachedHttpClient,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.http = http
        self.sleep = sleep

    def fetch_by_ids(self, arxiv_ids: list[str]) -> ArxivResult:
        """Fetch normalized IDs in deterministic batches instead of one request each."""
        normalized = sorted({item for value in arxiv_ids if (item := normalize_arxiv_id(value))})
        records: list[ArxivRecord] = []
        cache_hits: list[bool] = []
        chunks = [
            normalized[index : index + self.settings.arxiv_batch_size]
            for index in range(0, len(normalized), self.settings.arxiv_batch_size)
        ]
        for index, chunk in enumerate(chunks):
            response = self.http.get(
                source=PaperSource.ARXIV.value,
                url=API_URL,
                params={"id_list": ",".join(chunk), "max_results": str(len(chunk))},
                expected_content_types=("application/atom+xml", "application/xml", "text/xml"),
                suffix="xml",
                parser_version=PARSER_VERSION,
            )
            cache_hits.append(response.cache_hit)
            records.extend(parse_arxiv_atom(response.text()))
            if not response.cache_hit and index < len(chunks) - 1:
                self.sleep(3.0)
        return ArxivResult(tuple(records), bool(cache_hits) and all(cache_hits))

    def fallback(self, window: IsoWeekWindow) -> ArxivResult:
        """Discover recent subject-filtered papers only as a quota fallback pool."""
        start = window.start.strftime("%Y%m%d0000")
        end = window.end.strftime("%Y%m%d2359")
        query = f"(cat:cs.CL OR cat:cs.AI OR cat:cs.LG) AND submittedDate:[{start} TO {end}]"
        response = self.http.get(
            source=PaperSource.ARXIV.value,
            url=API_URL,
            params={
                "search_query": query,
                "start": "0",
                "max_results": str(self.settings.arxiv_fallback_limit),
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            },
            expected_content_types=("application/atom+xml", "application/xml", "text/xml"),
            suffix="xml",
            parser_version=PARSER_VERSION,
        )
        return ArxivResult(tuple(parse_arxiv_atom(response.text())), response.cache_hit)

    @staticmethod
    def to_candidates(result: ArxivResult) -> list[PaperCandidate]:
        """Convert fallback metadata to deterministic common candidates."""
        return [
            PaperCandidate(
                title=record.title,
                source_url=f"https://arxiv.org/abs/{record.arxiv_id}",
                doi=record.doi,
                arxiv_id=record.arxiv_id,
                abstract=record.summary,
                authors=list(record.authors),
                published_date=record.published_at.date(),
                date_source=DateSource.ARXIV_SUBMITTED,
                source=PaperSource.ARXIV,
                source_rank=rank,
                source_published_at=record.published_at,
                one_sentence_summary="Phase 1 메타데이터 프리뷰(미분석)",
            )
            for rank, record in enumerate(result.records, start=1)
        ]
