"""Escaped static rendering for the Phase 4 concept wiki."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from paper_review.config import AppSettings
from paper_review.models import ConceptRecord, PaperCard, ProcessedCatalog, ResearchRelation
from paper_review.news_models import NewsRecord
from paper_review.storage.json_store import load_model, resolve_in_workspace
from paper_review.study_guide import display_evidence


def display_cards(root: Path, settings: AppSettings, cards: list[PaperCard]) -> list[PaperCard]:
    """Use the published catalog's canonical filenames without altering analysis hashes."""
    path = resolve_in_workspace(root, settings.paths.processed_items)
    published = load_model(path, ProcessedCatalog).items if path.exists() else []
    links = {item.arxiv_id: item.report_path for item in published if item.arxiv_id}
    return [
        card.model_copy(update={"html_path": links.get(card.arxiv_id or "") or card.html_path})
        for card in cards
    ]


class WikiRenderer:
    """Render catalog state into local relative-link HTML without JavaScript."""

    def __init__(self, template_directory: Path) -> None:
        self.environment = Environment(
            loader=FileSystemLoader(template_directory),
            autoescape=select_autoescape(enabled_extensions=("html",)),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.environment.filters["display_evidence"] = display_evidence

    def render(
        self,
        directory: Path,
        concepts: list[ConceptRecord],
        relations: list[ResearchRelation],
        cards: list[PaperCard],
        warnings: list[str],
        *,
        news: list[NewsRecord] | None = None,
    ) -> list[Path]:
        """Render index, detail pages, map, and a stable local stylesheet."""
        (directory / "concepts").mkdir(parents=True, exist_ok=True)
        (directory / "assets").mkdir(parents=True, exist_ok=True)
        paths = [directory / "index.html", directory / "research-map.html"]
        (directory / "assets" / "style.css").write_text(
            self.environment.get_template("style.css").render()
            + self.environment.get_template("wiki_style.css").render(),
            encoding="utf-8",
        )
        (directory / "index.html").write_text(
            self.environment.get_template("wiki_index.html").render(
                concepts=concepts, relations=relations, warnings=warnings, news=news or []
            ),
            encoding="utf-8",
        )
        template = self.environment.get_template("wiki_concept.html")
        for concept in concepts:
            if Path(concept.slug).name != concept.slug or "\\" in concept.slug:
                raise ValueError(f"개념 slug에 경로 구분자가 있습니다: {concept.slug}")
            path = directory / "concepts" / f"{concept.slug}.html"
            paths.append(path)
            path.write_text(
                template.render(
                    concept=concept,
                    relations=[
                        r
                        for r in relations
                        if r.target_id == concept.slug or r.source_id == concept.slug
                    ],
                    cards=cards,
                    news=[n for n in news or [] if concept.slug in n.concept_slugs.values()],
                ),
                encoding="utf-8",
            )
        (directory / "research-map.html").write_text(
            self.environment.get_template("research_map.html").render(
                concepts=concepts, relations=relations, cards=cards, news=news or []
            ),
            encoding="utf-8",
        )
        return paths
