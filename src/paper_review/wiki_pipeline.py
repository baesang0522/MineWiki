"""Offline Phase 4 concept-catalog merge and static wiki build."""

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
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
from paper_review.knowledge.topics import TagContext, TagContexts, stage_topics
from paper_review.llm.evidence import (
    EvidenceValidationError,
    section_summary_errors,
    validate_analysis_evidence,
    validate_evidence_references,
)
from paper_review.models import (
    AnalysisProvenance,
    ConceptEnrichmentArtifact,
    ConceptRecord,
    ConceptsCatalog,
    EnrichedConcept,
    EvidenceBoundValue,
    ExtractedPaperRecord,
    ExtractionRunRecord,
    PaperAnalysisContent,
    PaperCandidate,
    PaperCard,
    PaperCardFields,
    PaperCardInput,
    PaperDocument,
    PendingManifest,
    RelationGenerationMethod,
    RelationsCatalog,
    RelationVerificationStatus,
    ResearchRelation,
    ResearchRelationType,
    SectionAnalysisCollection,
    StudyGuide,
    WikiRunRecord,
)
from paper_review.news_models import load_news
from paper_review.rendering.home import stage_home
from paper_review.rendering.wiki import WikiRenderer, display_cards
from paper_review.resources import templates as template_directory
from paper_review.storage.archive import published_cards, stage_manifest
from paper_review.storage.document_store import DocumentStore, stable_path_slug
from paper_review.storage.json_store import (
    StorageError,
    atomic_write_model,
    load_model,
    resolve_in_workspace,
)
from paper_review.storage.weekly_lock import weekly_lock

ANALYSIS_FILES = (
    "section-analyses.json",
    "paper-analysis.json",
    "paper-card-input.json",
    "concept-enrichment.json",
)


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
        analysis_path=f"data/papers/{stable_path_slug(document.stable_id)}/paper-analysis.json",
        html_path=f"wiki/weeks/{week}/papers/{stable_path_slug(document.stable_id)}.html",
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
    except BaseException as exc:
        for target in reversed(committed):
            old = originals[target]
            if old is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(old)
        if isinstance(exc, OSError):
            raise WikiPipelineError("위키 산출물 원자 반영에 실패했습니다") from exc
        raise


@dataclass
class WikiCatalogs:
    concepts: ConceptsCatalog
    relations: RelationsCatalog
    cards: dict[str, PaperCard]
    tag_contexts: TagContexts = field(default_factory=dict)

    @classmethod
    def load(cls, root: Path, settings: AppSettings) -> "WikiCatalogs":
        cards = [
            load_model(resolve_in_workspace(root, path), PaperCard)
            for path in published_cards(root, settings.paths)
        ]
        return cls(
            load_model(resolve_in_workspace(root, settings.paths.concepts), ConceptsCatalog),
            load_model(resolve_in_workspace(root, settings.paths.relations), RelationsCatalog),
            {card.stable_id: card for card in cards},
        )


def validate_paper_evidence(
    document: PaperDocument,
    analysis: PaperAnalysisContent,
    sections: SectionAnalysisCollection,
    card_input: PaperCardFields,
    concepts: list[EnrichedConcept],
) -> None:
    """Reject analysis, section, card or concept evidence unsupported by the source."""
    try:
        validate_analysis_evidence(analysis, document)
        for batch_index, batch in enumerate(sections.items):
            errors = section_summary_errors(batch.section_summaries, document)
            if errors:
                raise EvidenceValidationError(
                    [f"batch[{batch_index}]: {error}" for error in errors]
                )
            for claim in batch.claims:
                validate_evidence_references(claim.evidence, document)
            for candidate in batch.concept_candidates:
                validate_evidence_references(candidate.evidence, document)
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
        for item in concepts:
            if item.provenance == AnalysisProvenance.PAPER_SUPPORTED and not item.evidence:
                raise WikiPipelineError(
                    f"paper_supported 개념에 근거가 없습니다: {item.canonical_name}"
                )
            validate_evidence_references(item.evidence, document)
    except EvidenceValidationError as exc:
        raise WikiPipelineError(f"Phase 3/4 근거 재검증 실패: {exc}") from exc


