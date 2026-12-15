import hashlib
import json
import shutil
from collections import defaultdict
from pathlib import Path

import pytest
from archive_workspace import pin_edit

from paper_review.config import AppSettings, PathSettings
from paper_review.models import ConceptsCatalog, PaperCard, StudyGuide
from paper_review.news_models import NewsArtifact, load_news
from paper_review.news_pipeline import run_news, validate_news
from paper_review.rendering.refresh import refresh_html
from paper_review.storage.archive import verify_data
from paper_review.storage.json_store import load_model
from paper_review.wiki_pipeline import WikiPipelineError


def test_published_news_matches_archived_sources() -> None:
    """Validate the archived bulletins, their catalog entries and their cited source bytes."""
    root = Path.cwd()
    settings = AppSettings(paths=PathSettings(analysis_artifacts=Path("data")))
    paper_ids = {load_model(root / p, PaperCard).stable_id for p in verify_data(root).card_paths()}
    by_week = defaultdict(list)
    for record in load_news(root, settings).records:
        by_week[record.week].append(record.item)
    for path in (root / "data/weeks").glob("*/news.json"):
        bulletin = load_model(path, NewsArtifact)
        assert bulletin.reference_week == path.parent.name
        assert all(item in bulletin.items for item in by_week.pop(bulletin.reference_week, []))
        for item in bulletin.items:
            for citation in item.sources:
                if citation.snapshot_path.startswith("analysis/news/"):
                    citation.snapshot_path = "data/" + citation.snapshot_path.removeprefix(
                        "analysis/"
                    )
        validate_news(root, settings, bulletin, paper_ids=paper_ids)
    assert not by_week, f"Missing archived news weeks: {sorted(by_week)}"


def workspace(root: Path) -> dict[str, object]:
    shutil.copytree(
        Path("src/paper_review/rendering/templates"), root / "src/paper_review/rendering/templates"
    )
    (root / "data/papers").mkdir(parents=True)
    (root / "data/concepts.json").write_text('{"concepts": []}')
    (root / "data/relations.json").write_text('{"relations": []}')
    (root / "data/processed_items.json").write_text('{"items": []}')
    return news_input(root)


def news_input(root: Path) -> dict[str, object]:
    """Prepare a synthetic announcement and its cited source inside an existing workspace."""
    snapshot = root / ".local/jobs/analysis/news/sources/example.txt"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text("This system returns typed decisions with confidence scores.")
    block = {
        "title": "출력 형식과 판단의 정확성",
        "body_ko": (
            "출력 형식을 제한하면 프로그램이 결과를 읽기 쉬워집니다. "
            "하지만 정해진 선택지 중 잘못된 선택을 할 수 있으므로 형식 보장과 "
            "내용의 정확성을 구분해야 합니다. 실제 사용에서는 검증과 오류 처리도 필요합니다."
        ),
        "provenance": "official_claim",
        "evidence": [{"source_id": "official", "excerpt": snapshot.read_text()}],
    }
    content = {
        key: "개념의 배경과 예시를 설명합니다."
        for key in (
            "overview_ko",
            "why_needed_ko",
            "core_idea_ko",
            "formula_or_procedure_ko",
            "example_ko",
            "uncertainty_ko",
        )
    }
    return {
        "reference_week": "2026-W38",
        "search_summary_ko": "테스트용 조사",
        "items": [
            {
                "event_key": "example-v1-launch",
                "title": "Example <script>alert(1)</script>",
                "announcement_url": "https://example.org/launch?utm_source=test",
                "published_date": "2026-09-15",
                "label": "noteworthy",
                "selection_reason_ko": "공식 기술 자료로 확인한 학습 가치",
                "sources": [
                    {
                        "id": "official",
                        "title": "공식 발표",
                        "url": "https://example.org/launch",
                        "kind": "official",
                        "retrieved_at": "2026-09-24T00:00:00Z",
                        "snapshot_path": str(snapshot.relative_to(root)),
                        "sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
                    }
                ],
                "sections": [
                    {"key": key, "title": key, "blocks": [block]}
                    for key in (
                        "announcement",
                        "background",
                        "mechanism",
                        "comparison",
                        "evaluation",
                        "applications",
                        "limitations",
                        "interpretation",
                    )
                ],
                "concepts": [
                    {
                        "canonical_name": "Typed decision",
                        "aliases": ["형식 있는 판단"],
                        "content": content,
                        "explanation": block,
                    }
                ],
            }
        ],
    }


