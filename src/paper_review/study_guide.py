"""Validate canonical StudyGuide artifacts and prepare safe display evidence."""

import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from paper_review.llm.evidence import normalize_evidence_text, validate_evidence_references
from paper_review.models import (
    ConceptsCatalog,
    EvidenceReference,
    PaperDocument,
    StudyExplanation,
    StudyGlossaryEntry,
    StudyGuide,
    StudyPaperType,
    StudyProvenance,
)
from paper_review.storage.json_store import load_model, resolve_in_workspace

_NUMBER = re.compile(r"(?<!\w)[+-]?\d+(?:[.,]\d+)?(?:\s?(?:%|ms|s|GB|tok/s))?", re.I)
_BACKGROUND_CLAIM = re.compile(r"(?:논문|저자|FreeToken).{0,30}(?:보고|입증|제안|증명)")
_RAW_LATEX = re.compile(r"\\(?:star|times|mathcal|mathrm|displaystyle)\b")
_REGRESSION_PHRASES = ("Routing-dependent cache 제어와 CPU branch", "q ⋆ q\\star")


@dataclass(frozen=True)
class StudyProfile:
    """Paper-specific deterministic coverage contract."""

    paper_type: StudyPaperType
    method_markers: tuple[str, ...]
    result_markers: tuple[str, ...]
    minimum_sections: int
    minimum_korean_characters: int


_PROFILES = {
    "arxiv:2608.09888": StudyProfile(
        StudyPaperType.MODEL_ALGORITHM,
        ("recurrent memory", "latent workspace", "demonstration", "query", "pass@2", "proprietary"),
        ("29.5% pass@2", "$0.00070/task", "48/48", "1/24", "96/96", "18.5-point"),
        8,
        4_500,
    ),
    "arxiv:2608.16157": StudyProfile(
        StudyPaperType.SYSTEM,
        ("prefill", "decode", "expert cache", "cpu", "cuda graph", "pcie", "partial result"),
        (
            "77–83 tok/s",
            "22–25 tok/s",
            "12%",
            "44 s",
            "150 s",
            "6.7k tok/s",
            "16%/39%",
            "39.3 tok/s",
        ),
        12,
        6_000,
    ),
    "arxiv:2608.23552": StudyProfile(
        StudyPaperType.AGENT_HARNESS,
        ("persistent state", "repl", "subagent", "continual", "refinement", "lifecycle"),
        ("30%→95.5%", "23.4M tokens", "24/196", "149 waves / 633 subagents", "불확실성 구간 없음"),
        8,
        4_500,
    ),
    "arxiv:2608.10327": StudyProfile(
        StudyPaperType.THEORY_LITERATURE,
        ("preference", "value", "utility", "thin", "thick", "situated", "snowball", "rubric"),
        ("79%", "90%", "82%/9%", "29/94와 77%", "53%/66%/3%", "91%", "87%"),
        7,
        4_500,
    ),
    "arxiv:2608.25924": StudyProfile(
        StudyPaperType.RESEARCH_AGENDA,
        (
            "research agenda",
            "perspective",
            "scaling",
            "continual",
            "embodiment",
            "active perception",
        ),
        ("통합 실험 없음", "복수 관점의 공통 축"),
        7,
        4_000,
    ),
}


class StudyGuideError(RuntimeError):
    """Raised before a canonical report can replace existing output."""


@dataclass(frozen=True)
class StudyGuideQuality:
    """Deterministic quality metrics for one validated guide."""

    korean_characters: int
    explanation_blocks: int
    provenance_counts: dict[str, int]
    covered_result_markers: list[str]
    section_orders: list[int]


@dataclass(frozen=True)
class DisplayEvidence:
    """Human-readable projection kept separate from the raw validation reference."""

    excerpt: str
    section_title: str
    location: str


