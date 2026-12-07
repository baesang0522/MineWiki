import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from paper_review.collectors.arxiv import ArxivMetadataClient, parse_arxiv_atom
from paper_review.collectors.base import ParserError
from paper_review.collectors.google_deepmind import (
    GoogleDeepMindCollector,
    parse_deepmind_detail,
    parse_deepmind_list,
)
from paper_review.collectors.google_research import (
    GoogleResearchCollector,
    parse_google_research_detail,
    parse_google_research_list,
)
from paper_review.collectors.huggingface import HuggingFaceCollector
from paper_review.collectors.openalex import OpenAlexMetadataClient, parse_openalex_json
from paper_review.config import (
    GoogleDeepMindSettings,
    GoogleResearchSettings,
    HttpSettings,
    HuggingFaceSettings,
    MetadataSettings,
)
from paper_review.http import CachedHttpClient, HttpError, RetrievedResponse
from paper_review.models import DateSource
from paper_review.storage.http_cache import HttpCacheMetadata, HttpResponseCache
from paper_review.weeks import build_week_window

FIXTURES = Path(__file__).parent / "fixtures/http"
NOW = datetime(2026, 8, 30, tzinfo=UTC)


def fixture(path: str) -> str:
    return (FIXTURES / path).read_text(encoding="utf-8")


def response(body: str, content_type: str = "application/json") -> RetrievedResponse:
    return RetrievedResponse(
        body.encode(),
        HttpCacheMetadata(
            request_url="https://example.test/",
            status=200,
            retrieved_at=NOW,
            content_type=content_type,
            parser_version="test",
        ),
        False,
    )


def test_google_parser_contracts_and_exact_dates() -> None:
    links = parse_google_research_list(fixture("google_research/list.html"))
    candidate = parse_google_research_detail(
        fixture("google_research/detail.html"), links[0].url, 1, "natural-language-processing"
    )
    assert candidate.doi == "10.5555/example"
    assert candidate.arxiv_id == "2608.12345"
    assert candidate.date_source == DateSource.OFFICIAL

    deep_links = parse_deepmind_list(fixture("deepmind/list.html"))
    deep = parse_deepmind_detail(fixture("deepmind/detail.html"), deep_links[0], 1)
    assert deep.tags == ["Language models"]
    assert deep.arxiv_id == "2608.23456"

    with pytest.raises(ParserError):
        parse_google_research_list("<html></html>")
    with pytest.raises(ParserError):
        parse_deepmind_list("<html></html>")


class FakeDeepMindHttp:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def get(self, **kwargs: object) -> RetrievedResponse:
        url = str(kwargs["url"])
        self.urls.append(url)
        if url.endswith("deep-paper/"):
            assert kwargs.get("use_cache", True)
            return response(fixture("deepmind/detail.html"), "text/html")
        assert kwargs.get("use_cache") is False
        if "page/2" in url:
            old = fixture("deepmind/list.html").replace("August 21, 2026", "July 1, 2026")
            return response(old, "text/html")
        return response(fixture("deepmind/list.html"), "text/html")


def test_deepmind_follows_pagination_then_stops_at_window_start() -> None:
    http = FakeDeepMindHttp()
    collector = GoogleDeepMindCollector(
        GoogleDeepMindSettings(max_pages=3),
        http,  # type: ignore[arg-type]
    )
    result = collector.collect(build_week_window("2026-W35", 4))
    assert len(result.candidates) == 1
    assert any("page/2" in url for url in http.urls)
    assert not any("page/3" in url for url in http.urls)


def test_deepmind_allows_missing_tags_and_prefers_jsonld() -> None:
    item = parse_deepmind_list(fixture("deepmind/list.html"))[0]
    plain = parse_deepmind_detail(
        fixture("deepmind/detail.html").replace("publication-tags", "other"), item, 1
    )
    assert plain.tags == []
    structured = parse_deepmind_detail(fixture("deepmind/detail_jsonld.html"), item, 1)
    assert structured.title == "Structured Deep Paper"
    assert structured.authors == ["JSON Author"]
    assert structured.abstract == "Structured abstract wins."
    assert structured.published_date.isoformat() == "2026-08-22"
    assert structured.arxiv_id == "2608.34567"


