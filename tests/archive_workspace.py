"""Materialize isolated historical migration inputs and an unpublished offline W35 job."""

import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
W35 = ROOT / "tests/fixtures/w35"


def assert_project_roots(root: Path) -> None:
    allowed = {"config", "data", "src", "tests", "wiki"}
    retired = {"analysis", "cache", "catalog", "knowledge", "prompts", "reports", "runs", "schemas"}
    unexpected = sorted(
        path.name
        for path in root.iterdir()
        if path.name in retired
        or (
            not path.name.startswith(".")
            and path.name not in allowed
            and (path.is_symlink() or path.is_dir())
        )
    )
    assert not unexpected, f"허용되지 않은 루트 경로: {unexpected}"


def copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def weekly_workspace(root: Path) -> Path:
    for name in ("config", "src/paper_review/rendering/templates"):
        shutil.copytree(ROOT / name, root / name, dirs_exist_ok=True)
    data = root / "data"
    for name in ("concepts.json", "relations.json"):
        copy(DATA / name, data / name)
    (data / "processed_items.json").write_text('{"items": []}\n')
    shutil.copytree(DATA / "snapshots", data / "snapshots")
    jobs = root / ".local/jobs"
    for paper in (DATA / "papers").iterdir():
        copy(paper / "card.json", data / "papers" / paper.name / "card.json")
        if (W35 / "cache/documents" / paper.name).is_dir():
            for artifact in paper.glob("*.json"):
                if artifact.name != "card.json":
                    copy(artifact, jobs / "analysis" / paper.name / artifact.name)
    week = "2026-W35"
    for name in ("weekly-synthesis.json", "research-relations.json"):
        copy(DATA / "weeks" / week / name, jobs / "analysis/weeks" / week / name)
    shutil.copytree(W35 / "cache/documents", root / ".local/sources")
    extraction = json.loads((W35 / "runs/extraction" / f"{week}.json").read_bytes())
    for item in extraction["successful"]:
        for field in ("document_path", "manifest_path"):
            if field in item:
                item[field] = item[field].replace("cache/documents/", ".local/sources/")
    target = jobs / "extraction" / f"{week}.json"
    target.parent.mkdir()
    target.write_text(json.dumps(extraction))
    # Give rollback tests an existing rendered output to protect.
    for name in ("index.html", "research-map.html"):
        copy(ROOT / "wiki" / name, root / "wiki" / name)
    return root


def legacy_workspace(root: Path) -> Path:
    """Reconstruct the pre-transition public layout for the one-time migration tests."""
    for name in ("config", "src/paper_review/rendering/templates"):
        shutil.copytree(ROOT / name, root / name, dirs_exist_ok=True)
    for name in ("concepts.json", "relations.json", "processed_items.json", "news.json"):
        copy(DATA / name, root / "catalog" / name)
    shutil.copytree(DATA / "snapshots", root / "catalog/snapshots")
    shutil.copytree(DATA / "news", root / "analysis/news")
    for paper in (DATA / "papers").iterdir():
        copy(paper / "card.json", root / "catalog/papers" / f"{paper.name}.json")
        for file in paper.glob("*.json"):
            if file.name != "card.json":
                copy(file, root / "analysis" / paper.name / file.name)
    for week in (DATA / "weeks").iterdir():
        for file in week.glob("*.json"):
            if file.name == "run.json":
                copy(file, root / "runs" / f"{week.name}.json")
            elif file.name != "publication.json":
                copy(file, root / "analysis/weeks" / week.name / file.name)
                if file.name == "news.json":
                    copy(file, root / "runs/news" / f"{week.name}.json")
    shutil.copytree(ROOT / "wiki/weeks", root / "reports")
    shutil.copytree(ROOT / "wiki/news", root / "reports/news")
    shutil.copytree(W35 / "cache/documents", root / "cache/documents")
    return root


def pin_edit(root: Path, file: Path) -> None:
    """Model an approved historical revision with a matching integrity index."""
    manifest = root / "data/manifest.json"
    record = json.loads(manifest.read_bytes())
    record["files"][str(file.relative_to(root / "data"))] = hashlib.sha256(
        file.read_bytes()
    ).hexdigest()
    manifest.write_text(json.dumps(record))
