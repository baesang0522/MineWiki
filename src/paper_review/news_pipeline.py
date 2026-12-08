"""Validate local news evidence and publish news plus the shared concept wiki."""

import hashlib
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from paper_review.config import AppSettings
from paper_review.knowledge.catalog import concept_index, concept_key, concept_slug
from paper_review.models import ConceptRecord, ConceptsCatalog, PaperCard, RelationsCatalog
from paper_review.news_models import NewsArtifact, NewsItem, NewsRecord, load_news
from paper_review.rendering.home import stage_home
from paper_review.rendering.wiki import WikiRenderer, display_cards
from paper_review.storage.json_store import atomic_write_model, load_model, resolve_in_workspace
from paper_review.weeks import build_week_window
from paper_review.wiki_pipeline import commit_staged


def validate_news(root: Path, settings: AppSettings, artifact: NewsArtifact) -> None:
    """Verify snapshots, excerpts, attribution, dates and existing paper endpoints."""
    window = build_week_window(artifact.reference_week, 4)
    paper_ids = {
        load_model(path, PaperCard).stable_id
        for path in resolve_in_workspace(root, settings.paths.papers).glob("*.json")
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
                raise ValueError("뉴스 원문 snapshot은 analysis/news 아래에 보존해야 합니다")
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
                    html_path=f"knowledge/concepts/{slug}.html",
                    content=proposal.content,
                    creation_method="codex_news",
                    confidence=0.0,
                )
            )
        slugs[proposal.canonical_name] = slug
    return slugs


def run_news(root: Path, settings: AppSettings, week: str) -> Path:
    """Import a reviewed artifact, merge exact concepts and commit all outputs together."""
    relative = settings.paths.analysis_artifacts / "weeks" / week / "news.json"
    artifact = load_model(resolve_in_workspace(root, relative), NewsArtifact)
    if artifact.reference_week != week:
        raise ValueError("뉴스 artifact 주차가 일치하지 않습니다")
    validate_news(root, settings, artifact)
    catalog = load_news(root, settings)
    concepts = load_model(resolve_in_workspace(root, settings.paths.concepts), ConceptsCatalog)
    relations = load_model(resolve_in_workspace(root, settings.paths.relations), RelationsCatalog)
    cards = [
        load_model(p, PaperCard)
        for p in sorted(resolve_in_workspace(root, settings.paths.papers).glob("*.json"))
    ]
    cards = display_cards(root, settings, cards)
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
        slugs = _merge_concepts(item, concepts.concepts, str(relative))
        record = NewsRecord(
            id=identifier,
            week=week,
            item=item,
            concept_slugs=slugs,
            html_path=f"{settings.paths.reports}/news/{week}.html#{identifier}",
        )
        catalog.records = [r for r in catalog.records if r.id != identifier] + [record]
        selected.append(record)
    if {r.id for r in catalog.records if r.week == week} != {r.id for r in selected}:
        raise ValueError("기존 완료 뉴스의 제거는 별도 검토가 필요합니다")
    catalog.records.sort(key=lambda r: (r.week, r.id))
    concepts.concepts.sort(key=lambda c: c.slug)
    report = settings.paths.reports / "news" / f"{week}.html"
    renderer = WikiRenderer(resolve_in_workspace(root, settings.paths.templates))
    with tempfile.TemporaryDirectory(dir=root, prefix=".news-stage-") as temp_name:
        stage = Path(temp_name)
        atomic_write_model(stage / settings.paths.concepts, concepts)
        original = resolve_in_workspace(root, settings.paths.concepts).read_bytes()
        if original != (stage / settings.paths.concepts).read_bytes():
            snapshot = (
                settings.paths.concepts.parent
                / "snapshots"
                / f"{hashlib.sha256(original).hexdigest()}.json"
            )
            (stage / snapshot).parent.mkdir(parents=True, exist_ok=True)
            (stage / snapshot).write_bytes(original)
        catalog_path = settings.paths.concepts.parent / "news.json"
        atomic_write_model(stage / catalog_path, catalog)
        renderer.render(
            stage / "knowledge",
            concepts.concepts,
            relations.relations,
            cards,
            [],
            news=catalog.records,
        )
        (stage / report).parent.mkdir(parents=True, exist_ok=True)
        (stage / report).write_text(
            renderer.environment.get_template("news.html").render(
                artifact=artifact,
                records=selected,
                skipped=skipped,
                cards=cards,
                week_start=build_week_window(week, 1).start,
                has_weekly=resolve_in_workspace(
                    root, settings.paths.reports / week / "index.html"
                ).exists(),
            ),
            encoding="utf-8",
        )
        run_path = settings.paths.runs / "news" / f"{week}.json"
        atomic_write_model(stage / run_path, artifact)
        weekly = settings.paths.reports / week / "index.html"
        existing_weekly = resolve_in_workspace(root, weekly)
        if existing_weekly.exists():
            soup = BeautifulSoup(existing_weekly.read_text("utf-8"), "html.parser")
            nav = soup.select_one(".top-nav")
            if nav is not None and not soup.select_one("a[data-news-link]"):
                link = soup.new_tag("a", href=f"../news/{week}.html")
                link["data-news-link"] = "true"
                link.string = "논문 밖 기술 동향"
                nav.append(link)
                (stage / weekly).parent.mkdir(parents=True, exist_ok=True)
                (stage / weekly).write_text(str(soup), "utf-8")
        stage_home(root, settings, stage)
        files = sorted(p.relative_to(stage) for p in stage.rglob("*") if p.is_file())
        changed = [
            p
            for p in files
            if not resolve_in_workspace(root, p).exists()
            or (stage / p).read_bytes() != resolve_in_workspace(root, p).read_bytes()
        ]
        commit_staged(stage, root, changed)
    return resolve_in_workspace(root, report)
