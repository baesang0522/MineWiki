import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from paper_review.analysis_pipeline import AnalysisPipelineError, run_analysis
from paper_review.config import AppSettings, load_settings
from paper_review.extractors.parsing import parse_markdown
from paper_review.llm.base import LLMError, StructuredRequest, StructuredResponse
from paper_review.llm.batching import build_section_batches
from paper_review.llm.evidence import EvidenceValidationError, validate_analysis_evidence
from paper_review.models import (
    AnalysisProvenance,
    AnalysisStatement,
    ClaimCategory,
    DocumentManifest,
    DocumentSection,
    DocumentSectionType,
    DocumentSource,
    EvidenceReference,
    PaperAnalysisContent,
    PaperDocument,
    TokenUsage,
)
from paper_review.storage.analysis_store import AnalysisStore, analysis_cache_key
from paper_review.storage.document_store import DocumentStore

PROJECT_ROOT = Path(__file__).parents[1]
DOCUMENT_FIXTURES = Path(__file__).parent / "fixtures/documents"


def document_with_sections(sections: list[DocumentSection]) -> PaperDocument:
    return PaperDocument(
        stable_id="arxiv:2608.16157",
        title="FreeToken <unsafe>",
        source=DocumentSource.HUGGINGFACE_MARKDOWN,
        source_url="https://arxiv.org/abs/2608.16157",
        source_sha256="a" * 64,
        extracted_at=datetime(2026, 9, 1, tzinfo=UTC),
        parser_name="fixture",
        parser_version="v1",
        sections=sections,
        body_characters=sum(len(item.text) for item in sections),
    )


def test_batching_preserves_priority_locations_and_bounds_supplementary_text() -> None:
    sections = [
        DocumentSection(
            title="Appendix A",
            section_type=DocumentSectionType.APPENDIX,
            order=0,
            line_start=1,
            line_end=2,
            text="appendix detail",
        ),
        DocumentSection(
            title="References",
            section_type=DocumentSectionType.REFERENCES,
            order=1,
            line_start=3,
            line_end=6,
            text="ref one. ref two. ref three.",
        ),
        DocumentSection(
            title="Method",
            section_type=DocumentSectionType.METHOD,
            order=2,
            line_start=7,
            line_end=12,
            text="first paragraph\n\nsecond paragraph\n\nthird paragraph",
        ),
    ]
    batches = build_section_batches(
        document_with_sections(sections), character_limit=35, reference_limit=18, appendix_limit=0
    )
    chunks = [chunk for batch in batches for chunk in batch.chunks]
    assert chunks[0].section_order == 2
    assert [item.chunk_index for item in chunks if item.section_order == 2] == [0, 1]
    assert not any(item.section_type == DocumentSectionType.APPENDIX for item in chunks)
    reference_batches = [
        batch for batch in batches if batch.chunks[0].section_type == DocumentSectionType.REFERENCES
    ]
    assert len(reference_batches) == 1 and len(reference_batches[0].chunks) == 1
    assert reference_batches[0].chunks[0].text == "ref one. ref two."
    assert all(item.line_start == 7 for item in chunks if item.section_order == 2)


def evidence(document: PaperDocument, excerpt: str | None = None) -> EvidenceReference:
    section = next(item for item in document.sections if item.text.strip())
    return EvidenceReference(
        section_order=section.order,
        section_title=section.title,
        source=document.source,
        excerpt=excerpt or section.text[:40],
        line_start=section.line_start,
        line_end=section.line_end,
        confidence=0.95,
        rationale="원문 직접 근거",
    )


def statement(document: PaperDocument, text: str = "핵심 방법을 제안한다") -> AnalysisStatement:
    return AnalysisStatement(
        text=text,
        category=ClaimCategory.AUTHOR_CLAIM,
        provenance=AnalysisProvenance.PAPER_SUPPORTED,
        evidence=[evidence(document)],
    )


def content(document: PaperDocument, *, invalid_number: bool = False) -> dict[str, object]:
    claim = statement(document, "처리량이 99 tok/s다" if invalid_number else "핵심 방법을 제안한다")
    return {
        "one_sentence_summary": "한 문장 요약",
        "abstract_ko": "한국어 초록",
        "problem_motivation": "문제와 동기",
        "contributions": [claim.model_dump(mode="json")],
        "section_summaries": [],
        "methods": [],
        "experiments": [],
        "results": [],
        "limitations": [],
        "author_claims": [claim.model_dump(mode="json")],
        "measured_results": [],
        "model_interpretations": [],
        "concept_candidates": [],
        "unverified": [],
        "conflicts": [],
    }


