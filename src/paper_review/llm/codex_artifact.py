"""Local provider for analysis artifacts authored by the active Codex session."""

import hashlib
import json
from pathlib import Path

from paper_review.llm.base import LLMError, StructuredRequest, StructuredResponse
from paper_review.models import PaperAnalysisContent, SectionAnalysisCollection, TokenUsage
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import load_model, resolve_in_workspace


class CodexArtifactProvider:
    """Serve checked local Codex outputs through the existing validation boundary."""

    name = "codex_artifact"
    model = "codex-session"
    reasoning_effort = "not_recorded"
    supports_repair = False

    def __init__(self, workspace: Path, artifact_root: Path, stable_id: str) -> None:
        directory = resolve_in_workspace(
            workspace,
            artifact_root / stable_path_slug(stable_id),
        )
        section_path = resolve_in_workspace(directory, Path("section-analyses.json"))
        paper_path = resolve_in_workspace(directory, Path("paper-analysis.json"))
        self.sections = load_model(section_path, SectionAnalysisCollection)
        self.paper = load_model(paper_path, PaperAnalysisContent)
        digest = hashlib.sha256()
        digest.update(section_path.read_bytes())
        digest.update(b"\0")
        digest.update(paper_path.read_bytes())
        self.cache_identity = digest.hexdigest()

    def generate(self, request: StructuredRequest) -> StructuredResponse:
        """Return a local validated artifact; this method performs no model or network call."""
        if request.schema_name == "section_batch_analysis":
            batch_index = json.loads(request.input_text)["batch_index"]
            item = next(
                (value for value in self.sections.items if value.batch_index == batch_index), None
            )
            if item is None:
                raise LLMError(f"Codex artifact에 batch {batch_index}가 없습니다")
            payload = item.model_dump(mode="json")
        elif request.schema_name == "paper_analysis_content":
            payload = self.paper.model_dump(mode="json")
        else:
            raise LLMError("Codex artifact는 자동 repair를 수행하지 않습니다")
        return StructuredResponse(payload, TokenUsage(), f"local:{self.cache_identity[:12]}")
