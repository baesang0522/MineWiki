import hashlib
import json
import shutil
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

import pytest

from paper_review.cli import main
from paper_review.config import load_settings
from paper_review.models import ProcessedCatalog
from paper_review.news_models import NewsArtifact
from paper_review.preservation import main as scan_preservation
from paper_review.preservation import scan
from paper_review.rendering.refresh import refresh_html
from paper_review.storage.publication import migrate_data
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
    """Copy the tracked W35 inputs needed for an offline weekly run."""
    source = Path.cwd()
    for relative in [
        "config",
        "analysis",
        "catalog",
        "knowledge",
        "src/paper_review/rendering/templates",
    ]:
        shutil.copytree(source / relative, tmp_path / relative, dirs_exist_ok=True)
    shutil.copytree(Path(__file__).parent / "fixtures/w35", tmp_path, dirs_exist_ok=True)
    processed = tmp_path / "catalog/processed_items.json"
    processed.write_text(ProcessedCatalog().model_dump_json(indent=2) + "\n")
    return tmp_path


def _report_hashes(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted((root / "reports/2026-W35").rglob("*"))
        if path.is_file()
    }


@pytest.mark.parametrize("change_input", [False, True])
def test_preservation_scan_verifies_weekly_synthesis_input_hash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    change_input: bool,
) -> None:
    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    run_weekly(root, settings, "2026-W35", 5, 4, resume=True, no_open=True)
    monkeypatch.chdir(root)
    synthesis_path = "analysis/weeks/2026-W35/weekly-synthesis.json"
    issue = f"주간 종합 입력 SHA-256 불일치: {synthesis_path}"

    scan_preservation(["scan"])
    assert issue not in json.loads(capsys.readouterr().out)["issues"]

    if change_input:
        analysis = root / "analysis/arxiv-2608.09888-f0c77a8a0f/paper-analysis.json"
        analysis.write_bytes(analysis.read_bytes() + b"\n")
    else:
        path = root / synthesis_path
        synthesis = json.loads(path.read_text())
        synthesis["input_sha256"] = "0" * 64
        path.write_text(json.dumps(synthesis))

    assert scan_preservation(["scan"]) == 1
    assert issue in json.loads(capsys.readouterr().out)["issues"]


@pytest.fixture
def completed_week(tmp_path: Path) -> Path:
    root = _workspace(tmp_path)
    run_weekly(
        root,
        load_settings(root / "config/settings.yaml"),
        "2026-W35",
        5,
        4,
        resume=True,
        no_open=True,
    )
    return root


