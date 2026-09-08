"""Small helpers shared by official Google publication page parsers."""

import re
from datetime import date, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from paper_review.identifiers import normalize_arxiv_id, normalize_doi

_DATE_FORMATS = ("%Y-%m-%d", "%B %d, %Y", "%d %B %Y", "%b %d, %Y", "%d %b %Y")


def parse_exact_date(value: str | None) -> date | None:
    """Parse a day-level English/ISO date and deliberately reject year-only values."""
    if not value:
        return None
    normalized = " ".join(value.replace("\xa0", " ").split())
    for date_format in _DATE_FORMATS:
        try:
            return (
                date.fromisoformat(normalized)
                if date_format == "%Y-%m-%d"
                else datetime.strptime(normalized, date_format).date()
            )
        except ValueError:
            continue
    return None


def meta_values(soup: BeautifulSoup, name: str) -> list[str]:
    """Return non-empty values from repeated named meta tags."""
    values: list[str] = []
    for item in soup.select(f'meta[name="{name}"]'):
        value = item.get("content")
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
    return values


def heading_section_text(soup: BeautifulSoup, heading_name: str) -> str:
    """Return text following a matching section heading, or an empty string."""
    heading = soup.find(
        ["h2", "h3", "h4"], string=re.compile(rf"^\s*{re.escape(heading_name)}\s*$", re.I)
    )
    if not isinstance(heading, Tag):
        return ""
    sibling = heading.find_next_sibling()
    if isinstance(sibling, Tag):
        return sibling.get_text(" ", strip=True)
    parent = heading.parent
    return parent.get_text(" ", strip=True) if isinstance(parent, Tag) else ""


def publication_identifiers(soup: BeautifulSoup) -> tuple[str | None, str | None, str | None]:
    """Extract the first normalized DOI, arXiv ID, and external publication URL."""
    doi: str | None = None
    arxiv_id: str | None = None
    external_url: str | None = None
    for anchor in soup.select("a[href]"):
        raw_href = anchor.get("href")
        if not isinstance(raw_href, str):
            continue
        href = urljoin("https://example.invalid/", raw_href)
        if doi is None:
            doi = normalize_doi(raw_href)
        if arxiv_id is None:
            arxiv_id = normalize_arxiv_id(raw_href)
        if external_url is None and (
            "arxiv.org/" in href or "doi.org/" in href or raw_href.lower().endswith(".pdf")
        ):
            external_url = href
    return doi, arxiv_id, external_url
