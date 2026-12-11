"""Explicit, single-paper Phase 3 structured analysis orchestration."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from pydantic import BaseModel, ValidationError

from paper_review.config import AppSettings
from paper_review.extractors.parsing import ExtractionError, validate_quality
from paper_review.identifiers import normalize_arxiv_id
from paper_review.llm.base import LLMError, LLMProvider, StructuredRequest
from paper_review.llm.batching import (
    BATCHING_VERSION,
    SectionBatch,
    build_section_batches,
)
from paper_review.llm.evidence import EvidenceValidationError, validate_analysis_evidence
from paper_review.models import (
    AnalysisCacheManifest,
    AnalysisRunRecord,
    PaperAnalysis,
    PaperAnalysisContent,
    PaperDocument,
    SectionAnalysisCollection,
    SectionBatchAnalysis,
    TokenUsage,
)
from paper_review.rendering.analysis import AnalysisRenderer
from paper_review.resources import package_file
from paper_review.resources import templates as template_directory
from paper_review.storage.analysis_store import AnalysisStore, analysis_cache_key
from paper_review.storage.archive import verify_data
from paper_review.storage.document_store import DocumentStore, stable_path_slug
from paper_review.storage.json_store import atomic_write_model, resolve_in_workspace

SCHEMA_VERSION = "paper-analysis-v1"


class AnalysisPipelineError(RuntimeError):
    """Raised after recording a Phase 3 failure without creating success cache."""


@dataclass(frozen=True)
class AnalysisPipelineResult:
    """CLI-facing paths and cache/call outcome for one analyzed paper."""

    index_path: Path
    run_path: Path
    analysis: PaperAnalysis
    cache_used: bool
    batch_count: int


def _model_schema(model: type[BaseModel]) -> dict[str, object]:
    return cast(dict[str, object], model.model_json_schema())


def _load_prompt(root: Path, settings: AppSettings, filename: str) -> str:
    path = (
        package_file(f"prompts/{filename}")
        if settings.paths.prompts == Path("src/paper_review/resources/prompts")
        else resolve_in_workspace(root, settings.paths.prompts / filename)
    )
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise AnalysisPipelineError(f"분석 프롬프트를 읽을 수 없습니다: {path}") from exc
    if not value:
        raise AnalysisPipelineError(f"분석 프롬프트가 비어 있습니다: {path}")
    return value


def _stable_id(value: str) -> str:
    arxiv_id = normalize_arxiv_id(value)
    if arxiv_id is None:
        raise AnalysisPipelineError("--analyze-paper에는 유효한 arXiv ID가 필요합니다")
    return f"arxiv:{arxiv_id}"


def _load_document(root: Path, settings: AppSettings, stable_id: str) -> PaperDocument:
    store = DocumentStore(root, settings.paths.document_cache)
    if store.directory(stable_id).exists():
        stored = store.load(stable_id)
    else:
        relative = settings.paths.papers / stable_path_slug(stable_id) / "document"
        directory = resolve_in_workspace(root, relative)
        stored = None
        if directory.is_dir():
            archive = verify_data(root)
            for name in ("manifest.json", "document.json"):
                archive.require((relative / name).relative_to("data"))
            stored = store.load(stable_id, source_directory=directory)
            if stored is not None:
                archive.require((relative / store.source_filename(stored[0])).relative_to("data"))
    if stored is None or stored[2] is None:
        raise AnalysisPipelineError(
            f"Phase 2 document.json을 찾거나 검증할 수 없습니다: {stable_id}"
        )
    document = stored[2]
    try:
        validate_quality(document, settings.collectors.extraction.min_body_characters)
    except ExtractionError as exc:
        raise AnalysisPipelineError(f"Phase 2 추출 품질 검증 실패: {exc}") from exc
    return document


def _batches(document: PaperDocument, settings: AppSettings) -> tuple[SectionBatch, ...]:
    config = settings.analysis
    batches = build_section_batches(
        document,
        config.batch_character_limit,
        config.reference_character_limit,
        config.appendix_character_limit,
    )
    if not batches:
        raise AnalysisPipelineError("분석할 본문 섹션이 없습니다")
    return batches


def _batch_input(document: PaperDocument, batch: SectionBatch) -> str:
    payload = {
        "paper": {
            "stable_id": document.stable_id,
            "title": document.title,
            "source": document.source.value,
        },
        "batch_index": batch.index,
        "sections": [
            {
                "section_order": item.section_order,
                "section_title": item.section_title,
                "section_type": item.section_type.value,
                "chunk_index": item.chunk_index,
                "line_start": item.line_start,
                "line_end": item.line_end,
                "page_start": item.page_start,
                "page_end": item.page_end,
                "text": item.text,
            }
            for item in batch.chunks
        ],
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _add_usage(left: TokenUsage, right: TokenUsage) -> TokenUsage:
    return TokenUsage(
        input_tokens=left.input_tokens + right.input_tokens,
        output_tokens=left.output_tokens + right.output_tokens,
        reasoning_tokens=left.reasoning_tokens + right.reasoning_tokens,
        cached_input_tokens=left.cached_input_tokens + right.cached_input_tokens,
        total_tokens=left.total_tokens + right.total_tokens,
    )


def _prompt_version(section: str, synthesis: str, repair: str) -> str:
    schemas = json.dumps(
        {
            "section": SectionBatchAnalysis.model_json_schema(),
            "synthesis": PaperAnalysisContent.model_json_schema(),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    joined = "\0".join((section, synthesis, repair, SCHEMA_VERSION, schemas))
    return hashlib.sha256(joined.encode()).hexdigest()


def _cache_identity(
    document: PaperDocument,
    settings: AppSettings,
    prompt_version: str,
    analysis_input_version: str,
) -> dict[str, str]:
    return {
        "document_sha256": document.source_sha256,
        "parser_name": document.parser_name,
        "parser_version": document.parser_version,
        "batching_version": BATCHING_VERSION,
        "prompt_version": prompt_version,
        "schema_version": SCHEMA_VERSION,
        "provider": settings.analysis.provider,
        "model": settings.analysis.model,
        "reasoning_effort": settings.analysis.reasoning_effort,
        "analysis_input_version": analysis_input_version,
    }


def _write_run(
    root: Path,
    settings: AppSettings,
    week: str,
    stable_id: str,
    record: AnalysisRunRecord,
) -> Path:
    path = resolve_in_workspace(
        root,
        Path(".local/logs/analysis") / f"{week}.json",
    )
    atomic_write_model(path, record)
    return path


def run_analysis(
    root: Path,
    settings: AppSettings,
    week: str,
    paper_id: str,
    provider: LLMProvider,
) -> AnalysisPipelineResult:
    """Analyze one cached document in section calls plus one synthesis and optional repair."""
    started_at = datetime.now(UTC)
    expected_provider = (
        settings.analysis.provider,
        settings.analysis.model,
        settings.analysis.reasoning_effort,
    )
    actual_provider = (provider.name, provider.model, provider.reasoning_effort)
    if actual_provider != expected_provider:
        raise AnalysisPipelineError(
            "provider/model/reasoning 설정과 주입된 provider가 일치하지 않습니다"
        )
    stable_id = _stable_id(paper_id)
    document = _load_document(root, settings, stable_id)
    batches = _batches(document, settings)
    section_prompt = _load_prompt(root, settings, "paper_analysis.txt")
    synthesis_prompt = _load_prompt(root, settings, "paper_synthesis.txt")
    repair_prompt = _load_prompt(root, settings, "paper_repair.txt")
    prompt_version = _prompt_version(section_prompt, synthesis_prompt, repair_prompt)
    identity = _cache_identity(document, settings, prompt_version, provider.cache_identity)
    cache_key = analysis_cache_key(identity)
    store = AnalysisStore(root, settings.paths.analysis_cache)
    cached = store.load(stable_id, cache_key)
    report_directory = resolve_in_workspace(root, settings.paths.reports / "analysis" / week)
    if cached is not None:
        _, _, analysis = cached
        index_path = AnalysisRenderer(template_directory(root, settings.paths.templates)).render(
            analysis, report_directory, cache_used=True
        )
        record = AnalysisRunRecord(
            reference_week=week,
            stable_id=stable_id,
            started_at=started_at,
            completed_at=datetime.now(UTC),
            status="succeeded",
            cache_used=True,
            cache_key=cache_key,
            batch_count=len(batches),
            provider=provider.name,
            model=provider.model,
            reasoning_effort=provider.reasoning_effort,
            usage=TokenUsage(),
            report_path=str(index_path.relative_to(root)),
        )
        run_path = _write_run(root, settings, week, stable_id, record)
        return AnalysisPipelineResult(index_path, run_path, analysis, True, len(batches))

    usage = TokenUsage()
    try:
        batch_analyses: list[SectionBatchAnalysis] = []
        for batch in batches:
            response = provider.generate(
                StructuredRequest(
                    schema_name="section_batch_analysis",
                    instructions=section_prompt,
                    input_text=_batch_input(document, batch),
                    schema=_model_schema(SectionBatchAnalysis),
                )
            )
            usage = _add_usage(usage, response.usage)
            value = SectionBatchAnalysis.model_validate(response.payload)
            if value.batch_index != batch.index:
                raise AnalysisPipelineError(
                    f"섹션 분석 batch_index 불일치: {value.batch_index} != {batch.index}"
                )
            batch_analyses.append(value)

        synthesis_input = json.dumps(
            {
                "paper": {"stable_id": stable_id, "title": document.title},
                "section_analyses": [item.model_dump(mode="json") for item in batch_analyses],
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        response = provider.generate(
            StructuredRequest(
                schema_name="paper_analysis_content",
                instructions=synthesis_prompt,
                input_text=synthesis_input,
                schema=_model_schema(PaperAnalysisContent),
            )
        )
        usage = _add_usage(usage, response.usage)
        content = PaperAnalysisContent.model_validate(response.payload)
        repair_attempted = False
        try:
            validate_analysis_evidence(content, document)
        except EvidenceValidationError as evidence_error:
            if not provider.supports_repair:
                raise AnalysisPipelineError(
                    f"Codex artifact 근거 검증 실패: {evidence_error}"
                ) from evidence_error
            repair_attempted = True
            repair_input = json.dumps(
                {
                    "errors": list(evidence_error.errors),
                    "previous_analysis": content.model_dump(mode="json"),
                    "evidence_catalog": [
                        json.loads(_batch_input(document, batch)) for batch in batches
                    ],
                },
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            response = provider.generate(
                StructuredRequest(
                    schema_name="paper_analysis_repair",
                    instructions=repair_prompt,
                    input_text=repair_input,
                    schema=_model_schema(PaperAnalysisContent),
                )
            )
            usage = _add_usage(usage, response.usage)
            content = PaperAnalysisContent.model_validate(response.payload)
            validate_analysis_evidence(content, document)

        analysis = PaperAnalysis.model_validate(
            {
                **content.model_dump(mode="json"),
                "stable_id": stable_id,
                "title": document.title,
                "document_source": document.source,
                "document_source_url": document.source_url,
                "document_sha256": document.source_sha256,
                "parser_name": document.parser_name,
                "parser_version": document.parser_version,
                "provider": provider.name,
                "model": provider.model,
                "reasoning_effort": provider.reasoning_effort,
                "analysis_input_version": provider.cache_identity,
                "schema_version": SCHEMA_VERSION,
                "prompt_version": prompt_version,
                "batching_version": BATCHING_VERSION,
                "generated_at": datetime.now(UTC),
                "usage": usage,
                "repair_attempted": repair_attempted,
            }
        )
        collection = SectionAnalysisCollection(items=batch_analyses)
        manifest = AnalysisCacheManifest(
            cache_key=cache_key,
            stable_id=stable_id,
            document_sha256=document.source_sha256,
            parser_name=document.parser_name,
            parser_version=document.parser_version,
            batching_version=BATCHING_VERSION,
            prompt_version=prompt_version,
            schema_version=SCHEMA_VERSION,
            provider=provider.name,
            model=provider.model,
            reasoning_effort=provider.reasoning_effort,
            analysis_input_version=provider.cache_identity,
            created_at=datetime.now(UTC),
            batch_count=len(batches),
        )
        store.save(manifest, collection, analysis)
    except (LLMError, ValidationError, EvidenceValidationError, AnalysisPipelineError) as exc:
        record = AnalysisRunRecord(
            reference_week=week,
            stable_id=stable_id,
            started_at=started_at,
            completed_at=datetime.now(UTC),
            status="failed",
            cache_used=False,
            cache_key=cache_key,
            batch_count=len(batches),
            provider=provider.name,
            model=provider.model,
            reasoning_effort=provider.reasoning_effort,
            usage=usage,
            error=str(exc),
        )
        _write_run(root, settings, week, stable_id, record)
        raise AnalysisPipelineError(str(exc)) from exc

    index_path = AnalysisRenderer(template_directory(root, settings.paths.templates)).render(
        analysis, report_directory, cache_used=False
    )
    record = AnalysisRunRecord(
        reference_week=week,
        stable_id=stable_id,
        started_at=started_at,
        completed_at=datetime.now(UTC),
        status="succeeded",
        cache_used=False,
        cache_key=cache_key,
        batch_count=len(batches),
        provider=provider.name,
        model=provider.model,
        reasoning_effort=provider.reasoning_effort,
        usage=analysis.usage,
        report_path=str(index_path.relative_to(root)),
    )
    run_path = _write_run(root, settings, week, stable_id, record)
    return AnalysisPipelineResult(index_path, run_path, analysis, False, len(batches))
