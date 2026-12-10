"""Deterministic evidence validation against a normalized Phase 2 document."""

import re
import unicodedata

from paper_review.models import (
    AnalysisProvenance,
    AnalysisStatement,
    ClaimCategory,
    EvidenceReference,
    PaperAnalysisContent,
    PaperDocument,
    SectionSummary,
)

_NUMBER_WITH_UNIT = re.compile(
    r"(?<!\w)[+-]?(?:\d+(?:[.,]\d+)?)(?:\s?(?:%|×|x|ms|s|GB|GiB|MB|tok/s|tokens?))?",
    re.IGNORECASE,
)


class EvidenceValidationError(ValueError):
    """Raised with all deterministic evidence failures suitable for one repair call."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = tuple(errors)
        super().__init__("; ".join(errors))


def normalize_evidence_text(value: str) -> str:
    """Normalize Unicode and whitespace without weakening substring verification."""
    normalized = unicodedata.normalize("NFKC", value)
    return " ".join(normalized.split()).casefold()


def _reference_errors(reference: EvidenceReference, document: PaperDocument) -> list[str]:
    if reference.section_order >= len(document.sections):
        return [f"존재하지 않는 section_order={reference.section_order}"]
    section = document.sections[reference.section_order]
    errors: list[str] = []
    if reference.section_title != section.title:
        errors.append(f"section {section.order} 제목 불일치")
    if reference.source != document.source:
        errors.append(f"section {section.order} 원문 형식 불일치")
    if reference.line_start is not None:
        if section.line_start is None or section.line_end is None:
            errors.append(f"section {section.order}에는 줄 범위가 없음")
        elif not (
            section.line_start <= reference.line_start <= reference.line_end <= section.line_end  # type: ignore[operator]
        ):
            errors.append(f"section {section.order} 줄 범위 이탈")
    if reference.page_start is not None:
        if section.page_start is None or section.page_end is None:
            errors.append(f"section {section.order}에는 페이지 범위가 없음")
        elif not (
            section.page_start <= reference.page_start <= reference.page_end <= section.page_end  # type: ignore[operator]
        ):
            errors.append(f"section {section.order} 페이지 범위 이탈")
    if normalize_evidence_text(reference.excerpt) not in normalize_evidence_text(section.text):
        errors.append(f"section {section.order}에서 excerpt를 찾을 수 없음")
    return errors


def validate_evidence_references(
    references: list[EvidenceReference], document: PaperDocument
) -> None:
    """Validate standalone Phase 4 evidence with the Phase 3 location rules."""
    errors = [error for item in references for error in _reference_errors(item, document)]
    if errors:
        raise EvidenceValidationError(errors)


def section_summary_errors(summaries: list[SectionSummary], document: PaperDocument) -> list[str]:
    """Check each summary's own section identity and its evidence locations."""
    errors = []
    for index, summary in enumerate(summaries):
        label = f"section_summaries[{index}]"
        if summary.section_order >= len(document.sections):
            errors.append(f"{label}: 존재하지 않는 섹션")
            continue
        if summary.section_title != document.sections[summary.section_order].title:
            errors.append(f"{label}: 섹션 제목 불일치")
        for reference in summary.evidence:
            errors.extend(f"{label}: {error}" for error in _reference_errors(reference, document))
    return errors


def _statement_errors(
    label: str, statement: AnalysisStatement, document: PaperDocument
) -> list[str]:
    errors: list[str] = []
    if statement.provenance == AnalysisProvenance.PAPER_SUPPORTED and not statement.evidence:
        errors.append(f"{label}: paper_supported 진술에 근거가 없음")
    for reference in statement.evidence:
        errors.extend(f"{label}: {error}" for error in _reference_errors(reference, document))
    numbers = _NUMBER_WITH_UNIT.findall(statement.text)
    excerpts = normalize_evidence_text(" ".join(item.excerpt for item in statement.evidence))
    for number in numbers:
        if normalize_evidence_text(number) not in excerpts:
            errors.append(f"{label}: 숫자/단위 {number!r}가 근거 excerpt에 없음")
    return errors


def validate_analysis_evidence(analysis: PaperAnalysisContent, document: PaperDocument) -> None:
    """Validate locations, excerpts, core evidence, numeric claims, and categories."""
    errors: list[str] = []
    statement_groups = {
        "contributions": analysis.contributions,
        "methods": analysis.methods,
        "experiments": analysis.experiments,
        "results": analysis.results,
        "limitations": analysis.limitations,
        "author_claims": analysis.author_claims,
        "measured_results": analysis.measured_results,
        "model_interpretations": analysis.model_interpretations,
    }
    for group, statements in statement_groups.items():
        for index, statement in enumerate(statements):
            errors.extend(_statement_errors(f"{group}[{index}]", statement, document))
            if group in {"contributions", "results", "limitations"}:
                if statement.provenance != AnalysisProvenance.PAPER_SUPPORTED:
                    errors.append(f"{group}[{index}]: 핵심 항목은 paper_supported여야 함")
                if not statement.evidence:
                    errors.append(f"{group}[{index}]: 핵심 항목에 근거가 없음")
    expected = {
        "author_claims": ClaimCategory.AUTHOR_CLAIM,
        "measured_results": ClaimCategory.MEASURED_RESULT,
        "model_interpretations": ClaimCategory.MODEL_INTERPRETATION,
    }
    for group, category in expected.items():
        for index, statement in enumerate(statement_groups[group]):
            if statement.category != category:
                errors.append(f"{group}[{index}]: category가 {category.value}가 아님")
    errors.extend(section_summary_errors(analysis.section_summaries, document))
    for index, concept in enumerate(analysis.concept_candidates):
        if concept.provenance == AnalysisProvenance.PAPER_SUPPORTED and not concept.evidence:
            errors.append(f"concept_candidates[{index}]: paper_supported 근거가 없음")
        for reference in concept.evidence:
            errors.extend(
                f"concept_candidates[{index}]: {error}"
                for error in _reference_errors(reference, document)
            )
    if errors:
        raise EvidenceValidationError(errors)
