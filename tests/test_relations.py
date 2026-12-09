import json
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from paper_review.knowledge.graph import build_graph
from paper_review.models import (
    ConceptRecord,
    EvidenceReference,
    PaperCard,
    RelationsCatalog,
    ResearchRelation,
)
from paper_review.rendering.wiki import WikiRenderer
from paper_review.storage.json_store import load_model
from paper_review.wiki_pipeline import WikiPipelineError, validate_relation_endpoints


def test_source_catalog_has_no_self_relations() -> None:
    catalog = load_model(Path("catalog/relations.json"), RelationsCatalog)
    assert all(
        (r.source_kind, r.source_id) != (r.target_kind, r.target_id) for r in catalog.relations
    )
    relation = catalog.relations[0].model_copy(
        update={"source_kind": "paper", "target_kind": "paper", "source_id": "p", "target_id": "p"}
    )
    with pytest.raises(WikiPipelineError, match="자기참조"):
        validate_relation_endpoints([relation], [], [PaperCard(stable_id="p", title="P")])


def test_published_graph_has_cross_week_links() -> None:
    graph = json.loads(Path("knowledge/graph.json").read_bytes())
    paper_edges = [
        e
        for e in graph["edges"]
        if e["source"].startswith("paper:") and e["target"].startswith("paper:")
    ]
    assert any(
        graph["nodes"][e["source"]]["week"] != graph["nodes"][e["target"]]["week"]
        for e in paper_edges
    )
    assert all(
        e["source"] in graph["nodes"]
        and e["target"] in graph["nodes"]
        and e["sources"]
        and e["reason"]
        for e in graph["edges"]
    )
    assert (
        f"paper→paper 관계: {len(paper_edges)}건" in Path("knowledge/research-map.html").read_text()
    )


def test_cross_week_graph_requires_evidence_and_is_deterministic(tmp_path: Path) -> None:
    ref = EvidenceReference(
        section_order=0,
        section_title="Evaluation",
        source="arxiv_html",
        excerpt="We evaluate on Dataset A.",
        line_start=1,
        line_end=1,
        confidence=1,
        rationale="Named evaluation dataset",
    )
    old, new, unsupported = [
        PaperCard(
            stable_id=key,
            title=key,
            html_path=f"reports/{week}/papers/{key}.html",
            datasets=["Dataset A"],
            field_evidence={"datasets": [ref]} if supported else {},
        )
        for key, week, supported in [
            ("old", "2026-W35", True),
            ("new", "2026-W38", True),
            ("other", "2026-W39", False),
        ]
    ]
    renderer = WikiRenderer(Path("src/paper_review/rendering/templates"))
    renderer.render(tmp_path, [], [], [new, unsupported, old], [])
    path = tmp_path / "graph.json"
    first = path.read_bytes()
    graph = json.loads(first)
    (edge,) = graph["edges"]
    assert {edge["source"], edge["target"]} == {"paper:new", "paper:old"}
    assert edge["verification_status"] == "suggested"
    assert {s["record"] for s in edge["sources"]} == {"paper:new", "paper:old"}
    assert "Dataset A" in edge["reason"]
    assert "reports/2026-W35/papers/old.html" in (tmp_path / "research-map.html").read_text()
    page = BeautifulSoup((tmp_path / "research-map.html").read_bytes(), "html.parser")
    assert page.find(id="node-paper:old").a["href"] == "../reports/2026-W35/papers/old.html"
    relation = page.select_one("#relations [data-source][data-target]")
    assert {relation["data-source"], relation["data-target"]} == {"paper:old", "paper:new"}
    assert relation["data-status"] == "suggested"
    assert "Evaluation" in relation.get_text() and "Dataset A" in relation.get_text()
    assert page.select_one("#map-canvas") and page.select_one("form[role=search]")
    renderer.render(tmp_path, [], [], [old, unsupported, new], [])
    assert path.read_bytes() == first


