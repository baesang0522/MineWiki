"""Re-render completed local reports after template updates without running analysis."""

import tempfile
from pathlib import Path

from paper_review.config import AppSettings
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
from paper_review.rendering.wiki import WikiRenderer, display_cards
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import load_model, resolve_in_workspace
from paper_review.storage.publication import (
    load_published_week,
    validate_publication_paths,
    verify_data,
)
from paper_review.weeks import build_week_window, parse_iso_week
from paper_review.wiki_pipeline import commit_staged


def _archive_settings(settings: AppSettings) -> AppSettings:
    data = Path("data")
    paths = settings.paths.model_copy(
        update={
            "concepts": data / "concepts.json",
            "relations": data / "relations.json",
            "papers": data / "papers",
            "processed_items": data / "processed_items.json",
        }
    )
    return settings.model_copy(update={"paths": paths})


def build_home(root: Path, settings: AppSettings) -> None:
    """Rebuild only the offline home without requiring original analysis artifacts."""
    with tempfile.TemporaryDirectory(dir=root, prefix=".home-stage-") as temp_name:
        stage = Path(temp_name)
        if not resolve_in_workspace(root, settings.paths.concepts).exists():
            manifest = verify_data(root)
            stage_home(root, _archive_settings(settings), stage, card_paths=manifest.card_paths())
        else:
            stage_home(root, settings, stage)
        commit_staged(stage, root, [Path("index.html")])


def refresh_html(root: Path, settings: AppSettings, *, from_data: bool = False) -> int:
    """Update presentation only, preserving original artifacts, catalog and run records."""
    paper_inputs = settings.paths.analysis_artifacts
    week_inputs = paper_inputs / "weeks"
    if not resolve_in_workspace(root, settings.paths.concepts).exists():
        from_data = True
    manifest = None
    if from_data:
        manifest = verify_data(root)
        data = Path("data")
        paper_inputs = data / "papers"
        week_inputs = data / "weeks"
        card_paths = manifest.card_paths()
        settings = _archive_settings(settings)
        processed = load_model(
            resolve_in_workspace(root, settings.paths.processed_items), ProcessedCatalog
        )
        for week in {item.processed_week for item in processed.items}:
            manifest.require(Path("weeks") / week / "publication.json")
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
    else:
        card_paths = sorted(resolve_in_workspace(root, settings.paths.papers).glob("*.json"))
        reports = resolve_in_workspace(root, settings.paths.reports)
        weeks = {p.parent.name for p in reports.glob("????-W??/index.html")}
        news_weeks = {p.stem for p in (reports / "news").glob("????-W??.html")}
    for week in weeks | news_weeks:
        parse_iso_week(week)
    templates = resolve_in_workspace(root, settings.paths.templates)
    concepts = load_model(resolve_in_workspace(root, settings.paths.concepts), ConceptsCatalog)
    relations = load_model(resolve_in_workspace(root, settings.paths.relations), RelationsCatalog)
    cards = [load_model(resolve_in_workspace(root, p), PaperCard) for p in card_paths]
    news = load_news(root, settings)
    if manifest is not None:
        for week in {record.week for record in news.records}:
            manifest.require(Path("weeks") / week / "news.json")
        for record in news.records:
            for source in record.item.sources:
                snapshot = Path(source.snapshot_path).relative_to(settings.paths.analysis_artifacts)
                manifest.require(snapshot)
                source.snapshot_path = str(Path("data") / snapshot)
    linked_cards = display_cards(root, settings, cards)
    with tempfile.TemporaryDirectory(dir=root, prefix=".html-stage-") as temp_name:
        stage = Path(temp_name)
        wiki_renderer = WikiRenderer(templates)
        wiki_renderer.render(
            stage / "knowledge",
            concepts.concepts,
            relations.relations,
            linked_cards,
            [],
            news=news.records,
        )
        for week in sorted(news_weeks):
            artifact = load_model(
                resolve_in_workspace(root, week_inputs / week / "news.json"),
                NewsArtifact,
            )
            selected = [record for record in news.records if record.week == week]
            selected_keys = {record.item.event_key for record in selected}
            target = stage / settings.paths.reports / "news" / f"{week}.html"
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
            if manifest is not None:
                manifest.require(Path("weeks") / week / "weekly-synthesis.json")
            publication_path = resolve_in_workspace(root, week_inputs / week / "publication.json")
            if from_data or publication_path.is_file():
                publication = load_model(publication_path, PublishedWeek)
            else:
                processed = load_model(
                    resolve_in_workspace(root, settings.paths.processed_items), ProcessedCatalog
                )
                publication = load_published_week(
                    root, settings, week, {item.report_path: item for item in processed.items}
                )
            if manifest is not None:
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
                if manifest is not None:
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
        # Intermediate reports share the same stylesheet and require no content migration.
        styles = resolve_in_workspace(root, settings.paths.reports).rglob("assets/style.css")
        for css in () if from_data else styles:
            relative = css.relative_to(root)
            (stage / relative).parent.mkdir(parents=True, exist_ok=True)
            (stage / relative).write_bytes((templates / "style.css").read_bytes())
        stage_home(
            root,
            settings,
            stage,
            card_paths=card_paths if from_data else None,
            staged_publications_only=from_data,
        )
        files = sorted(p.relative_to(stage) for p in stage.rglob("*") if p.is_file())
        for relative in files:
            if resolve_in_workspace(root, relative) != root / relative:
                raise ValueError(f"발행 경로에 심볼릭 링크가 있습니다: {relative}")
        commit_staged(stage, root, files)
    return len(files)
