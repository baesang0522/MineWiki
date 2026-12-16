"""Validate local news evidence and publish news plus the shared concept wiki."""

import hashlib
import tempfile
from os.path import relpath
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from paper_review.config import AppSettings
from paper_review.knowledge.catalog import concept_index, concept_key, concept_slug
from paper_review.knowledge.topics import TagContext, TagContexts, stage_topics
from paper_review.models import ConceptRecord, ConceptsCatalog, PaperCard
from paper_review.news_models import NewsArtifact, NewsCatalog, NewsItem, NewsRecord, load_news
from paper_review.rendering.home import stage_home
from paper_review.rendering.wiki import WikiRenderer, display_cards
from paper_review.resources import templates as template_directory
from paper_review.storage.archive import stage_manifest
from paper_review.storage.json_store import (
    StorageError,
    atomic_write_model,
    load_model,
    resolve_in_workspace,
)
from paper_review.storage.weekly_lock import weekly_lock
from paper_review.weeks import build_week_window
from paper_review.wiki_pipeline import (
    WikiCatalogs,
    changed_files,
    commit_staged,
    discard_unreferenced_staged_snapshots,
    stage_concepts,
)


def validate_news(
    root: Path, settings: AppSettings, artifact: NewsArtifact, *, paper_ids: set[str] | None = None
) -> None:
    """Verify snapshots, excerpts, attribution, dates and existing paper endpoints."""
    window = build_week_window(artifact.reference_week, 4)
    if paper_ids is None:
        paper_ids = {
            load_model(path, PaperCard).stable_id
            for path in resolve_in_workspace(root, settings.paths.papers).glob(
                settings.paths.card_pattern()
            )
        }
    snapshot_root = resolve_in_workspace(root, settings.paths.analysis_artifacts / "news")
    for item in artifact.items:
        if not window.start <= item.published_date <= window.end:
            raise ValueError(f"뉴스 공개일이 완료 4주 범위 밖입니다: {item.title}")
        if not set(item.related_paper_ids) <= paper_ids:
            raise ValueError("뉴스에 연결한 논문이 카탈로그에 없습니다")
        sources = {source.id: source for source in item.sources}
        texts: dict[str, str] = {}
        for source in item.sources:
            path = resolve_in_workspace(root, Path(source.snapshot_path))
            if not path.is_relative_to(snapshot_root):
                raise ValueError(
                    f"뉴스 원문 snapshot은 {snapshot_root.relative_to(root)} 아래에 보존해야 합니다"
                )
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != source.sha256:
                raise ValueError(f"뉴스 원문 SHA 불일치: {source.id}")
            texts[source.id] = " ".join(raw.decode("utf-8").split())
        blocks = [block for section in item.sections for block in section.blocks]
        blocks += [concept.explanation for concept in item.concepts]
        for block in blocks:
            factual = block.provenance in {"official_claim", "independent_evaluation"}
            if factual and not block.evidence:
                raise ValueError(f"사실 주장에 근거가 없습니다: {block.title}")
            for evidence in block.evidence:
                if evidence.source_id not in sources:
                    raise ValueError("뉴스 근거의 출처 ID가 없습니다")
                if " ".join(evidence.excerpt.split()) not in texts[evidence.source_id]:
                    raise ValueError(f"뉴스 excerpt가 원문에 없습니다: {block.title}")
                kind = sources[evidence.source_id].kind
                if block.provenance == "independent_evaluation" and kind != "independent":
                    raise ValueError("회사·커뮤니티 자료를 독립 검증으로 표시할 수 없습니다")
                if block.provenance == "official_claim" and kind != "official":
                    raise ValueError("회사 주장은 공식 출처에 연결해야 합니다")
        if not set(item.attention_source_ids) <= sources.keys():
            raise ValueError("관심 신호 출처 ID가 없습니다")
        external_hosts = {
            urlsplit(sources[key].url).hostname
            for key in item.attention_source_ids
            if sources[key].kind != "official"
        }
        if item.label == "hot" and len(external_hosts) < 2:
            raise ValueError("hot에는 외부 두 도메인의 관심 근거가 필요합니다")
        # Different domains are only a minimum; Codex must check editorial independence.


