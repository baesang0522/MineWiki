"""Pydantic models shared across collection, storage, and rendering boundaries."""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NonEmptyText = Annotated[str, Field(min_length=1)]


class StrictModel(BaseModel):
    """Base model that rejects unknown fields to keep file schemas predictable."""

    model_config = ConfigDict(extra="forbid")


class ResearchItem(StrictModel):
    """Common metadata for a research item."""

    title: NonEmptyText
    source_url: NonEmptyText
    doi: str | None = None
    arxiv_id: str | None = None

    @field_validator("source_url")
    @classmethod
    def require_http_url(cls, value: str) -> str:
        """Allow only absolute HTTP(S) links in generated report anchors."""
        parts = urlsplit(value)
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            raise ValueError("source_url must be an absolute HTTP(S) URL")
        return value


class PaperSource(StrEnum):
    """Candidate sources supported by the deterministic selection pipeline."""

    HUGGINGFACE = "huggingface"
    GOOGLE_RESEARCH = "google_research"
    GOOGLE_DEEPMIND = "google_deepmind"
    ARXIV = "arxiv"


class DateSource(StrEnum):
    """Provenance for an exact candidate publication date."""

    OFFICIAL = "official"
    ARXIV_SUBMITTED = "arxiv_submitted"
    DOI_ONLINE = "doi_online"


class SourceDiscovery(StrictModel):
    """One source occurrence retained when duplicate candidates are merged."""

    source: PaperSource
    source_rank: int | None = Field(default=None, ge=1)
    appeared_week: str | None = Field(default=None, pattern=r"^\d{4}-W\d{2}$")
    source_url: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None

    @field_validator("source_url")
    @classmethod
    def require_optional_http_url(cls, value: str | None) -> str | None:
        """Validate a source-specific URL when discovery metadata provides one."""
        if value is not None:
            ResearchItem.require_http_url(value)
        return value


class PaperCandidate(ResearchItem):
    """A ranked paper candidate supplied by a collector or fixture."""

    abstract: str = ""
    authors: list[str] = Field(default_factory=list)
    published_date: date | None = None
    date_source: DateSource | None = None
    source: PaperSource
    source_rank: int | None = Field(default=None, ge=1)
    trending_rank: int | None = Field(default=None, ge=1)
    appeared_weeks: list[str] = Field(default_factory=list)
    discovered_from: list[SourceDiscovery] = Field(default_factory=list)
    project_url: str | None = None
    research_areas: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    source_published_at: datetime | None = None
    openalex_id: str | None = None
    cited_by_count: int | None = Field(default=None, ge=0)
    primary_location: str | None = None
    open_access_url: str | None = None
    metadata_retrieved_at: datetime | None = None
    one_sentence_summary: str = "Phase 0 fixture summary"

    @field_validator("project_url", "primary_location", "open_access_url")
    @classmethod
    def require_optional_candidate_url(cls, value: str | None) -> str | None:
        """Allow only absolute HTTP(S) URLs in optional preview links."""
        if value is not None:
            ResearchItem.require_http_url(value)
        return value

    @field_validator("source_published_at", "metadata_retrieved_at")
    @classmethod
    def require_optional_timezone(cls, value: datetime | None) -> datetime | None:
        """Require an explicit offset for timestamps returned by remote sources."""
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_date_and_source_metadata(self) -> "PaperCandidate":
        """Require date provenance and seed the candidate's direct discovery."""
        if (self.published_date is None) != (self.date_source is None):
            raise ValueError("published_date and date_source must be provided together")
        rank = self.source_rank or self.trending_rank
        discoveries = list(self.discovered_from)
        if self.source == PaperSource.HUGGINGFACE and self.appeared_weeks:
            existing_weeks = {
                item.appeared_week for item in discoveries if item.source == self.source
            }
            discoveries.extend(
                SourceDiscovery(
                    source=self.source,
                    source_rank=rank,
                    appeared_week=week,
                    source_url=self.source_url,
                    doi=self.doi,
                    arxiv_id=self.arxiv_id,
                )
                for week in self.appeared_weeks
                if week not in existing_weeks
            )
        elif not any(item.source == self.source for item in discoveries):
            discoveries.append(
                SourceDiscovery(
                    source=self.source,
                    source_rank=rank,
                    source_url=self.source_url,
                    doi=self.doi,
                    arxiv_id=self.arxiv_id,
                )
            )
        self.discovered_from = discoveries
        return self


class DocumentSectionType(StrEnum):
    """Deterministic normalized section labels used by Phase 3."""

    ABSTRACT = "abstract"
    INTRODUCTION = "introduction"
    RELATED_WORK = "related_work"
    BACKGROUND = "background"
    METHOD = "method"
    EXPERIMENTS = "experiments"
    RESULTS = "results"
    DISCUSSION = "discussion"
    LIMITATIONS = "limitations"
    CONCLUSION = "conclusion"
    REFERENCES = "references"
    APPENDIX = "appendix"
    OTHER = "other"


