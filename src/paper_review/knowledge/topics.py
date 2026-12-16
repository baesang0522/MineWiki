"""Reviewed topic definitions, concept-specific readings and weekly decisions."""

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Annotated, Literal, NamedTuple

from pydantic import Field, StringConstraints

from paper_review.knowledge.catalog import concept_key
from paper_review.models import (
    ConceptRecord,
    ConceptsCatalog,
    NonEmptyText,
    PendingArtifact,
    StrictModel,
)
from paper_review.resources import package_file
from paper_review.storage.json_store import atomic_write_model, load_model, resolve_in_workspace

TOPICS = Path("data/topics.json")
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Korean = Annotated[Text, Field(pattern="[가-힣]")]
TopicId = Annotated[Text, Field(pattern=r"^\w[\w -]*$")]


def topic_key(name: str) -> str:
    """Normalize separators while retaining word boundaries and explicit aliases."""
    return concept_key(name.replace("_", " "))


class Definition(StrictModel):
    name: Annotated[Text, Field(pattern="[A-Za-z]")]
    ko: Korean
    aliases: list[Text]
    definition: Korean
    simple: Korean
    importance: Korean
    example: Korean
    ambiguous: bool = False


class Topic(Definition):
    source: Text
    status: Literal["background", "reviewed"] = "background"
    history: list[Text] = Field(min_length=1)

    def names(self, key: str) -> list[str]:
        """Return the stable key and all approved spellings."""
        return [key, self.name, self.ko, *self.aliases]


class Review(StrictModel):
    target: TopicId
    action: Literal["keep", "merge", "reclassify", "review"]


class TagContext(NamedTuple):
    record: str
    overview: str


type TagContexts = dict[tuple[str, str], TagContext]


class Link(StrictModel):
    record: Text | None = None
    excerpt: Text | None = None
    concept: Text
    tag: NonEmptyText | None
    topic: TopicId
    reason: Korean
    field: Literal["overview_ko", "core_idea_ko", "example_ko", "formula_or_procedure_ko"]


class TopicRelation(StrictModel):
    source: TopicId
    target: TopicId
    kind: Literal["related_to", "narrower_than"]
    reason: Korean
    concept: Text


class ReviewedRelation(TopicRelation):
    tags: tuple[str | None, str | None] | None = None


class TopicCatalog(StrictModel):
    topics: dict[TopicId, Topic] = Field(default_factory=dict)
    reviews: dict[Text, Review] = Field(default_factory=dict)
    links: list[Link] = Field(default_factory=list)
    relations: list[ReviewedRelation] = Field(default_factory=list)

    def index(self) -> dict[str, set[str]]:
        """Collect all matching IDs without inferring synonyms from stemming."""
        result: dict[str, set[str]] = defaultdict(set)
        for key, topic in self.topics.items():
            for name in topic.names(key):
                result[topic_key(name)].add(key)
        return result

    def validate_links(self, concepts: list[ConceptRecord]) -> None:
        """Reject incomplete coverage, missing sources and conflicting decisions."""
        by_slug = {c.slug: c for c in concepts}
        tags = {(c.slug, tag) for c in concepts for tag in c.tags}
        seen: set[tuple[str, str]] = set()
        pairs = {(link.concept, link.topic) for link in self.links}
        for link in self.links:
            record = by_slug.get(link.concept)
            if link.topic not in self.topics or not record or not record.content:
                raise ValueError(f"주제 근거 참조 오류: {link.concept} → {link.topic}")
            if not link.excerpt and not getattr(record.content, link.field).strip():
                raise ValueError(f"주제 근거 누락: {link.concept}")
            if link.tag is not None:
                pair = (link.concept, link.tag)
                if pair in seen or pair not in tags:
                    raise ValueError(f"주제 태그 참조 오류: {pair}")
                seen.add(pair)
        if seen != tags:
            raise ValueError("검토하지 않은 개념 태그가 있습니다")
        for key, topic in self.topics.items():
            if (topic.source, key) not in pairs:
                raise ValueError(f"주제 출처 누락: {key}")
        for old, review in self.reviews.items():
            if review.target not in self.topics or (old in self.topics and old != review.target):
                raise ValueError(f"이전 주제 참조 오류: {old}")
        edges = set()
        for r in self.relations:
            edge = (r.source, r.target, r.kind)
            if (
                r.source == r.target
                or edge in edges
                or any((r.concept, key) not in pairs for key in (r.source, r.target))
            ):
                raise ValueError(f"주제 관계 참조 오류: {edge}")
            edges.add(edge)


class Decision(StrictModel):
    concept: Text
    tag: NonEmptyText
    topic: TopicId
    reason: Korean
    excerpt: Text
    register_alias: bool = False


class TopicResponse(StrictModel):
    input_sha256: Text
    new_topics: dict[TopicId, Definition]
    decisions: list[Decision]
    relations: list[TopicRelation] = Field(default_factory=list)


def load_topics(root: Path) -> TopicCatalog | None:
    """Read the pinned catalog when present, allowing pre-topic archives."""
    path = resolve_in_workspace(root, TOPICS)
    if not path.exists():
        return None
    catalog = load_model(path, TopicCatalog)
    # Freeze legacy field references against the published version before merging proposals.
    if any(link.excerpt is None for link in catalog.links):
        original = load_model(
            resolve_in_workspace(root, Path("data/concepts.json")), ConceptsCatalog
        )
        contents = {c.slug: c.content for c in original.concepts}
        for link in catalog.links:
            if link.excerpt is None:
                content = contents.get(link.concept)
                if not content or not (excerpt := getattr(content, link.field).strip()):
                    raise ValueError(f"기존 주제 근거 누락: {link.concept}")
                link.excerpt = excerpt
    return catalog