def test_migration_preserves_additional_published_analysis(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    slug = "arxiv-2608.09888-f0c77a8a0f"
    extra = root / "analysis" / slug / "card.json"
    extra.write_bytes(b'{"notes": "published analysis input"}\n')
    run_weekly(root, settings, "2026-W35", 5, 4, resume=True, no_open=True)
    manifest = migrate_data(root, settings)
    name = f"papers/{slug}/analysis/{extra.name}"
    assert manifest.files[name] == hashlib.sha256(extra.read_bytes()).hexdigest()
    assert (root / "data" / name).read_bytes() == extra.read_bytes()
    assert (root / f"data/papers/{slug}/card.json").read_bytes() == (
        root / f"catalog/papers/{slug}.json"
    ).read_bytes()


def test_migration_rejects_changed_legacy_extraction(
    completed_week: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(completed_week)
    # Old weekly runs only kept the selection metadata in their extraction record.
    Path("analysis/weeks/2026-W35/publication.json").unlink()
    assert main(["--migrate-data"]) == 0
    manifest = Path("data/manifest.json")
    publication = Path("data/weeks/2026-W35/publication.json")
    before = manifest.read_bytes(), publication.read_bytes()
    extraction = Path("runs/extraction/2026-W35.json")
    record = json.loads(extraction.read_bytes())
    record["successful"][0]["candidate"]["title"] += " 변경"
    extraction.write_text(json.dumps(record))
    assert main(["--migrate-data"]) == 1
    assert "SHA-256" in capsys.readouterr().err
    assert (manifest.read_bytes(), publication.read_bytes()) == before


def test_scan_reports_broken_detail_link_on_weekly_cover(completed_week: Path) -> None:
    cover = "reports/2026-W35/index.html"
    path = completed_week / cover
    detail = next((path.parent / "papers").glob("01-*.html"))
    original = path.read_text()
    href = f'href="papers/{detail.name}"'
    assert href in original
    assert detail.relative_to(completed_week).as_posix() in scan(completed_week).references[cover]
    path.write_text(original.replace(href, 'href="papers/missing.html"'))
    issues = scan(completed_week).issues
    assert f"파일 참조 누락: {cover} -> reports/2026-W35/papers/missing.html" in issues


@pytest.mark.parametrize("damage", ["failed", "missing"])
def test_scan_checks_required_stage_of_completed_week(completed_week: Path, damage: str) -> None:
    assert not any(
        issue.startswith("주간 실행 단계 오류:") for issue in scan(completed_week).issues
    )
    path = completed_week / "runs/2026-W35.json"
    record = json.loads(path.read_text())
    stage = next(stage for stage in record["stages"] if stage["name"] == "analysis_validation")
    if damage == "missing":
        record["stages"].remove(stage)
    else:
        stage["status"] = "failed"
    path.write_text(json.dumps(record))
    assert (
        "주간 실행 단계 오류: runs/2026-W35.json -> analysis_validation"
        in scan(completed_week).issues
    )


def test_scan_checks_recorded_weekly_analysis_artifact_hash(completed_week: Path) -> None:
    issue = "주간 분석 파일 SHA-256 불일치: runs/2026-W35.json"
    assert issue not in scan(completed_week).issues
    path = completed_week / "analysis/arxiv-2608.09888-f0c77a8a0f/paper-card-input.json"
    artifact = json.loads(path.read_text())
    artifact["problem"]["value"] += " 변경"
    path.write_text(json.dumps(artifact))
    assert issue in scan(completed_week).issues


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


def test_optional_news_resume_and_presentation_refresh(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    news = root / "analysis/weeks/2026-W35/news.json"
    news.write_text(
        NewsArtifact(
            reference_week="2026-W35", search_summary_ko="검증용 빈 조사 결과"
        ).model_dump_json()
    )
    run_weekly(root, settings, "2026-W35", 5, 4, resume=True, no_open=True)
    assert (root / "reports/news/2026-W35.html").exists()
    index = root / "reports/2026-W35/index.html"
    assert "data-news-link" in index.read_text()
    before = {
        str(p.relative_to(root)): p.read_bytes()
        for folder in ("catalog", "analysis", "runs")
        for p in (root / folder).rglob("*.json")
    }
    refresh_html(root, settings)
    first = _report_hashes(root)
    refresh_html(root, settings)
    assert _report_hashes(root) == first
    assert all((root / path).read_bytes() == raw for path, raw in before.items())
    _validate_html(index)
    _validate_html(root / "reports/news/2026-W35.html")
    css = (root / "reports/2026-W35/assets/style.css").read_text()
    assert "min-height: 44px" in css and "@media (max-width: 640px)" in css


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
    home = (root / "index.html").read_text()
    assert all(item["report_path"] in home for item in processed)
    assert 'href="reports/2026-W35/index.html"' in home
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


def test_resume_preserves_relations_between_other_weeks(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    papers = root / "catalog/papers"
    card = json.loads(next(papers.glob("*.json")).read_text())
    for identifier in ("arxiv:2501.00001", "arxiv:2501.00002"):
        (papers / f"previous-{identifier[-5:]}.json").write_text(
            json.dumps({**card, "stable_id": identifier})
        )
    path = root / "catalog/relations.json"
    catalog = json.loads(path.read_text())
    relation = {
        "source_id": "arxiv:2501.00001",
        "target_id": "arxiv:2501.00002",
        "relation_type": "related_background",
        "generation_method": "model_background",
        "evidence": "이전 주차의 검토 대기 관계 fixture",
        "confidence": 0.5,
        "verification_status": "suggested",
    }
    catalog["relations"].append(relation)
    path.write_text(json.dumps(catalog))
    run_weekly(
        root,
        load_settings(root / "config/settings.yaml"),
        "2026-W35",
        5,
        4,
        resume=True,
        no_open=True,
    )
    assert any(
        item["source_id"] == relation["source_id"] and item["target_id"] == relation["target_id"]
        for item in json.loads(path.read_text())["relations"]
    )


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


@pytest.mark.parametrize("damage", ["duplicate", "missing"])
def test_scan_matches_weekly_cover_to_selected_reports(completed_week: Path, damage: str) -> None:
    from bs4 import BeautifulSoup

    cover = "reports/2026-W35/index.html"
    path = completed_week / cover
    before = scan(completed_week)
    soup = BeautifulSoup(path.read_text(), "html.parser")
    links = soup.select(".paper-list a.button")
    assert len(links) == 5
    missing = f"reports/2026-W35/{links[0]['href']}"
    if damage == "duplicate":
        links[0]["href"] = links[1]["href"]
    else:
        links[0].decompose()
    path.write_text(str(soup))
    issues = set(scan(completed_week).issues) - set(before.issues)
    assert f"주간 상세 링크 누락: {cover} -> {missing}" in issues
    if damage == "duplicate":
        assert any(issue.startswith(f"주간 상세 링크 중복: {cover}") for issue in issues)


@pytest.mark.parametrize("change_analysis", [False, True])
def test_scan_checks_recorded_weekly_synthesis_output_hash(
    completed_week: Path, change_analysis: bool
) -> None:
    path = completed_week / "analysis/weeks/2026-W35/weekly-synthesis.json"
    before = scan(completed_week)
    payload = json.loads(path.read_text())
    payload["papers"][0]["summary_ko"] += " 변경"
    path.write_text(json.dumps(payload))
    if change_analysis:
        analysis = completed_week / "analysis/arxiv-2608.09888-f0c77a8a0f/paper-card-input.json"
        analysis.write_bytes(analysis.read_bytes() + b"\n")
    issues = set(scan(completed_week).issues) - set(before.issues)
    assert (
        "SHA-256 불일치: runs/2026-W35.json -> analysis/weeks/2026-W35/weekly-synthesis.json"
        in issues
    )
    assert not any(issue.startswith("주간 종합 입력 SHA-256 불일치:") for issue in issues)


def test_update_resumes_from_pending_and_publishes_once(tmp_path, monkeypatch):
    root = _workspace(tmp_path)
    week = "2026-W35"
    extraction = root / f"runs/extraction/{week}.json"
    saved = extraction.read_bytes()
    extraction.unlink()
    guide = root / "analysis/arxiv-2608.09888-f0c77a8a0f/study-guide.json"
    saved_guide = guide.read_bytes()
    guide.unlink()
    calls = []

    def extract(*args):
        calls.append(args[2])
        extraction.write_bytes(saved)

    monkeypatch.setattr("paper_review.weekly_pipeline.run_extraction", extract)
    monkeypatch.chdir(root)
    args = ["update", "--week", week, "--limit", "5", "--no-open"]
    assert main(args) == 2
    pending = json.loads((root / f"runs/pending/{week}.json").read_text())
    assert [task["artifact_type"] for task in pending["artifacts"]] == ["study_guide", "news"]
    assert pending["artifacts"][0]["inputs"]["paper_card_sha256"]
    guide.write_bytes(saved_guide)
    (root / f"analysis/weeks/{week}/news.json").write_text(
        NewsArtifact(
            reference_week=week, search_summary_ko="fixture 조사 결과 없음"
        ).model_dump_json()
    )
    from paper_review.rendering.wiki import WikiRenderer

    renders = []
    render = WikiRenderer.render

    def count_render(self, *args, **kwargs):
        renders.append(args[0])
        return render(self, *args, **kwargs)

    monkeypatch.setattr(WikiRenderer, "render", count_render)
    assert main(["update", "--no-open"]) == 0
    assert calls == [week]
    assert len(renders) == 1
    assert not (root / f"runs/pending/{week}.json").exists()
    expected = _report_hashes(root)
    assert main(args) == 0 and _report_hashes(root) == expected
    assert calls == [week]


def test_weekly_publish_failure_restores_catalog_and_html(tmp_path, monkeypatch):
    import os

    import paper_review.weekly_pipeline as weekly
    from paper_review.wiki_pipeline import WikiPipelineError, commit_staged

    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    paper = root / "catalog/papers/arxiv-2608.09888-f0c77a8a0f.json"
    card = json.loads(paper.read_text())
    paper.write_text(json.dumps({**card, "method": "기존 값"}))
    index = root / "index.html"
    index.write_text("이전 홈")

    def published():
        return {
            path.relative_to(root): hashlib.sha256(path.read_bytes()).digest()
            for name in ("catalog", "knowledge", "reports", "index.html")
            for path in [root / name]
            for path in ([path] if path.is_file() else path.rglob("*"))
            if path.is_file()
        }

    before = published()

    def fail_commit(staged, root, files):
        def replace(source, target):
            if target == root / files[-1]:
                raise OSError("injected")
            os.replace(source, target)

        commit_staged(staged, root, files, replace)

    monkeypatch.setattr(weekly, "commit_staged", fail_commit)
    with pytest.raises(WikiPipelineError):
        run_weekly(root, settings, "2026-W35", 5, 4, resume=True, no_open=True)
    assert published() == before
    monkeypatch.setattr(weekly, "commit_staged", commit_staged)
    assert run_weekly(root, settings, "2026-W35", 5, 4, resume=True, no_open=True).complete


def test_new_paper_response_to_archive_and_offline_build(tmp_path, monkeypatch):
    root = _workspace(tmp_path / "workspace")
    week = "2026-W35"
    slug = "arxiv-2608.09888-f0c77a8a0f"
    directory = root / "analysis" / slug
    files = {}
    for name in (
        "paper-analysis",
        "section-analyses",
        "paper-card-input",
        "concept-enrichment",
        "study-guide",
    ):
        path = directory / f"{name}.json"
        files[name] = json.loads(path.read_bytes())
        path.unlink()
    relation_path = root / f"analysis/weeks/{week}/research-relations.json"
    synthesis_path = root / f"analysis/weeks/{week}/weekly-synthesis.json"
    synthesis = json.loads(synthesis_path.read_bytes())
    synthesis_path.unlink()
    relation_path.unlink()
    monkeypatch.chdir(root)
    args = ["update", "--week", week, "--no-open"]
    manifest = root / f"runs/pending/{week}.json"
    assert main(args) == 2
    (task,) = json.loads(manifest.read_bytes())["artifacts"]
    assert task["artifact_type"] == "weekly_paper"
    card = files["paper-card-input"]
    semantic = {
        "schema_version": "weekly-paper-v1",
        "stable_id": card["stable_id"],
        "document_sha256": task["document_sha256"],
        "sections": files["section-analyses"],
        "analysis": files["paper-analysis"],
        "concepts": files["concept-enrichment"]["concepts"],
        "card": {
            k: v
            for k, v in card.items()
            if k
            not in {"schema_version", "analysis_sha256", "stable_id", "limitations", "conclusions"}
        },
    }
    response = root / task["artifact_path"]
    assert response.parent.is_dir()
    response.write_text(json.dumps({**semantic, "document_sha256": "wrong"}))
    assert main(args) == 1
    response.write_text(json.dumps({**semantic, "unexpected": True}))
    assert main(args) == 1
    response.write_text(json.dumps(semantic))
    assert main(args) == 2
    pending = json.loads(manifest.read_bytes())
    assert pending["concept_candidates"]
    assert pending["paper_candidates"] == []
    assert all(task["artifact_type"] != "research_relations" for task in pending["artifacts"])
    tasks = {item["artifact_type"]: item for item in pending["artifacts"]}
    guide = files["study-guide"]
    guide.update(tasks["study_guide"]["inputs"])
    (directory / "study-guide.json").write_text(json.dumps(guide))
    (root / tasks["news"]["artifact_path"]).write_text(
        NewsArtifact(reference_week=week, search_summary_ko="fixture 빈 결과").model_dump_json()
    )
    assert main(args) == 2
    (task,) = json.loads(manifest.read_bytes())["artifacts"]
    assert task["artifact_type"] == "weekly_synthesis"
    synthesis.update(task["inputs"])
    synthesis_path.write_text(json.dumps(synthesis))
    assert main(args) == 0
    archived = root / "data/papers" / slug
    derived = json.loads((archived / "card.json").read_bytes())
    assert derived["limitations"] == [x["text"] for x in semantic["analysis"]["limitations"]]
    assert derived["conclusions"] == [x["text"] for x in semantic["analysis"]["results"]]
    published = _report_hashes(root)
    clean = tmp_path / "offline"
    for folder in ("config", "data", "src/paper_review/rendering/templates"):
        shutil.copytree(root / folder, clean / folder)
    monkeypatch.chdir(clean)
    assert main(["build"]) == 0
    assert _report_hashes(clean) == published


@pytest.mark.parametrize("damage", ["excerpt", "topic", "guide", "shortlist", "link"])
def test_invalid_week_never_changes_publication(tmp_path, monkeypatch, damage):
    root = _workspace(tmp_path)
    directory = root / "analysis/arxiv-2608.09888-f0c77a8a0f"
    week = root / "analysis/weeks/2026-W35"
    path = {
        "excerpt": directory / "paper-card-input.json",
        "topic": week / "weekly-synthesis.json",
        "guide": directory / "study-guide.json",
        "shortlist": week / "research-relations.json",
        "link": week / "weekly-synthesis.json",
    }[damage]
    payload = json.loads(path.read_bytes())
    if damage == "excerpt":
        payload["problem"]["evidence"][0]["excerpt"] = "fixture의 원문에 없는 인용"
    elif damage == "topic":
        payload["topic_groups"]["없는 논문"] = ["arxiv:missing"]
    elif damage == "guide":
        payload["quick_read"]["body_ko"] = ""
    elif damage == "link":
        template = root / "src/paper_review/rendering/templates/weekly_final.html"
        template.write_text(template.read_text().replace("#content", "#missing-anchor"))
    else:
        payload["shortlist_sha256"] = "0" * 64
    path.write_text(json.dumps(payload))
    protected = [
        root / "catalog/processed_items.json",
        root / "catalog/concepts.json",
        root / "catalog/relations.json",
        root / "knowledge/research-map.html",
    ]
    before = [p.read_bytes() for p in protected]
    monkeypatch.chdir(root)
    assert main(["--resume", "--week", "2026-W35", "--limit", "5", "--no-open"]) == 1
    assert [p.read_bytes() for p in protected] == before
    assert not (week / "publication.json").exists()


def test_pending_supplies_prior_paper_and_concept_candidates(tmp_path, monkeypatch):
    root = _workspace(tmp_path)
    slug = "arxiv-2608.09888-f0c77a8a0f"
    old = json.loads((root / f"catalog/papers/{slug}.json").read_bytes())
    old["arxiv_id"] = "2501.00001"
    old["stable_id"] = "arxiv:2501.00001"
    (root / "catalog/papers/prior.json").write_text(json.dumps(old))
    (root / "analysis/weeks/2026-W35/research-relations.json").unlink()
    monkeypatch.chdir(root)
    assert main(["--week", "2026-W35", "--limit", "5", "--resume", "--no-open"]) == 2
    pending = json.loads(Path("runs/pending/2026-W35.json").read_bytes())
    assert any(c["target_id"] == old["stable_id"] for c in pending["paper_candidates"])
    assert set(old["concept_ids"]) <= pending["concept_candidates"].keys()
    (task,) = pending["artifacts"]
    assert task["artifact_type"] == "research_relations" and task["inputs"]["shortlist_sha256"]


def test_archive_failure_restores_week_and_retries(tmp_path, monkeypatch):
    root = _workspace(tmp_path)
    (root / "analysis/weeks/2026-W35/news.json").write_text(
        NewsArtifact(
            reference_week="2026-W35", search_summary_ko="fixture 빈 결과"
        ).model_dump_json()
    )

    def fail(*args):
        raise ValueError("fixture archive failure")

    monkeypatch.chdir(root)
    args = ["update", "--week", "2026-W35", "--no-open"]
    protected = [root / "catalog/processed_items.json", root / "knowledge/index.html"]
    before = [p.read_bytes() for p in protected]
    with monkeypatch.context() as patch:
        patch.setattr("paper_review.cli.migrate_data", fail)
        assert main(args) == 1
    assert [p.read_bytes() for p in protected] == before
    assert not (root / "reports/2026-W35/index.html").exists()
    assert not (root / "reports/news/2026-W35.html").exists()
    assert main(args) == 0
    assert (root / "data/manifest.json").is_file()
