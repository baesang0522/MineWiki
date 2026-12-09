"""Run with uv run --with pytest-playwright pytest tests/browser/research_map.py."""

from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from paper_review.config import AppSettings
from paper_review.rendering.wiki import WikiRenderer


@pytest.fixture
def map_url(tmp_path: Path) -> str:
    nodes = {
        f"{'news' if i == 0 else 'paper'}:{i}": {"label": f"자료 {i}", "aliases": []}
        for i in range(50)
    }
    renderer = WikiRenderer(AppSettings().paths.templates)
    page = tmp_path / "map.html"
    page.write_text(
        renderer.environment.get_template("research_map.html").render(
            graph={"nodes": nodes, "edges": []}, summaries={}, paper_count=49, paper_edges=0
        ),
        encoding="utf-8",
    )
    return page.as_uri()


@pytest.mark.parametrize("width", [390, 1280])
def test_reset_restores_full_directory(page: Page, map_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(map_url)
    page.locator("#kind").select_option("news")
    expect(page.locator("#count")).to_have_text("검색 결과 1건")
    page.get_by_role("button", name="초기화").click()
    expect(page.locator("#count")).to_have_text("검색 결과 50건")
    assert page.evaluate("history.state.map.kind") == ""
    page.reload()
    expect(page.locator("#kind")).to_have_value("")
    expect(page.locator("#count")).to_have_text("검색 결과 50건")


def test_reload_restores_directory_scroll(page: Page, map_url: str) -> None:
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(map_url)
    page.get_by_role("button", name="목록 더 보기").click()
    records = page.locator("#records")
    records.hover()
    page.mouse.wheel(0, 400)
    expect(records).to_have_js_property("scrollTop", 400)
    page.wait_for_function("history.state?.listTop === 400")
    page.reload()
    expect(page.locator("#records li:visible")).to_have_count(48)
    expect(records).to_have_js_property("scrollTop", 400)
