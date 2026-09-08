import hashlib
import json
import shutil
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

import pytest

from paper_review.config import load_settings
from paper_review.models import ProcessedCatalog
from paper_review.weekly_pipeline import ActionRequiredError, run_weekly

_VOID_ELEMENTS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "track",
    "wbr",
}
_FORBIDDEN_VISIBLE = (
    r"\star",
    r"\times",
    r"\mathcal",
    r"\mathrm",
    r"\displaystyle",
    r"q ⋆ q\star",
    "Routing-dependent cache 제어와 CPU branch",
)


class HtmlContractParser(HTMLParser):
    """Small strict-enough contract checker for generated static HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.ids: list[str] = []
        self.hrefs: list[str] = []
        self.headings: list[int] = []
        self.h1_count = 0
        self.visible: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if identifier := values.get("id"):
            self.ids.append(identifier)
        if href := values.get("href"):
            self.hrefs.append(href)
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = int(tag[1])
            self.headings.append(level)
            self.h1_count += level == 1
        if tag not in _VOID_ELEMENTS:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.stack and self.stack[-1] == tag, f"잘못된 HTML nesting: {tag}"
        self.stack.pop()

    def handle_data(self, data: str) -> None:
        self.visible.append(data)


def _workspace(tmp_path: Path) -> Path:
    """Copy only the cached W35 inputs needed for an offline weekly run."""
    source = Path.cwd()
    for relative in [
        "config",
        "analysis",
        "cache/documents",
        "catalog",
        "knowledge",
        "runs/extraction",
        "src/paper_review/rendering/templates",
    ]:
        shutil.copytree(source / relative, tmp_path / relative, dirs_exist_ok=True)
    processed = tmp_path / "catalog/processed_items.json"
    processed.write_text(ProcessedCatalog().model_dump_json(indent=2) + "\n")
    return tmp_path


def _report_hashes(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted((root / "reports/2026-W35").rglob("*"))
        if path.is_file()
    }


def _validate_html(path: Path) -> None:
    source = path.read_text()
    assert source.lstrip().lower().startswith("<!doctype html>")
    parser = HtmlContractParser()
    parser.feed(source)
    parser.close()
    assert not parser.stack
    assert parser.h1_count == 1
    assert len(parser.ids) == len(set(parser.ids))
    assert all(
        current - previous <= 1
        for previous, current in zip(parser.headings, parser.headings[1:], strict=False)
    )
    visible = " ".join(parser.visible)
    assert not any(pattern in visible for pattern in _FORBIDDEN_VISIBLE)
    for href in parser.hrefs:
        if href.startswith(("http://", "https://", "mailto:")):
            continue
        target_value, _, anchor = href.partition("#")
        target = (path.parent / unquote(target_value)).resolve() if target_value else path
        assert target.exists(), href
        if anchor:
            target_parser = HtmlContractParser()
            target_parser.feed(target.read_text())
            assert anchor in target_parser.ids


def test_missing_artifact_writes_pending_and_preserves_processed(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    missing = root / "analysis/arxiv-2608.23552-fa5ef496ac/paper-analysis.json"
    missing.unlink()
    before = (root / "catalog/processed_items.json").read_bytes()

    with pytest.raises(ActionRequiredError):
        run_weekly(
            root,
            load_settings(root / "config/settings.yaml"),
            "2026-W35",
            5,
            4,
            resume=True,
            no_open=True,
        )

    pending = json.loads((root / "runs/pending/2026-W35.json").read_text())
    assert pending["status"] == "action_required"
    assert any(item["artifact_type"] == "paper_analysis" for item in pending["artifacts"])
    assert (root / "catalog/processed_items.json").read_bytes() == before


def test_resume_commits_five_once_is_deterministic_and_no_open_is_honored(
    tmp_path: Path,
) -> None:
    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    opened: list[Path] = []
    kwargs = {
        "resume": True,
        "no_open": True,
        "opener": lambda path: opened.append(path) or True,
    }

    result = run_weekly(root, settings, "2026-W35", 5, 4, **kwargs)
    first_hashes = _report_hashes(root)
    first_processed = (root / "catalog/processed_items.json").read_bytes()
    run_weekly(root, settings, "2026-W35", 5, 4, **kwargs)

    assert result.complete and result.selected_count == 5
    assert opened == []
    assert _report_hashes(root) == first_hashes
    assert (root / "catalog/processed_items.json").read_bytes() == first_processed
    processed = json.loads(first_processed)["items"]
    assert len(processed) == 5
    assert len({item["arxiv_id"] for item in processed}) == 5
    run_record = json.loads((root / "runs/2026-W35.json").read_text())
    assert run_record["api_token_usage"] == 0
    assert all(
        stage["output_sha256"] is not None
        for stage in run_record["stages"]
        if stage["status"] == "succeeded" and stage["name"] != "browser_open"
    )

    for html in (root / "reports/2026-W35").rglob("*.html"):
        _validate_html(html)
    pages = sorted((root / "reports/2026-W35/papers").glob("*.html"))
    assert len(pages) == 5
    assert all("상세 학습 해설" in path.read_text() for path in pages)
    css = (root / "reports/2026-W35/assets/style.css").read_text()
    assert ".evidence > summary" in css and "display: inline-flex" in css
    assert ":focus-visible" in css and "@media (max-width: 640px)" in css


def test_successful_open_uses_injected_opener(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    opened: list[Path] = []
    run_weekly(
        root,
        load_settings(root / "config/settings.yaml"),
        "2026-W35",
        5,
        4,
        resume=True,
        no_open=False,
        opener=lambda path: opened.append(path) or True,
    )
    assert opened == [root / "reports/2026-W35/index.html"]


def test_canonical_renderer_escapes_candidate_text(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    extraction_path = root / "runs/extraction/2026-W35.json"
    payload = json.loads(extraction_path.read_text())
    payload["successful"][0]["candidate"]["title"] = "<script>alert(1)</script>"
    extraction_path.write_text(json.dumps(payload), encoding="utf-8")
    run_weekly(
        root,
        load_settings(root / "config/settings.yaml"),
        "2026-W35",
        5,
        4,
        resume=True,
        no_open=True,
    )
    page = next((root / "reports/2026-W35/papers").glob("01-*.html")).read_text()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<script>alert(1)</script>" not in page
