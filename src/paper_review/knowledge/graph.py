"""Derive the offline research graph from published records and their evidence."""

import re
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from typing import Literal

from pydantic import Field

from paper_review.identifiers import normalize_arxiv_id, normalize_doi
from paper_review.knowledge.catalog import concept_index, resolve_endpoint_id
from paper_review.knowledge.topics import Topic, TopicCatalog
from paper_review.llm.evidence import normalize_evidence_text
from paper_review.models import (
    ConceptRecord,
    EvidenceReference,
    PaperCard,
    RelationVerificationStatus,
    ResearchRelation,
    StrictModel,
)
from paper_review.news_models import NewsRecord


class GraphNode(StrictModel):
    label: str
    path: str | None = None
    week: str | None = None
    level: Literal["topic", "common_concept", "technique"] | None = None
    aliases: list[str] = Field(default_factory=list)
    topic: Topic | None = None
    materials: list[str] | None = None


class GraphSource(StrictModel):
    record: str
    field: str
    value: str
    reference: EvidenceReference | None = None
    snapshot: str | None = None
    url: str | None = None


class GraphEdge(StrictModel):
    source: str
    target: str
    relation_type: str
    reason: str
    sources: list[GraphSource] = Field(min_length=1)
    verification_status: RelationVerificationStatus = RelationVerificationStatus.SUGGESTED


class ResearchGraph(StrictModel):
    nodes: dict[str, GraphNode]
    edges: list[GraphEdge]
    warnings: list[str]
    redirects: dict[str, str] = Field(default_factory=dict)


def _paper_edges(
    cards: list[PaperCard], nodes: dict[str, GraphNode], relations: list[GraphEdge]
) -> list[GraphEdge]:
    """Join exact identifiers and evidenced fields across distinct publication weeks."""
    matches: dict[tuple[str, str, str], list[GraphSource]] = defaultdict(list)
    reviewed = {
        frozenset((r.source, r.target))
        for r in relations
        if r.source.startswith("paper:") and r.target.startswith("paper:")
    }
    for r in relations:
        if (
            r.source in nodes
            and r.target in nodes
            and r.source.startswith("paper:")
            and r.target.startswith("concept:")
            and r.verification_status == "verified"
        ):
            matches["shared_concept", "concept", r.target].append(
                GraphSource(
                    record=r.source,
                    field=r.relation_type,
                    value=nodes[r.target].label,
                    reference=r.sources[0].reference,
                )
            )
    identifiers: dict[tuple[str, str], set[str]] = defaultdict(set)
    citations: list[tuple[str, str, GraphSource]] = []
    for card in cards:
        source = f"paper:{card.stable_id}"
        for field, own_id, references, normalize in (
            ("arxiv_id", card.arxiv_id, card.referenced_arxiv_ids, normalize_arxiv_id),
            ("doi", card.doi, card.referenced_dois, normalize_doi),
        ):
            if key := normalize(own_id):
                identifiers[field, key].add(source)
            for raw in sorted(set(references)):
                if key := normalize(raw):
                    citations.append(
                        (
                            field,
                            key,
                            GraphSource(record=source, field=f"referenced_{field}s", value=raw),
                        )
                    )
        for field, kind, values in (
            ("problem", "same_problem", [card.problem]),
            ("tasks", "shared_task", card.tasks),
            ("method", "shared_method", [card.method]),
            ("components", "shared_component", card.components),
            ("datasets", "shared_dataset", card.datasets),
        ):
            refs = card.field_evidence.get(field, [])
            for value in sorted(set(values)):
                key = normalize_evidence_text(value)
                # Older cards flatten references per field. Disambiguate a multi-value field.
                ref = next(
                    (
                        r
                        for r in refs
                        if len(values) == 1 or key in normalize_evidence_text(r.excerpt)
                    ),
                    None,
                )
                if key and ref:
                    matches[kind, field, key].append(
                        GraphSource(record=source, field=field, value=value, reference=ref)
                    )

    def eligible(left: str, right: str) -> bool:
        return bool(
            nodes[left].week
            and nodes[right].week
            and nodes[left].week != nodes[right].week
            and frozenset((left, right)) not in reviewed
        )

    edges = []
    citation_sources: dict[tuple[str, str], list[GraphSource]] = defaultdict(list)
    for field, key, citation in citations:
        targets = identifiers[field, key]
        if len(targets) == 1:
            target = next(iter(targets))
            if eligible(citation.record, target):
                sources = citation_sources[citation.record, target]
                sources.append(citation)
                identifier = GraphSource(record=target, field=field, value=key)
                if identifier not in sources:
                    sources.append(identifier)
    for (source, target), sources in citation_sources.items():
        identifiers_matched = [s for s in sources if s.record == target]
        fields = ", ".join(s.field for s in identifiers_matched)
        matched_ids = ", ".join(s.value for s in identifiers_matched)
        edges.append(
            GraphEdge(
                source=source,
                target=target,
                relation_type="cites",
                reason=f"원문에서 추출된 {fields}가 대상 논문의 식별자 {matched_ids}와 일치",
                sources=sources,
            )
        )
    for (kind, field, _), sources in sorted(matches.items()):
        by_record = {s.record: s for s in sources}
        ordered = [by_record[key] for key in sorted(by_record)]
        for left, right in combinations(ordered, 2):
            if eligible(left.record, right.record):
                edges.append(
                    GraphEdge(
                        source=left.record,
                        target=right.record,
                        relation_type=kind,
                        reason=f"두 논문 카드의 {field} 값 일치 · {left.value}",
                        sources=[left, right],
                    )
                )
    return edges


