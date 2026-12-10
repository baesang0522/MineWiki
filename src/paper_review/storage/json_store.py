"""Validated JSON file storage with workspace confinement and atomic writes."""

import json
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, ValidationError


class StorageError(RuntimeError):
    """Raised when a JSON state file cannot be accessed or validated safely."""


def resolve_in_workspace(root: Path, relative_path: Path) -> Path:
    """Resolve a configured path and reject traversal or symlink escape."""
    resolved_root = root.resolve()
    resolved_path = (resolved_root / relative_path).resolve()
    if not resolved_path.is_relative_to(resolved_root):
        raise StorageError(f"workspace 외부 경로는 사용할 수 없습니다: {relative_path}")
    return resolved_path


def load_model[ModelT: BaseModel](path: Path, model_type: type[ModelT]) -> ModelT:
    """Read UTF-8 JSON and validate it as the requested Pydantic model.

    Raises:
        StorageError: If reading, JSON parsing, or model validation fails.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return model_type.model_validate(raw)
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise StorageError(f"상태 파일이 유효하지 않습니다: {path}") from exc


def model_file_bytes(model: BaseModel) -> bytes:
    """Encode the on-disk representation used for persisted models and their digests."""
    text = model.model_dump_json(indent=2) + "\n"
    return text.replace("\n", os.linesep).encode("utf-8")


def atomic_write_model(path: Path, model: BaseModel) -> None:
    """Persist a model via a same-directory temporary file and atomic replace.

    Raises:
        StorageError: If the directory or file cannot be written safely.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(model_file_bytes(model))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        raise StorageError(f"상태 파일을 원자적으로 저장하지 못했습니다: {path}") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