class DocumentSection(StrictModel):
    """A position-preserving section extracted from a paper document."""

    title: NonEmptyText
    section_type: DocumentSectionType = DocumentSectionType.OTHER
    heading_level: int = Field(default=1, ge=1, le=6)
    order: int = Field(ge=0)
    anchor: str | None = None
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    is_subsection: bool = False
    text: str

    @model_validator(mode="after")
    def validate_location(self) -> "DocumentSection":
        """Require line or page provenance with monotonic bounds when supplied."""
        if self.line_start and self.line_end and self.line_end < self.line_start:
            raise ValueError("line_end must not precede line_start")
        if self.page_start and self.page_end and self.page_end < self.page_start:
            raise ValueError("page_end must not precede page_start")
        return self


class DocumentSource(StrEnum):
    """Supported full-text provenance in fallback order."""

    HUGGINGFACE_MARKDOWN = "huggingface_markdown"
    ARXIV_HTML = "arxiv_html"
    ARXIV_PDF = "arxiv_pdf"


class PaperDocument(StrictModel):
    """Normalized full paper text and evidence locations for Phase 3."""

    stable_id: NonEmptyText
    title: NonEmptyText
    source: DocumentSource
    source_url: NonEmptyText
    source_sha256: NonEmptyText
    extracted_at: datetime
    parser_name: NonEmptyText
    parser_version: NonEmptyText
    sections: list[DocumentSection]
    reference_dois: list[str] = Field(default_factory=list)
    reference_arxiv_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    page_count: int | None = Field(default=None, ge=1)
    body_characters: int = Field(ge=0)

    @field_validator("extracted_at")
    @classmethod
    def require_document_timezone(cls, value: datetime) -> datetime:
        """Require extraction timestamps with an explicit timezone."""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("extracted_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_section_order(self) -> "PaperDocument":
        """Reject duplicate or non-monotonic section order values."""
        if [item.order for item in self.sections] != list(range(len(self.sections))):
            raise ValueError("section order must be contiguous from zero")
        return self


class DocumentManifest(StrictModel):
    """Safe provenance stored beside one raw source and normalized document."""

    stable_id: NonEmptyText
    source_url: NonEmptyText
    source: DocumentSource
    retrieved_at: datetime
    http_status: int = Field(ge=100, le=599)
    content_type: NonEmptyText
    etag: str | None = None
    last_modified: str | None = None
    source_sha256: NonEmptyText
    source_bytes: int = Field(ge=0)
    parser_name: NonEmptyText
    parser_version: NonEmptyText
    extraction_warnings: list[str] = Field(default_factory=list)


class ExtractedPaperRecord(StrictModel):
    """Successful Phase 2 document with selection and replacement provenance."""

    attempt_order: int = Field(ge=1)
    original_selection_rank: int | None = Field(default=None, ge=1)
    replacement_order: int | None = Field(default=None, ge=1)
    candidate: PaperCandidate
    document: PaperDocument
    document_path: NonEmptyText
    cache_used: bool
    failed_sources: list[str] = Field(default_factory=list)


class ExtractionFailureRecord(StrictModel):
    """Candidate whose supported full-text sources all failed."""

    attempt_order: int = Field(ge=1)
    stable_id: NonEmptyText
    title: NonEmptyText
    error: NonEmptyText


class ExtractionRunRecord(StrictModel):
    """Phase 2 execution state; it never marks a paper as processed."""

    reference_week: NonEmptyText
    window_start: date
    window_end: date
    window_weeks: list[str]
    started_at: datetime
    completed_at: datetime
    requested_count: int = Field(ge=1)
    max_attempts: int = Field(ge=1)
    successful: list[ExtractedPaperRecord]
    failures: list[ExtractionFailureRecord]
    complete: bool


class PublishedPaper(ResearchItem):
    """Metadata visible on a published paper page, independent of its source cache."""

    stable_id: NonEmptyText
    source: PaperSource
    discovered_from: list[PaperSource]
    published_date: date | None
    date_source: DateSource | None
    warnings: list[str]


class PublishedWeek(StrictModel):
    """Ordered inputs to the weekly renderer that are absent from the synthesis."""

    reference_week: NonEmptyText
    window_start: date
    window_end: date
    window_weeks: list[str]
    papers: list[PublishedPaper]

    @classmethod
    def from_extraction(cls, run: ExtractionRunRecord) -> "PublishedWeek":
        return cls(
            reference_week=run.reference_week,
            window_start=run.window_start,
            window_end=run.window_end,
            window_weeks=run.window_weeks,
            papers=[
                PublishedPaper(
                    stable_id=item.document.stable_id,
                    title=item.candidate.title,
                    source_url=item.candidate.source_url,
                    arxiv_id=item.candidate.arxiv_id,
                    doi=item.candidate.doi,
                    source=item.candidate.source,
                    discovered_from=sorted({s.source for s in item.candidate.discovered_from}),
                    published_date=item.candidate.published_date,
                    date_source=item.candidate.date_source,
                    warnings=item.document.warnings,
                )
                for item in run.successful
            ],
        )


class ClaimCategory(StrEnum):
    """Keep author claims, measurements, and model interpretation distinct."""

    AUTHOR_CLAIM = "author_claim"
    MEASURED_RESULT = "measured_result"
    MODEL_INTERPRETATION = "model_interpretation"


class AnalysisProvenance(StrEnum):
    """Whether analysis content is paper-grounded or model background knowledge."""

    PAPER_SUPPORTED = "paper_supported"
    MODEL_BACKGROUND = "model_background"


class EvidenceReference(StrictModel):
    """Verifiable excerpt and exact normalized-document location for one claim."""

    section_order: int = Field(ge=0)
    section_title: NonEmptyText
    source: DocumentSource
    excerpt: NonEmptyText = Field(max_length=1_200)
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    confidence: float = Field(ge=0, le=1)
    rationale: NonEmptyText

    @model_validator(mode="after")
    def validate_bounds(self) -> "EvidenceReference":
        """Require one monotonic source-location range."""
        has_lines = self.line_start is not None or self.line_end is not None
        has_pages = self.page_start is not None or self.page_end is not None
        if not has_lines and not has_pages:
            raise ValueError("evidence requires line or page bounds")
        if has_lines and (self.line_start is None or self.line_end is None):
            raise ValueError("line_start and line_end must be provided together")
        if has_pages and (self.page_start is None or self.page_end is None):
            raise ValueError("page_start and page_end must be provided together")
        if self.line_start and self.line_end and self.line_end < self.line_start:
            raise ValueError("line_end must not precede line_start")
        if self.page_start and self.page_end and self.page_end < self.page_start:
            raise ValueError("page_end must not precede page_start")
        return self


class AnalysisStatement(StrictModel):
    """One categorized statement with explicit provenance and supporting evidence."""

    text: NonEmptyText
    category: ClaimCategory
    provenance: AnalysisProvenance
    evidence: list[EvidenceReference] = Field(default_factory=list)


class SectionSummary(StrictModel):
    """Korean summary tied to an original section rather than reordered prose."""

    section_order: int = Field(ge=0)
    section_title: NonEmptyText
    summary_ko: NonEmptyText
    evidence: list[EvidenceReference] = Field(default_factory=list)


class ConceptCandidate(StrictModel):
    """Future concept candidate with paper/model provenance kept explicit."""

    name: NonEmptyText
    explanation_ko: NonEmptyText
    provenance: AnalysisProvenance
    evidence: list[EvidenceReference] = Field(default_factory=list)


class SectionBatchAnalysis(StrictModel):
    """Structured intermediate result for one deterministic section batch."""

    batch_index: int = Field(ge=0)
    section_summaries: list[SectionSummary] = Field(default_factory=list)
    claims: list[AnalysisStatement] = Field(default_factory=list)
    concept_candidates: list[ConceptCandidate] = Field(default_factory=list)
    unverified: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


class PaperAnalysisContent(StrictModel):
    """Model-produced synthesis; it deliberately excludes pipeline metadata."""

    one_sentence_summary: NonEmptyText
    abstract_ko: NonEmptyText
    problem_motivation: NonEmptyText
    contributions: list[AnalysisStatement] = Field(default_factory=list)
    section_summaries: list[SectionSummary] = Field(default_factory=list)
    methods: list[AnalysisStatement] = Field(default_factory=list)
    experiments: list[AnalysisStatement] = Field(default_factory=list)
    results: list[AnalysisStatement] = Field(default_factory=list)
    limitations: list[AnalysisStatement] = Field(default_factory=list)
    author_claims: list[AnalysisStatement] = Field(default_factory=list)
    measured_results: list[AnalysisStatement] = Field(default_factory=list)
    model_interpretations: list[AnalysisStatement] = Field(default_factory=list)
    concept_candidates: list[ConceptCandidate] = Field(default_factory=list)
    unverified: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


class TokenUsage(StrictModel):
    """Token accounting returned by the provider for reproducibility and cost review."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class PaperAnalysis(PaperAnalysisContent):
    """Validated Phase 3 result combining synthesis with trusted run metadata."""

    stable_id: NonEmptyText
    title: NonEmptyText
    document_source: DocumentSource
    document_source_url: NonEmptyText
    document_sha256: NonEmptyText
    parser_name: NonEmptyText
    parser_version: NonEmptyText
    provider: NonEmptyText
    model: NonEmptyText
    reasoning_effort: NonEmptyText
    analysis_input_version: NonEmptyText
    schema_version: NonEmptyText
    prompt_version: NonEmptyText
    batching_version: NonEmptyText
    generated_at: datetime
    usage: TokenUsage
    repair_attempted: bool = False

    @field_validator("generated_at")
    @classmethod
    def require_analysis_timezone(cls, value: datetime) -> datetime:
        """Require an explicit timezone for paid-call provenance."""
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value


class SectionAnalysisCollection(StrictModel):
    """Atomic cache payload containing every intermediate batch analysis."""

    items: list[SectionBatchAnalysis]


class AnalysisCacheManifest(StrictModel):
    """Successful analysis-cache identity; failed calls never create this model."""

    cache_key: NonEmptyText
    stable_id: NonEmptyText
    document_sha256: NonEmptyText
    parser_name: NonEmptyText
    parser_version: NonEmptyText
    batching_version: NonEmptyText
    prompt_version: NonEmptyText
    schema_version: NonEmptyText
    provider: NonEmptyText
    model: NonEmptyText
    reasoning_effort: NonEmptyText
    analysis_input_version: NonEmptyText
    created_at: datetime
    batch_count: int = Field(ge=1)


class AnalysisRunRecord(StrictModel):
    """One explicit single-paper Phase 3 run, including cache and failure state."""

    reference_week: NonEmptyText
    stable_id: NonEmptyText
    started_at: datetime
    completed_at: datetime
    status: Literal["succeeded", "failed"]
    cache_used: bool
    cache_key: NonEmptyText
    batch_count: int = Field(ge=1)
    provider: NonEmptyText
    model: NonEmptyText
    reasoning_effort: NonEmptyText
    usage: TokenUsage
    report_path: str | None = None
    error: str | None = None


class RelationType(StrEnum):
    """Supported relationship types between a paper and a concept."""

    USES = "uses"
    APPLIES = "applies"
    EXTENDS = "extends"
    MODIFIES = "modifies"
    COMBINES = "combines"
    REPLACES = "replaces"
    EVALUATES = "evaluates"
    REFUTES = "refutes"
    INTRODUCES = "introduces"
    RELATED_BACKGROUND = "related_background"
    PREREQUISITE_OF = "prerequisite_of"


class ConceptRelation(StrictModel):
    """A scoped, evidence-backed relationship to a concept."""

    concept_slug: NonEmptyText
    relation_type: RelationType
    evidence: NonEmptyText
    confidence: float = Field(ge=0, le=1)


class ConceptEnrichment(StrictModel):
    """Structured concept output reserved for a future LLM provider."""

    relations: list[ConceptRelation] = Field(default_factory=list)
    unverified: list[str] = Field(default_factory=list)


class ConceptRecord(StrictModel):
    """Catalog entry for one concept HTML page."""

    slug: NonEmptyText
    name: NonEmptyText
    aliases: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    paper_links: list[str] = Field(default_factory=list)
    html_path: NonEmptyText
    tags: list[str] = Field(default_factory=list)
    content_path: str | None = None
    prerequisites: list[str] = Field(default_factory=list)
    related_concepts: list[str] = Field(default_factory=list)
    creation_method: str = "codex_artifact"
    verification_status: "RelationVerificationStatus" = Field(
        default_factory=lambda: RelationVerificationStatus.SUGGESTED
    )
    confidence: float = Field(default=0.0, ge=0, le=1)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    content: "ConceptContent | None" = None


class ConceptsCatalog(StrictModel):
    """File-backed collection of concept records."""

    concepts: list[ConceptRecord] = Field(default_factory=list)


class ProcessedItem(ResearchItem):
    """Successfully rendered item retained for deterministic deduplication."""

    processed_week: NonEmptyText
    report_path: NonEmptyText
    discovered_from: list[PaperSource] = Field(default_factory=list)
    published_date: date | None = None
    date_source: DateSource | None = None


class ProcessedCatalog(StrictModel):
    """File-backed collection of successfully processed items."""

    items: list[ProcessedItem] = Field(default_factory=list)


class WeeklyDigest(StrictModel):
    """Selected items and ordering information for a weekly report."""

    week: NonEmptyText
    window_start: date
    window_end: date
    window_weeks: list[str]
    source_candidate_counts: dict[PaperSource, int]
    source_selection_counts: dict[PaperSource, int]
    selected_items: list[PaperCandidate]
    selected_sources: list[PaperSource]
    reading_order: list[int]
    common_thread: str
    mode: Literal["dry-run", "preview"] = "dry-run"
    source_statuses: list["SourceRunStatus"] = Field(default_factory=list)
    exclusion_reasons: dict[str, int] = Field(default_factory=dict)
    concept_updates: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class RunStageStatus(StrEnum):
    """Machine-readable status for a pipeline stage."""

    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class RunStage(StrictModel):
    """Recorded outcome for one pipeline stage."""

    name: NonEmptyText
    status: RunStageStatus
    error: str | None = None
    cache_path: str | None = None


class SourceRunStatus(StrictModel):
    """Collection outcome for one remote source in a preview run."""

    source: NonEmptyText
    status: RunStageStatus
    cache_used: bool = False
    candidate_count: int = Field(default=0, ge=0)
    excluded_count: int = Field(default=0, ge=0)
    error: str | None = None


class SelectedPaperRecord(StrictModel):
    """Stable ID and quota source for one selected paper."""

    identifier: NonEmptyText
    selected_from: PaperSource
    discovered_from: list[PaperSource]


class RunRecord(StrictModel):
    """Resumable record for a single ISO-week pipeline run."""

    week: NonEmptyText
    reference_week: NonEmptyText
    window_start: date
    window_end: date
    window_weeks: list[str]
    mode: Literal["dry-run", "preview", "live"]
    started_at: datetime
    completed_at: datetime | None = None
    selected_identifiers: list[str] = Field(default_factory=list)
    source_candidate_counts: dict[PaperSource, int] = Field(default_factory=dict)
    source_selection_counts: dict[PaperSource, int] = Field(default_factory=dict)
    selected_papers: list[SelectedPaperRecord] = Field(default_factory=list)
    source_statuses: list[SourceRunStatus] = Field(default_factory=list)
    exclusion_reasons: dict[str, int] = Field(default_factory=dict)
    stages: list[RunStage] = Field(default_factory=list)

    @field_validator("started_at", "completed_at")
    @classmethod
    def require_timezone(cls, value: datetime | None) -> datetime | None:
        """Ensure persisted timestamps have an explicit UTC offset."""
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("timestamp must be timezone-aware")
        return value


class ResearchRelationType(StrEnum):
    """Supported relation types between stored research records."""

    NARROWER_THAN = "narrower_than"
    CITES = "cites"
    USES = "uses"
    EXTENDS = "extends"
    MODIFIES = "modifies"
    COMPARES_WITH = "compares_with"
    REPRODUCES = "reproduces"
    CONTRADICTS = "contradicts"
    SAME_PROBLEM = "same_problem"
    SHARED_FOUNDATION = "shared_foundation"
    APPLIES = "applies"
    INTRODUCES = "introduces"
    COMBINES = "combines"
    EVALUATES = "evaluates"
    RELATED_BACKGROUND = "related_background"
    PREREQUISITE_OF = "prerequisite_of"


class RelationGenerationMethod(StrEnum):
    """How a research relation was produced."""

    EXPLICIT_CITATION = "explicit_citation"
    METADATA_MATCH = "metadata_match"
    LLM_INFERRED = "llm_inferred"
    MODEL_BACKGROUND = "model_background"
    PAPER_EVIDENCE = "paper_evidence"
    CODEX_INFERRED = "codex_inferred"


class RelationVerificationStatus(StrEnum):
    """Whether a research relation has direct support or is only proposed."""

    VERIFIED = "verified"
    SUGGESTED = "suggested"


class ResearchRelation(StrictModel):
    """Evidence-bearing directed relation between two stable research IDs."""

    source_id: NonEmptyText
    target_id: NonEmptyText
    relation_type: ResearchRelationType
    generation_method: RelationGenerationMethod
    evidence: NonEmptyText
    confidence: float = Field(ge=0, le=1)
    verification_status: RelationVerificationStatus
    source_kind: Literal["paper", "concept"] = "paper"
    target_kind: Literal["paper", "concept"] = "paper"
    evidence_refs: list[EvidenceReference] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RelationsCatalog(StrictModel):
    """File-backed collection of research relations."""

    relations: list[ResearchRelation] = Field(default_factory=list)


class PaperCard(StrictModel):
    """Compact comparison record for future research-relation discovery."""

    stable_id: NonEmptyText
    title: NonEmptyText
    problem: str = ""
    method: str = ""
    components: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    conclusions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    concept_ids: list[str] = Field(default_factory=list)
    referenced_dois: list[str] = Field(default_factory=list)
    referenced_arxiv_ids: list[str] = Field(default_factory=list)
    evidence_locations: list[str] = Field(default_factory=list)
    published_date: date | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    tasks: list[str] = Field(default_factory=list)
    model_families: list[str] = Field(default_factory=list)
    workloads: list[str] = Field(default_factory=list)
    baselines: list[str] = Field(default_factory=list)
    analysis_path: str | None = None
    html_path: str | None = None
    source_analysis_sha256: str | None = None
    card_schema_version: str = "paper-card-v1"
    research_type: str = ""
    field_evidence: dict[str, list[EvidenceReference]] = Field(default_factory=dict)


class EvidenceBoundValue(StrictModel):
    """One PaperCard value with its document evidence."""

    value: NonEmptyText
    evidence: list[EvidenceReference] = Field(default_factory=list)


class PaperCardFields(StrictModel):
    """Codex-authored scientific PaperCard fields, separate from runtime metadata."""

    problem: EvidenceBoundValue
    method: EvidenceBoundValue
    research_type: EvidenceBoundValue
    tasks: list[EvidenceBoundValue] = Field(default_factory=list)
    components: list[EvidenceBoundValue] = Field(default_factory=list)
    datasets: list[EvidenceBoundValue] = Field(default_factory=list)
    workloads: list[EvidenceBoundValue] = Field(default_factory=list)
    baselines: list[EvidenceBoundValue] = Field(default_factory=list)
    metrics: list[EvidenceBoundValue] = Field(default_factory=list)
    model_families: list[EvidenceBoundValue] = Field(default_factory=list)
    conclusions: list[EvidenceBoundValue] = Field(default_factory=list)
    limitations: list[EvidenceBoundValue] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_field_evidence(self) -> "PaperCardFields":
        """Reject scientific values that cannot be traced to document sections."""
        groups = [
            self.problem,
            self.method,
            self.research_type,
            *self.tasks,
            *self.components,
            *self.datasets,
            *self.workloads,
            *self.baselines,
            *self.metrics,
            *self.model_families,
            *self.conclusions,
            *self.limitations,
        ]
        if any(not item.evidence for item in groups):
            raise ValueError("모든 PaperCard 과학 필드에는 evidence가 필요합니다")
        return self


class PaperCardInput(PaperCardFields):
    """Legacy card artifact bound to the exact paper analysis."""

    schema_version: Literal["paper-card-input-v1"]
    stable_id: NonEmptyText
    analysis_sha256: NonEmptyText


class ConceptContent(StrictModel):
    """Reviewable Korean concept explanation stored as catalog source of truth."""

    overview_ko: NonEmptyText
    why_needed_ko: NonEmptyText
    core_idea_ko: NonEmptyText
    steps_ko: list[str] = Field(default_factory=list)
    formula_or_procedure_ko: NonEmptyText
    example_ko: NonEmptyText
    advantages_ko: list[str] = Field(default_factory=list)
    limitations_ko: list[str] = Field(default_factory=list)
    changed_components_ko: list[str] = Field(default_factory=list)
    unchanged_components_ko: list[str] = Field(default_factory=list)
    uncertainty_ko: NonEmptyText


class EnrichedConcept(StrictModel):
    """One Codex-authored concept proposal with paper-grounded provenance."""

    canonical_name: NonEmptyText
    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    content: ConceptContent
    provenance: AnalysisProvenance
    evidence: list[EvidenceReference] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    paper_relation: RelationType
    paper_relation_description: NonEmptyText
    prerequisites: list[str] = Field(default_factory=list)
    related_concepts: list[str] = Field(default_factory=list)


class ConceptEnrichmentArtifact(StrictModel):
    """Local Codex artifact consumed by the deterministic Phase 4 pipeline."""

    schema_version: Literal["concept-enrichment-v1"]
    stable_id: NonEmptyText
    analysis_sha256: NonEmptyText
    generated_by: Literal["codex-session"]
    concepts: list[EnrichedConcept]
    excluded_candidates: dict[str, NonEmptyText] = Field(default_factory=dict)


class WeeklyPaperInput(StrictModel):
    """Semantic input for one newly extracted paper; Python binds legacy artifacts."""

    schema_version: Literal["weekly-paper-v1"]
    stable_id: NonEmptyText
    document_sha256: NonEmptyText
    sections: SectionAnalysisCollection
    analysis: PaperAnalysisContent
    card: PaperCardFields
    concepts: list[EnrichedConcept]
    excluded_candidates: dict[str, NonEmptyText] = Field(default_factory=dict)


class PaperRelationCandidate(StrictModel):
    """Deterministic shortlist entry for later paper-to-paper judgment."""

    source_id: NonEmptyText
    target_id: NonEmptyText
    reasons: list[str]
    matched_fields: dict[str, list[str]] = Field(default_factory=dict)


class WikiRunRecord(StrictModel):
    """One Phase 4 catalog and static-wiki build outcome."""

    reference_week: NonEmptyText
    stable_id: NonEmptyText
    analysis_sha256: NonEmptyText
    concept_artifact_sha256: NonEmptyText
    created_concepts: list[str] = Field(default_factory=list)
    merged_concepts: list[str] = Field(default_factory=list)
    skipped_concepts: dict[str, str] = Field(default_factory=dict)
    ambiguous_concepts: dict[str, str] = Field(default_factory=dict)
    relations_created: int = Field(ge=0)
    relations_reused: int = Field(ge=0)
    paper_relation_candidates: int = Field(ge=0)
    paper_relation_candidate_reason: NonEmptyText
    changed_files: list[str] = Field(default_factory=list)
    idempotent: bool
    warnings: list[str] = Field(default_factory=list)
    api_token_usage: int = Field(default=0, ge=0)


class PendingArtifact(StrictModel):
    """One local Codex artifact required to resume a weekly run."""

    stable_id: str | None = None
    document_path: str | None = None
    document_sha256: str | None = None
    artifact_type: NonEmptyText
    artifact_path: NonEmptyText
    prompt_version: NonEmptyText
    schema_version: NonEmptyText
    status: Literal["missing", "invalid"]
    validation_error: str | None = None
    inputs: dict[str, str] = Field(default_factory=dict)


class PendingManifest(StrictModel):
    """Machine-readable API-free handshake for action-required artifacts."""

    reference_week: NonEmptyText
    status: Literal["action_required"] = "action_required"
    artifacts: list[PendingArtifact]
    concept_candidates: dict[str, list[str]] = Field(default_factory=dict)
    paper_candidates: list[PaperRelationCandidate] = Field(default_factory=list)
    # An empty mapping records a legacy request issued without a shortlist hash.
    issued_relation_inputs: dict[str, str] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    api_token_usage: int = 0


class WeeklyStage(StrictModel):
    """Hash-addressed state for one resumable weekly pipeline stage."""

    name: NonEmptyText
    status: Literal["pending", "running", "succeeded", "failed", "action_required", "skipped"]
    input_sha256: str | None = None
    output_sha256: str | None = None
    cache_path: str | None = None
    error: str | None = None


class WeeklyPipelineRun(StrictModel):
    """Deterministic stage state for a full five-paper weekly execution."""

    reference_week: NonEmptyText
    status: Literal["succeeded", "failed", "action_required"]
    extraction_sha256: NonEmptyText
    stages: list[WeeklyStage]
    selected_ids: list[NonEmptyText]
    report_path: str | None = None
    processed_count: int = Field(default=0, ge=0)
    api_token_usage: int = 0
    relation_keys: list[tuple[str, str, ResearchRelationType]] | None = None
    legacy_relation_shortlist: bool = Field(default=False, exclude_if=lambda value: not value)

    def recorded_analysis_hashes(self) -> set[str]:
        """Return the analysis bundle digests recorded by its producing and consuming stages."""
        hashes = set()
        for stage in self.stages:
            if stage.name == "analysis_artifacts":
                digest = stage.output_sha256
            elif stage.name in {"analysis_validation", "paper_cards"}:
                digest = stage.input_sha256
            else:
                continue
            if digest is not None:
                hashes.add(digest)
        return hashes


class ResearchRelationsArtifact(StrictModel):
    """Codex judgments constrained to a deterministic paper shortlist."""

    schema_version: Literal["research-relations-v1"]
    reference_week: NonEmptyText
    shortlist_sha256: NonEmptyText
    relations: list[ResearchRelation] = Field(default_factory=list)
    no_relation_pairs: list[str] = Field(default_factory=list)


class WeeklyPaperSummary(StrictModel):
    """One selected paper's weekly synthesis entry."""

    stable_id: NonEmptyText
    summary_ko: NonEmptyText
    topic: NonEmptyText


class ReadingOrderItem(StrictModel):
    """Paper and concise pedagogical ordering rationale."""

    stable_id: NonEmptyText
    reason_ko: NonEmptyText


class WeeklySynthesis(StrictModel):
    """Codex-authored synthesis over exactly the validated weekly papers."""

    schema_version: Literal["weekly-synthesis-v1"]
    reference_week: NonEmptyText
    input_sha256: NonEmptyText
    papers: list[WeeklyPaperSummary]
    topic_groups: dict[str, list[str]]
    common_threads_ko: list[str]
    independent_threads_ko: list[str]
    reading_order: list[ReadingOrderItem]
    concept_updates: list[str]
    relation_summary_ko: list[str]
    unverified: list[str]


class StudyProvenance(StrEnum):
    """Origin of a study-guide explanation, shown explicitly in HTML."""

    PAPER_SUPPORTED = "paper_supported"
    SYNTHESIS = "synthesis"
    MODEL_BACKGROUND = "model_background"
    ILLUSTRATIVE_EXAMPLE = "illustrative_example"


class StudyPaperType(StrEnum):
    """Document shape used to select honest labels and coverage rules."""

    SYSTEM = "system"
    MODEL_ALGORITHM = "model_algorithm"
    AGENT_HARNESS = "agent_harness"
    THEORY_LITERATURE = "theory_literature"
    RESEARCH_AGENDA = "research_agenda"


class StudyExplanation(StrictModel):
    """Connected Korean explanation with an explicit evidence boundary."""

    title: NonEmptyText
    body_ko: NonEmptyText
    provenance: StudyProvenance
    evidence: list[EvidenceReference] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_evidence_by_provenance(self) -> "StudyExplanation":
        """Ground paper claims and keep background/example blocks ungrounded."""
        grounded = {
            StudyProvenance.PAPER_SUPPORTED,
            StudyProvenance.SYNTHESIS,
        }
        if self.provenance in grounded and not self.evidence:
            raise ValueError(f"{self.provenance.value} explanation requires evidence")
        if self.provenance not in grounded and self.evidence:
            raise ValueError(f"{self.provenance.value} explanation must not cite paper evidence")
        return self


class StudyMethodStep(StudyExplanation):
    """One ordered input-to-output method or argument step."""

    order: int = Field(ge=1)


class StudyResultInterpretation(StrictModel):
    """Reported value, evaluation condition, and deliberately scoped meaning."""

    label: NonEmptyText
    reported_value: NonEmptyText
    condition_ko: NonEmptyText
    meaning_ko: NonEmptyText
    provenance: Literal[StudyProvenance.PAPER_SUPPORTED, StudyProvenance.SYNTHESIS]
    evidence: list[EvidenceReference] = Field(min_length=1)


class StudyComparison(StrictModel):
    """One evidence-backed contrast with prior work or framing."""

    axis: NonEmptyText
    prior_approach_ko: NonEmptyText
    proposed_approach_ko: NonEmptyText
    provenance: Literal[StudyProvenance.PAPER_SUPPORTED, StudyProvenance.SYNTHESIS]
    evidence: list[EvidenceReference] = Field(min_length=1)


class StudySectionExplanation(StudyExplanation):
    """Deep explanation of one high-value original paper section."""

    section_order: int = Field(ge=0)
    section_title: NonEmptyText
    display_title_ko: NonEmptyText


class StudyGlossaryEntry(StrictModel):
    """Short term explanation with its source boundary kept visible."""

    term: NonEmptyText
    explanation_ko: NonEmptyText
    provenance: StudyProvenance
    evidence: list[EvidenceReference] = Field(default_factory=list)


class StudySelfCheck(StrictModel):
    """Question and answer used to verify conceptual understanding."""

    question_ko: NonEmptyText
    answer_ko: NonEmptyText


class StudyConceptLink(StrictModel):
    """Existing concept-wiki target and why it helps the reader."""

    slug: NonEmptyText
    name: NonEmptyText
    reason_ko: NonEmptyText


class StudyResearchLink(StrictModel):
    """Related paper link already present in the validated local catalog."""

    stable_id: NonEmptyText
    title: NonEmptyText
    relationship_ko: NonEmptyText


class StudyFlowNode(StrictModel):
    """Paper-specific node in a static explanatory flow."""

    node_id: NonEmptyText
    label_ko: NonEmptyText
    description_ko: NonEmptyText


class StudyFlowEdge(StrictModel):
    """Directed connection between two explanatory flow nodes."""

    source_id: NonEmptyText
    target_id: NonEmptyText
    label_ko: NonEmptyText


class StudyGuide(StrictModel):
    """Canonical detailed paper guide layered over validated local artifacts."""

    schema_version: Literal["study-guide-v2"]
    prompt_version: Literal["phase5.2-canonical-study-v1"]
    stable_id: NonEmptyText
    document_sha256: NonEmptyText
    analysis_sha256: NonEmptyText
    paper_card_sha256: NonEmptyText
    concept_catalog_sha256: NonEmptyText
    paper_type: StudyPaperType
    intended_audience: NonEmptyText
    assumed_prerequisites: list[NonEmptyText] = Field(min_length=1)
    quick_read: StudyExplanation
    prerequisite_explanations: list[StudyExplanation] = Field(min_length=1)
    context_and_motivation: list[StudyExplanation] = Field(min_length=1)
    prior_approach_or_context: list[StudyExplanation] = Field(min_length=1)
    core_idea: list[StudyExplanation] = Field(min_length=1)
    method_or_argument_walkthrough: list[StudyMethodStep] = Field(min_length=1)
    flow_nodes: list[StudyFlowNode] = Field(min_length=2)
    flow_edges: list[StudyFlowEdge] = Field(min_length=1)
    evaluation_or_evidence_walkthrough: list[StudyExplanation] = Field(min_length=1)
    result_interpretations: list[StudyResultInterpretation] = Field(min_length=1)
    comparison_with_prior_work: list[StudyComparison] = Field(min_length=1)
    author_conclusion: StudyExplanation
    codex_interpretation: StudyExplanation
    limitations_and_scope: list[StudyExplanation] = Field(min_length=1)
    major_section_explanations: list[StudySectionExplanation] = Field(min_length=1)
    glossary: list[StudyGlossaryEntry] = Field(min_length=1)
    self_check_questions: list[StudySelfCheck] = Field(min_length=1)
    further_reading_concepts: list[StudyConceptLink] = Field(min_length=1)
    related_papers: list[StudyResearchLink] = Field(default_factory=list)
    unverified: list[NonEmptyText]


WeeklyDigest.model_rebuild()
ConceptRecord.model_rebuild()
