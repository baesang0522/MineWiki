"""Back up legacy data in the private workspace and verify a clean recovery."""

import argparse
import os
import posixpath
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from pydantic import ValidationError

from paper_review.models import ConceptsCatalog, DocumentManifest, PaperCard, StrictModel
from paper_review.news_models import NewsCatalog
from paper_review.preservation import FileRecord, Inventory, scan
from paper_review.storage.document_store import DocumentStore, stable_path_slug
from paper_review.storage.json_store import StorageError, load_model
from paper_review.storage.legacy import LegacyPaths
from paper_review.storage.publication import PublicationManifest, verify_data
from paper_review.study_guide import file_sha256

LEGACY = ("analysis", "catalog", "cache", "knowledge", "reports", "runs")
HTTP_CACHE = Path("cache/http")
DOCUMENTS = Path("cache/documents")
SOURCES = Path(".local/sources")
JOBS = Path(".local/jobs/legacy")
INDEX = Path(".local/jobs/legacy-preservation.json")
RECOVERY = Path(".local/recovery")


class BackupFile(FileRecord):
    target: str
    disposition: Literal["retain", "remove_candidate"]
    reason: str


class BackupPlan(StrictModel):
    version: Literal[2] = 2
    publication_manifest_sha256: str
    files: dict[str, BackupFile]
    manual_retention: dict[str, str]
    identifiers: dict[str, list[str]]
    references: dict[str, list[str]]
    unpublished_documents: list[str]
    unavailable_documents: list[str]
    issues: list[str]


def _path(root: Path, relative: Path) -> Path:
    if relative.is_absolute() or ".." in relative.parts:
        raise StorageError(f"workspace 상대 경로가 필요합니다: {relative}")
    current = root
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise StorageError(f"보존 경로에 심볼릭 링크가 있습니다: {relative}")
    return current


def _private_target(legacy: Path) -> Path:
    if legacy.is_relative_to(DOCUMENTS):
        return SOURCES / legacy.relative_to(DOCUMENTS)
    return JOBS / legacy


def _matches(path: Path, record: FileRecord) -> bool:
    return (
        path.is_file()
        and path.stat().st_size == record.bytes
        and file_sha256(path) == record.sha256
    )


def _materialize(root: Path, stage: Path, legacy: str, source: Path, record: FileRecord) -> None:
    source = _path(root, source)
    if not source.is_file() or source.stat().st_size != record.bytes:
        raise StorageError(f"보존 파일 누락 또는 크기 불일치: {source.relative_to(root)}")
    target = stage / legacy
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as data, target.open("xb") as copy:
        shutil.copyfileobj(data, copy)
    if not _matches(target, record):
        raise StorageError(f"보존 파일 SHA-256 불일치: {source.relative_to(root)}")


def _document_files(root: Path, manifest_path: Path) -> tuple[str, ...]:
    manifest = load_model(_path(root, manifest_path), DocumentManifest)
    return ("manifest.json", "document.json", DocumentStore.source_filename(manifest))


def _retain_dependencies(
    stage: Path, files: dict[str, BackupFile], pending_analysis_inputs: Sequence[str]
) -> None:
    for name in pending_analysis_inputs:
        if entry := files.get(name):
            entry.disposition = "retain"
            entry.reason = "미완료 작업 재개에 필요한 자료"
    candidates = {name for name, entry in files.items() if entry.disposition == "remove_candidate"}
    for name in sorted(files):
        if not candidates:
            break
        page = Path(name)
        if page.parts[0] not in {"reports", "knowledge"} or page.suffix.lower() not in {
            ".htm",
            ".html",
        }:
            continue
        soup = BeautifulSoup(
            (stage / page).read_text(encoding="utf-8", errors="replace"), "html.parser"
        )
        base = "/" + quote(name)
        if base_tag := soup.find("base", href=True):
            with suppress(ValueError):
                base = urljoin(base, str(base_tag["href"]))
        for node in soup.select("[href], [src]"):
            for attribute in ("href", "src"):
                if node.name == "base" or not (link := node.get(attribute)):
                    continue
                try:
                    url = urlsplit(urljoin(base, str(link)))
                except ValueError:
                    continue
                if url.scheme or url.netloc:
                    continue
                target = posixpath.normpath(unquote(url.path)).lstrip("/")
                if target in candidates and target != name:
                    files[target].disposition = "retain"
                    files[target].reason = f"HTML에서 참조: {name}"
                    candidates.remove(target)


