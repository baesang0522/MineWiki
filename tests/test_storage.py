import json
from pathlib import Path

import pytest

from paper_review.models import ProcessedCatalog
from paper_review.storage.json_store import (
    StorageError,
    atomic_write_model,
    load_model,
    resolve_in_workspace,
)


def test_atomic_round_trip_leaves_no_temporary_file(tmp_path: Path) -> None:
    path = tmp_path / "catalog" / "processed_items.json"
    catalog = ProcessedCatalog()

    atomic_write_model(path, catalog)

    assert load_model(path, ProcessedCatalog) == catalog
    assert json.loads(path.read_text(encoding="utf-8")) == {"items": []}
    assert list(path.parent.glob("*.tmp")) == []


def test_workspace_path_rejects_escape(tmp_path: Path) -> None:
    with pytest.raises(StorageError):
        resolve_in_workspace(tmp_path, Path("../outside.json"))