def stage_topics(
    root: Path,
    stage: Path,
    concepts: list[ConceptRecord],
    week: str,
    response: Path | None,
    contexts: TagContexts | None = None,
) -> tuple[TopicCatalog | None, PendingArtifact | None]:
    """Resolve reviewed aliases and stage validated decisions or request missing judgments."""
    catalog = load_topics(root)
    if catalog is None and response is None:
        return None, None
    catalog = catalog or TopicCatalog()
    index = catalog.index()
    known = {(link.concept, link.tag) for link in catalog.links}
    questions = []
    pending: TagContexts = {}
    contexts = contexts or {}
    for concept in concepts:
        for tag in sorted(set(concept.tags)):
            if (concept.slug, tag) in known:
                continue
            if not topic_key(tag) or not concept.content:
                raise ValueError(f"주제 입력 근거 누락: {concept.slug}")
            context = contexts.get(
                (concept.slug, tag),
                TagContext(f"concept:{concept.slug}", concept.content.overview_ko),
            )
            overview = context.overview
            matches = index.get(topic_key(tag), set())
            if len(matches) == 1:
                key = next(iter(matches))
                if not catalog.topics[key].ambiguous:
                    catalog.links.append(
                        Link(
                            concept=concept.slug,
                            tag=tag,
                            record=context.record,
                            excerpt=overview,
                            topic=key,
                            reason=f"{catalog.topics[key].ko} 관점에서 보는 적용 사례 · {overview}",
                            field="overview_ko",
                        )
                    )
                    continue
            pending[concept.slug, tag] = context
    if pending:
        if response is None:
            raise ValueError("주제 검토가 필요합니다. minewiki update로 재개하세요")
        names = {c.slug: c.name for c in concepts}
        linked: dict[str, list[Link]] = defaultdict(list)
        for link in catalog.links:
            linked[link.concept].append(link)
        for (slug, tag), context in pending.items():
            matches = index.get(topic_key(tag), set())
            tokens = set(topic_key(tag).split())
            nearby = sorted(
                {k for name, ids in index.items() if tokens.intersection(name.split()) for k in ids}
            )
            questions.append(
                {
                    "concept": slug,
                    "name": names[slug],
                    "tag": tag,
                    "overview": context.overview,
                    "record": context.record,
                    "linked_evidence": [
                        {
                            "topic": link.topic,
                            "record": link.record or f"concept:{slug}",
                            "tag": link.tag,
                            "field": link.field,
                            "excerpt": link.excerpt,
                        }
                        for link in linked[slug]
                    ],
                    "candidates": {
                        k: catalog.topics[k].definition for k in sorted(matches.union(nearby[:5]))
                    },
                    "linked": [link.topic for link in linked[slug]],
                }
            )
        payload = json.dumps(questions, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        path = resolve_in_workspace(root, response)
        if not path.exists():
            return None, PendingArtifact(
                artifact_type="topics",
                artifact_path=str(response),
                prompt_version="topics-v1",
                schema_version="topics-v1",
                status="missing",
                inputs={
                    "input_sha256": digest,
                    "questions": payload,
                    "schema": str(package_file("schemas/topics.json")),
                },
            )
        answer = load_model(path, TopicResponse)
        if answer.input_sha256 != digest or len(answer.decisions) != len(pending):
            raise ValueError("주제 응답이 현재 요청과 일치하지 않습니다")
        for key, draft in answer.new_topics.items():
            source = next((d.concept for d in answer.decisions if d.topic == key), None)
            if not source or key in catalog.topics or key in catalog.reviews:
                raise ValueError(f"신규 주제 ID 또는 출처 오류: {key}")
            for name in (key, draft.name, draft.ko, *draft.aliases):
                if not topic_key(name) or topic_key(name) in index:
                    raise ValueError(f"기존 주제와 중복: {name}")
            catalog.topics[key] = Topic(**draft.model_dump(), source=source, history=[week])
            index = catalog.index()
        allowed: dict[tuple[str, str], str | None] = {}
        for link in catalog.links:
            allowed.setdefault((link.concept, link.topic), link.tag)
        reviewed = set()
        for decision in answer.decisions:
            evidence = pending.pop((decision.concept, decision.tag), None)
            if (
                not evidence
                or decision.excerpt not in evidence.overview
                or decision.topic not in catalog.topics
                or topic_key(decision.reason) == topic_key(decision.tag)
            ):
                raise ValueError(f"주제 응답 근거 또는 대상 오류: {decision.tag}")
            if decision.register_alias:
                topic = catalog.topics[decision.topic]
                alias = topic_key(decision.tag)
                if not alias or index.get(alias, set()) - {decision.topic}:
                    raise ValueError(f"이미 사용 중인 주제 별칭: {decision.tag}")
                if alias not in index:
                    topic.aliases.append(decision.tag.strip())
                    index[alias] = {decision.topic}
                    if topic.history[-1] != week:
                        topic.history.append(week)
            catalog.links.append(
                Link(
                    **decision.model_dump(exclude={"register_alias"}),
                    record=evidence.record,
                    field="overview_ko",
                )
            )
            reviewed.add((decision.concept, decision.topic))
            allowed[decision.concept, decision.topic] = decision.tag
        for relation in answer.relations:
            left = (relation.concept, relation.source)
            right = (relation.concept, relation.target)
            if (
                not reviewed.intersection((left, right))
                or left not in allowed
                or right not in allowed
            ):
                raise ValueError("요청과 무관한 주제 관계입니다")
            catalog.relations.append(
                ReviewedRelation(**relation.model_dump(), tags=(allowed[left], allowed[right]))
            )
    catalog.validate_links(concepts)
    atomic_write_model(stage / TOPICS, catalog)
    return catalog, None
