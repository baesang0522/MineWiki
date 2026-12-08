"""Offline Phase 4 concept-catalog merge and static wiki build."""

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from paper_review.config import AppSettings
from paper_review.identifiers import normalize_arxiv_id, normalize_doi
from paper_review.knowledge.catalog import (
    concept_index,
    concept_slug,
    matching_slugs,
    resolve_endpoint_id,
    shortlist_paper_relations,
)
from paper_review.llm.evidence import (
    EvidenceValidationError,
    validate_analysis_evidence,
    validate_evidence_references,
)
from paper_review.models import (
    AnalysisProvenance,
    ConceptEnrichmentArtifact,
    ConceptRecord,
    ConceptsCatalog,
    EvidenceBoundValue,
    ExtractionRunRecord,
    PaperAnalysisContent,
    PaperCandidate,
    PaperCard,
    PaperCardInput,
    PaperDocument,
    RelationGenerationMethod,
    RelationsCatalog,
    RelationVerificationStatus,
    ResearchRelation,
    ResearchRelationType,
    SectionAnalysisCollection,
    WikiRunRecord,
)
from paper_review.news_models import load_news
from paper_review.rendering.home import stage_home
from paper_review.rendering.wiki import WikiRenderer, display_cards
from paper_review.storage.document_store import DocumentStore, stable_path_slug
from paper_review.storage.json_store import atomic_write_model, load_model, resolve_in_workspace


class WikiPipelineError(RuntimeError):
    """Raised before Phase 4 catalog state is committed."""


