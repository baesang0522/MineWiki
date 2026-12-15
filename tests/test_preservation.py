"""Exercise the preservation command against an isolated public paper fixture."""

import io
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from paper_review import preservation_migration
from paper_review.config import AppSettings
from paper_review.models import PaperCard, StudyGuide
from paper_review.preservation import main
from paper_review.preservation_migration import main as migrate
from paper_review.storage.json_store import load_model
from paper_review.storage.legacy import LegacyPaths
from paper_review.study_guide import file_sha256
from paper_review.weekly_pipeline import ActionRequiredError, run_weekly
from paper_review.wiki_pipeline import WikiPipelineError

PAPER = "arxiv-2608.09888-f0c77a8a0f"
FIXTURE = Path(__file__).parent / "fixtures/w35"


def _write(root: Path, path: str, content: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _workspace(root: Path) -> tuple[str, str]:
    source = Path.cwd()
    directory = f"cache/documents/{PAPER}"
    shutil.copytree(FIXTURE / directory, root / directory)
    shutil.copytree(
        source / f"data/papers/{PAPER}",
        root / f"analysis/{PAPER}",
        ignore=shutil.ignore_patterns("card.json", "document"),
    )
    card_path = f"catalog/papers/{PAPER}.json"
    card = load_model(source / f"data/papers/{PAPER}/card.json", PaperCard)
    guide = load_model(root / f"analysis/{PAPER}/study-guide.json", StudyGuide)
    snapshot = f"catalog/snapshots/{guide.concept_catalog_sha256}.json"
    _write(root, card_path, (source / f"data/papers/{PAPER}/card.json").read_text())
    _write(root, snapshot, (source / "data/snapshots" / Path(snapshot).name).read_text())
    _write(root, "catalog/processed_items.json", '{"items":[]}')
    _write(root, "catalog/relations.json", '{"relations":[]}')
    concepts = []
    for slug in sorted(
        set(card.concept_ids) | {link.slug for link in guide.further_reading_concepts}
    ):
        html = f"knowledge/concepts/{slug}.html"
        _write(root, html, f"<h1>{slug}</h1>")
        concepts.append({"slug": slug, "name": slug, "html_path": html})
    _write(root, "catalog/concepts.json", json.dumps({"concepts": concepts}))
    assert card.html_path
    _write(root, card.html_path, "<h1>Paper</h1>")
    return snapshot, card_path


def test_detects_loss_corruption_and_reference_errors_then_verifies_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    backup = tmp_path / "backup"
    snapshot, card_path = _workspace(backup)
    root = tmp_path / "recovery"
    shutil.copytree(backup, root)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, timeout=30)
    subprocess.run(["git", "add", "--", "catalog"], cwd=root, check=True, timeout=30)
    monkeypatch.chdir(root)

    assert main(["scan"]) == 0
    baseline = capsys.readouterr().out
    data = json.loads(baseline)
    raw = f"cache/documents/{PAPER}/source.md"
    assert data["files"][snapshot]["git_tracked"] is True
    assert data["files"][raw]["git_tracked"] is False
    assert snapshot in data["references"][f"analysis/{PAPER}/study-guide.json"]

    (root / snapshot).unlink()
    _write(root, raw, "손상된 원문")
    card = json.loads((root / card_path).read_text())
    card["concept_ids"].append("missing-concept")
    _write(root, card_path, json.dumps(card))
    _write(root, "reports/new.html", "<h1>New</h1>")

    monkeypatch.setattr("sys.stdin", io.StringIO(baseline))
    assert main(["compare"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["missing"] == [snapshot]
    assert result["changed"] == sorted([raw, card_path])
    assert result["added"] == ["reports/new.html"]
    assert any("SHA-256" in issue and raw in issue for issue in result["issues"])
    assert any("concept:missing-concept" in issue for issue in result["issues"])
    assert any("파일 참조 누락" in issue and snapshot in issue for issue in result["issues"])

    for path in (snapshot, raw, card_path):
        shutil.copyfile(backup / path, root / path)
    monkeypatch.setattr("sys.stdin", io.StringIO(baseline))
    assert main(["compare"]) == 0
    restored = json.loads(capsys.readouterr().out)
    assert not restored["missing"] and not restored["changed"] and not restored["issues"]


def test_rejects_external_symlink_and_keeps_existing_issues_visible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "workspace"
    _workspace(root)
    outside = tmp_path / "outside"
    outside.write_text("outside")
    link = root / "catalog/extra.json"
    link.symlink_to(outside)
    monkeypatch.chdir(root)
    assert main(["scan"]) == 1
    baseline = capsys.readouterr().out
    decoded = json.loads(baseline)
    assert "catalog/extra.json" not in decoded["files"]
    assert decoded["issues"] == ["symlink: catalog/extra.json"]

    monkeypatch.setattr("sys.stdin", io.StringIO(baseline))
    assert main(["compare"]) == 0
    assert json.loads(capsys.readouterr().out)["known_issues"] == decoded["issues"]


@pytest.mark.parametrize("remaining_indices", [[], [1], [0, 2]])
def test_scan_rejects_missing_section_batches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    remaining_indices: list[int],
) -> None:
    _workspace(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert main(["scan"]) == 0
    capsys.readouterr()

    path = f"analysis/{PAPER}/section-analyses.json"
    original = json.loads((tmp_path / path).read_text())["items"][0]
    _write(
        tmp_path,
        path,
        json.dumps({"items": [dict(original, batch_index=index) for index in remaining_indices]}),
    )

    assert main(["scan"]) == 1
    assert json.loads(capsys.readouterr().out)["issues"] == [f"분석 배치 인덱스 오류: {path}"]


def test_compare_detects_missing_preserved_analysis_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path)
    path = f"cache/analysis/{PAPER}/manifest.json"
    _write(tmp_path, path, '{"fixture": true}')
    monkeypatch.chdir(tmp_path)
    assert main(["scan"]) == 0
    baseline = capsys.readouterr().out
    data = json.loads(baseline)
    assert path in data["files"]
    assert data["bytes_by_directory"]["cache/analysis"] == (tmp_path / path).stat().st_size
    (tmp_path / path).unlink()
    monkeypatch.setattr("sys.stdin", io.StringIO(baseline))
    assert main(["compare"]) == 1
    assert json.loads(capsys.readouterr().out)["missing"] == [path]


@pytest.mark.parametrize("tracking", ["lost", "unknown", "added"])
def test_compare_preserves_known_git_tracking(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tracking: str,
) -> None:
    _workspace(tmp_path)
    path = "catalog/concepts.json"
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, timeout=30)
    if tracking != "added":
        subprocess.run(["git", "add", "--", path], cwd=tmp_path, check=True, timeout=30)
    monkeypatch.chdir(tmp_path)
    assert main(["scan"]) == 0
    baseline = capsys.readouterr().out
    if tracking == "lost":
        subprocess.run(["git", "rm", "--cached", "--", path], cwd=tmp_path, check=True, timeout=30)
    elif tracking == "unknown":
        (tmp_path / ".git").rename(tmp_path / "backup-git")
    else:
        subprocess.run(["git", "add", "--", path], cwd=tmp_path, check=True, timeout=30)
    monkeypatch.setattr("sys.stdin", io.StringIO(baseline))
    assert main(["compare"]) == (1 if tracking == "lost" else 0)
    result = json.loads(capsys.readouterr().out)
    assert result["changed"] == ([path] if tracking == "lost" else [])