def file_sha256(path: Path) -> str:
    """Return a stable byte hash used by artifact input locks."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def clean_display_text(value: str, *, limit: int | None = None) -> str:
    """Remove extractor duplication and raw TeX commands from visible text only."""
    text = value
    replacements = {"ℋ": "H", "ℳ": "M", "ℱ": "F", "𝒞": "C", "𝒢": "G", "⋆": "*"}
    for source, target in replacements.items():
        text = text.replace(source, target)
    text = re.sub(r"\\(?:mathcal|mathrm|mathbf|text)\{([^{}]*)\}", r"\1", text)
    text = text.replace(r"\times", "×").replace(r"\star", "*")
    text = text.replace(r"\displaystyle", "")
    text = re.sub(r"\\[A-Za-z]+", "", text)
    text = re.sub(r"([A-Za-z])\s+\1(?=\s|[,.;:)])", r"\1", text)
    text = re.sub(r"([A-Za-z])\s+\1(?=\s+[A-Za-z])", r"\1", text)
    text = re.sub(r"q\s*\*\s*q\s*\*", "q*", text, flags=re.I)
    text = text.replace("_{", " ").replace("^{", " ").replace("}", "")
    text = text.replace("$", "").replace("\\", "")
    text = " ".join(text.split())
    if limit is not None and len(text) > limit:
        shortened = text[:limit].rsplit(" ", 1)[0]
        text = f"{shortened}…"
    return text


def display_evidence(reference: EvidenceReference) -> DisplayEvidence:
    """Project one validated raw reference into safe, compact visible copy."""
    if reference.page_start is not None:
        end = reference.page_end or reference.page_start
        location = f"페이지 {reference.page_start}–{end}"
    else:
        location = f"줄 {reference.line_start}–{reference.line_end}"
    result = DisplayEvidence(
        excerpt=clean_display_text(reference.excerpt, limit=420),
        section_title=clean_display_text(reference.section_title),
        location=location,
    )
    visible = f"{result.excerpt} {result.section_title}"
    if _RAW_LATEX.search(visible):
        raise StudyGuideError("표시용 근거에 raw LaTeX 명령이 남았습니다")
    return result


def _all_explanations(guide: StudyGuide) -> list[StudyExplanation]:
    return [
        guide.quick_read,
        *guide.prerequisite_explanations,
        *guide.context_and_motivation,
        *guide.prior_approach_or_context,
        *guide.core_idea,
        *guide.method_or_argument_walkthrough,
        *guide.evaluation_or_evidence_walkthrough,
        guide.author_conclusion,
        guide.codex_interpretation,
        *guide.limitations_and_scope,
        *guide.major_section_explanations,
    ]


def commentary_parts(guide: StudyGuide) -> Iterable[str]:
    """Yield authored Korean commentary while excluding raw evidence excerpts."""
    for block in _all_explanations(guide):
        yield block.title
        yield block.body_ko
    for result in guide.result_interpretations:
        yield result.label
        yield result.condition_ko
        yield result.meaning_ko
    for comparison in guide.comparison_with_prior_work:
        yield comparison.axis
        yield comparison.prior_approach_ko
        yield comparison.proposed_approach_ko
    for flow_node in guide.flow_nodes:
        yield flow_node.label_ko
        yield flow_node.description_ko
    for flow_edge in guide.flow_edges:
        yield flow_edge.label_ko
    for entry in guide.glossary:
        yield entry.term
        yield entry.explanation_ko
    for self_check in guide.self_check_questions:
        yield self_check.question_ko
        yield self_check.answer_ko
    for concept_link in guide.further_reading_concepts:
        yield concept_link.reason_ko
    for research_link in guide.related_papers:
        yield research_link.relationship_ko
    yield from guide.unverified


def _validate_background(block: StudyExplanation | StudyGlossaryEntry) -> None:
    text = block.body_ko if isinstance(block, StudyExplanation) else block.explanation_ko
    if block.provenance == StudyProvenance.MODEL_BACKGROUND and _BACKGROUND_CLAIM.search(text):
        label = block.title if isinstance(block, StudyExplanation) else block.term
        raise StudyGuideError(f"model_background가 논문 주장처럼 표현됨: {label}")
    if block.provenance == StudyProvenance.ILLUSTRATIVE_EXAMPLE and "예시" not in text:
        raise StudyGuideError("교육용 예시는 본문에서 예시임을 명시해야 합니다")


def _validate_quantitative_text(text: str, evidence_text: str, label: str) -> None:
    evidence_normalized = normalize_evidence_text(evidence_text).replace(" ", "")
    for number in _NUMBER.findall(text):
        normalized = normalize_evidence_text(number).replace(" ", "")
        numeric = re.match(r"[+-]?\d+(?:[.,]\d+)?", normalized)
        unit = normalized[numeric.end() :] if numeric else ""
        exact_or_inherited_unit = normalized in evidence_normalized or bool(
            numeric
            and numeric.group() in evidence_normalized
            and (not unit or unit in evidence_normalized)
        )
        if not exact_or_inherited_unit:
            raise StudyGuideError(f"{label}: 숫자/단위 {number!r}가 근거에 없습니다")


def validate_study_guide(
    guide: StudyGuide,
    *,
    document_path: Path,
    analysis_path: Path,
    paper_card_path: Path,
    concept_catalog_path: Path,
    document: PaperDocument,
    concept_slugs: set[str],
) -> StudyGuideQuality:
    """Validate hashes, evidence, type-specific coverage, depth, and safe display."""
    profile = _PROFILES.get(guide.stable_id)
    if profile is None:
        profile = StudyProfile(guide.paper_type, (), (), 7, 4_500)
    if guide.paper_type != profile.paper_type:
        raise StudyGuideError(f"논문 유형 불일치: {guide.stable_id}")
    locked_concepts = concept_catalog_path
    if file_sha256(locked_concepts) != guide.concept_catalog_sha256:
        if not re.fullmatch(r"[a-f0-9]{64}", guide.concept_catalog_sha256):
            raise StudyGuideError("concept catalog SHA 형식 오류")
        locked_concepts = resolve_in_workspace(
            concept_catalog_path.parent,
            Path("snapshots") / f"{guide.concept_catalog_sha256}.json",
        )
        if not locked_concepts.is_file():
            raise StudyGuideError("concept catalog SHA snapshot이 없습니다")
        locked_slugs = {item.slug for item in load_model(locked_concepts, ConceptsCatalog).concepts}
        if any(item.slug not in locked_slugs for item in guide.further_reading_concepts):
            raise StudyGuideError("concept 링크가 잠긴 catalog에 없습니다")
    expected = {
        "document": (file_sha256(document_path), guide.document_sha256),
        "analysis": (file_sha256(analysis_path), guide.analysis_sha256),
        "paper card": (file_sha256(paper_card_path), guide.paper_card_sha256),
        "concept catalog": (file_sha256(locked_concepts), guide.concept_catalog_sha256),
    }
    mismatches = [name for name, values in expected.items() if values[0] != values[1]]
    if mismatches:
        raise StudyGuideError(f"입력 SHA 불일치: {', '.join(mismatches)}")

    explanations = _all_explanations(guide)
    for block in explanations:
        validate_evidence_references(block.evidence, document)
        _validate_background(block)
        for reference in block.evidence:
            display_evidence(reference)
    for entry in guide.glossary:
        grounded = entry.provenance in {
            StudyProvenance.PAPER_SUPPORTED,
            StudyProvenance.SYNTHESIS,
        }
        if grounded != bool(entry.evidence):
            raise StudyGuideError(f"glossary provenance/evidence 불일치: {entry.term}")
        validate_evidence_references(entry.evidence, document)
        _validate_background(entry)
    for result in guide.result_interpretations:
        validate_evidence_references(result.evidence, document)
        evidence_text = " ".join(reference.excerpt for reference in result.evidence)
        _validate_quantitative_text(result.reported_value, evidence_text, result.label)
    for comparison in guide.comparison_with_prior_work:
        validate_evidence_references(comparison.evidence, document)

    node_ids = [node.node_id for node in guide.flow_nodes]
    if len(node_ids) != len(set(node_ids)):
        raise StudyGuideError("flow node ID가 중복됩니다")
    for edge in guide.flow_edges:
        if edge.source_id not in node_ids or edge.target_id not in node_ids:
            raise StudyGuideError(
                f"flow edge endpoint가 없습니다: {edge.source_id}→{edge.target_id}"
            )

    authored_text = normalize_evidence_text(" ".join(commentary_parts(guide)))
    missing_method = [marker for marker in profile.method_markers if marker not in authored_text]
    if missing_method:
        raise StudyGuideError(f"논문 유형별 coverage 누락: {', '.join(missing_method)}")
    for phrase in _REGRESSION_PHRASES:
        if phrase in authored_text:
            raise StudyGuideError(f"금지된 혼합 표현이 남았습니다: {phrase}")
    if _RAW_LATEX.search(authored_text):
        raise StudyGuideError("사용자 설명에 raw LaTeX 명령이 남았습니다")

    for step in guide.method_or_argument_walkthrough:
        korean = len(re.findall(r"[가-힣]", step.body_ko))
        sentences = len([part for part in re.split(r"[.!?]", step.body_ko) if part.strip()])
        if korean < 70 or sentences < 3:
            raise StudyGuideError(f"방법/논증 단계가 충분히 설명되지 않음: {step.order}")

    reported = {item.reported_value for item in guide.result_interpretations}
    missing_results = sorted(set(profile.result_markers) - reported)
    if missing_results:
        raise StudyGuideError(f"주요 결과 coverage 누락: {', '.join(missing_results)}")
    if guide.paper_type == StudyPaperType.RESEARCH_AGENDA:
        numeric_results = [
            item.label
            for item in guide.result_interpretations
            if _NUMBER.search(item.reported_value)
        ]
        if numeric_results:
            raise StudyGuideError(f"research agenda에 가짜 정량 결과가 있습니다: {numeric_results}")

    section_orders = {item.section_order for item in guide.major_section_explanations}
    if len(section_orders) < profile.minimum_sections:
        raise StudyGuideError(f"주요 section coverage 부족: {len(section_orders)}")
    for item in guide.major_section_explanations:
        if item.section_order >= len(document.sections):
            raise StudyGuideError(f"존재하지 않는 section: {item.section_order}")
        section = document.sections[item.section_order]
        if item.section_title != section.title:
            raise StudyGuideError(f"section title 불일치: {item.section_order}")
        if len("".join(item.body_ko.split())) < 130:
            raise StudyGuideError(f"주요 section 해설이 너무 짧음: {item.section_order}")

    paragraphs = [
        normalize_evidence_text(paragraph)
        for text in commentary_parts(guide)
        for paragraph in text.split("\n\n")
        if len(normalize_evidence_text(paragraph)) >= 80
    ]
    if any(count > 1 for count in Counter(paragraphs).values()):
        raise StudyGuideError("동일한 긴 설명 문단이 반복됩니다")
    korean_characters = sum(len(re.findall(r"[가-힣]", text)) for text in commentary_parts(guide))
    if korean_characters < profile.minimum_korean_characters:
        raise StudyGuideError(f"한국어 해설 본문이 너무 짧음: {korean_characters}자")
    missing_concepts = sorted(
        item.slug for item in guide.further_reading_concepts if item.slug not in concept_slugs
    )
    if missing_concepts:
        raise StudyGuideError(f"존재하지 않는 concept 링크: {', '.join(missing_concepts)}")

    provenance_counts = Counter(
        [block.provenance.value for block in explanations]
        + [item.provenance.value for item in guide.result_interpretations]
        + [item.provenance.value for item in guide.comparison_with_prior_work]
        + [item.provenance.value for item in guide.glossary]
    )
    return StudyGuideQuality(
        korean_characters=korean_characters,
        explanation_blocks=(
            len(explanations)
            + len(guide.result_interpretations)
            + len(guide.comparison_with_prior_work)
            + len(guide.glossary)
        ),
        provenance_counts=dict(sorted(provenance_counts.items())),
        covered_result_markers=sorted(reported),
        section_orders=sorted(section_orders),
    )