def _inspect(
    root: Path, stage: Path, archive: PublicationManifest, publication_sha: str
) -> BackupPlan:
    inventory = Inventory(root, LEGACY, excluded=str(HTTP_CACHE))
    files = inventory.files
    by_digest: dict[str, Path] = {}
    for name, digest in sorted(archive.files.items()):
        by_digest.setdefault(digest, Path("data") / name)

    targets: dict[str, tuple[FileRecord, Path]] = {}
    for name, record in sorted(files.items()):
        legacy = Path(name)
        if legacy.is_relative_to(DOCUMENTS):
            folder = legacy.relative_to(DOCUMENTS)
            candidate = Path("papers") / folder.parent / "document" / folder.name
            public = (
                Path("data") / candidate
                if archive.files.get(str(candidate)) == record.sha256
                else None
            )
        else:
            public = by_digest.get(record.sha256)
        target = public or _private_target(legacy)
        targets[name] = (record, target)

    cards: dict[str, str] = {}
    for card_path in archive.card_paths():
        card = load_model(_path(root, card_path), PaperCard)
        slug = stable_path_slug(card.stable_id)
        if card_path.parent.name != slug or card.stable_id in cards:
            inventory.issues.append(f"공개 논문 카드 경로 또는 ID 중복 오류: {card_path}")
        cards[card.stable_id] = slug
    inventory.issues.extend(
        f"공개 원문 미포함 목록에 알 수 없는 논문: {stable_id}"
        for stable_id in set(archive.unavailable_documents) - cards.keys()
    )

    for stable_id, slug in sorted(cards.items()):
        public_dir = Path("papers") / slug / "document"
        if str(public_dir / "manifest.json") not in archive.files:
            if stable_id not in archive.unavailable_documents:
                inventory.issues.append(f"공개 manifest의 원문 상태 불일치: {stable_id}")
            continue
        public_manifest = Path("data") / public_dir / "manifest.json"
        legacy_dir = DOCUMENTS / slug
        if stable_id in archive.unavailable_documents:
            inventory.issues.append(f"공개 manifest의 원문 상태 불일치: {stable_id}")
        for filename in _document_files(root, public_manifest):
            name = str(legacy_dir / filename)
            public_digest = archive.files.get(str(public_dir / filename))
            public_path = Path("data") / public_dir / filename
            if public_digest is None:
                inventory.issues.append(f"공개 manifest에 원문 파일 누락: {public_path}")
            elif legacy_record := files.get(name):
                if legacy_record.sha256 != public_digest:
                    inventory.issues.append(f"공개 원문과 로컬 원문 충돌: {name}")
            else:
                targets[name] = (
                    FileRecord(
                        sha256=public_digest,
                        bytes=_path(root, public_path).stat().st_size,
                        git_tracked=None,
                    ),
                    public_path,
                )

    for name, (entry, target) in sorted(targets.items()):
        _materialize(root, stage, name, Path(name) if name in files else target, entry)
        destination = _path(root, target)
        if destination.exists() and not _matches(destination, entry):
            inventory.issues.append(f"보존 대상 충돌: {target}")

    snapshot = scan(stage)
    expected = {
        "paper": set(cards),
        "concept": {
            concept.slug
            for concept in load_model(
                _path(root, Path("data/concepts.json")), ConceptsCatalog
            ).concepts
        },
        "week": {
            Path(name).parent.name
            for name in archive.files
            if Path(name).full_match("weeks/*/publication.json")
        },
    }
    if "news.json" in archive.files:
        news = load_model(_path(root, Path("data/news.json")), NewsCatalog)
        expected["news"] = {item.id for item in news.records}
    for kind, ids in expected.items():
        inventory.issues.extend(
            f"공개 식별자가 레거시 자료에 누락: {kind}:{key}"
            for key in ids - set(snapshot.identifiers[kind])
        )

    unavailable = []
    for stable_id in sorted(set(cards) | set(snapshot.identifiers["paper"])):
        directory = DOCUMENTS / stable_path_slug(stable_id)
        manifest = stage / directory / "manifest.json"
        try:
            filenames = _document_files(stage, manifest.relative_to(stage))
        except StorageError:
            unavailable.append(stable_id)
            continue
        if any(str(directory / name) not in targets for name in filenames):
            unavailable.append(stable_id)

    issues = sorted(set(inventory.issues + snapshot.issues))
    referenced = {target for links in snapshot.references.values() for target in links}
    pending = {
        target
        for owner, links in snapshot.references.items()
        if Path(owner).full_match("runs/pending/*.json")
        for target in [owner, *links]
    }
    pending.update(
        target for name in tuple(pending) for target in snapshot.references.get(name, [])
    )
    operational = {
        *LegacyPaths().model_dump().values(),
        Path("catalog/news.json"),
        Path("knowledge/assets"),
        Path("knowledge/index.html"),
        Path("knowledge/research-map.html"),
    }
    plan_files: dict[str, BackupFile] = {}
    for name, (record, target) in sorted(targets.items()):
        disposition: Literal["retain", "remove_candidate"] = "retain"
        if name in pending or Path(name).is_relative_to("runs/pending"):
            reason = "미완료 작업 재개에 필요한 자료"
        elif name not in files:
            reason = "로컬 사본이 없어 검증된 공개본에서 복구"
        elif name in referenced or any(Path(name).is_relative_to(path) for path in operational):
            reason = "현재 운영 경로 또는 기존 자료에서 참조"
        elif not target.is_relative_to("data"):
            reason = "고유 자료로 비공개 백업 및 복구 확인 필요"
        elif issues or unavailable:
            reason = "보존 목록의 무결성 확인 대기"
        else:
            disposition = "remove_candidate"
            reason = "동일한 공개 사본이 있고 기본 운영 경로와 자료에서 참조하지 않음"
        plan_files[name] = BackupFile(
            **record.model_dump(), target=str(target), disposition=disposition, reason=reason
        )
    _retain_dependencies(stage, plan_files, snapshot.pending_analysis_inputs)
    return BackupPlan(
        publication_manifest_sha256=publication_sha,
        files=plan_files,
        manual_retention=(
            {str(HTTP_CACHE): "원래 경로에 유지하고 별도 백업 및 복구를 수동 확인"}
            if inventory.excluded_present
            else {}
        ),
        identifiers=snapshot.identifiers,
        references=snapshot.references,
        unpublished_documents=sorted(archive.unavailable_documents),
        unavailable_documents=unavailable,
        issues=issues,
    )


