import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from paper_review.config import load_settings
from paper_review.knowledge.catalog import (
    concept_index,
    concept_key,
    concept_slug,
    matching_slugs,
    shortlist_paper_relations,
)
from paper_review.models import (
    AnalysisProvenance,
    ConceptContent,
    ConceptRecord,
    ConceptsCatalog,
    EnrichedConcept,
    PaperCard,
    RelationGenerationMethod,
    RelationsCatalog,
    RelationType,
    RelationVerificationStatus,
    ResearchRelation,
    ResearchRelationType,
)
from paper_review.rendering.wiki import WikiRenderer
from paper_review.wiki_pipeline import (
    WikiPipelineError,
    commit_staged,
    run_wiki,
    validate_relation_endpoints,
)


def _content(value: str = "설명") -> ConceptContent:
    return ConceptContent(
        overview_ko=value,
        why_needed_ko="필요",
        core_idea_ko="아이디어",
        formula_or_procedure_ko="확인되지 않음",
        example_ko="예시",
        uncertainty_ko="불확실",
    )


def _proposal(name: str, aliases: list[str]) -> EnrichedConcept:
    return EnrichedConcept(
        canonical_name=name,
        aliases=aliases,
        content=_content(),
        provenance=AnalysisProvenance.MODEL_BACKGROUND,
        confidence=0.5,
        paper_relation=RelationType.RELATED_BACKGROUND,
        paper_relation_description="배경",
    )


def _workspace(tmp_path: Path, *, empty_catalogs: bool = True) -> Path:
    root = Path.cwd()
    for relative in [
        "config",
        "analysis",
        "src/paper_review/rendering/templates",
    ]:
        shutil.copytree(root / relative, tmp_path / relative, dirs_exist_ok=True)
    shutil.copytree(Path(__file__).parent / "fixtures/w35", tmp_path, dirs_exist_ok=True)
    shutil.copytree(root / "catalog", tmp_path / "catalog", dirs_exist_ok=True)
    if empty_catalogs:
        (tmp_path / "catalog/concepts.json").write_text(
            ConceptsCatalog().model_dump_json(indent=2) + "\n"
        )
        (tmp_path / "catalog/relations.json").write_text(
            RelationsCatalog().model_dump_json(indent=2) + "\n"
        )
        for path in (tmp_path / "catalog/papers").glob("*.json"):
            path.unlink()
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "runs").mkdir(exist_ok=True)
    return tmp_path


def _hashes(root: Path) -> dict[str, str]:
    paths = [
        root / "catalog/concepts.json",
        root / "catalog/relations.json",
        root / "catalog/papers/arxiv-2608.16157-30bf922dbb.json",
        root / "knowledge/index.html",
        root / "knowledge/research-map.html",
        *sorted((root / "knowledge/concepts").glob("*.html")),
    ]
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths
    }


def test_concept_normalization_alias_merge_and_no_fuzzy_merge() -> None:
    record = ConceptRecord(
        slug="moe-serving",
        name="Mixture-of-Experts  Serving",
        aliases=["MoE"],
        html_path="knowledge/concepts/moe-serving.html",
    )
    index = concept_index([record])
    assert concept_key("ｍｏｅ") == concept_key("MoE")
    assert matching_slugs(_proposal("unrelated", ["moe"]), index) == {"moe-serving"}
    assert matching_slugs(_proposal("Mixture Expert Serving", []), index) == set()


def test_multiple_alias_matches_are_ambiguous() -> None:
    records = [
        ConceptRecord(slug="one", name="One", aliases=["shared"], html_path="one.html"),
        ConceptRecord(slug="two", name="Two", aliases=["shared"], html_path="two.html"),
    ]
    assert matching_slugs(_proposal("new", ["shared"]), concept_index(records)) == {"one", "two"}


def test_slug_is_safe_and_deterministic() -> None:
    assert concept_slug("Bandwidth Adaptive Execution") == "bandwidth-adaptive-execution"
    assert concept_slug("개념") == concept_slug("개념")
    assert "/" not in concept_slug("../개념")


