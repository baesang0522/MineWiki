import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from paper_review import study_guide
from paper_review.models import (
    ConceptsCatalog,
    ExtractedPaperRecord,
    ExtractionRunRecord,
    StudyGuide,
)
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import load_model
from paper_review.study_guide import (
    StudyGuideError,
    clean_display_text,
    display_evidence,
    validate_study_guide,
)

PROJECT_ROOT = Path(__file__).parents[1]
W35_FIXTURES = Path(__file__).parent / "fixtures/w35"


def _guides() -> list[tuple[StudyGuide, ExtractedPaperRecord, Path]]:
    extraction = load_model(W35_FIXTURES / "runs/extraction/2026-W35.json", ExtractionRunRecord)
    values: list[tuple[StudyGuide, ExtractedPaperRecord, Path]] = []
    for extracted in extraction.successful:
        safe_id = stable_path_slug(extracted.document.stable_id)
        base = PROJECT_ROOT / "analysis" / safe_id
        values.append((load_model(base / "study-guide.json", StudyGuide), extracted, base))
    return values


def _validate(guide: StudyGuide, extracted: ExtractedPaperRecord, base: Path) -> None:
    safe_id = stable_path_slug(guide.stable_id)
    concepts = load_model(PROJECT_ROOT / "catalog/concepts.json", ConceptsCatalog)
    validate_study_guide(
        guide,
        document_path=W35_FIXTURES / f"cache/documents/{safe_id}/document.json",
        analysis_path=base / "paper-analysis.json",
        paper_card_path=PROJECT_ROOT / f"catalog/papers/{safe_id}.json",
        concept_catalog_path=PROJECT_ROOT / "catalog/concepts.json",
        document=extracted.document,
        concept_slugs={item.slug for item in concepts.concepts},
    )


def test_all_five_canonical_guides_validate_with_distinct_types() -> None:
    values = _guides()
    assert len(values) == 5
    assert len({guide.paper_type for guide, _, _ in values}) == 5
    for guide, extracted, base in values:
        quality = validate_study_guide(
            guide,
            document_path=W35_FIXTURES
            / f"cache/documents/{stable_path_slug(guide.stable_id)}/document.json",
            analysis_path=base / "paper-analysis.json",
            paper_card_path=PROJECT_ROOT
            / f"catalog/papers/{stable_path_slug(guide.stable_id)}.json",
            concept_catalog_path=PROJECT_ROOT / "catalog/concepts.json",
            document=extracted.document,
            concept_slugs={
                item.slug
                for item in load_model(
                    PROJECT_ROOT / "catalog/concepts.json", ConceptsCatalog
                ).concepts
            },
        )
        assert quality.explanation_blocks >= 40
        assert len(quality.section_orders) >= 8


def test_schema_requires_canonical_blocks_and_flow() -> None:
    guide, _, _ = _guides()[0]
    payload = guide.model_dump(mode="json")
    payload.pop("author_conclusion")
    with pytest.raises(ValidationError):
        StudyGuide.model_validate(payload)
    payload = guide.model_dump(mode="json")
    payload["flow_nodes"] = []
    with pytest.raises(ValidationError):
        StudyGuide.model_validate(payload)
    schema = StudyGuide.model_json_schema()
    assert schema["additionalProperties"] is False
    assert "paper_type" in schema["required"]


def test_display_evidence_removes_extractor_latex_without_changing_raw() -> None:
    guide, _, _ = next(item for item in _guides() if item[0].stable_id == "arxiv:2608.16157")
    raw = guide.core_idea[0].evidence[0]
    raw_text = raw.excerpt
    display = display_evidence(raw)
    assert raw.excerpt == raw_text
    assert not any(
        marker in f"{display.excerpt} {display.section_title}"
        for marker in (r"\star", r"\times", r"\mathcal", r"\mathrm", r"\displaystyle")
    )
    assert clean_display_text(r"q ⋆ q\star Policy, E E experts, \mathcal{M}, \times") == (
        "q* Policy, E experts, M, ×"
    )


