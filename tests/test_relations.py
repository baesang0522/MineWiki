from pathlib import Path

from paper_review.models import RelationsCatalog
from paper_review.storage.json_store import load_model


def test_relation_and_paper_catalog_scaffolding_is_valid() -> None:
    catalog = load_model(Path("catalog/relations.json"), RelationsCatalog)

    assert all(relation.source_id != relation.target_id for relation in catalog.relations)
    assert not [
        relation
        for relation in catalog.relations
        if relation.source_kind == relation.target_kind == "paper"
    ]
    assert Path("catalog/papers").is_dir()
    research_map = Path("knowledge/research-map.html").read_text(encoding="utf-8")
    assert "paper→paper 관계: 0건" in research_map
