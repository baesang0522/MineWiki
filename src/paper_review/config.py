"""YAML configuration loading and validation."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from paper_review.models import PaperSource


class SettingsError(ValueError):
    """Raised when the settings file cannot be read or validated."""


class PathSettings(BaseModel):
    """Publication, local job, and resource paths relative to the workspace."""

    model_config = ConfigDict(extra="forbid")

    fixture_candidates: Path = Path("tests/fixtures/candidates.json")
    fixture_processed_items: Path = Path("tests/fixtures/processed_items.json")
    processed_items: Path = Path("data/processed_items.json")
    concepts: Path = Path("data/concepts.json")
    relations: Path = Path("data/relations.json")
    papers: Path = Path("data/papers")
    runs: Path = Path(".local/jobs")
    reports: Path = Path("wiki/weeks")
    templates: Path = Path("src/paper_review/rendering/templates")
    http_cache: Path = Path(".local/cache/http")
    document_cache: Path = Path(".local/sources")
    analysis_cache: Path = Path(".local/cache/analysis")
    analysis_artifacts: Path = Path(".local/jobs/analysis")
    prompts: Path = Path("src/paper_review/resources/prompts")

    def card(self, slug: str) -> Path:
        return self.papers / slug / "card.json"

    def card_pattern(self) -> str:
        return "*/card.json"

    @field_validator("*")
    @classmethod
    def require_workspace_relative_path(cls, value: Path) -> Path:
        """Reject absolute and parent-traversing paths before filesystem access."""
        if value.is_absolute() or ".." in value.parts:
            raise ValueError("path must stay within the workspace")
        return value


class SourceQuotas(BaseModel):
    """Non-negative per-source targets applied before deterministic backfill."""

    model_config = ConfigDict(extra="forbid")

    huggingface: int = Field(default=3, ge=0)
    google_research: int = Field(default=1, ge=0)
    google_deepmind: int = Field(default=1, ge=0)

    def as_dict(self) -> dict[PaperSource, int]:
        """Return quotas keyed by the domain source enum."""
        return {
            PaperSource.HUGGINGFACE: self.huggingface,
            PaperSource.GOOGLE_RESEARCH: self.google_research,
            PaperSource.GOOGLE_DEEPMIND: self.google_deepmind,
        }


class AppSettings(BaseModel):
    """Validated application settings loaded from YAML."""

    model_config = ConfigDict(extra="forbid")

    default_limit: int = Field(default=5, ge=1, le=100)
    default_window_weeks: int = Field(default=4, ge=1, le=52)
    source_quotas: SourceQuotas = Field(default_factory=SourceQuotas)
    http: "HttpSettings" = Field(default_factory=lambda: HttpSettings())
    collectors: "CollectorSettings" = Field(default_factory=lambda: CollectorSettings())
    analysis: "AnalysisSettings" = Field(default_factory=lambda: AnalysisSettings())
    paths: PathSettings = Field(default_factory=PathSettings)

    @model_validator(mode="after")
    def validate_default_quota_total(self) -> "AppSettings":
        """Reject defaults that silently truncate a configured source quota."""
        quota_total = sum(self.source_quotas.as_dict().values())
        if quota_total > self.default_limit:
            raise ValueError("source_quotas 합계는 default_limit보다 클 수 없습니다")
        return self


class HttpSettings(BaseModel):
    """Bounded HTTP behavior shared by all remote collectors."""

    model_config = ConfigDict(extra="forbid")

    connect_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    read_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    retries: int = Field(default=2, ge=0, le=5)
    max_response_bytes: int = Field(default=5_000_000, ge=1024, le=50_000_000)
    user_agent: str = Field(default="paper-review/0.1 (+local research preview)", min_length=1)


class HuggingFaceSettings(BaseModel):
    """Official Hugging Face Papers API collection limits."""

    model_config = ConfigDict(extra="forbid")
    page_size: int = Field(default=50, ge=1, le=100)
    max_pages_per_week: int = Field(default=2, ge=1, le=10)


class GoogleResearchSettings(BaseModel):
    """Official Google Research filters and bounded pagination."""

    model_config = ConfigDict(extra="forbid")
    categories: list[str] = Field(
        default_factory=lambda: [
            "machine-intelligence",
            "natural-language-processing",
            "machine-perception",
            "data-mining-and-modeling",
        ]
    )
    teams: list[str] = Field(default_factory=lambda: ["language"])
    max_pages: int = Field(default=3, ge=1, le=20)


class GoogleDeepMindSettings(BaseModel):
    """Official DeepMind tags and bounded pagination."""

    model_config = ConfigDict(extra="forbid")
    required_tags: list[str] = Field(default_factory=list)
    max_pages: int = Field(default=5, ge=1, le=20)


class MetadataSettings(BaseModel):
    """Batch sizing and optional environment variable names for metadata APIs."""

    model_config = ConfigDict(extra="forbid")
    arxiv_batch_size: int = Field(default=50, ge=1, le=100)
    arxiv_fallback_limit: int = Field(default=25, ge=1, le=100)
    openalex_batch_size: int = Field(default=50, ge=1, le=100)
    openalex_api_key_env: str = "OPENALEX_API_KEY"
    openalex_mailto_env: str = "OPENALEX_MAILTO"


class ExtractionSettings(BaseModel):
    """Safety and quality bounds for Phase 2 document extraction."""

    model_config = ConfigDict(extra="forbid")
    min_body_characters: int = Field(default=2_000, ge=100, le=100_000)
    max_attempts: int = Field(default=12, ge=1, le=100)
    max_document_bytes: int = Field(default=25_000_000, ge=1024, le=100_000_000)
    max_pdf_pages: int = Field(default=100, ge=1, le=500)
    preview_characters_per_section: int = Field(default=800, ge=100, le=5_000)


class AnalysisSettings(BaseModel):
    """Bounded Phase 3 model, batching, and retry controls."""

    model_config = ConfigDict(extra="forbid")
    provider: str = Field(default="codex_artifact", min_length=1)
    model: str = Field(default="codex-session", min_length=1)
    reasoning_effort: str = Field(default="not_recorded", min_length=1)
    batch_character_limit: int = Field(default=24_000, ge=2_000, le=200_000)
    reference_character_limit: int = Field(default=6_000, ge=0, le=50_000)
    appendix_character_limit: int = Field(default=0, ge=0, le=100_000)


class CollectorSettings(BaseModel):
    """Source-specific collection and metadata settings."""

    model_config = ConfigDict(extra="forbid")
    huggingface: HuggingFaceSettings = Field(default_factory=HuggingFaceSettings)
    google_research: GoogleResearchSettings = Field(default_factory=GoogleResearchSettings)
    google_deepmind: GoogleDeepMindSettings = Field(default_factory=GoogleDeepMindSettings)
    metadata: MetadataSettings = Field(default_factory=MetadataSettings)
    extraction: ExtractionSettings = Field(default_factory=ExtractionSettings)


AppSettings.model_rebuild()


def load_settings(path: Path) -> AppSettings:
    """Load a YAML settings file and return a validated model.

    Raises:
        SettingsError: If the file is missing, malformed, or violates the schema.
    """
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise SettingsError(f"설정 파일을 읽을 수 없습니다: {path}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SettingsError("설정 파일의 최상위 값은 객체여야 합니다.")
    try:
        settings = AppSettings.model_validate(raw)
        defaults = PathSettings()
        for field in ("processed_items", "concepts", "relations", "papers", "reports"):
            if getattr(settings.paths, field) != getattr(defaults, field):
                raise SettingsError(f"발행 경로 {field}는 {getattr(defaults, field)}이어야 합니다")
        retired = {
            "analysis",
            "catalog",
            "runs",
            "cache",
            "reports",
            "knowledge",
            "prompts",
            "schemas",
        }
        for value in settings.paths.model_dump().values():
            if not value.parts or value.parts[0] in retired:
                raise SettingsError(f"폐기된 루트 또는 빈 작업 경로: {value}")
        return settings
    except ValidationError as exc:
        raise SettingsError(f"설정 값이 유효하지 않습니다: {exc}") from exc
