from pathlib import Path
from urllib.parse import unquote

import pytest
from bs4 import BeautifulSoup

from paper_review.config import AppSettings
from paper_review.models import ConceptsCatalog, ProcessedCatalog
from paper_review.news_models import load_news
from paper_review.rendering.home import stage_home
from paper_review.storage.json_store import StorageError, load_model


def test_home_covers_published_archive_and_is_reproducible(tmp_path: Path) -> None:
    root = Path.cwd()
    settings = AppSettings()
    stage_home(root, settings, tmp_path)
    html = (tmp_path / "index.html").read_bytes()
    assert html == (root / "index.html").read_bytes()
    soup = BeautifulSoup(html, "html.parser")
    papers = load_model(root / settings.paths.processed_items, ProcessedCatalog).items
    concepts = load_model(root / settings.paths.concepts, ConceptsCatalog).concepts
    news = load_news(root, settings).records
    for kind, paths in (
        ("논문", [p.report_path for p in papers]),
        ("개념", [c.html_path for c in concepts]),
        ("뉴스", [n.html_path for n in news]),
    ):
        found = [a["href"] for a in soup.select(f'#results [data-kind="{kind}"] a')]
        assert sorted(paths) == sorted(unquote(str(href)) for href in found)
    weeks = sorted((root / settings.paths.reports).glob("????-W??/index.html"), reverse=True)
    assert soup.select_one("#latest")["href"] == weeks[0].relative_to(root).as_posix()
    assert {str(a["href"]) for a in soup.select("#archive a")} == {
        p.relative_to(root).as_posix()
        for p in [*weeks, *(root / settings.paths.reports / "news").glob("*.html")]
    }
    for href in {unquote(str(a["href"])) for a in soup.select("a[href]")}:
        path, _, fragment = href.partition("#")
        target = root / (path or "index.html")
        assert target.is_file()
        if fragment:
            assert BeautifulSoup(target.read_bytes(), "html.parser").find(id=fragment)


def test_home_rejects_symlink_output_before_publication(tmp_path: Path) -> None:
    preserved = tmp_path / "catalog.json"
    preserved.write_text("{}")
    (tmp_path / "index.html").symlink_to(preserved)
    with pytest.raises(StorageError, match="심볼릭 링크"):
        stage_home(tmp_path, AppSettings(), tmp_path / "stage")
    assert preserved.read_text() == "{}"
