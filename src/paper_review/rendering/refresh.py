"""Re-render completed local reports after template updates without running analysis."""

import tempfile
from pathlib import Path

from paper_review.config import AppSettings
from paper_review.knowledge.topics import load_topics
from paper_review.models import (
    ConceptsCatalog,
    PaperAnalysisContent,
    PaperCard,
    ProcessedCatalog,
    PublishedWeek,
    RelationsCatalog,
    StudyGuide,
    WeeklySynthesis,
)
from paper_review.news_models import NewsArtifact, load_news
from paper_review.rendering.home import stage_home
from paper_review.rendering.weekly_final import WeeklyFinalRenderer
from paper_review.rendering.wiki import WikiRenderer, display_cards, public_path
from paper_review.resources import templates as template_directory
from paper_review.storage.archive import (
    validate_publication_paths,
    verify_data,
)
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import load_model, resolve_in_workspace
from paper_review.weeks import build_week_window, parse_iso_week
from paper_review.wiki_pipeline import changed_files, commit_staged


def build_home(root: Path, settings: AppSettings) -> None:
    """Rebuild the home from the same archive and canonical URLs as a full build."""
    manifest = resolve_in_workspace(root, Path("data/manifest.json"))
    cards = verify_data(root).card_paths() if manifest.exists() else None
    with tempfile.TemporaryDirectory(dir=root, prefix=".home-stage-") as temp:
        stage = Path(temp)
        stage_home(root, settings, stage, card_paths=cards)
        commit_staged(stage, root, [Path("index.html")])


def refresh_html(root: Path, settings: AppSettings) -> int:
    """Render every verified publication without needing existing HTML or local jobs."""
    manifest = verify_data(root)
    paper_inputs = settings.paths.papers
    week_inputs = Path("data/weeks")
    card_paths = manifest.card_paths()
    processed = load_model(
        resolve_in_workspace(root, settings.paths.processed_items), ProcessedCatalog
    )
    for item in processed.items:
        manifest.require(Path("weeks") / item.processed_week / "publication.json")
        item.report_path = public_path(item.report_path)
    weeks = {
        Path(name).parent.name
        for name in manifest.files
        if Path(name).full_match("weeks/*/publication.json")
    }
    news_weeks = {
        Path(name).parent.name
        for name in manifest.files
        if Path(name).full_match("weeks/*/news.json")
    }
    for week in weeks | news_weeks:
        parse_iso_week(week)
    templates = template_directory(root, settings.paths.templates)
    concepts = load_model(resolve_in_workspace(root, settings.paths.concepts), ConceptsCatalog)
    relations = load_model(resolve_in_workspace(root, settings.paths.relations), RelationsCatalog)
    cards = [load_model(resolve_in_workspace(root, p), PaperCard) for p in card_paths]
    news = load_news(root, settings)
    for record in news.records:
        manifest.require(Path("weeks") / record.week / "news.json")
        record.html_path = public_path(record.html_path)
        for source in record.item.sources:
            path = Path(source.snapshot_path)
            relative = (
                path.relative_to("analysis")
                if path.is_relative_to("analysis/news")
                else path.relative_to("data")
            )
            manifest.require(relative)
            source.snapshot_path = str(Path("data") / relative)
    linked_cards = display_cards(root, settings, cards)
    wiki = Path("wiki")
    with tempfile.TemporaryDirectory(dir=root, prefix=".html-stage-") as temp_name:
        stage = Path(temp_name)
        wiki_renderer = WikiRenderer(templates)
        wiki_renderer.render(
            stage / wiki,
            concepts.concepts,
            relations.relations,
            linked_cards,
            [],
            news=news.records,
            topics=load_topics(root),
        )
        for week in sorted(news_weeks):
            artifact = load_model(
                resolve_in_workspace(root, week_inputs / week / "news.json"),
                NewsArtifact,
            )
            selected = [record for record in news.records if record.week == week]
            selected_keys = {record.item.event_key for record in selected}
            target = stage / "wiki/news" / f"{week}.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                wiki_renderer.environment.get_template("news.html").render(
                    artifact=artifact,
                    records=selected,
                    skipped=[
                        f"{item.title}: 이전 주에 이미 처리됨"
                        for item in artifact.items
                        if item.event_key not in selected_keys
                    ],
                    cards=linked_cards,
                    week_start=build_week_window(week, 1).start,
                    has_weekly=week in weeks,
                ),
                encoding="utf-8",
            )
        by_id = {card.stable_id: card for card in cards}
        for week in sorted(weeks):
            manifest.require(Path("weeks") / week / "weekly-synthesis.json")
            publication = load_model(
                resolve_in_workspace(root, week_inputs / week / "publication.json"), PublishedWeek
            )
            validate_publication_paths(settings.paths.reports, week, publication, processed)
            synthesis = load_model(
                resolve_in_workspace(
                    root,
                    week_inputs / week / "weekly-synthesis.json",
                ),
                WeeklySynthesis,
            )
            analyses: dict[str, PaperAnalysisContent] = {}
            guides: dict[str, StudyGuide] = {}
            for paper in publication.papers:
                identifier = paper.stable_id
                safe_id = stable_path_slug(identifier)
                for name in ("card.json", "paper-analysis.json", "study-guide.json"):
                    manifest.require(Path("papers") / safe_id / name)
                folder = resolve_in_workspace(root, paper_inputs / safe_id)
                analyses[identifier] = load_model(
                    folder / "paper-analysis.json", PaperAnalysisContent
                )
                guides[identifier] = load_model(folder / "study-guide.json", StudyGuide)
            WeeklyFinalRenderer(templates).render(
                stage / settings.paths.reports / week,
                publication,
                analyses,
                by_id,
                guides,
                concepts.concepts,
                relations.relations,
                synthesis,
                news_available=week in news_weeks,
            )
        stage_home(root, settings, stage, card_paths=card_paths, staged_publications_only=True)
        files = sorted(p.relative_to(stage) for p in stage.rglob("*") if p.is_file())
        for relative in files:
            if resolve_in_workspace(root, relative) != root / relative:
                raise ValueError(f"발행 경로에 심볼릭 링크가 있습니다: {relative}")
        commit_staged(stage, root, changed_files(root, stage))
    return len(files)