def test_paper_relation_shortlist_priorities() -> None:
    old = PaperCard(
        stable_id="arxiv:1",
        title="Old",
        arxiv_id="2301.00001",
        concept_ids=["moe"],
        datasets=["AIME"],
    )
    new = PaperCard(
        stable_id="arxiv:2",
        title="New",
        referenced_arxiv_ids=["https://arxiv.org/abs/2301.00001v2"],
        concept_ids=["moe"],
        datasets=["AIME"],
    )
    candidates = shortlist_paper_relations(new, [old, new])
    assert len(candidates) == 1
    assert candidates[0].reasons == ["citation", "concepts", "datasets"]
    assert shortlist_paper_relations(new, [new]) == []


def test_one_broad_structured_overlap_does_not_create_shortlist() -> None:
    old = PaperCard(stable_id="arxiv:1", title="Old", model_families=["LLM"])
    new = PaperCard(stable_id="arxiv:2", title="New", model_families=["LLM"])
    assert shortlist_paper_relations(new, [old, new]) == []


def test_relation_endpoint_and_model_background_rules() -> None:
    relation = ResearchRelation(
        source_id="missing",
        target_id="concept",
        source_kind="paper",
        target_kind="concept",
        relation_type=ResearchRelationType.USES,
        generation_method=RelationGenerationMethod.MODEL_BACKGROUND,
        evidence="배경",
        confidence=0.5,
        verification_status=RelationVerificationStatus.VERIFIED,
    )
    with pytest.raises(WikiPipelineError, match="endpoint"):
        validate_relation_endpoints([relation], [], [])
    with pytest.raises(WikiPipelineError, match="verified"):
        validate_relation_endpoints(
            [relation],
            [ConceptRecord(slug="concept", name="C", html_path="c.html")],
            [PaperCard(stable_id="missing", title="P")],
        )


