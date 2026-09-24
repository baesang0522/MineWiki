"""Final five-paper static weekly report rendering."""

import shutil
from collections import Counter
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from paper_review.models import (
    ConceptRecord,
    ExtractionRunRecord,
    PaperAnalysisContent,
    PaperCard,
    ResearchRelation,
    StudyGuide,
    WeeklySynthesis,
)
from paper_review.storage.document_store import stable_path_slug
from paper_review.study_guide import clean_display_text, display_evidence


class WeeklyFinalRenderer:
    """Render validated analyses, cards, concepts, and relations with relative links."""

    def __init__(self, template_directory: Path) -> None:
        self.template_directory = template_directory
        self.environment = Environment(
            loader=FileSystemLoader(template_directory),
            autoescape=select_autoescape(enabled_extensions=("html",)),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.environment.filters["display_evidence"] = display_evidence
        self.environment.filters["display_text"] = clean_display_text

    def render(
        self,
        directory: Path,
        extraction: ExtractionRunRecord,
        analyses: dict[str, PaperAnalysisContent],
        cards: dict[str, PaperCard],
        guides: dict[str, StudyGuide],
        concepts: list[ConceptRecord],
        relations: list[ResearchRelation],
        synthesis: WeeklySynthesis,
        *,
        news_available: bool = False,
    ) -> list[Path]:
        """Write the final index and one detailed page per selected paper."""
        assets = directory / "assets"
        papers = directory / "papers"
        assets.mkdir(parents=True, exist_ok=True)
        papers.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.template_directory / "style.css", assets / "style.css")
        concept_by_slug = {item.slug: item for item in concepts}
        entries: list[dict[str, object]] = []
        paths: list[Path] = []
        template = self.environment.get_template("weekly_final_paper.html")
        paper_links = {
            item.document.stable_id: (
                f"{order:02d}-{stable_path_slug(item.document.stable_id)}.html"
            )
            for order, item in enumerate(extraction.successful, start=1)
        }
        for order, extracted in enumerate(extraction.successful, start=1):
            stable_id = extracted.document.stable_id
            filename = paper_links[stable_id]
            paper_relations = [
                item
                for item in relations
                if item.source_id == stable_id or item.target_id == stable_id
            ]
            linked_concepts = [
                concept_by_slug[slug]
                for slug in cards[stable_id].concept_ids
                if slug in concept_by_slug
            ]
            path = papers / filename
            path.write_text(
                template.render(
                    analysis=analyses[stable_id],
                    guide=guides[stable_id],
                    candidate=extracted.candidate,
                    card=cards[stable_id],
                    concepts=linked_concepts,
                    relations=paper_relations,
                    asset_prefix="../assets",
                    discovered_sources=sorted(
                        {source.source.value for source in extracted.candidate.discovered_from}
                    ),
                    paper_links=paper_links,
                ),
                encoding="utf-8",
            )
            paths.append(path)
            summary = next(item for item in synthesis.papers if item.stable_id == stable_id)
            entries.append(
                {
                    "order": order,
                    "filename": filename,
                    "candidate": extracted.candidate,
                    "summary": summary,
                    "guide": guides[stable_id],
                    "card": cards[stable_id],
                    "discovered_sources": sorted(
                        {source.source.value for source in extracted.candidate.discovered_from}
                    ),
                }
            )
        index = directory / "index.html"
        index.write_text(
            self.environment.get_template("weekly_final.html").render(
                extraction=extraction,
                synthesis=synthesis,
                entries=entries,
                concepts=concepts,
                relations=relations,
                source_counts=sorted(
                    Counter(item.candidate.source.value for item in extraction.successful).items()
                ),
                news_available=news_available,
            ),
            encoding="utf-8",
        )
        return [index, *paths]
