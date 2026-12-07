"""Collector for official Google DeepMind publication list and detail pages."""

import json
from dataclasses import dataclass
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from paper_review.collectors.base import CollectionResult, ParserError
from paper_review.collectors.html_parsing import (
    heading_section_text,
    meta_values,
    parse_exact_date,
    publication_identifiers,
)
from paper_review.config import GoogleDeepMindSettings
from paper_review.http import CachedHttpClient
from paper_review.identifiers import normalize_arxiv_id, normalize_doi
from paper_review.models import DateSource, PaperCandidate, PaperSource
from paper_review.weeks import IsoWeekWindow

BASE_URL = "https://deepmind.google/research/publications/"
PARSER_VERSION = "google-deepmind-v2"


@dataclass(frozen=True)
class DeepMindPublicationLink:
    """One dated detail link from the official publication listing."""

    title: str
    url: str
    published_date: date


def parse_deepmind_list(html: str) -> list[DeepMindPublicationLink]:
    """Parse dated list-group entries and fail explicitly on structure drift."""
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select("li.list-group__item")
    if not rows:
        raise ParserError("Google DeepMind 목록 list-group 항목을 찾지 못했습니다")
    results: list[DeepMindPublicationLink] = []
    for row in rows:
        anchor = row.select_one("a.list-group__link[href]")
        date_node = row.select_one(".list-group__date")
        title_node = row.select_one(".list-group__description")
        if anchor is None or date_node is None or title_node is None:
            continue
        href = anchor.get("href")
        published_date = parse_exact_date(date_node.get_text(" ", strip=True))
        title = title_node.get_text(" ", strip=True)
        if isinstance(href, str) and published_date and title:
            results.append(DeepMindPublicationLink(title, urljoin(BASE_URL, href), published_date))
    if not results:
        raise ParserError("Google DeepMind 목록에 정확한 날짜의 상세 링크가 없습니다")
    return results


def parse_deepmind_detail(
    html: str, item: DeepMindPublicationLink, source_rank: int
) -> PaperCandidate:
    """Convert a DeepMind detail page while retaining only official tag labels."""
    soup = BeautifulSoup(html, "html.parser")
    structured = _scholarly_article(soup)
    titles = meta_values(soup, "citation_title")
    heading = soup.select_one("h1")
    structured_title = structured.get("headline") or structured.get("name")
    title = (
        structured_title
        if isinstance(structured_title, str) and structured_title
        else titles[0]
        if titles
        else heading.get_text(" ", strip=True)
        if heading
        else item.title
    )
    structured_abstract = structured.get("abstract")
    abstract = (
        structured_abstract
        if isinstance(structured_abstract, str)
        else heading_section_text(soup, "Abstract")
    )
    doi, arxiv_id, external_url = publication_identifiers(soup)
    same_as = structured.get("sameAs")
    encoding = structured.get("encoding")
    structured_url = (
        encoding.get("contentUrl")
        if isinstance(encoding, dict) and isinstance(encoding.get("contentUrl"), str)
        else same_as
        if isinstance(same_as, str)
        else None
    )
    if structured_url:
        doi = normalize_doi(structured_url) or doi
        arxiv_id = normalize_arxiv_id(structured_url) or arxiv_id
        external_url = structured_url
    structured_date = structured.get("datePublished")
    published_date = (
        parse_exact_date(str(structured_date).split("T", maxsplit=1)[0])
        if structured_date
        else None
    ) or item.published_date
    raw_authors = structured.get("author")
    structured_authors = (
        [
            author["name"]
            for author in raw_authors
            if isinstance(author, dict) and isinstance(author.get("name"), str)
        ]
        if isinstance(raw_authors, list)
        else []
    )
    tags = sorted(
        {
            anchor.get_text(" ", strip=True)
            for anchor in soup.select(
                ".publication-tags a, .tags a, [class*='publication'][class*='tag'] a"
            )
            if anchor.get_text(" ", strip=True)
        }
    )
    return PaperCandidate(
        title=title,
        source_url=item.url,
        doi=doi,
        arxiv_id=arxiv_id,
        abstract=abstract,
        authors=structured_authors or meta_values(soup, "citation_author"),
        published_date=published_date,
        date_source=DateSource.OFFICIAL,
        source=PaperSource.GOOGLE_DEEPMIND,
        source_rank=source_rank,
        project_url=external_url,
        tags=tags,
        one_sentence_summary="Phase 1 메타데이터 프리뷰(미분석)",
    )


def _scholarly_article(soup: BeautifulSoup) -> dict[str, object]:
    """Return the first official JSON-LD ScholarlyArticle object."""
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            payload = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        values = payload if isinstance(payload, list) else [payload]
        for value in values:
            if isinstance(value, dict) and value.get("@type") == "ScholarlyArticle":
                return value
    return {}


class GoogleDeepMindCollector:
    """Collect all exactly dated DeepMind pages and preserve optional tags."""

    source = PaperSource.GOOGLE_DEEPMIND

    def __init__(self, settings: GoogleDeepMindSettings, http: CachedHttpClient) -> None:
        self.settings = settings
        self.http = http

    def collect(self, window: IsoWeekWindow) -> CollectionResult:
        """Page backward until the window start, fetching details only in range."""
        candidates: list[PaperCandidate] = []
        cache_hits: list[bool] = []
        for page in range(1, self.settings.max_pages + 1):
            url = BASE_URL if page == 1 else urljoin(BASE_URL, f"page/{page}/")
            response = self.http.get(
                source=PaperSource.GOOGLE_DEEPMIND.value,
                url=url,
                expected_content_types=("text/html",),
                suffix="html",
                parser_version=PARSER_VERSION,
                use_cache=False,  # Publication listings change between weekly runs.
            )
            cache_hits.append(response.cache_hit)
            links = parse_deepmind_list(response.text())
            for item in links:
                if not window.start <= item.published_date <= window.end:
                    continue
                detail = self.http.get(
                    source=PaperSource.GOOGLE_DEEPMIND.value,
                    url=item.url,
                    expected_content_types=("text/html",),
                    suffix="html",
                    parser_version=PARSER_VERSION,
                )
                cache_hits.append(detail.cache_hit)
                candidate = parse_deepmind_detail(detail.text(), item, len(candidates) + 1)
                candidates.append(candidate)
            if min(item.published_date for item in links) < window.start:
                break
        return CollectionResult(
            source=PaperSource.GOOGLE_DEEPMIND,
            candidates=tuple(candidates),
            cache_used=bool(cache_hits) and all(cache_hits),
            exclusion_reasons={},
        )