def save(root: Path, payload: dict[str, object]) -> None:
    path = root / ".local/jobs/analysis/weeks" / str(payload["reference_week"]) / "news.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False))


def hashes(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for folder in ("data", "wiki")
        for p in (root / folder).rglob("*")
        if p.is_file()
    }


def test_migration_archives_referenced_markdown_snapshot(tmp_path: Path) -> None:
    payload = workspace(tmp_path)
    snapshot = Path(".local/jobs/analysis/news/sources/example.md")
    (tmp_path / snapshot.with_suffix(".txt")).rename(tmp_path / snapshot)
    artifact = NewsArtifact.model_validate(payload)
    artifact.items[0].sources[0].snapshot_path = str(snapshot)
    save(tmp_path, artifact.model_dump(mode="json"))
    settings = AppSettings()
    run_news(tmp_path, settings, artifact.reference_week)
    (tmp_path / settings.paths.processed_items).write_text('{"items": []}')
    manifest = verify_data(tmp_path)
    name = snapshot.relative_to(".local/jobs/analysis")
    assert manifest.files[str(name)] == artifact.items[0].sources[0].sha256
    assert (tmp_path / "data" / name).read_bytes() == (tmp_path / snapshot).read_bytes()
    clean = tmp_path / "clean"
    shutil.copytree(tmp_path / "data", clean / "data")
    shutil.copytree(tmp_path / settings.paths.templates, clean / settings.paths.templates)
    refresh_html(clean, settings)
    graph = json.loads((clean / "wiki/graph.json").read_bytes())
    (edge,) = [e for e in graph["edges"] if e["relation_type"] == "discusses"]
    source = edge["sources"][0]
    assert (clean / source["snapshot"]).read_text() == source["value"]


@pytest.mark.parametrize("empty", [False, True])
def test_migration_restores_missing_news_page(tmp_path: Path, empty: bool) -> None:
    payload = workspace(tmp_path)
    if empty:
        payload["items"] = []
    save(tmp_path, payload)
    settings = AppSettings()
    report = run_news(tmp_path, settings, "2026-W38")
    expected_page = report.read_bytes()
    expected_home = (tmp_path / "index.html").read_bytes()
    report.unlink()
    if not empty:
        (tmp_path / ".local/jobs/analysis/weeks/2026-W38/news.json").unlink()
    (tmp_path / settings.paths.processed_items).write_text('{"items": []}')
    verify_data(tmp_path)
    refresh_html(tmp_path, settings)
    assert report.read_bytes() == expected_page
    assert (tmp_path / "index.html").read_bytes() == expected_home


