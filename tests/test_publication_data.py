"""Exercise migration and a cache-free rebuild against the public Git corpus."""

import hashlib
import json
import shutil
from pathlib import Path
from urllib.parse import unquote

import pytest
from archive_workspace import DATA, W35, legacy_workspace
from bs4 import BeautifulSoup

from paper_review.cli import main
from paper_review.config import AppSettings
from paper_review.models import (
    ConceptsCatalog,
    PaperCard,
    PaperDocument,
    PublishedWeek,
    StudyGuide,
    WeeklyPipelineRun,
)
from paper_review.news_models import NewsArtifact, load_news
from paper_review.rendering.home import RESEARCH_MAP
from paper_review.rendering.weekly_final import validate_report_links
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import load_model
from paper_review.storage.publication import migrate_data
from paper_review.study_guide import file_sha256, validate_study_guide
from paper_review.weekly_pipeline import analysis_artifacts_sha256
from paper_review.weeks import parse_iso_week
from paper_review.wiki_pipeline import ANALYSIS_FILES


def tree_hashes(root: Path) -> dict[Path, str]:
    return {
        p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def assert_week_hashes(root: Path, week: Path) -> None:
    """Check the published selection and the input paths used when the run was recorded."""
    publication = load_model(week / "publication.json", PublishedWeek)
    run = load_model(week / "run.json", WeeklyPipelineRun)
    assert run.status == "succeeded" and run.reference_week == publication.reference_week
    assert run.selected_ids == [paper.stable_id for paper in publication.papers]
    stages = {stage.name: stage for stage in run.stages}
    legacy = stages["analysis_artifacts"].cache_path == "analysis"
    hashes = {}
    for identifier in run.selected_ids:
        slug = stable_path_slug(identifier)
        paper = root / "data/papers" / slug
        recorded = Path("analysis" if legacy else "data/papers") / slug
        for name in (*ANALYSIS_FILES, "study-guide.json"):
            hashes[str(recorded / name)] = file_sha256(paper / name)
        if legacy:
            for extra in (paper / "analysis").glob("*.json"):
                hashes[str(recorded / extra.name)] = file_sha256(extra)
    assert run.recorded_analysis_hashes() == {analysis_artifacts_sha256(hashes)}
    assert stages["relation_artifact"].output_sha256 == file_sha256(
        week / "research-relations.json"
    )
    synthesis = file_sha256(week / "weekly-synthesis.json")
    assert stages["weekly_synthesis"].output_sha256 == synthesis
    assert stages["rendering"].input_sha256 in (None, synthesis)


@pytest.fixture(scope="module")
def migrated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Migrate once, then give each corruption test a private copy."""
    root = legacy_workspace(tmp_path_factory.mktemp("historical"))
    migrate_data(root, AppSettings())
    return root


@pytest.fixture
def legacy(tmp_path: Path, migrated: Path) -> Path:
    return shutil.copytree(migrated, tmp_path / "legacy")


@pytest.fixture
def archive(tmp_path: Path, migrated: Path) -> Path:
    for folder in ("data", "config", "src/paper_review/rendering/templates"):
        shutil.copytree(migrated / folder, tmp_path / folder)
    return tmp_path


def test_migration_round_trip(legacy: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recover the W35 selection and its original bytes from the historical paths."""
    monkeypatch.chdir(legacy)
    first = tree_hashes(Path("data"))
    assert {p.parent.name for p in first if p.name == "publication.json"} == {"2026-W35"}
    for name in ("concepts.json", "relations.json", "processed_items.json", "news.json"):
        assert (Path("data") / name).read_bytes() == (Path("catalog") / name).read_bytes(), name
    assert tree_hashes(Path("data/snapshots")) == tree_hashes(Path("catalog/snapshots"))
    for paper in (W35 / "cache/documents").iterdir():
        folder = Path("papers") / paper.name
        assert tree_hashes(Path("data") / folder) == tree_hashes(DATA / folder)
    week = Path("weeks/2026-W35")
    assert tree_hashes(Path("data") / week) == tree_hashes(DATA / week)
    assert tree_hashes(Path("data/news")) == tree_hashes(Path("analysis/news"))
    assert (
        Path("data/weeks/2026-W38/news.json").read_bytes()
        == (DATA / "weeks/2026-W38/news.json").read_bytes()
    )
    assert main(["--migrate-data"]) == 0
    assert tree_hashes(Path("data")) == first
    assert main(["build"]) == 0
    validate_report_links(legacy, legacy, list((legacy / "wiki").rglob("*.html")))


def test_migration_records_unavailable_documents(tmp_path: Path) -> None:
    """Keep the exact missing paper ID across initial migration and replay."""
    root = legacy_workspace(tmp_path)
    missing = "arxiv:2608.09888"
    document = root / "cache/documents" / stable_path_slug(missing)
    document.rename(root / "withheld-document")
    for _ in range(2):
        migrate_data(root, AppSettings())
        manifest = json.loads((root / "data/manifest.json").read_bytes())
        assert manifest["unavailable_documents"] == [missing]


@pytest.mark.parametrize("damage", ["invalid", "valid_but_changed"])
def test_migration_preserves_archive_on_batch_damage(
    legacy: Path, monkeypatch: pytest.MonkeyPatch, damage: str, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(legacy)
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
    before = tree_hashes(Path("data"))
    (Path("catalog") / name).write_bytes(damage)
    assert main(["--migrate-data"]) == 1
    assert name in capsys.readouterr().err
    assert tree_hashes(Path("data")) == before


def test_archive_build_ignores_unlisted_cards(
    archive: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(archive)
    Path("catalog").mkdir()
    Path("catalog/concepts.json").write_text('{"concepts": []}')
    assert main(["--build-from-data"]) == 0
    home = Path("index.html").read_bytes()
    wiki = tree_hashes(Path("wiki"))
    cards = Path("data/papers")
    card = json.loads(next(cards.glob("*/card.json")).read_bytes())
    backup = cards / "zzz-backup/card.json"
    backup.parent.mkdir()
    backup.write_text(json.dumps({**card, "title": "백업 카드", "problem": "백업 검색어"}))
    assert main(["--build-from-data"]) == 0
    assert tree_hashes(Path("wiki")) == wiki
    assert Path("index.html").read_bytes() == home
    Path("index.html").rename("archived-home.html")
    assert main(["--build-home"]) == 0
    assert Path("index.html").read_bytes() == home


def test_default_build_uses_wiki_directory_and_leaves_retired_urls_untouched(
    archive: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(archive)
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
    assert not legacy.exists()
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
    Path("index.html").unlink()
    assert main(["--build-home"]) == 0
    assert Path("index.html").read_bytes() == rebuilt_html


@pytest.mark.parametrize("publication", ["news", "wiki", "weekly"])
def test_build_home_preserves_later_publication(
    tmp_path: Path,
    migrated: Path,
    monkeypatch: pytest.MonkeyPatch,
    publication: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from test_news import news_input, save

    root = tmp_path / "workspace"
    if publication == "news":
        for folder in ("data", "config"):
            shutil.copytree(migrated / folder, root / folder)
        artifact = NewsArtifact.model_validate(news_input(root))
        artifact.reference_week = "2026-W51"
        artifact.items[0].published_date = parse_iso_week(artifact.reference_week)
        save(root, artifact.model_dump(mode="json"))
        args = ["--build-news", "--week", artifact.reference_week]
    elif publication == "wiki":
        from test_wiki import _workspace

        _workspace(root)
        args = ["--build-wiki", "2608.16157", "--week", "2026-W35"]
    else:
        from test_weekly import _RESUME, _review_news, _workspace

        _workspace(root)
        _review_news(root)
        args = _RESUME

    prior_week = "2026-W50" if publication == "news" else "2026-W34"
    prior = NewsArtifact.model_validate(news_input(root))
    prior.reference_week = prior_week
    item = prior.items[0]
    item.published_date = parse_iso_week(prior_week)
    item.title = "Earlier announcement"
    item.event_key = "earlier-announcement"
    item.announcement_url = item.sources[0].url = "https://example.org/earlier"
    item.concepts[0].canonical_name = "Earlier concept"
    item.concepts[0].aliases = []
    save(root, prior.model_dump(mode="json"))
    monkeypatch.chdir(root)
    prior_args = ["--build-news", "--week", prior_week]
    assert main(prior_args) == 0
    prior_record = next(r for r in load_news(root, AppSettings()).records if r.week == prior_week)
    prior_file = Path("data/weeks") / prior_week / "news.json"
    prior_bytes = prior_file.read_bytes()
    if publication == "news":
        prior_papers = tree_hashes(Path("data/papers"))
        prior.items.clear()
        save(root, prior.model_dump(mode="json"))
        assert main(prior_args) == 1
        assert "기존 완료 뉴스의 제거" in capsys.readouterr().err
        assert prior_file.read_bytes() == prior_bytes

    index = Path("index.html")
    assert main(["build"]) == 0
    canonical_home = index.read_bytes()
    assert main(["--build-home"]) == 0
    assert index.read_bytes() == canonical_home

    source = RESEARCH_MAP.read_bytes()
    preserved = Path("preserved.txt")
    preserved.write_bytes(b"keep the original bytes\n")
    RESEARCH_MAP.unlink()
    RESEARCH_MAP.symlink_to(preserved.resolve())
    published_dirs = ("catalog", "data", "knowledge", "reports", "wiki")
    before = {folder: tree_hashes(Path(folder)) for folder in published_dirs}
    status = main(args)
    assert preserved.read_bytes() == b"keep the original bytes\n"
    assert status == 1
    assert f"심볼릭 링크를 사용할 수 없습니다: {RESEARCH_MAP}" in capsys.readouterr().err
    assert RESEARCH_MAP.readlink() == preserved.resolve()
    assert index.read_bytes() == canonical_home
    assert {folder: tree_hashes(Path(folder)) for folder in published_dirs} == before

    RESEARCH_MAP.unlink()
    RESEARCH_MAP.write_bytes(source)
    assert main(args) == 0
    assert prior_file.read_bytes() == prior_bytes
    assert prior_record in load_news(root, AppSettings()).records
    if publication == "news":
        assert tree_hashes(Path("data/papers")) == prior_papers
    published_home = index.read_bytes()
    home = BeautifulSoup(published_home, "html.parser")
    assert home.select_one(f'#results a[href="{prior_record.html_path}"]')
    if publication == "weekly":
        assert_week_hashes(root, root / "data/weeks/2026-W35")
        papers = json.loads(Path("data/processed_items.json").read_bytes())["items"]
        assert papers and all(home.find("a", href=paper["report_path"]) for paper in papers)
    expected_concept = "semantic-aware-state-caching" if publication == "wiki" else "typed-decision"
    assert home.select_one(f'#results a[href="wiki/concepts/{expected_concept}.html"]')
    assert home.select_one(f'#results .map-link[href$="node-concept%3A{expected_concept}"]')
    if publication != "wiki":
        news = next(
            a
            for a in home.select('#results [data-kind="뉴스"] a:not(.map-link)')
            if a.get_text() == "Example <script>alert(1)</script>"
        )
        assert news.parent.select_one(".map-link")
    validate_report_links(root, root, [root / index])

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
    archive: Path, monkeypatch: pytest.MonkeyPatch, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(archive)
    manifest = Path("data/manifest.json")
    metadata = json.loads(manifest.read_bytes())
    del metadata["files"][name]
    manifest.write_text(json.dumps(metadata))
    if name.endswith("/weekly-synthesis.json"):
        path = Path("data") / name
        synthesis = json.loads(path.read_bytes())
        synthesis["common_threads_ko"][0] = "미등록 파일에서 바꾼 본문"
        path.write_text(json.dumps(synthesis))
    cover = Path("wiki/weeks/2026-W35/index.html")
    cover.parent.mkdir(parents=True)
    cover.write_text("기존 표지")
    assert main(["--build-from-data"]) == 1
    assert name in capsys.readouterr().err
    assert cover.read_text() == "기존 표지"


def test_archive_build_rejects_changed_detail_order(
    archive: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(archive)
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
    assert not Path("wiki").exists()


def test_publication_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rebuild the complete current Git corpus offline and detect damaged archived inputs."""
    source = Path.cwd()
    clean = tmp_path / "clean"
    for folder in ("data", "config", "src/paper_review/rendering/templates"):
        shutil.copytree(source / folder, clean / folder)
    monkeypatch.chdir(clean)
    assert main(["--build-from-data"]) == 0
    for publication in (clean / "data/weeks").glob("*/publication.json"):
        assert_week_hashes(clean, publication.parent)
    assert Path("wiki/graph.json").read_bytes() == (source / "wiki/graph.json").read_bytes()
    # Intermediate reports are local outputs that the offline build cannot reproduce.
    local_reports = [
        source / "wiki/weeks" / name for name in ("dry-run", "preview", "extraction", "analysis")
    ]
    for path in (source / "wiki").rglob("*"):
        if path.suffix not in {".css", ".html"}:
            continue
        if any(path.is_relative_to(directory) for directory in local_reports):
            continue
        relative = path.relative_to(source)
        assert (clean / relative).is_file(), relative
    for detail in (source / "wiki/weeks").glob("????-W??/papers/*.html"):
        assert (clean / detail.relative_to(source)).read_bytes() == detail.read_bytes()
    home = Path("index.html").read_bytes()
    assert main(["--build-home"]) == 0
    assert Path("index.html").read_bytes() == home
    validate_report_links(clean, clean, [clean / "index.html"])
    soup = BeautifulSoup(home, "html.parser")
    terms = " ".join(e["data-terms"].lower() for e in soup.select("[data-terms]"))
    assert "학습" in terms and "freetoken" in terms

    concepts = clean / "data/concepts.json"
    current_catalog_sha = file_sha256(concepts)
    slugs = {item.slug for item in load_model(concepts, ConceptsCatalog).concepts}
    restored_hash = "c3cd25e07276fa2262d0034750988875206814db779eb3623269aae82d06c8c0"
    restored_guides = set()
    for path in (clean / "data/papers").glob("*/study-guide.json"):
        paper = path.parent
        guide = load_model(path, StudyGuide)
        card = paper / "card.json"
        identifier = load_model(card, PaperCard).stable_id
        assert guide.stable_id == identifier, paper.name
        assert guide.paper_card_sha256 == file_sha256(card), identifier
        assert guide.analysis_sha256 == file_sha256(paper / "paper-analysis.json"), identifier
        snapshot = clean / "data/snapshots" / f"{guide.concept_catalog_sha256}.json"
        if snapshot.exists() or guide.concept_catalog_sha256 != current_catalog_sha:
            assert file_sha256(snapshot) == guide.concept_catalog_sha256
        if guide.concept_catalog_sha256 == restored_hash:
            restored_guides.add(guide.stable_id)
        document = paper / "document/document.json"
        if document.is_file():
            validate_study_guide(
                guide,
                document_path=document,
                analysis_path=paper / "paper-analysis.json",
                paper_card_path=card,
                concept_catalog_path=concepts,
                document=load_model(document, PaperDocument),
                concept_slugs=slugs,
            )
    restored_week = json.loads(Path("data/weeks/2026-W38/publication.json").read_bytes())
    assert {paper["stable_id"] for paper in restored_week["papers"]} <= restored_guides

    manifest = json.loads((clean / "data/manifest.json").read_bytes())
    unavailable = {
        json.loads(card.read_bytes())["stable_id"]
        for card in Path("data/papers").glob("*/card.json")
        if not (card.parent / "document/document.json").is_file()
    }
    assert sorted(unavailable) == manifest["unavailable_documents"]
    # A damaged input must fail before an existing publication is replaced.
    (clean / "data/relations.json").write_bytes(b"{}")
    published = tree_hashes(clean / "wiki/weeks")
    assert main(["--build-from-data"]) == 1
    assert tree_hashes(clean / "wiki/weeks") == published