def _publication(root: Path, *, publish_documents: bool = False) -> None:
    files = {
        "concepts.json": root / "catalog/concepts.json",
        "relations.json": root / "catalog/relations.json",
        "processed_items.json": root / "catalog/processed_items.json",
        f"papers/{PAPER}/card.json": root / f"catalog/papers/{PAPER}.json",
    }
    if publish_documents:
        files.update(
            {
                f"papers/{PAPER}/document/{path.name}": path
                for path in (root / f"cache/documents/{PAPER}").iterdir()
            }
        )
    for name, source in files.items():
        target = root / "data" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    _write(
        root,
        "data/manifest.json",
        json.dumps(
            {
                "files": {name: file_sha256(path) for name, path in files.items()},
                "unavailable_documents": [] if publish_documents else ["arxiv:2608.09888"],
            }
        ),
    )


WEEK = "2026-W35"
PENDING = f"runs/pending/{WEEK}.json"
EXTRACTION = f"runs/extraction/{WEEK}.json"
CHECKPOINT = ".local/jobs/legacy-preservation.json"


def _issue_pending(root: Path, indices: tuple[int, ...] = (1,)) -> str:
    extraction = json.loads((FIXTURE / EXTRACTION).read_bytes())
    selected = [extraction["successful"][index] for index in indices]
    extraction.update(requested_count=len(selected), successful=selected)
    _write(root, EXTRACTION, json.dumps(extraction))
    for item in selected:
        document = item["document_path"]
        shutil.copytree((FIXTURE / document).parent, (root / document).parent)
    _resume_pending(root, limit=len(selected))
    return str(selected[0]["document_path"])


