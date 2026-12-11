"""Workspace-confined raw document and normalized extraction storage."""

import hashlib
import os
import re
import tempfile
from pathlib import Path

from paper_review.models import DocumentManifest, PaperDocument
from paper_review.storage.json_store import atomic_write_model, load_model, resolve_in_workspace


def stable_path_slug(stable_id: str) -> str:
    """Create a traversal-safe readable slug with a collision-resistant suffix."""
    readable = re.sub(r"[^a-zA-Z0-9._-]+", "-", stable_id).strip(".-") or "paper"
    return f"{readable[:80]}-{hashlib.sha256(stable_id.encode()).hexdigest()[:10]}"


class DocumentStore:
    """Persist raw source, manifest, and document JSON atomically inside workspace."""

    def __init__(self, workspace: Path, relative_root: Path) -> None:
        self.workspace = workspace.resolve()
        self.root = resolve_in_workspace(self.workspace, relative_root)

    def directory(self, stable_id: str) -> Path:
        """Return the safe paper directory without trusting the identifier as a path."""
        return resolve_in_workspace(
            self.workspace, self.root.relative_to(self.workspace) / stable_path_slug(stable_id)
        )

    def load(
        self, stable_id: str, *, source_directory: Path | None = None
    ) -> tuple[DocumentManifest, bytes, PaperDocument | None] | None:
        """Load a complete manifest/raw pair and optional validated document."""
        directory = (
            self.directory(stable_id)
            if source_directory is None
            else resolve_in_workspace(self.workspace, source_directory)
        )
        try:
            manifest = load_model(
                resolve_in_workspace(directory, Path("manifest.json")), DocumentManifest
            )
            raw = resolve_in_workspace(directory, Path(self.source_filename(manifest))).read_bytes()
        except (OSError, RuntimeError):
            return None
        if (
            manifest.stable_id != stable_id
            or len(raw) != manifest.source_bytes
            or hashlib.sha256(raw).hexdigest() != manifest.source_sha256
        ):
            return None
        document: PaperDocument | None
        try:
            document = load_model(
                resolve_in_workspace(directory, Path("document.json")), PaperDocument
            )
            if (
                document.stable_id != stable_id
                or document.source_sha256 != manifest.source_sha256
                or document.source_url != manifest.source_url
                or document.source != manifest.source
                or document.parser_name != manifest.parser_name
                or document.parser_version != manifest.parser_version
            ):
                document = None
        except RuntimeError:
            document = None
        return manifest, raw, document

    def save(self, manifest: DocumentManifest, raw: bytes, document: PaperDocument) -> Path:
        """Atomically persist source bytes before validated JSON metadata."""
        directory = self.directory(manifest.stable_id)
        directory.mkdir(parents=True, exist_ok=True)
        self._atomic_bytes(directory / self.source_filename(manifest), raw)
        atomic_write_model(directory / "document.json", document)
        atomic_write_model(directory / "manifest.json", manifest)
        return directory / "document.json"

    @staticmethod
    def source_filename(manifest: DocumentManifest) -> str:
        """Map a validated source enum to its fixed raw filename."""
        return {
            "huggingface_markdown": "source.md",
            "arxiv_html": "source.html",
            "arxiv_pdf": "source.pdf",
        }[manifest.source.value]

    @staticmethod
    def _atomic_bytes(path: Path, body: bytes) -> None:
        descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
