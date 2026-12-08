"""Deterministic concept merging and paper-relation candidate reduction."""

import hashlib
import re
import unicodedata
from collections import defaultdict

from paper_review.identifiers import normalize_arxiv_id, normalize_doi
from paper_review.models import ConceptRecord, EnrichedConcept, PaperCard, PaperRelationCandidate


def concept_key(value: str) -> str:
    """Build an exact Unicode-aware identity key without fuzzy matching."""
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", value).split())


def concept_slug(value: str) -> str:
    """Return a deterministic path-safe slug, with a hash fallback for non-ASCII names."""
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    return slug or f"concept-{hashlib.sha256(concept_key(value).encode()).hexdigest()[:12]}"


def concept_index(records: list[ConceptRecord]) -> dict[str, set[str]]:
    """Map every canonical-name and explicit-alias key to matching slugs."""
    index: dict[str, set[str]] = defaultdict(set)
    for record in records:
        for value in [record.slug, record.name, *record.aliases]:
            index[concept_key(value)].add(record.slug)
    return dict(index)


def matching_slugs(item: EnrichedConcept, index: dict[str, set[str]]) -> set[str]:
    """Return exact matches; multiple slugs are an ambiguity, never auto-selected."""
    matches: set[str] = set()
    for value in [item.canonical_name, *item.aliases]:
        matches.update(index.get(concept_key(value), set()))
    return matches


def resolve_endpoint_id(kind: str, key: str, index: dict[str, set[str]]) -> str:
    """Resolve a unique concept alias, giving exact slugs precedence on collisions."""
    if kind == "concept":
        matches = index.get(concept_key(key), set())
        if len(matches) == 1:
            return next(iter(matches))
    return key


def shortlist_paper_relations(
    new_card: PaperCard, cards: list[PaperCard]
) -> list[PaperRelationCandidate]:
    """Reduce paper comparisons using citations and exact metadata overlap."""
    candidates: list[PaperRelationCandidate] = []
    for card in sorted(cards, key=lambda value: value.stable_id):
        if card.stable_id == new_card.stable_id:
            continue
        matched: dict[str, list[str]] = {}
        cited = bool(
            ({normalize_doi(item) for item in new_card.referenced_dois} - {None})
            & {normalize_doi(card.doi)}
            or ({normalize_arxiv_id(item) for item in new_card.referenced_arxiv_ids} - {None})
            & {normalize_arxiv_id(card.arxiv_id)}
        )
        if cited:
            matched["citation"] = [card.stable_id]
        fields = {
            "concepts": (new_card.concept_ids, card.concept_ids),
            "tasks": (new_card.tasks, card.tasks),
            "datasets": (new_card.datasets, card.datasets),
            "model_families": (new_card.model_families, card.model_families),
            "baselines": (new_card.baselines, card.baselines),
            "metrics": (new_card.metrics, card.metrics),
        }
        for name, (left, right) in fields.items():
            overlap = sorted(set(left) & set(right))
            if overlap:
                matched[name] = overlap
        strong_overlap = "citation" in matched or "concepts" in matched
        structured_overlap_count = len(set(matched) - {"citation", "concepts"})
        if matched and (strong_overlap or structured_overlap_count >= 2):
            candidates.append(
                PaperRelationCandidate(
                    source_id=new_card.stable_id,
                    target_id=card.stable_id,
                    reasons=sorted(matched),
                    matched_fields=matched,
                )
            )
    return candidates
