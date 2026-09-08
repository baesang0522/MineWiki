"""Deterministic normalization for paper identifiers and canonical URLs."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_DOI_VALUE = re.compile(r"^10\.\d{4,9}/\S+$", re.IGNORECASE)
_ARXIV_PREFIX = re.compile(r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", re.IGNORECASE)
_ARXIV_VALUE = re.compile(
    r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z-]+)?/\d{7})(?:v\d+)?$", re.IGNORECASE
)
_ARXIV_VERSION = re.compile(r"v\d+$", re.IGNORECASE)
_TRACKING_PARAMS = {"fbclid", "gclid"}


def normalize_doi(value: str | None) -> str | None:
    """Return a lowercase bare DOI, or ``None`` when the value is invalid."""
    if not value:
        return None
    normalized = _DOI_PREFIX.sub("", value.strip()).rstrip(".,;)").lower()
    return normalized if _DOI_VALUE.fullmatch(normalized) else None


def normalize_arxiv_id(value: str | None) -> str | None:
    """Return a lowercase arXiv identifier without URL, PDF suffix, or version."""
    if not value:
        return None
    normalized = _ARXIV_PREFIX.sub("", value.strip()).removesuffix(".pdf")
    if not _ARXIV_VALUE.fullmatch(normalized):
        return None
    return _ARXIV_VERSION.sub("", normalized).lower()


def normalize_url(value: str | None) -> str | None:
    """Return a stable HTTP(S) URL with tracking parameters and fragment removed."""
    if not value:
        return None
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.hostname:
        return None
    host = parts.hostname.lower()
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    query = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_PARAMS
    ]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((scheme, host, path, urlencode(sorted(query)), ""))


@dataclass(frozen=True)
class IdentifierSets:
    """In-memory identifier indexes loaded once from the processed catalog."""

    dois: frozenset[str]
    arxiv_ids: frozenset[str]
    urls: frozenset[str]

    def contains(self, *, doi: str | None, arxiv_id: str | None, url: str | None) -> bool:
        """Return true when any available normalized identifier is present."""
        normalized_doi = normalize_doi(doi)
        normalized_arxiv = normalize_arxiv_id(arxiv_id)
        normalized_url = normalize_url(url)
        return any(
            (
                normalized_doi is not None and normalized_doi in self.dois,
                normalized_arxiv is not None and normalized_arxiv in self.arxiv_ids,
                normalized_url is not None and normalized_url in self.urls,
            )
        )


def normalized_identifiers(
    *, doi: str | None, arxiv_id: str | None, url: str | None
) -> tuple[set[str], set[str], set[str]]:
    """Return every valid normalized DOI, arXiv ID, and canonical URL."""
    dois = {normalized} if (normalized := normalize_doi(doi)) else set()
    arxiv_ids = {normalized} if (normalized := normalize_arxiv_id(arxiv_id)) else set()
    urls = {normalized} if (normalized := normalize_url(url)) else set()
    return dois, arxiv_ids, urls


def preferred_identifier(*, doi: str | None, arxiv_id: str | None, url: str | None) -> str:
    """Return the first normalized identifier in DOI, arXiv, URL priority order."""
    if normalized := normalize_doi(doi):
        return f"doi:{normalized}"
    if normalized := normalize_arxiv_id(arxiv_id):
        return f"arxiv:{normalized}"
    if normalized := normalize_url(url):
        return f"url:{normalized}"
    raise ValueError("item has no valid DOI, arXiv ID, or canonical URL")
