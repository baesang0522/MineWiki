"""Run with uv run --with pytest-playwright pytest tests/browser/research_map.py."""

import json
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


@pytest.mark.parametrize("width", [390, 1280])
def test_overview_and_node_navigation(page: Page, width: int) -> None:
    wiki = Path(__file__).resolve().parents[2] / "wiki"
    graph = json.loads((wiki / "graph.json").read_bytes())
    page.set_viewport_size({"width": width, "height": 800})
    page.goto((wiki / "research-map.html").as_uri())
    dots = page.locator("#vertices .dot")
    expect(dots).to_have_count(len(graph["nodes"]))
    expect(page.locator("#edges line")).to_have_count(len(graph["edges"]))
    assert dots.evaluate_all("""dots => {
        const box = document.querySelector('#map-canvas').getBoundingClientRect();
        return dots.every(dot => {
            const r = dot.getBoundingClientRect();
            return r.left >= box.left && r.right <= box.right &&
                   r.top >= box.top && r.bottom <= box.bottom;
        });
    }""")
    first = dots.first
    label = first.locator("span").text_content()
    first.click()
    expect(page.locator("#selected-title")).to_have_text(label)
    expect(page.locator("#nearby")).to_have_attribute("aria-pressed", "true")
    detail = page.url
    page.go_back()
    expect(dots).to_have_count(len(graph["nodes"]))
    page.goto(detail)
    expect(page.locator("#selected-title")).to_have_text(label)
    page.locator("#overview").click()
    expect(dots).to_have_count(len(graph["nodes"]))
    page.locator("#kind").select_option("news")
    expect(dots).to_have_count(sum(key.startswith("news:") for key in graph["nodes"]))
    page.locator("#query").fill("no-such-research-node")
    expect(dots).to_have_count(0)
    expect(page.locator("#empty")).to_be_visible()
