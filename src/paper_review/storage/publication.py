"""Migrate the published archive into cache-independent, byte-preserving records."""

import hashlib
import re
import tempfile
from pathlib import Path
from typing import Literal

from bs4 import BeautifulSoup
from pydantic import ValidationError

from paper_review.config import AppSettings
from paper_review.models import (
    ConceptEnrichmentArtifact,
    ConceptsCatalog,
    DocumentManifest,
    ExtractionRunRecord,
    PaperAnalysisContent,
    PaperCard,
    PaperCardInput,
    PaperDocument,
    PaperSource,
    ProcessedCatalog,
    ProcessedItem,
    PublishedPaper,
    PublishedWeek,
    RelationsCatalog,
    SectionAnalysisCollection,
    StrictModel,
    StudyGuide,
    WeeklyPipelineRun,
    WeeklySynthesis,
)
from paper_review.news_models import NewsArtifact, load_news
from paper_review.news_pipeline import validate_news
from paper_review.storage.document_store import DocumentStore, stable_path_slug
from paper_review.storage.json_store import StorageError, load_model, resolve_in_workspace
from paper_review.study_guide import file_sha256
from paper_review.weekly_pipeline import analysis_artifacts_sha256
from paper_review.weeks import build_week_window, parse_iso_week
from paper_review.wiki_pipeline import commit_staged


class PublicationManifest(StrictModel):
    version: Literal[1] = 1
    files: dict[str, str]
    unavailable_documents: list[str]

    def require(self, name: Path) -> None:
        """Reject a build input absent from the verified archive."""
        if str(name) not in self.files:
            raise StorageError(f"보존 manifest에 입력 누락: {name}")

    def card_paths(self) -> list[Path]:
        """List verified paper cards in the same order as the legacy catalog."""
        return [
            Path("data") / name
            for name in sorted(self.files)
            if Path(name).full_match("papers/*/card.json")
        ]


def _path(root: Path, relative: Path) -> Path:
    if relative.is_absolute() or ".." in relative.parts:
        raise StorageError(f"상대 경로가 필요합니다: {relative}")
    path = resolve_in_workspace(root, relative)
    if path != root.resolve() / relative:
        raise StorageError(f"보존 경로에 심볼릭 링크가 있습니다: {relative}")
    return path


def verify_data(root: Path) -> PublicationManifest:
    """Check every archived byte against the last migration before rebuilding."""
    data = _path(root, Path("data"))
    manifest = load_model(_path(data, Path("manifest.json")), PublicationManifest)
    for name, digest in manifest.files.items():
        if str(Path(name)) != name:
            raise StorageError(f"보존 파일 경로 표기 불일치: {name}")
        if file_sha256(_path(data, Path(name))) != digest:
            raise StorageError(f"보존 파일 SHA-256 불일치: {name}")
    for name in ("concepts.json", "relations.json", "processed_items.json"):
        manifest.require(Path(name))
    if _path(data, Path("news.json")).exists():
        manifest.require(Path("news.json"))
    return manifest