def _resume_pending(root: Path, *, limit: int = 1, with_news: bool = False) -> None:
    with pytest.raises(ActionRequiredError):
        run_weekly(
            root,
            AppSettings(paths=LegacyPaths()),
            WEEK,
            limit,
            4,
            resume=True,
            no_open=True,
            require_news=with_news,
        )
    # The historical scanner expects the run log alongside the pending inputs.
    log = root / ".local/logs" / f"{WEEK}.json"
    if log.exists():
        shutil.copyfile(log, root / "runs" / log.name)


def test_private_migration_is_idempotent_and_restores_without_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, card = _workspace(tmp_path)
    _publication(tmp_path)
    edits = "knowledge/user-edited.html"
    raw = f"cache/documents/{PAPER}/source.md"
    _write(tmp_path, edits, "사용자 편집")
    pending_document = _issue_pending(tmp_path)
    (tmp_path / "cache/http").symlink_to(tmp_path.parent, target_is_directory=True)
    destination = tmp_path / f".local/sources/{PAPER}/source.md"
    destination.parent.mkdir(parents=True)
    shutil.copyfile(tmp_path / raw, destination)
    mtime = destination.stat().st_mtime_ns
    monkeypatch.chdir(tmp_path)

    assert migrate(["migrate"]) == 0
    first = capsys.readouterr().out
    plan = json.loads(first)
    assert plan["unavailable_documents"] == [] and plan["issues"] == []
    assert plan["unpublished_documents"] == ["arxiv:2608.09888"]
    assert plan["identifiers"]["paper"] == ["arxiv:2608.09888"]
    assert plan["files"][card]["target"] == f"data/papers/{PAPER}/card.json"
    assert plan["files"][raw]["target"] == f".local/sources/{PAPER}/source.md"
    assert plan["files"][edits]["target"] == f".local/jobs/legacy/{edits}"
    assert plan["files"][PENDING]["target"] == f".local/jobs/legacy/{PENDING}"
    assert "cache/http" in plan["manual_retention"]

    assert destination.stat().st_mtime_ns == mtime
    assert migrate(["migrate"]) == 0
    assert capsys.readouterr().out == first
    assert destination.stat().st_mtime_ns == mtime
    assert not (tmp_path / f"data/papers/{PAPER}/document").exists()

    # A separate workspace receives only the public and private backup.
    recovery = tmp_path / "backup-only"
    recovery.mkdir()
    for folder in ("data", ".local"):
        shutil.copytree(tmp_path / folder, recovery / folder)
    monkeypatch.chdir(recovery)
    assert migrate(["verify"]) == 0
    assert capsys.readouterr().out == first
    assert migrate(["restore"]) == 0
    assert capsys.readouterr().out == first
    for name, entry in plan["files"].items():
        restored = recovery / ".local/recovery" / name
        assert file_sha256(restored) == entry["sha256"]
        assert restored.read_bytes() == (tmp_path / name).read_bytes()
    assert migrate(["restore"]) == 0
    assert capsys.readouterr().out == first
    restored_root = recovery / ".local/recovery"
    pending = json.loads((restored_root / PENDING).read_bytes())
    assert pending["artifacts"][0]["document_path"] == pending_document
    assert not (restored_root / pending["artifacts"][0]["artifact_path"]).exists()
    _resume_pending(restored_root)

    damaged = recovery / plan["files"][raw]["target"]
    damaged.write_bytes(b"!" * damaged.stat().st_size)
    assert migrate(["verify"]) == 2
    assert f"SHA-256 불일치: {plan['files'][raw]['target']}" in capsys.readouterr().err


