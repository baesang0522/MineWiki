"""Exercise migration and a cache-free rebuild against the public Git corpus."""

import hashlib
import json
import shutil
from datetime import date
from pathlib import Path
from urllib.parse import unquote

import pytest
from bs4 import BeautifulSoup

from paper_review.cli import main
from paper_review.models import ConceptsCatalog, PaperDocument, StudyGuide
from paper_review.news_models import NewsArtifact
from paper_review.rendering.home import HOME_SOURCE
from paper_review.storage.json_store import load_model
from paper_review.study_guide import validate_study_guide


def tree_hashes(root: Path) -> dict[Path, str]:
    return {
        p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.fixture
def legacy(tmp_path: Path) -> Path:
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
    shutil.copytree(source / "runs/news", legacy / "runs/news")
    shutil.copytree(source / "tests/fixtures/w35/cache/documents", legacy / "cache/documents")
    return legacy


@pytest.mark.parametrize("damage", ["invalid", "valid_but_changed"])
def test_migration_preserves_archive_on_batch_damage(
    legacy: Path, monkeypatch: pytest.MonkeyPatch, damage: str, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(legacy)
    assert main(["--migrate-data"]) == 0
    before = tree_hashes(legacy / "data")
    batch = next((legacy / "analysis").glob("*/section-analyses.json"))
    batch.write_bytes(b"{}" if damage == "invalid" else batch.read_bytes() + b"\n")
    assert main(["--migrate-data"]) == 1
    error = "section-analyses.json" if damage == "invalid" else "주간 분석 파일 SHA-256 불일치"
    assert error in capsys.readouterr().err
    assert tree_hashes(legacy / "data") == before


@pytest.mark.parametrize(
    ("name", "damage"),
    [("relations.json", b'{"relations":'), ("concepts.json", b'{"concepts":[{}]}')],
)
def test_migration_rejects_invalid_catalog(
    legacy: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    damage: bytes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(legacy)
    assert main(["--migrate-data"]) == 0
    before = tree_hashes(Path("data"))
    (Path("catalog") / name).write_bytes(damage)
    assert main(["--migrate-data"]) == 1
    assert name in capsys.readouterr().err
    assert tree_hashes(Path("data")) == before


def test_archive_build_ignores_unlisted_cards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for folder in ("data", "config", "src/paper_review/rendering/templates"):
        shutil.copytree(folder, tmp_path / folder)
    monkeypatch.chdir(tmp_path)
    Path("catalog").mkdir()
    Path("catalog/concepts.json").write_text('{"concepts": []}')
    assert main(["--build-from-data"]) == 0
    home = Path("index.html").read_bytes()
    wiki = tree_hashes(Path("knowledge"))
    Path("index.html").rename("legacy-archive-home.html")
    assert main(["--build-home"]) == 0
    assert Path("index.html").read_bytes() == home
    assert main(["build"]) == 0
    cards = Path("data/papers")
    card = json.loads(next(cards.glob("*/card.json")).read_bytes())
    backup = cards / "zzz-backup/card.json"
    backup.parent.mkdir()
    backup.write_text(json.dumps({**card, "title": "백업 카드", "problem": "백업 검색어"}))
    assert main(["--build-from-data"]) == 0
    assert tree_hashes(Path("knowledge")) == wiki
    assert Path("index.html").read_bytes() == home
    Path("index.html").rename("archived-home.html")
    assert main(["--build-home"]) == 0
    assert Path("index.html").read_bytes() == home


def test_default_build_uses_wiki_directory_and_preserves_old_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for folder in ("data", "config", "src/paper_review/rendering/templates"):
        shutil.copytree(folder, tmp_path / folder)
    monkeypatch.chdir(tmp_path)
    existing = Path("knowledge/index.html")
    existing.parent.mkdir()
    existing.write_text("보존할 기존 위키 페이지")
    assert main(["build"]) == 0
    home = BeautifulSoup(Path("index.html").read_bytes(), "html.parser")
    assert home.select_one('nav a[href="wiki/research-map.html"]')
    graph = json.loads(Path("wiki/graph.json").read_bytes())
    target = next(
        node["path"] for key, node in graph["nodes"].items() if key.startswith("concept:")
    )
    assert target.startswith("wiki/concepts/")
    assert Path(target).is_file()
    legacy = Path("knowledge/concepts") / Path(target).name
    link = BeautifulSoup(legacy.read_bytes(), "html.parser").select_one("a[href]")
    assert link is not None
    assert (legacy.parent / unquote(link["href"])).resolve() == Path(target).resolve()
    assert existing.read_text() == "보존할 기존 위키 페이지"
    assert not Path(".local").exists()
    expected_links = {unquote(a["href"]) for a in home.select(".map-link")}
    assert expected_links
    assert main(["--build-home"]) == 0
    rebuilt_html = Path("index.html").read_bytes()
    rebuilt = BeautifulSoup(rebuilt_html, "html.parser")
    assert {unquote(a["href"]) for a in rebuilt.select(".map-link")} == expected_links
    for href in expected_links:
        relative, _, anchor = href.partition("#")
        assert relative == "wiki/research-map.html"
        assert anchor
    map_page = BeautifulSoup(Path("wiki/research-map.html").read_bytes(), "html.parser")
    assert {href.split("#", 1)[1] for href in expected_links} <= {
        node["id"] for node in map_page.select("[id]")
    }
    Path("catalog").mkdir()
    Path("catalog/concepts.json").write_text('{"concepts": []}')
    assert main(["--build-home"]) == 0
    assert Path("index.html").read_bytes() == rebuilt_html
    Path("index.html").unlink()
    assert main(["--build-home"]) == 0
    assert Path("index.html").read_bytes() == rebuilt_html
    before = tree_hashes(Path("wiki"))
    assert main(["build"]) == 0
    assert tree_hashes(Path("wiki")) == before
    Path("reports/.home-source").unlink()
    Path("index.html").unlink()
    assert main(["--build-home"]) == 0
    assert Path("index.html").read_bytes() == rebuilt_html


@pytest.mark.parametrize("publication", ["news", "wiki", "weekly"])
def test_build_home_preserves_later_publication(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    publication: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if publication == "news":
        from test_news import save, workspace

        artifact = NewsArtifact.model_validate(workspace(tmp_path))
        artifact.reference_week = "2026-W50"
        artifact.items[0].published_date = date(2026, 12, 8)
        save(tmp_path, artifact.model_dump(mode="json"))
        for folder in ("catalog", "config"):
            shutil.copytree(folder, tmp_path / folder, dirs_exist_ok=True)
        args = ["--build-news", "--week", "2026-W50"]
    elif publication == "wiki":
        from test_wiki import _workspace

        _workspace(tmp_path)
        args = ["--build-wiki", "2608.16157", "--week", "2026-W35"]
    else:
        from test_weekly import _RESUME, _review_news, _workspace

        tmp_path = _workspace(tmp_path / "workspace")
        _review_news(tmp_path)
        args = _RESUME

    shutil.copytree("data", tmp_path / "data")
    monkeypatch.chdir(tmp_path)
    index = Path("index.html")
    assert main(["build"]) == 0
    canonical_home = index.read_bytes()
    assert main(["--build-home"]) == 0
    assert index.read_bytes() == canonical_home

    source = HOME_SOURCE.read_bytes()
    preserved = Path("preserved.txt")
    preserved.write_bytes(b"keep the original bytes\n")
    HOME_SOURCE.unlink()
    HOME_SOURCE.symlink_to(preserved.resolve())
    published_dirs = ("catalog", "data", "knowledge", "reports", "wiki")
    before = {folder: tree_hashes(Path(folder)) for folder in published_dirs}
    status = main(args)
    assert preserved.read_bytes() == b"keep the original bytes\n"
    assert status == 1
    assert f"심볼릭 링크를 사용할 수 없습니다: {HOME_SOURCE}" in capsys.readouterr().err
    assert HOME_SOURCE.readlink() == preserved.resolve()
    assert index.read_bytes() == canonical_home
    assert {folder: tree_hashes(Path(folder)) for folder in published_dirs} == before

    HOME_SOURCE.unlink()
    HOME_SOURCE.write_bytes(source)
    assert main(args) == 0
    published_home = index.read_bytes()
    home = BeautifulSoup(published_home, "html.parser")
    expected_concept = "semantic-aware-state-caching" if publication == "wiki" else "typed-decision"
    assert home.select_one(f'#results a[href="knowledge/concepts/{expected_concept}.html"]')
    assert home.select_one(f'#results .map-link[href$="node-concept%3A{expected_concept}"]')
    if publication != "wiki":
        news = next(
            a
            for a in home.select('#results [data-kind="뉴스"] a:not(.map-link)')
            if a.get_text() == "Example <script>alert(1)</script>"
        )
        assert news.parent.select_one(".map-link")
    links = {unquote(str(a["href"])) for a in home.select("#results a[href]")}
    anchors = {}
    for href in links:
        relative, _, anchor = href.partition("#")
        target = Path(relative)
        assert target.is_file()
        if anchor:
            if target not in anchors:
                page = BeautifulSoup(target.read_bytes(), "html.parser")
                anchors[target] = {node["id"] for node in page.select("[id]")}
            assert anchor in anchors[target]

    assert main(["--build-home"]) == 0
    assert index.read_bytes() == published_home
    index.rename("published-home.html")
    assert main(["--build-home"]) == 0
    assert index.read_bytes() == published_home
    index.write_bytes(canonical_home)
    assert main(["--build-home"]) == 0
    assert index.read_bytes() == published_home
    assert main(["build"]) == 0
    index.rename("canonical-home.html")
    assert main(["--build-home"]) == 0
    home = BeautifulSoup(index.read_bytes(), "html.parser")
    assert home.select_one('nav a[href="wiki/research-map.html"]')
    assert not home.select('#results .map-link[href^="knowledge/"]')


@pytest.mark.parametrize("name", ["weekly-synthesis.json", "research-relations.json"])
def test_migration_rejects_changed_weekly_input(
    legacy: Path, monkeypatch: pytest.MonkeyPatch, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(legacy)
    assert main(["--migrate-data"]) == 0
    before = tree_hashes(Path("data"))
    path = Path("analysis/weeks/2026-W35") / name
    if name == "weekly-synthesis.json":
        synthesis = json.loads(path.read_bytes())
        synthesis["common_threads_ko"][0] = "바뀐 종합 본문"
        path.write_text(json.dumps(synthesis))
    else:
        path.write_text("{}")
    assert main(["--migrate-data"]) == 1
    assert name in capsys.readouterr().err
    assert tree_hashes(Path("data")) == before


def test_migration_rejects_replaced_document_source(
    legacy: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(legacy)
    assert main(["--migrate-data"]) == 0
    before = tree_hashes(Path("data"))
    raw = next(Path("cache/documents").glob("*/source.html"))
    raw.write_bytes(b"<html>replacement</html>")
    manifest = raw.with_name("manifest.json")
    metadata = json.loads(manifest.read_bytes())
    metadata["source_sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
    metadata["source_bytes"] = raw.stat().st_size
    manifest.write_text(json.dumps(metadata))
    assert main(["--migrate-data"]) == 1
    assert raw.parent.name in capsys.readouterr().err
    assert tree_hashes(Path("data")) == before


@pytest.mark.parametrize(
    ("case", "target"),
    [
        ("missing_week", "2026-W35"),
        ("changed_publication", "publication.json"),
        ("changed_news", "weeks/2026-W38/news.json"),
    ],
)
def test_migration_rejects_changes_to_published_inputs(
    legacy: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    target: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(legacy)
    assert main(["--migrate-data"]) == 0
    before = tree_hashes(Path("data"))
    if case == "missing_week":
        path = Path("catalog/processed_items.json")
        payload = json.loads(path.read_bytes())
        payload["items"] = [p for p in payload["items"] if p["processed_week"] != target]
    elif case == "changed_publication":
        relative = Path("weeks/2026-W35/publication.json")
        path = Path("analysis") / relative
        payload = json.loads((Path("data") / relative).read_bytes())
        payload["papers"][0]["title"] = "발행되지 않은 논문 제목"
    else:
        path = Path("analysis") / target
        payload = json.loads(path.read_bytes())
        payload["search_summary_ko"] = "발행되지 않은 요약"
    path.write_text(json.dumps(payload))
    assert main(["--migrate-data"]) == 1
    assert target in capsys.readouterr().err
    assert tree_hashes(Path("data")) == before


@pytest.mark.parametrize(
    "name",
    [
        "weeks/2026-W35/publication.json",
        "weeks/2026-W35/weekly-synthesis.json",
        "weeks/2026-W38/news.json",
        "papers/arxiv-2608.09888-f0c77a8a0f/paper-analysis.json",
        "papers/arxiv-2608.09888-f0c77a8a0f/study-guide.json",
        "concepts.json",
        "relations.json",
        "processed_items.json",
        "news.json",
    ],
)
def test_archive_build_rejects_unlisted_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    for folder in ("data", "config", "src/paper_review/rendering/templates"):
        shutil.copytree(folder, tmp_path / folder)
    monkeypatch.chdir(tmp_path)
    manifest = Path("data/manifest.json")
    metadata = json.loads(manifest.read_bytes())
    del metadata["files"][name]
    manifest.write_text(json.dumps(metadata))
    if name.endswith("/weekly-synthesis.json"):
        path = Path("data") / name
        synthesis = json.loads(path.read_bytes())
        synthesis["common_threads_ko"][0] = "미등록 파일에서 바꾼 본문"
        path.write_text(json.dumps(synthesis))
    cover = Path("reports/2026-W35/index.html")
    cover.parent.mkdir(parents=True)
    cover.write_text("기존 표지")
    assert main(["--build-from-data"]) == 1
    assert name in capsys.readouterr().err
    assert cover.read_text() == "기존 표지"


def test_archive_build_rejects_changed_detail_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for folder in ("data", "config", "src/paper_review/rendering/templates"):
        shutil.copytree(folder, tmp_path / folder)
    monkeypatch.chdir(tmp_path)
    name = "weeks/2026-W35/publication.json"
    path = Path("data") / name
    publication = json.loads(path.read_bytes())
    publication["papers"].reverse()
    path.write_text(json.dumps(publication))
    manifest = Path("data/manifest.json")
    metadata = json.loads(manifest.read_bytes())
    metadata["files"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(metadata))
    assert main(["--build-from-data"]) == 1
    assert "2026-W35" in capsys.readouterr().err
    assert not Path("reports").exists()


def test_publication_round_trip(
    legacy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = Path.cwd()
    monkeypatch.chdir(legacy)
    assert main(["--migrate-data"]) == 0
    first = tree_hashes(legacy / "data")
    assert first == tree_hashes(source / "data")
    assert main(["--migrate-data"]) == 0
    assert tree_hashes(legacy / "data") == first

    clean = tmp_path / "clean"
    for folder in ("data", "config", "src/paper_review/rendering/templates"):
        shutil.copytree(legacy / folder, clean / folder)
    monkeypatch.chdir(clean)
    assert main(["--build-from-data"]) == 0
    assert (
        Path("knowledge/graph.json").read_bytes() == (source / "knowledge/graph.json").read_bytes()
    )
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
    legacy_sha = Path(__file__).with_name("fixtures") / "legacy-home.sha256"
    assert hashlib.sha256((clean / "index.html").read_bytes()).hexdigest() == (
        legacy_sha.read_text().strip()
    )
    home = BeautifulSoup((clean / "index.html").read_bytes(), "html.parser")
    map_page = BeautifulSoup(Path("knowledge/research-map.html").read_bytes(), "html.parser")
    for link in home.select("#results a[href]"):
        relative, _, anchor = unquote(link["href"]).partition("#")
        target = clean / relative
        assert target.is_file()
        if relative == "knowledge/research-map.html" and anchor:
            assert map_page.find(id=anchor)
        elif anchor:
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
