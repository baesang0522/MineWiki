"""Collector for the official Google Research Publications HTML pages."""

from dataclasses import dataclass
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from paper_review.collectors.base import CollectionResult, ParserError
from paper_review.collectors.html_parsing import (
    heading_section_text,
    meta_values,
    parse_exact_date,
    publication_identifiers,
)
from paper_review.config import GoogleResearchSettings
from paper_review.http import CachedHttpClient
from paper_review.models import DateSource, PaperCandidate, PaperSource
from paper_review.weeks import IsoWeekWindow

BASE_URL = "https://research.google/pubs/"
PARSER_VERSION = "google-research-v2"


@dataclass(frozen=True)
class GoogleResearchLink:
    """One publication detail link found in the official filtered list."""

    title: str
    url: str


def parse_google_research_list(html: str) -> list[GoogleResearchLink]:
    """Parse server-rendered publication row cards and fail on layout drift."""
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select("div.row-card")
    if not rows:
        raise ParserError("Google Research 목록 row-card를 찾지 못했습니다")
    results: list[GoogleResearchLink] = []
    for row in rows:
        anchor = row.select_one("a.row-card__heading[href]")
        if anchor is None:
            continue
        href = anchor.get("href")
        title = anchor.get_text(" ", strip=True)
        if isinstance(href, str) and title:
            results.append(GoogleResearchLink(title, urljoin(BASE_URL, href)))
    if not results:
        raise ParserError("Google Research 목록에 유효한 상세 링크가 없습니다")
    return results


def parse_google_research_detail(
    html: str, url: str, source_rank: int, official_filter: str
) -> PaperCandidate:
    """Convert one official publication detail page to a common candidate."""
    soup = BeautifulSoup(html, "html.parser")
    titles = meta_values(soup, "citation_title")
    heading = soup.select_one("h1")
    title = titles[0] if titles else (heading.get_text(" ", strip=True) if heading else "")
    if not title:
        raise ParserError(f"Google Research 상세 제목 누락: {url}")
    raw_dates = meta_values(soup, "citation_publication_date")
    published_date = parse_exact_date(raw_dates[0] if raw_dates else None)
    descriptions = meta_values(soup, "description")
    abstract = heading_section_text(soup, "Abstract") or (descriptions[0] if descriptions else "")
    doi, arxiv_id, external_url = publication_identifiers(soup)
    areas = sorted(
        {
            anchor.get_text(" ", strip=True)
            for anchor in soup.select('a[href*="research-area"], a[href*="category="]')
            if anchor.get_text(" ", strip=True)
        }
    )
    return PaperCandidate(
        title=title,
        source_url=url,
        doi=doi,
        arxiv_id=arxiv_id,
        abstract=abstract,
        authors=meta_values(soup, "citation_author"),
        published_date=published_date,
        date_source=DateSource.OFFICIAL if published_date else None,
        source=PaperSource.GOOGLE_RESEARCH,
        source_rank=source_rank,
        project_url=external_url,
        research_areas=sorted({official_filter, *areas}),
        one_sentence_summary="Phase 1 메타데이터 프리뷰(미분석)",
    )


class GoogleResearchCollector:
    """Collect official NLP/Language-filtered lists and their detail metadata."""

    source = PaperSource.GOOGLE_RESEARCH

    def __init__(self, settings: GoogleResearchSettings, http: CachedHttpClient) -> None:
        self.settings = settings
        self.http = http

    def collect(self, window: IsoWeekWindow) -> CollectionResult:
        """Collect bounded filter pages; exact-date filtering happens after enrichment."""
        del window  # Google pages often expose only a year; enrichment supplies exact dates.
        candidates: list[PaperCandidate] = []
        cache_hits: list[bool] = []
        filters = [
            *(("category", value) for value in sorted(set(self.settings.categories))),
            *(("team", value) for value in sorted(set(self.settings.teams))),
        ]
        for parameter, official_filter in filters:
            seen_urls: set[str] = set()
            for page in range(1, self.settings.max_pages + 1):
                response = self.http.get(
                    source=PaperSource.GOOGLE_RESEARCH.value,
                    url=BASE_URL,
                    params={
                        parameter: official_filter,
                        "sort": "-publication__year",
                        "page": str(page),
                    },
                    expected_content_types=("text/html",),
                    suffix="html",
                    parser_version=PARSER_VERSION,
                    use_cache=False,  # Publication listings change between weekly runs.
                )
                cache_hits.append(response.cache_hit)
                links = parse_google_research_list(response.text())
                new_links = [item for item in links if item.url not in seen_urls]
                if not new_links:
                    break
                for item in new_links:
                    seen_urls.add(item.url)
                    detail = self.http.get(
                        source=PaperSource.GOOGLE_RESEARCH.value,
                        url=item.url,
                        expected_content_types=("text/html",),
                        suffix="html",
                        parser_version=PARSER_VERSION,
                    )
                    cache_hits.append(detail.cache_hit)
                    candidates.append(
                        parse_google_research_detail(
                            detail.text(), item.url, len(candidates) + 1, official_filter
                        )
                    )
                if len(links) < 15:
                    break
        return CollectionResult(
            source=PaperSource.GOOGLE_RESEARCH,
            candidates=tuple(candidates),
            cache_used=bool(cache_hits) and all(cache_hits),
        )
