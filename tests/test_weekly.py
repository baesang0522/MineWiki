import hashlib
import json
import shutil
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

import pytest
from archive_workspace import legacy_workspace, pin_edit, weekly_workspace

from paper_review.cli import main
from paper_review.config import load_settings
from paper_review.news_models import NewsArtifact
from paper_review.preservation import main as scan_preservation
from paper_review.preservation import scan
from paper_review.rendering.refresh import refresh_html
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
    return weekly_workspace(tmp_path)


def _report_hashes(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted((root / "wiki/weeks/2026-W35").rglob("*"))
        if path.is_file()
    }


@pytest.mark.parametrize("change_input", [False, True])
def test_preservation_scan_verifies_weekly_synthesis_input_hash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    change_input: bool,
) -> None:
    root = legacy_workspace(tmp_path)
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
    root = legacy_workspace(tmp_path)
    copy = Path(__file__).parent / "fixtures/w35/runs/extraction/2026-W35.json"
    target = root / "runs/extraction/2026-W35.json"
    target.parent.mkdir()
    shutil.copyfile(copy, target)
    run = root / "runs/2026-W35.json"
    record = json.loads(run.read_bytes())
    record["extraction_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    run.write_text(json.dumps(record))
    publication = Path("data/weeks/2026-W35/publication.json")
    shutil.copyfile(publication, root / "analysis/weeks/2026-W35/publication.json")
    return root


def test_migration_preserves_additional_published_analysis(tmp_path: Path) -> None:
    from paper_review.models import WeeklyPipelineRun
    from paper_review.storage.document_store import stable_path_slug
    from paper_review.storage.json_store import atomic_write_model, load_model
    from paper_review.storage.publication import migrate_data
    from paper_review.weekly_pipeline import analysis_artifacts_sha256

    root = legacy_workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    slug = "arxiv-2608.09888-f0c77a8a0f"
    extra = root / "analysis" / slug / "card.json"
    extra.write_bytes(b'{"notes": "published analysis input"}\n')
    run_path = root / "runs/2026-W35.json"
    run = load_model(run_path, WeeklyPipelineRun)
    digest = analysis_artifacts_sha256(
        {
            str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for key in run.selected_ids
            for path in (root / "analysis" / stable_path_slug(key)).glob("*.json")
        }
    )
    for stage in run.stages:
        if stage.name == "analysis_artifacts":
            stage.output_sha256 = digest
        if stage.name in ("analysis_validation", "paper_cards"):
            stage.input_sha256 = digest
    atomic_write_model(run_path, run)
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
    missing = root / ".local/jobs/analysis/arxiv-2608.23552-fa5ef496ac/paper-analysis.json"
    missing.unlink()
    before = (root / "data/processed_items.json").read_bytes()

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

    pending = json.loads((root / ".local/jobs/pending/2026-W35.json").read_text())
    assert pending["status"] == "action_required"
    assert any(item["artifact_type"] == "paper_analysis" for item in pending["artifacts"])
    assert (root / "data/processed_items.json").read_bytes() == before


def test_optional_news_resume_and_presentation_refresh(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    concepts = root / "data/concepts.json"
    original = concepts.read_bytes() + b"\n"
    concepts.write_bytes(original)
    snapshot = concepts.parent / "snapshots" / f"{hashlib.sha256(original).hexdigest()}.json"
    news = root / ".local/jobs/analysis/weeks/2026-W35/news.json"
    news.write_text(
        NewsArtifact(
            reference_week="2026-W35", search_summary_ko="검증용 빈 조사 결과"
        ).model_dump_json()
    )
    run_weekly(root, settings, "2026-W35", 5, 4, resume=True, no_open=True)
    assert concepts.read_bytes() != original
    assert not snapshot.exists()
    assert (root / "wiki/news/2026-W35.html").exists()
    index = root / "wiki/weeks/2026-W35/index.html"
    assert "data-news-link" in index.read_text()
    before = {
        str(p.relative_to(root)): p.read_bytes()
        for folder in ("data", ".local/jobs/analysis", ".local/jobs")
        for p in (root / folder).rglob("*.json")
    }
    refresh_html(root, settings)
    first = _report_hashes(root)
    refresh_html(root, settings)
    assert _report_hashes(root) == first
    assert all((root / path).read_bytes() == raw for path, raw in before.items())
    _validate_html(index)
    _validate_html(root / "wiki/news/2026-W35.html")
    css = (root / "wiki/weeks/2026-W35/assets/style.css").read_text()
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
    first_processed = (root / "data/processed_items.json").read_bytes()
    run_weekly(root, settings, "2026-W35", 5, 4, **kwargs)

    assert result.complete and result.selected_count == 5
    assert opened == []
    assert _report_hashes(root) == first_hashes
    assert (root / "data/processed_items.json").read_bytes() == first_processed
    processed = json.loads(first_processed)["items"]
    assert len(processed) == 5
    home = (root / "index.html").read_text()
    assert all(item["report_path"] in home for item in processed)
    assert 'href="wiki/weeks/2026-W35/index.html"' in home
    assert len({item["arxiv_id"] for item in processed}) == 5
    run_record = json.loads((root / "data/weeks/2026-W35/run.json").read_text())
    assert run_record["api_token_usage"] == 0
    assert all(
        stage["output_sha256"] is not None
        for stage in run_record["stages"]
        if stage["status"] == "succeeded" and stage["name"] != "browser_open"
    )

    for html in (root / "wiki/weeks/2026-W35").rglob("*.html"):
        _validate_html(html)
    pages = sorted((root / "wiki/weeks/2026-W35/papers").glob("*.html"))
    assert len(pages) == 5
    assert all("상세 학습 해설" in path.read_text() for path in pages)
    css = (root / "wiki/weeks/2026-W35/assets/style.css").read_text()
    assert ".evidence > summary" in css and "display: inline-flex" in css
    assert ":focus-visible" in css and "@media (max-width: 640px)" in css


@pytest.mark.parametrize(
    ("artifact", "protected"),
    [
        ("paper-analysis.json", "card.json"),
        ("section-analyses.json", "section-analyses.json"),
        ("paper-card-input.json", "card.json"),
    ],
)
def test_standalone_wiki_cannot_replace_weekly_evidence(
    tmp_path, monkeypatch, capsys, artifact, protected
):
    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    assert run_weekly(root, settings, "2026-W35", 5, 4, resume=True, no_open=True).complete
    monkeypatch.chdir(root)
    args = ["--build-wiki", "2608.09888", "--week", "2026-W35"]
    assert main(args) == 0
    before = {**_publication_files(root), Path("index.html"): Path("index.html").read_bytes()}
    directory = Path(".local/jobs/analysis/arxiv-2608.09888-f0c77a8a0f")
    path = directory / artifact
    if artifact == "paper-card-input.json":
        card = json.loads(path.read_bytes())
        card["problem"]["value"] += " 카드 설명을 보완했다."
        _write_json(path, card)
    else:
        path.write_bytes(path.read_bytes() + b"\n")
    if artifact == "paper-analysis.json":
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        for dependent in ("paper-card-input.json", "concept-enrichment.json"):
            input_path = directory / dependent
            payload = json.loads(input_path.read_bytes())
            payload["analysis_sha256"] = digest
            _write_json(input_path, payload)

    assert main(args) == 1
    diagnostic = capsys.readouterr().err
    assert (
        f"주간 발행 근거를 단독으로 갱신할 수 없습니다: papers/{directory.name}/{protected}"
        in diagnostic
    )
    assert {
        **_publication_files(root),
        Path("index.html"): Path("index.html").read_bytes(),
    } == before


def test_republication_rejects_guide_with_different_public_document(tmp_path, monkeypatch, capsys):
    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    assert run_weekly(root, settings, "2026-W35", 5, 4, resume=True, no_open=True).complete

    slug = "arxiv-2608.09888-f0c77a8a0f"
    local = root / ".local/sources" / slug
    archived = root / "data/papers" / slug / "document"
    shutil.copytree(local, archived)
    for path in archived.iterdir():
        pin_edit(root, path)
    manifest = root / "data/manifest.json"
    index = json.loads(manifest.read_bytes())
    index["unavailable_documents"].remove("arxiv:2608.09888")
    _write_json(manifest, index)

    monkeypatch.chdir(root)
    args = ["--resume", "--week", "2026-W35", "--limit", "5", "--no-open"]
    assert main(args) == 0
    before = {**_publication_files(root), Path("index.html"): Path("index.html").read_bytes()}
    document = local / "document.json"
    document.write_bytes(document.read_bytes() + b"\n")
    guide = root / ".local/jobs/analysis" / slug / "study-guide.json"
    body = json.loads(guide.read_bytes())
    body["document_sha256"] = hashlib.sha256(document.read_bytes()).hexdigest()
    _write_json(guide, body)

    assert main(args) == 1
    assert "공개 원문과 상세 가이드의 입력 SHA-256 불일치" in capsys.readouterr().err
    assert {
        **_publication_files(root),
        Path("index.html"): Path("index.html").read_bytes(),
    } == before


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
    assert opened == [root / "wiki/weeks/2026-W35/index.html"]


def test_resume_preserves_relations_between_other_weeks(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    papers = root / "data/papers"
    for identifier in ("arxiv:2501.00001", "arxiv:2501.00002"):
        (papers / f"previous-{identifier[-5:]}").mkdir()
        (papers / f"previous-{identifier[-5:]}/card.json").write_text(
            json.dumps({"stable_id": identifier, "title": identifier})
        )
    path = root / "data/relations.json"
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
    extraction_path = root / ".local/jobs/extraction/2026-W35.json"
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
    page = next((root / "wiki/weeks/2026-W35/papers").glob("01-*.html")).read_text()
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
    extraction = root / f".local/jobs/extraction/{week}.json"
    saved = extraction.read_bytes()
    extraction.unlink()
    guide = root / ".local/jobs/analysis/arxiv-2608.09888-f0c77a8a0f/study-guide.json"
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
    pending = json.loads((root / f".local/jobs/pending/{week}.json").read_text())
    assert [task["artifact_type"] for task in pending["artifacts"]] == ["study_guide", "news"]
    assert pending["artifacts"][0]["inputs"]["paper_card_sha256"]
    guide.write_bytes(saved_guide)
    (root / f".local/jobs/analysis/weeks/{week}/news.json").write_text(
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
    assert not (root / f".local/jobs/pending/{week}.json").exists()
    expected = _report_hashes(root)
    assert main(args) == 0 and _report_hashes(root) == expected
    assert calls == [week]


def test_weekly_publish_failure_restores_catalog_and_html(tmp_path, monkeypatch):
    import os

    import paper_review.weekly_pipeline as weekly
    from paper_review.wiki_pipeline import WikiPipelineError, commit_staged

    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    paper = root / "data/papers/arxiv-2608.09888-f0c77a8a0f/card.json"
    card = json.loads(paper.read_text())
    paper.write_text(json.dumps({**card, "method": "기존 값"}))
    index = root / "index.html"
    index.write_text("이전 홈")

    def published():
        return {
            path.relative_to(root): hashlib.sha256(path.read_bytes()).digest()
            for name in ("data", "wiki", "wiki/weeks", "index.html")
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
    directory = root / ".local/jobs/analysis" / slug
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
    relation_path = root / f".local/jobs/analysis/weeks/{week}/research-relations.json"
    synthesis_path = root / f".local/jobs/analysis/weeks/{week}/weekly-synthesis.json"
    synthesis = json.loads(synthesis_path.read_bytes())
    synthesis_path.unlink()
    relation_path.unlink()
    monkeypatch.chdir(root)
    args = ["update", "--week", week, "--no-open"]
    manifest = root / f".local/jobs/pending/{week}.json"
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
    directory = root / ".local/jobs/analysis/arxiv-2608.09888-f0c77a8a0f"
    week = root / ".local/jobs/analysis/weeks/2026-W35"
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
        root / "data/processed_items.json",
        root / "data/concepts.json",
        root / "data/relations.json",
        root / "wiki/research-map.html",
    ]
    before = [p.read_bytes() for p in protected]
    monkeypatch.chdir(root)
    assert main(["--resume", "--week", "2026-W35", "--limit", "5", "--no-open"]) == 1
    assert [p.read_bytes() for p in protected] == before
    assert not (week / "publication.json").exists()


def test_pending_supplies_prior_paper_and_concept_candidates(tmp_path, monkeypatch):
    root = _workspace(tmp_path)
    slug = "arxiv-2608.09888-f0c77a8a0f"
    old = json.loads((root / f"data/papers/{slug}/card.json").read_bytes())
    old["arxiv_id"] = "2501.00001"
    old["stable_id"] = "arxiv:2501.00001"
    (root / "data/papers/prior").mkdir()
    (root / "data/papers/prior/card.json").write_text(json.dumps(old))
    (root / ".local/jobs/analysis/weeks/2026-W35/research-relations.json").unlink()
    monkeypatch.chdir(root)
    assert main(["--week", "2026-W35", "--limit", "5", "--resume", "--no-open"]) == 2
    pending = json.loads(Path(".local/jobs/pending/2026-W35.json").read_bytes())
    assert any(c["target_id"] == old["stable_id"] for c in pending["paper_candidates"])
    assert set(old["concept_ids"]) <= pending["concept_candidates"].keys()
    (task,) = pending["artifacts"]
    assert task["artifact_type"] == "research_relations" and task["inputs"]["shortlist_sha256"]


def test_archive_failure_restores_week_and_retries(tmp_path, monkeypatch):
    root = _workspace(tmp_path)
    (root / ".local/jobs/analysis/weeks/2026-W35/news.json").write_text(
        NewsArtifact(
            reference_week="2026-W35", search_summary_ko="fixture 빈 결과"
        ).model_dump_json()
    )

    def fail(*args):
        raise ValueError("fixture archive failure")

    monkeypatch.chdir(root)
    args = ["update", "--week", "2026-W35", "--no-open"]
    protected = [root / "data/processed_items.json", root / "wiki/index.html"]
    before = [p.read_bytes() for p in protected]
    with monkeypatch.context() as patch:
        patch.setattr("paper_review.weekly_pipeline.stage_manifest", fail)
        assert main(args) == 1
    assert [p.read_bytes() for p in protected] == before
    assert not (root / "wiki/weeks/2026-W35/index.html").exists()
    assert not (root / "wiki/news/2026-W35.html").exists()
    assert main(args) == 0
    assert (root / "data/manifest.json").is_file()


_REVIEW_WEEK = "2026-W35"
_REVIEW_SLUG = "arxiv-2608.09888-f0c77a8a0f"
_UPDATE = ["update", "--week", _REVIEW_WEEK, "--no-open"]
_LEGACY = ["--week", _REVIEW_WEEK, "--no-open"]
_RESUME = ["--resume", *_LEGACY, "--limit", "5"]


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False))


def _publication_files(root):
    return {
        path.relative_to(root): path.read_bytes()
        for folder in ("data", "wiki")
        for path in (root / folder).rglob("*")
        if path.is_file()
    }


def _review_news(root, *, empty=False):
    from test_news import news_input

    if empty:
        artifact = NewsArtifact(reference_week=_REVIEW_WEEK, search_summary_ko="빈 결과")
    else:
        artifact = NewsArtifact.model_validate(news_input(root))
        artifact.reference_week = _REVIEW_WEEK
        artifact.items[0].published_date = date(2026, 8, 25)
    _write_json(
        root / f".local/jobs/analysis/weeks/{_REVIEW_WEEK}/news.json",
        artifact.model_dump(mode="json"),
    )


def _prior_card(root):
    payload = json.loads((root / f"data/papers/{_REVIEW_SLUG}/card.json").read_bytes())
    payload.update(stable_id="arxiv:2501.00001", arxiv_id="2501.00001")
    from paper_review.storage.document_store import stable_path_slug

    slug = stable_path_slug(payload["stable_id"])
    card = root / "data/papers" / slug / "card.json"
    _write_json(card, payload)
    if (root / "data/manifest.json").exists():
        pin_edit(root, card)
    shutil.copytree(
        root / ".local/jobs/analysis" / _REVIEW_SLUG,
        root / ".local/jobs/analysis" / slug,
        ignore=shutil.ignore_patterns("study-guide.json"),
    )


def test_guide_requires_concept_in_locked_catalog_on_first_update(tmp_path, monkeypatch, capsys):
    root = _workspace(tmp_path / "workspace")
    _review_news(root, empty=True)
    concepts = root / "data/concepts.json"
    slug = "demonstration-conditioned-operator-schema"
    payload = json.loads(concepts.read_bytes())
    payload["concepts"] = [item for item in payload["concepts"] if item["slug"] != slug]
    _write_json(concepts, payload)
    path = root / f".local/jobs/analysis/{_REVIEW_SLUG}/study-guide.json"
    guide = json.loads(path.read_bytes())
    assert slug in {item["slug"] for item in guide["further_reading_concepts"]}
    guide["concept_catalog_sha256"] = hashlib.sha256(concepts.read_bytes()).hexdigest()
    _write_json(path, guide)
    before = _publication_files(root)
    monkeypatch.chdir(root)
    assert main(_UPDATE) == 1
    assert "concept 링크가 잠긴 catalog에 없습니다" in capsys.readouterr().err
    assert _publication_files(root) == before


@pytest.mark.parametrize("completed_before", [False, True])
def test_new_relation_pending_rejects_legacy_shortlist(
    tmp_path, monkeypatch, capsys, completed_before
):
    root = _workspace(tmp_path / "workspace")
    _review_news(root, empty=True)
    _prior_card(root)
    path = root / f".local/jobs/analysis/weeks/{_REVIEW_WEEK}/research-relations.json"
    legacy = path.read_bytes()
    path.unlink()
    if completed_before:
        (root / f"data/weeks/{_REVIEW_WEEK}").mkdir(parents=True)
        shutil.copyfile(
            Path(f"data/weeks/{_REVIEW_WEEK}/run.json"),
            root / f"data/weeks/{_REVIEW_WEEK}/run.json",
        )
    monkeypatch.chdir(root)
    assert main(_UPDATE) == 2
    pending = json.loads(Path(f".local/jobs/pending/{_REVIEW_WEEK}.json").read_bytes())
    (candidate,) = pending["paper_candidates"]
    assert candidate["target_id"] == "arxiv:2501.00001"
    (task,) = pending["artifacts"]
    assert task["inputs"]["shortlist_sha256"] != json.loads(legacy)["shortlist_sha256"]
    before = _publication_files(root)
    path.write_bytes(legacy)
    if completed_before:
        guide = root / ".local/jobs/analysis" / _REVIEW_SLUG / "study-guide.json"
        saved = guide.read_bytes()
        guide.unlink()
        assert main(_UPDATE) == 2
        guide.write_bytes(saved)
    assert main(_UPDATE) == 1
    assert "현재 shortlist와 일치하지 않습니다" in capsys.readouterr().err
    assert _publication_files(root) == before


@pytest.mark.parametrize("args", [_UPDATE, _RESUME], ids=["update", "legacy-cli"])
def test_new_completed_week_rejects_stale_shortlist(tmp_path, monkeypatch, capsys, args):
    root = _workspace(tmp_path / "workspace")
    _review_news(root, empty=True)
    monkeypatch.chdir(root)
    path = Path(f".local/jobs/analysis/weeks/{_REVIEW_WEEK}/research-relations.json")
    path.unlink()
    assert main(args) == 0
    run = Path(f"data/weeks/{_REVIEW_WEEK}/run.json")
    assert json.loads(run.read_bytes())["relation_keys"] == []
    assert main(args) == 0

    _prior_card(root)
    before = _publication_files(root)
    prior_run = run.read_bytes()
    prior_artifact = (run.parent / path.name).read_bytes()
    path.write_bytes(prior_artifact)
    assert main(args) == 1
    assert "현재 shortlist와 일치하지 않습니다" in capsys.readouterr().err
    assert _publication_files(root) == before
    assert run.read_bytes() == prior_run
    assert path.read_bytes() == prior_artifact

    path.unlink()
    assert main(args) == 2
    pending = json.loads(Path(f".local/jobs/pending/{_REVIEW_WEEK}.json").read_bytes())
    (candidate,) = pending["paper_candidates"]
    assert candidate["target_id"] == "arxiv:2501.00001"
    (task,) = pending["artifacts"]
    assert task["inputs"]["shortlist_sha256"] != json.loads(prior_artifact)["shortlist_sha256"]


@pytest.mark.parametrize("args", [_UPDATE, _RESUME], ids=["update", "legacy-cli"])
def test_relation_response_leaves_only_synthesis_pending(tmp_path, monkeypatch, capsys, args):
    root = _workspace(tmp_path / "workspace")
    _review_news(root, empty=True)
    _prior_card(root)
    monkeypatch.chdir(root)
    week = Path(f".local/jobs/analysis/weeks/{_REVIEW_WEEK}")
    relation_path = week / "research-relations.json"
    synthesis_path = week / "weekly-synthesis.json"
    relation = json.loads(relation_path.read_bytes())
    synthesis = json.loads(synthesis_path.read_bytes())
    relation_path.unlink()
    synthesis_path.unlink()

    assert main(args) == 2
    pending_path = Path(f".local/jobs/pending/{_REVIEW_WEEK}.json")
    issued = json.loads(pending_path.read_bytes())
    (task,) = issued["artifacts"]
    assert task["artifact_type"] == "research_relations"
    relation.update(task["inputs"])
    _write_json(relation_path, relation)
    relation_bytes = relation_path.read_bytes()

    assert main(args) == 2
    (task,) = json.loads(pending_path.read_bytes())["artifacts"]
    assert task["artifact_type"] == "weekly_synthesis"
    synthesis.update(task["inputs"])
    _write_json(synthesis_path, synthesis)

    analysis_path = Path(".local/jobs/analysis") / _REVIEW_SLUG / "section-analyses.json"
    analysis_bytes = analysis_path.read_bytes()
    analysis_path.unlink()
    assert main(args) == 2
    (task,) = json.loads(pending_path.read_bytes())["artifacts"]
    assert task["artifact_type"] == "section_analysis"
    analysis_path.write_bytes(analysis_bytes)

    # A replacement response still has to match the issued shortlist.
    (card_path,) = Path("data/papers").glob("arxiv-2501.00001-*/card.json")
    card_bytes = card_path.read_bytes()
    card_path.unlink()
    _write_json(relation_path, {**relation, "shortlist_sha256": hashlib.sha256(b"[]").hexdigest()})
    assert main(args) == 1
    assert "현재 shortlist와 일치하지 않습니다" in capsys.readouterr().err
    card_path.write_bytes(card_bytes)
    relation_path.write_bytes(relation_bytes)

    assert main(args) == 0
    assert relation_path.read_bytes() == relation_bytes
    assert not pending_path.exists()


@pytest.mark.parametrize("legacy_pending", [False, True])
def test_legacy_relation_work_remains_readable(tmp_path, monkeypatch, capsys, legacy_pending):
    root = _workspace(tmp_path / "workspace")
    _prior_card(root)
    week = root / f".local/jobs/analysis/weeks/{_REVIEW_WEEK}"
    if legacy_pending:
        _write_json(
            root / f".local/jobs/pending/{_REVIEW_WEEK}.json",
            {
                "reference_week": _REVIEW_WEEK,
                "artifacts": [
                    {
                        "artifact_type": "research_relations",
                        "artifact_path": str(week.relative_to(root) / "research-relations.json"),
                        "prompt_version": "codex-local-phase5-v1",
                        "schema_version": "research-relations-v1",
                        "status": "missing",
                    }
                ],
            },
        )
    else:
        (root / f"data/weeks/{_REVIEW_WEEK}").mkdir(parents=True)
        shutil.copyfile(
            Path(f"data/weeks/{_REVIEW_WEEK}/run.json"),
            root / f"data/weeks/{_REVIEW_WEEK}/run.json",
        )
    monkeypatch.chdir(root)
    assert main(_RESUME) == 0
    assert main(_RESUME) == 0
    run_path = Path(f"data/weeks/{_REVIEW_WEEK}/run.json")
    assert json.loads(run_path.read_bytes())["legacy_relation_shortlist"] is True
    path = week / "research-relations.json"
    path.write_bytes(path.read_bytes() + b"\n")
    assert main(_RESUME) == 1
    assert "현재 shortlist와 일치하지 않습니다" in capsys.readouterr().err


@pytest.mark.parametrize("args", [_UPDATE, _RESUME], ids=["update", "legacy-cli"])
@pytest.mark.parametrize("manifest_kind", ["legacy", "legacy-reissued", "current"])
def test_resume_synthesis_only_pending(tmp_path, monkeypatch, capsys, args, manifest_kind):
    root = _workspace(tmp_path / "workspace")
    _review_news(root, empty=True)
    monkeypatch.chdir(root)
    week = Path(f".local/jobs/analysis/weeks/{_REVIEW_WEEK}")
    relation_path = week / "research-relations.json"
    synthesis_path = week / "weekly-synthesis.json"
    synthesis_bytes = synthesis_path.read_bytes()
    synthesis_path.unlink()
    pending_path = Path(f".local/jobs/pending/{_REVIEW_WEEK}.json")

    assert main(args) == 2
    pending = json.loads(pending_path.read_bytes())
    (task,) = pending["artifacts"]
    assert task["artifact_type"] == "weekly_synthesis"
    assert "issued_relation_inputs" not in pending
    legacy_manifest = manifest_kind != "current"
    if legacy_manifest:
        # Main wrote the missing file request without candidate metadata or input hashes.
        for key in ("concept_candidates", "paper_candidates"):
            del pending[key]
        del task["inputs"]
        _write_json(pending_path, pending)

    _prior_card(root)
    relation_bytes = relation_path.read_bytes()
    if manifest_kind == "legacy-reissued":
        assert main(args) == 2
        pending = json.loads(pending_path.read_bytes())
        (task,) = pending["artifacts"]
        assert task["artifact_type"] == "weekly_synthesis"
        assert task["inputs"]["input_sha256"] == json.loads(synthesis_bytes)["input_sha256"]
        assert pending["issued_relation_inputs"] == {}

    synthesis_path.write_bytes(synthesis_bytes)
    capsys.readouterr()
    if legacy_manifest:
        assert main(args) == 0
        assert "5건을 처리했습니다." in capsys.readouterr().out
        assert not pending_path.exists()
        run = json.loads(Path(f"data/weeks/{_REVIEW_WEEK}/run.json").read_bytes())
        assert run["processed_count"] == 5
        assert run["legacy_relation_shortlist"] is True
    else:
        before = _publication_files(root)
        assert main(args) == 1
        assert "현재 shortlist와 일치하지 않습니다" in capsys.readouterr().err
        assert _publication_files(root) == before
    assert relation_path.read_bytes() == relation_bytes


def test_topic_update_links_paper_and_news_across_weeks(tmp_path, monkeypatch):
    root = _workspace(tmp_path)
    _review_news(root)
    monkeypatch.chdir(root)
    before = json.loads(Path("data/topics.json").read_bytes())["topics"]
    previous = "wiki/weeks/2026-W34/papers/old.html"
    (root / previous).parent.mkdir(parents=True)
    (root / previous).write_text("이전 주차의 선호 연구")
    _write_json(
        root / "data/papers/old/card.json",
        {"stable_id": "old", "title": "선호 연구", "html_path": previous},
    )
    path = Path("data/relations.json")
    relations = json.loads(path.read_bytes())
    relations["relations"].append(
        {
            "source_id": "old",
            "target_id": "preferentist-value-alignment",
            "target_kind": "concept",
            "relation_type": "related_background",
            "generation_method": "model_background",
            "evidence": "이전 연구의 선호 해석",
            "confidence": 0.5,
            "verification_status": "suggested",
        }
    )
    _write_json(path, relations)
    news = Path(f".local/jobs/analysis/weeks/{_REVIEW_WEEK}/news.json")
    bulletin = json.loads(news.read_bytes())
    proposal = bulletin["items"][0]["concepts"][0]
    proposal["tags"] = ["AGENTS", "agent", "선호도"]
    proposal["content"]["overview_ko"] = "에이전트가 응답 사이의 선호를 기록한다."
    _write_json(news, bulletin)
    assert main(_UPDATE) == 0
    assert json.loads(Path("data/topics.json").read_bytes())["topics"] == before
    graph = json.loads(Path("wiki/graph.json").read_bytes())
    linked = graph["nodes"]["topic:preferences"]["materials"]
    assert {"paper:old", "paper:arxiv:2608.10327", "concept:typed-decision"} <= set(linked)
    assert any(key.startswith("news:") for key in linked)
    assert "topic:agents" not in graph["nodes"]
    assert (
        sum(
            e["source"] == "concept:typed-decision" and e["target"] == "topic:agent"
            for e in graph["edges"]
        )
        == 1
    )
    home = Path("index.html").read_text()
    assert "선호도" in home and "#node-topic%3Apreferences" in home
    assert previous in Path("wiki/research-map.html").read_text()


def test_topic_keeps_reviewed_evidence_after_paper_edit(tmp_path, monkeypatch):
    root = _workspace(tmp_path)
    _review_news(root, empty=True)
    monkeypatch.chdir(root)
    paper = Path(".local/jobs/analysis/arxiv-2608.10327-18ecc58e08/concept-enrichment.json")
    artifact = json.loads(paper.read_bytes())
    content = artifact["concepts"][0]["content"]
    original = content["formula_or_procedure_ko"]
    content["formula_or_procedure_ko"] = "두 응답의 순서를 바꿔 위치 편향을 측정한다."
    _write_json(paper, artifact)
    for args in (_UPDATE, _UPDATE, ["build"]):
        assert main(args) == 0
        graph = json.loads(Path("wiki/graph.json").read_bytes())
        edge = next(e for e in graph["edges"] if e["target"] == "topic:utility")
        assert edge["sources"][0]["value"] == original


@pytest.mark.parametrize("news_tag", [False, True])
def test_topic_pending_checks_evidence_and_resumes_once(tmp_path, monkeypatch, news_tag):
    root = _workspace(tmp_path)
    _review_news(root, empty=not news_tag)
    monkeypatch.chdir(root)
    if news_tag:
        path = Path(f".local/jobs/analysis/weeks/{_REVIEW_WEEK}/news.json")
        artifact = json.loads(path.read_bytes())
        proposal = artifact["items"][0]["concepts"][0]
        proposal["canonical_name"] = "Preferentist value alignment"
        proposal["content"]["overview_ko"] = "뉴스에서 선택한 답을 선호 최적화에 사용한다."
        concepts = Path("data/concepts.json")
        data = json.loads(concepts.read_bytes())
        human = next(c for c in data["concepts"] if c["name"] == proposal["canonical_name"])
        human["creation_method"] = "human"
        human["content"]["overview_ko"] = "사람이 작성한 설명"
        _write_json(concepts, data)
    else:
        path = Path(".local/jobs/analysis/arxiv-2608.10327-18ecc58e08/concept-enrichment.json")
        artifact = json.loads(path.read_bytes())
        proposal = artifact["concepts"][0]
    proposal.setdefault("tags", []).append("preference optimization")
    _write_json(path, artifact)
    before = _publication_files(root)
    assert main(_UPDATE) == 2
    manifest = json.loads(Path(f".local/jobs/pending/{_REVIEW_WEEK}.json").read_bytes())
    (task,) = manifest["artifacts"]
    assert task["artifact_type"] == "topics" and not manifest["concept_candidates"]
    (question,) = json.loads(task["inputs"]["questions"])
    assert question["tag"] == "preference optimization"
    assert "preferences" in question["linked"]
    assert question["overview"] == proposal["content"]["overview_ko"]
    response = Path(task["artifact_path"])
    decision = {
        "concept": question["concept"],
        "tag": question["tag"],
        "topic": "preference-optimization",
        "reason": "선택에서 얻은 선호가 최적화의 목표가 된다.",
        "excerpt": "없는 근거",
    }
    answer = {
        "input_sha256": task["inputs"]["input_sha256"],
        "new_topics": {
            "preference-optimization": {
                "name": "Preference Optimization",
                "ko": "선호 최적화",
                "aliases": [],
                "definition": "사람이 선호한 결과를 더 자주 내도록 학습하는 방법이다.",
                "simple": "더 좋다고 고른 답을 학습 신호로 쓴다.",
                "importance": "선택을 모델의 목표로 옮길 수 있다.",
                "example": "두 답을 보여 주고 고른 쪽의 순위를 높인다.",
            }
        },
        "decisions": [decision],
    }
    _write_json(response, answer)
    assert main(_UPDATE) == 1 and _publication_files(root) == before
    decision["excerpt"] = question["overview"]
    relation = {
        "source": decision["topic"],
        "target": "missing",
        "kind": "related_to",
        "reason": "선호를 학습 목표로 쓴다.",
        "concept": decision["concept"],
    }
    answer["relations"] = [relation]
    _write_json(response, answer)
    assert main(_UPDATE) == 1 and _publication_files(root) == before
    relation["target"] = "preferences"
    answer["relations"].append(
        {
            "concept": "continual-harness",
            "source": "agent",
            "target": "memory",
            "kind": "narrower_than",
            "reason": "검토 요청과 무관한 관계",
        }
    )
    _write_json(response, answer)
    assert main(_UPDATE) == 1 and _publication_files(root) == before
    answer["relations"].pop()
    aliases = answer["new_topics"][decision["topic"]]["aliases"]
    for alias in ("agents", "  AGentS  "):
        aliases.append(alias)
        _write_json(response, answer)
        assert main(_UPDATE) == 1 and _publication_files(root) == before
        aliases.clear()
    if news_tag:
        decision["excerpt"] = "선택한 답을 선호 최적화에 사용한다."
        _write_json(response, answer)
        proposal["content"]["overview_ko"] += " 다른 문맥이다."
        _write_json(path, artifact)
        assert main(_UPDATE) == 1 and _publication_files(root) == before
        proposal["content"]["overview_ko"] = question["overview"]
        _write_json(path, artifact)
    _write_json(response, answer)
    assert main(["update", "--no-open"]) == 0
    saved = [
        Path(p)
        for p in ("data/topics.json", "wiki/graph.json", "index.html", "wiki/research-map.html")
    ]
    published = [p.read_bytes() for p in saved]
    assert all("선호 최적화" in data.decode() for data in published)
    assert decision["reason"] in saved[1].read_text()
    graph = json.loads(saved[1].read_bytes())
    for reason in (decision["reason"], relation["reason"]):
        edge = next(e for e in graph["edges"] if e["reason"] == reason)
        assert any(
            s["record"] == question["record"] and s["value"] == decision["excerpt"]
            for s in edge["sources"]
        )
    if news_tag:
        assert question["record"].startswith("news:")
        assert "사람이 작성한 설명" in concepts.read_text()
    assert main(_UPDATE) == 0
    assert [p.read_bytes() for p in saved] == published
    assert main(["build"]) == 0
    assert saved[1].read_bytes() == published[1]


def test_news_concept_is_in_first_update_and_offline_cover(tmp_path, monkeypatch):
    root = _workspace(tmp_path / "workspace")
    _review_news(root)
    monkeypatch.chdir(root)
    assert main(_UPDATE) == 0
    cover = Path(f"wiki/weeks/{_REVIEW_WEEK}/index.html")
    first = cover.read_bytes()
    assert b"../../concepts/typed-decision.html" in first
    clean = tmp_path / "offline"
    for folder in ("config", "data", "src/paper_review/rendering/templates"):
        shutil.copytree(root / folder, clean / folder)
    monkeypatch.chdir(clean)
    assert main(["build"]) == 0
    assert cover.read_bytes() == first
    monkeypatch.chdir(root)
    assert main(_UPDATE) == 0
    assert cover.read_bytes() == first


@pytest.mark.parametrize("archived_ownership", [False, True])
def test_weekly_withdrawal_keeps_other_relations(tmp_path, monkeypatch, archived_ownership):
    from paper_review.models import PaperCard, ResearchRelationsArtifact
    from paper_review.weekly_pipeline import weekly_synthesis_input_sha256

    root = _workspace(tmp_path / "workspace")
    _review_news(root, empty=True)
    _prior_card(root)
    week = root / f".local/jobs/analysis/weeks/{_REVIEW_WEEK}"
    path = week / "research-relations.json"
    relation_artifact = json.loads(path.read_bytes())
    path.unlink()
    monkeypatch.chdir(root)
    assert main(_UPDATE) == 2
    pending = json.loads(Path(f".local/jobs/pending/{_REVIEW_WEEK}.json").read_bytes())
    (task,) = pending["artifacts"]
    relation_artifact.update(task["inputs"])
    relation = {
        "source_id": "arxiv:2608.09888",
        "target_id": "arxiv:2501.00001",
        "relation_type": "contradicts",
        "generation_method": "codex_inferred",
        "evidence": "fixture 관계 판단",
        "confidence": 0.8,
        "verification_status": "suggested",
    }
    catalog = Path("data/relations.json")
    body = json.loads(catalog.read_bytes())
    other = {**relation, "source_id": "arxiv:2501.00001", "target_id": "arxiv:2608.23552"}
    body["relations"].append(other)
    _write_json(catalog, body)

    def publish(relations):
        payload = {**relation_artifact, "relations": relations}
        _write_json(path, payload)
        synthesis = week / "weekly-synthesis.json"
        data = json.loads(synthesis.read_bytes())
        hashes = {}
        cards = {}
        for item in data["papers"]:
            stable_id = item["stable_id"]
            card_path = next(Path("data/papers").glob(stable_id.replace(":", "-") + "-*/card.json"))
            analysis_path = (
                Path(".local/jobs/analysis") / card_path.parent.name / "paper-analysis.json"
            )
            hashes[stable_id] = hashlib.sha256(analysis_path.read_bytes()).hexdigest()
            cards[stable_id] = PaperCard.model_validate_json(card_path.read_bytes())
        data["input_sha256"] = weekly_synthesis_input_sha256(
            hashes, cards, ResearchRelationsArtifact.model_validate(payload)
        )
        _write_json(synthesis, data)
        assert main(_UPDATE) == 0

    def published(path, item):
        data = json.loads(path.read_bytes())
        if "edges" in data:
            return any(
                edge["source"] == "paper:" + item["source_id"]
                and edge["target"] == "paper:" + item["target_id"]
                and edge["relation_type"] == item["relation_type"]
                for edge in data["edges"]
            )
        return any(
            all(row[key] == value for key, value in item.items()) for row in data["relations"]
        )

    graph = Path("wiki/graph.json")
    publish([relation])
    assert all(published(file, relation) and published(file, other) for file in (graph, catalog))
    if archived_ownership:
        run = Path(f"data/weeks/{_REVIEW_WEEK}/run.json")
        older_record = json.loads(run.read_bytes())
        del older_record["relation_keys"]
        _write_json(run, older_record)
        pin_edit(root, root / run)
    publish([])
    assert all(
        not published(file, relation) and published(file, other) for file in (graph, catalog)
    )


@pytest.mark.parametrize("bundled", [False, True])
@pytest.mark.parametrize("field, bad", [("section_order", 99999), ("section_title", "없는 제목")])
def test_batch_summary_must_match_source(tmp_path, monkeypatch, capsys, bundled, field, bad):
    root = _workspace(tmp_path / "workspace")
    directory = root / ".local/jobs/analysis" / _REVIEW_SLUG
    sections = directory / "section-analyses.json"
    payload = json.loads(sections.read_bytes())
    payload["items"][0]["section_summaries"][0][field] = bad
    _write_json(sections, payload)
    if bundled:
        files = {
            path.stem: json.loads(path.read_bytes())
            for path in (
                sections,
                directory / "paper-analysis.json",
                directory / "paper-card-input.json",
                directory / "concept-enrichment.json",
            )
        }
        card = files["paper-card-input"]
        source = root / ".local/sources" / _REVIEW_SLUG / "document.json"
        _write_json(
            root / f".local/jobs/inputs/{_REVIEW_WEEK}/{_REVIEW_SLUG}.json",
            {
                "schema_version": "weekly-paper-v1",
                "stable_id": card["stable_id"],
                "document_sha256": json.loads(source.read_bytes())["source_sha256"],
                "sections": files["section-analyses"],
                "analysis": files["paper-analysis"],
                "concepts": files["concept-enrichment"]["concepts"],
                "card": {
                    key: value
                    for key, value in card.items()
                    if key not in {"schema_version", "analysis_sha256", "stable_id"}
                },
            },
        )
        for name in files:
            (directory / f"{name}.json").unlink()
    _review_news(root, empty=True)
    before = _publication_files(root)
    monkeypatch.chdir(root)
    assert main(_UPDATE) == 1
    assert "섹션" in capsys.readouterr().err
    assert _publication_files(root) == before


@pytest.mark.parametrize("fault", ["missing.html", "missing-anchor", "omitted", "forward"])
def test_broken_news_concept_link_preserves_publication(tmp_path, monkeypatch, capsys, fault):
    root = _workspace(tmp_path / "workspace")
    _review_news(root)
    monkeypatch.chdir(root)
    assert main(_UPDATE) == 0
    before = _publication_files(root)
    templates = root / "src/paper_review/rendering/templates"
    if fault == "forward":
        template = templates / "news.html"
        template.write_text(template.read_text().replace('href="../concepts/{{ slug }}.html"', ""))
    else:
        template = templates / "wiki_concept.html"
        href = 'href="../{{ record.html_path.removeprefix("wiki/") }}"'
        replacement = {
            "missing.html": 'href="../../wiki/news/missing.html"',
            "missing-anchor": 'href="../../wiki/news/2026-W35.html#missing"',
            "omitted": "",
        }[fault]
        template.write_text(template.read_text().replace(href, replacement))
    assert main(_UPDATE) == 1
    assert "뉴스·개념 링크" in capsys.readouterr().err
    assert _publication_files(root) == before


def test_legacy_collection_runs_with_new_limits_but_resume_reuses_cache(tmp_path, monkeypatch):
    root = _workspace(tmp_path / "workspace")
    _review_news(root, empty=True)
    calls = []

    def extract(root, settings, week, limit, window_weeks):
        calls.append((week, limit, window_weeks))

    monkeypatch.setattr("paper_review.weekly_pipeline.run_extraction", extract)
    monkeypatch.chdir(root)
    assert main([*_LEGACY, "--limit", "1", "--window-weeks", "3"]) == 1
    assert calls == [(_REVIEW_WEEK, 1, 3)]
    assert main([*_LEGACY, "--limit", "5"]) == 0
    assert calls == [(_REVIEW_WEEK, 1, 3), (_REVIEW_WEEK, 5, 4)]
    assert main(_RESUME) == 0
    assert main(_UPDATE) == 0
    assert len(calls) == 2


@pytest.mark.parametrize("direction", ["forward", "reverse", "both"])
def test_weekly_pending_keeps_directed_citation_once(tmp_path, monkeypatch, direction):
    import paper_review.weekly_pipeline as weekly
    from paper_review.models import PaperCard

    root = _workspace(tmp_path / "workspace")
    _review_news(root, empty=True)
    (root / f".local/jobs/analysis/weeks/{_REVIEW_WEEK}/research-relations.json").unlink()
    original = weekly.prepare_paper
    stable_ids = sorted(
        item["document"]["stable_id"]
        for item in json.loads((root / f".local/jobs/extraction/{_REVIEW_WEEK}.json").read_bytes())[
            "successful"
        ]
    )
    lower, higher = stable_ids[:2]
    source, target = (higher, lower) if direction == "reverse" else (lower, higher)

    def prepare(root, settings, week, extracted, catalogs, now, *, analysis_path):
        result = original(
            root, settings, week, extracted, catalogs, now, analysis_path=analysis_path
        )
        key = extracted.document.stable_id
        refs = (
            [target] if key == source else [source] if direction == "both" and key == target else []
        )
        catalogs.cards[key] = PaperCard(
            stable_id=key,
            title=key,
            arxiv_id=key.split(":")[1],
            referenced_arxiv_ids=[ref.split(":")[1] for ref in refs],
        )
        return result

    monkeypatch.setattr(weekly, "prepare_paper", prepare)
    monkeypatch.chdir(root)
    assert main(_UPDATE) == 2
    pending = json.loads(Path(f".local/jobs/pending/{_REVIEW_WEEK}.json").read_bytes())
    (candidate,) = pending["paper_candidates"]
    assert (candidate["source_id"], candidate["target_id"]) == (source, target)
    assert candidate["reasons"] == ["citation"]
    (task,) = pending["artifacts"]
    assert task["artifact_type"] == "research_relations"
