"""Read-only inventory and integrity checks for the existing MineWiki layout."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from html.parser import HTMLParser
from pathlib import Path
from time import perf_counter
from typing import Literal
from urllib.parse import unquote

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field, ValidationError

from paper_review.config import AppSettings
from paper_review.identifiers import normalize_arxiv_id, normalize_doi, normalize_url
from paper_review.knowledge.catalog import concept_index, resolve_endpoint_id
from paper_review.llm.evidence import validate_analysis_evidence, validate_evidence_references
from paper_review.models import (
    ConceptEnrichmentArtifact,
    ConceptsCatalog,
    DocumentManifest,
    EvidenceReference,
    ExtractionRunRecord,
    PaperAnalysisContent,
    PaperCard,
    PaperCardFields,
    PaperCardInput,
    PaperDocument,
    PendingManifest,
    ProcessedCatalog,
    RelationsCatalog,
    ResearchRelationsArtifact,
    SectionAnalysisCollection,
    StrictModel,
    StudyGuide,
    WeeklyPaperInput,
    WeeklyPipelineRun,
    WeeklySynthesis,
)
from paper_review.news_models import NewsArtifact, NewsCatalog
from paper_review.news_pipeline import validate_news
from paper_review.storage.document_store import DocumentStore, stable_path_slug
from paper_review.storage.json_store import StorageError, load_model, model_file_bytes
from paper_review.storage.legacy import LegacyPaths
from paper_review.study_guide import file_sha256
from paper_review.weekly_inputs import projected_analysis
from paper_review.weekly_pipeline import (
    WEEKLY_STAGE_NAMES,
    analysis_artifacts_sha256,
    weekly_synthesis_input_sha256,
)
from paper_review.wiki_pipeline import (
    WikiPipelineError,
    validate_paper_evidence,
    validate_relation_endpoints,
)

ROOTS = ("catalog", "analysis", "cache/documents", "cache/analysis", "knowledge", "reports", "runs")
ARTIFACTS: dict[str, type[BaseModel]] = {
    "section-analyses.json": SectionAnalysisCollection,
    "paper-card-input.json": PaperCardInput,
    "concept-enrichment.json": ConceptEnrichmentArtifact,
    "study-guide.json": StudyGuide,
}
WEEK = re.compile(r"\d{4}-W\d{2}")


class FileRecord(StrictModel):
    sha256: str
    bytes: int
    git_tracked: bool | None


class Snapshot(StrictModel):
    version: Literal[1]
    files: dict[str, FileRecord]
    identifiers: dict[str, list[str]]
    references: dict[str, list[str]]
    # Derived for retention decisions; keep the persisted Phase 0 inventory compatible.
    pending_analysis_inputs: list[str] = Field(default_factory=list, exclude=True)
    issues: list[str]
    bytes_by_directory: dict[str, int]
    weekly_stages: dict[str, dict[str, str]]
    relation_counts: dict[str, int]
    codex_artifacts: int
    elapsed_seconds: float


def _tracked_files(root: Path, roots: Sequence[str]) -> set[str] | None:
    if not (root / ".git").exists():
        return None
    result = subprocess.run(
        ["git", "ls-files", "-z", "--", *roots],
        cwd=root,
        capture_output=True,
        check=True,
        timeout=30,
    )
    return set(result.stdout.decode("utf-8").rstrip("\0").split("\0")) - {""}


def _evidence(value: object) -> Iterator[EvidenceReference]:
    if isinstance(value, EvidenceReference):
        yield value
    elif isinstance(value, BaseModel):
        for _, child in value:
            yield from _evidence(child)
    elif isinstance(value, list):
        for child in value:
            yield from _evidence(child)
    elif isinstance(value, dict):
        for child in value.values():
            yield from _evidence(child)


class AnchorFinder(HTMLParser):
    """Recognize an HTML id without resolving the link through the filesystem."""

    def __init__(self, anchor: str) -> None:
        super().__init__()
        self.anchor = anchor
        self.found = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.found |= ("id", self.anchor) in attrs


class Inventory:
    """Collect file metadata and check references without reading outside the inventory."""

    def __init__(
        self, root: Path, roots: Sequence[str] = ROOTS, *, excluded: str | None = None
    ) -> None:
        self.root = root.resolve()
        self.files: dict[str, FileRecord] = {}
        self.references: dict[str, set[str]] = {}
        self.issues: list[str] = []
        self.symlinks: set[str] = set()
        self.sizes: Counter[str] = Counter()
        tracked = _tracked_files(self.root, roots)
        self.excluded_present = bool(
            excluded is not None
            and any(Path(path).is_relative_to(excluded) for path in tracked or ())
        )
        for directory in roots:
            path = self.root / directory
            if any(parent.is_symlink() for parent in [path, *path.parents] if parent != self.root):
                self.issues.append(f"symlink: {directory}")
                self.symlinks.add(directory)
                continue
            if not path.exists():
                continue
            if not path.is_dir():
                self.issues.append(f"디렉터리 필요: {directory}")
                continue
            for folder, dirs, names in path.walk(on_error=self._walk_error):
                for name in sorted(dirs + names):
                    child = folder / name
                    key = child.relative_to(self.root).as_posix()
                    if key == excluded:
                        self.excluded_present = True
                        if name in dirs:
                            dirs.remove(name)
                        continue
                    if child.is_symlink():
                        self.issues.append(f"symlink: {key}")
                        self.symlinks.add(key)
                    elif child.is_file():
                        size = child.stat().st_size
                        self.files[key] = FileRecord(
                            sha256=file_sha256(child),
                            bytes=size,
                            git_tracked=None if tracked is None else key in tracked,
                        )
                        self.sizes[directory] += size
                    elif name in names:
                        self.issues.append(f"일반 파일 필요: {key}")
        if tracked is not None:
            self.issues.extend(
                f"Git 추적 파일 누락: {path}"
                for path in tracked - self.files.keys()
                if excluded is None or not Path(path).is_relative_to(excluded)
            )

    def _walk_error(self, exc: OSError) -> None:
        self.issues.append(f"목록 조회 실패: {exc}")

    def file(self, owner: str, target: str, sha256: str | None = None) -> FileRecord | None:
        self.references.setdefault(owner, set()).add(target)
        return self.check_file(owner, target, sha256)

    def check_file(self, owner: str, target: str, sha256: str | None = None) -> FileRecord | None:
        record = self.files.get(target)
        if record is None:
            self.issues.append(f"파일 참조 누락: {owner} -> {target}")
        elif sha256 is not None and record.sha256 != sha256:
            self.issues.append(f"SHA-256 불일치: {owner} -> {target}")
        return record

    def html(self, owner: str, link: str) -> None:
        path, _, anchor = link.partition("#")
        if self.file(owner, path) is not None and anchor:
            parser = AnchorFinder(anchor)
            parser.feed((self.root / path).read_text(encoding="utf-8", errors="replace"))
            if not parser.found:
                self.issues.append(f"HTML 앵커 누락: {owner} -> {link}")

    def model[ModelT: BaseModel](self, path: str, kind: type[ModelT]) -> ModelT | None:
        if path in self.files:
            try:
                return load_model(self.root / path, kind)
            except (StorageError, UnicodeError):
                self.issues.append(f"JSON 또는 스키마 오류: {path}")
        return None

    def ids(self, owner: str, kind: str, values: Sequence[str], known: set[str]) -> None:
        for value in values:
            target = f"{kind}:{value}"
            self.references.setdefault(owner, set()).add(target)
            if value not in known:
                self.issues.append(f"식별자 참조 누락: {owner} -> {target}")

    def unique(self, owner: str, identifiers: list[str]) -> list[str]:
        counts = Counter(identifiers)
        self.issues.extend(f"식별자 중복: {owner} -> {key}" for key in counts if counts[key] > 1)
        return sorted(counts)


def _document(inventory: Inventory, owner: str, stable_id: str) -> PaperDocument | None:
    raw_directory = f"cache/documents/{stable_path_slug(stable_id)}"
    manifest_path = f"{raw_directory}/manifest.json"
    document_path = f"{raw_directory}/document.json"
    inventory.file(owner, manifest_path)
    inventory.file(owner, document_path)
    manifest = inventory.model(manifest_path, DocumentManifest)
    document = inventory.model(document_path, PaperDocument)
    if manifest:
        raw = inventory.file(
            manifest_path,
            f"{raw_directory}/{DocumentStore.source_filename(manifest)}",
            manifest.source_sha256,
        )
        if raw and raw.bytes != manifest.source_bytes:
            inventory.issues.append(f"원문 크기 불일치: {manifest_path}")
        if manifest.stable_id != stable_id or (
            document
            and (
                document.source_sha256 != manifest.source_sha256
                or document.source != manifest.source
                or document.source_url != manifest.source_url
                or document.parser_name != manifest.parser_name
                or document.parser_version != manifest.parser_version
            )
        ):
            inventory.issues.append(f"원문 provenance 불일치: {manifest_path}")
    if document and document.stable_id != stable_id:
        inventory.issues.append(f"문서 ID 불일치: {document_path}")
    return document


def _pending_analysis(
    inv: Inventory, owner: str, document: PaperDocument, digest: str | None = None
) -> list[str]:
    slug = stable_path_slug(document.stable_id)
    directory = f"analysis/{slug}"
    analysis_path = f"{directory}/paper-analysis.json"
    sections_path = f"{directory}/section-analyses.json"
    card_path = f"{directory}/paper-card-input.json"
    concept_path = f"{directory}/concept-enrichment.json"
    paths = [analysis_path, sections_path, card_path, concept_path]
    # Resume selects the individual artifacts if even one exists, ahead of a weekly bundle.
    if any(target in inv.files for target in paths):
        analysis_record = inv.check_file(owner, analysis_path, digest)
        for target in paths[1:]:
            inv.check_file(owner, target)
        analysis = inv.model(analysis_path, PaperAnalysisContent)
        sections = inv.model(sections_path, SectionAnalysisCollection)
        card_input = inv.model(card_path, PaperCardInput)
        enrichment = inv.model(concept_path, ConceptEnrichmentArtifact)
        for target, artifact in ((card_path, card_input), (concept_path, enrichment)):
            if artifact and (
                artifact.stable_id != document.stable_id
                or (analysis_record and artifact.analysis_sha256 != analysis_record.sha256)
            ):
                inv.issues.append(f"대기 작업 분석 ID 또는 SHA-256 불일치: {target}")
        if analysis is None or sections is None or card_input is None or enrichment is None:
            return paths
        card: PaperCardFields = card_input
        concepts = enrichment.concepts
        source = directory
    else:
        bundle = f"runs/inputs/{Path(owner).stem}/{slug}.json"
        paths = [bundle]
        inv.check_file(owner, bundle)
        paper = inv.model(bundle, WeeklyPaperInput)
        if paper is None:
            return paths
        if paper.stable_id != document.stable_id or paper.document_sha256 != document.source_sha256:
            inv.issues.append(f"주간 논문 입력과 원문 ID 또는 SHA 불일치: {bundle}")
        analysis = projected_analysis(paper)
        if digest is not None and hashlib.sha256(model_file_bytes(analysis)).hexdigest() != digest:
            inv.issues.append(f"대기 작업 분석 SHA-256 불일치: {owner} -> {bundle}")
        sections, card, concepts = paper.sections, paper.card, paper.concepts
        source = bundle
    try:
        validate_paper_evidence(document, analysis, sections, card, concepts)
    except WikiPipelineError as exc:
        inv.issues.append(f"대기 작업 근거 오류: {owner} -> {source}: {exc}")
    return paths


def _pending_inputs(inv: Inventory, path: str, analysis_inputs: set[str]) -> None:
    week = Path(path).stem
    pending = inv.model(path, PendingManifest)
    if pending is None:
        return
    if not WEEK.fullmatch(week) or pending.reference_week != week:
        inv.issues.append(f"대기 작업 주차 불일치: {path}")
        return

    run_path = f"runs/{week}.json"
    run = inv.model(run_path, WeeklyPipelineRun)
    if run_path in inv.files:
        inv.file(path, run_path)
    extraction_path = f"runs/extraction/{week}.json"
    inv.file(path, extraction_path, run.extraction_sha256 if run else None)
    extraction = inv.model(extraction_path, ExtractionRunRecord)
    if extraction is None:
        return
    selected = {item.document.stable_id: item for item in extraction.successful}
    if (
        extraction.reference_week != week
        or not extraction.complete
        or len(selected) != len(extraction.successful)
        or len(selected) != extraction.requested_count
        or (run and (run.reference_week != week or run.selected_ids != list(selected)))
    ):
        inv.issues.append(f"대기 작업 추출 기록 불일치: {extraction_path}")
    for stable_id, extracted in selected.items():
        document_path = f"cache/documents/{stable_path_slug(stable_id)}/document.json"
        document = _document(inv, path, stable_id)
        if extracted.document_path != document_path or (
            document and document != extracted.document
        ):
            inv.issues.append(f"추출 문서 불일치: {extraction_path} -> {document_path}")

    checked_guides: set[str] = set()
    needs_all_analysis = False
    for task in pending.artifacts:
        if task.artifact_path in inv.files:
            inv.file(path, task.artifact_path)
        if (
            task.artifact_type in {"news", "research_relations", "weekly_synthesis"}
            and task.stable_id is None
            and task.document_path is None
            and task.document_sha256 is None
        ):
            needs_all_analysis = True
            continue
        item = selected.get(task.stable_id or "")
        if (
            item is None
            or task.document_path != item.document_path
            or task.document_sha256 != item.document.source_sha256
        ):
            inv.issues.append(f"대기 작업 입력 불일치: {path} -> {task.document_path}")
            continue
        # Top-level document_sha256 locks the raw source. The guide also locks JSON bytes.
        inv.file(path, item.document_path, task.inputs.get("document_sha256"))
        if task.artifact_type == "study_guide":
            needs_all_analysis = True
            analysis_inputs.update(
                _pending_analysis(inv, path, item.document, task.inputs.get("analysis_sha256", ""))
            )
            checked_guides.add(item.document.stable_id)

    # Every task issued after card preparation resumes by rebuilding all selected cards.
    if needs_all_analysis:
        for stable_id, item in selected.items():
            if stable_id not in checked_guides:
                analysis_inputs.update(_pending_analysis(inv, path, item.document))


def _paper(
    inventory: Inventory,
    card_path: str,
    card: PaperCard,
    concept_ids: set[str],
    paper_ids: set[str],
    report_path: str | None,
) -> PaperDocument | None:
    slug = stable_path_slug(card.stable_id)
    directory = f"analysis/{slug}"
    raw_directory = f"cache/documents/{slug}"
    document_path = f"{raw_directory}/document.json"
    analysis_path = f"{directory}/paper-analysis.json"

    document = _document(inventory, card_path, card.stable_id)
    inventory.file(card_path, analysis_path, card.source_analysis_sha256)
    if card.analysis_path and card.analysis_path != analysis_path:
        inventory.file(card_path, card.analysis_path, card.source_analysis_sha256)
    # Historic cards use an unnumbered link while formal reports use the processed path.
    if card.html_path:
        target = card.html_path
        if (
            target not in inventory.files
            and report_path
            and Path(target).parent == Path(report_path).parent
            and Path(target).name == f"{slug}.html"
            and re.fullmatch(rf"\d+-{re.escape(slug)}\.html", Path(report_path).name)
        ):
            target = report_path
        inventory.file(card_path, target)
    inventory.ids(card_path, "concept", card.concept_ids, concept_ids)

    analysis = inventory.model(analysis_path, PaperAnalysisContent)
    if analysis and document:
        try:
            validate_analysis_evidence(analysis, document)
        except ValueError:
            inventory.issues.append(f"분석 근거 오류: {analysis_path}")
    models: dict[str, BaseModel] = {card_path: card}
    for name, kind in ARTIFACTS.items():
        path = f"{directory}/{name}"
        if report_path or name != "study-guide.json":
            inventory.file(card_path, path)
        artifact = inventory.model(path, kind)
        if artifact is not None:
            models[path] = artifact
    for path, model in models.items():
        if isinstance(model, SectionAnalysisCollection):
            indices = sorted(item.batch_index for item in model.items)
            # shortcut: no historic batch count, check the final index once counts are recorded.
            if not indices or indices != list(range(len(indices))):
                inventory.issues.append(f"분석 배치 인덱스 오류: {path}")
        if isinstance(model, (PaperCardInput, ConceptEnrichmentArtifact, StudyGuide)):
            if model.stable_id != card.stable_id:
                inventory.issues.append(f"artifact ID 불일치: {path}")
            inventory.file(path, analysis_path, model.analysis_sha256)
        if isinstance(model, StudyGuide):
            inventory.file(path, document_path, model.document_sha256)
            inventory.file(path, card_path, model.paper_card_sha256)
            digest = model.concept_catalog_sha256
            if not re.fullmatch(r"[a-f0-9]{64}", digest):
                inventory.issues.append(f"개념 snapshot SHA 형식 오류: {path}")
                continue
            live = inventory.files.get("catalog/concepts.json")
            locked = (
                "catalog/concepts.json"
                if live and live.sha256 == digest
                else f"catalog/snapshots/{digest}.json"
            )
            inventory.file(path, locked, digest)
            catalog = inventory.model(locked, ConceptsCatalog)
            if catalog:
                inventory.ids(
                    path,
                    "concept",
                    [link.slug for link in model.further_reading_concepts],
                    {item.slug for item in catalog.concepts} & concept_ids,
                )
            inventory.ids(
                path, "paper", [link.stable_id for link in model.related_papers], paper_ids
            )
        if document:
            try:
                validate_evidence_references(list(_evidence(model)), document)
            except ValueError:
                inventory.issues.append(f"논문 근거 오류: {path}")
    return document


def _weekly_cover(inv: Inventory, owner: str, path: str, expected: set[str]) -> None:
    if not inv.file(owner, path):
        return
    cover = BeautifulSoup(
        (inv.root / path).read_text(encoding="utf-8", errors="replace"), "html.parser"
    )
    targets: Counter[str] = Counter()
    for link in cover.select(".paper-list a.button, a[href^='papers/']"):
        href = link.get_attribute_list("href")[0] or ""
        filename, _, anchor = href.partition("#")
        target = Path(path).parent / unquote(filename.partition("?")[0])
        targets[str(target)] += 1
        inv.html(path, f"{target}#{anchor}" if anchor else str(target))
    inv.issues.extend(
        f"주간 상세 링크 누락: {path} -> {target}" for target in expected - targets.keys()
    )
    inv.issues.extend(
        f"주간 상세 링크 중복: {path} -> {target}" for target, count in targets.items() if count > 1
    )
    inv.issues.extend(
        f"주간 상세 링크 대상 오류: {path} -> {target}" for target in targets.keys() - expected
    )


def _completed_stages(inv: Inventory, path: str, run: WeeklyPipelineRun) -> None:
    for name in WEEKLY_STAGE_NAMES:
        statuses = [stage.status for stage in run.stages if stage.name == name]
        if name == "browser_open" and statuses in ([], ["skipped"]):
            continue
        if statuses != ["succeeded"]:
            inv.issues.append(f"주간 실행 단계 오류: {path} -> {name}")

    directories = {f"analysis/{stable_path_slug(key)}" for key in run.selected_ids}
    digest = analysis_artifacts_sha256(
        {
            name: record.sha256
            for name, record in inv.files.items()
            if name.endswith(".json") and name.rpartition("/")[0] in directories
        }
    )
    for stage in run.stages:
        if stage.name == "weekly_synthesis" and stage.output_sha256 is not None:
            inv.file(
                path,
                f"analysis/weeks/{run.reference_week}/weekly-synthesis.json",
                stage.output_sha256,
            )
    if run.recorded_analysis_hashes() - {digest}:
        inv.issues.append(f"주간 분석 파일 SHA-256 불일치: {path}")


def scan(root: Path) -> Snapshot:
    """Read known data paths and return integrity issues, dependencies and size metrics."""
    started = perf_counter()
    inv = Inventory(root)
    filenames = sorted(inv.files)
    pending_analysis_inputs: set[str] = set()
    for path in filenames:
        if Path(path).full_match("runs/pending/*.json"):
            _pending_inputs(inv, path, pending_analysis_inputs)
    for path in ("catalog/processed_items.json", "catalog/concepts.json", "catalog/relations.json"):
        inv.file("catalog", path)
    processed = inv.model("catalog/processed_items.json", ProcessedCatalog) or ProcessedCatalog()
    concepts = inv.model("catalog/concepts.json", ConceptsCatalog) or ConceptsCatalog()
    relations = inv.model("catalog/relations.json", RelationsCatalog) or RelationsCatalog()
    news = inv.model("catalog/news.json", NewsCatalog) or NewsCatalog()
    cards = {
        path: card
        for path in filenames
        if Path(path).parent == Path("catalog/papers") and path.endswith(".json")
        if (card := inv.model(path, PaperCard)) is not None
    }
    paper_ids = set(inv.unique("catalog/papers", [card.stable_id for card in cards.values()]))
    concept_ids = set(
        inv.unique("catalog/concepts.json", [item.slug for item in concepts.concepts])
    )
    arxiv = {
        key: card.stable_id for card in cards.values() if (key := normalize_arxiv_id(card.arxiv_id))
    }
    dois = {key: card.stable_id for card in cards.values() if (key := normalize_doi(card.doi))}
    reports: dict[str, str] = {}
    weeks: set[str] = set()
    for item in processed.items:
        weeks.add(item.processed_week)
        arxiv_id, doi = normalize_arxiv_id(item.arxiv_id), normalize_doi(item.doi)
        stable_id = (
            arxiv.get(arxiv_id or "")
            or dois.get(doi or "")
            or f"url:{normalize_url(item.source_url) or item.source_url}"
        )
        owner = f"processed:{stable_id}"
        inv.file(owner, item.report_path)
        inv.ids(owner, "paper", [stable_id], paper_ids)
        if stable_id in reports:
            inv.issues.append(f"처리 논문 중복: {stable_id}")
        reports[stable_id] = item.report_path
    documents = {}
    for path, card in cards.items():
        inv.file(f"paper:{card.stable_id}", path)
        if Path(path).stem != stable_path_slug(card.stable_id):
            inv.issues.append(f"논문 카드 경로와 ID 불일치: {path}")
        if document := _paper(inv, path, card, concept_ids, paper_ids, reports.get(card.stable_id)):
            documents[card.stable_id] = document

    for concept in concepts.concepts:
        owner = f"concept:{concept.slug}"
        inv.file(owner, "catalog/concepts.json")
        for target in [concept.html_path, *concept.sources, concept.content_path]:
            if target:
                inv.file(owner, target)
        inv.ids(owner, "paper", concept.paper_links, paper_ids)
        inv.ids(owner, "concept", concept.prerequisites + concept.related_concepts, concept_ids)

    for path in filenames:
        if Path(path).parent == Path("catalog/snapshots") and path.endswith(".json"):
            inv.file("catalog/snapshots", path, Path(path).stem)
            inv.model(path, ConceptsCatalog)

    stages: dict[str, dict[str, str]] = {}
    news_paths = {path for path in filenames if Path(path).match("analysis/weeks/*/news.json")}
    for path in filenames:
        if not Path(path).match("runs/news/*.json"):
            continue
        published = inv.model(path, NewsArtifact)
        if published is None:
            continue
        week = published.reference_week
        if week != Path(path).stem:
            inv.issues.append(f"뉴스 발행 기록 주차 불일치: {path}")
        artifact_path = f"analysis/weeks/{week}/news.json"
        inv.file(path, artifact_path)
        inv.file(path, f"reports/news/{week}.html")
        news_paths.add(artifact_path)
        for published_item in published.items:
            if not any(
                record.week <= week
                and (
                    record.item.announcement_url == published_item.announcement_url
                    or record.item.event_key == published_item.event_key
                )
                for record in news.records
            ):
                inv.issues.append(f"발행 뉴스 카탈로그 누락: {path} -> {published_item.event_key}")
    for entry in news.records:
        owner = f"news:{entry.id}"
        inv.file(owner, "catalog/news.json")
        inv.html(owner, entry.html_path)
        artifact_path = f"analysis/weeks/{entry.week}/news.json"
        inv.file(owner, artifact_path)
        news_paths.add(artifact_path)
        inv.ids(owner, "concept", list(entry.concept_slugs.values()), concept_ids)
        inv.ids(owner, "paper", entry.item.related_paper_ids, paper_ids)
        for source in entry.item.sources:
            inv.file(owner, source.snapshot_path, source.sha256)
    # validate_news also reads every direct paper JSON, not only the news snapshots.
    unsafe_news_papers = any(
        path in {"catalog", "catalog/papers"} or Path(path).match("catalog/papers/*.json")
        for path in inv.symlinks
    )
    for path in sorted(news_paths):
        artifact = inv.model(path, NewsArtifact)
        if artifact and artifact.reference_week != Path(path).parent.name:
            inv.issues.append(f"뉴스 주차 불일치: {path}")
        if artifact:
            for record in news.records:
                if record.week == artifact.reference_week and record.item not in artifact.items:
                    inv.issues.append(f"뉴스 카탈로그와 주간 artifact 불일치: {path} {record.id}")
            sources = [source for item in artifact.items for source in item.sources]
            readable = [inv.file(path, source.snapshot_path, source.sha256) for source in sources]
            if (
                all(readable)
                and all(source.snapshot_path.startswith("analysis/news/") for source in sources)
                and not unsafe_news_papers
            ):
                try:
                    validate_news(inv.root, AppSettings(paths=LegacyPaths()), artifact)
                except (ValueError, StorageError, OSError):
                    inv.issues.append(f"뉴스 근거 또는 참조 오류: {path}")
            elif any(not source.snapshot_path.startswith("analysis/news/") for source in sources):
                inv.issues.append(f"뉴스 원문 경로 오류: {path}")

    relation_groups = {"catalog/relations.json": relations.relations}
    for week in sorted(
        weeks
        | {
            Path(path).parent.name
            for path in filenames
            if Path(path).match("reports/*/index.html") and WEEK.fullmatch(Path(path).parent.name)
        }
    ):
        owner = f"week:{week}"
        run_path = f"runs/{week}.json"
        inv.file(owner, run_path)
        run = inv.model(run_path, WeeklyPipelineRun)
        if run:
            stages[week] = {stage.name: stage.status for stage in run.stages}
            inv.ids(run_path, "paper", run.selected_ids, paper_ids)
            if run.reference_week != week or run.status != "succeeded":
                inv.issues.append(f"정식 주간 실행 주차 또는 상태 오류: {run_path}")
            if run.status == "succeeded":
                _completed_stages(inv, run_path, run)
            if run.report_path:
                inv.file(run_path, run.report_path)
        expected_reports = {
            item.report_path for item in processed.items if item.processed_week == week
        }
        if run:
            expected_reports.update(reports[key] for key in run.selected_ids if key in reports)
        _weekly_cover(inv, owner, f"reports/{week}/index.html", expected_reports)
        synthesis_path = f"analysis/weeks/{week}/weekly-synthesis.json"
        relation_path = f"analysis/weeks/{week}/research-relations.json"
        inv.file(owner, synthesis_path)
        inv.file(owner, relation_path)
        synthesis = inv.model(synthesis_path, WeeklySynthesis)
        weekly_relations = inv.model(relation_path, ResearchRelationsArtifact)
        if synthesis:
            ids = [item.stable_id for item in synthesis.papers]
            inv.ids(
                synthesis_path,
                "paper",
                ids
                + [item.stable_id for item in synthesis.reading_order]
                + [key for group in synthesis.topic_groups.values() for key in group],
                paper_ids,
            )
            if synthesis.reference_week != week or (
                run and sorted(ids) != sorted(run.selected_ids)
            ):
                inv.issues.append(f"주간 종합 주차 또는 논문 목록 오류: {synthesis_path}")
            selected_ids = set(run.selected_ids if run else ids)
            analysis_hashes = {}
            weekly_cards = {}
            inv.file(synthesis_path, relation_path)
            for stable_id in sorted(selected_ids):
                slug = stable_path_slug(stable_id)
                analysis_path = f"analysis/{slug}/paper-analysis.json"
                if analysis_record := inv.file(synthesis_path, analysis_path):
                    analysis_hashes[stable_id] = analysis_record.sha256
                card_path = f"catalog/papers/{slug}.json"
                inv.file(synthesis_path, card_path)
                if (selected_card := cards.get(card_path)) and selected_card.stable_id == stable_id:
                    weekly_cards[stable_id] = selected_card
            if (
                weekly_relations
                and analysis_hashes.keys() == weekly_cards.keys() == selected_ids
                and synthesis.input_sha256
                != weekly_synthesis_input_sha256(analysis_hashes, weekly_cards, weekly_relations)
            ):
                inv.issues.append(f"주간 종합 입력 SHA-256 불일치: {synthesis_path}")
        if weekly_relations:
            relation_groups[relation_path] = weekly_relations.relations
            if weekly_relations.reference_week != week:
                inv.issues.append(f"주간 관계 주차 불일치: {relation_path}")

    relation_counts: Counter[str] = Counter()
    aliases = concept_index(concepts.concepts)
    relation_ids: list[str] = []
    for path, entries in relation_groups.items():
        for relation in entries:
            ends = (
                f"{relation.source_kind}:{relation.source_id}"
                f"->{relation.target_kind}:{relation.target_id}"
            )
            for kind, item_id in (
                (relation.source_kind, relation.source_id),
                (relation.target_kind, relation.target_id),
            ):
                resolved_id = resolve_endpoint_id(kind, item_id, aliases)
                inv.ids(path, kind, [resolved_id], paper_ids if kind == "paper" else concept_ids)
            if path == "catalog/relations.json":
                relation_ids.append(f"{ends}:{relation.relation_type.value}")
                relation_counts[f"{relation.source_kind}->{relation.target_kind}"] += 1
            try:
                validate_relation_endpoints([relation], concepts.concepts, list(cards.values()))
                if relation.evidence_refs:
                    document = documents.get(relation.source_id)
                    if document is None:
                        inv.issues.append(f"관계 근거 문서 누락: {path} {ends}")
                    else:
                        validate_evidence_references(relation.evidence_refs, document)
            except (WikiPipelineError, ValueError):
                inv.issues.append(f"관계 endpoint 또는 근거 오류: {path} {ends}")

    return Snapshot(
        version=1,
        files={path: inv.files[path] for path in filenames},
        identifiers={
            "paper": sorted(paper_ids),
            "processed": sorted(reports),
            "concept": sorted(concept_ids),
            "news": inv.unique("catalog/news.json", [item.id for item in news.records]),
            "week": sorted(stages),
            "relation": inv.unique("catalog/relations.json", relation_ids),
        },
        references={key: sorted(values) for key, values in sorted(inv.references.items())},
        pending_analysis_inputs=sorted(pending_analysis_inputs),
        issues=sorted(set(inv.issues)),
        bytes_by_directory={directory: inv.sizes[directory] for directory in ROOTS},
        weekly_stages=stages,
        relation_counts=dict(sorted(relation_counts.items())),
        codex_artifacts=sum(
            path.startswith("analysis/")
            and path.endswith(".json")
            and not path.startswith("analysis/news/")
            for path in filenames
        ),
        elapsed_seconds=round(perf_counter() - started, 6),
    )


def compare(baseline: Snapshot, current: Snapshot) -> dict[str, list[str]]:
    """Identify missing or changed bytes and lost Git tracking, allowing additional files."""
    before, after = baseline.files, current.files
    return {
        "missing": sorted(before.keys() - after.keys()),
        "changed": sorted(
            path
            for path in before.keys() & after.keys()
            if before[path].sha256 != after[path].sha256
            or (before[path].git_tracked is True and after[path].git_tracked is False)
        ),
        "added": sorted(after.keys() - before.keys()),
        "issues": sorted(set(current.issues) - set(baseline.issues)),
        "known_issues": sorted(set(current.issues) & set(baseline.issues)),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Scan the current directory or compare it against a baseline JSON on stdin."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("scan", "compare"))
    args = parser.parse_args(argv)
    try:
        if args.mode == "scan":
            current = scan(Path.cwd())
            print(current.model_dump_json(indent=2))
            return int(bool(current.issues))
        baseline = Snapshot.model_validate_json(sys.stdin.read())
        result = compare(baseline, scan(Path.cwd()))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(any(result[key] for key in ("missing", "changed", "issues")))
    except (OSError, subprocess.SubprocessError, ValidationError, ValueError) as exc:
        print(f"보존 검증 실행 오류: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
