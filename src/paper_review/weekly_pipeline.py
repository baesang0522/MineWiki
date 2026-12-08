"""Phase 5 API-free artifact handshake and resumable weekly completion."""

import hashlib
import json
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
from paper_review.llm.evidence import validate_analysis_evidence, validate_evidence_references
from paper_review.models import (
    ConceptEnrichmentArtifact,
    ConceptsCatalog,
    ExtractionRunRecord,
    PaperAnalysisContent,
    PaperCard,
    PaperCardInput,
    PendingArtifact,
    PendingManifest,
    ProcessedCatalog,
    ProcessedItem,
    PublishedWeek,
    RelationsCatalog,
    ResearchRelationsArtifact,
    SectionAnalysisCollection,
    StudyGuide,
    WeeklyPipelineRun,
    WeeklyStage,
    WeeklySynthesis,
)
from paper_review.news_models import NewsArtifact, load_news
from paper_review.news_pipeline import run_news, validate_news
from paper_review.rendering.home import stage_home
from paper_review.rendering.weekly_final import WeeklyFinalRenderer
from paper_review.rendering.wiki import WikiRenderer, display_cards
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import atomic_write_model, load_model, resolve_in_workspace
from paper_review.study_guide import StudyGuideError, validate_study_guide
from paper_review.wiki_pipeline import commit_staged, run_wiki, validate_relation_endpoints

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
    path = resolve_in_workspace(root, settings.paths.runs / f"{week}.json")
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
) -> None:
    week = extraction.reference_week
    path = resolve_in_workspace(root, settings.paths.runs / "pending" / f"{week}.json")
    atomic_write_model(path, PendingManifest(reference_week=week, artifacts=missing))
    selected_ids = [item.document.stable_id for item in extraction.successful]
    statuses: dict[str, StageStatus] = {
        "collection": "succeeded",
        "selection": "succeeded",
        "extraction": "succeeded",
        "analysis_artifacts": "action_required",
    }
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
    root: Path, settings: AppSettings, extraction: ExtractionRunRecord
) -> tuple[dict[str, PaperAnalysisContent], list[PendingArtifact]]:
    analyses: dict[str, PaperAnalysisContent] = {}
    missing: list[PendingArtifact] = []
    for item in extraction.successful:
        stable_id = item.document.stable_id
        directory = resolve_in_workspace(
            root, settings.paths.analysis_artifacts / stable_path_slug(stable_id)
        )
        specs = [
            ("section_analysis", "section-analyses.json", "section-analysis-v1"),
            ("paper_analysis", "paper-analysis.json", "paper-analysis-v1"),
            ("paper_card_input", "paper-card-input.json", "paper-card-input-v1"),
            ("concept_enrichment", "concept-enrichment.json", "concept-enrichment-v1"),
            ("study_guide", "study-guide.json", "study-guide-v2"),
        ]
        for artifact_type, filename, schema in specs:
            path = directory / filename
            if not path.exists():
                missing.append(
                    PendingArtifact(
                        stable_id=stable_id,
                        document_path=item.document_path,
                        document_sha256=item.document.source_sha256,
                        artifact_type=artifact_type,
                        artifact_path=str(path.relative_to(root)),
                        prompt_version="codex-local-phase5-v1",
                        schema_version=schema,
                        status="missing",
                    )
                )
        analysis_path = directory / "paper-analysis.json"
        if analysis_path.exists():
            analyses[stable_id] = load_model(analysis_path, PaperAnalysisContent)
    return analyses, missing


