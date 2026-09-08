"""Static HTML report renderer with automatic escaping."""

import shutil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from paper_review.models import WeeklyDigest


class HtmlRenderer:
    """Render a weekly digest and paper pages that work directly via ``file://``."""

    def __init__(self, template_directory: Path) -> None:
        self.template_directory = template_directory
        self.environment = Environment(
            loader=FileSystemLoader(template_directory),
            autoescape=select_autoescape(enabled_extensions=("html",)),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def render(self, digest: WeeklyDigest, report_directory: Path) -> Path:
        """Write deterministic HTML and CSS files and return the index path."""
        assets = report_directory / "assets"
        papers = report_directory / "papers"
        assets.mkdir(parents=True, exist_ok=True)
        papers.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.template_directory / "style.css", assets / "style.css")

        entries: list[dict[str, object]] = []
        paper_template = self.environment.get_template("paper.html")
        for order, (candidate, selected_source) in enumerate(
            zip(digest.selected_items, digest.selected_sources, strict=True), start=1
        ):
            filename = f"{order:02d}-paper.html"
            paper_path = papers / filename
            paper_path.write_text(
                paper_template.render(candidate=candidate, order=order, week=digest.week),
                encoding="utf-8",
            )
            entries.append(
                {
                    "candidate": candidate,
                    "selected_source": selected_source,
                    "order": order,
                    "filename": filename,
                }
            )

        index_path = report_directory / "index.html"
        index_path.write_text(
            self.environment.get_template("weekly.html").render(digest=digest, entries=entries),
            encoding="utf-8",
        )
        return index_path