@pytest.mark.parametrize("reference", [None, "pending", "guide"])
def test_news_accumulates_idempotently_and_preserves_human_prose(
    tmp_path: Path, reference: str | None
) -> None:
    payload = workspace(tmp_path)
    save(tmp_path, payload)
    settings = AppSettings()
    original = (tmp_path / "data/concepts.json").read_bytes()
    report = run_news(tmp_path, settings, "2026-W38")
    snapshot = tmp_path / "data/snapshots" / f"{hashlib.sha256(original).hexdigest()}.json"
    assert not snapshot.exists()
    assert "&lt;script&gt;" in report.read_text()
    home = (tmp_path / "index.html").read_text()
    assert load_news(tmp_path, settings).records[0].html_path in home
    assert "wiki/concepts/typed-decision.html" in home
    assert "Example &lt;script&gt;" in home
    graph = json.loads((tmp_path / "wiki/graph.json").read_bytes())
    (edge,) = [e for e in graph["edges"] if e["relation_type"] == "discusses"]
    assert edge["target"] == "concept:typed-decision"
    assert edge["sources"][0]["value"] == (tmp_path / edge["sources"][0]["snapshot"]).read_text()
    first = hashes(tmp_path)
    run_news(tmp_path, settings, "2026-W38")
    assert hashes(tmp_path) == first
    concept_path = tmp_path / "data/concepts.json"
    catalog = load_model(concept_path, ConceptsCatalog)
    catalog.concepts[0].creation_method = "human"
    catalog.concepts[0].content.overview_ko = "사람이 작성한 설명"  # type: ignore[union-attr]
    concept_path.write_text(catalog.model_dump_json())
    pin_edit(tmp_path, concept_path)
    next_week = json.loads(json.dumps(payload))
    next_week["reference_week"] = "2026-W39"
    next_week["items"][0]["event_key"] = "example-v2-launch"
    next_week["items"][0]["announcement_url"] = "https://example.org/v2"
    next_week["items"][0]["sources"][0]["url"] = "https://example.org/v2"
    save(tmp_path, next_week)
    previous = concept_path.read_bytes()
    previous_sha = hashlib.sha256(previous).hexdigest()
    if reference == "pending":
        pending = tmp_path / ".local/jobs/pending/2026-W39.json"
        pending.parent.mkdir(parents=True)
        pending.write_text(
            json.dumps(
                {
                    "reference_week": "2026-W39",
                    "artifacts": [
                        {
                            "artifact_type": "study_guide",
                            "artifact_path": ".local/jobs/analysis/paper/study-guide.json",
                            "prompt_version": "test-v1",
                            "schema_version": "test-v1",
                            "status": "missing",
                            "inputs": {"concept_catalog_sha256": previous_sha},
                        }
                    ],
                }
            )
        )
    elif reference == "guide":
        public_guide = Path("data/papers/arxiv-2608.09888-f0c77a8a0f/study-guide.json")
        guide = load_model(public_guide, StudyGuide)
        guide.concept_catalog_sha256 = previous_sha
        target = tmp_path / ".local/jobs/analysis/paper/study-guide.json"
        target.parent.mkdir(parents=True)
        target.write_text(guide.model_dump_json())
    run_news(tmp_path, settings, "2026-W39")
    assert concept_path.read_bytes() != previous
    previous_snapshot = snapshot.parent / f"{previous_sha}.json"
    if reference:
        assert previous_snapshot.read_bytes() == previous
    else:
        assert not previous_snapshot.exists()
    assert len(load_news(tmp_path, settings).records) == 2
    updated = load_model(concept_path, ConceptsCatalog)
    assert len(updated.concepts) == 1
    assert updated.concepts[0].content.overview_ko == "사람이 작성한 설명"  # type: ignore[union-attr]
    html = (tmp_path / "wiki/concepts/typed-decision.html").read_text()
    assert "2026-W38.html#" in html and "2026-W39.html#" in html
    duplicate = json.loads(json.dumps(payload))
    duplicate["reference_week"] = "2026-W40"
    save(tmp_path, duplicate)
    run_news(tmp_path, settings, "2026-W40")
    assert len(load_news(tmp_path, settings).records) == 2


@pytest.mark.parametrize("fault", ["sha", "excerpt", "unsafe_url", "outside", "attribution", "hot"])
def test_invalid_news_does_not_commit(tmp_path: Path, fault: str) -> None:
    payload = workspace(tmp_path)
    data = json.loads(json.dumps(payload))
    item = data["items"][0]
    if fault == "sha":
        item["sources"][0]["sha256"] = "0" * 64
    elif fault == "excerpt":
        item["sections"][0]["blocks"][0]["evidence"][0]["excerpt"] = "not present in source"
    elif fault == "unsafe_url":
        item["sources"][0]["url"] = "javascript:alert(1)"
    elif fault == "outside":
        item["sources"][0]["snapshot_path"] = "../outside.txt"
    elif fault == "attribution":
        item["sections"][0]["blocks"][0]["provenance"] = "independent_evaluation"
    else:
        item["label"] = "hot"
    save(tmp_path, data)
    before = hashes(tmp_path)
    with pytest.raises((ValueError, RuntimeError)):
        run_news(tmp_path, AppSettings(), "2026-W38")
    assert hashes(tmp_path) == before


def test_empty_news_and_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = workspace(tmp_path)
    save(tmp_path, payload)
    before = hashes(tmp_path)
    import paper_review.news_pipeline as pipeline
    from paper_review.wiki_pipeline import commit_staged

    def fail_commit(stage: Path, root: Path, files: list[Path]) -> None:
        import os

        calls = 0

        def replace(source: Path, target: Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected failure")
            os.replace(source, target)

        commit_staged(stage, root, files, replace=replace)

    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "commit_staged", fail_commit)
        with pytest.raises(WikiPipelineError):
            run_news(tmp_path, AppSettings(), "2026-W38")
    assert hashes(tmp_path) == before
    payload["items"] = []
    save(tmp_path, payload)
    report = run_news(tmp_path, AppSettings(), "2026-W38")
    assert "선정할 새로운 기술 동향이 없습니다" in report.read_text()
    assert not load_news(tmp_path, AppSettings()).records
    assert NewsArtifact.model_json_schema()["additionalProperties"] is False


