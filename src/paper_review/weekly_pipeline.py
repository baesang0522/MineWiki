"""Phase 5 API-free artifact handshake and resumable weekly completion."""

import hashlib
import json
import re
import tempfile
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from paper_review.config import AppSettings
from paper_review.extraction_pipeline import run_extraction
from paper_review.identifiers import preferred_identifier
from paper_review.knowledge.catalog import shortlist_paper_relations
from paper_review.knowledge.topics import stage_topics
from paper_review.llm.evidence import validate_evidence_references
from paper_review.models import (
    ConceptsCatalog,
    ExtractionRunRecord,
    PaperCard,
    PaperRelationCandidate,
    PendingArtifact,
    PendingManifest,
    ProcessedCatalog,
    ProcessedItem,
    PublishedWeek,
    RelationsCatalog,
    ResearchRelation,
    ResearchRelationsArtifact,
    ResearchRelationType,
    StudyGuide,
    WeeklyPipelineRun,
    WeeklyStage,
    WeeklySynthesis,
)
from paper_review.news_models import load_news
from paper_review.news_pipeline import stage_news, validate_news_concept_links
from paper_review.rendering.home import stage_home
from paper_review.rendering.weekly_final import WeeklyFinalRenderer, validate_report_links
from paper_review.rendering.wiki import WikiRenderer, display_cards
from paper_review.resources import package_file
from paper_review.resources import templates as template_directory
from paper_review.storage.archive import stage_manifest
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import atomic_write_model, load_model, resolve_in_workspace
from paper_review.storage.weekly_lock import weekly_lock
from paper_review.study_guide import StudyGuideError, validate_study_guide
from paper_review.weekly_inputs import stage_paper_input
from paper_review.wiki_pipeline import (
    ANALYSIS_FILES,
    WikiCatalogs,
    changed_files,
    commit_staged,
    discard_unreferenced_staged_snapshots,
    prepare_paper,
    stage_concepts,
    validate_relation_endpoints,
)

ACTION_REQUIRED_EXIT_CODE = 2
WEEKLY_STAGE_NAMES = [
    "collection",
    "selection",
    "extraction",
    "analysis_artifacts",
    "analysis_validation",
    "paper_cards",
    "concepts",
    "relation_shortlist",
    "relation_artifact",
    "weekly_synthesis",
    "rendering",
    "catalog_commit",
    "browser_open",
]
StageStatus = Literal["pending", "running", "succeeded", "failed", "action_required", "skipped"]
RunStatus = Literal["succeeded", "failed", "action_required"]


class WeeklyPipelineError(RuntimeError):
    """Raised when a weekly stage fails without committing processed state."""


class ActionRequiredError(WeeklyPipelineError):
    """Raised after a machine-readable pending manifest is safely written."""

    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(f"Codex 로컬 artifact 작성이 필요합니다: {path}")