def build_graph(
    concepts: list[ConceptRecord],
    relations: list[ResearchRelation],
    cards: list[PaperCard],
    news: list[NewsRecord],
    topics: TopicCatalog | None = None,
) -> ResearchGraph:
    """Index stable IDs, project supported links, and report unresolved evidence or endpoints."""
    nodes: dict[str, GraphNode] = {}
    edges: list[GraphEdge] = []
    warnings = set()
    for ids in ([c.stable_id for c in cards], [c.slug for c in concepts], [n.id for n in news]):
        if len(ids) != len(set(ids)):
            raise ValueError("그래프에 같은 종류의 노드 ID가 중복됩니다")
    cards = sorted(cards, key=lambda c: c.stable_id)
    for card in cards:
        week = Path(card.html_path).parent.parent.name if card.html_path else None
        if week and not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", week):
            week = None
        nodes[f"paper:{card.stable_id}"] = GraphNode(
            label=card.title, path=card.html_path, week=week
        )
    concept_by_slug = {c.slug: c for c in concepts}
    for concept in concepts:
        source = f"concept:{concept.slug}"
        nodes[source] = GraphNode(
            label=concept.name,
            path=concept.html_path,
            aliases=sorted(concept.aliases),
            level="common_concept",
        )
        for tag in sorted(set(concept.tags)) if topics is None else []:
            target = f"topic:{tag}"
            nodes[target] = GraphNode(label=tag, level="topic")
            edges.append(
                GraphEdge(
                    source=source,
                    target=target,
                    relation_type="tagged_with",
                    reason=f"개념의 주제 태그 · {tag}",
                    sources=[GraphSource(record=source, field="tags", value=tag)],
                )
            )
    redirects = {}
    if topics:
        topics.validate_links(concepts)
        for key, topic in topics.topics.items():
            nodes[f"topic:{key}"] = GraphNode(
                label=topic.ko, level="topic", aliases=topic.names(key), topic=topic
            )
        for old, review in topics.reviews.items():
            if old != review.target:
                redirects[f"topic:{old}"] = f"topic:{review.target}"
        grouped: dict[tuple[str, str], GraphEdge] = {}
        citations: dict[tuple[str, str, str | None], GraphSource] = {}
        records = set(nodes) | {f"news:{item.id}" for item in news}
        for link in topics.links:
            source, target = f"concept:{link.concept}", f"topic:{link.topic}"
            origin = link.record or source
            if origin not in records or not link.excerpt:
                raise ValueError(f"주제 근거 출처 오류: {origin}")
            citation = GraphSource(record=origin, field=f"content.{link.field}", value=link.excerpt)
            citations[link.concept, link.topic, link.tag] = citation
            if (source, target) not in grouped:
                grouped[source, target] = GraphEdge(
                    source=source,
                    target=target,
                    relation_type="tagged_with",
                    reason=link.reason,
                    sources=[citation],
                )
            edge = grouped[source, target]
            if citation not in edge.sources:
                edge.sources.append(citation)
            if link.tag:
                edge.sources.append(GraphSource(record=source, field="tags", value=link.tag))
                if link.tag not in nodes[target].aliases:
                    nodes[target].aliases.append(link.tag)
        edges.extend(grouped.values())
        for relation in topics.relations:
            evidence: list[GraphSource] = []
            for i, key in enumerate((relation.source, relation.target)):
                if relation.tags is None:
                    citation = grouped[f"concept:{relation.concept}", f"topic:{key}"].sources[0]
                else:
                    cited = citations.get((relation.concept, key, relation.tags[i]))
                    if not cited:
                        raise ValueError(f"주제 관계 근거 누락: {key}")
                    citation = cited
                if citation not in evidence:
                    evidence.append(citation)
            edges.append(
                GraphEdge(
                    source=f"topic:{relation.source}",
                    target=f"topic:{relation.target}",
                    relation_type=relation.kind,
                    reason=relation.reason,
                    sources=evidence,
                )
            )
    aliases = concept_index(concepts)
    for alias, slugs in aliases.items():
        if len(slugs) > 1:
            warnings.add(f"개념 별칭 충돌 · {alias} · {', '.join(sorted(slugs))}")

    def endpoint(kind: str, key: str) -> str:
        return f"{kind}:{resolve_endpoint_id(kind, key, aliases)}"

    for r in relations:
        source, target = endpoint(r.source_kind, r.source_id), endpoint(r.target_kind, r.target_id)
        if not r.evidence.strip() or (
            r.verification_status == "verified"
            and (not r.evidence_refs or r.generation_method == "model_background")
        ):
            warnings.add(f"관계 근거 확인 필요 · {source} → {target}")
            continue
        sources = [
            GraphSource(record=source, field="relations", value=r.generation_method, reference=ref)
            for ref in r.evidence_refs
        ]
        if r.relation_type == "narrower_than":
            definitions = []
            for slug in (source.removeprefix("concept:"), target.removeprefix("concept:")):
                concept_record = concept_by_slug.get(slug)
                if concept_record and concept_record.content:
                    definitions.append(
                        GraphSource(
                            record=f"concept:{slug}",
                            field="content.core_idea_ko",
                            value=concept_record.content.core_idea_ko,
                        )
                    )
            if r.source_kind != "concept" or r.target_kind != "concept" or len(definitions) != 2:
                warnings.add(f"상하위 개념 근거 확인 필요 · {source} → {target}")
                continue
            sources.extend(definitions)
        if not sources:
            sources.append(GraphSource(record=source, field="relations", value=r.generation_method))
        edges.append(
            GraphEdge(
                source=source,
                target=target,
                relation_type=r.relation_type,
                reason=r.evidence,
                verification_status=r.verification_status,
                sources=sources,
            )
        )
    edges.extend(_paper_edges(cards, nodes, edges))

    for record in news:
        source = f"news:{record.id}"
        nodes[source] = GraphNode(label=record.item.title, path=record.html_path, week=record.week)
        news_sources = {s.id: s for s in record.item.sources}
        for proposal in record.item.concepts:
            name = proposal.canonical_name
            concept_slug = record.concept_slugs.get(name)
            block = proposal.explanation
            if not concept_slug:
                warnings.add(f"뉴스 개념 ID 누락 · {source} · {name}")
                continue
            sources = [
                GraphSource(
                    record=source,
                    field=f"concepts/{name}/{e.source_id}",
                    value=e.excerpt,
                    snapshot=news_sources[e.source_id].snapshot_path,
                    url=news_sources[e.source_id].url,
                )
                for e in block.evidence
                if e.source_id in news_sources
            ]
            if len(sources) != len(block.evidence) or (
                not sources and block.provenance in {"official_claim", "independent_evaluation"}
            ):
                warnings.add(f"뉴스 개념 근거 누락 · {source} · {name}")
                continue
            edges.append(
                GraphEdge(
                    source=source,
                    target=endpoint("concept", concept_slug),
                    relation_type="discusses",
                    reason=block.title,
                    sources=sources
                    or [GraphSource(record=source, field="concept_slugs", value=name)],
                )
            )
        for paper in sorted(set(record.item.related_paper_ids)):
            edges.append(
                GraphEdge(
                    source=source,
                    target=f"paper:{paper}",
                    relation_type="related_paper",
                    reason="뉴스 편집자가 관련 논문으로 연결",
                    sources=[GraphSource(record=source, field="related_paper_ids", value=paper)],
                )
            )

    valid = []
    for edge in edges:
        if edge.source == edge.target or edge.source not in nodes or edge.target not in nodes:
            warnings.add(f"관계 endpoint 확인 필요 · {edge.source} → {edge.target}")
        else:
            valid.append(edge)
    introduced = {
        e.target
        for e in valid
        if e.relation_type == "introduces"
        and e.verification_status == "verified"
        and e.source.startswith("paper:")
        and e.target.startswith("concept:")
    }
    broader = {e.target for e in valid if e.relation_type == "narrower_than"}
    for target in introduced - broader:
        nodes[target].level = "technique"
    valid.sort(key=lambda e: (e.source, e.target, e.relation_type, e.reason))
    if topics:
        materials: dict[str, set[str]] = defaultdict(set)
        for edge in valid:
            if edge.source.startswith(("paper:", "news:")) and edge.target.startswith("concept:"):
                materials[edge.target].add(edge.source)
        for edge in grouped.values():
            materials[edge.target].add(edge.source)
            materials[edge.target].update(materials[edge.source])
        for key in topics.topics:
            nodes[f"topic:{key}"].materials = sorted(materials[f"topic:{key}"])
    return ResearchGraph(
        nodes=dict(sorted(nodes.items())),
        edges=valid,
        warnings=sorted(warnings),
        redirects=redirects,
    )
