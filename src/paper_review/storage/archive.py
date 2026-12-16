"""Integrity index shared by publication transactions and offline readers."""

from pathlib import Path
from typing import Literal

from paper_review.config import PathSettings
from paper_review.models import PaperCard, ProcessedCatalog, PublishedWeek, StrictModel, StudyGuide
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import (
    StorageError,
    atomic_write_model,
    load_model,
    resolve_in_workspace,
)
from paper_review.study_guide import file_sha256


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
    for name in ("news.json", "topics.json"):
        if _path(data, Path(name)).exists():
            manifest.require(Path(name))
    return manifest


def published_cards(root: Path, paths: PathSettings) -> list[Path]:
    """List indexed cards, or the seed catalog before the first publication."""
    if paths.papers == Path("data/papers") and _path(root, Path("data/manifest.json")).is_file():
        return verify_data(root).card_paths()
    directory = _path(root, paths.papers)
    return sorted(path.relative_to(root) for path in directory.glob(paths.card_pattern()))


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


def stage_manifest(root: Path, stage: Path) -> None:
    """Verify the previous revision and index only inputs in this publication transaction."""
    data = _path(root, Path("data"))
    if _path(data, Path("manifest.json")).exists():
        previous = verify_data(root)
        hashes = previous.files.copy()
        unavailable = set(previous.unavailable_documents)
    else:
        if any(_path(data, Path("weeks")).glob("*/publication.json")):
            raise StorageError("기존 발행 자료의 data/manifest.json이 없습니다")
        hashes = {}
        unavailable = set()
        initial = [
            _path(data, Path(name))
            for name in ("concepts.json", "relations.json", "processed_items.json")
        ]
        initial.extend(data.glob("papers/*/card.json"))
        initial.extend(data.glob("snapshots/*.json"))
        for file in initial:
            relative = file.relative_to(data)
            source = _path(data, relative)
            if source.is_file():
                digest = file_sha256(source)
                if relative.parent == Path("snapshots") and relative.stem != digest:
                    raise StorageError(f"개념 스냅샷 SHA-256 불일치: {relative}")
                hashes[str(relative)] = digest
                if relative.full_match("papers/*/card.json"):
                    unavailable.add(load_model(source, PaperCard).stable_id)
    staged_data = stage / "data"
    for source in sorted(staged_data.rglob("*")):
        if not source.is_file():
            continue
        relative = source.relative_to(staged_data)
        name = str(relative)
        digest = file_sha256(source)
        if relative.full_match("papers/*/*.json"):
            guide_path = relative.with_name("study-guide.json")
            if relative == guide_path:
                document_path = relative.parent / "document/document.json"
                archived_document = hashes.get(str(document_path))
                if archived_document is not None:
                    guide = load_model(source, StudyGuide)
                    if guide.document_sha256 != archived_document:
                        raise StorageError(
                            f"공개 원문과 상세 가이드의 입력 SHA-256 불일치: {document_path}"
                        )
            elif (
                str(guide_path) in hashes
                and name in hashes
                and hashes[name] != digest
                and not (staged_data / guide_path).is_file()
            ):
                # A standalone wiki update cannot replace inputs of a published week.
                raise StorageError(f"주간 발행 근거를 단독으로 갱신할 수 없습니다: {relative}")
        hashes[name] = digest
        if relative.full_match("papers/*/card.json"):
            card = load_model(source, PaperCard)
            if str(relative.parent / "document/document.json") not in hashes:
                unavailable.add(card.stable_id)
    atomic_write_model(
        stage / "data/manifest.json",
        PublicationManifest(
            files=dict(sorted(hashes.items())), unavailable_documents=sorted(unavailable)
        ),
    )
