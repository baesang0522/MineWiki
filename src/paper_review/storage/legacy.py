"""Historical source layout for explicit preservation and migration commands."""

from pathlib import Path

from paper_review.config import PathSettings


class LegacyPaths(PathSettings):
    processed_items: Path = Path("catalog/processed_items.json")
    concepts: Path = Path("catalog/concepts.json")
    relations: Path = Path("catalog/relations.json")
    papers: Path = Path("catalog/papers")
    runs: Path = Path("runs")
    reports: Path = Path("reports")
    document_cache: Path = Path("cache/documents")
    analysis_artifacts: Path = Path("analysis")
    analysis_cache: Path = Path("cache/analysis")
    prompts: Path = Path("prompts")

    def card(self, slug: str) -> Path:
        return self.papers / f"{slug}.json"

    def card_pattern(self) -> str:
        return "*.json"