def load_published_week(
    root: Path,
    settings: AppSettings,
    week: str,
    items: dict[str, ProcessedItem],
    *,
    artifact_hashes: dict[str, dict[str, str]] | None = None,
    weekly_hashes: dict[str, str] | None = None,
    publication_sha256: str | None = None,
) -> PublishedWeek:
    """Recover the original selection metadata from a publication, extraction, or legacy cover."""
    parse_iso_week(week)
    paths = settings.paths
    run = load_model(_path(root, paths.runs / f"{week}.json"), WeeklyPipelineRun)
    if run.reference_week != week or run.status != "succeeded":
        raise StorageError(f"완료된 주간 실행 기록이 필요합니다: {week}")
    if artifact_hashes is not None:
        digest = analysis_artifacts_sha256(
            {
                path: sha
                for identifier in run.selected_ids
                for path, sha in artifact_hashes.get(identifier, {}).items()
            }
        )
        if run.recorded_analysis_hashes() != {digest}:
            raise StorageError(f"주간 분석 파일 SHA-256 불일치: {week}")
    if weekly_hashes is not None:
        for stage_name, filename in (
            ("weekly_synthesis", "weekly-synthesis.json"),
            ("relation_artifact", "research-relations.json"),
        ):
            recorded = [stage.output_sha256 for stage in run.stages if stage.name == stage_name]
            if recorded != [weekly_hashes[filename]]:
                raise StorageError(f"주간 발행 파일 SHA-256 불일치: {week}/{filename}")
        if any(
            stage.input_sha256 != weekly_hashes["weekly-synthesis.json"]
            for stage in run.stages
            if stage.name == "rendering" and stage.input_sha256 is not None
        ):
            raise StorageError(f"주간 렌더링 입력 SHA-256 불일치: {week}/weekly-synthesis.json")
    saved = _path(root, paths.analysis_artifacts / "weeks" / week / "publication.json")
    extraction = _path(root, paths.runs / "extraction" / f"{week}.json")
    if saved.is_file() or extraction.is_file():
        if extraction.is_file():
            body = extraction.read_bytes()
            if hashlib.sha256(body).hexdigest() != run.extraction_sha256:
                raise StorageError(f"추출 기록 SHA-256 불일치: {extraction}")
            publication = PublishedWeek.from_extraction(
                ExtractionRunRecord.model_validate_json(body)
            )
            if saved.is_file() and load_model(saved, PublishedWeek) != publication:
                raise StorageError(f"추출 기록과 발행 입력 불일치: {saved}")
        else:
            publication = load_model(saved, PublishedWeek)
            body = (publication.model_dump_json(indent=2) + "\n").encode()
            if hashlib.sha256(body).hexdigest() != publication_sha256:
                raise StorageError(f"보존 발행 입력 SHA-256 불일치: {saved}")
        if publication.reference_week != week or [p.stable_id for p in publication.papers] != (
            run.selected_ids
        ):
            raise StorageError(f"주간 발행 기록의 논문 목록 불일치: {week}")
        return publication

    # Older checkouts retained assigned sources, document warnings and window only on the cover.
    directory = paths.reports / week
    soup = BeautifulSoup(_path(root, directory / "index.html").read_text("utf-8"), "html.parser")
    heading = soup.select_one(".weekly-hero .eyebrow")
    match = re.fullmatch(
        r"최근 (\d+)개 완료 ISO 주", heading.get_text(strip=True) if heading else ""
    )
    if not match:
        raise StorageError(f"발행된 수집 기간을 복원할 수 없습니다: {week}")
    window = build_week_window(week, int(match[1]))
    warnings = [node.get_text() for node in soup.select(".warning li")]
    papers = []
    for order, (identifier, row) in enumerate(
        zip(run.selected_ids, soup.select(".paper-list > li"), strict=True), 1
    ):
        filename = f"papers/{order:02d}-{stable_path_slug(identifier)}.html"
        link = row.select_one("a.button")
        meta = row.select_one(".paper-meta span:last-child")
        assignment = re.fullmatch(r"할당 (\w+) · 발견 (.*)", meta.get_text() if meta else "")
        item = items.get(str(directory / filename))
        if not item or not link or link.get("href") != filename or not assignment:
            raise StorageError(f"주간 상세 경로 또는 출처 불일치: {week} {identifier}")
        prefix = f"{identifier}: "
        papers.append(
            PublishedPaper(
                title=item.title,
                source_url=item.source_url,
                doi=item.doi,
                arxiv_id=item.arxiv_id,
                stable_id=identifier,
                source=PaperSource(assignment[1]),
                discovered_from=[PaperSource(s) for s in assignment[2].split(", ") if s],
                published_date=item.published_date,
                date_source=item.date_source,
                warnings=[s.removeprefix(prefix) for s in warnings if s.startswith(prefix)],
            )
        )
    return PublishedWeek(
        reference_week=week,
        window_start=window.start,
        window_end=window.end,
        window_weeks=list(window.weeks),
        papers=papers,
    )