def _merge_concepts(
    item: NewsItem, concepts: list[ConceptRecord], artifact_path: str
) -> dict[str, str]:
    slugs: dict[str, str] = {}
    for proposal in item.concepts:
        index = concept_index(concepts)
        matches: set[str] = set()
        for name in [proposal.canonical_name, *proposal.aliases]:
            matches.update(index.get(concept_key(name), set()))
        if len(matches) > 1:
            raise ValueError(f"뉴스 개념 alias 충돌: {proposal.canonical_name}")
        if matches:
            slug = next(iter(matches))
            record = next(c for c in concepts if c.slug == slug)
            # Preserve curated and paper-backed prose; news contributions render separately.
            record.aliases = sorted(
                set(record.aliases)
                | set(proposal.aliases)
                | ({proposal.canonical_name} - {record.name})
            )
            record.tags = sorted(set(record.tags) | set(proposal.tags))
            record.sources = sorted(set(record.sources) | {artifact_path})
        else:
            slug = concept_slug(proposal.canonical_name)
            if any(c.slug == slug for c in concepts):
                slug += "-" + hashlib.sha256(proposal.canonical_name.encode()).hexdigest()[:8]
            concepts.append(
                ConceptRecord(
                    slug=slug,
                    name=proposal.canonical_name,
                    aliases=sorted(set(proposal.aliases)),
                    tags=sorted(set(proposal.tags)),
                    sources=[artifact_path],
                    html_path=f"wiki/concepts/{slug}.html",
                    content=proposal.content,
                    creation_method="codex_news",
                    confidence=0.0,
                )
            )
        slugs[proposal.canonical_name] = slug
    return slugs


def stage_news(
    root: Path,
    settings: AppSettings,
    week: str,
    stage: Path,
    concepts: ConceptsCatalog,
    cards: list[PaperCard],
    *,
    tag_contexts: TagContexts,
    publishing_weekly: bool = False,
) -> NewsCatalog:
    """Validate news against the proposed paper catalog and stage the reviewed bulletin."""
    relative = settings.paths.analysis_artifacts / "weeks" / week / "news.json"
    artifact = load_model(resolve_in_workspace(root, relative), NewsArtifact)
    if artifact.reference_week != week:
        raise ValueError("뉴스 artifact 주차가 일치하지 않습니다")
    validate_news(root, settings, artifact, paper_ids={card.stable_id for card in cards})
    for item in artifact.items:
        for source in item.sources:
            path = Path(source.snapshot_path)
            target = Path("data/news") / path.relative_to(
                settings.paths.analysis_artifacts / "news"
            )
            raw = resolve_in_workspace(root, path).read_bytes()
            if hashlib.sha256(raw).hexdigest() != source.sha256:
                raise ValueError(f"뉴스 원문 SHA 불일치: {source.id}")
            existing = resolve_in_workspace(root, target)
            staged = resolve_in_workspace(stage, target)
            for saved in (existing, staged):
                if saved.is_file() and saved.read_bytes() != raw:
                    raise ValueError(f"기존 뉴스 원문과 충돌: {target}")
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(raw)
            source.snapshot_path = str(target)
    catalog = load_news(root, settings)
    selected: list[NewsRecord] = []
    skipped: list[str] = []
    seen: set[str] = set()
    for item in artifact.items:
        matches = [
            r
            for r in catalog.records
            if r.item.announcement_url == item.announcement_url
            or r.item.event_key == item.event_key
        ]
        if len(matches) > 1:
            raise ValueError("뉴스 URL과 사건 ID가 서로 다른 기존 항목에 연결됩니다")
        old = matches[0] if matches else None
        identifier = (
            old.id
            if old
            else "news-" + hashlib.sha256(item.announcement_url.encode()).hexdigest()[:16]
        )
        if identifier in seen:
            raise ValueError("이번 주 뉴스 artifact에 동일 발표가 중복됩니다")
        seen.add(identifier)
        if old and old.week != week:
            skipped.append(f"{item.title}: {old.week}에 이미 처리됨")
            continue
        slugs = _merge_concepts(item, concepts.concepts, f"data/weeks/{week}/news.json")
        for proposal in item.concepts:
            for tag in proposal.tags:
                tag_contexts.setdefault(
                    (slugs[proposal.canonical_name], tag),
                    TagContext(f"news:{identifier}", proposal.content.overview_ko),
                )
        record = NewsRecord(
            id=identifier,
            week=week,
            item=item,
            concept_slugs=slugs,
            html_path=f"wiki/news/{week}.html#{identifier}",
        )
        catalog.records = [r for r in catalog.records if r.id != identifier] + [record]
        selected.append(record)
    if {r.id for r in catalog.records if r.week == week} != {r.id for r in selected}:
        raise ValueError("기존 완료 뉴스의 제거는 별도 검토가 필요합니다")
    catalog.records.sort(key=lambda r: (r.week, r.id))
    concepts.concepts.sort(key=lambda c: c.slug)
    report = Path("wiki/news") / f"{week}.html"
    renderer = WikiRenderer(template_directory(root, settings.paths.templates))
    catalog_path = settings.paths.concepts.parent / "news.json"
    atomic_write_model(stage / catalog_path, catalog)
    (stage / report).parent.mkdir(parents=True, exist_ok=True)
    (stage / report).write_text(
        renderer.environment.get_template("news.html").render(
            artifact=artifact,
            records=selected,
            skipped=skipped,
            cards=cards,
            week_start=build_week_window(week, 1).start,
            has_weekly=publishing_weekly
            or (stage / settings.paths.reports / week / "index.html").exists()
            or resolve_in_workspace(root, settings.paths.reports / week / "index.html").exists(),
        ),
        encoding="utf-8",
    )
    run_path = Path("data/weeks") / week / "news.json"
    atomic_write_model(stage / run_path, artifact)
    weekly = settings.paths.reports / week / "index.html"
    existing_weekly = resolve_in_workspace(root, weekly)
    if not publishing_weekly and not (stage / weekly).exists() and existing_weekly.exists():
        soup = BeautifulSoup(existing_weekly.read_text("utf-8"), "html.parser")
        nav = soup.select_one(".top-nav")
        if nav is not None and not soup.select_one("a[data-news-link]"):
            link = soup.new_tag("a", href=f"../../news/{week}.html")
            link["data-news-link"] = "true"
            link.string = "논문 밖 기술 동향"
            nav.append(link)
            (stage / weekly).parent.mkdir(parents=True, exist_ok=True)
            (stage / weekly).write_text(str(soup), "utf-8")
    return catalog


