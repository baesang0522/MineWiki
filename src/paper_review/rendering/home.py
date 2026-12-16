"""Build the offline archive from published catalog records and local report paths."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from bs4 import BeautifulSoup

from paper_review.config import AppSettings
from paper_review.identifiers import normalize_arxiv_id, preferred_identifier
from paper_review.knowledge.topics import TOPICS, TopicCatalog
from paper_review.models import ConceptsCatalog, PaperCard, ProcessedCatalog
from paper_review.news_models import NewsCatalog
from paper_review.rendering.wiki import WikiRenderer, public_path
from paper_review.resources import templates as template_directory
from paper_review.storage.archive import published_cards
from paper_review.storage.json_store import StorageError, load_model, resolve_in_workspace
from paper_review.weeks import iso_week_label

RESEARCH_MAP = Path("wiki/research-map.html")


@dataclass
class Entry:
    kind: str
    title: str
    href: str
    origins: list[tuple[str, str]]
    keywords: str
    added_week: str
    node_id: str
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        """Make the displayed week searchable without inventing a material source."""
        if self.added_week and all(week != self.added_week for week, _ in self.origins):
            self.origins.append((self.added_week, ""))


def stage_home(
    root: Path,
    settings: AppSettings,
    stage: Path,
    *,
    card_paths: list[Path] | None = None,
    staged_publications_only: bool = False,
) -> None:
    """Render index.html using staged publication files in preference to existing ones."""
    if (root / "index.html").is_symlink():
        raise StorageError("통합 홈의 출력 경로에는 심볼릭 링크를 사용할 수 없습니다")
    if (stage / RESEARCH_MAP).is_file():
        output = root / RESEARCH_MAP
        if output.is_symlink() or output.parent.is_symlink():
            raise StorageError(
                f"발행 홈의 출력 경로에는 심볼릭 링크를 사용할 수 없습니다: {RESEARCH_MAP}"
            )
    paths = settings.paths

    def published(relative: Path) -> Path:
        pending = resolve_in_workspace(stage, relative)
        if pending.is_file() or (staged_publications_only and relative.suffix == ".html"):
            return pending
        return resolve_in_workspace(root, relative)

    def files(directory: Path, pattern: str) -> list[Path]:
        return sorted(
            {
                p.relative_to(base)
                for base in (
                    (stage,)
                    if staged_publications_only and pattern.endswith(".html")
                    else (root, stage)
                )
                for p in resolve_in_workspace(base, directory).glob(pattern)
            }
        )

    def link(value: str) -> str:
        name, _, fragment = public_path(value).partition("#")
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or relative.suffix != ".html":
            raise StorageError(f"로컬 HTML 상세 경로가 유효하지 않습니다: {value}")
        if not published(relative).is_file():
            return ""
        return quote(relative.as_posix()) + ("#" + quote(fragment, safe="") if fragment else "")

    reports = {p.parent.name: link(str(p)) for p in files(paths.reports, "????-W??/index.html")}
    bulletins = {p.stem: link(str(p)) for p in files(Path("wiki/news"), "????-W??.html")}
    entries: list[Entry] = []
    concept_origins: dict[str, list[Entry]] = defaultdict(list)
    cards: dict[str, PaperCard] = {}
    if card_paths is None:
        staged_cards = (
            p.relative_to(stage) for p in (stage / paths.papers).glob(paths.card_pattern())
        )
        card_paths = sorted(set(published_cards(root, paths)).union(staged_cards))
    for path in card_paths:
        card = load_model(published(path), PaperCard)
        cards[card.stable_id] = card
        if arxiv_id := normalize_arxiv_id(card.arxiv_id):
            cards[f"arxiv:{arxiv_id}"] = card
        if card.doi:
            cards[f"doi:{card.doi}"] = card

    processed = published(paths.processed_items)
    papers = load_model(processed, ProcessedCatalog).items if processed.exists() else []
    paper_origins: dict[str, Entry] = {}
    for paper in papers:
        href = link(paper.report_path)
        if not href:
            continue
        identifier = preferred_identifier(
            doi=paper.doi, arxiv_id=paper.arxiv_id, url=paper.source_url
        )
        matched_card = cards.get(identifier)
        if not matched_card and (arxiv_id := normalize_arxiv_id(paper.arxiv_id)):
            matched_card = cards.get(f"arxiv:{arxiv_id}")
        terms = [identifier, paper.arxiv_id or "", paper.doi or ""]
        if matched_card:
            terms.extend([matched_card.problem, matched_card.method, *matched_card.concept_ids])
        sources = [source.value for source in paper.discovered_from] or [
            urlsplit(paper.source_url).hostname or ""
        ]
        entry = Entry(
            "논문",
            paper.title,
            href,
            [(paper.processed_week, source) for source in sources],
            " ".join(terms),
            paper.processed_week,
            f"paper:{matched_card.stable_id}" if matched_card else "",
        )
        entries.append(entry)
        paper_origins[identifier] = entry
        if matched_card:
            paper_origins[matched_card.stable_id] = entry
            for slug in matched_card.concept_ids:
                concept_origins[slug].append(entry)

    news_path = published(paths.concepts.parent / "news.json")
    news = load_model(news_path, NewsCatalog).records if news_path.exists() else []
    for record in news:
        if href := link(record.html_path):
            item = record.item
            sources = sorted({urlsplit(s.url).hostname or "" for s in item.sources})
            entry = Entry(
                "뉴스",
                item.title,
                href,
                [(record.week, source) for source in sources],
                " ".join([record.id, item.selection_reason_ko, *record.concept_slugs]),
                record.week,
                f"news:{record.id}",
            )
            entries.append(entry)
            for slug in record.concept_slugs.values():
                concept_origins[slug].append(entry)

    concepts = load_model(published(paths.concepts), ConceptsCatalog).concepts
    for concept in concepts:
        if href := link(concept.html_path):
            linked = concept_origins[concept.slug] + [
                paper_origins[key] for key in concept.paper_links if key in paper_origins
            ]
            origins = sorted({pair for entry in linked for pair in entry.origins})
            created_at = concept.created_at
            if created_at:
                created_at = created_at.replace(tzinfo=created_at.tzinfo or UTC).astimezone(UTC)
            added_week = (
                iso_week_label(created_at.date())
                if created_at
                else min((week for week, _ in origins), default="")
            )
            entries.append(
                Entry(
                    "개념",
                    concept.name,
                    href,
                    origins,
                    " ".join(
                        [
                            concept.slug,
                            *concept.aliases,
                            *concept.tags,
                            concept.content.overview_ko if concept.content else "",
                        ]
                    ),
                    added_week,
                    f"concept:{concept.slug}",
                    created_at,
                )
            )

    topics_path = published(TOPICS)
    if topics_path.exists() and published(RESEARCH_MAP).is_file():
        catalog = load_model(topics_path, TopicCatalog)
        catalog.validate_links(concepts)
        by_slug = {c.slug: c for c in concepts}
        linked_entries: dict[str, list[Entry]] = defaultdict(list)
        tags: dict[str, set[str]] = defaultdict(set)
        for entry in entries:
            if entry.kind == "개념":
                concept_origins[entry.node_id.removeprefix("concept:")].append(entry)
        for relation in catalog.links:
            if relation.tag:
                tags[relation.topic].add(relation.tag)
            linked_entries[relation.topic].extend(concept_origins[relation.concept])
            linked_entries[relation.topic].extend(
                paper_origins[p]
                for p in by_slug[relation.concept].paper_links
                if p in paper_origins
            )
        for key, topic in catalog.topics.items():
            topic_terms = " ".join(dict.fromkeys([*topic.names(key), *sorted(tags[key])]))
            origins = sorted({pair for item in linked_entries[key] for pair in item.origins})
            for linked_entry in {e.href: e for e in linked_entries[key]}.values():
                linked_entry.keywords += " " + topic_terms
            entries.append(
                Entry(
                    "주제",
                    f"{topic.ko} ({topic.name})",
                    link(f"{RESEARCH_MAP}#node-topic:{key}"),
                    origins,
                    topic_terms + " " + topic.definition,
                    topic.history[0],
                    "",
                )
            )

    entries.sort(key=lambda e: e.title.casefold())
    earliest = datetime.min.replace(tzinfo=UTC)
    entries.sort(key=lambda e: (e.added_week, e.created_at or earliest), reverse=True)
    template = WikiRenderer(template_directory(root, paths.templates)).environment.get_template(
        "home.html"
    )
    map_path = published(RESEARCH_MAP)
    map_anchors = set()
    if map_path.is_file():
        page = BeautifulSoup(map_path.read_text(encoding="utf-8"), "html.parser")
        map_anchors = {str(tag["id"]) for tag in page.find_all(id=True)}
    (stage / "index.html").write_text(
        template.render(
            entries=entries,
            reports=reports,
            bulletins=bulletins,
            archive=sorted(reports.keys() | bulletins.keys(), reverse=True),
            weeks=sorted({w for e in entries for w, _ in e.origins}, reverse=True),
            sources=sorted({s for e in entries for _, s in e.origins if s}),
            wiki=link("wiki/index.html"),
            research_map=link("wiki/research-map.html"),
            map_anchors=map_anchors,
        ),
        encoding="utf-8",
    )
