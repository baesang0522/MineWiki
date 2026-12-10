"""Raw HTTP response cache that never persists request credentials."""

import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from paper_review.weeks import build_week_window, recent_completed_week

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


def cache_cutoff(now: datetime) -> datetime:
    """Return the start of the oldest retained complete ISO week in UTC."""
    monday = build_week_window(recent_completed_week(now.astimezone(UTC).date()), 8).start
    return datetime(monday.year, monday.month, monday.day, tzinfo=UTC)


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

    def expired(self, cutoff: datetime) -> bool:
        return self.retrieved_at.tzinfo is not None and self.retrieved_at < cutoff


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
            if metadata.retrieved_at.tzinfo is None or metadata.expired(
                cache_cutoff(datetime.now(UTC))
            ):
                return None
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
        metadata = HttpCacheMetadata(
            request_url=safe_url,
            status=status,
            retrieved_at=datetime.now(UTC),
            content_type=content_type,
            etag=etag,
            last_modified=last_modified,
            parser_version=parser_version,
        )
        self.root.mkdir(parents=True, exist_ok=True)
        with self._write_lock():
            directory = self.root / source / self.request_key(source, safe_url, parser_version)
            directory.mkdir(parents=True, exist_ok=True)
            self._atomic_write(directory / f"body.{suffix}", body)
            self._atomic_write(
                directory / "metadata.json",
                (metadata.model_dump_json(indent=2) + "\n").encode(),
            )
        return CachedBody(body=body, metadata=metadata)

    @contextmanager
    def _write_lock(self) -> Iterator[None]:
        if sys.platform == "win32":
            with (self.root / ".write.lock").open("a+b") as lock:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                yield
            return
        descriptor = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)

    def prune(
        self, cutoff: datetime, *, approved_plan: str | None
    ) -> tuple[list[tuple[tuple[Path, Path], int]], str]:
        """Save a candidate plan or remove only unchanged entries from the approved plan."""
        entries: list[tuple[tuple[Path, Path], int]] = []
        self.root.mkdir(parents=True, exist_ok=True)
        with self._write_lock():
            plan_path = self.root / ".prune-plan.json"
            approved: dict[str, str] = {}
            if approved_plan is not None:
                if plan_path.is_symlink() or not plan_path.is_file():
                    raise ValueError("확인할 삭제 목록이 없어. clean-cache로 다시 조회해.")
                plan_bytes = plan_path.read_bytes()
                if hashlib.sha256(plan_bytes).hexdigest() != approved_plan:
                    raise ValueError("삭제 목록 확인값이 달라. clean-cache로 다시 조회해.")
                approved = json.loads(plan_bytes)
            candidates: dict[str, str] = {}
            directories = [
                entry
                for source in self.root.iterdir()
                if not source.is_symlink() and source.is_dir()
                for entry in source.iterdir()
            ]
            for entry in sorted(directories):
                if (
                    entry.is_symlink()
                    or not entry.is_dir()
                    or not re.fullmatch(r"[a-f0-9]{24}", entry.name)
                ):
                    continue
                name = entry.relative_to(self.root).as_posix()
                if approved_plan is not None and name not in approved:
                    continue
                metadata_path = entry / "metadata.json"
                children = set(entry.iterdir())
                bodies = children - {metadata_path}
                if len(bodies) != 1:
                    continue
                (body,) = bodies
                files = (body, metadata_path)
                if body.name not in {"body.html", "body.json", "body.pdf", "body.xml"} or any(
                    p.is_symlink() or not p.is_file() for p in files
                ):
                    continue
                try:
                    metadata_bytes = metadata_path.read_bytes()
                    metadata = HttpCacheMetadata.model_validate_json(metadata_bytes)
                except (OSError, ValueError):
                    continue
                if (
                    not metadata.expired(cutoff)
                    or self.request_key(
                        entry.parent.name, metadata.request_url, metadata.parser_version
                    )
                    != entry.name
                ):
                    continue
                with body.open("rb") as handle:
                    body_digest = hashlib.file_digest(handle, "sha256").hexdigest()
                stats = [p.stat() for p in files]
                version = hashlib.sha256(
                    json.dumps(
                        [
                            body.name,
                            body_digest,
                            hashlib.sha256(metadata_bytes).hexdigest(),
                            [(s.st_dev, s.st_ino, s.st_ctime_ns, s.st_mtime_ns) for s in stats],
                        ]
                    ).encode()
                ).hexdigest()
                if approved_plan is not None:
                    if approved[name] != version:
                        continue
                    for file in files:
                        file.unlink()
                    entry.rmdir()
                candidates[name] = version
                entries.append((files, sum(s.st_size for s in stats)))
            if approved_plan is None:
                plan_bytes = json.dumps(candidates, sort_keys=True).encode()
                self._atomic_write(plan_path, plan_bytes)
                approved_plan = hashlib.sha256(plan_bytes).hexdigest()
        return entries, approved_plan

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