def _validate_paper_artifacts(
    root: Path,
    settings: AppSettings,
    extraction: ExtractionRunRecord,
    analyses: dict[str, PaperAnalysisContent],
) -> None:
    for extracted in extraction.successful:
        stable_id = extracted.document.stable_id
        directory = resolve_in_workspace(
            root, settings.paths.analysis_artifacts / stable_path_slug(stable_id)
        )
        analysis_path = directory / "paper-analysis.json"
        analysis_sha = _sha(analysis_path)
        analysis = analyses[stable_id]
        load_model(directory / "section-analyses.json", SectionAnalysisCollection)
        validate_analysis_evidence(analysis, extracted.document)
        card_input = load_model(directory / "paper-card-input.json", PaperCardInput)
        concept = load_model(directory / "concept-enrichment.json", ConceptEnrichmentArtifact)
        if card_input.analysis_sha256 != analysis_sha or concept.analysis_sha256 != analysis_sha:
            raise WeeklyPipelineError(f"artifact analysis SHA 불일치: {stable_id}")
        values = [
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
        ]
        for value in values:
            validate_evidence_references(value.evidence, extracted.document)
        for proposal in concept.concepts:
            validate_evidence_references(proposal.evidence, extracted.document)


def _open(path: Path) -> bool:
    return webbrowser.open(path.as_uri())


