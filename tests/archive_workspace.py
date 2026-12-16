"""Materialize isolated historical migration inputs and an unpublished offline W35 job."""

import hashlib
import json
import shutil
from pathlib import Path

from paper_review.config import PathSettings
from paper_review.storage.legacy import LegacyPaths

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


def _w35_inputs(root: Path, paths: PathSettings) -> None:
    """Copy only the five fixture papers and their pinned concept catalog into this layout."""
    shutil.copytree(ROOT / "config", root / "config")
    shutil.copytree(ROOT / paths.templates, root / paths.templates)
    documents = W35 / "cache/documents"
    shutil.copytree(documents, root / paths.document_cache)
    for document in documents.iterdir():
        paper = DATA / "papers" / document.name
        copy(paper / "card.json", root / paths.card(document.name))
        for artifact in paper.glob("*.json"):
            if artifact.name != "card.json":
                copy(artifact, root / paths.analysis_artifacts / document.name / artifact.name)
    snapshot = (
        DATA / "snapshots/1bbade70b46c15b1d22b596110ea191bc917d965480f6f8f1ff3c6a22220f535.json"
    )
    copy(snapshot, root / paths.concepts)
    copy(snapshot, (root / paths.concepts).parent / "snapshots" / snapshot.name)
    copy(W35 / "relations.json", root / paths.relations)
    for name in ("weekly-synthesis.json", "research-relations.json"):
        relative = Path("weeks/2026-W35") / name
        copy(DATA / relative, root / paths.analysis_artifacts / relative)


def weekly_workspace(root: Path) -> Path:
    """Prepare the unpublished W35 job without importing later cards or publications."""
    paths = PathSettings()
    _w35_inputs(root, paths)
    copy(W35 / "topics.json", root / "data/topics.json")
    (root / paths.processed_items).write_text('{"items": []}\n')
    extraction = json.loads((W35 / "runs/extraction/2026-W35.json").read_bytes())
    for item in extraction["successful"]:
        for field in ("document_path", "manifest_path"):
            if field in item:
                item[field] = item[field].replace("cache/documents/", ".local/sources/")
    target = root / paths.runs / "extraction/2026-W35.json"
    target.parent.mkdir()
    target.write_text(json.dumps(extraction))
    # Give rollback tests an existing rendered output to protect.
    (root / "wiki").mkdir()
    for name in ("index.html", "research-map.html"):
        (root / "wiki" / name).write_text("<h1>Previous publication</h1>")
    return root


def legacy_workspace(root: Path) -> Path:
    """Restore only the W35 legacy publication and a historical W38 news bulletin."""
    paths = LegacyPaths()
    _w35_inputs(root, paths)
    copy(W35 / "processed_items.json", root / paths.processed_items)
    copy(DATA / "weeks/2026-W35/run.json", root / "runs/2026-W35.json")
    shutil.copytree(ROOT / "wiki/weeks/2026-W35", root / "reports/2026-W35")
    name = Path("weeks/2026-W38/news.json")
    copy(DATA / name, root / "analysis" / name)
    copy(DATA / name, root / "runs/news/2026-W38.json")
    records = json.loads((DATA / "news.json").read_bytes())["records"]
    bulletin = [record for record in records if record["week"] == "2026-W38"]
    (root / "catalog/news.json").write_text(json.dumps({"records": bulletin}))
    concepts = json.loads((root / paths.concepts).read_bytes())
    for record in bulletin:
        for label, slug in record["concept_slugs"].items():
            concepts["concepts"].append(
                {"name": label, "slug": slug, "html_path": f"knowledge/concepts/{slug}.html"}
            )
    (root / paths.concepts).write_text(json.dumps(concepts))
    snapshot = Path("news/sources/typesafe-jev-launch.txt")
    copy(DATA / snapshot, root / "analysis" / snapshot)
    copy(ROOT / "wiki/news/2026-W38.html", root / "reports/news/2026-W38.html")
    return root


def pin_edit(root: Path, file: Path) -> None:
    """Model an approved historical revision with a matching integrity index."""
    manifest = root / "data/manifest.json"
    record = json.loads(manifest.read_bytes())
    record["files"][str(file.relative_to(root / "data"))] = hashlib.sha256(
        file.read_bytes()
    ).hexdigest()
    manifest.write_text(json.dumps(record))
