"""Hugging Face Papers collector using the official ``huggingface_hub`` SDK."""

import json
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any, Protocol

from huggingface_hub import HfApi

from paper_review.collectors.base import CollectionResult, CollectorError, ParserError
from paper_review.config import HuggingFaceSettings
from paper_review.models import DateSource, PaperCandidate, PaperSource
from paper_review.storage.http_cache import HttpResponseCache
from paper_review.weeks import IsoWeekWindow

PARSER_VERSION = "hf-papers-v1"


class HuggingFaceApi(Protocol):
    """Subset of ``HfApi`` used by the collector and fake implementations."""

    def list_daily_papers(self, **kwargs: Any) -> Iterable[Any]:
        """Return one page of official paper objects."""
        ...


class HuggingFaceCollector:
    """Collect each ISO week separately and preserve its trending positions."""

    source = PaperSource.HUGGINGFACE

    def __init__(
        self,
        settings: HuggingFaceSettings,
        cache: HttpResponseCache,
        api: HuggingFaceApi | None = None,
        user_agent: str | None = None,
        retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.cache = cache
        self.api = api or HfApi(token=False, user_agent=user_agent)
        self.retries = retries
        self.sleep = sleep

    def collect(self, window: IsoWeekWindow) -> CollectionResult:
        """Collect bounded weekly pages, using cached serialized SDK responses."""
        candidates: list[PaperCandidate] = []
        cache_hits: list[bool] = []
        for week in window.weeks:
            weekly_rank = 0
            for page in range(self.settings.max_pages_per_week):
                safe_url = (
                    "https://huggingface.co/api/daily_papers"
                    f"?limit={self.settings.page_size}&p={page}&sort=trending&week={week}"
                )
                cached = self.cache.load(
                    PaperSource.HUGGINGFACE.value, safe_url, PARSER_VERSION, "json"
                )
                if cached is not None:
                    try:
                        records = json.loads(cached.body)
                    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                        raise ParserError(f"Hugging Face 캐시 JSON 파싱 실패: {week}") from exc
                    cache_hits.append(True)
                else:
                    papers: list[Any] = []
                    for attempt in range(self.retries + 1):
                        try:
                            papers = list(
                                self.api.list_daily_papers(
                                    week=week,
                                    sort="trending",
                                    p=page,
                                    limit=self.settings.page_size,
                                    token=False,
                                )
                            )
                            break
                        except Exception as exc:
                            if attempt >= self.retries:
                                raise CollectorError(
                                    f"Hugging Face API 요청 실패: {week}: {exc}"
                                ) from exc
                            self.sleep(min(0.5 * (2**attempt), 5.0))
                    records = [self._serialize_paper(paper) for paper in papers]
                    body = json.dumps(records, ensure_ascii=False, sort_keys=True).encode()
                    self.cache.store(
                        source=PaperSource.HUGGINGFACE.value,
                        safe_url=safe_url,
                        parser_version=PARSER_VERSION,
                        suffix="json",
                        body=body,
                        status=200,
                        content_type="application/json",
                        etag=None,
                        last_modified=None,
                    )
                    cache_hits.append(False)
                if not isinstance(records, list):
                    raise ParserError(f"Hugging Face 응답이 배열이 아닙니다: {week}")
                for record in records:
                    weekly_rank += 1
                    candidates.append(self._to_candidate(record, week, weekly_rank))
                if len(records) < self.settings.page_size:
                    break
        return CollectionResult(
            source=PaperSource.HUGGINGFACE,
            candidates=tuple(candidates),
            cache_used=bool(cache_hits) and all(cache_hits),
        )

    @staticmethod
    def _serialize_paper(paper: Any) -> dict[str, object]:
        authors = [
            getattr(author, "name", "") for author in (getattr(paper, "authors", None) or [])
        ]
        published_at = getattr(paper, "published_at", None)
        return {
            "id": getattr(paper, "id", None),
            "title": getattr(paper, "title", None),
            "summary": getattr(paper, "summary", None),
            "authors": [name for name in authors if name],
            "published_at": published_at.isoformat() if published_at else None,
            "project_page": getattr(paper, "project_page", None),
        }

    @staticmethod
    def _to_candidate(record: object, week: str, rank: int) -> PaperCandidate:
        if not isinstance(record, dict):
            raise ParserError(f"Hugging Face paper 객체가 아닙니다: {week} #{rank}")
        paper_id = record.get("id")
        title = record.get("title")
        if not isinstance(paper_id, str) or not paper_id or not isinstance(title, str) or not title:
            raise ParserError(f"Hugging Face 필수 필드 누락: {week} #{rank}")
        raw_timestamp = record.get("published_at")
        published_at: datetime | None = None
        if isinstance(raw_timestamp, str) and raw_timestamp:
            published_at = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
            if published_at.tzinfo is None:
                published_at = published_at.replace(tzinfo=UTC)
        authors = record.get("authors")
        summary = record.get("summary")
        return PaperCandidate(
            title=title,
            source_url=f"https://arxiv.org/abs/{paper_id}",
            arxiv_id=paper_id,
            abstract=summary if isinstance(summary, str) else "",
            authors=[item for item in authors if isinstance(item, str)]
            if isinstance(authors, list)
            else [],
            published_date=published_at.date() if published_at else None,
            date_source=DateSource.ARXIV_SUBMITTED if published_at else None,
            source=PaperSource.HUGGINGFACE,
            source_rank=rank,
            trending_rank=rank,
            appeared_weeks=[week],
            project_url=record.get("project_page")
            if isinstance(record.get("project_page"), str)
            else f"https://huggingface.co/papers/{paper_id}",
            source_published_at=published_at,
            one_sentence_summary="Phase 1 메타데이터 프리뷰(미분석)",
        )
