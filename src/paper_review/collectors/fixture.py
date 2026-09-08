"""Offline candidate collector backed by a validated JSON fixture."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from paper_review.models import PaperCandidate
from paper_review.storage.json_store import load_model


class CandidateFixture(BaseModel):
    """Top-level schema for the deterministic candidate fixture."""

    model_config = ConfigDict(extra="forbid")
    items: list[PaperCandidate]


class FixtureCollector:
    """Load candidates from disk without making network requests."""

    def __init__(self, fixture_path: Path) -> None:
        self.fixture_path = fixture_path

    def collect(self) -> list[PaperCandidate]:
        """Return validated fixture candidates; selection owns all ordering."""
        fixture = load_model(self.fixture_path, CandidateFixture)
        return fixture.items