def validate_publication_paths(
    reports: Path, week: str, publication: PublishedWeek, processed: ProcessedCatalog
) -> None:
    """Check the publication week and its numbered detail URLs against the processed catalog."""
    expected = [item.report_path for item in processed.items if item.processed_week == week]
    details = [
        str(reports / week / "papers" / f"{order:02d}-{stable_path_slug(paper.stable_id)}.html")
        for order, paper in enumerate(publication.papers, 1)
    ]
    if publication.reference_week != week or not expected or sorted(details) != sorted(expected):
        raise StorageError(f"처리 논문과 주간 상세 경로 불일치: {week}")


def migrate_data(root: Path, settings: AppSettings) -> PublicationManifest:
    """Stage published records, verify pinned inputs and commit only changed bytes."""
    paths = settings.paths
    data = _path(root, Path("data"))
    index = _path(data, Path("manifest.json"))
    old = verify_data(root) if index.exists() else None
    hashes = dict(old.files) if old else {}
    needed: set[str] = set()
    unavailable_documents = []
    processed = load_model(_path(root, paths.processed_items), ProcessedCatalog)
    items = {item.report_path: item for item in processed.items}
    if len(items) != len(processed.items):
        raise StorageError("처리 논문의 상세 경로가 중복됩니다")
    published = {item.processed_week for item in processed.items}
    existing_weeks = {
        path.parent.name for path in _path(root, paths.reports).glob("????-W??/index.html")
    }
    existing_weeks.update(
        Path(name).parent.name
        for name in hashes
        if Path(name).full_match("weeks/*/publication.json")
    )
    if missing := existing_weeks - published:
        raise StorageError(f"처리 카탈로그에 기존 발행 주차 누락: {', '.join(sorted(missing))}")

    with tempfile.TemporaryDirectory(dir=root, prefix=".data-stage-") as temp:
        stage = Path(temp)
        changed: list[Path] = []

        def save(name: Path, body: bytes, expected: str | None = None) -> None:
            digest = hashlib.sha256(body).hexdigest()
            if expected and digest != expected:
                raise StorageError(f"원본 SHA-256 불일치: {name}")
            target = _path(data, name)
            if target.exists() and file_sha256(target) == digest:
                hashes[str(name)] = digest
                return
            if target.exists() and str(name) not in hashes:
                raise StorageError(f"기존 파일과 이전 대상이 충돌합니다: {name}")
            staged = stage / "data" / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(body)
            changed.append(Path("data") / name)
            hashes[str(name)] = digest

        def copy(source: Path, name: Path, expected: str | None = None) -> None:
            save(name, _path(root, source).read_bytes(), expected)

        for source, name, catalog_model in (
            (paths.concepts, "concepts.json", ConceptsCatalog),
            (paths.relations, "relations.json", RelationsCatalog),
        ):
            body = _path(root, source).read_bytes()
            try:
                catalog_model.model_validate_json(body)
            except ValidationError as exc:
                raise StorageError(f"카탈로그가 유효하지 않습니다: {source}") from exc
            save(Path(name), body)
        copy(paths.processed_items, Path("processed_items.json"))
        news = paths.concepts.parent / "news.json"
        if _path(root, news).is_file():
            copy(news, Path("news.json"))

        artifact_hashes: dict[str, dict[str, str]] = {}
        for card_path in sorted(_path(root, paths.papers).glob("*.json")):
            card = load_model(_path(root, card_path.relative_to(root)), PaperCard)
            slug = stable_path_slug(card.stable_id)
            folder = Path("papers") / slug
            source = paths.analysis_artifacts / slug
            if card_path.stem != slug:
                raise StorageError(f"논문 카드의 ID와 경로 불일치: {card_path.name}")
            copy(card_path.relative_to(root), folder / "card.json")
            paper_hashes = artifact_hashes[card.stable_id] = {}
            for artifact, model in (
                ("paper-analysis.json", PaperAnalysisContent),
                ("section-analyses.json", SectionAnalysisCollection),
                ("concept-enrichment.json", ConceptEnrichmentArtifact),
                ("paper-card-input.json", PaperCardInput),
            ):
                body = _path(root, source / artifact).read_bytes()
                try:
                    model.model_validate_json(body)
                except ValidationError as exc:
                    raise StorageError(
                        f"분석 파일이 유효하지 않습니다: {source / artifact}"
                    ) from exc
                expected = card.source_analysis_sha256 if model is PaperAnalysisContent else None
                save(folder / artifact, body, expected)
                paper_hashes[str(source / artifact)] = hashes[str(folder / artifact)]
            guide_path = _path(root, source / "study-guide.json")
            guide = load_model(guide_path, StudyGuide) if guide_path.exists() else None
            if guide:
                if (
                    guide.stable_id != card.stable_id
                    or guide.analysis_sha256 != hashes[str(folder / "paper-analysis.json")]
                    or guide.paper_card_sha256 != hashes[str(folder / "card.json")]
                ):
                    raise StorageError(f"상세 가이드의 입력 불일치: {slug}")
                copy(source / "study-guide.json", folder / "study-guide.json")
                paper_hashes[str(source / "study-guide.json")] = hashes[
                    str(folder / "study-guide.json")
                ]
                if not re.fullmatch(r"[a-f0-9]{64}", guide.concept_catalog_sha256):
                    raise StorageError(f"개념 카탈로그 SHA-256 형식 오류: {slug}")
                needed.add(guide.concept_catalog_sha256)
            for extra in _path(root, source).glob("*.json"):
                relative = extra.relative_to(root)
                if str(relative) not in paper_hashes:
                    target = folder / "analysis" / extra.name
                    copy(relative, target)
                    paper_hashes[str(relative)] = hashes[str(target)]
            document = paths.document_cache / slug
            if _path(root, document).exists():
                manifest_body = _path(root, document / "manifest.json").read_bytes()
                document_body = _path(root, document / "document.json").read_bytes()
                try:
                    manifest = DocumentManifest.model_validate_json(manifest_body)
                    normalized = PaperDocument.model_validate_json(document_body)
                except ValidationError as exc:
                    raise StorageError(f"원문 메타데이터가 유효하지 않습니다: {slug}") from exc
                if (
                    normalized.stable_id != card.stable_id
                    or normalized.stable_id != manifest.stable_id
                    or normalized.source_sha256 != manifest.source_sha256
                    or normalized.source != manifest.source
                    or normalized.source_url != manifest.source_url
                    or normalized.parser_name != manifest.parser_name
                    or normalized.parser_version != manifest.parser_version
                ):
                    raise StorageError(f"정규화 문서와 원문 출처 불일치: {slug}")
                raw = DocumentStore.source_filename(manifest)
                raw_bytes = _path(root, document / raw).read_bytes()
                if len(raw_bytes) != manifest.source_bytes:
                    raise StorageError(f"원문 크기 불일치: {slug}")
                save(folder / "document" / raw, raw_bytes, manifest.source_sha256)
                save(folder / "document/manifest.json", manifest_body)
                save(
                    folder / "document/document.json",
                    document_body,
                    guide.document_sha256 if guide else None,
                )

            archived_document = hashes.get(str(folder / "document/document.json"))
            if archived_document is None:
                unavailable_documents.append(card.stable_id)
            elif guide and archived_document != guide.document_sha256:
                raise StorageError(f"보존 원문과 상세 가이드의 입력 불일치: {slug}")

        for digest in sorted(needed):
            snapshot_name = Path("snapshots") / f"{digest}.json"
            source = (
                paths.concepts
                if digest == hashes["concepts.json"]
                else paths.concepts.parent / snapshot_name
            )
            if _path(root, source).is_file():
                copy(source, snapshot_name, digest)
            elif hashes.get(str(snapshot_name)) != digest:
                raise StorageError(f"복구할 과거 개념 스냅샷: {digest}")

        source_weeks = paths.analysis_artifacts / "weeks"
        for week in sorted(published):
            parse_iso_week(week)
            folder = Path("weeks") / week
            weekly_hashes = {}
            for name in ("weekly-synthesis.json", "research-relations.json"):
                copy(source_weeks / week / name, folder / name)
                weekly_hashes[name] = hashes[str(folder / name)]
            publication = load_published_week(
                root,
                settings,
                week,
                items,
                artifact_hashes=artifact_hashes,
                weekly_hashes=weekly_hashes,
                publication_sha256=old.files.get(str(folder / "publication.json")) if old else None,
            )
            selected = {paper.stable_id for paper in publication.papers}
            synthesis = load_model(
                _path(root, source_weeks / week / "weekly-synthesis.json"), WeeklySynthesis
            )
            validate_publication_paths(paths.reports, week, publication, processed)
            if selected != {paper.stable_id for paper in synthesis.papers} or any(
                str(Path("papers") / stable_path_slug(key) / "study-guide.json") not in hashes
                for key in selected
            ):
                raise StorageError(f"주간 종합 또는 상세 가이드 누락: {week}")
            save(
                folder / "publication.json", (publication.model_dump_json(indent=2) + "\n").encode()
            )

        records = load_news(root, settings).records
        news_weeks = {record.week for record in records}
        news_runs = paths.runs / "news"
        news_weeks.update(p.stem for p in _path(root, news_runs).glob("????-W??.json"))
        news_weeks.update(p.stem for p in _path(root, paths.reports / "news").glob("????-W??.html"))
        snapshots = {
            (source.snapshot_path, source.sha256)
            for record in records
            for source in record.item.sources
        }
        for week in sorted(news_weeks):
            parse_iso_week(week)
            news_path = Path("weeks") / week / "news.json"
            weekly_news = load_model(
                _path(root, paths.analysis_artifacts / news_path), NewsArtifact
            )
            if weekly_news.reference_week != week:
                raise StorageError(f"뉴스 주차 불일치: {news_path}")
            run_path = _path(root, news_runs / f"{week}.json")
            if run_path.is_file() and load_model(run_path, NewsArtifact) != weekly_news:
                raise StorageError(f"뉴스 발행 기록과 작업 입력 불일치: {news_path}")
            items_by_event = {item.event_key: item for item in weekly_news.items}
            if any(
                items_by_event.get(record.item.event_key) != record.item
                for record in records
                if record.week == week
            ):
                raise StorageError(f"뉴스 카탈로그와 발행 입력 불일치: {news_path}")
            validate_news(root, settings, weekly_news)
            snapshots.update(
                (source.snapshot_path, source.sha256)
                for item in weekly_news.items
                for source in item.sources
            )
            previous_hash = (
                old.files.get(str(news_path)) if old and not run_path.is_file() else None
            )
            copy(paths.analysis_artifacts / news_path, news_path, previous_hash)
        sources = paths.analysis_artifacts / "news"
        for name, digest in sorted(snapshots):
            path = Path(name)
            copy(path, Path("news") / path.relative_to(sources), digest)
        cited = {Path(name) for name, _ in snapshots}
        for snapshot in sorted(_path(root, sources).rglob("*")):
            if snapshot.suffix in {".txt", ".json"} and snapshot.relative_to(root) not in cited:
                copy(
                    snapshot.relative_to(root), Path("news") / snapshot.relative_to(root / sources)
                )

        result = PublicationManifest(
            files=dict(sorted(hashes.items())),
            unavailable_documents=sorted(unavailable_documents),
        )
        if old != result:
            relative = Path("data/manifest.json")
            (stage / relative).parent.mkdir(parents=True, exist_ok=True)
            (stage / relative).write_text(result.model_dump_json(indent=2) + "\n", "utf-8")
            changed.append(relative)
        commit_staged(stage, root, changed)
        return result