@dataclass(frozen=True)
class WeeklyPipelineResult:
    """Final report and state paths for one complete weekly run."""

    index_path: Path
    run_path: Path
    selected_count: int
    complete: bool = True


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _payload_sha(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def analysis_artifacts_sha256(file_hashes: dict[str, str]) -> str:
    """Hash the relative JSON paths and file digests recorded for the selected papers."""
    return _payload_sha(file_hashes)


def weekly_synthesis_input_sha256(
    analysis_hashes: dict[str, str],
    cards: dict[str, PaperCard],
    relations: ResearchRelationsArtifact,
) -> str:
    """Hash the selected analyses, cards and relations in the weekly synthesis format."""
    return _payload_sha(
        {
            "analyses": analysis_hashes,
            "cards": {key: value.model_dump(mode="json") for key, value in cards.items()},
            "relations": relations.model_dump(mode="json"),
        }
    )


def _stages(
    statuses: dict[str, StageStatus],
    errors: dict[str, str] | None = None,
    details: dict[str, dict[str, str]] | None = None,
) -> list[WeeklyStage]:
    errors = errors or {}
    details = details or {}
    return [
        WeeklyStage(
            name=name,
            status=statuses.get(name, "pending"),
            error=errors.get(name),
            **details.get(name, {}),
        )
        for name in WEEKLY_STAGE_NAMES
    ]


def _write_state(
    root: Path,
    settings: AppSettings,
    week: str,
    extraction_sha: str,
    selected_ids: list[str],
    statuses: dict[str, StageStatus],
    status: RunStatus,
    *,
    report_path: str | None = None,
    processed_count: int = 0,
    stage_details: dict[str, dict[str, str]] | None = None,
) -> Path:
    path = resolve_in_workspace(root, Path(".local/logs") / f"{week}.json")
    atomic_write_model(
        path,
        WeeklyPipelineRun(
            reference_week=week,
            status=status,
            extraction_sha256=extraction_sha,
            stages=_stages(statuses, details=stage_details),
            selected_ids=selected_ids,
            report_path=report_path,
            processed_count=processed_count,
        ),
    )
    return path


def _pending(
    root: Path,
    settings: AppSettings,
    extraction: ExtractionRunRecord,
    missing: list[PendingArtifact],
    extraction_sha: str,
    *,
    candidates: list[PaperRelationCandidate] | None = None,
    concepts: ConceptsCatalog | None = None,
    issued_relation_inputs: dict[str, str] | None = None,
) -> None:
    week = extraction.reference_week
    path = resolve_in_workspace(root, settings.paths.runs / "pending" / f"{week}.json")
    if concepts is None:
        concepts = load_model(resolve_in_workspace(root, settings.paths.concepts), ConceptsCatalog)
    for task in missing:
        resolve_in_workspace(root, Path(task.artifact_path)).parent.mkdir(
            parents=True, exist_ok=True
        )
    atomic_write_model(
        path,
        PendingManifest(
            reference_week=week,
            artifacts=missing,
            concept_candidates={c.slug: [c.name, *c.aliases] for c in concepts.concepts},
            paper_candidates=candidates or [],
            issued_relation_inputs=issued_relation_inputs,
        ),
    )

    selected_ids = [item.document.stable_id for item in extraction.successful]
    statuses: dict[str, StageStatus] = {
        "collection": "succeeded",
        "selection": "succeeded",
        "extraction": "succeeded",
        "analysis_artifacts": "action_required",
    }
    run_path = resolve_in_workspace(root, Path("data/weeks") / week / "run.json")
    if run_path.is_file() and load_model(run_path, WeeklyPipelineRun).status == "succeeded":
        raise ActionRequiredError(path)
    _write_state(
        root,
        settings,
        week,
        extraction_sha,
        selected_ids,
        statuses,
        "action_required",
        stage_details={
            "extraction": {
                "output_sha256": extraction_sha,
                "cache_path": str(settings.paths.runs / "extraction" / f"{week}.json"),
            },
            "analysis_artifacts": {
                "input_sha256": extraction_sha,
                "cache_path": str(settings.paths.analysis_artifacts),
            },
        },
    )
    raise ActionRequiredError(path)


def _paper_artifacts(
    root: Path, settings: AppSettings, extraction: ExtractionRunRecord, staged: Path
) -> tuple[dict[str, Path], list[PendingArtifact]]:
    analysis_paths: dict[str, Path] = {}
    missing: list[PendingArtifact] = []
    for item in extraction.successful:
        stable_id = item.document.stable_id
        slug = stable_path_slug(stable_id)
        document_path = str(settings.paths.document_cache / slug / "document.json")
        directory = resolve_in_workspace(root, settings.paths.analysis_artifacts / slug)
        specs = [
            ("section_analysis", "section-analyses.json", "section-analysis-v1"),
            ("paper_analysis", "paper-analysis.json", "paper-analysis-v1"),
            ("paper_card_input", "paper-card-input.json", "paper-card-input-v1"),
            ("concept_enrichment", "concept-enrichment.json", "concept-enrichment-v1"),
        ]
        if not any((directory / spec[1]).exists() for spec in specs):
            relative = settings.paths.runs / "inputs" / extraction.reference_week / f"{slug}.json"
            bundle = resolve_in_workspace(root, relative)
            if bundle.exists():
                directory = staged / settings.paths.papers / slug
                stage_paper_input(bundle, directory, item.document)
            else:
                missing.append(
                    PendingArtifact(
                        stable_id=stable_id,
                        document_path=document_path,
                        document_sha256=item.document.source_sha256,
                        artifact_type="weekly_paper",
                        artifact_path=str(relative),
                        prompt_version="codex-local-weekly-v1",
                        schema_version="weekly-paper-v1",
                        status="missing",
                        inputs={"schema": str(package_file("schemas/weekly_paper.json"))},
                    )
                )
                continue
        destination = staged / settings.paths.papers / slug
        destination.mkdir(parents=True, exist_ok=True)
        for artifact_type, filename, schema in specs:
            path = resolve_in_workspace(directory, Path(filename))
            if not path.exists():
                missing.append(
                    PendingArtifact(
                        stable_id=stable_id,
                        document_path=document_path,
                        document_sha256=item.document.source_sha256,
                        artifact_type=artifact_type,
                        artifact_path=str(path.relative_to(root)),
                        prompt_version="codex-local-phase5-v1",
                        schema_version=schema,
                        status="missing",
                    )
                )
            elif path != destination / filename:
                (destination / filename).write_bytes(path.read_bytes())
        analysis_path = destination / "paper-analysis.json"
        if analysis_path.exists():
            analysis_paths[stable_id] = analysis_path
    return analysis_paths, missing


def _open(path: Path) -> bool:
    return webbrowser.open(path.as_uri())


def _study_guides(
    root: Path,
    settings: AppSettings,
    extraction: ExtractionRunRecord,
    concepts: ConceptsCatalog,
    cards: dict[str, PaperCard],
    staged: Path,
    analysis_hash_paths: dict[str, Path],
) -> dict[str, StudyGuide]:
    """Load and validate every canonical guide before report staging begins."""
    guides: dict[str, StudyGuide] = {}
    concepts_path = staged / settings.paths.concepts
    for extracted in extraction.successful:
        stable_id = extracted.document.stable_id
        safe_id = stable_path_slug(stable_id)
        directory = resolve_in_workspace(root, settings.paths.analysis_artifacts / safe_id)
        guide_path = staged / settings.paths.papers / safe_id / "study-guide.json"
        guide_path.write_bytes(
            resolve_in_workspace(directory, Path("study-guide.json")).read_bytes()
        )
        guide = load_model(guide_path, StudyGuide)
        if guide.stable_id != stable_id:
            raise WeeklyPipelineError(f"study guide stable_id 불일치: {stable_id}")
        document_path = resolve_in_workspace(
            root, settings.paths.document_cache / safe_id / "document.json"
        )
        if any(link.stable_id not in cards for link in guide.related_papers):
            raise WeeklyPipelineError(f"study guide의 관련 논문이 없습니다: {stable_id}")
        locked_catalog = concepts_path
        digest = guide.concept_catalog_sha256
        if digest != _sha(concepts_path):
            locked_catalog = resolve_in_workspace(root, settings.paths.concepts)
            if re.fullmatch(r"[a-f0-9]{64}", digest):
                staged_snapshot = concepts_path.parent / "snapshots" / f"{digest}.json"
                if staged_snapshot.is_file():
                    locked_catalog = concepts_path
        try:
            validate_study_guide(
                guide,
                document_path=document_path,
                analysis_path=analysis_hash_paths[stable_id],
                paper_card_path=resolve_in_workspace(staged, settings.paths.card(safe_id)),
                concept_catalog_path=locked_catalog,
                document=extracted.document,
                concept_slugs={item.slug for item in concepts.concepts},
            )
        except (StudyGuideError, ValueError) as exc:
            raise WeeklyPipelineError(f"canonical study guide 검증 실패: {exc}") from exc
        guides[stable_id] = guide
    return guides


def run_weekly(
    root: Path,
    settings: AppSettings,
    week: str,
    limit: int,
    window_weeks: int,
    *,
    resume: bool,
    no_open: bool,
    opener: Callable[[Path], bool] = _open,
    require_news: bool = False,
    reuse_extraction: bool = False,
) -> WeeklyPipelineResult:
    """Resume extraction, validate the week, then publish changed files and archive together."""
    with weekly_lock(root) as locked:
        if not locked:
            raise WeeklyPipelineError("다른 주간 실행 또는 HTTP 캐시 정리가 진행 중입니다")
        return _run_weekly(
            root,
            settings,
            week,
            limit,
            window_weeks,
            resume=resume,
            no_open=no_open,
            opener=opener,
            require_news=require_news,
            reuse_extraction=reuse_extraction,
        )


def _run_weekly(
    root: Path,
    settings: AppSettings,
    week: str,
    limit: int,
    window_weeks: int,
    *,
    resume: bool,
    no_open: bool,
    opener: Callable[[Path], bool],
    require_news: bool,
    reuse_extraction: bool,
) -> WeeklyPipelineResult:
    extraction_path = resolve_in_workspace(
        root, settings.paths.runs / "extraction" / f"{week}.json"
    )
    if not resume and (
        not reuse_extraction
        or not extraction_path.exists()
        or not load_model(extraction_path, ExtractionRunRecord).complete
    ):
        run_extraction(root, settings, week, limit, window_weeks)
    if not extraction_path.exists():
        raise WeeklyPipelineError(f"extraction run이 없습니다: {extraction_path}")
    extraction = load_model(extraction_path, ExtractionRunRecord)
    extraction_sha = _sha(extraction_path)
    if extraction.reference_week != week or len(extraction.window_weeks) != window_weeks:
        raise WeeklyPipelineError("요청한 주차·수집 범위와 추출 기록이 일치하지 않습니다")
    if (
        not extraction.complete
        or extraction.requested_count != limit
        or len(extraction.successful) != limit
    ):
        raise WeeklyPipelineError("요청 편수와 일치하는 완료된 extraction이 필요합니다")
    selected_ids = [item.document.stable_id for item in extraction.successful]
    if len(set(selected_ids)) != limit:
        raise WeeklyPipelineError("추출 기록의 선정 논문 ID가 중복됩니다")
    relation_relative = (
        settings.paths.analysis_artifacts / "weeks" / week / "research-relations.json"
    )
    synthesis_filename = Path("weekly-synthesis.json")
    pending_path = resolve_in_workspace(root, settings.paths.runs / "pending" / f"{week}.json")
    issued_relation_inputs = None
    if pending_path.is_file():
        manifest = load_model(pending_path, PendingManifest)
        if manifest.reference_week == week:
            issued_relation_inputs = manifest.issued_relation_inputs
            if issued_relation_inputs is None:
                issued_relation_inputs = next(
                    (
                        task.inputs
                        for task in manifest.artifacts
                        if task.artifact_type == "research_relations"
                        and task.artifact_path == str(relation_relative)
                        and (task.inputs or task.prompt_version == "codex-local-phase5-v1")
                    ),
                    None,
                )
                if (
                    issued_relation_inputs is None
                    and "paper_candidates" not in manifest.model_fields_set
                    and len(manifest.artifacts) == 1
                ):
                    task = manifest.artifacts[0]
                    if (
                        task.artifact_type == "weekly_synthesis"
                        and task.artifact_path == str(relation_relative.parent / synthesis_filename)
                        and task.prompt_version == "codex-local-phase5-v1"
                        and task.schema_version == "weekly-synthesis-v1"
                        and task.status == "missing"
                        and "inputs" not in task.model_fields_set
                    ):
                        # Main omitted the relation task once the response file existed.
                        issued_relation_inputs = {}
    with tempfile.TemporaryDirectory(dir=root, prefix=".weekly-stage-") as temp_name:
        staged = Path(temp_name)
        analysis_paths, missing = _paper_artifacts(root, settings, extraction, staged)
        if missing:
            _pending(
                root,
                settings,
                extraction,
                missing,
                extraction_sha,
                issued_relation_inputs=issued_relation_inputs,
            )
        news_path = resolve_in_workspace(
            root, settings.paths.analysis_artifacts / "weeks" / week / "news.json"
        )
        catalogs = WikiCatalogs.load(root, settings)
        concepts = catalogs.concepts
        relations_catalog = catalogs.relations
        warnings = []
        analyses = {}
        for extracted in extraction.successful:
            key = extracted.document.stable_id
            analyses[key], record = prepare_paper(
                root,
                settings,
                week,
                extracted,
                catalogs,
                extraction.completed_at,
                analysis_path=analysis_paths[key],
            )
            warnings.extend(record.warnings)
        cards = {key: catalogs.cards[key] for key in selected_ids}
        selected_cards = list(cards.values())
        directed = sorted(
            (
                candidate
                for card in selected_cards
                for candidate in shortlist_paper_relations(card, selected_cards)
            ),
            key=lambda candidate: (candidate.source_id, candidate.target_id),
        )
        within_week: dict[frozenset[str], PaperRelationCandidate] = {}
        for match in directed:
            endpoints = frozenset((match.source_id, match.target_id))
            previous = within_week.get(endpoints)
            if previous is None or (
                "citation" in match.reasons and "citation" not in previous.reasons
            ):
                within_week[endpoints] = match
        report_relative = settings.paths.reports / week
        processed_path = settings.paths.processed_items
        relations_path = settings.paths.relations
        run_relative = Path("data/weeks") / week / "run.json"
        stage_concepts(root, settings, staged, concepts)
        for key, card in cards.items():
            atomic_write_model(staged / settings.paths.card(stable_path_slug(key)), card)
        legacy_candidates = [item for item in directed if item.source_id < item.target_id]
        candidates = sorted(
            within_week.values(), key=lambda candidate: (candidate.source_id, candidate.target_id)
        )
        existing = load_model(resolve_in_workspace(root, processed_path), ProcessedCatalog)
        later_ids = {
            item.arxiv_id for item in existing.items if item.processed_week > week and item.arxiv_id
        }
        previous_cards = [
            card
            for key, card in catalogs.cards.items()
            if key not in cards and card.arxiv_id not in later_ids
        ]
        for card in cards.values():
            candidates.extend(shortlist_paper_relations(card, previous_cards))
        shortlist_sha = _payload_sha([item.model_dump(mode="json") for item in candidates])
        week_artifacts = resolve_in_workspace(
            root, settings.paths.analysis_artifacts / "weeks" / week
        )
        relation_path = resolve_in_workspace(root, relation_relative)
        synthesis_path = resolve_in_workspace(week_artifacts, synthesis_filename)
        pending: list[PendingArtifact] = []
        for extracted in extraction.successful:
            stable_id = extracted.document.stable_id
            slug = stable_path_slug(stable_id)
            artifact_dir = settings.paths.analysis_artifacts / slug
            guide_path = artifact_dir / "study-guide.json"
            if not resolve_in_workspace(root, guide_path).exists():
                pending.append(
                    PendingArtifact(
                        stable_id=stable_id,
                        document_path=str(settings.paths.document_cache / slug / "document.json"),
                        document_sha256=extracted.document.source_sha256,
                        artifact_type="study_guide",
                        artifact_path=str(guide_path),
                        prompt_version="phase5.2-canonical-study-v1",
                        schema_version="study-guide-v2",
                        status="missing",
                        inputs={
                            "document_sha256": _sha(
                                resolve_in_workspace(
                                    root, settings.paths.document_cache / slug / "document.json"
                                )
                            ),
                            "analysis_sha256": _sha(analysis_paths[stable_id]),
                            "paper_card_sha256": _sha(staged / settings.paths.card(slug)),
                            "concept_catalog_sha256": _sha(staged / settings.paths.concepts),
                        },
                    )
                )
        if require_news and not news_path.exists():
            pending.append(
                PendingArtifact(
                    artifact_type="news",
                    artifact_path=str(news_path.relative_to(root)),
                    prompt_version="codex-local-phase5-v1",
                    schema_version="news-v1",
                    status="missing",
                    inputs={"schema": str(package_file("schemas/news.json"))},
                )
            )
        if not relation_path.exists() and not candidates and issued_relation_inputs is None:
            relation_path = staged / "data/weeks" / week / relation_relative.name
            atomic_write_model(
                relation_path,
                ResearchRelationsArtifact(
                    schema_version="research-relations-v1",
                    reference_week=week,
                    shortlist_sha256=shortlist_sha,
                ),
            )
        if not relation_path.exists():
            issued_relation_inputs = {"shortlist_sha256": shortlist_sha}
            pending.append(
                PendingArtifact(
                    artifact_type="research_relations",
                    artifact_path=str(relation_relative),
                    prompt_version="codex-local-phase5-v1",
                    schema_version="research-relations-v1",
                    status="missing",
                    inputs=issued_relation_inputs,
                )
            )
        if pending:
            _pending(
                root,
                settings,
                extraction,
                pending,
                extraction_sha,
                candidates=candidates,
                concepts=concepts,
                issued_relation_inputs=issued_relation_inputs,
            )
        relation_artifact = load_model(relation_path, ResearchRelationsArtifact)
        run_path = resolve_in_workspace(root, run_relative)
        previous_run = load_model(run_path, WeeklyPipelineRun) if run_path.is_file() else None
        published_relation = None
        if (
            previous_run
            and previous_run.status == "succeeded"
            and previous_run.reference_week == week
        ):
            published_relation = next(
                (
                    stage
                    for stage in previous_run.stages
                    if stage.name == "relation_artifact" and stage.status == "succeeded"
                ),
                None,
            )
        issued_sha = (issued_relation_inputs or {}).get("shortlist_sha256")
        if issued_relation_inputs is not None:
            legacy_work = not issued_relation_inputs
        else:
            legacy_work = (
                previous_run is not None
                and (previous_run.relation_keys is None or previous_run.legacy_relation_shortlist)
                and published_relation is not None
                and published_relation.input_sha256 == relation_artifact.shortlist_sha256
                and published_relation.output_sha256 == _sha(relation_path)
            )
        uses_legacy_shortlist = False
        if legacy_work:
            legacy_sha = _payload_sha([item.model_dump(mode="json") for item in legacy_candidates])
            if relation_artifact.shortlist_sha256 == legacy_sha:
                candidates = legacy_candidates
                shortlist_sha = legacy_sha
                uses_legacy_shortlist = True
        if (
            relation_artifact.reference_week != week
            or relation_artifact.shortlist_sha256 != shortlist_sha
            or (issued_sha is not None and issued_sha != shortlist_sha)
        ):
            raise WeeklyPipelineError(
                "research relation artifact가 현재 shortlist와 일치하지 않습니다"
            )
        allowed_pairs = {tuple(sorted((item.source_id, item.target_id))) for item in candidates}
        documents = {item.document.stable_id: item.document for item in extraction.successful}
        for relation in relation_artifact.relations:
            pair = tuple(sorted((relation.source_id, relation.target_id)))
            if (
                relation.source_kind != "paper"
                or relation.target_kind != "paper"
                or pair not in allowed_pairs
            ):
                raise WeeklyPipelineError(f"shortlist 밖 논문 관계입니다: {pair}")
            if relation.evidence_refs:
                document = documents.get(relation.source_id)
                if document is None:
                    raise WeeklyPipelineError("근거가 있는 주간 관계의 출발 논문 원문이 없습니다")
                validate_evidence_references(relation.evidence_refs, document)

        def relation_key(item: ResearchRelation) -> tuple[str, str, ResearchRelationType]:
            return item.source_id, item.target_id, item.relation_type

        judged = {relation_key(item) for item in relation_artifact.relations}
        if len(judged) != len(relation_artifact.relations):
            raise WeeklyPipelineError("주간 논문 관계가 중복됩니다")
        owned = (
            set(previous_run.relation_keys or []) if published_relation and previous_run else set()
        )
        if published_relation and previous_run and previous_run.relation_keys is None:
            archived = resolve_in_workspace(
                root, Path("data/weeks") / week / relation_relative.name
            )
            if archived.is_file() and _sha(archived) == published_relation.output_sha256:
                owned = {
                    relation_key(item)
                    for item in load_model(archived, ResearchRelationsArtifact).relations
                }
        replaced = owned | judged
        combined_relations = [
            item
            for item in relations_catalog.relations
            if not (
                item.source_kind == item.target_kind == "paper"
                and (
                    (item.source_id in selected_ids and item.target_id in selected_ids)
                    or relation_key(item) in replaced
                )
            )
        ] + relation_artifact.relations
        all_cards = sorted(catalogs.cards.values(), key=lambda card: card.stable_id)
        validate_relation_endpoints(combined_relations, concepts.concepts, all_cards)
        synthesis_input_sha = weekly_synthesis_input_sha256(
            {key: _sha(path) for key, path in analysis_paths.items()},
            cards,
            relation_artifact,
        )
        if not synthesis_path.exists():
            pending.append(
                PendingArtifact(
                    artifact_type="weekly_synthesis",
                    artifact_path=str(synthesis_path.relative_to(root)),
                    prompt_version="codex-local-phase5-v1",
                    schema_version="weekly-synthesis-v1",
                    status="missing",
                    inputs={"input_sha256": synthesis_input_sha},
                )
            )
        if pending:
            _pending(
                root,
                settings,
                extraction,
                pending,
                extraction_sha,
                candidates=candidates,
                concepts=concepts,
                issued_relation_inputs=issued_relation_inputs,
            )
        synthesis = load_model(synthesis_path, WeeklySynthesis)
        if synthesis.reference_week != week or synthesis.input_sha256 != synthesis_input_sha:
            raise WeeklyPipelineError("weekly synthesis가 현재 입력과 일치하지 않습니다")
        if {item.stable_id for item in synthesis.papers} != set(selected_ids) or len(
            synthesis.papers
        ) != limit:
            raise WeeklyPipelineError(
                "weekly synthesis는 선정 논문을 정확히 한 번씩 참조해야 합니다"
            )

        reading_ids = [item.stable_id for item in synthesis.reading_order]
        topic_ids = {key for group in synthesis.topic_groups.values() for key in group}
        if sorted(reading_ids) != sorted(selected_ids) or not topic_ids <= set(selected_ids):
            raise WeeklyPipelineError(
                "주간 종합의 읽기 순서 또는 주제에 잘못된 논문 참조가 있습니다"
            )
        publication = PublishedWeek.from_extraction(extraction)
        publication_path = Path("data/weeks") / week / "publication.json"
        atomic_write_model(staged / publication_path, publication)
        by_id = {
            preferred_identifier(doi=item.doi, arxiv_id=item.arxiv_id, url=item.source_url): item
            for item in existing.items
        }
        for order, extracted in enumerate(extraction.successful, start=1):
            candidate = extracted.candidate
            identifier = preferred_identifier(
                doi=candidate.doi, arxiv_id=candidate.arxiv_id, url=candidate.source_url
            )
            if identifier in by_id and by_id[identifier].processed_week != week:
                raise WeeklyPipelineError(f"다른 주차에 이미 발행된 논문입니다: {identifier}")
            by_id[identifier] = ProcessedItem(
                title=candidate.title,
                source_url=candidate.source_url,
                doi=candidate.doi,
                arxiv_id=candidate.arxiv_id,
                processed_week=week,
                report_path=f"{report_relative}/papers/{order:02d}-{stable_path_slug(extracted.document.stable_id)}.html",
                discovered_from=sorted(
                    {item.source for item in candidate.discovered_from},
                    key=lambda value: value.value,
                ),
                published_date=candidate.published_date,
                date_source=candidate.date_source,
            )
        atomic_write_model(staged / processed_path, ProcessedCatalog(items=list(by_id.values())))
        atomic_write_model(staged / relations_path, RelationsCatalog(relations=combined_relations))
        display = display_cards(staged, settings, all_cards)
        records = load_news(root, settings).records
        if news_path.exists():
            records = stage_news(
                root,
                settings,
                week,
                staged,
                concepts,
                display,
                tag_contexts=catalogs.tag_contexts,
                publishing_weekly=True,
            ).records
            stage_concepts(root, settings, staged, concepts)
        guides = _study_guides(
            root, settings, extraction, concepts, catalogs.cards, staged, analysis_paths
        )
        topics, topic_task = stage_topics(
            root,
            staged,
            concepts.concepts,
            week,
            relation_relative.with_name("topics.json"),
            catalogs.tag_contexts,
        )
        if topic_task:
            _pending(
                root,
                settings,
                extraction,
                [topic_task],
                extraction_sha,
                concepts=ConceptsCatalog(),
                issued_relation_inputs=issued_relation_inputs,
            )
        templates = template_directory(root, settings.paths.templates)
        rendered = WeeklyFinalRenderer(templates).render(
            staged / report_relative,
            publication,
            analyses,
            cards,
            guides,
            concepts.concepts,
            combined_relations,
            synthesis,
            news_available=news_path.exists(),
        )
        WikiRenderer(templates).render(
            staged / "wiki",
            concepts.concepts,
            combined_relations,
            display,
            warnings,
            news=records,
            topics=topics,
        )
        if news_path.exists():
            validate_news_concept_links(staged, settings, week, records)
        news_pages = [staged / "wiki/news" / f"{week}.html"] if news_path.exists() else []
        validate_report_links(root, staged, [*rendered, *news_pages])
        statuses: dict[str, StageStatus] = {name: "succeeded" for name in WEEKLY_STAGE_NAMES}
        statuses["browser_open"] = "skipped" if no_open else "succeeded"
        artifact_hashes = {
            str((analysis.parent / name).relative_to(staged)): _sha(analysis.parent / name)
            for analysis in analysis_paths.values()
            for name in (*ANALYSIS_FILES, "study-guide.json")
        }
        week_dir = staged / publication_path.parent
        (week_dir / relation_relative.name).write_bytes(relation_path.read_bytes())
        (week_dir / synthesis_filename).write_bytes(synthesis_path.read_bytes())
        artifacts_sha = analysis_artifacts_sha256(artifact_hashes)
        cards_sha = _payload_sha(
            {key: value.model_dump(mode="json") for key, value in sorted(cards.items())}
        )
        concepts_path = staged / settings.paths.concepts
        rendered_sha = _payload_sha(
            {str(path.relative_to(staged)): _sha(path) for path in sorted(rendered)}
        )
        stage_details = {
            "collection": {
                "output_sha256": extraction_sha,
                "cache_path": str(settings.paths.runs / "preview" / f"{week}.json"),
            },
            "selection": {"output_sha256": _payload_sha(selected_ids)},
            "extraction": {
                "input_sha256": _payload_sha(selected_ids),
                "output_sha256": extraction_sha,
                "cache_path": str(settings.paths.runs / "extraction" / f"{week}.json"),
            },
            "analysis_artifacts": {
                "input_sha256": extraction_sha,
                "output_sha256": artifacts_sha,
                "cache_path": str(settings.paths.analysis_artifacts),
            },
            "analysis_validation": {
                "input_sha256": artifacts_sha,
                "output_sha256": _payload_sha(sorted(analyses)),
            },
            "paper_cards": {
                "input_sha256": artifacts_sha,
                "output_sha256": cards_sha,
                "cache_path": str(settings.paths.papers),
            },
            "concepts": {
                "input_sha256": cards_sha,
                "output_sha256": _sha(concepts_path),
                "cache_path": str(settings.paths.concepts),
            },
            "relation_shortlist": {
                "input_sha256": cards_sha,
                "output_sha256": shortlist_sha,
            },
            "relation_artifact": {
                "input_sha256": shortlist_sha,
                "output_sha256": _sha(relation_path),
                "cache_path": str(publication_path.parent / relation_relative.name),
            },
            "weekly_synthesis": {
                "input_sha256": synthesis_input_sha,
                "output_sha256": _sha(synthesis_path),
                "cache_path": str(publication_path.parent / synthesis_filename),
            },
            "rendering": {
                "input_sha256": _sha(synthesis_path),
                "output_sha256": rendered_sha,
                "cache_path": str(report_relative),
            },
            "catalog_commit": {
                "input_sha256": rendered_sha,
                "output_sha256": _sha(staged / processed_path),
                "cache_path": str(processed_path),
            },
        }
        run_record = WeeklyPipelineRun(
            reference_week=week,
            status="succeeded",
            extraction_sha256=extraction_sha,
            stages=_stages(statuses, details=stage_details),
            selected_ids=selected_ids,
            report_path=str(report_relative / "index.html"),
            processed_count=len(extraction.successful),
            relation_keys=sorted(judged),
            legacy_relation_shortlist=uses_legacy_shortlist,
        )
        atomic_write_model(staged / run_relative, run_record)
        stage_home(root, settings, staged)
        discard_unreferenced_staged_snapshots(root, settings, staged)
        stage_manifest(root, staged)
        commit_staged(staged, root, changed_files(root, staged))
    index_path = resolve_in_workspace(root, report_relative / "index.html")
    if not no_open and not opener(index_path):
        raise WeeklyPipelineError("최종 보고서를 브라우저로 열지 못했습니다")
    pending_path.unlink(missing_ok=True)
    return WeeklyPipelineResult(index_path, resolve_in_workspace(root, run_relative), limit)
