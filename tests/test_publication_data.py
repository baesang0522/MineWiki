"""Exercise migration and a cache-free rebuild against the public Git corpus."""

import hashlib
import json
import shutil
from pathlib import Path
from urllib.parse import unquote

import pytest
from bs4 import BeautifulSoup

from paper_review.cli import main
from paper_review.models import ConceptsCatalog, PaperDocument, StudyGuide
from paper_review.storage.json_store import load_model
from paper_review.study_guide import validate_study_guide


def tree_hashes(root: Path) -> dict[Path, str]:
    return {
        p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_publication_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = Path.cwd()
    legacy = tmp_path / "legacy"
    for folder in (
        "analysis",
        "catalog",
        "reports",
        "config",
        "src/paper_review/rendering/templates",
    ):
        shutil.copytree(source / folder, legacy / folder)
    # Only copy formal run records and the explicitly public document fixtures.
    (legacy / "runs").mkdir()
    for path in (source / "runs").glob("????-W??.json"):
        shutil.copyfile(path, legacy / "runs" / path.name)
    shutil.copytree(source / "tests/fixtures/w35/cache/documents", legacy / "cache/documents")
    monkeypatch.chdir(legacy)
    assert main(["--migrate-data"]) == 0
    first = tree_hashes(legacy / "data")
    assert main(["--migrate-data"]) == 0
    assert tree_hashes(legacy / "data") == first

    clean = tmp_path / "clean"
    for folder in ("data", "config", "src/paper_review/rendering/templates"):
        shutil.copytree(legacy / folder, clean / folder)
    monkeypatch.chdir(clean)
    assert main(["--build-from-data"]) == 0
    expected = {
        p.relative_to(source)
        for directory in ("reports", "knowledge")
        for p in (source / directory).rglob("*")
        if p.suffix in {".css", ".html"} and "dry-run" not in p.parts
    }
    assert all((clean / path).is_file() for path in expected)
    for detail in (source / "reports").glob("????-W??/papers/*.html"):
        assert (clean / detail.relative_to(source)).read_bytes() == detail.read_bytes()
    assert main(["--build-home"]) == 0
    assert (clean / "index.html").read_bytes() == (source / "index.html").read_bytes()
    home = BeautifulSoup((clean / "index.html").read_bytes(), "html.parser")
    for link in home.select("#results a[href]"):
        relative, _, anchor = unquote(link["href"]).partition("#")
        target = clean / relative
        assert target.is_file()
        if anchor:
            assert BeautifulSoup(target.read_bytes(), "html.parser").find(id=anchor)
    terms = " ".join(e["data-terms"].lower() for e in home.select("[data-terms]"))
    assert "학습" in terms and "freetoken" in terms

    concepts = clean / "data/concepts.json"
    slugs = {item.slug for item in load_model(concepts, ConceptsCatalog).concepts}
    restored_hash = "c3cd25e07276fa2262d0034750988875206814db779eb3623269aae82d06c8c0"
    restored_guides = []
    for path in (clean / "data/papers").glob("*/study-guide.json"):
        paper = path.parent
        guide = load_model(path, StudyGuide)
        snapshot = clean / "data/snapshots" / f"{guide.concept_catalog_sha256}.json"
        assert hashlib.sha256(snapshot.read_bytes()).hexdigest() == guide.concept_catalog_sha256
        if guide.concept_catalog_sha256 == restored_hash:
            restored_guides.append(guide.stable_id)
        document = paper / "document/document.json"
        if document.is_file():
            validate_study_guide(
                guide,
                document_path=document,
                analysis_path=paper / "paper-analysis.json",
                paper_card_path=paper / "card.json",
                concept_catalog_path=concepts,
                document=load_model(document, PaperDocument),
                concept_slugs=slugs,
            )
    assert len(restored_guides) == 5

    manifest = json.loads((clean / "data/manifest.json").read_bytes())
    papers = list((clean / "data/papers").iterdir())
    assert len(manifest["unavailable_documents"]) == len(papers) - 5
    # A damaged input must fail before an existing publication is replaced.
    (clean / "data/relations.json").write_bytes(b"{}")
    published = tree_hashes(clean / "reports")
    assert main(["--build-from-data"]) == 1
    assert tree_hashes(clean / "reports") == published