def prepare_paper(
    root: Path,
    settings: AppSettings,
    week: str,
    extracted: ExtractedPaperRecord,
    catalogs: WikiCatalogs,
    now: datetime,
    *,
    analysis_path: Path,
) -> tuple[PaperAnalysisContent, WikiRunRecord]:
    """Validate the preserved source and artifacts, then merge one paper in memory."""
    stable_id = extracted.document.stable_id
    safe_id = stable_path_slug(stable_id)
    artifact_dir = analysis_path.parent
    sections_path = resolve_in_workspace(artifact_dir, Path("section-analyses.json"))
    concept_path = resolve_in_workspace(artifact_dir, Path("concept-enrichment.json"))
    card_input_path = resolve_in_workspace(artifact_dir, Path("paper-card-input.json"))
    try:
        analysis = load_model(analysis_path, PaperAnalysisContent)
        sections = load_model(sections_path, SectionAnalysisCollection)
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
    if (
        document != extracted.document
        or stored[0].source_sha256 != document.source_sha256
        or stored[0].stable_id != stable_id
        or stored[0].source != document.source
    ):
        raise WikiPipelineError(f"추출 기록과 보존 원문이 일치하지 않습니다: {stable_id}")
    analysis_sha = _sha(analysis_path)
    if (
        artifact.stable_id != stable_id
        or artifact.analysis_sha256 != analysis_sha
        or card_input.stable_id != stable_id
        or card_input.analysis_sha256 != analysis_sha
    ):
        raise WikiPipelineError("concept artifact의 paper ID 또는 analysis SHA가 일치하지 않습니다")
    validate_paper_evidence(document, analysis, sections, card_input, artifact.concepts)

    concepts = catalogs.concepts.concepts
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
            record.sources = sorted(
                set(record.sources) | {str(settings.paths.papers / safe_id / "paper-analysis.json")}
            )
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
                    sources=[str(settings.paths.papers / safe_id / "paper-analysis.json")],
                    paper_links=[stable_id],
                    html_path=f"wiki/concepts/{slug}.html",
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
        for tag in proposal.tags:
            catalogs.tag_contexts.setdefault(
                (slug, tag), TagContext(f"paper:{stable_id}", proposal.content.overview_ko)
            )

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
    for relation in catalogs.relations.relations:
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

    card = _paper_card(document, extracted.candidate, card_input, analysis_sha, week)
    card.concept_ids = sorted(proposal_slugs.values())
    if previous := catalogs.cards.get(stable_id):
        # Existing guides and synthesis records pin the original serialized card.
        card.analysis_path = previous.analysis_path
        card.html_path = previous.html_path
    catalogs.cards[stable_id] = card
    catalogs.relations.relations = relations
    candidates = shortlist_paper_relations(card, list(catalogs.cards.values()))
    return analysis, WikiRunRecord(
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
        changed_files=[],
        idempotent=False,
        warnings=[*ambiguous.values()],
        api_token_usage=0,
    )


def changed_files(root: Path, staged: Path) -> list[Path]:
    """Find staged files whose bytes differ, validating targets before the first replace."""
    changed = []
    for source in sorted(staged.rglob("*")):
        if source.is_file():
            relative = source.relative_to(staged)
            target = resolve_in_workspace(root, relative)
            if target != root.resolve() / relative:
                raise StorageError(f"발행 경로에 심볼릭 링크가 있습니다: {relative}")
            if not target.exists() or source.read_bytes() != target.read_bytes():
                changed.append(relative)
    return changed


def stage_concepts(
    root: Path, settings: AppSettings, staged: Path, concepts: ConceptsCatalog
) -> None:
    path = settings.paths.concepts
    previous = staged / path
    if not previous.exists():
        previous = resolve_in_workspace(root, path)
    original = previous.read_bytes()
    atomic_write_model(staged / path, concepts)
    if original != (staged / path).read_bytes():
        snapshot = (
            staged / path.parent / "snapshots" / f"{hashlib.sha256(original).hexdigest()}.json"
        )
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_bytes(original)


