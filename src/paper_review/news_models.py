"""Typed, source-backed news artifacts; announcements are never paper records."""

from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from paper_review.config import AppSettings
from paper_review.identifiers import normalize_url
from paper_review.models import ConceptContent, NonEmptyText, StrictModel
from paper_review.storage.json_store import load_model, resolve_in_workspace
from paper_review.weeks import parse_iso_week


class NewsSource(StrictModel):
    id: NonEmptyText
    title: NonEmptyText
    url: NonEmptyText
    kind: Literal["official", "independent", "community"]
    retrieved_at: datetime
    snapshot_path: NonEmptyText
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("url")
    @classmethod
    def safe_url(cls, value: str) -> str:
        normalized = normalize_url(value)
        if normalized is None:
            raise ValueError("뉴스 출처는 HTTP(S) URL이어야 합니다")
        return normalized

    @field_validator("retrieved_at")
    @classmethod
    def aware_time(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("retrieved_at에 시간대가 필요합니다")
        return value


class NewsEvidence(StrictModel):
    source_id: NonEmptyText
    excerpt: str = Field(min_length=10)


class NewsBlock(StrictModel):
    title: NonEmptyText
    body_ko: str = Field(min_length=80)
    provenance: Literal[
        "official_claim", "independent_evaluation", "background", "interpretation", "example"
    ]
    evidence: list[NewsEvidence] = Field(default_factory=list)


class NewsSection(StrictModel):
    key: Literal[
        "announcement",
        "background",
        "mechanism",
        "comparison",
        "evaluation",
        "applications",
        "limitations",
        "interpretation",
    ]
    title: NonEmptyText
    blocks: list[NewsBlock] = Field(min_length=1)


class NewsConcept(StrictModel):
    canonical_name: NonEmptyText
    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    content: ConceptContent
    explanation: NewsBlock


class NewsItem(StrictModel):
    event_key: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    title: NonEmptyText
    announcement_url: NonEmptyText
    published_date: date
    label: Literal["hot", "noteworthy"]
    selection_reason_ko: NonEmptyText
    attention_source_ids: list[str] = Field(default_factory=list)
    sources: list[NewsSource] = Field(min_length=1)
    sections: list[NewsSection] = Field(min_length=8, max_length=8)
    concepts: list[NewsConcept] = Field(min_length=1)
    related_paper_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_sources_and_sections(self) -> "NewsItem":
        url = normalize_url(self.announcement_url)
        if not url or not any(s.url == url and s.kind == "official" for s in self.sources):
            raise ValueError("공식 발표 URL을 official 출처로 등록해야 합니다")
        self.announcement_url = url
        if len({s.id for s in self.sources}) != len(self.sources):
            raise ValueError("뉴스 출처 ID가 중복됩니다")
        if len({s.key for s in self.sections}) != 8:
            raise ValueError("뉴스 해설의 8개 섹션을 한 번씩 작성해야 합니다")
        if len({c.canonical_name for c in self.concepts}) != len(self.concepts):
            raise ValueError("개념 이름이 중복됩니다")
        return self


class NewsArtifact(StrictModel):
    schema_version: Literal["news-v1"] = "news-v1"
    generated_by: Literal["codex-session"] = "codex-session"
    reference_week: NonEmptyText
    search_summary_ko: NonEmptyText
    items: list[NewsItem] = Field(default_factory=list, max_length=3)

    @field_validator("reference_week")
    @classmethod
    def valid_week(cls, value: str) -> str:
        parse_iso_week(value)
        return value


class NewsRecord(StrictModel):
    id: NonEmptyText
    week: NonEmptyText
    item: NewsItem
    concept_slugs: dict[str, str]
    html_path: NonEmptyText


class NewsCatalog(StrictModel):
    records: list[NewsRecord] = Field(default_factory=list)


def load_news(root: Path, settings: AppSettings) -> NewsCatalog:
    """Keep old repositories valid until their first news artifact is imported."""
    path = resolve_in_workspace(root, settings.paths.concepts.parent / "news.json")
    return load_model(path, NewsCatalog) if path.exists() else NewsCatalog()
