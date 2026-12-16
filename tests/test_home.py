import json
import shutil
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from bs4 import BeautifulSoup

from paper_review.config import AppSettings
from paper_review.models import ConceptsCatalog, ProcessedCatalog
from paper_review.news_models import load_news
from paper_review.rendering.home import RESEARCH_MAP, stage_home
from paper_review.rendering.refresh import build_home
from paper_review.rendering.weekly_final import validate_report_links
from paper_review.rendering.wiki import public_path
from paper_review.storage.json_store import StorageError, load_model


@pytest.fixture
def linked_home(tmp_path: Path) -> BeautifulSoup:
    """Render two publications from different weeks linked to a newly created concept."""
    settings = AppSettings()
    shutil.copytree(settings.paths.templates, tmp_path / settings.paths.templates)
    catalog = tmp_path / "data"
    (catalog / "papers/old").mkdir(parents=True)
    papers = [
        {
            "title": "Old paper",
            "source_url": "https://old.example/paper",
            "arxiv_id": "2608.10000v2",
            "doi": "10.1234/old",
            "processed_week": "2026-W35",
            "report_path": "old.html",
        },
        {
            "title": "Later paper",
            "source_url": "https://later.example/paper",
            "processed_week": "2026-W48",
            "report_path": "later.html",
        },
    ]
    (catalog / "processed_items.json").write_text(json.dumps({"items": papers}))
    card = {
        "stable_id": "arxiv:2608.10000",
        "arxiv_id": "2608.10000",
        "title": "Old paper",
        "method": "card-only-keyword",
    }
    (catalog / "papers/old/card.json").write_text(json.dumps(card))
    concept = {
        "slug": "linked",
        "name": "Linked concept",
        "created_at": "2026-12-01T00:00:00Z",
        "paper_links": ["doi:10.1234/old", "url:https://later.example/paper"],
        "html_path": "concept.html",
    }
    (catalog / "concepts.json").write_text(json.dumps({"concepts": [concept]}))
    for name in ("old.html", "later.html", "concept.html"):
        (tmp_path / name).touch()
    build_home(tmp_path, settings)
    return BeautifulSoup((tmp_path / "index.html").read_bytes(), "html.parser")


def test_concept_index_preserves_week_source_pairs(linked_home: BeautifulSoup) -> None:
    row = linked_home.select_one('#results [data-kind="개념"]')
    assert json.loads(row["data-origins"]) == [
        ["2026-W35", "old.example"],
        ["2026-W48", "later.example"],
        ["2026-W49", ""],
    ]


def test_displayed_week_is_selectable_without_a_source(linked_home: BeautifulSoup) -> None:
    row = linked_home.select_one('#results [data-kind="개념"]')
    displayed = row.time.text
    assert displayed in [option.text for option in linked_home.select("#week option")]
    assert [source for week, source in json.loads(row["data-origins"]) if week == displayed] == [""]


def test_recent_concept_uses_creation_week(linked_home: BeautifulSoup) -> None:
    assert linked_home.select_one(".recent a")["href"] == "concept.html"
    assert linked_home.select_one('#results [data-kind="개념"] time').text == "2026-W49"


@pytest.mark.parametrize(
    ("timestamps", "week"),
    [
        (
            [
                "2026-12-07T01:49:00+01:00",
                "2026-12-07T00:55:00",
                "2026-12-07T01:03:00Z",
                "2026-12-07T01:09:00Z",
            ],
            "2026-W50",
        ),
        (
            [
                "2026-12-07T00:01:00+01:00",
                "2026-12-07T00:02:00+01:00",
                "2026-12-07T00:03:00+01:00",
                "2026-12-06T23:55:00Z",
            ],
            "2026-W49",
        ),
    ],
    ids=["same-week", "utc-week-boundary"],
)
def test_recent_three_concepts_follow_creation_time(
    tmp_path: Path, timestamps: list[str], week: str
) -> None:
    settings = AppSettings()
    shutil.copytree(settings.paths.templates, tmp_path / settings.paths.templates)
    concepts = []
    for name, timestamp in zip(("alpha", "beta", "gamma", "zeta"), timestamps, strict=True):
        path = f"{name}.html"
        (tmp_path / path).touch()
        concepts.append({"slug": name, "name": name, "html_path": path, "created_at": timestamp})
    catalog = tmp_path / settings.paths.concepts
    catalog.parent.mkdir()
    catalog.write_text(json.dumps({"concepts": concepts}))
    build_home(tmp_path, settings)
    home = BeautifulSoup((tmp_path / "index.html").read_bytes(), "html.parser")
    assert [a.text for a in home.select(".recent a")] == ["zeta", "gamma", "beta"]
    assert {t.text for t in home.select('#results [data-kind="개념"] time')} == {week}


