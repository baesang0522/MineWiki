"""Raw HTTP response cache that never persists request credentials."""

import hashlib
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class HttpCacheMetadata(BaseModel):
    """Safe metadata stored beside one raw HTTP response body."""

    model_config = ConfigDict(extra="forbid")

    request_url: str
    status: int
    retrieved_at: datetime
    content_type: str
    etag: str | None = None
    last_modified: str | None = None
    parser_version: str


class CachedBody(BaseModel):
    """Body bytes and validated metadata returned on a cache hit."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    body: bytes
    metadata: HttpCacheMetadata


class HttpResponseCache:
    """Store source responses under deterministic, opaque request keys."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def request_key(source: str, safe_url: str, parser_version: str) -> str:
        """Build a filesystem-safe hash without exposing URL query values."""
        value = f"{source}\n{safe_url}\n{parser_version}".encode()
        return hashlib.sha256(value).hexdigest()[:24]

    def load(
        self, source: str, safe_url: str, parser_version: str, suffix: str
    ) -> CachedBody | None:
        """Return a complete cached response or ``None`` for a miss/corrupt entry."""
        directory = self.root / source / self.request_key(source, safe_url, parser_version)
        body_path = directory / f"body.{suffix}"
        metadata_path = directory / "metadata.json"
        try:
            metadata = HttpCacheMetadata.model_validate_json(metadata_path.read_text("utf-8"))
            body = body_path.read_bytes()
        except (OSError, ValueError):
            return None
        return CachedBody(body=body, metadata=metadata)

    def store(
        self,
        source: str,
        safe_url: str,
        parser_version: str,
        suffix: str,
        body: bytes,
        status: int,
        content_type: str,
        etag: str | None,
        last_modified: str | None,
    ) -> CachedBody:
        """Atomically store raw bytes and credential-free response metadata."""
        directory = self.root / source / self.request_key(source, safe_url, parser_version)
        directory.mkdir(parents=True, exist_ok=True)
        metadata = HttpCacheMetadata(
            request_url=safe_url,
            status=status,
            retrieved_at=datetime.now(UTC),
            content_type=content_type,
            etag=etag,
            last_modified=last_modified,
            parser_version=parser_version,
        )
        self._atomic_write(directory / f"body.{suffix}", body)
        self._atomic_write(
            directory / "metadata.json",
            (metadata.model_dump_json(indent=2) + "\n").encode(),
        )
        return CachedBody(body=body, metadata=metadata)

    @staticmethod
    def _atomic_write(path: Path, content: bytes) -> None:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