def validate_news_concept_links(
    stage: Path, settings: AppSettings, week: str, records: list[NewsRecord]
) -> None:
    """Require reciprocal links between each staged news entry and its concept pages."""
    bulletin = resolve_in_workspace(stage, Path("wiki/news") / f"{week}.html")
    news = BeautifulSoup(bulletin.read_bytes(), "html.parser")
    concept_links: dict[Path, set[str]] = {}
    for record in records:
        if record.week != week:
            continue
        entry = news.find("article", id=record.id)
        if entry is None:
            raise ValueError(f"뉴스·개념 링크 대상 앵커 누락: {record.id}")
        links = {str(link["href"]) for link in entry.select("a[href]")}
        for slug in set(record.concept_slugs.values()):
            page = resolve_in_workspace(stage, Path("wiki/concepts") / f"{slug}.html")
            if not page.is_file() or relpath(page, bulletin.parent) not in links:
                raise ValueError(f"뉴스·개념 링크 누락: {record.id} -> {slug}")
            if page not in concept_links:
                html = BeautifulSoup(page.read_bytes(), "html.parser")
                concept_links[page] = {str(link["href"]) for link in html.select("a[href]")}
            if f"{relpath(bulletin, page.parent)}#{record.id}" not in concept_links[page]:
                raise ValueError(f"뉴스·개념 링크 누락: {slug} -> {record.id}")


def run_news(root: Path, settings: AppSettings, week: str) -> Path:
    """Publish a reviewed bulletin and refresh its shared wiki in one commit."""
    with weekly_lock(root) as locked:
        if not locked:
            raise StorageError("다른 발행 또는 HTTP 캐시 정리가 진행 중입니다")
        catalogs = WikiCatalogs.load(root, settings)
        cards = display_cards(root, settings, list(catalogs.cards.values()))
        with tempfile.TemporaryDirectory(dir=root, prefix=".news-stage-") as temp:
            stage = Path(temp)
            catalog = stage_news(
                root,
                settings,
                week,
                stage,
                catalogs.concepts,
                cards,
                tag_contexts=catalogs.tag_contexts,
            )
            stage_concepts(root, settings, stage, catalogs.concepts)
            topics, _ = stage_topics(
                root, stage, catalogs.concepts.concepts, week, None, catalogs.tag_contexts
            )
            WikiRenderer(template_directory(root, settings.paths.templates)).render(
                stage / "wiki",
                catalogs.concepts.concepts,
                catalogs.relations.relations,
                cards,
                [],
                news=catalog.records,
                topics=topics,
            )
            validate_news_concept_links(stage, settings, week, catalog.records)
            stage_home(root, settings, stage)
            discard_unreferenced_staged_snapshots(root, settings, stage)
            stage_manifest(root, stage)
            commit_staged(stage, root, changed_files(root, stage))
        return resolve_in_workspace(root, Path("wiki/news") / f"{week}.html")