class FakeResearchHttp:
    def __init__(self) -> None:
        self.params: list[dict[str, str]] = []

    def get(self, **kwargs: object) -> RetrievedResponse:
        params = dict(kwargs.get("params") or {})
        if params:
            assert kwargs.get("use_cache") is False
            self.params.append(params)
            return response(fixture("google_research/list.html"), "text/html")
        assert kwargs.get("use_cache", True)
        return response(fixture("google_research/detail.html"), "text/html")


def test_google_research_separates_filter_params_and_requests_latest_first() -> None:
    http = FakeResearchHttp()
    collector = GoogleResearchCollector(
        GoogleResearchSettings(categories=["machine-perception"], teams=["language"], max_pages=1),
        http,  # type: ignore[arg-type]
    )
    result = collector.collect(build_week_window("2026-W35", 4))
    assert len(result.candidates) == 2
    assert {tuple(sorted(item.items())) for item in http.params} == {
        tuple(
            sorted(
                {
                    "category": "machine-perception",
                    "sort": "-publication__year",
                    "page": "1",
                }.items()
            )
        ),
        tuple(sorted({"team": "language", "sort": "-publication__year", "page": "1"}.items())),
    }


def test_arxiv_and_openalex_fixture_parsers() -> None:
    record = parse_arxiv_atom(fixture("arxiv/response.xml"))[0]
    assert record.arxiv_id == "2608.12345"
    assert record.doi == "10.5555/example"
    works = parse_openalex_json(fixture("openalex/response.json"), NOW)
    assert works["10.5555/example"].cited_by_count == 7
    assert works["10.5555/example"].retrieved_at == NOW


class FakeHfApi:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def list_daily_papers(self, **kwargs: object) -> list[object]:
        self.calls.append(kwargs)
        if kwargs["p"] == 1:
            return []
        return [
            SimpleNamespace(
                id=f"2608.{10000 + len(self.calls)}",
                title=f"Paper {kwargs['week']}",
                summary="Summary",
                authors=[SimpleNamespace(name="Author")],
                published_at=NOW,
                project_page=None,
            )
        ]


def test_huggingface_requests_four_weeks_and_preserves_ranks(tmp_path: Path) -> None:
    api = FakeHfApi()
    collector = HuggingFaceCollector(
        HuggingFaceSettings(page_size=1, max_pages_per_week=2),
        HttpResponseCache(tmp_path),
        api,
    )
    result = collector.collect(build_week_window("2026-W35", 4))
    assert len(result.candidates) == 4
    assert {call["week"] for call in api.calls} == {
        "2026-W32",
        "2026-W33",
        "2026-W34",
        "2026-W35",
    }
    assert all(item.trending_rank == 1 for item in result.candidates)
    assert all(call["token"] is False and call["sort"] == "trending" for call in api.calls)


class SequenceTransport:
    def __init__(self, responses: list[httpx.Response | Exception]) -> None:
        self.responses = responses
        self.calls = 0

    def get(
        self,
        url: str,
        *,
        params: object,
        headers: object,
        timeout: object,
    ) -> httpx.Response:
        del params, headers, timeout
        current = self.responses[self.calls]
        self.calls += 1
        if isinstance(current, Exception):
            raise current
        return current


def http_response(status: int, content_type: str = "application/json") -> httpx.Response:
    return httpx.Response(
        status,
        content=b"{}",
        headers={"content-type": content_type},
        request=httpx.Request("GET", "https://example.test"),
    )