def test_guide_rejects_hash_latex_shallow_method_and_bad_flow() -> None:
    guide, extracted, base = _guides()[0]
    with pytest.raises(StudyGuideError, match="SHA"):
        _validate(guide.model_copy(update={"analysis_sha256": "0" * 64}), extracted, base)
    latex = guide.model_copy(deep=True)
    latex.quick_read.body_ko += r" \mathcal{M}"
    with pytest.raises(StudyGuideError, match="LaTeX"):
        _validate(latex, extracted, base)
    shallow = guide.model_copy(deep=True)
    shallow.method_or_argument_walkthrough[0].body_ko = "짧은 설명이다."
    with pytest.raises(StudyGuideError, match="충분히"):
        _validate(shallow, extracted, base)
    edge = guide.model_copy(deep=True)
    edge.flow_edges[0].target_id = "missing"
    with pytest.raises(StudyGuideError, match="endpoint"):
        _validate(edge, extracted, base)


def test_white_paper_rejects_fake_numeric_result() -> None:
    guide, extracted, base = next(
        item for item in _guides() if item[0].stable_id == "arxiv:2608.25924"
    )
    invalid = guide.model_copy(deep=True)
    invalid.result_interpretations[0].reported_value = "99%"
    with pytest.raises(StudyGuideError):
        _validate(invalid, extracted, base)


def test_grounded_and_background_provenance_contracts_remain_strict() -> None:
    guide, _, _ = _guides()[0]
    payload = json.loads(guide.model_dump_json())
    payload["quick_read"]["evidence"] = []
    with pytest.raises(ValidationError, match="requires evidence"):
        StudyGuide.model_validate(payload)
    payload = json.loads(guide.model_dump_json())
    background = next(
        item
        for item in payload["prerequisite_explanations"]
        if item["provenance"] == "model_background"
    )
    background["evidence"] = [guide.quick_read.evidence[0].model_dump(mode="json")]
    with pytest.raises(ValidationError):
        StudyGuide.model_validate(payload)


def test_new_paper_profile_keeps_depth_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    guide, extracted, base = _guides()[0]
    monkeypatch.delitem(study_guide._PROFILES, guide.stable_id)
    _validate(guide, extracted, base)
    shallow = guide.model_copy(deep=True)
    shallow.method_or_argument_walkthrough[0].body_ko = "짧은 설명이다."
    with pytest.raises(StudyGuideError, match="충분히"):
        _validate(shallow, extracted, base)


def test_catalog_snapshot_is_hash_checked(tmp_path: Path) -> None:
    guide, extracted, base = _guides()[0]
    catalog_path = tmp_path / "concepts.json"
    catalog_path.write_bytes((PROJECT_ROOT / "catalog/concepts.json").read_bytes() + b"\n")
    snapshot = tmp_path / "snapshots" / f"{guide.concept_catalog_sha256}.json"
    snapshot.parent.mkdir()
    original = PROJECT_ROOT / "catalog" / "snapshots" / snapshot.name
    if not original.exists():
        original = PROJECT_ROOT / "catalog/concepts.json"
    snapshot.write_bytes(original.read_bytes())

    def validate() -> None:
        validate_study_guide(
            guide,
            document_path=W35_FIXTURES / extracted.document_path,
            analysis_path=base / "paper-analysis.json",
            paper_card_path=PROJECT_ROOT
            / "catalog/papers"
            / f"{stable_path_slug(guide.stable_id)}.json",
            concept_catalog_path=catalog_path,
            document=extracted.document,
            concept_slugs={
                item.slug for item in load_model(catalog_path, ConceptsCatalog).concepts
            },
        )

    validate()
    snapshot.write_bytes(snapshot.read_bytes() + b"\n")
    with pytest.raises(StudyGuideError, match="SHA"):
        validate()
