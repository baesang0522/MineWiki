import json
from pathlib import Path

from paper_review.knowledge.topics import TopicResponse, load_topics, stage_topics
from paper_review.models import ConceptsCatalog
from paper_review.storage.json_store import atomic_write_model, load_model


def test_catalog_covers_all_original_tags_and_concepts() -> None:
    catalog = load_topics(Path.cwd())
    assert catalog is not None
    concepts = load_model(Path("data/concepts.json"), ConceptsCatalog).concepts
    catalog.validate_links(concepts)
    graph = json.loads(Path("wiki/graph.json").read_bytes())
    edges = {(e["source"], e["target"]): e for e in graph["edges"]}
    llm = edges["topic:llm", "topic:language-model"]
    assert llm["sources"][0]["field"] == "content.example_ko"
    assert "LLM" in llm["sources"][0]["value"]
    for old, review in catalog.reviews.items():
        target = f"topic:{review.target}"
        assert graph["redirects"].get(f"topic:{old}", f"topic:{old}") == target
        assert old in graph["nodes"][target]["aliases"]
    for link in catalog.links:
        edge = edges[f"concept:{link.concept}", f"topic:{link.topic}"]
        assert edge["sources"][0]["field"].startswith("content.")
        assert "개념의 주제 태그" not in edge["reason"]
        assert edge["verification_status"] == "suggested"
    assert all(
        node["topic"]["definition"] and node["materials"]
        for key, node in graph["nodes"].items()
        if key.startswith("topic:")
    )
    schema = Path("src/paper_review/resources/schemas/topics.json")
    assert json.loads(schema.read_bytes()) == TopicResponse.model_json_schema()


def test_approved_spellings_and_ambiguous_memory(tmp_path: Path) -> None:
    root = Path.cwd()
    catalog = load_topics(root)
    assert catalog is not None
    concepts = load_model(root / "data/concepts.json", ConceptsCatalog).concepts
    examples = {
        "LLM": "llm",
        "Large Language Model": "llm",
        " reinforcement_learning ": "reinforcement-learning",
        "강화학습": "reinforcement-learning",
        "MoE": "mixture-of-experts",
        "mixture OF experts": "mixture-of-experts",
        "agent": "agent",
        "agents": "agent",
    }
    probe = concepts[0].model_copy(update={"slug": "probe", "tags": list(examples)})
    atomic_write_model(tmp_path / "data/topics.json", catalog)
    stage = tmp_path / "stage"
    staged, task = stage_topics(
        tmp_path, stage, [*concepts, probe], "2026-W51", Path("answer.json")
    )
    assert task is None and staged
    assert {link.tag: link.topic for link in staged.links if link.concept == "probe"} == examples
    for slug, description in (
        ("hardware", "메모리 칩의 용량"),
        ("assistant", "에이전트의 대화 기억"),
    ):
        record = probe.model_copy(deep=True, update={"slug": slug, "tags": ["memory"]})
        record.content.overview_ko = description
        concepts.append(record)
    _, task = stage_topics(tmp_path, stage, concepts, "2026-W51", Path("answer.json"))
    assert task
    questions = json.loads(task.inputs["questions"])
    assert [q["concept"] for q in questions] == ["hardware", "assistant"]
    assert all("memory" in q["candidates"] and q["overview"] for q in questions)


def test_reviewed_acronym_is_reused(tmp_path: Path) -> None:
    example = load_model(Path("data/concepts.json"), ConceptsCatalog).concepts[0]
    example.tags = ["RAG"]
    example.content.overview_ko = "관련 문서를 검색해 답변 생성에 사용한다."
    response = Path("topics.json")
    stage = tmp_path / "stage"
    _, task = stage_topics(tmp_path, stage, [example], "2026-W50", response)
    assert task
    answer = {
        "input_sha256": task.inputs["input_sha256"],
        "new_topics": {
            "retrieval-augmented-generation": {
                "name": "Retrieval-Augmented Generation",
                "ko": "검색 증강 생성",
                "aliases": [],
                "definition": "검색 결과를 활용해 답변을 만드는 기법이다.",
                "simple": "찾은 문서를 읽고 대답한다.",
                "importance": "답변의 근거를 추적할 수 있다.",
                "example": "제품 설명서를 찾아 사용법을 답한다.",
            }
        },
        "decisions": [
            {
                "concept": example.slug,
                "tag": "RAG",
                "topic": "retrieval-augmented-generation",
                "register_alias": True,
                "reason": "검색한 문서를 답변의 입력으로 쓴다.",
                "excerpt": example.content.overview_ko,
            }
        ],
    }
    (tmp_path / response).write_text(json.dumps(answer))
    catalog, task = stage_topics(tmp_path, stage, [example], "2026-W50", response)
    assert not task and catalog
    other = example.model_copy(
        update={"slug": "other", "tags": ["rag", "Retrieval Augmented Generation"]}
    )
    refreshed, task = stage_topics(stage, tmp_path / "next", [example, other], "2026-W51", response)
    assert not task and refreshed
    assert {link.topic for link in refreshed.links} == {"retrieval-augmented-generation"}