def test_http_retries_cache_and_redacts_credentials(tmp_path: Path) -> None:
    transport = SequenceTransport([http_response(429), http_response(500), http_response(200)])
    sleeps: list[float] = []
    client = CachedHttpClient(
        HttpSettings(retries=2), HttpResponseCache(tmp_path), transport, sleeps.append
    )
    first = client.get(
        source="openalex",
        url="https://example.test/works",
        params={"api_key": "secret", "mailto": "me@example.test"},
        expected_content_types=("application/json",),
        suffix="json",
        parser_version="v1",
    )
    second = client.get(
        source="openalex",
        url="https://example.test/works",
        params={"api_key": "different", "mailto": "other@example.test"},
        expected_content_types=("application/json",),
        suffix="json",
        parser_version="v1",
    )
    assert not first.cache_hit and second.cache_hit
    assert transport.calls == 3
    assert sleeps == [0.5, 1.0]
    metadata = next(tmp_path.rglob("metadata.json")).read_text()
    assert "secret" not in metadata and "me@example.test" not in metadata
    assert "REDACTED" in metadata


def test_http_rejects_wrong_content_type_without_retry(tmp_path: Path) -> None:
    transport = SequenceTransport([http_response(200, "text/html")])
    client = CachedHttpClient(HttpSettings(), HttpResponseCache(tmp_path), transport)
    with pytest.raises(HttpError):
        client.get(
            source="source",
            url="https://example.test",
            expected_content_types=("application/json",),
            suffix="json",
            parser_version="v1",
        )
    assert transport.calls == 1


def test_http_timeout_is_bounded_and_sleep_is_injectable(tmp_path: Path) -> None:
    request = httpx.Request("GET", "https://example.test")
    transport = SequenceTransport(
        [httpx.ReadTimeout("slow", request=request), httpx.ReadTimeout("slow", request=request)]
    )
    sleeps: list[float] = []
    client = CachedHttpClient(
        HttpSettings(retries=1), HttpResponseCache(tmp_path), transport, sleeps.append
    )
    with pytest.raises(HttpError):
        client.get(
            source="source",
            url="https://example.test",
            expected_content_types=("application/json",),
            suffix="json",
            parser_version="v1",
        )
    assert transport.calls == 2 and sleeps == [0.5]


def test_http_per_request_size_limit_protects_binary_documents(tmp_path: Path) -> None:
    oversized = httpx.Response(
        200,
        content=b"%PDF-" + b"x" * 2_000,
        headers={"content-type": "application/pdf"},
        request=httpx.Request("GET", "https://example.test/paper.pdf"),
    )
    client = CachedHttpClient(
        HttpSettings(max_response_bytes=5_000),
        HttpResponseCache(tmp_path),
        SequenceTransport([oversized]),
    )
    with pytest.raises(HttpError, match="크기 제한"):
        client.get(
            source="pdf",
            url="https://example.test/paper.pdf",
            expected_content_types=("application/pdf",),
            suffix="pdf",
            parser_version="v1",
            require_utf8=False,
            max_response_bytes=1_000,
        )


class FakeMetadataHttp:
    def __init__(self, payload: str, content_type: str) -> None:
        self.payload = payload
        self.content_type = content_type
        self.params: list[dict[str, str]] = []

    def get(self, **kwargs: object) -> RetrievedResponse:
        self.params.append(dict(kwargs.get("params") or {}))
        return response(self.payload, self.content_type)


def test_arxiv_batches_ids_and_openalex_chunks_at_most_100() -> None:
    arxiv_http = FakeMetadataHttp(fixture("arxiv/response.xml"), "application/atom+xml")
    arxiv = ArxivMetadataClient(
        MetadataSettings(arxiv_batch_size=2),
        arxiv_http,
        sleep=lambda _: None,  # type: ignore[arg-type]
    )
    arxiv.fetch_by_ids(["2608.12345", "2608.12346", "2608.12347"])
    assert [len(item["id_list"].split(",")) for item in arxiv_http.params] == [2, 1]

    openalex_http = FakeMetadataHttp(json.dumps({"results": []}), "application/json")
    openalex = OpenAlexMetadataClient(
        MetadataSettings(openalex_batch_size=100),
        openalex_http,  # type: ignore[arg-type]
    )
    dois = [f"10.5555/{index}" for index in range(205)]
    openalex.fetch_by_dois(dois)
    assert [
        len(item["filter"].removeprefix("doi:").split("|")) for item in openalex_http.params
    ] == [
        100,
        100,
        5,
    ]
