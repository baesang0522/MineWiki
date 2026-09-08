"""Escaped static rendering for the Phase 4 concept wiki."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from paper_review.models import ConceptRecord, PaperCard, ResearchRelation


class WikiRenderer:
    """Render catalog state into local relative-link HTML without JavaScript."""

    def __init__(self, template_directory: Path) -> None:
        self.environment = Environment(
            loader=FileSystemLoader(template_directory),
            autoescape=select_autoescape(enabled_extensions=("html",)),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def render(
        self,
        directory: Path,
        concepts: list[ConceptRecord],
        relations: list[ResearchRelation],
        cards: list[PaperCard],
        warnings: list[str],
    ) -> list[Path]:
        """Render index, detail pages, map, and a stable local stylesheet."""
        (directory / "concepts").mkdir(parents=True, exist_ok=True)
        (directory / "assets").mkdir(parents=True, exist_ok=True)
        paths = [directory / "index.html", directory / "research-map.html"]
        (directory / "assets" / "style.css").write_text(
            self.environment.get_template("wiki_style.css").render(), encoding="utf-8"
        )
        (directory / "index.html").write_text(
            self.environment.get_template("wiki_index.html").render(
                concepts=concepts, relations=relations, warnings=warnings
            ),
            encoding="utf-8",
        )
        template = self.environment.get_template("wiki_concept.html")
        for concept in concepts:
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
                ),
                encoding="utf-8",
            )
        (directory / "research-map.html").write_text(
            self.environment.get_template("research_map.html").render(
                concepts=concepts, relations=relations, cards=cards
            ),
            encoding="utf-8",
        )
        return paths
