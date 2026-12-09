"""Final five-paper static weekly report rendering."""

import shutil
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader, select_autoescape

from paper_review.models import (
    ConceptRecord,
    PaperAnalysisContent,
    PaperCard,
    PublishedWeek,
    ResearchRelation,
    StudyGuide,
    WeeklySynthesis,
)
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import resolve_in_workspace
from paper_review.study_guide import clean_display_text, display_evidence


def validate_report_links(root: Path, stage: Path, pages: list[Path]) -> None:
    """Check local report links and HTML fragments before publishing staged pages."""
    anchors: dict[Path, set[str]] = {}
    for page in pages:
        soup = BeautifulSoup(page.read_bytes(), "html.parser")
        anchors[page] = {str(node["id"]) for node in soup.select("[id]")}
        for node in soup.select("[href], [src]"):
            href = str(node.get("href", node.get("src", "")))
            url = urlsplit(href)
            if url.scheme in {"https", "http", "mailto"}:
                continue
            if url.scheme or url.netloc or Path(unquote(url.path)).is_absolute():
                raise ValueError(f"주간 보고서 링크 형식 오류: {href}")
            target = (
                resolve_in_workspace(stage, page.parent / unquote(url.path)) if url.path else page
            )
            if not target.is_file():
                target = resolve_in_workspace(root, target.relative_to(stage))
            if not target.is_file():
                raise ValueError(f"주간 보고서 링크 누락: {page.name} -> {href}")
            if url.fragment:
                if target not in anchors:
                    html = BeautifulSoup(target.read_bytes(), "html.parser")
                    anchors[target] = {str(tag["id"]) for tag in html.select("[id]")}
                if unquote(url.fragment) not in anchors[target]:
                    raise ValueError(f"주간 보고서 앵커 누락: {page.name} -> {href}")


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
        publication: PublishedWeek,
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
            item.stable_id: (f"{order:02d}-{stable_path_slug(item.stable_id)}.html")
            for order, item in enumerate(publication.papers, start=1)
        }
        for order, paper in enumerate(publication.papers, start=1):
            stable_id = paper.stable_id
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
                    candidate=paper,
                    card=cards[stable_id],
                    concepts=linked_concepts,
                    relations=paper_relations,
                    asset_prefix="../assets",
                    discovered_sources=paper.discovered_from,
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
                    "candidate": paper,
                    "summary": summary,
                    "guide": guides[stable_id],
                    "card": cards[stable_id],
                    "discovered_sources": paper.discovered_from,
                }
            )
        index = directory / "index.html"
        index.write_text(
            self.environment.get_template("weekly_final.html").render(
                publication=publication,
                synthesis=synthesis,
                entries=entries,
                concepts=concepts,
                relations=relations,
                source_counts=sorted(
                    Counter(item.source.value for item in publication.papers).items()
                ),
                news_available=news_available,
            ),
            encoding="utf-8",
        )
        return [index, *paths]