def test_wiki_repeat_is_idempotent_and_processed_catalog_unchanged(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    settings = load_settings(root / "config/settings.yaml")
    processed_before = hashlib.sha256(
        (root / "catalog/processed_items.json").read_bytes()
    ).hexdigest()

    def clock() -> datetime:
        return datetime(2030, 1, 2, tzinfo=UTC)

    concepts_path = root / "catalog/concepts.json"
    original = concepts_path.read_bytes()
    snapshot = concepts_path.parent / "snapshots" / f"{hashlib.sha256(original).hexdigest()}.json"
    assert not snapshot.exists()
    run_wiki(root, settings, "2026-W35", "2608.16157", clock=clock)
    assert concepts_path.read_bytes() != original
    assert not snapshot.exists()
    first = _hashes(root)
    run_wiki(root, settings, "2026-W35", "2608.16157", clock=clock)
    assert _hashes(root) == first
    assert (
        hashlib.sha256((root / "catalog/processed_items.json").read_bytes()).hexdigest()
        == processed_before
    )
    concepts = json.loads((root / "catalog/concepts.json").read_text())["concepts"]
    relations = json.loads((root / "catalog/relations.json").read_text())["relations"]
    assert len(concepts) == len({item["slug"] for item in concepts}) == 3
    assert len(relations) == 4
    assert not [item for item in relations if item["source_kind"] == item["target_kind"] == "paper"]
    card = json.loads((root / "catalog/papers/arxiv-2608.16157-30bf922dbb.json").read_text())
    assert card["baselines"] == ["llama.cpp", "Ollama", "KTransformers", "MoE-Infinity"]
    assert "PowerInfer-2" not in card["baselines"] and "AirLLM" not in card["baselines"]
    assert card["published_date"] == "2026-08-17"
    assert card["html_path"] == "reports/2026-W35/papers/arxiv-2608.16157-30bf922dbb.html"
    semantic = next(item for item in concepts if item["slug"] == "semantic-aware-state-caching")
    assert semantic["prerequisites"] == []
    run_record = json.loads((root / "runs/wiki/2026-W35.json").read_text())
    assert run_record["changed_files"] == [] and run_record["idempotent"] is True


def test_invalid_artifact_leaves_catalog_unchanged(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    before = (root / "catalog/concepts.json").read_bytes()
    path = root / "analysis/arxiv-2608.16157-30bf922dbb/concept-enrichment.json"
    payload = json.loads(path.read_text())
    payload["analysis_sha256"] = "0" * 64
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(WikiPipelineError, match="SHA"):
        run_wiki(root, load_settings(root / "config/settings.yaml"), "2026-W35", "2608.16157")
    assert (root / "catalog/concepts.json").read_bytes() == before


@pytest.mark.parametrize("use_alias", [False, True])
def test_republication_preserves_verified_relation(tmp_path: Path, use_alias: bool) -> None:
    root = _workspace(tmp_path, empty_catalogs=False)
    path = root / "catalog/relations.json"
    catalog = json.loads(path.read_bytes())
    slug = "mixture-of-experts-serving"
    relation = next(
        r
        for r in catalog["relations"]
        if r["source_id"] == "arxiv:2608.16157" and r["target_id"] == slug
    )
    if use_alias:
        relation["target_id"] = "MoE serving"
        path.write_text(json.dumps(catalog))
    else:
        artifact_path = root / "analysis/arxiv-2608.16157-30bf922dbb/concept-enrichment.json"
        artifact = json.loads(artifact_path.read_bytes())
        proposal = next(
            p for p in artifact["concepts"] if p["canonical_name"] == "Mixture-of-Experts serving"
        )
        proposal.update(
            paper_relation="related_background", provenance="model_background", evidence=[]
        )
        artifact_path.write_text(json.dumps(artifact))

    run_wiki(root, load_settings(root / "config/settings.yaml"), "2026-W35", "2608.16157")
    assert relation in json.loads(path.read_bytes())["relations"]
    graph = json.loads((root / "knowledge/graph.json").read_bytes())
    (edge,) = [
        e
        for e in graph["edges"]
        if (e["source"], e["target"], e["relation_type"])
        == ("paper:arxiv:2608.16157", f"concept:{slug}", "uses")
    ]
    assert edge["verification_status"] == "verified"
    assert edge["sources"][0]["reference"]["excerpt"] == relation["evidence_refs"][0]["excerpt"]
    assert relation["evidence"] in (root / f"knowledge/concepts/{slug}.html").read_text()


def test_existing_human_content_is_not_overwritten(tmp_path: Path) -> None:
    root = _workspace(tmp_path, empty_catalogs=False)
    catalog_path = root / "catalog/concepts.json"
    catalog = ConceptsCatalog.model_validate_json(catalog_path.read_text())
    target = next(item for item in catalog.concepts if item.slug == "mixture-of-experts-serving")
    target.content = _content("사람이 고친 설명")
    target.creation_method = "human"
    target.related_concepts = ["bandwidth-adaptive-execution"]
    catalog_path.write_text(catalog.model_dump_json(indent=2) + "\n")
    run_wiki(root, load_settings(root / "config/settings.yaml"), "2026-W35", "2608.16157")
    updated = ConceptsCatalog.model_validate_json(catalog_path.read_text())
    target = next(item for item in updated.concepts if item.slug == "mixture-of-experts-serving")
    assert target.content is not None and target.content.overview_ko == "사람이 고친 설명"
    assert target.related_concepts == ["bandwidth-adaptive-execution"]


def test_commit_failure_rolls_back_all_replaced_files(tmp_path: Path) -> None:
    root = tmp_path / "root"
    staged = tmp_path / "staged"
    for base, one, two in [(root, "old-one", "old-two"), (staged, "new-one", "new-two")]:
        base.mkdir()
        (base / "one.txt").write_text(one)
        (base / "two.txt").write_text(two)
    calls = 0

    def fail_second(source: Path, target: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("injected")
        source.replace(target)

    with pytest.raises(WikiPipelineError, match="원자 반영"):
        commit_staged(staged, root, [Path("one.txt"), Path("two.txt")], fail_second)
    assert (root / "one.txt").read_text() == "old-one"
    assert (root / "two.txt").read_text() == "old-two"


def test_renderer_escapes_external_text_and_uses_relative_links(tmp_path: Path) -> None:
    concept = ConceptRecord(
        slug="safe",
        name="<script>alert(1)</script>",
        content=_content("<b>unsafe</b>"),
        html_path="knowledge/concepts/safe.html",
    )
    WikiRenderer(Path("src/paper_review/rendering/templates")).render(
        tmp_path, [concept], [], [], []
    )
    index = (tmp_path / "index.html").read_text()
    detail = (tmp_path / "concepts/safe.html").read_text()
    assert "&lt;script&gt;" in index and "<script>" not in index
    assert "&lt;b&gt;unsafe&lt;/b&gt;" in detail
    assert 'href="../index.html"' in detail
