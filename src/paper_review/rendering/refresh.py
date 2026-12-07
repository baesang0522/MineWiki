"""Re-render completed local reports after template updates without running analysis."""

import tempfile
from pathlib import Path

from paper_review.config import AppSettings
from paper_review.models import (
    ConceptsCatalog,
    ExtractionRunRecord,
    PaperAnalysisContent,
    PaperCard,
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
from paper_review.weeks import build_week_window
from paper_review.wiki_pipeline import commit_staged


def build_home(root: Path, settings: AppSettings) -> None:
    """Rebuild only the offline home without requiring original analysis artifacts."""
    with tempfile.TemporaryDirectory(dir=root, prefix=".home-stage-") as temp_name:
        stage = Path(temp_name)
        stage_home(root, settings, stage)
        commit_staged(stage, root, [Path("index.html")])


def refresh_html(root: Path, settings: AppSettings) -> int:
    """Update presentation only, preserving original artifacts, catalog and run records."""
    templates = resolve_in_workspace(root, settings.paths.templates)
    concepts = load_model(resolve_in_workspace(root, settings.paths.concepts), ConceptsCatalog)
    relations = load_model(resolve_in_workspace(root, settings.paths.relations), RelationsCatalog)
    cards = [
        load_model(p, PaperCard)
        for p in sorted(resolve_in_workspace(root, settings.paths.papers).glob("*.json"))
    ]
    news = load_news(root, settings)
    with tempfile.TemporaryDirectory(dir=root, prefix=".html-stage-") as temp_name:
        stage = Path(temp_name)
        wiki_renderer = WikiRenderer(templates)
        wiki_renderer.render(
            stage / "knowledge",
            concepts.concepts,
            relations.relations,
            display_cards(root, settings, cards),
            [],
            news=news.records,
        )
        for report in resolve_in_workspace(root, settings.paths.reports / "news").glob("*.html"):
            week = report.stem
            artifact = load_model(
                resolve_in_workspace(
                    root, settings.paths.analysis_artifacts / "weeks" / week / "news.json"
                ),
                NewsArtifact,
            )
            selected = [record for record in news.records if record.week == week]
            selected_keys = {record.item.event_key for record in selected}
            target = stage / report.relative_to(root)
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
                    cards=display_cards(root, settings, cards),
                    week_start=build_week_window(week, 1).start,
                    has_weekly=resolve_in_workspace(
                        root, settings.paths.reports / week / "index.html"
                    ).exists(),
                ),
                encoding="utf-8",
            )
        for index in sorted(
            resolve_in_workspace(root, settings.paths.reports).glob("????-W??/index.html")
        ):
            week = index.parent.name
            extraction = load_model(
                resolve_in_workspace(root, settings.paths.runs / "extraction" / f"{week}.json"),
                ExtractionRunRecord,
            )
            synthesis = load_model(
                resolve_in_workspace(
                    root,
                    settings.paths.analysis_artifacts / "weeks" / week / "weekly-synthesis.json",
                ),
                WeeklySynthesis,
            )
            analyses: dict[str, PaperAnalysisContent] = {}
            guides: dict[str, StudyGuide] = {}
            week_cards: dict[str, PaperCard] = {}
            for extracted in extraction.successful:
                identifier = extracted.document.stable_id
                safe_id = stable_path_slug(identifier)
                folder = resolve_in_workspace(root, settings.paths.analysis_artifacts / safe_id)
                analyses[identifier] = load_model(
                    folder / "paper-analysis.json", PaperAnalysisContent
                )
                guides[identifier] = load_model(folder / "study-guide.json", StudyGuide)
                week_cards[identifier] = next(c for c in cards if c.stable_id == identifier)
            WeeklyFinalRenderer(templates).render(
                stage / settings.paths.reports / week,
                extraction,
                analyses,
                week_cards,
                guides,
                concepts.concepts,
                relations.relations,
                synthesis,
                news_available=resolve_in_workspace(
                    root, settings.paths.reports / "news" / f"{week}.html"
                ).exists(),
            )
        # Intermediate reports share the same stylesheet and require no content migration.
        for css in resolve_in_workspace(root, settings.paths.reports).rglob("assets/style.css"):
            relative = css.relative_to(root)
            (stage / relative).parent.mkdir(parents=True, exist_ok=True)
            (stage / relative).write_bytes((templates / "style.css").read_bytes())
        stage_home(root, settings, stage)
        files = sorted(p.relative_to(stage) for p in stage.rglob("*") if p.is_file())
        commit_staged(stage, root, files)
    return len(files)