def _save(source: Path, destination: Path, record: FileRecord) -> None:
    """Install one verified file without replacing a concurrent or existing destination."""
    if destination.exists():
        if _matches(destination, record):
            return
        raise StorageError(f"보존 대상 충돌: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent) as temporary:
        with source.open("rb") as data:
            shutil.copyfileobj(data, temporary)
        temporary.flush()
        os.fsync(temporary.fileno())
        if not _matches(Path(temporary.name), record):
            raise StorageError(f"보존 파일 SHA-256 불일치: {source}")
        try:
            os.link(temporary.name, destination, follow_symlinks=False)
        except FileExistsError:
            if destination.is_symlink() or not _matches(destination, record):
                raise StorageError(f"보존 대상 충돌: {destination}") from None


def _verify(
    root: Path, stage: Path, archive: PublicationManifest, plan: BackupPlan, publication_sha: str
) -> None:
    if plan.issues or plan.unavailable_documents:
        raise StorageError("완료되지 않은 보존 목록입니다")
    if plan.publication_manifest_sha256 != publication_sha:
        raise StorageError("백업 시점과 공개 manifest SHA-256이 다릅니다: data/manifest.json")
    for name, record in plan.files.items():
        legacy, target = Path(name), Path(record.target)
        if (
            len(legacy.parts) < 2
            or legacy.parts[0] not in LEGACY
            or legacy.is_relative_to(HTTP_CACHE)
            or name != str(legacy)
            or record.target != str(target)
        ):
            raise StorageError(f"허용되지 않은 복구 경로: {name}")
        _path(stage, legacy)
        if target.is_relative_to("data"):
            if archive.files.get(str(target.relative_to("data"))) != record.sha256:
                raise StorageError(f"공개 보존 목록과 복구 SHA-256 불일치: {target}")
        elif target != _private_target(legacy):
            raise StorageError(f"허용되지 않은 보존 경로: {target}")
        _materialize(root, stage, name, target, record)
    snapshot = scan(stage)
    if (
        snapshot.issues
        or snapshot.identifiers != plan.identifiers
        or snapshot.references != plan.references
    ):
        raise StorageError(
            "복구본의 식별자 또는 참조 관계가 다릅니다: " + ", ".join(snapshot.issues)
        )
    if file_sha256(_path(root, Path("data/manifest.json"))) != publication_sha:
        raise StorageError("검증 중 공개 manifest가 변경됐습니다: data/manifest.json")
    _retain_dependencies(stage, plan.files, snapshot.pending_analysis_inputs)


def _check_recovery(root: Path, files: dict[str, BackupFile], *, allow_missing: bool) -> None:
    recovery = _path(root, RECOVERY)
    directories = {parent for name in files for parent in Path(name).parents}
    remaining = set(files)

    def walk_error(exc: OSError) -> None:
        raise exc

    if recovery.exists():
        if not recovery.is_dir():
            raise StorageError(f"복구 경로 충돌: {RECOVERY}")
        for folder, dirs, names in recovery.walk(on_error=walk_error):
            for child in sorted(dirs + names):
                relative = (folder / child).relative_to(recovery)
                path = _path(root, RECOVERY / relative)
                if child in dirs and relative in directories:
                    continue
                name = str(relative)
                if name not in files or not _matches(path, files[name]):
                    raise StorageError(f"복구 경로 충돌: {RECOVERY / relative}")
                remaining.remove(name)
    if remaining and not allow_missing:
        raise StorageError(f"실제 복구 파일 누락: {RECOVERY / min(remaining)}")


def run(root: Path, mode: str) -> BackupPlan:
    """Inspect or preserve legacy data, or verify and restore it using only the archive."""
    root = root.resolve()
    manifest_path = _path(root, Path("data/manifest.json"))
    publication_sha = file_sha256(manifest_path)
    archive = verify_data(root)
    if file_sha256(manifest_path) != publication_sha:
        raise StorageError("검증 중 공개 manifest가 변경됐습니다: data/manifest.json")
    index = _path(root, INDEX)
    with tempfile.TemporaryDirectory(dir=root, prefix=".preservation-") as temp:
        stage = Path(temp)
        if mode in {"verify", "restore"}:
            plan = load_model(index, BackupPlan)
            _verify(root, stage, archive, plan, publication_sha)
            if mode == "restore":
                _check_recovery(root, plan.files, allow_missing=True)
                for name, entry in plan.files.items():
                    _save(stage / name, _path(root, RECOVERY / name), entry)
                _check_recovery(root, plan.files, allow_missing=False)
            return plan

        plan = _inspect(root, stage, archive, publication_sha)
        if mode == "audit" or plan.issues or plan.unavailable_documents:
            return plan
        if index.exists() and (previous := load_model(index, BackupPlan)) != plan:
            # Older indexes can differ only in their assessment of which files must be retained.
            with tempfile.TemporaryDirectory(dir=stage) as recovery:
                _verify(root, Path(recovery), archive, previous, publication_sha)
            if previous != plan:
                raise StorageError(f"기존 보존 목록과 현재 입력이 다릅니다: {INDEX}")
            return plan
        for name, entry in plan.files.items():
            if not Path(entry.target).is_relative_to("data"):
                _save(stage / name, _path(root, Path(entry.target)), entry)
        with tempfile.TemporaryDirectory(dir=stage) as recovery:
            _verify(root, Path(recovery), archive, plan, publication_sha)
        entry_path = stage / "backup-plan.json"
        entry_path.write_text(plan.model_dump_json(indent=2) + "\n", encoding="utf-8")
        record = FileRecord(
            bytes=entry_path.stat().st_size, sha256=file_sha256(entry_path), git_tracked=None
        )
        _save(entry_path, index, record)
        return plan


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("audit", "migrate", "verify", "restore"))
    args = parser.parse_args(argv)
    try:
        plan = run(Path.cwd(), args.mode)
    except (OSError, StorageError, subprocess.SubprocessError, ValidationError) as exc:
        print(f"보존 마이그레이션 오류: {exc}", file=sys.stderr)
        return 2
    print(plan.model_dump_json(indent=2))
    return int(bool(plan.issues or plan.unavailable_documents))


if __name__ == "__main__":
    sys.exit(main())