def test_models_and_evidence_reject_unknown_location_excerpt_and_number() -> None:
    document = document_with_sections(
        [
            DocumentSection(
                title="Abstract",
                section_type=DocumentSectionType.ABSTRACT,
                order=0,
                line_start=2,
                line_end=4,
                text="The method improves throughput to 42 tok/s.",
            )
        ]
    )
    valid = PaperAnalysisContent.model_validate(content(document))
    validate_analysis_evidence(valid, document)
    invalid = PaperAnalysisContent.model_validate(content(document, invalid_number=True))
    with pytest.raises(EvidenceValidationError, match="99 tok/s"):
        validate_analysis_evidence(invalid, document)
    broken = content(document)
    broken["unexpected"] = True
    with pytest.raises(ValidationError):
        PaperAnalysisContent.model_validate(broken)
    claim = statement(document).model_copy(
        update={"evidence": [evidence(document).model_copy(update={"excerpt": "not present"})]}
    )
    invalid_excerpt = PaperAnalysisContent.model_validate(
        {**content(document), "contributions": [claim.model_dump(mode="json")]}
    )
    with pytest.raises(EvidenceValidationError, match="excerpt"):
        validate_analysis_evidence(invalid_excerpt, document)
    missing = statement(document).model_copy(
        update={"evidence": [evidence(document).model_copy(update={"section_order": 99})]}
    )
    invalid_section = PaperAnalysisContent.model_validate(
        {**content(document), "contributions": [missing.model_dump(mode="json")]}
    )
    with pytest.raises(EvidenceValidationError, match="존재하지 않는"):
        validate_analysis_evidence(invalid_section, document)
    out_of_range = statement(document).model_copy(
        update={
            "evidence": [evidence(document).model_copy(update={"line_start": 1, "line_end": 999})]
        }
    )
    invalid_range = PaperAnalysisContent.model_validate(
        {**content(document), "contributions": [out_of_range.model_dump(mode="json")]}
    )
    with pytest.raises(EvidenceValidationError, match="범위 이탈"):
        validate_analysis_evidence(invalid_range, document)


class FakeProvider:
    name = "fake"
    supports_repair = True
    reasoning_effort = "not_recorded"

    def __init__(
        self,
        document: PaperDocument,
        *,
        model: str = "fake-model",
        invalid_first_synthesis: bool = False,
        always_invalid: bool = False,
        failure: str | None = None,
        cache_identity: str | None = None,
    ) -> None:
        self.document = document
        self.model = model
        self.invalid_first_synthesis = invalid_first_synthesis
        self.always_invalid = always_invalid
        self.failure = failure
        self.cache_identity = cache_identity or f"fixture:{model}:{failure or 'success'}"
        self.requests: list[StructuredRequest] = []
        self.synthesis_calls = 0

    def generate(self, request: StructuredRequest) -> StructuredResponse:
        self.requests.append(request)
        if self.failure:
            raise LLMError(self.failure)
        if request.schema_name == "section_batch_analysis":
            batch_index = json.loads(request.input_text)["batch_index"]
            payload: dict[str, object] = {
                "batch_index": batch_index,
                "section_summaries": [],
                "claims": [],
                "concept_candidates": [],
                "unverified": [],
                "conflicts": [],
            }
        else:
            self.synthesis_calls += 1
            payload = content(
                self.document,
                invalid_number=self.always_invalid
                or (self.invalid_first_synthesis and self.synthesis_calls == 1),
            )
        return StructuredResponse(payload, TokenUsage(input_tokens=10, output_tokens=5), "fake")


def workspace(tmp_path: Path) -> tuple[AppSettings, PaperDocument, bytes]:
    (tmp_path / "config").mkdir()
    (tmp_path / "catalog").mkdir()
    (tmp_path / "src/paper_review/rendering").mkdir(parents=True)
    shutil.copy(PROJECT_ROOT / "config/settings.yaml", tmp_path / "config/settings.yaml")
    shutil.copytree(PROJECT_ROOT / "prompts", tmp_path / "prompts")
    shutil.copytree(
        PROJECT_ROOT / "src/paper_review/rendering/templates",
        tmp_path / "src/paper_review/rendering/templates",
    )
    catalog = tmp_path / "catalog/processed_items.json"
    catalog.write_text('{"items": []}\n', encoding="utf-8")
    raw = (DOCUMENT_FIXTURES / "paper.md").read_bytes()
    document = parse_markdown(
        "arxiv:2608.16157",
        "FreeToken <unsafe>",
        "https://arxiv.org/abs/2608.16157",
        raw,
    )
    manifest = DocumentManifest(
        stable_id=document.stable_id,
        source_url=document.source_url,
        source=document.source,
        retrieved_at=datetime(2026, 9, 1, tzinfo=UTC),
        http_status=200,
        content_type="text/markdown; charset=utf-8",
        source_sha256=hashlib.sha256(raw).hexdigest(),
        source_bytes=len(raw),
        parser_name=document.parser_name,
        parser_version=document.parser_version,
    )
    settings = load_settings(tmp_path / "config/settings.yaml")
    settings = settings.model_copy(
        update={
            "collectors": settings.collectors.model_copy(
                update={
                    "extraction": settings.collectors.extraction.model_copy(
                        update={"min_body_characters": 100}
                    )
                }
            )
        }
    )
    DocumentStore(tmp_path, settings.paths.document_cache).save(manifest, raw, document)
    return settings, document, catalog.read_bytes()


