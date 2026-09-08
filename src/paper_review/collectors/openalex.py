"""Batched OpenAlex DOI metadata client."""

import json
import os
from dataclasses import dataclass
from datetime import date, datetime

from paper_review.collectors.base import ParserError
from paper_review.config import MetadataSettings
from paper_review.http import CachedHttpClient
from paper_review.identifiers import normalize_doi

API_URL = "https://api.openalex.org/works"
PARSER_VERSION = "openalex-works-v1"


@dataclass(frozen=True)
class OpenAlexRecord:
    """Non-ranking metadata retained from one OpenAlex Work."""

    doi: str
    openalex_id: str
    publication_date: date | None
    cited_by_count: int
    primary_location: str | None
    open_access_url: str | None
    retrieved_at: datetime


@dataclass(frozen=True)
class OpenAlexResult:
    """OpenAlex records keyed by DOI and aggregate cache provenance."""

    records: dict[str, OpenAlexRecord]
    cache_used: bool


def parse_openalex_json(payload: str, retrieved_at: datetime) -> dict[str, OpenAlexRecord]:
    """Parse selected Work fields and reject a missing results array."""
    try:
        raw = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ParserError("OpenAlex JSON 파싱 실패") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("results"), list):
        raise ParserError("OpenAlex results 배열 누락")
    records: dict[str, OpenAlexRecord] = {}
    for item in raw["results"]:
        if not isinstance(item, dict):
            continue
        doi = normalize_doi(item.get("doi") if isinstance(item.get("doi"), str) else None)
        openalex_id = item.get("id")
        if not doi or not isinstance(openalex_id, str):
            continue
        raw_date = item.get("publication_date")
        try:
            publication_date = date.fromisoformat(raw_date) if isinstance(raw_date, str) else None
        except ValueError:
            publication_date = None
        primary = item.get("primary_location")
        primary_url = primary.get("landing_page_url") if isinstance(primary, dict) else None
        access = item.get("open_access")
        access_url = access.get("oa_url") if isinstance(access, dict) else None
        cited = item.get("cited_by_count")
        records[doi] = OpenAlexRecord(
            doi=doi,
            openalex_id=openalex_id,
            publication_date=publication_date,
            cited_by_count=cited if isinstance(cited, int) and cited >= 0 else 0,
            primary_location=primary_url if isinstance(primary_url, str) else None,
            open_access_url=access_url if isinstance(access_url, str) else None,
            retrieved_at=retrieved_at,
        )
    return records


class OpenAlexMetadataClient:
    """Fetch DOI metadata with documented OR filters in chunks of at most 100."""

    def __init__(self, settings: MetadataSettings, http: CachedHttpClient) -> None:
        self.settings = settings
        self.http = http

    def fetch_by_dois(self, dois: list[str]) -> OpenAlexResult:
        """Return normalized DOI records without using citations for ranking."""
        normalized = sorted({item for value in dois if (item := normalize_doi(value))})
        records: dict[str, OpenAlexRecord] = {}
        cache_hits: list[bool] = []
        for index in range(0, len(normalized), self.settings.openalex_batch_size):
            chunk = normalized[index : index + self.settings.openalex_batch_size]
            params = {
                "filter": f"doi:{'|'.join(chunk)}",
                "per-page": str(len(chunk)),
                "select": "id,doi,publication_date,cited_by_count,primary_location,open_access",
            }
            api_key = os.getenv(self.settings.openalex_api_key_env)
            mailto = os.getenv(self.settings.openalex_mailto_env)
            if api_key:
                params["api_key"] = api_key
            if mailto:
                params["mailto"] = mailto
            response = self.http.get(
                source="openalex",
                url=API_URL,
                params=params,
                expected_content_types=("application/json",),
                suffix="json",
                parser_version=PARSER_VERSION,
            )
            cache_hits.append(response.cache_hit)
            records.update(parse_openalex_json(response.text(), response.metadata.retrieved_at))
        return OpenAlexResult(records, bool(cache_hits) and all(cache_hits))
