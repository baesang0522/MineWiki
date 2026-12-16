"""Escaped static rendering for the Phase 4 concept wiki."""

from pathlib import Path
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, select_autoescape

from paper_review.config import AppSettings
from paper_review.knowledge.catalog import concept_index, resolve_endpoint_id
from paper_review.knowledge.graph import build_graph
from paper_review.knowledge.topics import TopicCatalog
from paper_review.models import ConceptRecord, PaperCard, ProcessedCatalog, ResearchRelation
from paper_review.news_models import NewsRecord
from paper_review.storage.json_store import load_model, resolve_in_workspace
from paper_review.study_guide import display_evidence


def public_path(path: str) -> str:
    """Resolve historical URLs in pinned records without changing their signed bytes."""
    for prefix, destination in (
        ("reports/news/", "wiki/news/"),
        ("reports/", "wiki/weeks/"),
        ("knowledge/", "wiki/"),
    ):
        if path.startswith(prefix):
            return destination + path.removeprefix(prefix)
    return path


def display_cards(root: Path, settings: AppSettings, cards: list[PaperCard]) -> list[PaperCard]:
    """Use the published catalog's canonical filenames without altering analysis hashes."""
    path = resolve_in_workspace(root, settings.paths.processed_items)
    published = load_model(path, ProcessedCatalog).items if path.exists() else []
    links = {item.arxiv_id: item.report_path for item in published if item.arxiv_id}
    return [
        card.model_copy(
            update={
                "html_path": public_path(links.get(card.arxiv_id or "") or card.html_path or "")
            }
        )
        for card in cards
    ]


def _detail_href(path: str | None) -> str:
    if not path:
        return ""
    name, _, fragment = path.partition("#")
    relative = Path(name)
    if (
        relative.is_absolute()
        or "://" in name
        or ".." in relative.parts
        or "\\" in name
        or relative.suffix != ".html"
    ):
        return ""
    return "../" + quote(name) + ("#" + quote(fragment, safe="") if fragment else "")


class WikiRenderer:
    """Render catalog state into offline, relative-link HTML."""

    def __init__(self, template_directory: Path) -> None:
        self.environment = Environment(
            loader=FileSystemLoader(template_directory),
            autoescape=select_autoescape(enabled_extensions=("html",)),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.environment.filters["display_evidence"] = display_evidence
        self.environment.filters["detail_href"] = _detail_href

    def render(
        self,
        directory: Path,
        concepts: list[ConceptRecord],
        relations: list[ResearchRelation],
        cards: list[PaperCard],
        warnings: list[str],
        *,
        news: list[NewsRecord] | None = None,
        topics: TopicCatalog | None = None,
    ) -> list[Path]:
        """Render index, detail pages, map, and a stable local stylesheet."""
        concepts = [c.model_copy(update={"html_path": public_path(c.html_path)}) for c in concepts]
        news = [
            n.model_copy(deep=True, update={"html_path": public_path(n.html_path)})
            for n in news or []
        ]
        for record in news:
            for source in record.item.sources:
                if source.snapshot_path.startswith("analysis/news/"):
                    source.snapshot_path = "data/news/" + source.snapshot_path.removeprefix(
                        "analysis/news/"
                    )
        aliases = concept_index(concepts)
        relations = [
            r.model_copy(
                update={
                    "source_id": resolve_endpoint_id(r.source_kind, r.source_id, aliases),
                    "target_id": resolve_endpoint_id(r.target_kind, r.target_id, aliases),
                }
            )
            for r in relations
        ]
        (directory / "concepts").mkdir(parents=True, exist_ok=True)
        (directory / "assets").mkdir(parents=True, exist_ok=True)
        paths = [directory / "index.html"]
        (directory / "assets" / "style.css").write_text(
            self.environment.get_template("style.css").render()
            + self.environment.get_template("wiki_style.css").render(),
            encoding="utf-8",
        )
        topic_names: dict[str, dict[str, str]] = {}
        if topics:
            topics.validate_links(concepts)
            for link in topics.links:
                topic_names.setdefault(link.concept, {})[link.topic] = topics.topics[link.topic].ko
        (directory / "index.html").write_text(
            self.environment.get_template("wiki_index.html").render(
                concepts=concepts,
                relations=relations,
                warnings=warnings,
                news=news or [],
                topic_names=topic_names,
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
                    topics=topic_names.get(concept.slug, {}),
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
        paths.extend(self.render_graph(directory, concepts, relations, cards, news or [], topics))
        return paths

    def render_graph(
        self,
        directory: Path,
        concepts: list[ConceptRecord],
        relations: list[ResearchRelation],
        cards: list[PaperCard],
        news: list[NewsRecord],
        topics: TopicCatalog | None = None,
    ) -> list[Path]:
        """Write graph data and its local reading view from the same staged catalog."""
        graph = build_graph(concepts, relations, cards, news, topics)
        directory.mkdir(parents=True, exist_ok=True)
        data = directory / "graph.json"
        data.write_text(graph.model_dump_json(indent=2, exclude_none=True) + "\n", encoding="utf-8")
        summaries = {f"paper:{c.stable_id}": c.problem or c.method for c in cards}
        summaries.update(
            {f"concept:{c.slug}": c.content.overview_ko for c in concepts if c.content}
        )
        summaries.update({f"news:{n.id}": n.item.selection_reason_ko for n in news})
        summaries.update({k: n.topic.definition for k, n in graph.nodes.items() if n.topic})
        research_map = directory / "research-map.html"
        research_map.write_text(
            self.environment.get_template("research_map.html").render(
                graph=graph,
                summaries=summaries,
                paper_count=len(cards),
                paper_edges=sum(
                    e.source.startswith("paper:") and e.target.startswith("paper:")
                    for e in graph.edges
                ),
            ),
            encoding="utf-8",
        )
        return [data, research_map]