@pytest.mark.parametrize("damage", ["missing", "hash", "document", "collision", "symlink"])
def test_migration_reports_failures_without_publishing_a_checkpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    damage: str,
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    raw = f"cache/documents/{PAPER}/source.md"
    destination = f".local/sources/{PAPER}/source.md"
    expected = {
        "missing": "파일 참조 누락",
        "hash": "SHA-256 불일치",
        "document": "SHA-256 불일치",
        "collision": "보존 대상 충돌",
        "symlink": "symlink",
    }
    if damage == "missing":
        (tmp_path / raw).unlink()
    elif damage == "hash":
        _write(tmp_path, raw, "손상된 원문")
    elif damage == "document":
        path = tmp_path / f"cache/documents/{PAPER}/document.json"
        path.write_bytes(path.read_bytes() + b"\n")
    elif damage == "collision":
        _write(tmp_path, destination, "기존 백업")
    else:
        (tmp_path / "reports/outside").symlink_to(tmp_path.parent, target_is_directory=True)
    monkeypatch.chdir(tmp_path)

    assert migrate(["migrate"]) == 1
    plan = json.loads(capsys.readouterr().out)
    assert any(expected[damage] in issue for issue in plan["issues"])
    assert bool(plan["unavailable_documents"]) == (damage == "missing")
    assert not (tmp_path / ".local/jobs/legacy-preservation.json").exists()
    if damage == "collision":
        assert (tmp_path / destination).read_text() == "기존 백업"
    else:
        assert not (tmp_path / destination).exists()


def test_audit_uses_verified_public_documents_and_rejects_conflicting_legacy_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path, publish_documents=True)
    legacy = tmp_path / f"cache/documents/{PAPER}"
    raw = legacy / "source.md"
    raw.write_bytes(raw.read_bytes() + b"\n")
    monkeypatch.chdir(tmp_path)
    assert migrate(["audit"]) == 1
    plan = json.loads(capsys.readouterr().out)
    assert any("공개 원문과 로컬 원문 충돌" in issue for issue in plan["issues"])

    legacy.rename(tmp_path / "original-documents")
    assert migrate(["audit"]) == 0
    plan = json.loads(capsys.readouterr().out)
    entry = plan["files"][f"cache/documents/{PAPER}/source.md"]
    assert entry["target"] == f"data/papers/{PAPER}/document/source.md"
    assert entry["git_tracked"] is None
    assert not (tmp_path / ".local").exists()


def test_verify_rejects_a_backup_index_with_path_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 0
    plan = json.loads(capsys.readouterr().out)
    plan["files"]["analysis/../../outside.json"] = next(iter(plan["files"].values()))
    _write(tmp_path, ".local/jobs/legacy-preservation.json", json.dumps(plan))
    assert migrate(["restore"]) == 2
    assert "workspace 상대 경로" in capsys.readouterr().err
    assert not (tmp_path / ".local/recovery").exists()


@pytest.mark.parametrize(
    ("damage", "diagnostic"),
    [
        ("task_path", "대기 작업 입력"),
        ("task_id", "대기 작업 입력"),
        ("task_hash", "대기 작업 입력"),
        ("missing_document", "파일 참조 누락"),
        ("document_data", "추출 문서 불일치"),
        ("normalized_hash", "SHA-256 불일치"),
        ("raw_bytes", "SHA-256 불일치"),
        ("missing_extraction", "파일 참조 누락"),
        ("extraction_bytes", "SHA-256 불일치"),
    ],
)
def test_pending_inputs_without_paper_card_block_checkpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    damage: str,
    diagnostic: str,
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    document = _issue_pending(tmp_path)
    if damage.startswith("task_"):
        pending = json.loads((tmp_path / PENDING).read_bytes())
        field = {
            "task_path": "document_path",
            "task_id": "stable_id",
            "task_hash": "document_sha256",
        }
        pending["artifacts"][0][field[damage]] = "invalid"
        _write(tmp_path, PENDING, json.dumps(pending))
    elif damage == "missing_document":
        (tmp_path / document).unlink()
    elif damage == "document_data":
        value = json.loads((tmp_path / document).read_bytes())
        value["title"] += " changed"
        _write(tmp_path, document, json.dumps(value))
    elif damage == "normalized_hash":
        pending = json.loads((tmp_path / PENDING).read_bytes())
        pending["artifacts"][0]["inputs"]["document_sha256"] = "invalid"
        _write(tmp_path, PENDING, json.dumps(pending))
    elif damage == "raw_bytes":
        with (tmp_path / document).with_name("source.html").open("ab") as handle:
            handle.write(b"\n")
    elif damage == "missing_extraction":
        (tmp_path / EXTRACTION).unlink()
    else:
        with (tmp_path / EXTRACTION).open("ab") as handle:
            handle.write(b"\n")
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 1
    assert any(diagnostic in issue for issue in json.loads(capsys.readouterr().out)["issues"])
    assert not (tmp_path / CHECKPOINT).exists()