@dataclass(frozen=True)
class WikiPipelineResult:
    """Paths and counts returned to the explicit Phase 4 CLI mode."""

    index_path: Path
    run_path: Path
    concept_count: int
    relation_count: int
    paper_count: int


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json_bytes(model: object) -> bytes:
    return (json.dumps(model, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def validate_relation_endpoints(
    relations: list[ResearchRelation], concepts: list[ConceptRecord], cards: list[PaperCard]
) -> None:
    concept_ids = {item.slug for item in concepts}
    aliases = concept_index(concepts)
    paper_ids = {item.stable_id for item in cards}
    for relation in relations:
        sources = paper_ids if relation.source_kind == "paper" else concept_ids
        targets = paper_ids if relation.target_kind == "paper" else concept_ids
        source = resolve_endpoint_id(relation.source_kind, relation.source_id, aliases)
        target = resolve_endpoint_id(relation.target_kind, relation.target_id, aliases)
        if source not in sources or target not in targets:
            raise WikiPipelineError(
                f"관계 endpoint가 catalog에 없습니다: {relation.source_id} -> {relation.target_id}"
            )
        if relation.source_kind == relation.target_kind and source == target:
            raise WikiPipelineError(
                f"관계 endpoint가 자기참조입니다: {relation.source_kind}:{source}"
            )
        if (
            relation.generation_method == RelationGenerationMethod.MODEL_BACKGROUND
            and relation.verification_status == RelationVerificationStatus.VERIFIED
        ):
            raise WikiPipelineError("model_background 관계는 verified일 수 없습니다")


def _flatten(values: list[EvidenceBoundValue]) -> list[str]:
    return [item.value for item in values]


def _paper_card(
    document: PaperDocument,
    candidate: PaperCandidate,
    card_input: PaperCardInput,
    analysis_sha: str,
    week: str,
) -> PaperCard:
    fields = {
        name: [reference for item in values for reference in item.evidence]
        for name, values in {
            "tasks": card_input.tasks,
            "components": card_input.components,
            "datasets": card_input.datasets,
            "workloads": card_input.workloads,
            "baselines": card_input.baselines,
            "metrics": card_input.metrics,
            "model_families": card_input.model_families,
            "conclusions": card_input.conclusions,
            "limitations": card_input.limitations,
        }.items()
    }
    fields.update(
        {
            "problem": card_input.problem.evidence,
            "method": card_input.method.evidence,
            "research_type": card_input.research_type.evidence,
        }
    )
    return PaperCard(
        stable_id=document.stable_id,
        title=document.title,
        published_date=candidate.published_date,
        doi=normalize_doi(candidate.doi),
        arxiv_id=normalize_arxiv_id(candidate.arxiv_id),
        problem=card_input.problem.value,
        method=card_input.method.value,
        research_type=card_input.research_type.value,
        components=_flatten(card_input.components),
        tasks=_flatten(card_input.tasks),
        model_families=_flatten(card_input.model_families),
        workloads=_flatten(card_input.workloads),
        datasets=_flatten(card_input.datasets),
        baselines=_flatten(card_input.baselines),
        metrics=_flatten(card_input.metrics),
        conclusions=_flatten(card_input.conclusions),
        limitations=_flatten(card_input.limitations),
        referenced_dois=sorted({item for item in document.reference_dois if normalize_doi(item)}),
        referenced_arxiv_ids=sorted(
            {item for item in document.reference_arxiv_ids if normalize_arxiv_id(item)}
        ),
        evidence_locations=sorted(
            {
                f"{ref.section_title} ({ref.line_start}-{ref.line_end})"
                for refs in fields.values()
                for ref in refs
            }
        ),
        field_evidence=fields,
        analysis_path=f"analysis/{stable_path_slug(document.stable_id)}/paper-analysis.json",
        html_path=f"reports/{week}/papers/{stable_path_slug(document.stable_id)}.html",
        source_analysis_sha256=analysis_sha,
        card_schema_version="paper-card-v2",
    )


def commit_staged(
    staged: Path,
    root: Path,
    relative_files: list[Path],
    replace: Callable[[Path, Path], None] = os.replace,
) -> None:
    originals: dict[Path, bytes | None] = {}
    committed: list[Path] = []
    try:
        for relative in relative_files:
            source = staged / relative
            target = resolve_in_workspace(root, relative)
            originals[target] = target.read_bytes() if target.exists() else None
            target.parent.mkdir(parents=True, exist_ok=True)
            replace(source, target)
            committed.append(target)
    except OSError as exc:
        for target in reversed(committed):
            old = originals[target]
            if old is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(old)
        raise WikiPipelineError("위키 산출물 원자 반영에 실패했습니다") from exc


def run_wiki(
    root: Path,
    settings: AppSettings,
    week: str,
    paper_id: str,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> WikiPipelineResult:
    """Validate FreeToken inputs, merge catalogs in memory, then atomically publish all files."""
    arxiv_id = normalize_arxiv_id(paper_id)
    if arxiv_id is None:
        raise WikiPipelineError("--build-wiki에는 유효한 arXiv ID가 필요합니다")
    stable_id = f"arxiv:{arxiv_id}"
    safe_id = stable_path_slug(stable_id)
    artifact_dir = resolve_in_workspace(root, settings.paths.analysis_artifacts / safe_id)
    analysis_path = artifact_dir / "paper-analysis.json"
    sections_path = artifact_dir / "section-analyses.json"
    concept_path = artifact_dir / "concept-enrichment.json"
    card_input_path = artifact_dir / "paper-card-input.json"
    try:
        analysis = load_model(analysis_path, PaperAnalysisContent)
        load_model(sections_path, SectionAnalysisCollection)
        artifact = load_model(concept_path, ConceptEnrichmentArtifact)
        card_input = load_model(card_input_path, PaperCardInput)
    except RuntimeError as exc:
        raise WikiPipelineError(
            f"Phase 3 또는 concept artifact가 유효하지 않습니다: {exc}"
        ) from exc
    stored = DocumentStore(root, settings.paths.document_cache).load(stable_id)
    if stored is None or stored[2] is None:
        raise WikiPipelineError("검증된 Phase 2 document.json이 없습니다")
    document = stored[2]
    analysis_sha = _sha(analysis_path)
    if (
        artifact.stable_id != stable_id
        or artifact.analysis_sha256 != analysis_sha
        or card_input.stable_id != stable_id
        or card_input.analysis_sha256 != analysis_sha
    ):
        raise WikiPipelineError("concept artifact의 paper ID 또는 analysis SHA가 일치하지 않습니다")
    try:
        validate_analysis_evidence(analysis, document)
        for value in [
            card_input.problem,
            card_input.method,
            card_input.research_type,
            *card_input.tasks,
            *card_input.components,
            *card_input.datasets,
            *card_input.workloads,
            *card_input.baselines,
            *card_input.metrics,
            *card_input.model_families,
            *card_input.conclusions,
            *card_input.limitations,
        ]:
            validate_evidence_references(value.evidence, document)
        for item in artifact.concepts:
            if item.provenance == AnalysisProvenance.PAPER_SUPPORTED and not item.evidence:
                raise WikiPipelineError(
                    f"paper_supported 개념에 근거가 없습니다: {item.canonical_name}"
                )
            validate_evidence_references(item.evidence, document)
    except EvidenceValidationError as exc:
        raise WikiPipelineError(f"Phase 3/4 근거 재검증 실패: {exc}") from exc

    concepts_catalog = load_model(
        resolve_in_workspace(root, settings.paths.concepts), ConceptsCatalog
    )
    relations_catalog = load_model(
        resolve_in_workspace(root, settings.paths.relations), RelationsCatalog
    )
    concepts = deepcopy(concepts_catalog.concepts)
    now = clock()
    if now.tzinfo is None or now.utcoffset() is None:
        raise WikiPipelineError("clock은 timezone-aware datetime을 반환해야 합니다")
    index = concept_index(concepts)
    created: list[str] = []
    merged: list[str] = []
    ambiguous: dict[str, str] = {}
    proposal_slugs: dict[str, str] = {}
    for proposal in artifact.concepts:
        matches = matching_slugs(proposal, index)
        if len(matches) > 1:
            ambiguous[proposal.canonical_name] = "canonical name/alias가 여러 기존 개념과 충돌"
            continue
        if matches:
            slug = next(iter(matches))
            record = next(item for item in concepts if item.slug == slug)
            before = record.model_dump(mode="json")
            record.aliases = sorted(
                set(record.aliases)
                | set(proposal.aliases)
                | ({proposal.canonical_name} - {record.name})
            )
            record.sources = sorted(set(record.sources) | {str(analysis_path.relative_to(root))})
            record.paper_links = sorted(set(record.paper_links) | {stable_id})
            record.tags = sorted(set(record.tags) | set(proposal.tags))
            if record.creation_method != "human":
                record.content = proposal.content
                record.confidence = proposal.confidence
                if record.verification_status != RelationVerificationStatus.VERIFIED:
                    record.verification_status = (
                        RelationVerificationStatus.VERIFIED
                        if proposal.provenance == AnalysisProvenance.PAPER_SUPPORTED
                        else RelationVerificationStatus.SUGGESTED
                    )
            if before != record.model_dump(mode="json"):
                record.updated_at = now
            merged.append(slug)
        else:
            slug = concept_slug(proposal.canonical_name)
            occupied = {item.slug for item in concepts}
            if slug in occupied:
                slug = f"{slug}-{hashlib.sha256(proposal.canonical_name.encode()).hexdigest()[:8]}"
            concepts.append(
                ConceptRecord(
                    slug=slug,
                    name=proposal.canonical_name,
                    aliases=sorted(set(proposal.aliases)),
                    tags=sorted(set(proposal.tags)),
                    content=proposal.content,
                    prerequisites=[],
                    related_concepts=[],
                    sources=[str(analysis_path.relative_to(root))],
                    paper_links=[stable_id],
                    html_path=f"knowledge/concepts/{slug}.html",
                    verification_status=(
                        RelationVerificationStatus.VERIFIED
                        if proposal.provenance == AnalysisProvenance.PAPER_SUPPORTED
                        else RelationVerificationStatus.SUGGESTED
                    ),
                    confidence=proposal.confidence,
                    created_at=now,
                    updated_at=now,
                )
            )
            created.append(slug)
        index = concept_index(concepts)
        proposal_slugs[proposal.canonical_name] = slug

    for proposal in artifact.concepts:
        linked_slug = proposal_slugs.get(proposal.canonical_name)
        if not linked_slug:
            continue
        concept_record = next(item for item in concepts if item.slug == linked_slug)
        if concept_record.creation_method == "human":
            continue
        before_links = concept_record.model_dump(mode="json")
        concept_record.prerequisites = sorted(
            {proposal_slugs[name] for name in proposal.prerequisites if name in proposal_slugs}
        )
        concept_record.related_concepts = sorted(
            {proposal_slugs[name] for name in proposal.related_concepts if name in proposal_slugs}
        )
        if before_links != concept_record.model_dump(mode="json"):
            concept_record.updated_at = now
    concepts.sort(key=lambda item: item.slug)

    def relation_key(relation: ResearchRelation) -> tuple[str, str, str, str, str]:
        return (
            relation.source_kind,
            resolve_endpoint_id(relation.source_kind, relation.source_id, index),
            relation.target_kind,
            resolve_endpoint_id(relation.target_kind, relation.target_id, index),
            relation.relation_type.value,
        )

    new_relations: list[ResearchRelation] = []
    relation_map = {
        value.value: ResearchRelationType(value.value) for value in ResearchRelationType
    }
    for proposal in artifact.concepts:
        relation_slug = proposal_slugs.get(proposal.canonical_name)
        if not relation_slug:
            continue
        new_relations.append(
            ResearchRelation(
                source_id=stable_id,
                target_id=relation_slug,
                source_kind="paper",
                target_kind="concept",
                relation_type=relation_map[proposal.paper_relation.value],
                generation_method=(
                    RelationGenerationMethod.PAPER_EVIDENCE
                    if proposal.provenance == AnalysisProvenance.PAPER_SUPPORTED
                    else RelationGenerationMethod.MODEL_BACKGROUND
                ),
                evidence=proposal.paper_relation_description,
                evidence_refs=proposal.evidence,
                confidence=proposal.confidence,
                verification_status=(
                    RelationVerificationStatus.VERIFIED
                    if proposal.provenance == AnalysisProvenance.PAPER_SUPPORTED
                    else RelationVerificationStatus.SUGGESTED
                ),
                created_at=now,
                updated_at=now,
            )
        )
        for prerequisite in proposal.prerequisites:
            source_slug = proposal_slugs.get(prerequisite)
            if source_slug:
                new_relations.append(
                    ResearchRelation(
                        source_id=source_slug,
                        target_id=relation_slug,
                        source_kind="concept",
                        target_kind="concept",
                        relation_type=ResearchRelationType.PREREQUISITE_OF,
                        generation_method=RelationGenerationMethod.MODEL_BACKGROUND,
                        evidence=(
                            "현재 논문에서 제안한 좁은 기법 맥락의 관련 배경이며 "
                            "외부 공식 자료로 검증하지 않음."
                        ),
                        confidence=0.72,
                        verification_status=RelationVerificationStatus.SUGGESTED,
                        created_at=now,
                        updated_at=now,
                    )
                )
    desired_relation_keys = {relation_key(item) for item in new_relations}
    proposal_ids = set(proposal_slugs.values())
    relations = []
    for relation in relations_catalog.relations:
        key = relation_key(relation)
        source_kind, source, target_kind, target, _ = key
        if (
            relation.verification_status == RelationVerificationStatus.SUGGESTED
            and key not in desired_relation_keys
            and target_kind == "concept"
            and target in proposal_ids
            and (
                (source_kind == "paper" and source == stable_id)
                or (
                    source_kind == "concept"
                    and source in proposal_ids
                    and relation.generation_method == RelationGenerationMethod.MODEL_BACKGROUND
                )
            )
        ):
            continue
        relations.append(relation)
    positions = {relation_key(item): pos for pos, item in enumerate(relations)}
    reused = 0
    added = 0
    for relation in new_relations:
        key = relation_key(relation)
        if key in positions:
            reused += 1
            position = positions[key]
            current = relations[position]
            if (
                current.verification_status == RelationVerificationStatus.VERIFIED
                and relation.verification_status == RelationVerificationStatus.SUGGESTED
            ):
                continue
            relation.source_id = current.source_id
            relation.target_id = current.target_id
            relation.created_at = current.created_at
            relation.updated_at = current.updated_at
            if current.model_dump(mode="json") != relation.model_dump(mode="json"):
                relation.updated_at = now
                relations[position] = relation
        else:
            positions[key] = len(relations)
            relations.append(relation)
            added += 1
    relations.sort(key=relation_key)

    extraction_record = load_model(
        resolve_in_workspace(root, settings.paths.runs / "extraction" / f"{week}.json"),
        ExtractionRunRecord,
    )
    extracted = next(
        (item for item in extraction_record.successful if item.document.stable_id == stable_id),
        None,
    )
    if extracted is None:
        raise WikiPipelineError(f"extraction record에서 논문을 찾을 수 없습니다: {stable_id}")
    card = _paper_card(document, extracted.candidate, card_input, analysis_sha, week)
    card.concept_ids = sorted(proposal_slugs.values())
    papers_path = resolve_in_workspace(root, settings.paths.papers)
    cards = [load_model(path, PaperCard) for path in sorted(papers_path.glob("*.json"))]
    cards = [item for item in cards if item.stable_id != stable_id] + [card]
    cards.sort(key=lambda item: item.stable_id)
    candidates = shortlist_paper_relations(card, cards)
    validate_relation_endpoints(relations, concepts, cards)

    desired_files = [
        settings.paths.concepts,
        settings.paths.relations,
        settings.paths.papers / f"{safe_id}.json",
        Path("knowledge/index.html"),
        Path("knowledge/research-map.html"),
        Path("knowledge/graph.json"),
        Path("knowledge/assets/style.css"),
        *[Path(f"knowledge/concepts/{item.slug}.html") for item in concepts],
    ]
    run_relative = settings.paths.runs / "wiki" / f"{week}.json"

    try:
        with tempfile.TemporaryDirectory(dir=root, prefix=".wiki-stage-") as temp_name:
            staged = Path(temp_name)
            atomic_write_model(staged / settings.paths.concepts, ConceptsCatalog(concepts=concepts))
            original_concepts = resolve_in_workspace(root, settings.paths.concepts)
            if original_concepts.read_bytes() != (staged / settings.paths.concepts).read_bytes():
                snapshot = (
                    settings.paths.concepts.parent / "snapshots" / f"{_sha(original_concepts)}.json"
                )
                (staged / snapshot).parent.mkdir(parents=True, exist_ok=True)
                (staged / snapshot).write_bytes(original_concepts.read_bytes())
                desired_files.append(snapshot)
            atomic_write_model(
                staged / settings.paths.relations, RelationsCatalog(relations=relations)
            )
            atomic_write_model(staged / settings.paths.papers / f"{safe_id}.json", card)
            WikiRenderer(resolve_in_workspace(root, settings.paths.templates)).render(
                staged / "knowledge",
                concepts,
                relations,
                display_cards(root, settings, cards),
                list(ambiguous.values()),
                news=load_news(root, settings).records,
            )
            stage_home(root, settings, staged)
            desired_files.append(Path("index.html"))
            changed_files = [
                path
                for path in desired_files
                if not resolve_in_workspace(root, path).exists()
                or (staged / path).read_bytes() != resolve_in_workspace(root, path).read_bytes()
            ]
            run_record = WikiRunRecord(
                reference_week=week,
                stable_id=stable_id,
                analysis_sha256=analysis_sha,
                concept_artifact_sha256=_sha(concept_path),
                created_concepts=sorted(created),
                merged_concepts=sorted(merged),
                skipped_concepts=artifact.excluded_candidates,
                ambiguous_concepts=ambiguous,
                relations_created=added,
                relations_reused=reused,
                paper_relation_candidates=len(candidates),
                paper_relation_candidate_reason=(
                    "식별자 또는 구조화 필드의 관계 후보 기준을 만족하는 논문이 없음"
                    if not candidates
                    else "식별자 또는 구조화 필드가 겹침"
                ),
                changed_files=sorted(str(path) for path in changed_files),
                idempotent=not changed_files,
                warnings=[*ambiguous.values()],
                api_token_usage=0,
            )
            atomic_write_model(staged / run_relative, run_record)
            run_changed = (
                not resolve_in_workspace(root, run_relative).exists()
                or (staged / run_relative).read_bytes()
                != resolve_in_workspace(root, run_relative).read_bytes()
            )
            commit_staged(
                staged,
                root,
                [*changed_files, *([run_relative] if run_changed else [])],
            )
    except (OSError, ValidationError) as exc:
        raise WikiPipelineError(f"위키 staging 검증 실패: {exc}") from exc
    return WikiPipelineResult(
        resolve_in_workspace(root, Path("knowledge/index.html")),
        resolve_in_workspace(root, run_relative),
        len(concepts),
        len(relations),
        len(cards),
    )