def test_map_preserves_detail_fragments_and_omits_nonlocal_links(tmp_path: Path) -> None:
    renderer = WikiRenderer(Path("src/paper_review/rendering/templates"))
    cards = [
        PaperCard(stable_id=key, title=key, html_path=path)
        for key, path in [
            ("local", "reports/paper guide.html#요약"),
            ("outside", "../outside.html"),
            ("abs", "/private/report.html"),
            ("external", "https://example.org/report.html"),
            ("unpublished", None),
        ]
    ]
    renderer.render_graph(tmp_path, [], [], cards, [])
    page = BeautifulSoup((tmp_path / "research-map.html").read_bytes(), "html.parser")
    assert [a["href"] for a in page.select("#records a")] == [
        "../reports/paper%20guide.html#%EC%9A%94%EC%95%BD"
    ]
    assert len(page.select("#records li")) == len(cards)


def test_ambiguous_alias_dangling_endpoint_and_missing_evidence_are_not_exported() -> None:
    concepts = [
        ConceptRecord(slug=key, name=key, aliases=aliases, html_path=f"{key}.html")
        for key, aliases in [("one", ["Shared", "former"]), ("two", ["Shared"])]
    ]
    base = ResearchRelation(
        source_kind="paper",
        source_id="p",
        target_kind="concept",
        target_id="former",
        relation_type="uses",
        generation_method="model_background",
        verification_status="suggested",
        evidence="편집자가 정리한 배경",
        confidence=0.5,
    )
    relations = [
        base,
        base.model_copy(update={"target_id": "Shared"}),
        base.model_copy(update={"target_id": "missing"}),
        base.model_copy(
            update={
                "target_id": "two",
                "verification_status": "verified",
                "generation_method": "paper_evidence",
            }
        ),
    ]
    graph = build_graph(concepts, relations, [PaperCard(stable_id="p", title="P")], [])
    assert [(e.target, e.verification_status) for e in graph.edges] == [
        ("concept:one", "suggested")
    ]
    assert len(graph.warnings) == 4


def test_forward_citation_and_reviewed_relation_precedence() -> None:
    old = PaperCard(
        stable_id="z",
        title="Old",
        arxiv_id="2301.00001",
        doi="10.1234/example",
        html_path="reports/2023-W01/papers/z.html",
    )
    new = PaperCard(
        stable_id="a",
        title="New",
        referenced_arxiv_ids=["2301.00001v2", "2301.00001v1"],
        referenced_dois=["10.1234/example"],
        html_path="reports/2024-W01/papers/a.html",
    )
    (citation,) = build_graph([], [], [old, new], []).edges
    assert (citation.source, citation.target, citation.relation_type) == (
        "paper:a",
        "paper:z",
        "cites",
    )
    assert [(s.field, s.value) for s in citation.sources if s.record == "paper:a"] == [
        ("referenced_arxiv_ids", "2301.00001v1"),
        ("referenced_arxiv_ids", "2301.00001v2"),
        ("referenced_dois", "10.1234/example"),
    ]
    assert [(s.field, s.value) for s in citation.sources if s.record == "paper:z"] == [
        ("arxiv_id", "2301.00001"),
        ("doi", "10.1234/example"),
    ]

    ref = EvidenceReference(
        section_order=0,
        section_title="Methods",
        source="arxiv_html",
        excerpt="We extend the previous method.",
        line_start=1,
        line_end=1,
        confidence=1,
        rationale="Explicit attribution",
    )
    reviewed = ResearchRelation(
        source_id="a",
        target_id="z",
        relation_type="extends",
        verification_status="verified",
        generation_method="paper_evidence",
        evidence=ref.excerpt,
        evidence_refs=[ref],
        confidence=1,
    )
    (edge,) = build_graph([], [reviewed], [old, new], []).edges
    assert (edge.relation_type, edge.verification_status) == ("extends", "verified")
    assert edge.sources[0].reference == ref