def test_pipeline_repairs_once_caches_and_escapes_without_touching_catalog(tmp_path: Path) -> None:
    settings, document, catalog_before = workspace(tmp_path)
    settings = settings.model_copy(
        update={
            "analysis": settings.analysis.model_copy(
                update={
                    "provider": "fake",
                    "model": "fake-model",
                    "batch_character_limit": 2_000,
                }
            )
        }
    )
    provider = FakeProvider(document, invalid_first_synthesis=True, cache_identity="same-artifact")
    first = run_analysis(tmp_path, settings, "2026-W35", "2608.16157", provider)
    assert first.analysis.repair_attempted
    assert provider.synthesis_calls == 2
    assert "&lt;unsafe&gt;" in first.index_path.read_text(encoding="utf-8")
    assert (tmp_path / "catalog/processed_items.json").read_bytes() == catalog_before
    cache_directory = tmp_path / "cache/analysis"
    assert cache_directory.exists()

    cached_provider = FakeProvider(document, cache_identity="same-artifact")
    second = run_analysis(tmp_path, settings, "2026-W35", "2608.16157", cached_provider)
    assert second.cache_used and not cached_provider.requests
    assert second.analysis.document_sha256 == document.source_sha256

    changed = settings.model_copy(
        update={"analysis": settings.analysis.model_copy(update={"model": "fake-model-v2"})}
    )
    changed_provider = FakeProvider(document, model="fake-model-v2")
    third = run_analysis(tmp_path, changed, "2026-W35", "2608.16157", changed_provider)
    assert not third.cache_used and changed_provider.requests


def test_artifact_boundary_failure_records_non_success_without_cache(tmp_path: Path) -> None:
    failure = "artifact read error"
    settings, document, _ = workspace(tmp_path)
    settings = settings.model_copy(
        update={
            "analysis": settings.analysis.model_copy(
                update={"provider": "fake", "model": f"failure-{failure}"}
            )
        }
    )
    provider = FakeProvider(document, model=f"failure-{failure}", failure=failure)
    with pytest.raises(AnalysisPipelineError, match=failure):
        run_analysis(tmp_path, settings, "2026-W35", "2608.16157", provider)
    assert not list((tmp_path / "cache/analysis").rglob("manifest.json"))
    run = next((tmp_path / "runs/analysis").rglob("*.json"))
    assert json.loads(run.read_text())["status"] == "failed"


def test_evidence_repair_is_attempted_at_most_once(tmp_path: Path) -> None:
    settings, document, _ = workspace(tmp_path)
    settings = settings.model_copy(
        update={
            "analysis": settings.analysis.model_copy(
                update={"provider": "fake", "model": "always-invalid"}
            )
        }
    )
    provider = FakeProvider(document, model="always-invalid", always_invalid=True)
    with pytest.raises(AnalysisPipelineError, match="99 tok/s"):
        run_analysis(tmp_path, settings, "2026-W35", "2608.16157", provider)
    assert provider.synthesis_calls == 2
    assert not list((tmp_path / "cache/analysis").rglob("manifest.json"))


def test_missing_document_is_rejected_before_analysis(tmp_path: Path) -> None:
    settings, document, _ = workspace(tmp_path)
    settings = settings.model_copy(
        update={
            "analysis": settings.analysis.model_copy(
                update={"provider": "fake", "model": "fake-model"}
            )
        }
    )
    provider = FakeProvider(document)
    with pytest.raises(AnalysisPipelineError, match="document.json"):
        run_analysis(tmp_path, settings, "2026-W35", "2608.00001", provider)
    assert not provider.requests


def test_quality_failure_happens_before_provider_call(tmp_path: Path) -> None:
    settings, document, _ = workspace(tmp_path)
    settings = settings.model_copy(
        update={
            "collectors": settings.collectors.model_copy(
                update={
                    "extraction": settings.collectors.extraction.model_copy(
                        update={"min_body_characters": 1_000}
                    )
                }
            ),
            "analysis": settings.analysis.model_copy(
                update={"provider": "fake", "model": "fake-model"}
            ),
        }
    )
    provider = FakeProvider(document)
    with pytest.raises(AnalysisPipelineError, match="품질 검증 실패"):
        run_analysis(tmp_path, settings, "2026-W35", "2608.16157", provider)
    assert not provider.requests


def test_cache_identity_changes_and_paper_directories_are_isolated(tmp_path: Path) -> None:
    base = {
        "document_sha256": "doc",
        "parser_version": "parser",
        "prompt_version": "prompt",
        "schema_version": "schema",
        "model": "model",
    }
    original = analysis_cache_key(base)
    for field in base:
        assert analysis_cache_key({**base, field: f"{base[field]}-changed"}) != original
    store = AnalysisStore(tmp_path, Path("cache/analysis"))
    assert store.directory("arxiv:2608.16157", original) != store.directory(
        "arxiv:2608.99999", original
    )
