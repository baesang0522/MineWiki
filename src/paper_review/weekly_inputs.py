"""Project one source-bound Codex response into the existing analysis formats."""

from pathlib import Path

from paper_review.models import (
    ConceptEnrichmentArtifact,
    EvidenceBoundValue,
    PaperAnalysisContent,
    PaperCardInput,
    PaperDocument,
    WeeklyPaperInput,
)
from paper_review.storage.json_store import atomic_write_model, load_model
from paper_review.study_guide import file_sha256


def projected_analysis(paper: WeeklyPaperInput) -> PaperAnalysisContent:
    """Return the analysis that a weekly response contributes to the staged files."""
    analysis = paper.analysis
    if not analysis.section_summaries:
        summaries = [
            summary for batch in paper.sections.items for summary in batch.section_summaries
        ]
        return analysis.model_copy(update={"section_summaries": summaries})
    return analysis


def stage_paper_input(path: Path, directory: Path, document: PaperDocument) -> None:
    """Create compatibility files in staging; reject a response for a different source."""
    paper = load_model(path, WeeklyPaperInput)
    if paper.stable_id != document.stable_id or paper.document_sha256 != document.source_sha256:
        raise ValueError(f"주간 논문 입력과 원문 ID 또는 SHA가 다릅니다: {path}")
    analysis = projected_analysis(paper)
    analysis_path = directory / "paper-analysis.json"
    atomic_write_model(analysis_path, analysis)
    atomic_write_model(directory / "section-analyses.json", paper.sections)
    digest = file_sha256(analysis_path)
    card = paper.card
    if not card.conclusions:
        card.conclusions = [
            EvidenceBoundValue(value=s.text, evidence=s.evidence) for s in analysis.results
        ]
    if not card.limitations:
        card.limitations = [
            EvidenceBoundValue(value=s.text, evidence=s.evidence) for s in analysis.limitations
        ]
    atomic_write_model(
        directory / "paper-card-input.json",
        PaperCardInput(
            **card.model_dump(),
            stable_id=paper.stable_id,
            analysis_sha256=digest,
            schema_version="paper-card-input-v1",
        ),
    )
    atomic_write_model(
        directory / "concept-enrichment.json",
        ConceptEnrichmentArtifact(
            schema_version="concept-enrichment-v1",
            stable_id=paper.stable_id,
            analysis_sha256=digest,
            generated_by="codex-session",
            concepts=paper.concepts,
            excluded_candidates=paper.excluded_candidates,
        ),
    )
