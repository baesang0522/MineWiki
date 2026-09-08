"""Escaped, static Phase 3 single-paper analysis renderer."""

import shutil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from paper_review.models import PaperAnalysis
from paper_review.storage.document_store import stable_path_slug


class AnalysisRenderer:
    """Render one evidence-grounded analysis for direct ``file://`` viewing."""

    def __init__(self, template_directory: Path) -> None:
        self.template_directory = template_directory
        self.environment = Environment(
            loader=FileSystemLoader(template_directory),
            autoescape=select_autoescape(enabled_extensions=("html",)),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def render(self, analysis: PaperAnalysis, report_directory: Path, *, cache_used: bool) -> Path:
        """Write a weekly index and one paper page without JavaScript."""
        assets = report_directory / "assets"
        papers = report_directory / "papers"
        assets.mkdir(parents=True, exist_ok=True)
        papers.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.template_directory / "style.css", assets / "style.css")
        filename = f"{stable_path_slug(analysis.stable_id)}.html"
        (papers / filename).write_text(
            self.environment.get_template("analysis.html").render(
                analysis=analysis, cache_used=cache_used, asset_prefix="../assets"
            ),
            encoding="utf-8",
        )
        index = report_directory / "index.html"
        index.write_text(
            self.environment.get_template("analysis_index.html").render(
                analysis=analysis, cache_used=cache_used, filename=filename
            ),
            encoding="utf-8",
        )
        return index