def discard_unreferenced_staged_snapshots(root: Path, settings: AppSettings, staged: Path) -> None:
    """Keep staged concept versions pinned by guides or issued work."""
    snapshots = staged / settings.paths.concepts.parent / "snapshots"
    if not snapshots.is_dir():
        return
    protected: set[str] = set()
    paths = settings.paths
    try:
        manifests = resolve_in_workspace(root, paths.runs / "pending").glob("*.json")
        for path in manifests:
            manifest = load_model(resolve_in_workspace(root, path), PendingManifest)
            protected.update(
                task.inputs["concept_catalog_sha256"]
                for task in manifest.artifacts
                if "concept_catalog_sha256" in task.inputs
            )
        for directory in (paths.analysis_artifacts, Path("data/papers")):
            guides = resolve_in_workspace(root, directory).glob("*/study-guide.json")
            for path in guides:
                guide = load_model(resolve_in_workspace(root, path), StudyGuide)
                protected.add(guide.concept_catalog_sha256)
    except StorageError:
        # Retain all candidate versions if a work record cannot be inspected.
        return
    for snapshot in snapshots.glob("*.json"):
        if snapshot.stem not in protected:
            snapshot.unlink()


def run_wiki(
    root: Path,
    settings: AppSettings,
    week: str,
    paper_id: str,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> WikiPipelineResult:
    """Publish wiki changes while holding the same lock as weekly publication."""
    with weekly_lock(root) as locked:
        if not locked:
            raise WikiPipelineError("다른 발행 또는 HTTP 캐시 정리가 진행 중입니다")
        return _run_wiki(root, settings, week, paper_id, clock)


def _run_wiki(
    root: Path,
    settings: AppSettings,
    week: str,
    paper_id: str,
    clock: Callable[[], datetime],
) -> WikiPipelineResult:
    arxiv_id = normalize_arxiv_id(paper_id)
    if arxiv_id is None:
        raise WikiPipelineError("--build-wiki에는 유효한 arXiv ID가 필요합니다")
    stable_id = f"arxiv:{arxiv_id}"
    safe_id = stable_path_slug(stable_id)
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
    catalogs = WikiCatalogs.load(root, settings)
    run_relative = Path(".local/logs/wiki") / f"{week}.json"
    try:
        with tempfile.TemporaryDirectory(dir=root, prefix=".wiki-stage-") as temp_name:
            staged = Path(temp_name)
            job = resolve_in_workspace(root, settings.paths.analysis_artifacts / safe_id)
            directory = staged / settings.paths.papers / safe_id
            directory.mkdir(parents=True)
            for name in ANALYSIS_FILES:
                (directory / name).write_bytes(resolve_in_workspace(job, Path(name)).read_bytes())
            analysis_path = directory / "paper-analysis.json"
            _, record = prepare_paper(
                root, settings, week, extracted, catalogs, clock(), analysis_path=analysis_path
            )
            cards = sorted(catalogs.cards.values(), key=lambda card: card.stable_id)
            validate_relation_endpoints(
                catalogs.relations.relations, catalogs.concepts.concepts, cards
            )
            stage_concepts(root, settings, staged, catalogs.concepts)
            atomic_write_model(staged / settings.paths.relations, catalogs.relations)
            atomic_write_model(staged / settings.paths.card(safe_id), catalogs.cards[stable_id])
            topics, _ = stage_topics(
                root, staged, catalogs.concepts.concepts, week, None, catalogs.tag_contexts
            )
            WikiRenderer(template_directory(root, settings.paths.templates)).render(
                staged / "wiki",
                catalogs.concepts.concepts,
                catalogs.relations.relations,
                display_cards(root, settings, cards),
                record.warnings,
                news=load_news(root, settings).records,
                topics=topics,
            )
            stage_home(root, settings, staged)
            discard_unreferenced_staged_snapshots(root, settings, staged)
            stage_manifest(root, staged)
            changed = changed_files(root, staged)
            record.changed_files = [str(path) for path in changed]
            record.idempotent = not changed
            atomic_write_model(staged / run_relative, record)
            commit_staged(staged, root, changed_files(root, staged))
    except (OSError, ValidationError) as exc:
        raise WikiPipelineError(f"위키 staging 검증 실패: {exc}") from exc
    return WikiPipelineResult(
        resolve_in_workspace(root, Path("wiki/index.html")),
        resolve_in_workspace(root, run_relative),
        len(catalogs.concepts.concepts),
        len(catalogs.relations.relations),
        len(cards),
    )
