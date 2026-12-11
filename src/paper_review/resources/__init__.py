"""Paths to immutable resources shipped inside the Python package."""

from pathlib import Path

from paper_review.storage.json_store import resolve_in_workspace


def package_file(relative: str) -> Path:
    return resolve_in_workspace(Path(__file__).parent, Path(relative))


def templates(root: Path, configured: Path) -> Path:
    directory = resolve_in_workspace(root, configured)
    if configured == Path("src/paper_review/rendering/templates") and not directory.exists():
        return Path(__file__).resolve().parents[1] / "rendering/templates"
    return directory