def legacy_news(root: Path) -> None:
    """Exercise the historical scanner with a pre-transition news layout."""
    mappings = {
        ".local/jobs/analysis": "analysis",
        "data": "catalog",
        "wiki/concepts": "knowledge/concepts",
        "wiki/news": "reports/news",
    }
    for current, old in mappings.items():
        directory = root / current
        if directory.is_dir():
            shutil.copytree(directory, root / old, dirs_exist_ok=True)
    for folder in ("catalog", "analysis", "knowledge", "reports"):
        for path in (root / folder).rglob("*"):
            if path.suffix not in (".json", ".html"):
                continue
            text = path.read_text()
            for current, old in {**mappings, "data/news/": "analysis/news/"}.items():
                text = text.replace(current + "/", old + "/")
            path.write_text(text.replace("catalog/news/sources/", "analysis/news/sources/"))
    for artifact in (root / "analysis/weeks").glob("*/news.json"):
        run = root / "runs/news" / f"{artifact.parent.name}.json"
        run.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(artifact, run)


def test_preservation_detects_removed_published_news_and_allows_duplicate_skip(
    tmp_path: Path,
) -> None:
    from paper_review.preservation import scan

    payload = workspace(tmp_path)
    save(tmp_path, payload)
    run_news(tmp_path, AppSettings(), "2026-W38")
    payload["reference_week"] = "2026-W39"
    save(tmp_path, payload)
    run_news(tmp_path, AppSettings(), "2026-W39")
    legacy_news(tmp_path)
    assert not scan(tmp_path).issues
    (tmp_path / "catalog/news.json").write_text('{"records": []}')
    issues = scan(tmp_path).issues
    assert any("발행 뉴스 카탈로그 누락: runs/news/2026-W38.json" in issue for issue in issues)
    assert any("발행 뉴스 카탈로그 누락: runs/news/2026-W39.json" in issue for issue in issues)


def test_preservation_checks_news_evidence_despite_unrelated_symlink(tmp_path: Path) -> None:
    from paper_review.preservation import scan

    payload = json.loads(json.dumps(workspace(tmp_path)))
    payload["items"][0]["sections"][0]["blocks"][0]["evidence"][0]["excerpt"] = "absent text"
    save(tmp_path, payload)
    legacy_news(tmp_path)
    issue = "뉴스 근거 또는 참조 오류: analysis/weeks/2026-W38/news.json"
    assert issue in scan(tmp_path).issues
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "safe.html").write_text("safe")
    (reports / "shortcut.html").symlink_to("safe.html")
    issues = scan(tmp_path).issues
    assert "symlink: reports/shortcut.html" in issues
    assert issue in issues


@pytest.mark.parametrize(
    "linked", ["catalog", "catalog/papers", "catalog/papers/linked.json", "source"]
)
def test_preservation_does_not_read_news_symlink_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linked: str
) -> None:
    from paper_review.preservation import scan

    root = tmp_path / "workspace"
    payload = workspace(root)
    save(root, payload)
    legacy_news(root)
    if linked == "source":
        linked = "analysis/news/sources/example.txt"
    path = root / linked
    outside = tmp_path / "outside"
    if path.exists():
        path.rename(outside)
    else:
        outside.write_text("not a paper")
    path.symlink_to(outside, target_is_directory=outside.is_dir())
    read_bytes, read_text = Path.read_bytes, Path.read_text

    def safe_bytes(path: Path) -> bytes:
        assert not path.resolve().is_relative_to(outside)
        return read_bytes(path)

    def safe_text(path: Path, *args: object, **kwargs: object) -> str:
        assert not path.resolve().is_relative_to(outside)
        return read_text(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_bytes", safe_bytes)
    monkeypatch.setattr(Path, "read_text", safe_text)
    assert f"symlink: {linked}" in scan(root).issues