def test_verify_rechecks_pending_input_links_after_matching_backup_file_hashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    _issue_pending(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 0
    plan = json.loads(capsys.readouterr().out)
    record = plan["files"][PENDING]
    saved = tmp_path / record["target"]
    pending = json.loads(saved.read_bytes())
    pending["artifacts"][0]["document_path"] = "missing/document.json"
    saved.write_text(json.dumps(pending), encoding="utf-8")
    record.update(bytes=saved.stat().st_size, sha256=file_sha256(saved))
    _write(tmp_path, CHECKPOINT, json.dumps(plan))
    for mode in ("verify", "restore"):
        assert migrate([mode]) == 2
        assert "대기 작업 입력 불일치" in capsys.readouterr().err
    assert not (tmp_path / ".local/recovery").exists()


def _issue_pending_guide(root: Path, *, bundled: bool = False) -> Path:
    slug = Path(_issue_pending(root)).parent.name
    directory = Path("analysis") / slug
    source = Path.cwd() / "data/papers" / slug
    if bundled:
        card = json.loads((source / "paper-card-input.json").read_bytes())
        task = json.loads((root / PENDING).read_bytes())["artifacts"][0]
        artifact = Path(task["artifact_path"])
        bundle = {
            "schema_version": "weekly-paper-v1",
            "stable_id": card.pop("stable_id"),
            "document_sha256": task["document_sha256"],
            "analysis": json.loads((source / "paper-analysis.json").read_bytes()),
            "sections": json.loads((source / "section-analyses.json").read_bytes()),
            "concepts": json.loads((source / "concept-enrichment.json").read_bytes())["concepts"],
            "card": card,
        }
        del card["schema_version"], card["analysis_sha256"]
        _write(root, str(artifact), json.dumps(bundle))
    else:
        shutil.copytree(
            source,
            root / directory,
            ignore=shutil.ignore_patterns("study-guide.json", "card.json", "document"),
        )
        artifact = directory / "paper-analysis.json"
    _resume_pending(root)
    (guide,) = json.loads((root / PENDING).read_bytes())["artifacts"]
    assert guide["artifact_type"] == "study_guide"
    assert not (root / f"catalog/papers/{slug}.json").exists()
    if not bundled:
        assert file_sha256(root / artifact) == guide["inputs"]["analysis_sha256"]
    return artifact


@pytest.mark.parametrize("bundled", [False, True])
@pytest.mark.parametrize("damage", ["missing", "hash", None])
def test_pending_guide_requires_the_analysis_used_on_resume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bundled: bool,
    damage: str | None,
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    artifact = _issue_pending_guide(tmp_path, bundled=bundled)
    pending = (tmp_path / PENDING).read_bytes()
    source = tmp_path / artifact
    if damage == "missing":
        source.unlink()
    elif damage == "hash":
        if bundled:
            value = json.loads(source.read_bytes())
            value["analysis"]["section_summaries"].reverse()
            _write(tmp_path, str(artifact), json.dumps(value))
        else:
            source.write_bytes(source.read_bytes() + b"\n")
    monkeypatch.chdir(tmp_path)
    if damage:
        for mode in ("audit", "migrate"):
            assert migrate([mode]) == 1
            issues = json.loads(capsys.readouterr().out)["issues"]
            diagnostic = "파일 참조 누락" if damage == "missing" else "SHA-256 불일치"
            assert any(str(artifact) in issue and diagnostic in issue for issue in issues)
        assert not (tmp_path / CHECKPOINT).exists()
    else:
        for mode in ("migrate", "verify", "restore"):
            assert migrate([mode]) == 0
            plan = json.loads(capsys.readouterr().out)
            assert "미완료" in plan["files"][str(artifact)]["reason"]
        recovery = tmp_path / ".local/recovery"
        _resume_pending(recovery)
        assert (recovery / PENDING).read_bytes() == pending


def _advance_pending_past_guide(root: Path, stage: str) -> None:
    manifest = json.loads((root / PENDING).read_bytes())
    (task,) = manifest["artifacts"]
    guide = Path(task["artifact_path"])
    shutil.copyfile(Path("data/papers") / guide.relative_to("analysis"), root / guide)
    if stage == "news":
        _resume_pending(root, with_news=True)
        (news,) = json.loads((root / PENDING).read_bytes())["artifacts"]
        assert news["artifact_type"] == stage
        return
    # Keep a relation response pending even when this fixture has no relation candidates.
    manifest["issued_relation_inputs"] = {}
    _write(root, PENDING, json.dumps(manifest))
    _resume_pending(root)
    (relation,) = json.loads((root / PENDING).read_bytes())["artifacts"]
    assert relation["artifact_type"] == "research_relations"
    if stage == "weekly_synthesis":
        _write(
            root,
            relation["artifact_path"],
            json.dumps(
                {
                    "schema_version": relation["schema_version"],
                    "reference_week": WEEK,
                    "shortlist_sha256": relation["inputs"]["shortlist_sha256"],
                }
            ),
        )
        _resume_pending(root)
    (pending,) = json.loads((root / PENDING).read_bytes())["artifacts"]
    assert pending["artifact_type"] == stage


@pytest.mark.parametrize("bundled", [False, True], ids=["individual", "bundle"])
@pytest.mark.parametrize("existing_backup", [False, True], ids=["new", "existing"])
@pytest.mark.parametrize("stage", ["study_guide", "research_relations", "weekly_synthesis", "news"])
def test_pending_rechecks_card_evidence_used_on_resume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bundled: bool,
    existing_backup: bool,
    stage: str,
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    artifact = _issue_pending_guide(tmp_path, bundled=bundled)
    if stage != "study_guide":
        _advance_pending_past_guide(tmp_path, stage)
    card_path = artifact if bundled else artifact.with_name("paper-card-input.json")
    monkeypatch.chdir(tmp_path)
    if existing_backup:
        assert migrate(["migrate"]) == 0
        plan = json.loads(capsys.readouterr().out)
        entry = plan["files"][str(card_path)]
        source = tmp_path / entry["target"]
    else:
        source = tmp_path / card_path
    original = source.read_bytes()
    for damage in ("section_order", "excerpt"):
        value = json.loads(original)
        card = value["card"] if bundled else value
        if damage == "section_order":
            card["problem"]["evidence"][0]["section_order"] = 999999
            diagnostic = "존재하지 않는 section_order=999999"
        else:
            card["limitations"][-1]["evidence"][0]["excerpt"] = "absent from the fixture document"
            diagnostic = "excerpt를 찾을 수 없음"
        source.write_text(json.dumps(value), encoding="utf-8")

        if existing_backup:
            # An older backup can have matching file hashes for an already-invalid card.
            entry.update(bytes=source.stat().st_size, sha256=file_sha256(source))
            _write(tmp_path, CHECKPOINT, json.dumps(plan))
            for mode in ("verify", "restore"):
                assert migrate([mode]) == 2
                assert diagnostic in capsys.readouterr().err
            assert not (tmp_path / ".local/recovery").exists()
        else:
            with pytest.raises(WikiPipelineError, match=diagnostic):
                run_weekly(
                    tmp_path,
                    AppSettings(paths=LegacyPaths()),
                    WEEK,
                    1,
                    4,
                    resume=True,
                    no_open=True,
                    require_news=stage == "news",
                )
            for mode in ("audit", "migrate"):
                assert migrate([mode]) == 1
                assert any(
                    diagnostic in issue for issue in json.loads(capsys.readouterr().out)["issues"]
                )
            assert not (tmp_path / CHECKPOINT).exists()


def test_pending_guide_rechecks_card_of_paper_with_completed_guide(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    _issue_pending(tmp_path, (1, 2))
    tasks = json.loads((tmp_path / PENDING).read_bytes())["artifacts"]
    first, second = [Path(task["document_path"]).parent.name for task in tasks]
    for slug in (first, second):
        directory = Path("analysis") / slug
        shutil.copytree(
            Path("data/papers") / slug,
            tmp_path / directory,
            ignore=shutil.ignore_patterns("study-guide.json", "card.json", "document")
            if slug == second
            else shutil.ignore_patterns("card.json", "document"),
        )
    _resume_pending(tmp_path, limit=2)
    (pending,) = json.loads((tmp_path / PENDING).read_bytes())["artifacts"]
    assert pending["artifact_type"] == "study_guide"
    assert Path(pending["document_path"]).parent.name == second

    card = tmp_path / "analysis" / first / "paper-card-input.json"
    value = json.loads(card.read_bytes())
    value["problem"]["evidence"][0]["section_order"] = 999999
    card.write_text(json.dumps(value), encoding="utf-8")
    diagnostic = "존재하지 않는 section_order=999999"
    with pytest.raises(WikiPipelineError, match=diagnostic):
        run_weekly(
            tmp_path, AppSettings(paths=LegacyPaths()), WEEK, 2, 4, resume=True, no_open=True
        )
    monkeypatch.chdir(tmp_path)
    assert migrate(["audit"]) == 1
    assert any(diagnostic in issue for issue in json.loads(capsys.readouterr().out)["issues"])


def test_verify_rechecks_issued_guide_hash_in_an_existing_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    artifact = _issue_pending_guide(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 0
    plan = json.loads(capsys.readouterr().out)
    entry = plan["files"][str(artifact)]
    saved = tmp_path / entry["target"]
    saved.write_bytes(saved.read_bytes() + b"\n")
    entry.update(bytes=saved.stat().st_size, sha256=file_sha256(saved))
    _write(tmp_path, CHECKPOINT, json.dumps(plan))
    for mode in ("verify", "restore"):
        assert migrate([mode]) == 2
        assert f"SHA-256 불일치: {PENDING} -> {artifact}" in capsys.readouterr().err
    assert not (tmp_path / ".local/recovery").exists()


def test_guide_cannot_use_a_bundle_shadowed_by_partial_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    bundle = _issue_pending_guide(tmp_path, bundled=True)
    directory = Path("analysis") / bundle.stem
    target = tmp_path / directory / "section-analyses.json"
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(Path("data/papers") / bundle.stem / target.name, target)
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 1
    issues = json.loads(capsys.readouterr().out)["issues"]
    assert f"파일 참조 누락: {PENDING} -> {directory}/paper-analysis.json" in issues
    assert not (tmp_path / CHECKPOINT).exists()


def test_actual_preservation_stage_is_git_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shutil.copyfile(Path(".gitignore"), tmp_path / ".gitignore")
    _workspace(tmp_path)
    _publication(tmp_path)
    _issue_pending(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, timeout=30)
    inspect = preservation_migration._inspect

    def check_stage(
        root: Path,
        stage: Path,
        archive: preservation_migration.PublicationManifest,
        publication_sha: str,
    ) -> preservation_migration.BackupPlan:
        plan = inspect(root, stage, archive, publication_sha)
        paths = [
            str((stage / name).relative_to(root))
            for name in (f"cache/documents/{PAPER}/source.md", PENDING)
        ]
        assert all((root / name).is_file() for name in paths)
        ignored = subprocess.check_output(
            ["git", "check-ignore", *paths], cwd=root, text=True, timeout=30
        )
        assert ignored.splitlines() == paths
        return plan

    monkeypatch.setattr(preservation_migration, "_inspect", check_stage)
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 0


@pytest.mark.parametrize("missing_tracked", [False, True])
def test_http_cache_remains_deferred_through_restore(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing_tracked: bool,
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    path = "cache/http/example/body.txt"
    _write(tmp_path, path, "synthetic HTTP response")
    if missing_tracked:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, timeout=30)
        subprocess.run(["git", "add", "--", path], cwd=tmp_path, check=True, timeout=30)
        (tmp_path / path).unlink()
    monkeypatch.chdir(tmp_path)
    for mode in ("audit", "migrate", "verify", "restore"):
        assert migrate([mode]) == 0
        plan = json.loads(capsys.readouterr().out)
        assert path not in plan["files"]
        assert plan["manual_retention"]["cache/http"]
        assert "수동" in plan["manual_retention"]["cache/http"]
    if not missing_tracked:
        assert (tmp_path / path).read_text() == "synthetic HTTP response"
    assert not (tmp_path / ".local/recovery" / path).exists()


def test_backup_pins_publication_even_when_public_card_is_not_recovery_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, legacy_card = _workspace(tmp_path)
    _publication(tmp_path)
    archived_name = f"papers/{PAPER}/card.json"
    manifest = json.loads((tmp_path / "data/manifest.json").read_bytes())
    card = json.loads((tmp_path / legacy_card).read_bytes())

    def publish_title(title: str) -> None:
        card["title"] = title
        _write(tmp_path, f"data/{archived_name}", json.dumps(card))
        manifest["files"][archived_name] = file_sha256(tmp_path / "data" / archived_name)
        _write(tmp_path, "data/manifest.json", json.dumps(manifest))

    publish_title("First publication")
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 0
    entry = json.loads(capsys.readouterr().out)["files"][legacy_card]
    assert entry["target"] == f".local/jobs/legacy/{legacy_card}"
    assert migrate(["verify"]) == 0
    publish_title("Second publication")
    for mode in ("verify", "restore"):
        assert migrate([mode]) == 2
        assert "공개 manifest" in capsys.readouterr().err
    assert not (tmp_path / ".local/recovery").exists()


@pytest.mark.parametrize("during_restore", [False, True])
def test_restore_rejects_unlisted_recovery_file_without_touching_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    during_restore: bool,
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 0
    old = ".local/recovery/catalog/papers/old.json"
    if during_restore:
        save = preservation_migration._save

        def save_with_extra(
            source: Path, destination: Path, record: preservation_migration.FileRecord
        ) -> None:
            save(source, destination, record)
            if destination.name == f"{PAPER}.json":
                _write(tmp_path, old, "bad card")

        monkeypatch.setattr(preservation_migration, "_save", save_with_extra)
    else:
        _write(tmp_path, old, "bad card")
    assert migrate(["restore"]) == 2
    assert old in capsys.readouterr().err
    assert (tmp_path / old).read_text() == "bad card"
    assert (tmp_path / f".local/recovery/catalog/papers/{PAPER}.json").exists() == during_restore


def test_migration_fills_only_missing_document_file_from_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path, publish_documents=True)
    documents = f"cache/documents/{PAPER}"
    (tmp_path / documents / "source.md").unlink()
    monkeypatch.chdir(tmp_path)
    for mode in ("migrate", "verify", "restore"):
        assert migrate([mode]) == 0
    plan = json.loads((tmp_path / CHECKPOINT).read_bytes())
    for name in ("manifest.json", "document.json", "source.md"):
        archived = f"data/papers/{PAPER}/document/{name}"
        legacy = f"{documents}/{name}"
        assert plan["files"][legacy]["target"] == archived
        assert file_sha256(tmp_path / ".local/recovery" / legacy) == file_sha256(
            tmp_path / archived
        )


def test_dispositions_distinguish_duplicates_required_paths_and_private_edits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _workspace(tmp_path)
    _publication(tmp_path)
    pending_document = _issue_pending(tmp_path)
    _write(tmp_path, "knowledge/user-edited.html", "user edits")
    duplicate = "knowledge/copy.json"
    shutil.copyfile(tmp_path / "catalog/processed_items.json", tmp_path / duplicate)
    monkeypatch.chdir(tmp_path)
    assert migrate(["migrate"]) == 0
    entries = json.loads(capsys.readouterr().out)["files"]
    assert entries[duplicate]["disposition"] == "remove_candidate"
    for name, reason in (
        ("catalog/processed_items.json", "운영"),
        ("knowledge/user-edited.html", "비공개"),
        (PENDING, "미완료"),
        (pending_document, "미완료"),
    ):
        assert entries[name]["disposition"] == "retain"
        assert reason in entries[name]["reason"]


@pytest.mark.parametrize("attribute", ["href", "src"])
def test_html_link_retains_only_the_referenced_duplicate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    attribute: str,
) -> None:
    _, card = _workspace(tmp_path)
    _publication(tmp_path)
    report = json.loads((tmp_path / card).read_bytes())["html_path"]
    if attribute == "src":
        report = "knowledge/index.html"
    linked = "knowledge/appendix 1.json"
    unlinked = "knowledge/copy.json"
    for name in (linked, unlinked):
        shutil.copyfile(tmp_path / "catalog/processed_items.json", tmp_path / name)
    href = os.path.relpath(tmp_path / linked, (tmp_path / report).parent).replace(" ", "%20")
    tag = "a" if attribute == "href" else "img"
    _write(
        tmp_path,
        report,
        f'<{tag} {attribute}="{href}?edition=1#part"></{tag}>'
        f'<a href="https://example.org/{unlinked}">외부 자료</a>',
    )
    monkeypatch.chdir(tmp_path)
    for mode in ("audit", "migrate", "verify", "restore"):
        assert migrate([mode]) == 0
        files = json.loads(capsys.readouterr().out)["files"]
        assert files[linked]["target"] == files[unlinked]["target"]
        assert files[linked]["disposition"] == "retain"
        assert "참조" in files[linked]["reason"]
        assert report in files[linked]["reason"]
        assert files[unlinked]["disposition"] == "remove_candidate"
        if mode == "migrate":
            # Older checkpoints did not account for HTML links in the removal decision.
            plan = json.loads((tmp_path / CHECKPOINT).read_bytes())
            plan["files"][linked].update(disposition="remove_candidate", reason="동일한 공개 사본")
            _write(tmp_path, CHECKPOINT, json.dumps(plan))
            previous = (tmp_path / CHECKPOINT).read_bytes()
            assert migrate(["migrate"]) == 0
            assert json.loads(capsys.readouterr().out)["files"][linked] == files[linked]
            assert (tmp_path / CHECKPOINT).read_bytes() == previous
