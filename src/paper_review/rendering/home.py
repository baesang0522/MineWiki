"""Build the offline archive from published catalog records and local report paths."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from bs4 import BeautifulSoup

from paper_review.config import AppSettings
from paper_review.identifiers import normalize_arxiv_id, preferred_identifier
from paper_review.models import ConceptsCatalog, PaperCard, ProcessedCatalog
from paper_review.news_models import NewsCatalog
from paper_review.rendering.wiki import WikiRenderer
from paper_review.storage.json_store import StorageError, load_model, resolve_in_workspace
from paper_review.weeks import iso_week_label

HOME_SOURCE = Path("reports/.home-source")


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


def stage_home(
    root: Path,
    settings: AppSettings,
    stage: Path,
    *,
    card_paths: list[Path] | None = None,
    staged_publications_only: bool = False,
    wiki_path: Path = Path("knowledge"),
) -> None:
    """Render index.html using staged publication files in preference to existing ones."""
    if (root / "index.html").is_symlink():
        raise StorageError("통합 홈의 출력 경로에는 심볼릭 링크를 사용할 수 없습니다")
    map_staged = (stage / wiki_path / "research-map.html").is_file()
    if map_staged:
        output = root / HOME_SOURCE
        if output.is_symlink() or output.parent.is_symlink():
            raise StorageError(
                f"발행 홈의 출력 경로에는 심볼릭 링크를 사용할 수 없습니다: {HOME_SOURCE}"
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
        name, _, fragment = value.partition("#")
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or relative.suffix != ".html":
            raise StorageError(f"로컬 HTML 상세 경로가 유효하지 않습니다: {value}")
        if relative.is_relative_to("knowledge"):
            relative = wiki_path / relative.relative_to("knowledge")
        if not published(relative).is_file():
            return ""
        return quote(relative.as_posix()) + ("#" + quote(fragment, safe="") if fragment else "")

    reports = {p.parent.name: link(str(p)) for p in files(paths.reports, "????-W??/index.html")}
    bulletins = {p.stem: link(str(p)) for p in files(paths.reports / "news", "????-W??.html")}
    entries: list[Entry] = []
    concept_origins: dict[str, list[Entry]] = defaultdict(list)
    cards: dict[str, PaperCard] = {}
    if card_paths is None:
        card_paths = files(paths.papers, "*.json")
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

    for concept in load_model(published(paths.concepts), ConceptsCatalog).concepts:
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
            if added_week and all(week != added_week for week, _ in origins):
                origins.append((added_week, ""))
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

    entries.sort(key=lambda e: e.title.casefold())
    earliest = datetime.min.replace(tzinfo=UTC)
    entries.sort(key=lambda e: (e.added_week, e.created_at or earliest), reverse=True)
    template = WikiRenderer(resolve_in_workspace(root, paths.templates)).environment.get_template(
        "home.html"
    )
    map_path = published(wiki_path / "research-map.html")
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
            wiki=link("knowledge/index.html"),
            research_map=link("knowledge/research-map.html"),
            map_anchors=map_anchors,
        ),
        encoding="utf-8",
    )
    # Record the publisher's inputs in the same staged commit as the map and home.
    if map_staged:
        source = "archive" if staged_publications_only else "catalog"
        if wiki_path == Path("wiki"):
            source = "wiki"
        marker = stage / HOME_SOURCE
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{source}\n", encoding="utf-8")
