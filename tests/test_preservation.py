"""Exercise the preservation command against an isolated public paper fixture."""

import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from paper_review.models import PaperCard, StudyGuide
from paper_review.preservation import main
from paper_review.preservation_migration import main as migrate
from paper_review.storage.json_store import load_model
from paper_review.study_guide import file_sha256

PAPER = "arxiv-2608.09888-f0c77a8a0f"
FIXTURE = Path(__file__).parent / "fixtures/w35"


def _write(root: Path, path: str, content: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _workspace(root: Path) -> tuple[str, str]:
    source = Path.cwd()
    for directory, origin in ((f"cache/documents/{PAPER}", FIXTURE), (f"analysis/{PAPER}", source)):
        shutil.copytree(origin / directory, root / directory)
    card_path = f"catalog/papers/{PAPER}.json"
    card = load_model(source / card_path, PaperCard)
    guide = load_model(root / f"analysis/{PAPER}/study-guide.json", StudyGuide)
    snapshot = f"catalog/snapshots/{guide.concept_catalog_sha256}.json"
    _write(root, card_path, (source / card_path).read_text())
    _write(root, snapshot, (source / snapshot).read_text())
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


def test_private_migration_is_idempotent_and_restores_without_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, card = _workspace(tmp_path)
    _publication(tmp_path)
    edits = "knowledge/user-edited.html"
    pending = "runs/pending/2026-W36.json"
    raw = f"cache/documents/{PAPER}/source.md"
    _write(tmp_path, edits, "사용자 편집")
    _write(tmp_path, pending, "미완료 작업 상태")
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
    assert plan["files"][pending]["target"] == f".local/jobs/legacy/{pending}"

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
