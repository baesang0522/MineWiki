"""Successful Phase 3 analysis cache with exact identity and atomic files."""

import hashlib
import json
from pathlib import Path

from paper_review.models import (
    AnalysisCacheManifest,
    PaperAnalysis,
    SectionAnalysisCollection,
)
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.json_store import atomic_write_model, load_model, resolve_in_workspace


def analysis_cache_key(parts: dict[str, str]) -> str:
    """Hash sorted, explicit cache identity fields without secrets or timestamps."""
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


class AnalysisStore:
    """Load/save only complete validated analysis triples inside the workspace."""

    def __init__(self, workspace: Path, relative_root: Path) -> None:
        self.workspace = workspace.resolve()
        self.root = resolve_in_workspace(self.workspace, relative_root)

    def directory(self, stable_id: str, cache_key: str) -> Path:
        """Return a traversal-safe paper/key directory."""
        return resolve_in_workspace(
            self.workspace,
            self.root.relative_to(self.workspace) / stable_path_slug(stable_id) / cache_key,
        )

    def load(
        self, stable_id: str, cache_key: str
    ) -> tuple[AnalysisCacheManifest, SectionAnalysisCollection, PaperAnalysis] | None:
        """Return a success cache only when all three validated files exist."""
        directory = self.directory(stable_id, cache_key)
        try:
            manifest = load_model(directory / "manifest.json", AnalysisCacheManifest)
            sections = load_model(directory / "section-analyses.json", SectionAnalysisCollection)
            analysis = load_model(directory / "paper-analysis.json", PaperAnalysis)
        except RuntimeError:
            return None
        if manifest.cache_key != cache_key or manifest.stable_id != stable_id:
            return None
        return manifest, sections, analysis

    def save(
        self,
        manifest: AnalysisCacheManifest,
        sections: SectionAnalysisCollection,
        analysis: PaperAnalysis,
    ) -> Path:
        """Write payloads first and success manifest last so failures are never cache hits."""
        directory = self.directory(manifest.stable_id, manifest.cache_key)
        directory.mkdir(parents=True, exist_ok=True)
        atomic_write_model(directory / "section-analyses.json", sections)
        atomic_write_model(directory / "paper-analysis.json", analysis)
        atomic_write_model(directory / "manifest.json", manifest)
        return directory