def _study_guides(
    root: Path,
    settings: AppSettings,
    extraction: ExtractionRunRecord,
    concepts: ConceptsCatalog,
    cards: dict[str, PaperCard],
) -> dict[str, StudyGuide]:
    """Load and validate every canonical guide before report staging begins."""
    guides: dict[str, StudyGuide] = {}
    concepts_path = resolve_in_workspace(root, settings.paths.concepts)
    for extracted in extraction.successful:
        stable_id = extracted.document.stable_id
        safe_id = stable_path_slug(stable_id)
        directory = resolve_in_workspace(root, settings.paths.analysis_artifacts / safe_id)
        guide = load_model(directory / "study-guide.json", StudyGuide)
        if guide.stable_id != stable_id:
            raise WeeklyPipelineError(f"study guide stable_id 불일치: {stable_id}")
        document_path = resolve_in_workspace(
            root, settings.paths.document_cache / safe_id / "document.json"
        )
        try:
            validate_study_guide(
                guide,
                document_path=document_path,
                analysis_path=directory / "paper-analysis.json",
                paper_card_path=resolve_in_workspace(
                    root, settings.paths.papers / f"{safe_id}.json"
                ),
                concept_catalog_path=concepts_path,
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
) -> WeeklyPipelineResult:
    """Resume cached extraction, validate Codex artifacts, and commit a five-paper report."""
    extraction_path = resolve_in_workspace(
        root, settings.paths.runs / "extraction" / f"{week}.json"
    )
    if not resume:
        run_extraction(root, settings, week, limit, window_weeks)
    if not extraction_path.exists():
        raise WeeklyPipelineError(f"extraction run이 없습니다: {extraction_path}")
    extraction = load_model(extraction_path, ExtractionRunRecord)
    extraction_sha = _sha(extraction_path)
    if not extraction.complete or len(extraction.successful) != limit:
        raise WeeklyPipelineError("완료된 다섯 편 extraction이 필요합니다")
    selected_ids = [item.document.stable_id for item in extraction.successful]
    analyses, missing = _paper_artifacts(root, settings, extraction)
    if missing:
        _pending(root, settings, extraction, missing, extraction_sha)
    _validate_paper_artifacts(root, settings, extraction, analyses)

    news_path = resolve_in_workspace(
        root, settings.paths.analysis_artifacts / "weeks" / week / "news.json"
    )
    if news_path.exists():
        news_artifact = load_model(news_path, NewsArtifact)
        if news_artifact.reference_week != week:
            raise WeeklyPipelineError("뉴스 artifact 주차가 일치하지 않습니다")
        validate_news(root, settings, news_artifact)

    for extracted in extraction.successful:
        run_wiki(root, settings, week, extracted.candidate.arxiv_id or extracted.document.stable_id)
    concepts = load_model(resolve_in_workspace(root, settings.paths.concepts), ConceptsCatalog)
    relations_catalog = load_model(
        resolve_in_workspace(root, settings.paths.relations), RelationsCatalog
    )
    cards = {
        item.document.stable_id: load_model(
            resolve_in_workspace(
                root,
                settings.paths.papers / f"{stable_path_slug(item.document.stable_id)}.json",
            ),
            PaperCard,
        )
        for item in extraction.successful
    }
    guides = _study_guides(root, settings, extraction, concepts, cards)
    shortlist = [
        candidate.model_dump(mode="json")
        for card in cards.values()
        for candidate in shortlist_paper_relations(card, list(cards.values()))
        if candidate.source_id < candidate.target_id
    ]
    shortlist.sort(key=lambda value: (str(value["source_id"]), str(value["target_id"])))
    shortlist_sha = _payload_sha(shortlist)
    week_artifacts = resolve_in_workspace(root, settings.paths.analysis_artifacts / "weeks" / week)
    relation_path = week_artifacts / "research-relations.json"
    synthesis_path = week_artifacts / "weekly-synthesis.json"
    pending: list[PendingArtifact] = []
    if not relation_path.exists():
        pending.append(
            PendingArtifact(
                artifact_type="research_relations",
                artifact_path=str(relation_path.relative_to(root)),
                prompt_version="codex-local-phase5-v1",
                schema_version="research-relations-v1",
                status="missing",
            )
        )
    if not synthesis_path.exists():
        pending.append(
            PendingArtifact(
                artifact_type="weekly_synthesis",
                artifact_path=str(synthesis_path.relative_to(root)),
                prompt_version="codex-local-phase5-v1",
                schema_version="weekly-synthesis-v1",
                status="missing",
            )
        )
    if pending:
        _pending(root, settings, extraction, pending, extraction_sha)
    relation_artifact = load_model(relation_path, ResearchRelationsArtifact)
    if (
        relation_artifact.reference_week != week
        or relation_artifact.shortlist_sha256 != shortlist_sha
    ):
        raise WeeklyPipelineError("research relation artifact가 현재 shortlist와 일치하지 않습니다")
    allowed_pairs = {(str(item["source_id"]), str(item["target_id"])) for item in shortlist}
    for relation in relation_artifact.relations:
        pair = tuple(sorted((relation.source_id, relation.target_id)))
        if pair not in allowed_pairs:
            raise WeeklyPipelineError(f"shortlist 밖 논문 관계입니다: {pair}")
    combined_relations = [
        item
        for item in relations_catalog.relations
        if not (
            item.source_kind == item.target_kind == "paper"
            and item.source_id in selected_ids
            and item.target_id in selected_ids
        )
    ] + relation_artifact.relations
    all_cards = [
        load_model(path, PaperCard)
        for path in sorted(resolve_in_workspace(root, settings.paths.papers).glob("*.json"))
    ]
    validate_relation_endpoints(combined_relations, concepts.concepts, all_cards)
    synthesis_input_sha = weekly_synthesis_input_sha256(
        {
            key: _sha(
                resolve_in_workspace(
                    root,
                    settings.paths.analysis_artifacts
                    / stable_path_slug(key)
                    / "paper-analysis.json",
                )
            )
            for key in sorted(analyses)
        },
        cards,
        relation_artifact,
    )
    synthesis = load_model(synthesis_path, WeeklySynthesis)
    if synthesis.reference_week != week or synthesis.input_sha256 != synthesis_input_sha:
        raise WeeklyPipelineError("weekly synthesis가 현재 입력과 일치하지 않습니다")
    if {item.stable_id for item in synthesis.papers} != set(selected_ids) or len(
        synthesis.papers
    ) != limit:
        raise WeeklyPipelineError(
            "weekly synthesis는 성공한 다섯 편을 정확히 한 번씩 참조해야 합니다"
        )

    report_relative = settings.paths.reports / week
    processed_path = settings.paths.processed_items
    relations_path = settings.paths.relations
    run_relative = settings.paths.runs / f"{week}.json"
    with tempfile.TemporaryDirectory(dir=root, prefix=".weekly-stage-") as temp_name:
        staged = Path(temp_name)
        publication = PublishedWeek.from_extraction(extraction)
        publication_path = settings.paths.analysis_artifacts / "weeks" / week / "publication.json"
        atomic_write_model(staged / publication_path, publication)
        rendered = WeeklyFinalRenderer(resolve_in_workspace(root, settings.paths.templates)).render(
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
        existing = load_model(resolve_in_workspace(root, processed_path), ProcessedCatalog)
        by_id = {
            preferred_identifier(doi=item.doi, arxiv_id=item.arxiv_id, url=item.source_url): item
            for item in existing.items
        }
        for order, extracted in enumerate(extraction.successful, start=1):
            candidate = extracted.candidate
            identifier = preferred_identifier(
                doi=candidate.doi, arxiv_id=candidate.arxiv_id, url=candidate.source_url
            )
            by_id[identifier] = ProcessedItem(
                title=candidate.title,
                source_url=candidate.source_url,
                doi=candidate.doi,
                arxiv_id=candidate.arxiv_id,
                processed_week=week,
                report_path=f"reports/{week}/papers/{order:02d}-{stable_path_slug(extracted.document.stable_id)}.html",
                discovered_from=sorted(
                    {item.source for item in candidate.discovered_from},
                    key=lambda value: value.value,
                ),
                published_date=candidate.published_date,
                date_source=candidate.date_source,
            )
        atomic_write_model(staged / processed_path, ProcessedCatalog(items=list(by_id.values())))
        atomic_write_model(staged / relations_path, RelationsCatalog(relations=combined_relations))
        graph_files = WikiRenderer(
            resolve_in_workspace(root, settings.paths.templates)
        ).render_graph(
            staged / "knowledge",
            concepts.concepts,
            combined_relations,
            display_cards(staged, settings, all_cards),
            load_news(root, settings).records,
        )
        statuses: dict[str, StageStatus] = {name: "succeeded" for name in WEEKLY_STAGE_NAMES}
        statuses["browser_open"] = "skipped" if no_open else "succeeded"
        artifact_hashes = {
            str(path.relative_to(root)): _sha(path)
            for item in extraction.successful
            for path in sorted(
                resolve_in_workspace(
                    root,
                    settings.paths.analysis_artifacts / stable_path_slug(item.document.stable_id),
                ).glob("*.json")
            )
        }
        artifacts_sha = analysis_artifacts_sha256(artifact_hashes)
        cards_sha = _payload_sha(
            {key: value.model_dump(mode="json") for key, value in sorted(cards.items())}
        )
        concepts_path = resolve_in_workspace(root, settings.paths.concepts)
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
                "cache_path": str(relation_path.relative_to(root)),
            },
            "weekly_synthesis": {
                "input_sha256": synthesis_input_sha,
                "output_sha256": _sha(synthesis_path),
                "cache_path": str(synthesis_path.relative_to(root)),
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
        )
        atomic_write_model(staged / run_relative, run_record)
        stage_home(root, settings, staged)
        relative_rendered = [path.relative_to(staged) for path in rendered]
        shutil_file = report_relative / "assets" / "style.css"
        commit_staged(
            staged,
            root,
            [
                processed_path,
                relations_path,
                *relative_rendered,
                *(path.relative_to(staged) for path in graph_files),
                shutil_file,
                run_relative,
                publication_path,
                Path("index.html"),
            ],
        )
    index_path = resolve_in_workspace(root, report_relative / "index.html")
    if news_path.exists():
        run_news(root, settings, week)
    if not no_open and not opener(index_path):
        raise WeeklyPipelineError("최종 보고서를 브라우저로 열지 못했습니다")
    resolve_in_workspace(root, settings.paths.runs / "pending" / f"{week}.json").unlink(
        missing_ok=True
    )
    return WeeklyPipelineResult(index_path, resolve_in_workspace(root, run_relative), limit)