def test_versioned_paper_inherits_card_search_terms(linked_home: BeautifulSoup) -> None:
    row = linked_home.select_one('#results a[href="old.html"]').parent
    assert "card-only-keyword" in row["data-terms"]


def test_build_home_links_only_to_existing_map_anchors(
    linked_home: BeautifulSoup, tmp_path: Path
) -> None:
    assert not linked_home.select(".map-link")
    research_map = tmp_path / "wiki/research-map.html"
    research_map.parent.mkdir()
    research_map.write_text(
        '<a href="../concept.html">Linked concept</a><li id="node-paper:arxiv:2608.10000"></li>'
    )
    build_home(tmp_path, AppSettings())
    home = BeautifulSoup((tmp_path / "index.html").read_bytes(), "html.parser")
    assert home.select_one('nav a[href="wiki/research-map.html"]')
    assert home.select_one('#results a[href="concept.html"]')
    assert [unquote(str(a["href"])) for a in home.select(".map-link")] == [
        "wiki/research-map.html#node-paper:arxiv:2608.10000"
    ]


def test_home_covers_published_archive_and_is_reproducible(tmp_path: Path) -> None:
    root = Path.cwd()
    settings = AppSettings()
    stage_home(root, settings, tmp_path)
    html = (tmp_path / "index.html").read_bytes()
    (tmp_path / "index.html").unlink()
    stage_home(root, settings, tmp_path)
    assert (tmp_path / "index.html").read_bytes() == html
    assert (root / "index.html").read_bytes() == html
    soup = BeautifulSoup(html, "html.parser")
    assert soup.select_one('form[role="search"] input[type="search"]')
    for row in soup.select('#results [data-kind="주제"]'):
        origins = json.loads(row["data-origins"])
        assert any(week == row.time.text for week, _ in origins)
        if row.a.text == "효용 (Utility)":
            assert ["2026-W35", "google_research"] in origins
            assert ["2026-W51", "google_research"] not in origins
    papers = load_model(root / settings.paths.processed_items, ProcessedCatalog).items
    concepts = load_model(root / settings.paths.concepts, ConceptsCatalog).concepts
    news = load_news(root, settings).records
    for kind, paths in (
        ("논문", [p.report_path for p in papers]),
        ("개념", [c.html_path for c in concepts]),
        ("뉴스", [n.html_path for n in news]),
    ):
        found = [a["href"] for a in soup.select(f'#results [data-kind="{kind}"] a:not(.map-link)')]
        assert sorted(public_path(path) for path in paths) == sorted(
            unquote(str(href)) for href in found
        )
    weeks = sorted((root / settings.paths.reports).glob("????-W??/index.html"), reverse=True)
    assert soup.select_one("#latest")["href"] == weeks[0].relative_to(root).as_posix()
    assert {str(a["href"]) for a in soup.select("#archive a")} == {
        p.relative_to(root).as_posix() for p in [*weeks, *(root / "wiki/news").glob("*.html")]
    }
    assert soup.select_one("#results .map-link")
    assert all(not urlsplit(str(a["href"])).scheme for a in soup.select("a[href]"))
    validate_report_links(root, tmp_path, [tmp_path / "index.html"])


@pytest.mark.parametrize("output", [Path("index.html"), RESEARCH_MAP, RESEARCH_MAP.parent])
def test_home_rejects_symlink_output_before_publication(tmp_path: Path, output: Path) -> None:
    preserved = tmp_path / "catalog.json"
    preserved.write_text("{}")
    link = tmp_path / output
    link.parent.mkdir(parents=True, exist_ok=True)
    target = preserved if output == Path("index.html") else tmp_path / "missing"
    link.symlink_to(target, target_is_directory=output == RESEARCH_MAP.parent)
    staged_map = tmp_path / "stage/wiki/research-map.html"
    staged_map.parent.mkdir(parents=True)
    staged_map.touch()
    with pytest.raises(StorageError, match="심볼릭 링크"):
        stage_home(tmp_path, AppSettings(), tmp_path / "stage")
    assert link.readlink() == target
    assert preserved.read_text() == "{}"
    assert not (tmp_path / "missing").exists()
